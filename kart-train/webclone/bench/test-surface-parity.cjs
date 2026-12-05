const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { mkdtempSync, rmSync } = require("node:fs");
const os = require("node:os");
const path = require("node:path");

// Alternate installed client allows a clean research worktree to reuse downloaded resources read-only.
const client = path.resolve(process.env.KART_RACE_PROBE_CLIENT || path.join(__dirname, "../KartSim-src/client"));
const tempRoot = path.resolve(os.tmpdir());
const output = mkdtempSync(path.join(tempRoot, "kart-surface-parity-"));
try {
  const bundle = path.join(output, "surface-parity.test.mjs");
  execFileSync(process.execPath, ["build-research.mjs", client, path.join(__dirname, "surface-parity.test.ts"), bundle],
    { cwd: __dirname, stdio: "pipe" });
  const result = execFileSync(process.execPath, [bundle], { encoding: "utf8" });
  assert.match(result, /pass 3/);
  console.log("PASS stacked-deck height culling matches exhaustive ray and OBB scans");
} finally {
  // Check the absolute temporary target before recursive deletion on Windows.
  assert.ok(path.resolve(output).startsWith(tempRoot + path.sep));
  rmSync(output, { recursive: true, force: true });
}
