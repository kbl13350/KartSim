const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { copyFileSync, mkdtempSync, rmSync } = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const client = path.resolve(__dirname, "../KartSim-src/client");
const output = mkdtempSync(path.join(os.tmpdir(), "kart-dual-boost-"));
try {
  execFileSync(process.execPath,
    [path.join(__dirname, "build-research.mjs"), client, path.join(__dirname, "dual-boost-check.ts"),
      path.join(output, "dual-boost-check.mjs")], { cwd: __dirname, stdio: "pipe" });
  copyFileSync(path.join(client, "kart-profiles.json"), path.join(output, "kart-profiles.json"));
  const result = execFileSync(process.execPath,
    [path.join(output, "dual-boost-check.mjs"), client, path.join(__dirname, "dual-boost-keys.json")], { encoding: "utf8" });
  assert.match(result, /^PASS /);
  console.log(result.trim());
} finally {
  assert.ok(path.resolve(output).startsWith(path.resolve(os.tmpdir()) + path.sep));
  rmSync(output, { recursive: true, force: true });
}
