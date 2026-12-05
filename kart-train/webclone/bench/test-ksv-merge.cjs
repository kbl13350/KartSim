const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { copyFileSync, mkdtempSync, rmSync } = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const client = path.resolve(__dirname, "../KartSim-src/client");
const output = mkdtempSync(path.join(os.tmpdir(), "kart-dual-ksv-"));
const staged = path.join(client, "ksv-merge-check.ts");
try {
  for (const name of ["ksv-merge.ts", "ksv-merge-check.ts"]) {
    copyFileSync(path.join(__dirname, name), path.join(client, name));
  }
  copyFileSync(path.join(__dirname, "../race/race-format.mjs"), path.join(client, "race-format.mjs"));
  execFileSync(process.execPath,
    [path.join(client, "esbuild-bench.mjs"), staged,
      path.join(output, "ksv-merge-check.mjs")],
    { cwd: client, stdio: "pipe" });
  const result = execFileSync(process.execPath,
    [path.join(output, "ksv-merge-check.mjs"), path.join(__dirname, "../evidence/result_r01.ksv")],
    { encoding: "utf8" });
  assert.match(result, /^PASS /);
  console.log(result.trim());
} finally {
  rmSync(staged, { force: true });
  assert.ok(path.resolve(output).startsWith(path.resolve(os.tmpdir()) + path.sep));
  rmSync(output, { recursive: true, force: true });
}
