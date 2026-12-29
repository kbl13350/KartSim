import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { createSpeedDriver } from "../driving/item-test-fixtures";
import { DrivingAction as A, DrivingInputAccumulator, type DrivingInputEffect } from "./driving-input";

// CN p3553, ordinary racing. Both input handlers (RVAs 0x44e5fd0 and 0x4a4bbc0)
// produced these same post-edge states and commands, before the vehicle's decay check.
type Edge = [number, number, number, number, number, number, number, "none" | "start" | "stop"];
const traces: Record<string, Edge[]> = JSON.parse(
  readFileSync(new URL("./quick-pull-cn.json", import.meta.url), "utf8"));

for (const [name, edges] of Object.entries(traces)) {
  test(`CN drift dispatch: ${name}`, () => {
    const input = new DrivingInputAccumulator();
    for (const [action, down, steer, left, right, shift, derived, command] of edges) {
      const effects: DrivingInputEffect[] = [];
      input.dispatch([{ action, down: !!down }], effect => effects.push(effect));
      const snapshot = input.snapshot();
      assert.deepEqual([snapshot.rawSteer, input.leftHeld, input.rightHeld,
        snapshot.rawDriftHeld, snapshot.derivedDriftHeld], [steer, !!left, !!right, !!shift, !!derived]);
      assert.deepEqual(effects, command === "start" ? [{ kind: "drift-start", direction: steer }]
        : command === "stop" ? [{ kind: "drift-stop", active: !!shift }] : []);
    }
  });
}

function drive() {
  const driver = createSpeedDriver(1587);
  const input = new DrivingInputAccumulator();
  const { vehicle } = driver;
  const key = (action: number, down = true) => input.dispatchOne({ action, down },
    command => vehicle.handleDrivingCommand(command, input.snapshot()));
  const advance = (ms: number) => driver.run(ms, input.snapshot(), 2);
  key(A.Forward);
  advance(2400);
  return { key, advance, input, vehicle, runtime: vehicle.runtime };
}

test("three quick pulls alternate on one Shift hold with real CN vehicle timers", () => {
  const { key, advance, input, runtime, vehicle } = drive();
  const { SteerLeft: left, SteerRight: right, Drift: shift } = A;
  for (const [turn, counter] of [[right, left], [left, right], [right, left]] as const) {
    key(turn);
    if (!input.rawDriftHeld) { advance(64); key(shift); }
    assert.ok(runtime.activeDrift && runtime.triggerPhase);
    advance(100);
    key(counter);
    assert.equal(vehicle.state.driftDirection, counter === left ? 1 : -1);
    advance(166);
    key(counter, false);
    assert.equal(runtime.activeDrift, false);
    assert.equal(runtime.triggerPhase, false);
    advance(50);
    key(turn, false);
    advance(364);
    assert.equal(runtime.driftDecay, 0);
  }
  key(shift, false);
  assert.deepEqual(input.getDriftEdgeMetadata(), { pressCount: 1, released: true });
});

test("an early Shift is neither queued nor consumed forever when a fresh direction follows", () => {
  const { key, advance, runtime } = drive();
  key(A.SteerRight);
  key(A.Drift);
  advance(266);
  key(A.Drift, false);
  key(A.SteerRight, false);
  advance(230);
  key(A.SteerLeft);
  key(A.Drift); // 496 ms after the first start
  assert.ok(runtime.driftDecay > 0 && !runtime.triggerPhase);
  advance(96);
  key(A.SteerRight); // still inside decay
  assert.ok(runtime.driftDecay > 0 && !runtime.triggerPhase);
  key(A.SteerRight, false);
  advance(10);
  assert.equal(runtime.driftDecay, 0);
  assert.equal(runtime.triggerPhase, false);
  key(A.SteerLeft); // already down
  key(A.Drift); // already down
  assert.equal(runtime.triggerPhase, false);
  key(A.SteerRight); // new press with Shift still held
  assert.ok(runtime.activeDrift && runtime.triggerPhase);
});

for (const [turn, counter] of [[A.SteerLeft, A.SteerRight], [A.SteerRight, A.SteerLeft]] as const) {
  test(`repeated same-side four-key pulls keep their head aligned, turn ${turn}`, () => {
    const driver = createSpeedDriver(1587);
    const { vehicle } = driver;
    const input = new DrivingInputAccumulator();
    const key = (action: number, down = true) => input.dispatch([{ action, down }],
      command => vehicle.handleDrivingCommand(command, input.snapshot()));
    const run = (ms: number) => driver.run(ms, input.snapshot(), 16);
    vehicle.startRaceBooster();
    key(A.Forward);
    run(1616);
    key(turn);
    run(64);
    for (let i = 0; i < 3; i++) {
      key(i ? turn : A.Drift);
      assert.ok(vehicle.runtime.triggerPhase);
      run(160);
      key(counter);
      assert.equal(!!input.snapshot().repeatedCountersteer, i > 0);
      assert.equal(input.snapshot().rawSteer, counter === A.SteerLeft ? 1 : -1);
      run(272);
      key(counter, false);
      assert.ok(!input.snapshot().repeatedCountersteer);
      run(48);
      key(turn, false);
      run(160);
      const r = vehicle.runtime;
      const slip = Math.atan2(r.localRightSpeed, r.localForwardSpeed) * 180 / Math.PI;
      assert.ok(Math.abs(slip) < 5, `pull ${i + 1} slip ${slip}`);
      assert.equal(r.driftDecay, 0);
      run(80);
    }
    key(A.Drift, false);
    assert.equal(input.driftPressCount, 1);
  });
}

test("a new Shift, a direction swap, braking, a reset or cancellation ends the repeated pull", () => {
  const input = new DrivingInputAccumulator();
  const key = (action: number, down = true) => input.dispatch([{ action, down }]);
  function chord() {
    key(A.Forward);
    key(A.Drift);
    key(A.SteerRight);
    key(A.SteerLeft);
  }
  function release() {
    key(A.SteerLeft, false);
    key(A.SteerRight, false);
  }
  for (const stop of [() => key(A.Drift, false), () => key(A.Forward, false),
    () => { key(A.Reverse); key(A.Reverse, false); }, () => key(A.Reset),
    () => input.cancel(), () => input.dispatch([], undefined, "ai-v1")]) {
    input.cancel();
    chord();
    assert.ok(!input.snapshot().repeatedCountersteer);
    release();
    chord();
    assert.ok(input.snapshot().repeatedCountersteer);
    stop();
    assert.ok(!input.snapshot().repeatedCountersteer);
    release();
    chord();
    assert.ok(!input.snapshot().repeatedCountersteer);
    release();
    key(A.SteerLeft);
    key(A.SteerRight);
    assert.ok(!input.snapshot().repeatedCountersteer);
  }
});

test("touch can repeat a pull with the automatic pedal applied after input sampling", () => {
  const input = new DrivingInputAccumulator();
  const touch = (action: number, down = true) => input.dispatch([{ action, down, sourceKind: "touch" }]);
  touch(A.Forward);
  touch(A.Forward, false);
  touch(A.Drift);
  for (let i = 0; i < 2; i++) {
    touch(A.SteerRight);
    touch(A.SteerLeft);
    assert.equal(input.snapshot().forward, 0);
    assert.equal(!!input.snapshot().repeatedCountersteer, i > 0);
    touch(A.SteerLeft, false);
    touch(A.SteerRight, false);
  }
});
