import assert from "node:assert/strict";
import test, { type TestContext } from "node:test";
import { createSpeedDriver } from "../driving/item-test-fixtures";
import { installShopTestDom } from "../shop/shop-test-dom";
import { updateTimeAttackStage, type TimeAttackUpdateDependencies,
  type TimeAttackUpdateStage } from "../timeattack/stage-update";
import { DEFAULT_KEY_MAP, keyboardActionsForCode } from "./action-bindings";
import { DrivingAction as A, DrivingInputAccumulator } from "./driving-input";
import { GameplayInputQueue } from "./gameplay-input-queue";

function controls(t: TestContext) {
  const dom = installShopTestDom();
  const queue = new GameplayInputQueue({ keyMap: DEFAULT_KEY_MAP,
    resolveActions: keyboardActionsForCode, editableTarget: () => false });
  t.after(() => { queue.dispose(); dom.restore(); });
  return { dom, queue };
}

test("a whole turn and Shift tap between frames reaches the tyres at its original times", t => {
  const { dom, queue } = controls(t);
  dom.key("keydown", "ArrowRight", { timeStamp: 1003.4 });
  queue.setTouchAction(A.Drift, true, 1003.9);
  queue.setTouchAction(A.Drift, false, 1006.1);
  dom.key("keyup", "ArrowRight", { timeStamp: 1008.8 });
  const input = new DrivingInputAccumulator();
  const commands: Array<[number, string]> = [];
  const ticks: number[][] = [];
  queue.replayBefore(1000, 1033, ms => {
    input.dispatch(queue.drain().transitions.map(edge => ({ ...edge })), cmd => commands.push([ms, cmd.kind]));
    ticks.push([ms, input.snapshot().steer, +input.snapshot().rawDriftHeld, queue.keyboardRecordCount]);
    return true;
  });
  assert.deepEqual(ticks, [
    [1002, 0, 0, 2], [1003, -1, 1, 1], [1005, -1, 1, 1], [1006, -1, 0, 1],
    [1007, -1, 0, 1], [1008, 0, 0, 0],
  ]);
  assert.deepEqual(commands, [[1003, "drift-start"], [1006, "drift-stop"], [1008, "drift-stop"]]);
  assert.deepEqual(queue.drain(), { transitions: [], cancelled: false });
});

test("cancel, a suspended clock, and an interrupted tick do not replay stale controls", t => {
  const { queue } = controls(t);
  queue.setTouchAction(A.Drift, true, 1040);
  queue.cancelAll();
  queue.replayBefore(1000, 1050, () => assert.fail("cancelled edge"));
  assert.equal(queue.drain().cancelled, true);
  queue.setTouchAction(A.Drift, true, 1100);
  queue.replayBefore(1050, 1600, () => assert.fail("would bypass the 500 ms physics cap"));
  assert.equal(queue.drain().transitions.length, 1);
  queue.setTouchAction(A.Drift, false, 1610);
  assert.throws(() => queue.replayBefore(1600, 1611, () => { throw Error("stop"); }), /stop/);
  assert.equal(queue.replaying, false);
  assert.equal(queue.drain().transitions[0]?.down, false);
});

test("time attack uses raw event times with a pause offset and never replays across resume", t => {
  const { queue } = controls(t);
  const run = (previousEffective: number) => {
    queue.cancelAll();
    queue.drain();
    queue.setTouchAction(A.Drift, true, 1010);
    queue.setTouchAction(A.Drift, false, 1015);
    const ticks: number[][] = [];
    const roads: number[] = [];
    const shell = { started: true, halted: false };
    const host = {
      shell, input: queue, presentationClockMs: 1000, frameTimeSeconds: 0.033,
      session: { lifecycle: { phase: 2, effectiveTime: (raw: number) => raw - 400 } },
      getTrack: () => ({ updateMovingRoads: (ms: number) => roads.push(ms) }),
      getPhysics() {}, nitroSeamless: { update() {} },
    };
    const stage = { host, milliseconds: 1000, effectiveNowMs: previousEffective,
      updateDriving(ms: number) {
        ticks.push([ms, ...queue.drain().transitions.map(edge => +edge.down)]);
        if (ms === 1033) shell.started = false;
      },
    } as unknown as TimeAttackUpdateStage;
    updateTimeAttackStage(stage, { nowMs: 1033 }, { racingPhase: 2 } as TimeAttackUpdateDependencies);
    assert.equal(host.presentationClockMs, 1033);
    return { ticks, roads };
  };
  assert.deepEqual(run(600), { ticks: [[1009], [1010, 1], [1014], [1015, 0], [1033]],
    roads: [609, 610, 614, 615, 633] });
  assert.deepEqual(run(620), { ticks: [[1033, 1, 0]], roads: [633] });
});

test("608 ms alternating drifts clear CN decay at each frame rate, early starts stay rejected", t => {
  const { dom, queue } = controls(t);
  function run(fps: number, gap: number) {
    queue.cancelAll();
    queue.drain();
    const driver = createSpeedDriver(1587);
    const input = new DrivingInputAccumulator();
    input.dispatch([{ action: A.Forward, down: true }]);
    driver.run(2400, input.snapshot(), 2);
    const { vehicle } = driver;
    const start = driver.nowMs + 87;
    const keys: [number, string, boolean][] = [[start - 64, "ArrowRight", true], [start, "ShiftLeft", true]];
    for (const [i, side] of ["Right", "Left", "Right"].entries()) {
      const at = start + i * gap;
      const counter = side === "Right" ? "ArrowLeft" : "ArrowRight";
      if (i) keys.push([at, "Arrow" + side, true]);
      keys.push([at + 96, counter, true], [at + 256, counter, false], [at + 304, "Arrow" + side, false]);
    }
    const accepted: number[] = [];
    let drifts = 0;
    const advance = (tick: number) => {
      const drifting = vehicle.state.drifting;
      input.dispatch(queue.drain().transitions.map(edge => ({ ...edge })), cmd => {
        const wasActive = vehicle.runtime.activeDrift;
        vehicle.handleDrivingCommand(cmd, input.snapshot());
        if (!wasActive && vehicle.runtime.activeDrift) accepted.push(tick - start);
      });
      const dt = tick - driver.nowMs;
      driver.run(dt, input.snapshot(), dt);
      if (!drifting && vehicle.state.drifting) drifts++;
      return true;
    };
    const anchor = driver.nowMs;
    for (let frame = 1; keys.length; frame++) {
      const now = anchor + Math.floor(frame * 1000 / fps);
      while (keys.length && keys[0]![0] <= now) {
        const [timeStamp, code, down] = keys.shift()!;
        dom.key(down ? "keydown" : "keyup", code, { timeStamp, shiftKey: timeStamp >= start });
      }
      queue.replayBefore(driver.nowMs, now, advance);
      advance(now);
    }
    return { accepted, drifts };
  }
  for (const fps of [24, 30, 60, 90, 120, 144, 240, 1000]) {
    assert.deepEqual(run(fps, 608), { accepted: [0, 608, 1216], drifts: 3 }, String(fps));
    assert.deepEqual(run(fps, 496), { accepted: [0, 992], drifts: 2 }, String(fps));
  }
});
