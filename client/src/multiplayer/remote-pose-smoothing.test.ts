import assert from "node:assert/strict";
import test from "node:test";

import { matrixFromQuaternion, quaternionFromMatrix } from "../driving/orientation-math";
import type { RailMatrix } from "../driving/rail-frame";
import { RemoteFleet, type MotionPacket } from "./remote-fleet";
import { MAX_BLEND_MS, MIN_BLEND_MS, RemotePoseSmoother, SNAP_DISTANCE } from "./remote-pose-smoothing";

type Vector = [number, number, number];

const yaw = (radians: number): RailMatrix =>
  matrixFromQuaternion({ w: Math.cos(radians / 2), x: 0, y: 0, z: Math.sin(radians / 2) });
const yawOf = (matrix: RailMatrix): number => {
  const q = quaternionFromMatrix(matrix);
  return 2 * Math.atan2(q.z, q.w);
};
const raw = (position: Vector, velocity: Vector = [10, 0, 0], heading = 0) =>
  ({ position, velocity, rotation: yaw(heading) });
const distance = (a: Vector, b: Vector) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);

test("without a re-anchor the smoother passes the raw pose through untouched", () => {
  const smoother = new RemotePoseSmoother();
  const first = raw([0, 0, 0]);
  assert.equal(smoother.observe(first, 1_000, true), smoother.displayed);
  assert.equal(smoother.displayed!.position, first.position);
  assert.equal(smoother.displayed!.rotation, first.rotation);
  const second = raw([0.16, 0, 0]);
  smoother.observe(second, 1_016, false);
  assert.equal(smoother.displayed!.position, second.position);
  assert.equal(smoother.blending, false);
});

test("a small correction at a re-anchor is blended out instead of jumping", () => {
  const smoother = new RemotePoseSmoother();
  // Drawn so far: a kart at 10 m/s along x, re-anchored at t=1000.
  smoother.observe(raw([0, 0, 0]), 1_000, true);
  smoother.observe(raw([0.16, 0, 0]), 1_016, false);
  smoother.observe(raw([0.32, 0, 0]), 1_032, false);
  // The next packet says the kart is 0.8 m further ahead and 0.3 m to the side.
  const reanchorPosition: Vector = [0.48 + 0.8, 0.3, 0];
  smoother.observe(raw(reanchorPosition), 1_048, true);
  assert.equal(smoother.blending, true);
  // The drawn kart keeps gliding from where it was (0.32 + 0.16) instead of jumping to 1.28.
  assert.ok(distance(smoother.displayed!.position, [0.48, 0, 0]) < 1e-9,
    `drawn at ${smoother.displayed!.position}`);
  let previous = smoother.displayed!.position;
  let previousOffset = distance(previous, reanchorPosition);
  let time = 1_048;
  for (let frame = 1; frame <= 8; frame++) {
    time += 16;
    const rawPosition: Vector = [reanchorPosition[0] + 0.16 * frame, 0.3, 0];
    smoother.observe(raw(rawPosition), time, false);
    const drawn = smoother.displayed!.position;
    const step = distance(drawn, previous);
    // Each frame moves at most the raw 16 cm plus the offset share bled out (≤ 0.85 m / ~6 frames).
    assert.ok(step > 0.1 && step < 0.5, `frame ${frame} moved ${step}`);
    const offset = distance(drawn, rawPosition);
    assert.ok(offset <= previousOffset + 1e-9, `frame ${frame} offset ${offset} grew`);
    previous = drawn;
    previousOffset = offset;
  }
  // Blend time is MIN_BLEND_MS for a 48 ms gap; by now the drawn pose is the prediction.
  assert.ok(time - 1_048 >= MIN_BLEND_MS);
  assert.equal(smoother.blending, false);
  assert.equal(previousOffset, 0);
});

test("a teleport-sized correction snaps at once", () => {
  const smoother = new RemotePoseSmoother();
  smoother.observe(raw([0, 0, 0]), 1_000, true);
  smoother.observe(raw([0.16, 0, 0]), 1_016, false);
  const far = raw([0.32 + SNAP_DISTANCE + 1, 0, 0]);
  smoother.observe(far, 1_032, true);
  assert.equal(smoother.blending, false);
  assert.equal(smoother.displayed!.position, far.position);
});

