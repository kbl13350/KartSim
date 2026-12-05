const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { copyFileSync, existsSync, mkdtempSync, rmSync } = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const root = path.resolve(__dirname, "../..");
const client = path.resolve(__dirname, "../KartSim-src/client");
const temp = mkdtempSync(path.join(os.tmpdir(), "kart-obstacle-scene-"));
try {
  // KartEnv reads the exported kart table next to the bundle; train builds it on first use.
  const profiles = path.join(client, "kart-profiles.json");
  if (!existsSync(profiles)) {
    execFileSync(process.env.PYTHON ?? "python", ["-c", "import train; train.ensure_kart_profiles()"],
      { cwd: path.resolve(__dirname, "../rl"), stdio: "pipe" });
  }
  copyFileSync(profiles, path.join(temp, "kart-profiles.json"));
  const bundle = path.join(temp, "obstacle-scene.test.mjs");
  execFileSync(process.execPath, ["build-research.mjs", client, path.join(__dirname, "obstacle-scene.test.ts"), bundle],
    { cwd: __dirname, stdio: "pipe" });
  const result = execFileSync(process.execPath, [bundle, root],
    { cwd: root, encoding: "utf8", env: { ...process.env, KART_RESOURCE_ROOT: root } });
  assert.match(result, /pass 3|# pass 3/);
  console.log("PASS world_R06's rotating collider moves and hits a kart-sized box");
} finally {
  assert.ok(path.resolve(temp).startsWith(path.resolve(os.tmpdir()) + path.sep));
  rmSync(temp, { recursive: true, force: true });
}
