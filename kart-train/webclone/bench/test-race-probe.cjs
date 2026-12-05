const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { mkdtempSync, rmSync } = require("node:fs");
const os = require("node:os");
const path = require("node:path");

// Alternate installed client allows a clean research worktree to reuse downloaded resources read-only.
const client = path.resolve(process.env.KART_RACE_PROBE_CLIENT || path.join(__dirname, "../KartSim-src/client"));
const tempRoot = path.resolve(os.tmpdir());
const output = mkdtempSync(path.join(tempRoot, "kart-race-probe-"));
try {
  execFileSync(process.execPath, [path.join(__dirname, "build-race-probe.mjs"), client, output],
    { stdio: "pipe" });
  const result = execFileSync(process.execPath,
    [path.join(output, "race-probe-check.mjs"), path.join(client, "village_R01-track.1s")],
    { encoding: "utf8" });
  assert.match(result, /^PASS /);
  console.log(result.trim());
} finally {
  // Check the absolute temporary target before recursive deletion on Windows.
  assert.ok(path.resolve(output).startsWith(tempRoot + path.sep));
  rmSync(output, { recursive: true, force: true });
}
