import assert from "node:assert/strict";
import test from "node:test";

import { DEFAULT_KEY_MAP, keyboardActionsForCode } from "../input/action-bindings";
import { DrivingAction, DrivingInputAccumulator } from "../input/driving-input";
import { GameplayInputQueue } from "../input/gameplay-input-queue";
import { installShopTestDom } from "../shop/shop-test-dom";
import { renderRaceSession, type RaceSessionLifecycleHost } from "./race-session-lifecycle";
import { updateRaceSession, type RaceSessionUpdateHost } from "./race-session-update";

const states = { Ready: 1, Countdown: 2, Racing: 3, PostFinish: 4, Result: 5 };

/** A racing session whose clock, race events and collision marks the test sets. */
function session() {
  const events: string[] = [];
  const shown: Array<Record<string, unknown>> = [];
  const runtime = { physicsState: 0, collisionMotionHit: false, collisionMotionStrength: 0,
    landingMotionTrigger: false, landingShockAudioStrength: 0 };
  const motion = { collisionHit: false, collisionStrength: 0, landingTrigger: false };
  const tick = { now: 1000, actions: [] as Array<{ kind: string }>, hit: 0, landing: false };
  const host = {
    active: true, disposed: false, resultVisible: false, now: 0,
    runtime: {
      localPresentation: { motion },
      local: {
        physics: { runtime, consumeSpeedSlotReordered: () => false, hardCancelControls() {} },
        lifecycle: { state: states.Racing, countdownStep: 9 },
        cancelModeDrivingInput() {}, isStartBoosterWindow: () => false, boostGaugeFull: false,
      },
      update(nowMs: number) {
        events.push(`simulate ${nowMs}`);
        // Marked for one update only, as frame-update.ts does.
        runtime.collisionMotionHit = motion.collisionHit = tick.hit > 0;
        runtime.collisionMotionStrength = motion.collisionStrength = tick.hit;
        runtime.landingMotionTrigger = motion.landingTrigger = tick.landing;
        runtime.landingShockAudioStrength = tick.landing ? 0.5 : 0;
        return tick.actions;
      },
    },
    host: {
      input: { drain: () => ({ transitions: [], cancelled: false }), cancelAll() {} },
      autoForward: { cancel() {}, setRaceState() {}, dispatch() {},
        apply: <T>(snapshot: T) => snapshot, isActive: () => false },
      clientFramerate: { sample() {} }, touchControls: { setAutoForwardActive() {} },
      status() {},
    },
    controls: { cancel() {}, dispatch() {}, snapshot: () => ({}) },
    scene: {
      awardInput() {}, resultComplete: false,
      update(_renderer: unknown, nowMs: number, actions: Array<{ kind: string }>) {
        events.push(`scene ${nowMs}${actions.map(action => ` ${action.kind}`).join("")}`);
        shown.push({ ...runtime, motion: { ...motion } });
      },
      render(_renderer: unknown, nowMs: number) { events.push(`draw ${nowMs}`); },
    },
    requestLeave() { events.push("leave"); },
    fail(error: unknown) { throw error; },
  };
  const update = (now: number, set: Partial<typeof tick> = {}) => {
    Object.assign(tick, { actions: [], hit: 0, landing: false }, set, { now });
    updateRaceSession(host as unknown as RaceSessionUpdateHost,
      { nowMs: () => tick.now, lteKeyMap: undefined, states });
  };
  const draw = () => renderRaceSession(host as unknown as RaceSessionLifecycleHost);
  update(1000);
  draw();
  events.length = shown.length = 0;
  return { host, events, shown, update, draw };
}

test("the scene follows the race once per drawn frame, just before drawing", () => {
  const { events, update, draw } = session();
  for (const now of [1001, 1002, 1003]) update(now);
  draw();
  // The same millisecond again: the race did not advance, neither does the scene.
  draw();
  update(1004);
  draw();
  assert.deepEqual(events, ["simulate 1001", "simulate 1002", "simulate 1003", "scene 1003",
    "draw 1003", "draw 1003", "simulate 1004", "scene 1004", "draw 1004"]);
});

test("a multiplayer input burst advances the local controls in order but presents once", t => {
  const { host, update, draw, shown, events } = session();
  const dom = installShopTestDom();
  const queue = new GameplayInputQueue({ keyMap: DEFAULT_KEY_MAP,
    resolveActions: keyboardActionsForCode, editableTarget: () => false });
  t.after(() => { queue.dispose(); dom.restore(); });
  const controls = new DrivingInputAccumulator();
  const samples: number[] = [];
  Object.assign(host.host, { input: queue, clientFramerate: { sample(ms: number) { samples.push(ms); } } });
  Object.assign(host, { controls });
  const snapshots: number[][] = [];
  const original = host.runtime.update;
  host.runtime.update = ms => {
    snapshots.push([ms, controls.snapshot().steer, +controls.snapshot().rawDriftHeld]);
    return original(ms);
  };
  dom.key("keydown", "ArrowLeft", { timeStamp: 1004 });
  queue.setTouchAction(DrivingAction.Drift, true, 1005);
  queue.setTouchAction(DrivingAction.Drift, false, 1012);
  dom.key("keyup", "ArrowLeft", { timeStamp: 1013 });
  update(1033);
  draw();
  assert.deepEqual(snapshots, [[1003, 0, 0], [1004, 1, 0], [1005, 1, 1],
    [1011, 1, 1], [1012, 1, 0], [1013, 0, 0], [1033, 0, 0]]);
  assert.deepEqual(samples, [1033]);
  assert.equal(shown.length, 1);
  assert.deepEqual(events.slice(-2), ["scene 1033", "draw 1033"]);
});

test("race events and the result pages reach the scene in their own tick", () => {
  const { host, events, update, draw } = session();
  update(1001, { actions: [{ kind: "remote-finish" }] });
  draw();
  update(1002, { actions: [{ kind: "publish-result" }] });
  assert.equal(host.resultVisible, true);
  update(1003);
  host.scene.resultComplete = true;
  update(1004);
  assert.deepEqual(events, ["simulate 1001", "scene 1001 remote-finish", "draw 1001",
    "simulate 1002", "scene 1002 publish-result", "simulate 1003", "scene 1003",
    "simulate 1004", "scene 1004", "leave"]);
});

test("a collision or landing between two drawn frames is still shown, once", () => {
  const { shown, update, draw } = session();
  update(1001, { hit: 40 });
  update(1002, { hit: 25, landing: true });
  update(1003);
  draw();
  update(1004);
  draw();
  assert.deepEqual(shown, [
    { physicsState: 0, collisionMotionHit: true, collisionMotionStrength: 40,
      landingMotionTrigger: true, landingShockAudioStrength: 0.5,
      motion: { collisionHit: true, collisionStrength: 40, landingTrigger: true } },
    { physicsState: 0, collisionMotionHit: false, collisionMotionStrength: 0,
      landingMotionTrigger: false, landingShockAudioStrength: 0,
      motion: { collisionHit: false, collisionStrength: 0, landingTrigger: false } },
  ]);
});

test("a covered window that draws nothing still moves its scene every 100 ms", () => {
  const { events, update } = session();
  for (let now = 1010; now <= 1210; now += 10) update(now);
  assert.deepEqual(events.filter(event => event.startsWith("scene")), ["scene 1100", "scene 1200"]);
});
