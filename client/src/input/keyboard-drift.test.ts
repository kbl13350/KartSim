import assert from "node:assert/strict";
import test, { type TestContext } from "node:test";
import { installShopTestDom } from "../shop/shop-test-dom";
import { DEFAULT_KEY_MAP, keyboardActionsForCode } from "./action-bindings";
import { DrivingAction, DrivingInputAccumulator, type DrivingInputEffect } from "./driving-input";
import { GameplayInputQueue } from "./gameplay-input-queue";

function keyboard(t: TestContext, keyMap = DEFAULT_KEY_MAP) {
  const dom = installShopTestDom();
  const queue = new GameplayInputQueue({ keyMap, resolveActions: keyboardActionsForCode,
    editableTarget: () => false });
  t.after(() => { queue.dispose(); dom.restore(); });
  const input = new DrivingInputAccumulator();
  return {
    queue, input,
    down: (key: string, flags?: Record<string, unknown>) => dom.key("keydown", key, flags),
    up: (key: string, flags?: Record<string, unknown>) => dom.key("keyup", key, flags),
    frame() {
      const { transitions, cancelled } = queue.drain();
      if (cancelled) input.cancel();
      const effects: DrivingInputEffect[] = [];
      input.dispatch(transitions.map(({ action, down }) => ({ action, down })),
        effect => effects.push(effect));
      return effects;
    },
  };
}

test("a short Shift tap keeps both edges and ignores repeat", t => {
  const { down, up, frame } = keyboard(t);
  down("ArrowUp");
  down("ArrowLeft");
  down("ShiftLeft");
  down("ShiftLeft", { repeat: true });
  up("ShiftLeft");
  assert.deepEqual(frame(), [{ kind: "forward-down" }, { kind: "drift-start", direction: 1 },
    { kind: "drift-stop", active: false }]);
  down("ShiftLeft", { repeat: true });
  assert.deepEqual(frame(), [{ kind: "drift-start", direction: 1 }]);
});

test("overlapping Shift keys and remapped steering keys hold until the last release", t => {
  const { down, up, frame, input } = keyboard(t, { ...DEFAULT_KEY_MAP, 11: 32 });
  down("ShiftLeft", { shiftKey: true });
  down("ShiftRight", { shiftKey: true });
  up("ShiftLeft", { shiftKey: true });
  assert.deepEqual(frame(), []);
  down("ArrowRight", { shiftKey: true });
  down("d", { shiftKey: true });
  up("ArrowRight", { shiftKey: true });
  assert.deepEqual(frame(), [{ kind: "drift-start", direction: -1 }]);
  assert.equal(input.snapshot().steer, -1);
  up("ShiftRight");
  assert.deepEqual(frame(), [{ kind: "drift-stop", active: false }]);
  up("d");
  frame();
  assert.equal(input.snapshot().steer, 0);
});

test("a fresh press of the same drift key recovers a lost keyup", t => {
  const { down, frame } = keyboard(t, { ...DEFAULT_KEY_MAP, 14: 46 });
  down("ArrowLeft");
  down("c");
  assert.deepEqual(frame(), [{ kind: "drift-start", direction: 1 }]);
  down("c");
  assert.deepEqual(frame(), [{ kind: "drift-stop", active: false },
    { kind: "drift-start", direction: 1 }]);
});

test("a confirmed unshifted turn clears stale Shift keys before steering", t => {
  const { down, frame, input } = keyboard(t);
  down("ShiftLeft", { shiftKey: true });
  down("ShiftRight", { shiftKey: true });
  frame();
  down("ArrowLeft", { shiftKey: false });
  assert.deepEqual(frame(), [{ kind: "drift-stop", active: false }]);
  assert.equal(input.snapshot().rawDriftHeld, false);
});

test("an unshifted turn keeps a remapped drift key held", t => {
  const { down, frame } = keyboard(t, { ...DEFAULT_KEY_MAP, 14: 46 });
  down("ShiftLeft", { shiftKey: true });
  down("c", { shiftKey: true });
  down("ArrowLeft", { shiftKey: false });
  assert.deepEqual(frame(), [{ kind: "drift-start", direction: 1 }]);
});