test("a kart that hit a wall while its packet was predicted glides back; a warp still snaps", () => {
  // 50 m/s; the old packet was the only news for 400 ms, so 20 m of the correction can be a crash.
  const crashed = (away: number, predictedMs: number) => {
    const smoother = new RemotePoseSmoother();
    smoother.observe(raw([0, 0, 0], [50, 0, 0]), 1_000, true);
    smoother.observe(raw([0.8, 0, 0], [50, 0, 0]), 1_016, false);
    smoother.observe(raw([1.6 - away, 0, 0], [0, 0, 0]), 1_032, true, false, undefined, predictedMs);
    return smoother;
  };
  const glide = crashed(18, 400);
  assert.equal(glide.blending, true);
  let previous = glide.displayed!.position, time = 1_032;
  assert.ok(distance(previous, [1.6, 0, 0]) < 1e-9, `drawn at ${previous}`);
  while (glide.blending) {
    glide.observe(raw([1.6 - 18, 0, 0], [0, 0, 0]), time += 16, false);
    assert.ok(distance(glide.displayed!.position, previous) < 1.2, `jumped to ${glide.displayed!.position} at ${time}`);
    previous = glide.displayed!.position;
  }
  // 18 m take the longest blend, not the 100 ms of a small correction.
  assert.ok(time - 1_032 >= 288 && time - 1_032 <= MAX_BLEND_MS + 16, `${time - 1_032} ms`);
  assert.deepEqual(previous, [1.6 - 18, 0, 0]);
  assert.equal(crashed(18, 0).blending, false, "a reset is shown at once");
  assert.equal(crashed(40, 400).blending, false, "farther than the kart can drive");
  assert.equal(crashed(80, 60_000).blending, false, "a long silence does not stretch the reach further");
});

test("a new correction is measured without the part that is still being blended out", () => {
  const smoother = new RemotePoseSmoother();
  smoother.observe(raw([0, 0, 0], [0, 0, 0]), 1_000, true);
  smoother.observe(raw([7, 0, 0], [0, 0, 0]), 1_016, true);
  assert.equal(smoother.blending, true);
  smoother.observe(raw([13, 0, 0], [0, 0, 0]), 1_017, true);
  assert.equal(smoother.blending, true, "two corrections of 7 and 6 m are no teleport of 13 m");
  // One ms of the original 7 m / 175 ms correction has elapsed.
  assert.ok(distance(smoother.displayed!.position, [0.04, 0, 0]) < 1e-9);
});

test("rotation corrections glide to the predicted heading", () => {
  const smoother = new RemotePoseSmoother();
  smoother.observe(raw([0, 0, 0], [0, 0, 0], 0), 1_000, true);
  smoother.observe(raw([0, 0, 0], [0, 0, 0], 0), 1_016, false);
  const turned = 20 * Math.PI / 180;
  smoother.observe(raw([0, 0, 0], [0, 0, 0], turned), 1_032, true);
  assert.ok(Math.abs(yawOf(smoother.displayed!.rotation)) < 1e-6, "still drawn at the old heading");
  let previous = 0;
  for (let time = 1_048; time <= 1_032 + MIN_BLEND_MS + 16; time += 16) {
    smoother.observe(raw([0, 0, 0], [0, 0, 0], turned), time, false);
    const heading = yawOf(smoother.displayed!.rotation);
    assert.ok(heading >= previous - 1e-9 && heading <= turned + 1e-6, `heading ${heading} at ${time}`);
    previous = heading;
  }
  assert.ok(Math.abs(previous - turned) < 1e-6, `ended at ${previous}`);
});

test("locked or bypassed frames draw the raw pose and forget the blend", () => {
  const smoother = new RemotePoseSmoother();
  smoother.observe(raw([0, 0, 0]), 1_000, true);
  smoother.observe(raw([0.16, 0, 0]), 1_016, false);
  smoother.observe(raw([1.5, 0, 0]), 1_032, true);
  assert.equal(smoother.blending, true);
  const locked = raw([1.66, 0, 0]);
  smoother.observe(locked, 1_048, false, true);
  assert.equal(smoother.blending, false);
  assert.equal(smoother.displayed!.position, locked.position);
  assert.equal(smoother.observe(undefined, 1_064, false), undefined);
  assert.equal(smoother.displayed, undefined);
});

