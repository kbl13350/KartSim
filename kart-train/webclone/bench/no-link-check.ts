// 禁止 Link (RlOptions.noLink, no-link.ts): the key rule by itself, then against the game's own key handling on a
// real track. The ground truth is taken where the game takes it: a "drift-start" command that arrives while 前进 is
// held and the kart's 小喷 is still waiting (runtime.driftLifecycleB50 > 0).
import assert from "node:assert/strict";
import { join } from "node:path";
import { KartEnv } from "./kartenv";
import { RlEnv, buildTrackInfo, type RlOptions } from "./kartrl";
import { encodeAction } from "./action-space";
import { LinkGuard, type LinkKeys } from "./no-link";
import { TELEMETRY_FIELDS } from "./race-telemetry";

const client = process.argv[2];
if (!client) throw Error("usage: no-link-check.mjs <client-directory>");

function seeded(seed: number): () => number {
  return () => { seed = (seed + 0x6D2B79F5) >>> 0; let t = seed; t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
const keys = (text: string): LinkKeys => ({ up: text.includes("u"), down: false, left: text.includes("l"), right: text.includes("r"),
  drift: text.includes("d"), boost: false, exceed: false });

// ---- the rule on keys alone: [wanted keys, 小喷 waiting] per decision -> the drift key really pressed
function run(forbid: boolean, steps: [string, boolean][]): { drift: boolean[]; links: number; blocked: number } {
  const guard = new LinkGuard(), drift: boolean[] = [];
  for (const [want, waiting] of steps) drift.push(guard.next(keys(want), waiting, forbid).drift);
  return { drift, links: guard.links, blocked: guard.blocked };
}
// The first drift of a corner, 前进 + direction + drift key with nothing waiting: untouched.
assert.deepEqual(run(true, [["u", false], ["uld", false], ["uld", false]]), { drift: [false, true, true], links: 0, blocked: 0 });
// Link: the drift ended, its 小喷 waits, 前进 never left the floor, and the next drift is asked for.
const link: [string, boolean][] = [["u", false], ["uld", false], ["ul", false], ["urd", true], ["urd", true], ["urd", false]];
assert.deepEqual(run(false, link), { drift: [false, true, false, true, true, true], links: 1, blocked: 0 }, "without the switch it is pressed, and counted");
assert.deepEqual(run(true, link), { drift: [false, true, false, false, false, true], links: 0, blocked: 2 },
  "with the switch the drift key stays up while the 小喷 waits, and goes down once it has lapsed");
// The ordinary 双喷 / 连喷: 前进 is let go before the next drift begins.
assert.deepEqual(run(true, [["u", false], ["uld", false], ["l", false], ["rd", true], ["urd", false]]),
  { drift: [false, true, false, true, true], links: 0, blocked: 0 });
// 前进 pressed on the very tick of the drift keys fires the 小喷 before the drift begins: not a Link.
assert.deepEqual(run(true, [["u", false], ["uld", false], ["l", false], ["urd", true]]), { drift: [false, true, false, true], links: 0, blocked: 0 });
// A drift key held through the end of a drift begins nothing new, whatever the directions do.
assert.deepEqual(run(true, [["uld", false], ["ud", true], ["urd", true], ["uld", true]]), { drift: [true, true, true, true], links: 0, blocked: 0 });
// The drift key with no direction would let a later direction begin a drift: it is not pressed under the switch...
assert.deepEqual(run(true, [["u", false], ["ud", true], ["uld", true], ["uld", false]]), { drift: [false, false, false, true], links: 0, blocked: 1 });
// ...and without the switch that later direction is seen as the Link start it is.
assert.deepEqual(run(false, [["u", false], ["ud", true], ["uld", true]]), { drift: [false, true, true], links: 1, blocked: 0 });
assert.deepEqual(run(false, [["u", false], ["ud", false], ["uld", false]]).links, 0, "nothing waiting: an ordinary start");

// ---- against the game: random driving on a real track
assert.equal(TELEMETRY_FIELDS[TELEMETRY_FIELDS.length - 1], "links");
const shared: any = new KartEnv({ track: join(client, "mine_R01-track.1s"), trackId: "mine_R01", param: "",
  laps: 2, kartItemId: 1636, speedGrade: 7, version: "国服" });
const info = buildTrackInfo(shared);
const make = (extra: Partial<RlOptions>, seed: number): any => new RlEnv(shared, info,
  { repeat: 1, maxSteps: 100000, officialProb: 0, rng: seeded(seed), finishAware: true, finishDriftGuard: false, flyingStart: true, ...extra });

/**
 * Counts the game's own Link starts in an environment: drift-start commands, as its key accumulator hands them to the
 * kart, that arrive while 前进 is held and the 小喷 is waiting. (The kart is made anew at every reset, so the count
 * is taken where the environment routes commands to whichever kart it has.)
 */
function watch(env: any): { links: number; starts: number } {
  const seen = { links: 0, starts: 0 }, route = env.route.bind(env);
  env.route = (effect: any) => {
    if (effect.kind === "drift-start") {
      seen.starts++;
      if (env.acc.snapshot().forward === 1 && env.v.runtime.driftLifecycleB50 > 0) seen.links++;
    }
    return route(effect);
  };
  return seen;
}

// Mostly 前进, a direction most of the time, the drift key coming and going: drifts end and begin again all the time.
function drive(env: any, decisions: number, seed: number, pressed?: LinkKeys[][]) {
  const draw = seeded(seed);
  let episode: LinkKeys[] = [];
  const total = { links: 0, blocked: 0, episodes: 0, telemetryLinks: 0, changed: 0 };
  const close = () => {
    total.links += env.link.links; total.blocked += env.link.blocked; total.episodes++;
    total.telemetryLinks += env.telemetry.values()[TELEMETRY_FIELDS.indexOf("links")]!;
    pressed?.push(episode); episode = [];
  };
  env.reset();
  for (let i = 0; i < decisions; i++) {
    const steer = draw() < 0.25 ? 0 : draw() < 0.5 ? 1 : 2, accel = draw() < 0.9 ? 1 : 0, drift = draw() < 0.45 ? 1 : 0;
    const action = encodeAction([steer, accel, drift, 0, 0]);
    const done = env.step(action)[1];
    if (env.lastAction !== action) total.changed++;
    if (done) { close(); env.reset(); }
  }
  close();
  return total;
}

const summary: string[] = [];
for (const repeat of [1, 2]) {
  // Off: nothing is changed, and every Link start the game saw is one the key rule counted.
  const off = make({ repeat }, 11), offSeen = watch(off.env);
  const offTotal = drive(off, 6000, 5);
  assert.ok(offSeen.links >= 20, `random driving made only ${offSeen.links} Link starts at repeat ${repeat}`);
  assert.equal(offTotal.links, offSeen.links, "the key rule and the game count the same Link starts");
  assert.equal(offTotal.telemetryLinks, offSeen.links, "and so does the race's 驾驶体检");
  assert.equal(offTotal.blocked, 0); assert.equal(offTotal.changed, 0);

  // On, the same wishes: the game never sees a Link start, and other drifts still begin.
  const on = make({ repeat, noLink: true }, 11), onSeen = watch(on.env);
  const onTotal = drive(on, 6000, 5);
  assert.equal(onSeen.links, 0, "with 禁止 Link the game gets no drift-start while the 小喷 waits and 前进 is held");
  assert.equal(onTotal.links, 0); assert.equal(onTotal.telemetryLinks, 0);
  // (A blocked start changes the race that follows, so the two runs do not meet the same number of Link starts.)
  assert.ok(onTotal.blocked >= 3 && onTotal.changed >= onTotal.blocked, `blocked ${onTotal.blocked}, changed ${onTotal.changed}`);
  assert.ok(onSeen.starts > 100, `drifts still begin: ${onSeen.starts}`);
  summary.push(`${repeat * 16} ms: ${offSeen.links} Link starts of ${offSeen.starts} drift starts without the switch, 0 of ${onSeen.starts} with it (${onTotal.blocked} kept out)`);
}

// ---- the keys that were let through are Link-free by themselves: pressed again without the guard, on another
// kart of the same track, they give the same race and the game still sees no Link start.
const guarded = make({ repeat: 1, noLink: true, officialProb: 1, flyingStart: false }, 3);
const pressedKeys: LinkKeys[] = [];
const stepGuarded = guarded.env.step.bind(guarded.env);
guarded.env.step = (held: LinkKeys) => { pressedKeys.push({ ...held }); return stepGuarded(held); };
guarded.reset(true);
const wish = seeded(9);
for (let i = 0; i < 1500 && !guarded.outcome; i++) {
  const steer = i < 150 ? 0 : wish() < 0.3 ? 0 : wish() < 0.5 ? 1 : 2, drift = i < 150 ? 0 : wish() < 0.45 ? 1 : 0;
  guarded.step(encodeAction([steer, 1, drift, 0, 0]));
}
assert.ok(pressedKeys.length >= 300 && guarded.link.blocked > 0, `a race with blocked Link starts: ${pressedKeys.length} ticks, ${guarded.link.blocked} blocked`);
const plain: any = new KartEnv({ track: "", param: "", laps: 2, share: shared });
plain.reset();
const plainSeen = watch(plain);
for (const held of pressedKeys) plain.step(held);
assert.equal(plainSeen.links, 0, "replayed without the guard, the keys hold no Link start");
const a = guarded.env.v.body.position, b = plain.v.body.position;
assert.ok(a.x === b.x && a.y === b.y && a.z === b.z, "and they drive the same race");

console.log(`PASS 禁止 Link: the key rule counts the game's own Link starts (${summary.join("; ")}); the keys let through replay Link-free without the guard`);
