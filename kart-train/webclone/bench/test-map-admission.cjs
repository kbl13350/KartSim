const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { mkdtempSync, rmSync } = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const client = path.resolve(__dirname, "../KartSim-src/client");
const output = mkdtempSync(path.join(os.tmpdir(), "kart-map-admission-"));
try {
  execFileSync(process.execPath,
    [path.join(client, "esbuild-bench.mjs"), path.join(__dirname, "map-admission-check.ts"),
      path.join(output, "map-admission-check.mjs")],
    { cwd: client, stdio: "pipe" });
  const result = execFileSync(process.execPath, [path.join(output, "map-admission-check.mjs")],
    { encoding: "utf8", env: { ...process.env, KART_RESOURCE_ROOT: path.resolve(__dirname, "../..") } });
  assert.match(result, /^PASS /);
  console.log(result.trim());
} finally {
  assert.ok(path.resolve(output).startsWith(path.resolve(os.tmpdir()) + path.sep));
  rmSync(output, { recursive: true, force: true });
}
