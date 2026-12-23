// Bundle the experiment against an installed, pinned client without modifying that client.
// Usage: node webclone/bench/build-race-probe.mjs <client-directory> <output-directory>
import { readFileSync, mkdirSync, copyFileSync } from "node:fs";
import { createRequire } from "node:module";
import { createHash } from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const [clientArg, outputArg] = process.argv.slice(2);
if (!clientArg || !outputArg) throw Error("usage: build-race-probe.mjs <client-directory> <output-directory>");
const client = path.resolve(clientArg), output = path.resolve(outputArg);
const pinned = "6e76edd579ae7004d7cdaef8eb918183f0e1cb53"; // webclone/upstream_src.py COMMIT
const revisionFiles = [path.join(client, "../.kartshare-upstream"), path.join(client, "../.git/HEAD")];
// Either the pinned commit of the stand-alone package, or (inside a KartSim checkout) the build copy that
// webclone/upstream_src.py keeps in step with that checkout's own client folder. The symbol checks below
// still stop the build when generated/world.js no longer has the solver this was written against.
if (!revisionFiles.some(file => {
  try { const mark = readFileSync(file, "utf8").trim(); return mark === pinned || /^repository:[0-9a-f]{40}$/.test(mark); }
  catch { return false; }
})) throw Error(`The experiment requires the installed KartSim client: ${pinned}, or the build copy of the surrounding KartSim checkout`);
const requireClient = createRequire(path.join(client, "package.json"));
const { build } = requireClient("esbuild");
const { parse } = requireClient("@babel/parser");
const traverse = requireClient("@babel/traverse").default;

// The pinned client keeps its actual OBB/impulse solver private in generated/world.js.
// Extract its lexical dependency closure with Babel; fail on changed symbols/imports.
// This carries the original float32 arithmetic rather than a newly approximated solver.
const world = readFileSync(path.join(client, "src/generated/world.js"), "utf8");
const ast = parse(world, { sourceType: "module" });
let program;
traverse(ast, { Program(p) { program = p; p.stop(); } });
const roots = ["Pi0", "RL", "Nd", "dE"];
const statements = new Set();
function include(name) {
  const binding = program.scope.getBinding(name);
  if (!binding) throw Error(`Pinned multiplayer solver symbol missing: ${name}`);
  const statement = binding.path.getStatementParent();
  if (statements.has(statement.node)) return;
  if (!statement.isFunctionDeclaration() && !statement.isVariableDeclaration())
    throw Error(`Multiplayer solver acquired an unsupported dependency: ${name}`);
  statements.add(statement.node);
  statement.traverse({ ReferencedIdentifier(p) {
    const dependency = p.scope.getBinding(p.node.name);
    if (dependency?.scope === program.scope) include(p.node.name);
  } });
}
roots.forEach(include);
const kernelSource = [...statements].sort((a, b) => a.start - b.start)
  .map(node => world.slice(node.start, node.end)).join("\n");
const sha256 = text => createHash("sha256").update(text).digest("hex");
const sourceInfo = { upstreamCommit: pinned, worldSha256: sha256(world), kernelSha256: sha256(kernelSource),
  slipstreamSha256: sha256(readFileSync(path.join(client, "src/multiplayer/race-driving-scales.ts"))),
  profilesSha256: sha256(readFileSync(path.join(client, "kart-profiles.json"))) };
const collisionSource = kernelSource +
  "\nexport { Pi0 as pairResponse, RL as clientRotation, Nd as toClient, dE as toWeb };\n" +
  `export const solverInfo = ${JSON.stringify(sourceInfo)};\n`;
if (!collisionSource.includes("function Pi0(n, e, t, i = 1, r = 1)"))
  throw Error("The pinned multiplayer solver signature changed; audit the adapter before building");

mkdirSync(output, { recursive: true });
copyFileSync(path.join(client, "kart-profiles.json"), path.join(output, "kart-profiles.json"));
await build({
  entryPoints: [path.join(here, "race-probe.ts"), path.join(here, "race-probe-check.ts")],
  outdir: output, outExtension: { ".js": ".mjs" },
  bundle: true, platform: "node", format: "esm", target: "node22",
  nodePaths: [path.join(client, "node_modules")],
  loader: { ".csv": "text", ".txt": "text", ".kml": "text", ".xml": "text" },
  plugins: [{ name: "installed-client", setup(b) {
    b.onResolve({ filter: /^upstream:kart-pair$/ }, () => ({ path: "kart-pair", namespace: "upstream" }));
    b.onLoad({ filter: /.*/, namespace: "upstream" }, () => ({ contents: collisionSource, loader: "js" }));
    b.onResolve({ filter: /^\.\/src\// }, args => ({ path: path.resolve(client, args.path) +
      (path.extname(args.path) ? "" : ".ts") }));
    b.onResolve({ filter: /^\.\/(action-space|finish-context|no-link)$/ }, args =>
      ({ path: path.join(here, `${args.path}.ts`) }));
    b.onResolve({ filter: /\?(raw|url)$/ }, args => ({
      path: path.resolve(args.resolveDir, args.path.replace(/\?(raw|url)$/, "")), namespace: "raw",
    }));
    b.onLoad({ filter: /.*/, namespace: "raw" }, args => ({
      contents: `export default ${JSON.stringify(readFileSync(args.path, "utf8"))};`, loader: "js",
    }));
  } }],
  logLevel: "warning",
});
console.log(JSON.stringify({ built: output, solverStatements: statements.size, solver: "pinned KartSim Pi0" }));
