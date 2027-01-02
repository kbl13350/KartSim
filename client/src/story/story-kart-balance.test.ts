import assert from "node:assert/strict";
import test from "node:test";
import { STORY_G3_IDS, STORY_PRO_IDS, STORY_R4_IDS, restoreStoryKart } from "./story-kart-balance";

test("故事模式恢复G3/R4/PRO旧世代性能，SR及现代车辆保持捕获参数", () => {
  const g3 = { dragFactor: 0.73, forwardAccel: 2220,
    startForwardAccelItem: 2220, startForwardAccelSpeed: 2220, unrelated: 7 };
  const burst = restoreStoryKart(3, g3);
  assert.ok(Math.abs(burst.dragFactor - 0.68) < 1e-6);
  assert.equal(burst.forwardAccel, 2400);
  assert.equal(burst.startForwardAccelItem, 2500);
  assert.equal(burst.startForwardAccelSpeed, 2500);
  assert.equal(burst.unrelated, 7);
  for (const id of STORY_G3_IDS) {
    const tuned = restoreStoryKart(id, g3);
    assert.notEqual(tuned, g3, `G3 #${id} is restored in story races`);
    assert.ok(tuned.dragFactor < g3.dragFactor);
    assert.ok(tuned.forwardAccel > g3.forwardAccel);
  }
  const r4 = { dragFactor: 0.71, forwardAccel: 2220,
    startForwardAccelItem: 2220, startForwardAccelSpeed: 2220 };
  const cotton = restoreStoryKart(14, r4);
  assert.ok(Math.abs(cotton.dragFactor - 0.635) < 1e-6);
  assert.equal(cotton.forwardAccel, 2400);
  assert.equal(cotton.startForwardAccelItem, 2600);
  assert.equal(cotton.startForwardAccelSpeed, 2600);
  assert.equal(STORY_R4_IDS.length, 17);
  for (const id of STORY_R4_IDS) {
    const tuned = restoreStoryKart(id, r4);
    assert.notEqual(tuned, r4, `R4 #${id} is restored in story races`);
    assert.ok(tuned.dragFactor < r4.dragFactor);
    assert.ok(tuned.forwardAccel > r4.forwardAccel);
  }
  for (const id of [186, 197, 373, 849]) assert.equal(restoreStoryKart(id, r4), r4);
  const pro = { dragFactor: 0.692, forwardAccel: 2240,
    startForwardAccelItem: 2240, startForwardAccelSpeed: 2240 };
  const saberPro = restoreStoryKart(10, pro);
  assert.ok(Math.abs(saberPro.dragFactor - 0.602) < 1e-6);
  assert.equal(saberPro.forwardAccel, 2440);
  assert.equal(saberPro.startForwardAccelItem, 2690);
  assert.equal(saberPro.startForwardAccelSpeed, 2690);
  assert.equal(STORY_PRO_IDS.length, 8);
  for (const id of STORY_PRO_IDS) {
    const tuned = restoreStoryKart(id, pro);
    assert.notEqual(tuned, pro, `PRO #${id} is restored in story races`);
    assert.ok(tuned.dragFactor < pro.dragFactor);
    assert.ok(tuned.forwardAccel > pro.forwardAccel);
  }
  for (const id of [82, 95, 117, 186, 197, 373, 849]) assert.equal(restoreStoryKart(id, pro), pro);
});