import assert from "node:assert/strict";
import test from "node:test";
import { DrivingAction } from "./driving-input";
import { savedWheelMode, wheelDelta, wheelDirection } from "./touch-steering-wheel";

test("wheel tracks signed arcs in screen coordinates including across the back seam", () => {
  const top = { x: 0, y: -1 }, right = { x: 1, y: 0 };
  assert.equal(wheelDelta(top, right), 90);
  assert.equal(wheelDelta(right, top), -90);
  const step = wheelDelta({ x: -50, y: 1 }, { x: -50, y: -1 });
  assert.ok(step > 2 && step < 3);
});

test("wheel has a dead zone and releases when the finger returns to centre", () => {
  const { SteerLeft: left, SteerRight: right } = DrivingAction;
  assert.equal(wheelDirection(-8, undefined), undefined);
  assert.equal(wheelDirection(-10, undefined), left);
  assert.equal(wheelDirection(-6, left), left);
  assert.equal(wheelDirection(-3, left), undefined);
  assert.equal(wheelDirection(10, left), right);
  assert.equal(wheelDirection(6, right), right);
  assert.equal(wheelDirection(0, right), undefined);
});

test("arrow buttons are the default and only an explicit wheel preference enables it", () => {
  const original = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  try {
    let value: string | null = null;
    Object.defineProperty(globalThis, "localStorage", { configurable: true, value: {
      getItem: (name: string) => name === "kartsim.touch-steering" ? value : null,
    } });
    assert.equal(savedWheelMode(), false);
    value = "bad";
    assert.equal(savedWheelMode(), false);
    value = "wheel";
    assert.equal(savedWheelMode(), true);
    value = "buttons";
    assert.equal(savedWheelMode(), false);
  } finally {
    if (original) Object.defineProperty(globalThis, "localStorage", original);
    else Reflect.deleteProperty(globalThis, "localStorage");
  }
});