const BASE = 100_000, MASS = 2;
const moving = { bypass: false, locked: false };
function race(now: () => number, opponents = ["peer"]) {
  let receive!: (packet: MotionPacket) => void;
  const fleet = new RemoteFleet(
    { roomId: "room", raceId: "race", participants: ["me", ...opponents].map((playerId, slot) =>
      ({ playerId, slot, remoteParameters: { mass: MASS } })) },
    { roomId: "room", raceId: "race", playerId: "me",
      subscribeMotion: listener => { receive = listener; return () => {}; } },
    now, error => { throw error; }, undefined,
    { createPresentation: () => ({ receive() {}, consume() { return undefined; } }),
      createGiant: () => { throw new Error("no giants"); },
      validateGiantState: () => true,
      newerSequence: (sequence, previous) => sequence > previous,
      resetVisible: () => true });
  fleet.bindClock({ offsetMs: 0 });
  return { fleet, receive };
}

function packet(ms: number, x: number, speed: number, playerId = "peer", angle = 0): MotionPacket {
  return { roomId: "room", raceId: "race", playerId, sequence: ms + 1, payload: {
    kind: "kinematic", tick: BASE + ms, flags: [1, 0],
    position: [x, 0, 0], quaternion: [Math.cos(angle / 2), 0, 0, Math.sin(angle / 2)],
    linearVelocity: [speed, 0, 0], angularVelocity: [0, 0, 0],
    vector5C: [0, 0, 0], vector68: [0, 0, 0], collision: { active: true },
  } };
}

test("a redraw between packet arrival and simulation retains the last pose", () => {
  let now = BASE;
  const { fleet, receive } = race(() => now);
  receive(packet(0, 120, 60));
  fleet.update(now, moving);
  const before = fleet.copyWebPose("peer");
  assert.equal(before?.position.x, 120);
  now += 64;
  receive(packet(64, 123.84, 60));
  assert.deepEqual(fleet.copyWebPose("peer"), before);
  fleet.update(now, moving);
  assert.equal(fleet.copyWebPose("peer")!.position.x, 123.84);
  fleet.dispose();
});

test("the first draw after a wall rebound follows the new velocity, even mid-correction", () => {
  for (const axis of [1, -1]) {
    let now = BASE;
    const { fleet, receive } = race(() => now);
    receive(packet(0, 0, axis * 70));
    for (let t = 0; t <= 128; t += 16) {
      now = BASE + t;
      if (t === 64) receive(packet(t, axis * 4.4, axis * 70));
      fleet.update(now, moving);
    }
    const x = () => axis * fleet.copyWebPose("peer")!.position.x;
    let before = x();
    now += 2;
    receive(packet(128, axis * 6.9, axis * -30));
    for (let t = 144; t <= 640; t += 16) {
      now = BASE + t;
      const real = 6.9 - (t - 128) * 0.03;
      if (t % 64 === 0) receive(packet(t, axis * real, axis * -30));
      fleet.update(now, moving);
      const step = x() - before;
      assert.ok(step < 0 && step > -1.5, `rebound t=${t}, step=${step}`);
      before = x();
    }
    assert.ok(Math.abs(before - (6.9 - 512 * 0.03)) < 0.01);
    fleet.dispose();
  }
});

test("a long gap slows the picture without extending the collision prediction or an old fall", () => {
  let now = BASE;
  const { fleet, receive } = race(() => now);
  const first = packet(0, 0, 30);
  first.payload.linearVelocity = [30, 40, -5];
  receive(first);
  const at = (ms: number) => {
    now = BASE + ms;
    fleet.update(now, moving);
    return fleet.copyWebPose("peer")!.position;
  };
  for (let t = 0; t < 600; t += 16) at(t);
  const boundary = at(600);
  const body = fleet.remotes.get("peer")!.motion;
  const collision = body.copyPose();
  let last = boundary, previousStep = 5;
  for (let t = 700; t <= 3000; t += 100) {
    const drawn = at(t);
    const step = Math.hypot(drawn.x - last.x, drawn.z - last.z);
    assert.ok(step > 0 && step < previousStep, `at ${t} ms: moved ${step} m`);
    assert.equal(drawn.y, boundary.y);
    assert.deepEqual(body.copyPose(), collision);
    previousStep = step;
    last = drawn;
  }
  assert.ok(Math.abs(last.x - boundary.x - 24) < 1e-5);
  assert.ok(Math.abs(last.z - boundary.z + 32) < 1e-5);
  assert.deepEqual(at(4000), last);
  assert.deepEqual(at(5500), last);
  assert.equal(body.active, false);
  fleet.dispose();
});

