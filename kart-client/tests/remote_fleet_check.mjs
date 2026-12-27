/**
 * Feeds the same made-up motion frames of seven racers to the web client's RemoteFleet and to the C# one and compares,
 * for every picture, where the karts are drawn, where they can be hit, whether they show, and who is sent a frame.
 * Then the same for what racers do to each other's driving (catching up, slipstream) and the colours of a room's drivers.
 *
 *     node tests/remote_fleet_check.mjs
 *
 * Needs Unity (its .NET SDK compiles the C# side) and Node 22.18 or newer. The road is a flat stretch, a ramp and a bridge over the flat part.
 */
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url)), client = process.env.KART_WEB_CLIENT ?? join(here, "../../client");
const unity = process.env.UNITY_CONTENTS ?? "/Applications/Unity/Hub/Editor/6000.6.7f1/Unity.app/Contents";

registerHooks({
  resolve: (name, context, next) => next(name.startsWith(".") && !/\.[a-z]+$/.test(name) ? `${name}.ts` : name, context),
  load(url, context, next) {
    if (!url.endsWith("/remote-fleet.ts")) return next(url, context);
    // Node only strips types; this one constructor parameter is also a field.
    const source = readFileSync(fileURLToPath(url), "utf8").replace(/private readonly deps: RemoteFleetDependencies\) \{/,
      "deps: RemoteFleetDependencies) {\n    (this as any).deps = deps;");
    return { format: "module-typescript", source, shortCircuit: true };
  },
});
const { RemoteFleet } = await import(join(client, "src/multiplayer/remote-fleet.ts"));
const { RacePeerCadence } = await import(join(client, "src/multiplayer/race-peer-cadence.ts"));

// ---- the road, in the web's frame: triangles, wound upwards

const quad = (x0, x1, z0, z1, height) => {
  const p = (x, z) => [x, height(x), z];
  return [[p(x0, z0), p(x0, z1), p(x1, z1)], [p(x0, z0), p(x1, z1), p(x1, z0)]];
};
const road = [...quad(-400, 60, -200, 200, () => 0), ...quad(60, 100, -200, 200, x => (x - 60) * 0.3), ...quad(100, 500, -200, 200, () => 12),
  ...quad(-60, 40, -30, 30, () => 5.5)].map(([a, b, c]) => {
  const u = b.map((v, i) => v - a[i]), v = c.map((w, i) => w - a[i]);
  return { a, u, v, n: [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]] };
});
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
function rayQuery(origin, movement) {
  const o = [origin.x, origin.y, origin.z], d = [movement.x, movement.y, movement.z];
  let best = Infinity, hit;
  for (const { a, u, v, n } of road) {
    const p = cross(d, v), det = dot(u, p);
    if (Math.abs(det) < 1e-12) continue;
    const s = o.map((value, i) => value - a[i]), q = cross(s, u);
    const f = dot(s, p) / det, g = dot(d, q) / det, t = dot(v, q) / det;
    if (f < 0 || g < 0 || f + g > 1 || t < 0 || t > 1 || t >= best) continue;
    best = t;
    hit = { point: { x: o[0] + d[0] * t, y: o[1] + d[1] * t, z: o[2] + d[2] * t }, normal: { x: n[0], y: n[1], z: n[2] } };
  }
  return hit;
}

// ---- seven racers driving about, and what arrives of it

