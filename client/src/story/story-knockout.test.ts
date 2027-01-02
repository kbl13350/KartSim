import assert from "node:assert/strict";
import test from "node:test";
import { TimeAttackLifecycle } from "../timeattack/lifecycle";
import { ChaseJudge, chaseMetres, updateStoryChase } from "./story-chase";
import { KnockoutRace, updateStoryKnockout } from "./story-knockout";
import { storyRaceOutcome } from "./story-race";

const progress = (lap: number, distance = lap * 100) => ({ lap, distance });

test("逐圈淘汰最后一名，同帧过线按距离排序，复赛时清空", () => {
  const race = new KnockoutRace({ type: "lap", startOffsetMs: 1500, rivals: [{}, {}, {}] }, 3);
  race.update(progress(1), [progress(2), progress(2), progress(1)]);
  assert.equal(race.eliminated.size, 0);
  race.update(progress(2, 205), [progress(2, 203), progress(2, 207), progress(2, 201)]);
  assert.deepEqual([...race.eliminated], [2]);
  race.update(progress(3), [progress(2), progress(3), progress(4)]);
  assert.deepEqual([...race.eliminated], [2, 0]);
  race.update(progress(4), [progress(4), progress(3), progress(4)]);
  assert.deepEqual([...race.eliminated], [2, 0, 1]);
  assert.equal(race.failed, false);
  race.reset();
  assert.equal(race.eliminated.size, 0);
  race.update(progress(1), [progress(2), progress(2), progress(2)]);
  assert.equal(race.failed, true);
  race.reset();
  assert.equal(race.failed, false);
});

test("淘汰后隐藏对手，落败会结束比赛，重新倒数恢复全员", () => {
  const knockout = new KnockoutRace({ type: "lap", startOffsetMs: 2000, rivals: [{}, {}] }, 2);
  const lifecycle = new TimeAttackLifecycle();
  const ghosts = [2, 1].map(lap => ({ ...progress(lap), view: { root: { visible: true } } }));
  const session = { selection: { story: { knockout } }, lifecycle, ghosts };
  const stage = { host: { session, paused: false, getTrack: () => ({
    getRouteState: (owner: unknown) => owner as ReturnType<typeof progress> }),
    getPhysics: () => progress(2), handleTimeAttackActions: () => lifecycle.acceptLocalCompletion() } };
  lifecycle.startAtMs = 1000;
  lifecycle.phase = 2;
  updateStoryKnockout(stage, 30_000);
  assert.equal(ghosts[1]!.view.root.visible, false);
  ghosts[0]!.lap = 3;
  updateStoryKnockout(stage, 63_000);
  assert.equal(storyRaceOutcome(session).cleared, false);
  lifecycle.reset();
  updateStoryKnockout(stage, 63_001);
  assert.ok(ghosts.every(ghost => ghost.view.root.visible));
  assert.equal(knockout.failed, false);
});

test("名次对决不逐圈淘汰，由首位冲线者决定胜负", () => {
  const race = new KnockoutRace({ type: "rank", startOffsetMs: 2000, rivals: [{}, {}, {}] }, 3);
  race.update(progress(1), [progress(2), progress(2), progress(2)]);
  assert.equal(race.eliminated.size, 0);
  assert.equal(race.failed, false);
  race.update(progress(3), [progress(3), progress(4), progress(3)]);
  assert.equal(race.failed, true);
});

const chase = { kind: "Tracing", startOffsetMs: 3000, distanceM: 30, rivalTimeMs: 97_325 } as const;

test("追逃距离取两车三维直线间距，每八个世界单位显示一米", () => {
  assert.equal(chaseMetres({ x: 17, y: 4, z: 3 }, { x: 65, y: 28, z: 19 }), 7);
  assert.equal(chaseMetres({ x: 17, y: 4, z: 3 }, { x: 17, y: 4, z: 3 }), 0);
  assert.equal(chaseMetres({ x: 0, y: 0, z: 0 }, { x: 0, y: 160, z: 0 }), 20);
});

