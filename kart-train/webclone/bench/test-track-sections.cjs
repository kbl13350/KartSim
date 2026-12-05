const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { copyFileSync, existsSync, mkdtempSync, rmSync } = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const root = path.resolve(__dirname, "../..");
const resourceRoot = process.env.KART_RESOURCE_ROOT || root;
const client = path.resolve(process.env.KART_RACE_PROBE_CLIENT || path.join(__dirname, "../KartSim-src/client"));
const output = mkdtempSync(path.join(os.tmpdir(), "kart-track-sections-"));
try {
  const profiles = path.join(client, "kart-profiles.json");
  if (!existsSync(profiles)) {
    execFileSync(process.env.PYTHON ?? "python", ["-c", "import train; train.ensure_kart_profiles()"],
      { cwd: path.join(root, "webclone/rl"), stdio: "pipe" });
  }
  const bundle = path.join(output, "track-sections.mjs");
  execFileSync(process.execPath, [path.join(__dirname, "build-research.mjs"), client,
    path.join(__dirname, "track-sections.ts"), bundle], { stdio: "pipe" });
  copyFileSync(profiles, path.join(output, "kart-profiles.json"));
  const result = execFileSync(process.execPath, [bundle, "world_R06",
    path.join(client, "world_R06-track.1s"), "practiceV1-param.xml"], {
    cwd: client, encoding: "utf8", env: { ...process.env, KART_RESOURCE_ROOT: resourceRoot },
  });
  const course = JSON.parse(result);
  assert.equal(course.track, "world_R06");
  assert.ok(course.sections.length > 0);
  console.log(`PASS world_R06 track sections loads with ${course.sections.length} rail-aware sections`);
} finally {
  assert.ok(path.resolve(output).startsWith(path.resolve(os.tmpdir()) + path.sep));
  rmSync(output, { recursive: true, force: true });
}