test("long gaps on a straight resume smoothly, including the first picture of the new packet", () => {
  for (const gap of [640, 768, 1024, 1216, 1472, 1600, 1664, 1792, 2048]) {
    let now = BASE;
    const { fleet, receive } = race(() => now);
    let previous: number | undefined;
    for (let t = 64; t <= gap + 1600; t += 16) {
      now = BASE + t;
      const ms = t - 64;
      if (ms === 0 || (ms >= gap && ms % 64 === 0)) receive(packet(ms, ms * 0.05, 50));
      fleet.update(now, moving);
      const x = fleet.copyWebPose("peer")!.position.x;
      if (previous !== undefined) {
        const step = x - previous;
        assert.ok(step > 0.08 && step < 1.8, `gap ${gap}, t=${t}, step=${step}`);
        if (ms === gap) assert.ok(step < 0.8, "first correction keeps the coasting speed");
      }
      previous = x;
    }
    assert.ok(Math.abs(previous! - (gap + 1600) * 0.05) < 0.001);
    fleet.dispose();
  }
});

test("warp detection uses the packet interval even past the visual stop", () => {
  for (const [gap, target, reset, snap] of [
    [2048, 102.4, true, true], [2048, 180, false, true],
    [3200, 160, false, false], [4096, 204.8, false, false],
  ] as const) {
    let now = BASE;
    const { fleet, receive } = race(() => now);
    receive(packet(0, 0, 50));
    for (let t = 0; t < gap; t += 16) {
      now = BASE + t;
      fleet.update(now, moving);
    }
    const before = fleet.copyWebPose("peer")!.position.x;
    const fresh = packet(gap, target, 50);
    if (reset) fresh.payload.resetStartedAt = BASE + gap;
    now = BASE + gap;
    receive(fresh);
    fleet.update(now, moving);
    const x = fleet.copyWebPose("peer")!.position.x;
    if (snap) assert.equal(x, target);
    else assert.ok(Math.abs(x - before) < 1, `gap ${gap} snapped ${x - before} m`);
    fleet.dispose();
  }
});

test("transport delay cannot turn a short-interval warp into plausible driving", () => {
  let now = BASE;
  const { fleet, receive } = race(() => now);
  receive(packet(0, 0, 50));
  for (let t = 0; t < 2048; t += 16) {
    now = BASE + t;
    fleet.update(now, moving);
  }
  // Only 64 ms separate the samples, though we waited two seconds for the second.
  now = BASE + 2048;
  receive(packet(64, 80, 0));
  fleet.update(now, moving);
  assert.equal(fleet.copyWebPose("peer")!.position.x, 80);
  assert.equal(fleet.remotes.get("peer")!.smoother.blending, false);
  fleet.dispose();
});

test("a late reset or a warp cuts immediately; the next draw never reuses a stale velocity", () => {
  for (const reset of [true, false]) {
    let now = BASE;
    const { fleet, receive } = race(() => now);
    receive(packet(0, 0, 50));
    for (let ms = 0; ms < 1024; ms += 16) {
      now = BASE + ms;
      fleet.update(now, moving);
    }
    now = BASE + 1024;
    const target = reset ? 35 : 250;
    const next = packet(1024, target, 0);
    if (reset) next.payload.resetStartedAt = BASE + 1024;
    receive(next);
    fleet.update(now, moving);
    assert.equal(fleet.copyWebPose("peer")!.position.x, target);
    fleet.update(now += 16, moving);
    assert.equal(fleet.copyWebPose("peer")!.position.x, target);
    fleet.dispose();
  }
});

