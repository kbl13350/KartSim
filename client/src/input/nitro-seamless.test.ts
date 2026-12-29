import assert from "node:assert/strict";
import test from "node:test";
import { createSpeedDriver, throttleInput } from "../driving/item-test-fixtures";
import { NitroSeamlessQueue } from "./nitro-seamless";

function inBoost(kart: number, auto: boolean, mode: "manual" | "auto") {
  const driver = createSpeedDriver(kart, { dualBoosterEnabled: true });
  const { vehicle } = driver;
  const { runtime, tuning } = vehicle;
  const queue = new NitroSeamlessQueue();
  queue.setMode(mode);
  vehicle.setDualBoostAuto(auto, kart);
  driver.run(4000);
  runtime.speedSlots[0] = 6;
  runtime.speedSlots[1] = 6;
  const press = () => assert.equal(queue.press(vehicle, throttleInput, driver.nowMs), true);
  const run = (ms: number) => {
    for (let left = ms; left > 0; left -= 16) {
      queue.update(vehicle, driver.nowMs);
      driver.run(Math.min(left, 16));
    }
  };
  press();
  assert.equal(runtime.physicsState, 3);
  const middle = Math.round(tuning.normalBoosterTime *
    (tuning.dualBoosterTickMin + tuning.dualBoosterTickMax) / 200);
  return { runtime, queue, press, run, middle };
}

for (const mode of ["manual", "auto"] as const) {
  for (const kart of [1587, 1097]) {
    test(`${mode} nitro chaining still accepts the second Ctrl on kart ${kart}`, () => {
      // 1097 requires a real press even with the automatic dual-boost option on.
      const { runtime, queue, press, run, middle } = inBoost(kart, kart === 1097, mode);
      run(middle);
      assert.equal(runtime.dualBoosterState, kart === 1097 ? 7 : 8);
      press();
      assert.equal(runtime.dualBoosterState, 6);
      assert.equal(queue.buffered, false);
      run(600);
      assert.equal(runtime.physicsState, 10);
      assert.equal(runtime.resultBoosterCount, 1);
      assert.equal(runtime.speedSlots[0], 6);
    });
  }

  test(`${mode} seamless retries never turn an early Ctrl into a dual boost`, () => {
    const { runtime, press, run, middle } = inBoost(1587, false, mode);
    run(middle - 200);
    press();
    run(200);
    assert.equal(runtime.dualBoosterState, 8);
    run(600);
    assert.equal(runtime.physicsState, 3);
    assert.equal(runtime.resultBoosterCount, 1);
  });
}

test("Ctrl near the end of a boost still queues the next bottle for manual chaining", () => {
  const { runtime, queue, press, run } = inBoost(1587, false, "manual");
  run(runtime.stateRemainingMs - 100);
  press();
  assert.equal(queue.buffered, true);
  assert.equal(runtime.resultBoosterCount, 1);
  run(150);
  assert.equal(runtime.physicsState, 3);
  assert.equal(runtime.resultBoosterCount, 2);
});
