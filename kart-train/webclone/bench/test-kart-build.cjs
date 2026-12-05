const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { copyFileSync, existsSync, mkdtempSync, readFileSync, rmSync } = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const client = path.resolve(__dirname, "../KartSim-src/client");
// train.prepare() makes these copies when training starts; check the sources that are about to ship.
for (const name of ["kartenv.ts", "kart-build.ts", "kart-builds.ts", "kart-profile.ts", "virtual-walls.mjs"]) {
  const source = path.join(__dirname, name), target = path.join(client, name);
  if (!existsSync(target) || !readFileSync(source).equals(readFileSync(target))) copyFileSync(source, target);
}

const output = mkdtempSync(path.join(os.tmpdir(), "kart-build-"));
try {
  const bundle = (entry, out) => execFileSync(process.execPath,
    [path.join(client, "esbuild-bench.mjs"), entry, out], { cwd: client, stdio: "pipe" });
  bundle("kart-builds.ts", path.join(output, "kart-builds.mjs"));
  bundle(path.join(__dirname, "kart-build-check.ts"), path.join(output, "kart-build-check.mjs"));
  copyFileSync(path.join(client, "kart-profiles.json"), path.join(output, "kart-profiles.json"));
  execFileSync(process.execPath, [path.join(output, "kart-builds.mjs"), path.join(client, "kart-profiles.json"),
    path.join(output, "kart-builds.json")], { stdio: "pipe" });
  const catalog = JSON.parse(readFileSync(path.join(output, "kart-builds.json"), "utf8"));
  assert.equal(catalog.version, 1);
  assert.equal(catalog.tables.cube.length, 27);
  assert.equal(catalog.tables.skills.length, 9);
  assert.equal(catalog.tables.parts.v1.engine.at(-1)[0], 1180);
  assert.ok(!("0" in catalog.karts), "the practice kart takes no build");
  copyFileSync(path.join(output, "kart-builds.json"), path.join(client, "kart-builds.json"));
  const result = execFileSync(process.execPath, [path.join(output, "kart-build-check.mjs"), client], { encoding: "utf8" });
  assert.match(result, /^PASS /);
  console.log(result.trim());
} finally {
  assert.ok(path.resolve(output).startsWith(path.resolve(os.tmpdir()) + path.sep));
  rmSync(output, { recursive: true, force: true });
}
