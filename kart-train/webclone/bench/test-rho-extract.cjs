const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { mkdtempSync, readFileSync, rmSync } = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const client = path.resolve(__dirname, "../KartSim-src/client");
const temp = mkdtempSync(path.join(os.tmpdir(), "kart-rho-extract-"));
try {
  execFileSync(process.execPath, ["esbuild-bench.mjs", "rho-extract.ts", "rho-extract.mjs"],
    { cwd: client, stdio: "pipe" });
  const output = path.join(temp, "china_R11-track.1s");
  const result = execFileSync(process.execPath,
    ["rho-extract.mjs", "china_R11", "track.1s", output],
    { cwd: client, encoding: "utf8" });
  assert.match(result, /from DataPack3:track_\/china_R11\/track\.1s/);
  const track = readFileSync(output);
  assert.equal(track.length, 7773435);
  assert.notEqual(track.subarray(0, 16).toString("hex"), "00000000000000000000000000000000");
  console.log("PASS china_R11 track is extracted from its DataPack3 rho5 container");
} finally {
  rmSync(temp, { recursive: true, force: true });
}