let seed = 20261224;
const random = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };
const f32 = Math.fround, offsetMs = 4294967296 * 400 - 47_000.375, duration = 60_000, begin = 10_000;
const racers = Array.from({ length: 7 }, (_, i) => ({
  playerId: `p${i + 1}`, slot: i + 1, special: i === 5 ? 7 : 0, mass: f32(90 + 5 * i), halfWidth: f32(0.6 + 0.05 * i), halfLength: f32(0.9 + 0.05 * i),
  x: -120 + 20 * i, z: -40 + 13 * i, y: 0, vy: 0, heading: 0.2 * i, speed: 15 + 5 * i, turn: 0, sequence: (4294967290 + i * 3) >>> 0, next: begin + 9 * i, left: i === 6 ? begin + 30_000 : Infinity,
}));
const height = (x, z, y) => x < 60 ? (x > -60 && x < 40 && Math.abs(z) < 30 && y > 4 ? 5.5 : 0) : x < 100 ? (x - 60) * 0.3 : 12;
const arrivals = [];
for (let now = begin; now < begin + duration; now += 8) {
  for (const r of racers) {
    if (random() < 0.01) r.turn = (random() - 0.5) * 3;
    if (random() < 0.002) { r.vy = 6; }
    // A wall: the speed is gone at once, and a frame of this moment has the hit's torque.
    const hit = random() < 0.002;
    r.speed = hit ? 3 : Math.min(r.speed + 0.1, 10 + 5 * r.slot);
    if (hit) r.next = now;
    const back = Math.hypot(r.x, r.z) > 170 ? 1.5 : 0, before = { vx: r.vx ?? 0, vz: r.vz ?? 0, vy: r.vy };
    r.heading += (r.turn + back) * 0.008;
    r.vx = -Math.sin(r.heading) * r.speed; r.vz = -Math.cos(r.heading) * r.speed;
    r.x += r.vx * 0.008; r.z += r.vz * 0.008;
    const ground = height(r.x, r.z, r.y), floating = r.y > ground + 0.02 || r.vy > 0;
    if (floating) { r.vy -= 20 * 0.008; r.y += r.vy * 0.008; }
    if (r.y <= ground) { r.vy = 0; r.y = ground; }
    if (now < r.next) continue;
    r.next = now + 64 * (1 + (random() < 0.3 ? 1 : 0) + (random() < 0.05 ? 6 : 0) + (random() < 0.003 ? 90 : 0));
    if (now > r.left) continue;
    r.sequence = (r.sequence + 1) >>> 0;
    const reset = random() < 0.01 ? now : r.reset && now - r.reset < 2200 ? r.reset : undefined;
    if (reset === now) { r.x += 30 * (random() - 0.5); }
    r.reset = reset;
    const half = r.heading / 2 + (random() < 0.005 ? 1.3 : 0), lean = (random() - 0.5) * 0.1;
    // The web's y up becomes the wire's z up: a turn about y stays one about z.
    const q = [Math.cos(half) * Math.cos(lean), Math.sin(lean) * Math.cos(half), Math.sin(lean) * Math.sin(half), Math.sin(half) * Math.cos(lean)];
    const tick = (Math.trunc(now + offsetMs) + (random() < 0.002 ? 2600 : 0)) >>> 0;
    const finished = r.slot === 2 && now > begin + 50_000;
    arrivals.push({
      at: now + 15 + random() * 40 + (random() < 0.03 ? 150 : 0), playerId: r.playerId, slot: r.slot, sequence: r.sequence, tick,
      position: [r.x, -r.z, r.y + (random() - 0.5) * 0.1].map(f32), rotation: q.map(f32), velocity: [r.vx, -r.vz, floating ? r.vy : 0].map(f32),
      angular: [0, 0, r.turn + back].map(f32),
      force: [(r.vx - before.vx) / 0.008, -(r.vz - before.vz) / 0.008, floating ? -20 : 0].map(v => f32(v * r.mass)), torque: [random() - 0.5, random() - 0.5, hit ? 9000 : (random() - 0.5) * 20].map(f32),
      distance: now * 0.02 + r.slot, lap: 1, finishMs: finished ? 50_123 : null, resetTick: reset === undefined ? null : Math.trunc(reset + offsetMs) >>> 0,
      active: random() > 0.02, scaleX: 1, scaleY: f32(0.9), scale: r.slot === 3 ? [f32(1.6), 1, f32(1.6)] : [1, 1, 1], motionMode: r.slot === 4 && random() < 0.05 ? 1 : 0,
    });
  }
}
arrivals.sort((a, b) => a.at - b.at);
// Pictures at an uneven pace, with one long pause; the start and the end are locked.
const pictures = [];
for (let now = begin - 500; now < begin + duration + 7_000; now += 5 + random() * 25 + (random() < 0.002 ? 700 : 0))
  pictures.push({ now, locked: now < begin + 1_000 || now > begin + duration + 6_000, held: random() < 0.01, mode: random() < 0.01 ? 1 : 0,
    own: [Math.cos(now / 9000) * 120, Math.sin(now / 9000) * 80, 0].map(f32), loaded: now > begin + 2_000 ? 7 : 6, gone: now > begin + 40_000 });

