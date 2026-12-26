// Bundles one of the tools in this folder over the NEWEST web client instead of the trainer's build copy (bundle.mjs):
//   node tools/bundle-head.mjs <web client folder> <folder with node_modules> <tool.ts> <out.mjs> [expose]
// In the tool `@head/…` is the web client's src/…; nothing is written into either folder. `expose` is bundle.mjs's
// fourth argument: names that a generated module keeps to itself.
import { createRequire } from "node:module";
import { readFileSync, realpathSync } from "node:fs";
import path from "node:path";

const [web, modules, entry, out, expose = "generated/vehicle.js:trackMapOps"] = process.argv.slice(2);
if (!web || !modules || !entry || !out) { console.error("usage: node tools/bundle-head.mjs <web client> <folder with node_modules> <tool.ts> <out.mjs> [expose]"); process.exit(2); }
const source = realpathSync(path.join(web, "src"));
const { build } = createRequire(path.join(path.resolve(modules), "package.json"))("esbuild");
const raw = /\?(raw|url)$/;
const exposed = expose.split(";").filter(Boolean).map(part => part.split(":"));
await build({
  entryPoints: [path.resolve(entry)], outfile: path.resolve(out), bundle: true, platform: "node", format: "esm", target: "node22",
  nodePaths: [path.join(path.resolve(modules), "node_modules")], logLevel: "error",
  loader: { ".csv": "text", ".txt": "text", ".kml": "text", ".xml": "text", ".bin": "binary" },
  plugins: [{ name: "head", setup(b) {
    b.onResolve({ filter: /^@head\// }, args => ({ path: path.join(source, args.path.slice(6)) }));
    // trace-multi.ts is written for the trainer's copy; what it takes from there is here the web client's or head-env.ts's.
    b.onResolve({ filter: /^\.\/(kartenv|rail-config|src\/timeattack\/lifecycle\.ts)$/ }, args => ({ path: path.join(args.resolveDir, "head-env.ts") }));
    b.onResolve({ filter: /^\.\/src\// }, args => b.resolve(`./${args.path.slice(6)}`, { resolveDir: source, kind: args.kind }));
    b.onResolve({ filter: raw }, args => ({ path: path.resolve(args.resolveDir, args.path.replace(raw, "")), namespace: "raw" }));
    b.onLoad({ filter: /.*/, namespace: "raw" }, args => ({ contents: `export default ${JSON.stringify(readFileSync(args.path, "utf8"))};`, loader: "js" }));
    // The scene's nodes and matrices, for tools that compare them.
    b.onLoad({ filter: /[\\/]resources[\\/]track-scene-assembly\.js$/ }, args => {
      const text = readFileSync(args.path, "utf8"), place = "    object,\n    rootObjects,";
      if (text.split(place).length !== 2) throw Error("track-scene-assembly.js no longer has the expected result");
      return { contents: text.replace(place, `    store,\n${place}`), loader: "js" };
    });
    for (const [file, names] of exposed)
      b.onLoad({ filter: new RegExp(`${file.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}$`) }, args => ({
        contents: `${readFileSync(args.path, "utf8")}\nexport { ${names.split(",").join(", ")} };\n`, loader: "js" }));
  } }],
});
