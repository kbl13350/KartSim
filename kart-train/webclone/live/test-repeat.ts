// Cloud acceptance probe: real Policy + Driver + KartEnv, no model mocks.
import { readFileSync, writeFileSync } from "node:fs";
import assert from "node:assert/strict";
import { Policy } from "./live-policy";
import { Driver } from "./live-driver";
import { Observer, buildLiveTrack } from "./live-observe";
import { KartEnv } from "./kartenv";
import { loadRailRegistry } from "./rail-config";
import { driveByEdges, standardConfiguration } from "./live-trajectory";
import { REPEAT_SCHEMA, REPEAT_HEADS, validateRepeatMetadata, appendRepeat } from "./repeat-action";
import { executeRepeatChoice } from "./repeat-policy";
import { RlEnv, buildTrackInfo } from "./kartrl";

const [command, ...args] = process.argv.slice(2);
const read = (p: string) => JSON.parse(readFileSync(p, "utf8"));
const write = (p: string, value: unknown) => writeFileSync(p, JSON.stringify(value));
const makeEnv = async (kart = 1636) => new KartEnv({ track: "village_R01-track.1s", trackId: "village_R01",
  param: "practiceV1-param.xml", laps: 2, tickMs: 8, kartItemId: kart, speedGrade: 7, version: "国服",
  booster: false, dualBoost: "keys", railConfig: await loadRailRegistry("village_R01-track.1s") });
const observe = (env: KartEnv) => new Observer(env.world.surface,
  buildLiveTrack(env.road.sections, env.world.surface, env.trackId, env.road.firstSection), 176, 2, false);

if (command === "forward") {
  const file = read(args[0]!), policy = new Policy(file), buf = readFileSync(args[1]!);
  const values = new Float32Array(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength));
  assert.equal(values.length % policy.inputDim, 0);
  const rows = [];
  for (let offset = 0; offset < values.length; offset += policy.inputDim) {
    const obs = values.slice(offset, offset + policy.inputDim);
    const action = policy.act(obs);
    rows.push({ action, choice: [...policy.choice, ...(file.actionSchema === REPEAT_SCHEMA ? [policy.repeatChoice] : [])],
      logits: Array.from(policy.forward(obs)) });
  }
  if (file.actionSchema === REPEAT_SCHEMA) {
    for (const change of [{ actionSchema: "unknown" }, { eventSchema: "unknown" }, { repeat: 2 }, { heads: [4,3,2,2,2] },
      { repeatOrder: [[],[1],[0],[0,1],[1,0]] }, { tickMs: 16 }, { histFrames: 4 }, { trainedSteps: 0 },
      { repeatCounts: [1,0,0,0,0] }, { finishDriftGuard: true }])
      assert.throws(() => new Policy({ ...file, ...change }));
    assert.throws(() => appendRepeat([], 5));
    validateRepeatMetadata(file); assert.equal(REPEAT_HEADS.reduce((a,b) => a+b, 0), 18);
  } else {
    assert.equal(policy.repeatChoice, 0); policy.reset(); assert.equal(policy.repeatChoice, 0);
  }
  write(args[2]!, rows);
} else if (command === "fixture") {
  const env = await makeEnv(), drive = driveByEdges(env), observer = observe(env);
  env.reset(); let previous = [0,0,0,0,0], wall = false;
  const ticks = [], expected = [];
  for (let tick = 0; tick < 96; tick++) {
    const route = env.world.getRouteState(env.v);
    observer.observe(env.v, route.section, wall, previous, tick * 8 < 100, route);
    const choice = [3, 1, 1, 0, 0, tick === 0 ? 0 : (tick - 1) % 5];
    const result = executeRepeatChoice(choice, env.v, observer.obs, tick, 8, drive.held, previous);
    ticks.push({ tick, timeMs: tick * 8, edges: result.edges }); expected.push(choice);
    drive.edges = result.edges; env.step(drive.held); previous = result.previous; wall = !!env.v.runtime.collisionMotionHit;
  }
  write(args[0]!, { format: "kart-ai-live-trajectory-v1", timing: { tickMs: 8, repeat: 1 },
    conversion: { sourceConfiguration: standardConfiguration({ trackId: env.trackId, kart: 1636 }) },
    race: { trackId: env.trackId, kart: { itemId: 1636 }, laps: 2 }, ticks });
  write(args[1]!, expected);
} else if (command === "legacy") {
  const file = read(args[0]!), shared = await makeEnv(file.kart ?? 1636);
  const reference = new RlEnv(shared, buildTrackInfo(shared), { repeat: file.repeat, maxSteps: 1000, officialProb: 1,
    rng: () => 0, finishAware: true, finishDriftGuard: false, obsV2: true, histFrames: 1 });
  const env = new KartEnv({ track: "", param: "", laps: 2, share: shared });
  const policy = new Policy(file), driver = new Driver(new Policy(file), observe(env));
  let obs = reference.reset(true); env.reset(); driver.reset();
  const physics = (v: any) => [v.body.position.x, v.body.position.y, v.body.position.z,
    v.body.linearVelocity.x, v.body.linearVelocity.y, v.body.linearVelocity.z, ...Array.from(v.runtime.numbers), ...Array.from(v.runtime.flags)];
  for (let tick = 0; tick < 64; tick++) {
    const action = reference.actionFor(policy.act(obs)), route = env.world.getRouteState(env.v);
    const keys = driver.beforeTick(env.v, route.section, route);
    assert.equal(driver.edges, undefined); assert.equal(driver.policy.repeatChoice, 0);
    assert.equal(driver.action, action); assert.deepEqual(Array.from(driver.obs), Array.from(obs));
    const result = reference.step(action); obs = reference.obs; env.step(keys); driver.afterTick(env.v);
    assert.deepEqual(physics(env.v), physics(shared.v));
    if (result[1] || env.done) break;
  }
} else if (command === "driver") {
  const file = read(args[0]!), env = await makeEnv(file.kart ?? 1636), drive = driveByEdges(env);
  const driver = new Driver(new Policy(file), observe(env));
  env.reset(); driver.reset(); const ticks = [], observations = [], choices = [];
  for (let tick = 0; tick < 64 && !env.done; tick++) {
    const route = env.world.getRouteState(env.v);
    const keys = driver.beforeTick(env.v, route.section, route);
    assert.ok(driver.edges); observations.push(...driver.obs);
    choices.push([...driver.policy.choice, driver.policy.repeatChoice]);
    ticks.push({ edges: driver.edges!.map(e => ({ ...e })) });
    drive.edges = driver.edges!; env.step(keys); driver.afterTick(env.v);
    assert.equal(JSON.stringify(drive.held), JSON.stringify(Object.fromEntries(Object.entries(keys).filter(([k]) => !k.endsWith("Pulse")))));
  }
  assert.ok(choices.some(c => c[5]! > 0), "trained policy rollout must emit a real repeat down");
  write(args[1]!, { ticks, choices });
  const values = new Float32Array(observations); writeFileSync(args[2]!, Buffer.from(values.buffer));
  driver.reset(); env.reset();
  const route = env.world.getRouteState(env.v); driver.beforeTick(env.v, route.section, route);
  assert.deepEqual(Array.from(driver.obs), observations.slice(0, 176));
} else throw new Error("usage: test-repeat.mjs forward|fixture|driver ...");
console.log(JSON.stringify({ result: "PASS", command }));