// ---- the web's side

const ids = ["me", ...racers.map(r => r.playerId)], roomId = "room", raceId = "race";
const equipment = special => ({ itemIds: Array.from({ length: 80 }, (_, i) => i === 12 ? special : 0) });
let now = 0, deliver;
const cadence = new RacePeerCadence({ raceId, gameplay: "ordinary", roster: [{ playerId: "me", slot: 0, equipment: equipment(0) }, ...racers.map(r => ({ ...r, equipment: equipment(r.special) }))] }, "me", false);
cadence.everyBeat = true;  // as active-race-coordinator.ts does
const fleet = new RemoteFleet({ roomId, raceId, participants: [{ playerId: "me", slot: 0, remoteParameters: { mass: 100 } },
  ...racers.map(r => ({ playerId: r.playerId, slot: r.slot, remoteParameters: { mass: r.mass, halfWidth: r.halfWidth, halfLength: r.halfLength } }))] },
{ roomId, raceId, playerId: "me", subscribeMotion: listener => { deliver = listener; return () => {}; } }, () => now, error => { throw error; }, cadence, {
  createPresentation: () => ({ receive() {}, consume() {} }), createGiant() {}, validateGiantState: () => true,
  newerSequence: (sequence, previous) => { const ahead = (sequence - previous) >>> 0; return ahead > 0 && ahead < 0x80000000; },
  resetVisible: elapsed => Math.floor(elapsed / 100) % 2 === 0,
});
fleet.bindClock({ offsetMs });
fleet.groundTrack = { rayQuery };
const vec = v => [v.x, v.y, v.z], expected = [];
let next = 0;
for (const picture of pictures) {
  while (next < arrivals.length && arrivals[next].at <= picture.now) {
    const a = arrivals[next++];
    now = a.at;
    deliver({ roomId, raceId, playerId: a.playerId, sequence: a.sequence, payload: {
      kind: "kinematic", flags: [0, 0], tick: a.tick, position: a.position, quaternion: a.rotation, linearVelocity: a.velocity, angularVelocity: a.angular,
      vector5C: a.force, vector68: a.torque, collision: { active: a.active, scaleX: a.scaleX, scaleY: a.scaleY }, visualScale: { x: a.scale[0], y: a.scale[1], z: a.scale[2] },
      raceProgress: { distance: a.distance, lap: a.lap, ...(a.finishMs !== null && { finishElapsedMs: a.finishMs }) },
      ...(a.resetTick !== null && { resetStartedAt: a.resetTick }), routing: { motionMode: a.motionMode, observedSlot: a.slot },
    } });
  }
  now = picture.now;
  const room = { roomId, phase: picture.loaded === 7 ? "racing" : "loading", race: { raceId, loadedIds: ids.slice(0, picture.loaded + 1) },
    members: ids.filter(id => id !== "p5" || !picture.gone).map(playerId => ({ playerId, slot: ids.indexOf(playerId) })) };
  fleet.updateRoom(room); cadence.updateRoom(room);
  fleet.update(now, { bypass: false, locked: picture.locked });
  const fresh = new Set(), bodies = {};
  fleet.forEachFreshRacePeer(now, id => fresh.add(id));
  fleet.forEachCollisionBody(null, (body, _, id) => { bodies[id] = [...vec(body.position), ...body.rotation.flatMap(vec), ...vec(body.velocity), ...vec(body.angularVelocity), body.scaleX, body.scaleY]; });
  const web = p => ({ x: p[0], y: p[2], z: -p[1] });
  const mask = cadence.select(Math.trunc(now), picture.mode, picture.held, web(picture.own), id => fleet.copyWebPose(id)?.position, () => false);
  expected.push({ mask, karts: racers.map(({ playerId: id }) => {
    const pose = fleet.copyWebPose(id);
    return { pose: pose ? [...vec(pose.position), ...vec(pose.right), ...vec(pose.up), ...vec(pose.forward)] : null, shown: fleet.presentationVisible(id, now),
      fresh: fresh.has(id) && pose !== undefined, body: bodies[id] ?? null, silent: fleet.rankDisconnected(id), distance: fleet.raceProgress(id)?.distance ?? -1 };
  }) });
}

