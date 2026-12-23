import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { DrivingAction } from "../input/driving-input";
import { ItemIdx } from "../item/item-catalog";
import type { ItemPairObject } from "../item/item-cubes";
import { FakePhysics, settle } from "../item/item-race-test-support";
import { updateLicenseTimer } from "../license/license-race";
import type { RouteState } from "../world/route";
import { courseReadout, courseTimeLimit, resetStoryCourse, restoreStoryCheckpoint,
  storyCourseCleared, storyCourseItems, storyCourseTag, updateStoryCourse, type StoryCourseRule } from "./story-course";

const pandaItems: StoryCourseRule = {
  kind: "ItemAttackCheckPoint", times: [40000, 45000, 30000, 2000], target: "target_panda", rockets: 0,
};

function race(course: StoryCourseRule, timeLimitMs: number, laps = 1, gates = 4) {
  const selection = { story: { course, laps, timeLimitMs } };
  const sections = Array.from({ length: gates }, (_, n) => ({ surface: "checkPoint" + (n + 1) }));
  const targets = sections.map((_, n) => ({ id: "target" + n, alive: true }));
  const route: RouteState = { section: 1, lap: 1, distance: 0, localDistance: 0, completedDistance: 0,
    resetAux68: 0, resetAux74: 0, resetAux80: 0, resetAux8C: 0 };
  const physics = { speed: 0, crashCount: 0, displaySpeedKmh: () => physics.speed,
    timeAttackResultCounts: () => ({ crashCount: physics.crashCount }) };
  const track = { data: { firstSection: 0 }, getRouteState: () => route, routeStates: new WeakMap<object, RouteState>() };
  const lifecycle = { phase: 2, startAtMs: 1000, finishAtMs: 0, effectiveTime: (t: number) => t,
    forceFinish(now: number, result: { failed: boolean }) { lifecycle.finishAtMs = now; return [result]; } };
  const actions: unknown[] = [];
  let resets = 0;
  const stage = {
    host: { paused: false, session: { selection, lifecycle, licenseItems: { targets: { targets } } },
      getPhysics: () => physics, getTrack: () => track, handleTimeAttackActions: (list: unknown[]) => actions.push(...list) },
    initiateSpeedReset() { resets++; restoreStoryCheckpoint(selection, track, physics); },
  };
  const restart = () => resetStoryCourse(selection, sections);
  restart();
  return { restart, targets, route, physics, stage, track, actions, resets: () => resets,
    pass: (gate: number, elapsedMs: number) => storyCourseTag(stage, "checkPoint" + gate + ":in:next", 1000 + elapsedMs),
    cleared: (elapsedMs: number) => storyCourseCleared(course, elapsedMs, timeLimitMs) };
}

test("熊猫 14 关仅击破当前门才能通过，复位退回上一站，重试重置奖励", () => {
  const run = race(pandaItems, 40000);
  assert.equal(storyCourseItems(pandaItems)?.setup.hideMiniMap, true);
  assert.equal(storyCourseItems(pandaItems)?.setup.wrongWayOff, true);
  run.route.section = 3;
  run.pass(1, 10000);
  updateStoryCourse(run.stage, 11000);
  assert.equal(run.resets(), 1);
  assert.equal(run.track.routeStates.get(run.physics)?.section, 0);
  assert.equal(courseTimeLimit(pandaItems, 40000), 40000);
  run.targets[0]!.alive = false;
  run.pass(1, 20000);
  run.pass(1, 20001);
  assert.equal(courseTimeLimit(pandaItems, 40000), 80000);
  assert.deepEqual(courseReadout(pandaItems, 21001), { panel: "bonus", value: 40 });
  run.route.section = 9;
  run.pass(2, 50000);
  updateStoryCourse(run.stage, 51000);
  assert.equal(run.resets(), 2);
  assert.equal(run.track.routeStates.get(run.physics)?.section, 3);
  for (const gate of [2, 3, 4]) {
    run.targets[gate - 1]!.alive = false;
    run.pass(gate, gate * 30000);
  }
  assert.equal(courseTimeLimit(pandaItems, 40000), 157000);
  assert.equal(run.cleared(156000), true);
  assert.equal(run.cleared(157001), false);
  run.restart();
  assert.equal(courseTimeLimit(pandaItems, 40000), 40000);
  assert.equal(run.cleared(30000), false);
});