test("eight racers: a lost burst, a spin or a rebound never snaps the kart across the viewer", () => {
  const peers = Array.from({ length: 7 }, (_, index) => String(index));
  let now = BASE;
  const { fleet, receive } = race(() => now, peers);
  const last = new Map<string, number>();
  for (let t = 64; t <= 2400; t += 16) {
    now = BASE + t;
    // The last sample before the stall is at x=30.72. The next arrives 320 ms later.
    if (t % 64 === 0 && (t <= 576 || t >= 896)) {
      const ms = t - 64;
      for (const [i, id] of peers.entries()) {
        const speed = ms <= 512 ? 60 : i === 0 ? -35 : 0;
        const x = ms <= 512 ? ms * 0.06 : 30.72 + (ms - 512) * speed / 1000;
        receive(packet(ms, x, speed, id, ms <= 512 ? 0 : i * Math.PI / 6));
      }
    }
    fleet.update(now, moving);
    for (const id of peers) {
      const x = fleet.copyWebPose(id)!.position.x;
      if (last.has(id)) assert.ok(Math.abs(x - last.get(id)!) < 1.6, `peer ${id} at ${t}: ${last.get(id)} -> ${x}`);
      last.set(id, x);
    }
    if (t === 896) {
      // The physics body is already at the wall while the picture is catching up.
      assert.equal(fleet.remotes.get("6")!.motion.position[0], Math.fround(30.72));
      assert.ok(last.get("6")! > 50);
      assert.ok(fleet.copyWebPose("6")!.right.x < -0.99, "the heading has changed");
    }
  }
  assert.ok(Math.abs(last.get("6")! - 30.72) < 0.001);
  assert.ok(Math.abs(last.get("0")! - (30.72 - 35 * 1.888)) < 0.001);
  fleet.dispose();
});

test("the correction converges even with a new packet on every picture", () => {
  let now = BASE;
  const { fleet, receive } = race(() => now);
  for (let t = 0; t <= 1024; t += 64) {
    now = BASE + t;
    receive(packet(t, t === 0 ? 0 : 4, 0, "peer", t === 0 ? 0 : Math.PI / 3));
    fleet.update(now, moving);
  }
  const drawn = fleet.copyWebPose("peer")!;
  assert.ok(Math.abs(drawn.position.x - 4) < 0.001);
  assert.ok(Math.abs(drawn.right.x - 0.5) < 0.001);
  fleet.dispose();
});

test("queued samples arriving every 32 ms after a 450 ms stall keep a parallel kart alongside", () => {
  let now = BASE, next = 0;
  const { fleet, receive } = race(() => now);
  for (let t = 80; t < 2200; t += 16) {
    now = BASE + t;
    while (next + 80 <= t && (next < 512 || t >= 512 + 80 + 450 + (next - 512) / 2)) {
      receive(packet(next, next * 0.06, 60));
      next += 64;
    }
    fleet.update(now, moving);
    const x = fleet.copyWebPose("peer")!.position.x;
    assert.ok(Math.abs(x - t * 0.06) < 0.001, `at ${t} ms, offset ${x - t * 0.06} m`);
  }
  fleet.dispose();
});

test("a marked reset or a real warp still moves immediately, even during a correction", () => {
  let now = BASE;
  const { fleet, receive } = race(() => now);
  for (const [ms, x] of [[0, 0], [64, 6], [128, 8], [192, 100]] as const) {
    now = BASE + ms;
    const sample = packet(ms, x, 0);
    if (ms === 128) sample.payload.resetStartedAt = BASE + ms;
    receive(sample);
    fleet.update(now, moving);
    assert.equal(fleet.copyWebPose("peer")!.position.x, ms === 64 ? 0 : x);
  }
  fleet.dispose();
});

test("resuming a paused client never advances a stale velocity through the whole pause", () => {
  let now = BASE;
  const { fleet, receive } = race(() => now);
  receive(packet(0, 0, 60));
  fleet.update(now, moving);
  now += 4_000;
  receive(packet(4_000, 5, 0));
  fleet.update(now, moving);
  assert.equal(fleet.copyWebPose("peer")!.position.x, 5);
  fleet.dispose();
});

/**
 * A kart circling at 50 m/s whose 64 ms packets arrive with 10–50 ms of
 * latency jitter and a 30 ms clock offset between the two clients: the
 * release prediction jumps at every packet; the drawn pose must not.
 */