// ---- catching up, slipstream, colours

const scales = await import(join(client, "src/multiplayer/race-driving-scales.ts")), { individualRiderDye } = await import(join(client, "src/multiplayer/individual-rider-colors.ts"));
const chance = (n => () => ((n = Math.imul(n ^ n >>> 15, n | 1) + 0x6d2b79f5 | 0) >>> 0) / 2 ** 32)(77);
const rules = { catching: [], draft: { tickMs: 1500, factor: 1.35, steps: [] }, rooms: [] }, rulesExpected = { catching: [], draft: [], rooms: [] };
for (let i = 0; i < 2000; i++) {
  const own = chance() < 0.05 ? -1 : chance() * 3000, others = Array.from({ length: chance() * 7 | 0 }, () => own + (chance() - 0.4) * [10, 400, 3000][chance() * 3 | 0]);
  const peers = others.map(distance => ({ progress: { distance } })), { drag, steering } = scales.computeCatchupScales(own, peers);
  rules.catching.push({ own, others });
  rulesExpected.catching.push([drag, steering, scales.chargerDurationScale(own, peers) ?? null]);
}
const boost = new scales.SlipstreamBoost();
for (let i = 0, now = 1000, own = 0, side = 0; i < 20000; i++, now += 16) {
  // One kart ahead drives a wavy line, the own one follows it closely, beside it, or too far off; a second one is there at times.
  const speed = 120 + 100 * Math.sin(i / 900), way = i * 0.7, line = z => 8 * Math.sin(z / 90);
  if (i % 700 === 0) { own = 6 + chance() * 60; side = chance() < 0.3 ? 9 : chance() * 5; }
  const at = z => ({ x: line(z), y: 0, z }), forward = z => { const d = (line(z + 0.1) - line(z - 0.1)) / 0.2, l = Math.hypot(d, 1); return { x: d / l, y: 0, z: 1 / l }; };
  const peers = [{ playerId: "a", position: at(way), forward: forward(way) }];
  if (i % 3000 > 2000) peers.push({ playerId: "b", position: at(way + 25), forward: forward(way + 25) });
  const position = at(way - own); position.x += side;
  const held = i % 2500 > 2400;
  rules.draft.steps.push({ now, speed, held, position: vec(position), peers: peers.map(peer => ({ id: peer.playerId, position: vec(peer.position), forward: vec(peer.forward) })) });
  rulesExpected.draft.push([boost.update(now, position, speed, peers, rules.draft.tickMs, rules.draft.factor, held), boost.presentationVisible, boost.hudActive]);
}
for (let i = 0; i < 300; i++) {
  const roomId = Array.from({ length: 8 + i % 30 }, () => (chance() * 36 | 0).toString(36)).join("");
  rules.rooms.push(roomId);
  rulesExpected.rooms.push(Array.from({ length: 8 }, (_, slot) => individualRiderDye({ roomId, mode: "individual" }, slot)));
}

// ---- the C# side

const work = mkdtempSync(join(tmpdir(), "remote-fleet-")), scripts = join(here, "../Unity/Assets/Scripts");
writeFileSync(join(work, "input.json"), JSON.stringify({ offsetMs, racers, arrivals, pictures, road, rules }));
const sdk = join(unity, "Resources/Scripting/DotNetSdk"), dotnet = join(sdk, "dotnet"), engine = join(unity, "../../PlaybackEngines/MacStandaloneSupport/Variations/mono/Managed");
const ask = (...args) => execFileSync(dotnet, args, { encoding: "utf8", maxBuffer: 1 << 28 });
const version = ask("--list-sdks").match(/^(\S+)/)[1], runtime = ask("--list-runtimes").match(/Microsoft\.NETCore\.App (\S+) \[(.+)\]/);
const references = [...["System.Runtime", "System.Private.CoreLib", "System.Collections", "System.Linq", "System.Console", "System.Runtime.InteropServices", "System.Runtime.Extensions", "System.Linq.Expressions", "netstandard"]
  .map(name => join(runtime[2], runtime[1], `${name}.dll`)), join(engine, "UnityEngine.CoreModule.dll"), join(engine, "UnityEngine.MathematicsModule.dll"), join(unity, "Resources/Scripting/Managed/Newtonsoft.Json.dll")];
