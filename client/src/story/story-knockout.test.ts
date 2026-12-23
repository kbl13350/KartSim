import assert from "node:assert/strict";
import test from "node:test";
import { TimeAttackLifecycle } from "../timeattack/lifecycle";
import { ChaseJudge, updateStoryChase } from "./story-chase";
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

test("追击允许对手先发车，进入三十米后不能再次掉队，逃脱不能停在起点等对手过去", () => {
  const pursuit = new ChaseJudge(chase);
  assert.equal(pursuit.update(100, -152), undefined);
  assert.equal(pursuit.update(3000, -30), undefined);
  assert.equal(pursuit.update(3100, -31), "failed");
  assert.equal(new ChaseJudge(chase).update(94_325, 0), "failed");
  const escape = new ChaseJudge({ ...chase, kind: "Escape", startOffsetMs: -3000 });
  assert.equal(escape.update(2999, 0), undefined);
  assert.equal(escape.update(3001, -1), "failed");
});

test("同一局重试追击会清掉上次掉队判定，提前追上可立刻通关", () => {
  const lifecycle = new TimeAttackLifecycle();
  let gap = 27;
  const session = { selection: { story: { chase } }, lifecycle, ghosts: [{}] };
  const stage = { host: { session, paused: false, getPhysics: () => ({}),
    getTrack: () => ({ getRouteState: () => ({ distance: 0 }) }),
    handleTimeAttackActions: () => lifecycle.acceptLocalCompletion() },
    ghostRouteProgress: { distance: () => gap } };
  lifecycle.startAtMs = 1000;
  lifecycle.phase = 2;
  updateStoryChase(stage, 10_000);
  gap = 40;
  updateStoryChase(stage, 11_000);
  assert.equal(storyRaceOutcome(session).cleared, false);
  lifecycle.reset();
  updateStoryChase(stage, 12_000);
  lifecycle.phase = 2;
  lifecycle.startAtMs = 20_000;
  updateStoryChase(stage, 21_000);
  assert.equal(lifecycle.finishAtMs, 0);
  gap = -1;
  updateStoryChase(stage, 26_000);
  assert.equal(storyRaceOutcome(session).cleared, true);
});
