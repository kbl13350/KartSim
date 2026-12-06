import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { DrivingAction } from "../input/driving-input";
import { parseAIInput } from "../timeattack/ai-input-file";
import { AIKeyState } from "./ai-key-overlay";

const { Forward, SteerLeft, Drift, UseItemOrBooster } = DrivingAction;
const down = (action: number) => ({ action, down: true }), up = (action: number) => ({ action, down: false });

test("查看跑法的按键显示：按住的键亮着，松开就灭", () => {
  const state = new AIKeyState([[down(Forward)], [down(SteerLeft), down(Drift)], [], [up(Drift)], [up(SteerLeft)]]);
  state.advance(0);
  assert.equal(state.lit(Forward, 0), false, "nothing is pressed before the first tick is executed");
  state.advance(1);
  assert.equal(state.lit(Forward, 0), true);
  assert.equal(state.lit(SteerLeft, 0), false);
  state.advance(3);
  assert.deepEqual([Forward, SteerLeft, Drift].map(action => state.lit(action, 0)), [true, true, true]);
  state.advance(4);
  assert.deepEqual([Forward, SteerLeft, Drift].map(action => state.lit(action, 0)), [true, true, false]);
  state.advance(5);
  assert.deepEqual([Forward, SteerLeft, Drift].map(action => state.lit(action, 0)), [true, false, false]);
});

test("一帧内按下又松开的点按（氮气）也能看见，之后熄灭", () => {
  const ticks = [[down(UseItemOrBooster), up(UseItemOrBooster)], ...Array.from({ length: 10 }, () => [])];
  const state = new AIKeyState(ticks);
  state.advance(1);
  assert.equal(state.lit(UseItemOrBooster, 0), false, "the key is already up when the tick ends");
  assert.equal(state.lit(UseItemOrBooster), true, "but the tap stays visible for a moment");
  state.advance(6);
  assert.equal(state.lit(UseItemOrBooster), true);
  state.advance(7);
  assert.equal(state.lit(UseItemOrBooster), false);
});

test("8 毫秒一帧的指法：点按同样亮约 0.1 秒（12 帧）", () => {
  const ticks = [[down(UseItemOrBooster), up(UseItemOrBooster)], ...Array.from({ length: 20 }, () => [])];
  const state = new AIKeyState(ticks, 8);
  state.advance(12);
  assert.equal(state.lit(UseItemOrBooster), true);
  state.advance(13);
  assert.equal(state.lit(UseItemOrBooster), false);
});

test("比赛重新开始（已执行帧数变小）时按键从头算，超出文件长度不出错", () => {
  const state = new AIKeyState([[down(Forward)], [down(Drift)], [up(Forward)]]);
  state.advance(99);
  assert.deepEqual([state.lit(Forward, 0), state.lit(Drift, 0)], [false, true]);
  state.advance(0);
  assert.deepEqual([state.lit(Forward), state.lit(Drift)], [false, false]);
  state.advance(1);
  assert.deepEqual([state.lit(Forward, 0), state.lit(Drift, 0)], [true, false]);
});

test("标准指法文件逐帧读下来，与文件里的按键事件一致", () => {
  const input = parseAIInput(readFileSync(new URL("../../../testdata/ai-runs/input.json", import.meta.url)));
  const state = new AIKeyState(input.ticks), held = new Set<number>();
  for (const [index, tick] of input.ticks.entries()) {
    for (const edge of tick) { if (edge.down) held.add(edge.action); else held.delete(edge.action); }
    state.advance(index + 1);
    for (const action of [0, 1, 2, 3, 4, 5, 6, 8, 11]) assert.equal(state.lit(action, -1), held.has(action));
  }
});