test("remote fleet draws a jittery high-speed peer without visible jumps", () => {
  const SPEED = 50, RADIUS = 100, OMEGA = SPEED / RADIUS, CLOCK_SKEW = 30;
  let seed = 7;
  const random = () => { seed = (seed * 1_103_515_245 + 12_345) % 2_147_483_648; return seed / 2_147_483_648; };
  let now = BASE;
  const { fleet, receive } = race(() => now);
  fleet.groundTrack = {
    rayQuery(origin, movement) {
      const fraction = -origin.y / movement.y;
      if (!Number.isFinite(fraction) || fraction < 0 || fraction > 1) return undefined;
      return { point: { x: origin.x + movement.x * fraction, y: 0,
        z: origin.z + movement.z * fraction }, normal: { x: 0, y: 1, z: 0 } };
    },
  };

  const sampleAt = (elapsedMs: number, sequence: number): MotionPacket => {
    const theta = OMEGA * elapsedMs / 1000;
    const heading = theta + Math.PI / 2;
    return { roomId: "room", raceId: "race", playerId: "peer", sequence, payload: {
      kind: "kinematic", tick: BASE + elapsedMs + CLOCK_SKEW, flags: [1, 0],
      position: [RADIUS * Math.cos(theta), RADIUS * Math.sin(theta), 0],
      quaternion: [Math.cos(heading / 2), 0, 0, Math.sin(heading / 2)],
      linearVelocity: [-SPEED * Math.sin(theta), SPEED * Math.cos(theta), 0],
      angularVelocity: [0, 0, OMEGA],
      vector5C: [-MASS * SPEED * OMEGA * Math.cos(theta), -MASS * SPEED * OMEGA * Math.sin(theta), 0],
      vector68: [0, 0, 0],
      collision: { active: true, scaleX: 1, scaleY: 1 },
    } };
  };
  const pending: { arrival: number; packet: MotionPacket }[] = [];
  for (let elapsed = 0, sequence = 1; elapsed <= 6_000; elapsed += 64, sequence++)
    pending.push({ arrival: elapsed + 10 + random() * 40, packet: sampleAt(elapsed, sequence) });

  const web = (pose: { position: { x: number; y: number; z: number } }) =>
    [pose.position.x, pose.position.y, pose.position.z] as Vector;
  let previousDrawn: Vector | undefined, previousRaw: Vector | undefined;
  let worstDrawn = 0, worstRaw = 0, frames = 0;
  for (let elapsed = 0; elapsed <= 6_000; elapsed += 16) {
    now = BASE + elapsed;
    while (pending.length && pending[0]!.arrival <= elapsed) receive(pending.shift()!.packet);
    fleet.update(now, { bypass: false, locked: false });
    const drawn = fleet.copyWebPose("peer");
    const rawPose = fleet.remotes.get("peer")!.motion.copyPose();
    if (!drawn || !rawPose || elapsed < 500) continue;
    const drawnNow = web(drawn);
    const rawNow: Vector = [rawPose.position[0], rawPose.position[2], -rawPose.position[1]];
    if (previousDrawn && previousRaw) {
      frames++;
      worstDrawn = Math.max(worstDrawn, Math.abs(distance(drawnNow, previousDrawn) / 0.016 - SPEED));
      worstRaw = Math.max(worstRaw, Math.abs(distance(rawNow, previousRaw) / 0.016 - SPEED));
    }
    previousDrawn = drawnNow;
    previousRaw = rawNow;
  }
  assert.ok(frames > 300);
  // The release prediction's frame-to-frame speed swings by tens of m/s at each packet.
  assert.ok(worstRaw > 25, `raw speed deviation ${worstRaw.toFixed(1)} m/s`);
  // The drawn kart stays within a few m/s of its true speed.
  if (process.env.SMOOTHING_REPORT) console.log(`raw ${worstRaw.toFixed(1)} m/s, drawn ${worstDrawn.toFixed(1)} m/s over ${frames} frames`);
  assert.ok(worstDrawn < 8, `drawn speed deviation ${worstDrawn.toFixed(1)} m/s (raw ${worstRaw.toFixed(1)})`);
  fleet.dispose();
});
