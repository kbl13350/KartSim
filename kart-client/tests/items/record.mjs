// node record.mjs <web client copy> <out.json> <catalog.json> [random races] [number of the first]: runs the web's controller tests and writes down what went in and came out,
// with the vectors and samples of roll, passives and rules (samples.ts). MODULES=<folder> where the web client copy has no node_modules of its own.
import { createRequire } from "node:module";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
const here = path.dirname(fileURLToPath(import.meta.url)), [client, out, catalog] = process.argv.slice(2, 5).map(item => path.resolve(item)), [races = "10", first = "1"] = process.argv.slice(5), modules = path.join(path.resolve(process.env.MODULES ?? client), "node_modules");
const { build } = createRequire(path.join(modules, "of.js"))("esbuild");
const work = mkdtempSync(path.join(tmpdir(), "item-record-")), item = path.join(client, "src/item");
await build({ stdin: { resolveDir: here, loader: "ts", contents: `
import "@real/item-race-controller.test"; import "@real/item-race-controller-p3.test"; import "./own"; import "./fuzz";
import { traces } from "./recorder"; import { results, runAll } from "./shim"; import { catalog, samples } from "./samples";
import { writeFileSync } from "node:fs";
await runAll();
writeFileSync(process.argv[2], JSON.stringify({ catalog, results, traces, samples: await samples() }));` },
  outfile: path.join(work, "record.mjs"), bundle: true, platform: "node", format: "esm", target: "es2022", nodePaths: [modules], logLevel: "warning",
  loader: { ".json": "json" }, banner: { js: "import { createRequire as load } from 'node:module'; const require = load(import.meta.url);" },
  plugins: [{ name: "record", setup(b) {
    b.onResolve({ filter: /^@web\// }, a => ({ path: path.join(client, "src", a.path.slice(5)) + (a.path.endsWith(".json") ? "" : ".ts") }));
    b.onResolve({ filter: /^@real\// }, a => ({ path: path.join(item, a.path.slice(6)) + ".ts" }));
    b.onResolve({ filter: /^\.\/item-race-test-support$/ }, () => ({ path: path.join(here, "recorder.ts") }));
    b.onResolve({ filter: /\?raw$/ }, a => ({ path: path.resolve(a.resolveDir, a.path.slice(0, -4)), namespace: "raw" }));
    b.onLoad({ filter: /./, namespace: "raw" }, a => ({ contents: readFileSync(a.path), loader: "text" }));
    b.onResolve({ filter: /^node:test$/ }, () => ({ path: path.join(here, "shim.ts") }));
  } }] });
const { status } = spawnSync("node", [path.join(work, "record.mjs"), out, catalog, races, first], { stdio: "inherit" });
rmSync(work, { recursive: true });
process.exit(status ?? 1);
