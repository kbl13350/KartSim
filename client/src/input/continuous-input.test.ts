import assert from "node:assert/strict";
import test, { type TestContext } from "node:test";
import { createSpeedDriver } from "../driving/item-test-fixtures";
import { installShopTestDom } from "../shop/shop-test-dom";
import { actionBindings, DEFAULT_KEY_MAP, keyboardActionsForCode } from "./action-bindings";
import { DrivingAction as A, DrivingInputAccumulator, type DrivingInputEffect } from "./driving-input";
import { pressedGamepadControls, UNMAPPED_GAMEPAD_CONTROL } from "./gamepad-controls";
import { GamepadEdgePoller, mergeGamepadEdges } from "./gamepad-edges";
import { GameplayInputQueue } from "./gameplay-input-queue";

function controls(t: TestContext) {
  const dom = installShopTestDom();
  const queue = new GameplayInputQueue({ keyMap: DEFAULT_KEY_MAP, resolveActions: keyboardActionsForCode,
    editableTarget: () => false });
  t.after(() => { queue.dispose(); dom.restore(); });
  const pad = new GamepadEdgePoller({ pressedControls: pressedGamepadControls,
    bindings: actionBindings, unmappedControl: UNMAPPED_GAMEPAD_CONTROL });
  const map = [64, 65, 0, 1, 2, 5, 3, 4, 7, 8];
  const input = new DrivingInputAccumulator();
  return {
    input, queue, map,
    down: (code: string, shiftKey = false) => dom.key("keydown", code, { shiftKey }),
    up: (code: string, shiftKey = false) => dom.key("keyup", code, { shiftKey }),
    frame(axis = 0, ...pressed: number[]) {
      const { transitions, cancelled } = queue.drain();
      if (cancelled) { input.cancel(); pad.reset(); }
      const buttons = Array.from({ length: 12 }, (_, i) =>
        ({ pressed: pressed.includes(i), value: +pressed.includes(i) }));
      const gamepad = pad.poll([{ connected: true, axes: [axis], buttons }], map);
      const effects: DrivingInputEffect[] = [];
      input.dispatch(mergeGamepadEdges(transitions, gamepad).map(edge => ({ ...edge })), e => effects.push(e));
      return effects;
    },
  };
}

test("overlapping main and alternate pedals stay held in both release orders", t => {
  const { down, up, frame, input } = controls(t);
  for (const [pedal, main, alternate] of [
    ["forward", "ArrowUp", "Numpad8"], ["reverse", "ArrowDown", "Numpad2"],
  ] as const) {
    for (const [first, last] of [[main, alternate], [alternate, main]] as const) {
      down(main);
      assert.deepEqual(frame(), [{ kind: pedal + "-down" }]);
      down(alternate);
      assert.deepEqual(frame(), []);
      up(first);
      assert.deepEqual(frame(), []);
      assert.equal(input.snapshot()[pedal], 1);
      up(last);
      assert.deepEqual(frame(), [{ kind: pedal + "-up" }]);
      assert.equal(input.snapshot()[pedal], 0);
    }
  }
});

test("the final keyboard, touch or gamepad holder controls release, including after cancellation", t => {
  const { down, up, frame, input, queue, map } = controls(t);
  map[12] = 10; // Another pad throttle, alongside A.
  down("ArrowUp");
  down("ShiftLeft", true);
  queue.setTouchAction(A.Forward, true);
  assert.deepEqual(frame(0, 0, 2), [{ kind: "forward-down" }]);
  up("ArrowUp", true);
  assert.deepEqual(frame(0, 0, 10), []); // Release X while keyboard Shift remains held.
  queue.setTouchAction(A.Forward, false);
  down("ArrowLeft", true);
  assert.deepEqual(frame(0, 10), [{ kind: "drift-start", direction: 1 }]);
  assert.equal(input.snapshot().forward, 1);
  queue.setTouchAction(A.Drift, true);
  up("ShiftLeft");
  assert.deepEqual(frame(-1, 2), [{ kind: "forward-up" }]);
  queue.setTouchAction(A.Drift, false);
  up("ArrowLeft");
  assert.deepEqual(frame(-1, 2), []);
  assert.equal(input.snapshot().rawDriftHeld, true);
  assert.equal(input.snapshot().steer, 1);
  queue.cancelAll();
  assert.deepEqual(frame(), []);
  assert.equal(input.snapshot().steer, 0);
  assert.equal(input.snapshot().rawDriftHeld, false);
  assert.deepEqual(frame(1, 2), [{ kind: "drift-start", direction: -1 }]);
});

test("a sampled pad release cannot combine with a fresh keyboard turn or interrupt a pedal handoff", t => {
  const { down, up, frame, input } = controls(t);
  down("ArrowUp");
  frame(0, 2);
  up("ArrowUp");
  down("ArrowLeft");
  assert.deepEqual(frame(0, 0), [{ kind: "drift-stop", active: false }]);
  assert.equal(input.snapshot().forward, 1);
  down("ArrowUp");
  assert.deepEqual(frame(), []);
  assert.equal(input.snapshot().forward, 1);
  up("ArrowUp");
  down("ArrowUp");
  assert.deepEqual(frame(), [{ kind: "forward-up" }, { kind: "forward-down" }]);
});

test("a stick crossing centre releases the old direction first, without inventing Shift overlap", t => {
  const { frame } = controls(t);
  for (const side of [1, -1]) {
    frame(0, 2);
    assert.deepEqual(frame(side), [{ kind: "drift-stop", active: false }]);
    assert.deepEqual(frame(side, 2), [{ kind: "drift-start", direction: -side }]);
    assert.deepEqual(frame(-side, 2), [
      { kind: "drift-stop", active: true }, { kind: "drift-start", direction: side },
    ]);
    frame();
  }
});

test("a complete between-step turn and Shift tap leaves the next real drift available", () => {
  const driver = createSpeedDriver(1587);
  const input = new DrivingInputAccumulator();
  const { vehicle } = driver;
  const { runtime } = vehicle;
  const frame = (...keys: [number, boolean][]) => {
    const effects: DrivingInputEffect[] = [];
    input.dispatch(keys.map(([action, down]) => ({ action, down })), effect => {
      vehicle.handleDrivingCommand(effect, input.snapshot());
      effects.push(effect);
    });
    return effects;
  };
  const tap: [number, boolean][] = [
    [A.SteerRight, true], [A.Drift, true], [A.Drift, false], [A.SteerRight, false],
  ];
  frame([A.Forward, true]);
  driver.run(2400, input.snapshot(), 2);
  assert.deepEqual(frame(...tap).map(e => e.kind), ["drift-stop", "drift-stop"]);
  assert.deepEqual(input.getDriftEdgeMetadata(), { pressCount: 1, released: true });
  driver.run(258, input.snapshot(), 2);
  assert.equal(runtime.driftDecay, 0);
  assert.equal(runtime.triggerPhase, false);
  assert.deepEqual(frame(...tap.slice(0, 3)).map(e => e.kind), ["drift-start", "drift-stop"]);
  driver.run(96, input.snapshot(), 2);
  assert.ok(runtime.triggerPhase && runtime.driftDecay > 0);
  frame([A.SteerRight, false]);
  const decay = runtime.driftDecay;
  frame(...tap);
  assert.equal(runtime.driftDecay, decay);
  const commands: DrivingInputEffect[] = [];
  new DrivingInputAccumulator().dispatch(tap.map(([action, down]) => ({ action, down })),
    e => commands.push(e), "ai-v1");
  assert.deepEqual(commands.map(e => e.kind), ["drift-start", "drift-stop", "drift-stop"]);
});
