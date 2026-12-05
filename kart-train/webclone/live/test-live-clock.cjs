const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { transformSync } = require(path.resolve(__dirname, "../KartSim-src/client/node_modules/esbuild"));

const source = transformSync(fs.readFileSync(path.join(__dirname, "live-clock.ts"), "utf8"), {
  loader: "ts", format: "cjs", target: "es2022",
}).code;

for (const delay of [0, 1, 2, 17]) {
  let realMs = 100 + delay;
  let pending;
  const performance = { now: () => realMs };
  const output = { exports: {} };
  vm.runInNewContext(source, {
    performance, window: { requestAnimationFrame() {} }, document: { visibilityState: "visible" },
    setTimeout(callback) { pending = callback; return 1; }, clearTimeout() { pending = undefined; },
    module: output, exports: output.exports,
  });
  const clock = output.exports.clock;
  clock.hold(16, undefined, 100);
  assert.equal(performance.now(), 100, `takeover delay ${delay}`);
  realMs += 16;
  pending();
  assert.equal(performance.now(), 116);
  clock.stretchNext(8);
  realMs += 16;
  pending();
  assert.equal(performance.now(), 140);
  clock.release();
  assert.equal(performance.now(), 140);
  assert.equal(pending, undefined);
}
console.log("PASS the held clock starts at the input frame timestamp despite callback delays");
