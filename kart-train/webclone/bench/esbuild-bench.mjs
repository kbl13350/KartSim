// Bundle a benchmark entry with Vite-style `?raw` imports resolved.
import { build } from "esbuild";
import { readFileSync } from "node:fs";
import path from "node:path";

const rawPlugin = {
  name: "vite-raw",
  setup(b) {
    b.onResolve({ filter: /\?(raw|url)$/ }, (args) => ({
      path: path.resolve(args.resolveDir || ".", args.path.replace(/\?(raw|url)$/, "")),
      namespace: "vite-raw",
    }));
    b.onLoad({ filter: /.*/, namespace: "vite-raw" }, (args) => ({
      contents: `export default ${JSON.stringify(readFileSync(args.path, "utf8"))};`,
      loader: "js",
    }));
  },
};

const entry = process.argv[2] || "bench-vehicle.ts";
const out = process.argv[3] || "bench-vehicle.mjs";

await build({
  entryPoints: [entry],
  bundle: true,
  platform: "node",
  format: "esm",
  target: "node22",
  outfile: out,
  loader: { ".csv": "text", ".txt": "text", ".kml": "text", ".xml": "text" },
  plugins: [rawPlugin],
  logLevel: "error",
});
console.log("bundled ->", out);