test("追击从第一拍就检查距离，恰好达上限仍可追，超过即失败", () => {
  const pursuit = new ChaseJudge(chase);
  assert.equal(pursuit.update(0, -1, 31), undefined);
  assert.equal(pursuit.update(16, -1, 30), undefined);
  assert.equal(pursuit.update(32, -1, 30.01), "failed");
  assert.equal(pursuit.update(48, 1, 0), "failed");
  assert.equal(new ChaseJudge(chase).update(16, -1, 31), "failed");
  assert.equal(new ChaseJudge(chase).update(94_325, 1, 0), "failed");
  assert.equal(new ChaseJudge(chase).update(17_000, 1, 0.4), "cleared");
});

test("逃脱只有严格超过目标才提前过关，对手出发后落后才算被追上", () => {
  const rule = { ...chase, kind: "Escape", startOffsetMs: -3000 } as const;
  const escape = new ChaseJudge(rule);
  assert.equal(escape.update(2999, -1, 0.2), undefined);
  assert.equal(escape.update(3000, -1, 0.2), undefined);
  assert.equal(escape.update(3001, -1, 0.2), "failed");
  const win = new ChaseJudge(rule);
  assert.equal(win.update(5000, 1, 30), undefined);
  assert.equal(win.update(5001, 1, 30.01), "cleared");
  assert.equal(new ChaseJudge(rule).finish(100_324), true);
  assert.equal(new ChaseJudge(rule).finish(100_325), false);
});

test("丢失的黄金指南针：路线进度只定名次，面板取整数，判定保留小数", () => {
  const lifecycle = new TimeAttackLifecycle();
  const rule = { ...chase, distanceM: 20, startOffsetMs: 1000, rivalTimeMs: 115260 };
  const session = { selection: { story: { chase: rule } }, lifecycle, ghosts: [{}] };
  const player = { body: { position: { x: 0, y: 0, z: 0 } } };
  const rival = { position: { x: 32, y: 0, z: 0 } };
  let progress = 250;
  let hud: number | undefined;
  const stage = { host: { session, paused: false, getPhysics: () => player,
    getTrack: () => ({ getRouteState: () => ({ distance: 0 }) }),
    handleTimeAttackActions: () => lifecycle.acceptLocalCompletion() },
    ghostPoseBuffer: [rival],
    ghostRouteProgress: { distance: () => progress },
    ui: { action2D: { setChaseDistance: (m?: number) => { hud = m; } } } };
  lifecycle.startAtMs = 1000;
  lifecycle.phase = 2;
  updateStoryChase(stage, 1100);
  assert.equal(hud, 4);
  assert.equal(lifecycle.finishAtMs, 0, "在弯道上大幅落后也按直线距离判断");
  rival.position.x = 160;
  updateStoryChase(stage, 10_000);
  assert.equal(hud, 20);
  assert.equal(lifecycle.finishAtMs, 0);
  rival.position.x = 160.1;
  stage.host.paused = true;
  updateStoryChase(stage, 10_500);
  assert.equal(lifecycle.finishAtMs, 0);
  stage.host.paused = false;
  updateStoryChase(stage, 11_000);
  assert.equal(hud, 20);
  assert.equal(storyRaceOutcome(session).cleared, false);
  lifecycle.reset();
  updateStoryChase(stage, 12_000);
  assert.equal(hud, undefined);
  lifecycle.phase = 2;
  lifecycle.startAtMs = 20_000;
  rival.position.x = 1;
  updateStoryChase(stage, 21_000);
  assert.equal(hud, 0, "面板显示零米并不代表已超车");
  assert.equal(lifecycle.finishAtMs, 0);
  progress = 0;
  updateStoryChase(stage, 22_000);
  assert.equal(lifecycle.finishAtMs, 0, "投影被截在同一路段边界时尚未超车");
  progress = -1;
  updateStoryChase(stage, 26_000);
  assert.equal(storyRaceOutcome(session).cleared, true);
});