test("missing browser codes use arrow names and Shift location, respecting remaps", t => {
  const { down, up, frame } = keyboard(t, { ...DEFAULT_KEY_MAP, 4: 46 });
  assert.equal(down("ArrowRight", { code: "" }).defaultPrevented, true);
  assert.equal(down("Shift", { code: "Unidentified", location: 1 }).defaultPrevented, false);
  assert.deepEqual(frame(), []);
  assert.equal(down("Shift", { code: "", location: 2 }).defaultPrevented, true);
  assert.deepEqual(frame(), [{ kind: "drift-start", direction: -1 }]);
  up("Shift", { code: "Unidentified", location: 2 });
  assert.deepEqual(frame(), [{ kind: "drift-stop", active: false }]);
});

test("a shifted steering press recovers a missing Shift edge until the modifier clears", t => {
  const { down, up, frame, input } = keyboard(t);
  down("ArrowUp", { shiftKey: true });
  frame();
  assert.equal(input.snapshot().rawDriftHeld, false);
  down("ArrowLeft", { shiftKey: true });
  assert.deepEqual(frame(), [{ kind: "drift-start", direction: 1 }]);
  up("ShiftRight");
  assert.deepEqual(frame(), [{ kind: "drift-stop", active: false }]);
  assert.equal(input.snapshot().rawDriftHeld, false);
});

test("auto-repeat can report a lost Shift release without repeating the steering press", t => {
  const { down, frame } = keyboard(t);
  down("ArrowLeft", { shiftKey: true });
  frame();
  down("ArrowLeft", { shiftKey: false, repeat: true });
  assert.deepEqual(frame(), [{ kind: "drift-stop", active: false }]);
});

test("while turning, a repeat can carry both missing Shift edges without restarting steering", t => {
  const { down, queue, frame, input } = keyboard(t);
  down("ArrowRight");
  down("ArrowRight", { shiftKey: true, repeat: true });
  down("ArrowRight", { shiftKey: true, repeat: true });
  down("ArrowRight", { shiftKey: false, repeat: true });
  assert.deepEqual(frame(), [{ kind: "drift-start", direction: -1 },
    { kind: "drift-stop", active: false }]);
  assert.equal(input.snapshot().steer, -1);
  queue.cancelAll();
  down("ArrowRight", { shiftKey: true, repeat: true });
  assert.deepEqual(frame(), []);
  assert.equal(input.snapshot().rawDriftHeld, false);
});

test("a Shift modifier alone cannot identify which of two different actions was pressed", t => {
  const { down, frame } = keyboard(t, { ...DEFAULT_KEY_MAP, 14: 46 });
  down("ArrowLeft", { shiftKey: true });
  assert.deepEqual(frame(), []);
});

test("a delayed physical Shift takes over a modifier hold without another drift", t => {
  const { down, up, frame } = keyboard(t);
  down("ArrowRight", { shiftKey: true });
  down("ShiftRight", { shiftKey: true });
  assert.deepEqual(frame(), [{ kind: "drift-start", direction: -1 }]);
  up("ShiftRight");
  assert.deepEqual(frame(), [{ kind: "drift-stop", active: false }]);
});

test("touch still holds drift across keyboard releases and cancellation clears all holders", t => {
  const { down, up, queue, frame } = keyboard(t);
  down("ArrowLeft");
  queue.setTouchAction(DrivingAction.Drift, true);
  down("ShiftRight");
  down("ShiftLeft");
  up("ShiftLeft");
  up("ShiftRight");
  assert.deepEqual(frame(), [{ kind: "drift-start", direction: 1 }]);
  down("ShiftLeft");
  frame();
  queue.cancelAll();
  frame();
  down("ShiftRight", { shiftKey: true });
  down("ArrowRight", { shiftKey: true });
  assert.deepEqual(frame(), [{ kind: "drift-start", direction: -1 }]);
});

test("item routing still sees both physical Ctrl sources", t => {
  const { down, up, queue } = keyboard(t);
  down("ControlLeft");
  down("ControlRight");
  up("ControlLeft");
  up("ControlRight");
  assert.deepEqual(queue.drain().transitions.map(edge => [edge.source, edge.down]), [
    ["keyboard:ControlLeft", true], ["keyboard:ControlRight", true],
    ["keyboard:ControlLeft", false], ["keyboard:ControlRight", false],
  ]);
});
