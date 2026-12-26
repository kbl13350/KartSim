// Bundles one of the tools in this folder as if it lived in the client build copy (next to kartenv.ts and
// env-server.ts), without writing anything there:
//   node tools/bundle.mjs <client build copy> <tool.ts> <out.mjs>
// The bundle reads kart-profiles.json and kart-builds.json from its own folder, like env-server.mjs does, so put
// it next to those files or link them next to it.
// A fourth argument names things a generated module keeps to itself and a test needs, unchanged:
//   generated/world.js:PL,activeRaceCoordinatorDependencies;generated/library.js:vh
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import path from "node:path";

const [client, entry, out, expose = ""] = process.argv.slice(2);
if (!client || !entry || !out) { console.error("usage: node tools/bundle.mjs <client build copy> <tool.ts> <out.mjs>"); process.exit(2); }
const { build } = createRequire(path.join(path.resolve(client), "package.json"))("esbuild");
// Vite-style `?raw` imports, as bench/esbuild-bench.mjs resolves them.
const rawPlugin = { name: "vite-raw", setup(b) {
  b.onResolve({ filter: /\?(raw|url)$/ }, args => ({
    path: path.resolve(args.resolveDir || ".", args.path.replace(/\?(raw|url)$/, "")), namespace: "vite-raw" }));
  b.onLoad({ filter: /.*/, namespace: "vite-raw" }, args => ({
    contents: `export default ${JSON.stringify(readFileSync(args.path, "utf8"))};`, loader: "js" }));
} };
const exposed = expose.split(";").filter(Boolean).map(part => part.split(":"));
const exposePlugin = { name: "expose", setup(b) {
  for (const [file, names] of exposed) {
    const escaped = file.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    b.onLoad({ filter: new RegExp(`${escaped}$`) }, args => ({
      contents: `${readFileSync(args.path, "utf8")}\nexport { ${names.split(",").join(", ")} };\n`, loader: "js" }));
  }
} };
await build({
  stdin: { contents: readFileSync(entry, "utf8"), resolveDir: path.resolve(client), sourcefile: path.basename(entry), loader: "ts" },
  absWorkingDir: path.resolve(client), bundle: true, platform: "node", format: "esm", target: "node22", outfile: path.resolve(out),
  loader: { ".csv": "text", ".txt": "text", ".kml": "text", ".xml": "text" }, plugins: [rawPlugin, ...(exposed.length ? [exposePlugin] : [])], logLevel: "error",
});
