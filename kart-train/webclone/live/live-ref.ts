// Command-line check of the AI page's driver against the training environment, without a browser.
// Run from webclone/KartSim-src/client (live.py does it):
//   node live-ref.mjs <track.1s> <param.xml> <driver.json> <laps> <out-prefix>
// Race A: the trainer's own RlEnv, the exported network choosing the actions.
// Race B: a bare KartEnv driven the way the page drives the game (Driver + Observer, tick by tick).
// Exit code 1 unless both finish, B sees exactly the numbers A sees at every decision, and the times are equal.
// Writes <out-prefix>-obs.bin (what the driver saw in race A, float32) for the comparison with torch, and
// <out-prefix>-ref.json (its actions, and the kart after every tick of race B) for the comparison with the page.
import { readFileSync, writeFileSync } from "node:fs";
import { KartEnv } from "./kartenv";
import { RlEnv, OUTCOME, buildTrackInfo } from "./kartrl";
import { Policy } from "./live-policy";
import { Observer, buildLiveTrack } from "./live-observe";
import { Driver } from "./live-driver";
import { loadRailRegistry } from "./rail-config";

const [track, param, driverPath, lapsArg, prefix] = process.argv.slice(2);
if (!prefix) { console.error("usage: node live-ref.mjs <track.1s> <param.xml> <driver.json> <laps> <out-prefix>"); process.exit(2); }
const file = JSON.parse(readFileSync(driverPath!, "utf8")), laps = Number(lapsArg);
const policy = new Policy(file);
const OBS_DIM = file.obsDim;
if (OBS_DIM !== 82) throw new Error(`Driver observation size ${OBS_DIM} is obsolete; expected 82`);

const kart = file.kart ?? 0;
const railConfig = await loadRailRegistry(track!);
const shared = new KartEnv({ track: track!, trackId: track!.replace(/^.*[\\/]/, "").replace(/-track\.1s$/i, ""),
  param: param!, laps, kartItemId: kart, kartBuild: file.build || undefined, speedGrade: Number(file.speed ?? 7),
  version: String(file.speedVersion ?? "国服"), booster: Number(file.booster ?? (file.mode === "组队" ? 1 : 0)) === 1,
  railConfig });
const info = buildTrackInfo(shared);
// the limits of the trainer's timed race (train.py: eval_env)
const maxSteps = Math.trunc(300 / (file.repeat * 0.016));
const rl = new RlEnv(shared, info, { repeat: file.repeat, maxSteps, officialProb: 1, rng: () => 0,
  finishAware: true, finishDriftGuard: file.finishDriftGuard === true, noLink: file.noLink === true });

const seen: Float32Array[] = [], actions: number[] = [], policyActions: number[] = [];
let obs = rl.reset(true), done = 0;
while (!done) {
  seen.push(obs.slice());
  const rawAction = policy.act(obs);
  policyActions.push(rawAction);
  done = rl.step(rawAction)[1];
  actions.push(rl.lastAction);  // what the environment really drove with: after the finish drift guard and the Link guard
}
const outcomeA = Object.keys(OUTCOME)[rl.outcome]!;
const secondsA = rl.outcome === OUTCOME.finished ? rl.raceMs / 1000 : rl.steps * file.repeat * 0.016;
console.log(`RESULT training environment: outcome=${outcomeA} time=${secondsA.toFixed(3)} s decisions=${actions.length}`);

const env = new KartEnv({ track: "", param: "", laps, share: shared });
const driver = new Driver(policy, new Observer(shared.world.surface,
  buildLiveTrack(shared.road.sections, shared.world.surface, shared.trackId, shared.road.firstSection),
  OBS_DIM, laps, file.finishDriftGuard === true));
env.reset(); driver.reset();
const rowOf = (v: any, action: number): number[] => {
  const p = v.body.position, u = v.body.linearVelocity;
  return [p.x, p.y, p.z, u.x, u.y, u.z, v.state.boostGauge, v.state.nitro, v.runtime.physicsState, v.runtime.animationSlot, action];
};
const start = rowOf(env.v, 0);
// The page requires the real kart to match these tuning values before takeover.
const tuning = Object.fromEntries(Object.entries(env.v.tuning as Record<string, unknown>)
  .filter(([, value]) => typeof value === "boolean" || (typeof value === "number" && Number.isFinite(value))));
// what the game takes from the kart model and the environment has as numbers (kartenv.ts): the collision box and
// the lengths of the transform clips. The page rejects mismatching resource configuration.
const { rawHalfWidth, rawHalfLength, scaleX, scaleY, rawHeight } = env.v.collisionShape;
const { autoChargeLowSpeed, transformTime, isTransformAutoCharge } = env.profile.visual;
const rules = { shape: { rawHalfWidth, rawHalfLength, scaleX, scaleY, rawHeight }, clipMs: env.profile.clipMs,
  visual: { autoChargeLowSpeed, transformTime, isTransformAutoCharge } };
const trace: number[][] = [];
let compared = 0, differing = 0, largest = 0, firstDifference = "", otherKeys = 0, outcomeB = "", msB = 0;
for (let tick = 0; tick < maxSteps * file.repeat; tick++) {
  const v = env.v;
  const route = env.world.getRouteState(v);
  const keys = driver.beforeTick(v, route.section, route);
  if (tick % file.repeat === 0) {
    const k = tick / file.repeat, want = seen[k], got = driver.observer.obs;
    if (!want) { firstDifference ||= `race B is still running at decision ${k}, after race A ended`; break; }
    compared++;
    for (let i = 0; i < OBS_DIM; i++) {
      if (Object.is(want[i], got[i])) continue;
      differing++;
      largest = Math.max(largest, Math.abs(want[i]! - got[i]!));
      firstDifference ||= `decision ${k}, value ${i}: training ${want[i]}, page ${got[i]}`;
    }
    if (driver.action !== actions[k]) { otherKeys++; firstDifference ||= `decision ${k}: action ${actions[k]} in training, ${driver.action} from the page driver`; }
  }
  const o = env.step(keys);
  driver.afterTick(v);
  trace.push(rowOf(v, driver.action));
  if (o.done) { outcomeB = o.done; msB = o.raceMs; break; }
}
console.log(`RESULT page driver: outcome=${outcomeB || "running"} time=${(msB / 1000).toFixed(3)} s ticks=${trace.length}; ` +
  `${compared} decisions compared with training: ${differing} of ${compared * OBS_DIM} observed values differ` +
  `${differing ? ` (largest difference ${largest})` : ""}, ${otherKeys} decisions pressed other keys`);
if (firstDifference) console.log(`RESULT first difference: ${firstDifference}`);

const flat = new Float32Array(seen.length * OBS_DIM);
seen.forEach((row, k) => flat.set(row, k * OBS_DIM));
writeFileSync(`${prefix}-obs.bin`, Buffer.from(flat.buffer));
writeFileSync(`${prefix}-ref.json`, JSON.stringify({
  track: file.track, kart, source: file.source, laps, repeat: file.repeat, tickMs: file.tickMs,
  ...(file.noLink ? { noLink: true } : {}),
  outcome: outcomeA, seconds: secondsA, actions, policyActions, tuning, rules, start,
  columns: ["x", "y", "z", "vx", "vy", "vz", "gauge", "boosters", "physicsState", "animationSlot", "action"], ticks: trace,
}));
const same = rl.outcome === OUTCOME.finished && outcomeB === "finished" && msB === rl.raceMs && !differing && !otherKeys &&
  compared === actions.length;
console.log(`RESULT ${same ? "same" : "DIFFERENT"}`);
process.exit(same ? 0 : 1);