const out = join(work, "check.dll");
try {
  ask(join(sdk, "sdk", version, "Roslyn/bincore/csc.dll"), "-nologo", "-unsafe+", "-nostdlib", "-langversion:preview", "-optimize", "-nowarn:CS0649,CS0169,CS0067", `-out:${out}`, ...references.map(path => `-r:${path}`),
    join(here, "RemoteFleetCheck.cs"), ...["../Base/Native.cs", "Online/RemoteFleetMotion.cs", "Online/RemoteFleet.cs", "Online/MultiRaceRules.cs", "Online/RacePhysics.cs", "Online/RacePhysicsModes.cs", "Online/Contract.cs", "KartPhysics.cs", "TrackState.cs"].map(name => join(scripts, name)));
} catch (error) { console.error(error.stdout); process.exit(1); }
writeFileSync(join(work, "check.runtimeconfig.json"), JSON.stringify({ runtimeOptions: { tfm: "net8.0", framework: { name: "Microsoft.NETCore.App", version: runtime[1] } } }));
for (const path of references.slice(-3)) writeFileSync(join(work, path.split("/").pop()), readFileSync(path));
const { pictures: got, rules: gotRules } = JSON.parse(ask(out, join(work, "input.json")));

// ---- compare

let poses = 0, bodies = 0, wrong = 0, farthest = 0, mostTurned = 0, farthestBody = 0;
const differs = (what, picture, kart, a, b) => { if (wrong++ < 10) console.log(`picture ${picture}, kart ${kart}: ${what} is ${JSON.stringify(b)}, the web has ${JSON.stringify(a)}`); };
expected.forEach((want, i) => {
  const have = got[i];
  if (want.mask !== have.mask) differs("the recipients", i, "-", want.mask, have.mask);
  want.karts.forEach((kart, k) => {
    const mine = have.karts[k];
    for (const key of ["shown", "fresh", "silent", "distance"]) if (kart[key] !== mine[key]) differs(key, i, k + 1, kart[key], mine[key]);
    if (!kart.pose !== !mine.pose || !kart.body !== !mine.body) return differs("pose or body", i, k + 1, kart, mine);
    if (kart.pose) {
      poses++;
      farthest = Math.max(farthest, Math.hypot(...kart.pose.slice(0, 3).map((v, j) => v - mine.pose[j])));
      mostTurned = Math.max(mostTurned, ...kart.pose.slice(3).map((v, j) => Math.abs(v - mine.pose[j + 3])));
    }
    if (kart.body) { bodies++; farthestBody = Math.max(farthestBody, ...kart.body.map((v, j) => Math.abs(v - mine.body[j]))); }
  });
});
console.log(`${arrivals.length} frames, ${pictures.length} pictures: ${poses} drawn poses at most ${farthest.toExponential(2)} m and ${mostTurned.toExponential(2)} (axis) apart, ` +
  `${bodies} bodies at most ${farthestBody.toExponential(2)} apart, ${wrong} other differences`);
for (const part of Object.keys(rulesExpected)) {
  const off = rulesExpected[part].map((want, i) => [want].flat().every((value, k) => { const mine = [gotRules[part][i]].flat()[k]; return value === mine || Math.abs(value - mine) < 1e-6 && value !== null; })).filter(same => !same).length;
  wrong += off;
  console.log(`${part}: ${rulesExpected[part].length} compared, ${off} different`);
}
console.log(`a slipstream was seen in ${rulesExpected.draft.filter(([, gathering]) => gathering).length} steps and pushed in ${rulesExpected.draft.filter(([push]) => push > 1).length}`);
process.exit(wrong || !(farthest < 1e-4) || !(mostTurned < 1e-4) || !(farthestBody < 1e-4) || !poses || !bodies ? 1 : 0);
