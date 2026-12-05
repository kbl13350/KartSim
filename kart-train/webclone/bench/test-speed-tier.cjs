const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { copyFileSync, existsSync, mkdtempSync, readFileSync, rmSync } = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const client = path.resolve(__dirname, "../KartSim-src/client");
// train.prepare() makes this copy when training starts; keep the check on the
// source that is about to ship instead of an older copy from a previous run.
for (const name of ["kartenv.ts", "kart-build.ts"]) {
  const benchSource = path.join(__dirname, name), clientSource = path.join(client, name);
  if (!existsSync(clientSource) || !readFileSync(benchSource).equals(readFileSync(clientSource)))
    copyFileSync(benchSource, clientSource);
}
const wallSource = path.join(__dirname, "virtual-walls.mjs");
const wallTarget = path.join(client, "virtual-walls.mjs");
if (!existsSync(wallTarget) || !readFileSync(wallSource).equals(readFileSync(wallTarget)))
  copyFileSync(wallSource, wallTarget);

const output = mkdtempSync(path.join(os.tmpdir(), "kart-speed-tier-"));
try {
  execFileSync(process.execPath,
    [path.join(client, "esbuild-bench.mjs"), path.join(__dirname, "speed-tier-check.ts"),
      path.join(output, "speed-tier-check.mjs")], { cwd: client, stdio: "pipe" });
  copyFileSync(path.join(client, "kart-profiles.json"), path.join(output, "kart-profiles.json"));
  const result = execFileSync(process.execPath, [path.join(output, "speed-tier-check.mjs"), client],
    { encoding: "utf8" });
  assert.match(result, /^PASS /);
  console.log(result.trim());
} finally {
  assert.ok(path.resolve(output).startsWith(path.resolve(os.tmpdir()) + path.sep));
  rmSync(output, { recursive: true, force: true });
}
