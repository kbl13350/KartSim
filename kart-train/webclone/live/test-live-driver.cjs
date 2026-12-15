const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { transformSync } = require(path.resolve(__dirname, '../KartSim-src/client/node_modules/esbuild'));

const moduleOut = { exports: {} };
const context = vm.createContext({
  module: moduleOut,
  exports: moduleOut.exports,
  require(name) {
    if (name === './live-policy') return { Policy: class {} };
    if (name === './live-observe') return { Observer: class {} };
    if (name === './action-space') return {
      decodeAction: action => [action ? 1 : 0, 1, 0, 0, 0],
      encodeAction: values => values[0] ? 1 : 0,
      steerObservation: steer => steer,
    };
    if (name === './repeat-action') return { REPEAT_SCHEMA: 'repeat-action-v2' };
    if (name === './repeat-policy') return { executeRepeatChoice: () => { throw new Error('unused in legacy repeat test'); } };
    throw new Error(`unexpected import ${name}`);
  },
});
vm.runInContext(transformSync(fs.readFileSync(path.join(__dirname, 'live-driver.ts'), 'utf8'), {
  loader: 'ts', format: 'cjs', target: 'es2022',
}).code, context);
const { Driver } = moduleOut.exports;

for (const repeat of [2, 16, 32, 64]) {
  let decisions = 0, observations = 0;
  const policy = {
    file: { repeat, tickMs: 16 },
    act() { decisions++; return decisions % 2; },
  };
  const observer = {
    obs: [],
    observe() { observations++; },
    shouldGuardDrift() { return false; },
  };
  const driver = new Driver(policy, observer);
  for (let tick = 0; tick < 128; tick++) {
    const expected = Math.floor(tick / repeat) % 2 === 0;
    const keys = driver.beforeTick({}, 0);
    assert.equal(keys.left, expected, `repeat=${repeat} tick=${tick}`);
    assert.equal(decisions, Math.floor(tick / repeat) + 1, `one decision every ${repeat} ticks`);
  }
  assert.equal(decisions, Math.ceil(128 / repeat));
  assert.equal(driver.decisions, decisions);
  assert.equal(observations, decisions);
}

console.log('PASS driver holds each decision for its trained repeat and never decides every physics tick');