test("熊猫 18 关第 4 次碰撞即失败，前三次仍可完赛", () => {
  const rule = { kind: "Delivery", maxCollisions: 3 } as const;
  const run = race(rule, 78000, 2);
  run.physics.crashCount = 3;
  updateStoryCourse(run.stage, 74000);
  assert.deepEqual(courseReadout(rule, 74000), { panel: "collisions", value: 0 });
  assert.equal(run.cleared(73000), true);
  assert.equal(run.cleared(78001), false);
  run.physics.crashCount++;
  updateStoryCourse(run.stage, 74100);
  assert.equal(run.cleared(73100), false);
  assert.deepEqual(run.actions, [{ failed: true }]);
  run.restart();
  assert.deepEqual(courseReadout(rule, 0), { panel: "collisions", value: 3 });
});

test("未限制碰撞次数的递送关只判时间，隐藏碰撞计数", () => {
  const rule = { kind: "Delivery", maxCollisions: 0 } as const;
  const run = race(rule, 115000, 2);
  run.physics.crashCount = 11;
  updateStoryCourse(run.stage, 74000);
  assert.deepEqual(run.actions, []);
  assert.equal(courseReadout(rule, 74000), undefined);
  assert.equal(run.cleared(115000), true);
  assert.equal(run.cleared(115001), false);
});

test("熊猫 19 关按两圈 8 个测速点依次判定，漏站、逆行、重过均无效", () => {
  const speeds = [170, 320, 250, 170, 210, 320, 260, 130];
  const rule = { kind: "MaxSpeed", speeds } as const;
  const run = race(rule, 90000, 2);
  run.pass(2, 500);
  storyCourseTag(run.stage, "checkPoint1:in:prev", 2000);
  for (const [i, speed] of speeds.entries()) {
    run.route.lap = 1 + Math.floor(i / 4);
    run.physics.speed = speed;
    const elapsed = 10000 * (1 + i);
    assert.deepEqual(courseReadout(rule, elapsed), { panel: "speed", value: speed });
    assert.equal(run.cleared(elapsed), false);
    run.pass(1 + i % 4, elapsed);
    run.pass(1 + i % 4, elapsed);
    assert.deepEqual(courseReadout(rule, elapsed + 1000), { panel: "passed", value: speed });
  }
  assert.equal(run.cleared(85000), true);
  run.restart();
  run.route.lap = 1;
  run.physics.speed = 169;
  run.pass(1, 12000);
  updateStoryCourse(run.stage, 13000);
  assert.deepEqual(run.actions, [{ failed: true }]);
  assert.equal(run.cleared(13000), false);
});

test("起点上的计时站仅在完成本圈后加时，超时补过无效", () => {
  const rule = { kind: "TimeCheckPoint", times: [5000, 6000] } as const;
  const run = race(rule, 10000, 1, 2);
  run.route.section = 0;
  run.pass(2, 100);
  assert.equal(courseTimeLimit(rule, 10000), 10000);
  run.route.section = 1;
  storyCourseTag(run.stage, "checkpoint1:in:next", 8000);
  updateLicenseTimer(run.stage, 12000);
  assert.deepEqual(run.actions, []);
  run.route.section = 0;
  run.route.lap = 2;
  run.pass(2, 14000);
  assert.equal(run.cleared(14000), true);
  assert.equal(courseTimeLimit(rule, 10000), 21000);
  run.restart();
  run.route.section = 1;
  run.route.lap = 1;
  run.pass(1, 10001);
  assert.equal(courseTimeLimit(rule, 10000), 10000);
  updateLicenseTimer(run.stage, 11001);
  assert.deepEqual(run.actions, [{ failed: true }]);
});

test("海盗赛道最后一个检查点编号跳过 8 且与终点重合，仍按第 8 个速度判定", () => {
  const run = race({ kind: "MaxSpeed", speeds: [170, 180, 180, 180, 180, 180, 180, 175] }, 120000);
  const gates = [1, 2, 3, 4, 5, 6, 7, 9];
  resetStoryCourse(run.stage.host.session.selection, gates.map(id => ({ surface: "checkPoint" + id })));
  run.physics.speed = 180;
  for (let gate = 1; gate <= 7; gate++) run.pass(gate, gate * 10000);
  assert.equal(run.cleared(70000), false);
  run.route.lap = 2;
  run.physics.speed = 175;
  run.pass(9, 80000);
  assert.equal(run.cleared(80000), true);
});

