const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { transformSync } = require(path.resolve(__dirname, '../KartSim-src/client/node_modules/esbuild'));

// bench/no-link.ts itself: the page's driver and the training environment share it.
const load = file => { const out = { exports: {} };
  vm.runInNewContext(transformSync(fs.readFileSync(file, 'utf8'), { loader: 'ts', format: 'cjs', target: 'es2022' }).code, { module: out, exports: out.exports });
  return out.exports; };
const noLink = load(path.join(__dirname, '../bench/no-link.ts'));
const actionSpace = load(path.join(__dirname, '../bench/action-space.ts'));
const kart = (waiting = false) => ({ runtime: { driftLifecycleB50: waiting ? 0.3 : 0 } });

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
    if (name === './no-link') return noLink;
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
    const keys = driver.beforeTick(kart(), 0);
    assert.equal(keys.left, expected, `repeat=${repeat} tick=${tick}`);
    assert.equal(decisions, Math.floor(tick / repeat) + 1, `one decision every ${repeat} ticks`);
  }
  assert.equal(decisions, Math.ceil(128 / repeat));
  assert.equal(driver.decisions, decisions);
  assert.equal(observations, decisions);
}

console.log('PASS driver holds each decision for its trained repeat and never decides every physics tick');

// 禁止 Link: a driver trained with the guard keeps the drift key of a Link start up, reports the action it really
// drove with, and feeds that back as its previous action; a driver without the flag presses what its model says.
{
  const real = vm.createContext({ module: { exports: {} }, exports: {},
    require(name) {
      if (name === './live-policy') return { Policy: class {} };
      if (name === './live-observe') return { Observer: class {} };
      if (name === './action-space') return actionSpace;
      if (name === './no-link') return noLink;
      throw new Error(`unexpected import ${name}`);
    } });
  real.exports = real.module.exports;
  vm.runInContext(transformSync(fs.readFileSync(path.join(__dirname, 'live-driver.ts'), 'utf8'), {
    loader: 'ts', format: 'cjs', target: 'es2022' }).code, real);
  const { Driver: RealDriver } = real.module.exports;
  const { encodeAction, decodeAction } = actionSpace;
  // [steer, accel, drift]: forward; forward+left+drift; forward+left; forward+right+drift (asked for three times)
  const wishes = [[0, 1, 0], [1, 1, 1], [1, 1, 0], [2, 1, 1], [2, 1, 1], [2, 1, 1]].map(([steer, accel, drift]) => encodeAction([steer, accel, drift, 0, 0]));
  const waiting = [false, false, false, true, true, false];  // the 小喷 of the first drift waits during decisions 3 and 4
  const drive = noLinkFlag => {
    let decision = 0;
    const seen = [];
    const driver = new RealDriver({ file: { repeat: 1, tickMs: 16, noLink: noLinkFlag }, act: () => wishes[decision++] },
      { obs: [], observe(v, section, touched, prev) { seen.push([...prev]); }, shouldGuardDrift: () => false });
    const pressed = wishes.map((_, tick) => { const keys = driver.beforeTick(kart(waiting[tick]), 0); return [keys.drift, driver.action]; });
    return { pressed, seen, links: driver.link.links, blocked: driver.link.blocked };
  };
  const plain = drive(undefined), guarded = drive(true);
  assert.deepEqual(plain.pressed.map(([drift]) => drift), [false, true, false, true, true, true]);
  assert.deepEqual(plain.pressed.map(([, action]) => action), wishes, 'without the flag the action is the model\'s');
  assert.deepEqual([plain.links, plain.blocked], [1, 0], 'the Link start is pressed, and counted');
  assert.deepEqual(guarded.pressed.map(([drift]) => drift), [false, true, false, false, false, true]);
  assert.deepEqual(guarded.pressed.map(([, action]) => decodeAction(action)[2]), [0, 1, 0, 0, 0, 1], 'the action says what was pressed');
  assert.deepEqual(guarded.pressed.map(([, action]) => decodeAction(action).slice(0, 2)), wishes.map(wish => decodeAction(wish).slice(0, 2)), 'only the drift key changes');
  assert.deepEqual([guarded.links, guarded.blocked], [0, 2]);
  // the previous action the next observation is given is the one really pressed (index 2 is the drift key)
  assert.deepEqual(guarded.seen.map(prev => prev[2]), [0, 0, 1, 0, 0, 0]);
  assert.deepEqual(plain.seen.map(prev => prev[2]), [0, 0, 1, 0, 1, 1]);
}
console.log('PASS a driver trained with 禁止 Link keeps the drift key of a Link start up; one without it presses what its model says');