test("panda_S01 原件能加载全息门、移动道具箱、陷阱和任务面板，重开后重新绑定", async () => {
  const { loadResourceLibrary } = await import("../../tools/economy-export/resource-library.mjs");
  const { library, formats } = await loadResourceLibrary(fileURLToPath(new URL("../../../", import.meta.url)));
  const { ul: MapLoader } = await import("../generated/vehicle.js");
  const { LicenseItemRace } = await import("../license/license-item-race");
  const { ChasePanel } = await import("./chase-panel");
  const loader = new MapLoader({ generationValue: () => 1, isGenerationCurrent: () => true,
    requireAsset: (path: string) => library.get(path), getLibrary: () => library, toonStageBinding: new formats.ha() });
  const trackId = "panda_S01";
  const map = await loader.loadMultiplayerMap("track_/" + trackId + "/track.1s", trackId, "item");
  try {
    assert.equal(map.itemCubeSource.cubes.length, 4);
    assert.equal(map.itemHazardSource.hazards.length, 33);
    const warnings: string[] = [];
    const physics = new FakePhysics();
    physics.itemSlotCapacity = 1;
    const items = await LicenseItemRace.load({
      library, spec: storyCourseItems(pandaItems)!, trackId, model: map.admission.parsed,
      environment: map.environment, stageBinding: map.stageBinding, warn: message => warnings.push(message),
      sources: { catalog: map.itemCatalog, cubes: map.itemCubeSource, hazards: map.itemHazardSource },
      worldMatrix: node => map.renderScene.clientWorldElements(node),
      physics,
    });
    try {
      assert.deepEqual(warnings.filter(message => /陷阱|target_panda/.test(message)), []);
      assert.deepEqual(items.targets.targets.map(target => target.id), ["target0", "target1", "target2", "target3"]);
      const contacts: ItemPairObject[] = [];
      const world = { queueKartPairObject: (object: ItemPairObject) => contacts.push(object), isKartPeer: () => true };
      items.restart(world);
      assert.deepEqual(contacts.map(contact => contact.name), ["GoItemCube[]", "GoItemHazard[]"]);
      // The first box is on the far side of the detour, facing back towards the shield.
      physics.body.position = { ...map.itemCubeSource.cubes[0].position };
      const host = race(pandaItems, 40000).stage.host;
      items.update(host, 1100);
      contacts[0]!.slot13(physics, 1100);
      contacts[0]!.slot12(1110);
      await settle();
      items.update(host, 1200);
      assert.deepEqual(items.controller.slots.slots, [ItemIdx.rocket]);
      items.routeInput([{ action: DrivingAction.UseItemOrBooster, down: true }], 1200);
      for (let now = 1250; now <= 2000; now += 50) items.update(host, now);
      assert.equal(items.controller.aim?.targetId, "target0");
      items.routeInput([{ action: DrivingAction.UseItemOrBooster, down: false }], 2000);
      await settle();
      items.update(host, 4000);
      assert.equal(items.targets.targets[0]!.alive, false);
      contacts.length = 0;
      items.restart(world);
      assert.equal(items.targets.targets[0]!.alive, true);
      assert.deepEqual(contacts.map(contact => contact.name), ["GoItemCube[]", "GoItemHazard[]"]);
    } finally { items.dispose(); }
    for (const key of ["speed", "passed", "bonus", "collisions"] as const) {
      const panel = await ChasePanel.load(library, key);
      panel.set(12);
      panel.dispose();
    }
  } finally {
    map.renderScene.dispose();
    map.skydome?.dispose();
    map.environment.dispose();
  }
});

test("五个目标四个检查站的关卡必须击破终点前的额外目标", () => {
  const run = race({ ...pandaItems, target: "target_gate" }, 40000);
  run.targets.push({ id: "target4", alive: true });
  for (let i = 0; i < 4; i++) {
    run.targets[i]!.alive = false;
    run.pass(i + 1, (i + 1) * 4000);
  }
  updateStoryCourse(run.stage, 18000);
  assert.equal(run.cleared(20000), false);
  run.targets[4]!.alive = false;
  updateStoryCourse(run.stage, 19000);
  assert.equal(run.cleared(20000), true);
});

test("连续目标攻击没有检查站，只有击破全部目标才算通关", () => {
  const rule = { kind: "ItemAttack", target: "target", rockets: 11 } as const;
  const run = race(rule, 65000, 1, 0);
  assert.equal(storyCourseItems(rule)?.ammo, 11);
  assert.deepEqual(courseReadout(rule, 1000), { panel: "ammo", value: 11 });
  run.targets.push({ id: "target0", alive: true });
  updateStoryCourse(run.stage, 10000);
  assert.equal(run.cleared(20000), false);
  run.targets[0]!.alive = false;
  updateStoryCourse(run.stage, 11000);
  assert.equal(run.cleared(20000), true);
  run.restart();
  assert.equal(run.cleared(20000), false);
});
