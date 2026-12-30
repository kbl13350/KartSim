import assert from "node:assert/strict";
import test from "node:test";
import { tI as RaceHud } from "../src/generated/library.js";
import { XL as rankParticipants } from "../src/generated/world.js";
import { KnockoutRace, updateStoryKnockout } from "../src/story/story-knockout.ts";
import { storyRaceOutcome } from "../src/story/story-race.ts";
import { TimeAttackLifecycle } from "../src/timeattack/lifecycle.ts";
import { rankBoardValues } from "../src/timeattack/race-hud.ts";

test("逐圈淘汰时排名表立即重排，保留原车位和颜色，玩家落败后可重试", () => {
  const gameplayUi = new RaceHud({ shadow: { texture: {} } }, { dispose() {} });
  const board = gameplayUi.rankPresentation;
  const player = { lap: 1, distance: 90 };
  const ghosts = ["黑妞", "胖墩", "葱头"].map((name, index) => ({
    name, lap: 1, distance: 80 - index, view: { root: { visible: true } },
  }));
  const knockout = new KnockoutRace({ type: "lap", startOffsetMs: 0, rivals: ghosts }, 3);
  const lifecycle = new TimeAttackLifecycle();
  lifecycle.phase = 2;
  lifecycle.startAtMs = 1000;
  const session = { selection: { story: { knockout } }, lifecycle, ghosts,
    rankColors: ["red", "blue", "green", "yellow"], localName: "车手" };
  const stage = {
    ui: { gameplayUi },
    host: {
      session, paused: false, getTrack: () => ({ getRouteState: owner => owner }),
      getPhysics: () => player, handleTimeAttackActions: () => lifecycle.acceptLocalCompletion(),
    },
    ghostRouteProgress: { distance: ghost => ghost.distance },
  };
  function frame(time) {
    updateStoryKnockout(stage, time);
    const rank = rankBoardValues(stage, { rankParticipants });
    const rows = board.update(rank.rows, time, () => 20);
    assert.equal(rank.riderCount, rows.length);
    return rows.map(({ name, slot, color, rank, y }) => [name, slot, color, rank, y]);
  }
  assert.equal(frame(30_000).length, 4);
  player.lap = ghosts[0].lap = ghosts[2].lap = 2;
  ghosts[2].distance = 95;
  assert.deepEqual(frame(30_010), [
    ["车手", 0, "red", 2, 22], ["黑妞", 1, "blue", 3, 44], ["葱头", 3, "yellow", 1, 0],
  ]);
  assert.equal(ghosts[1].view.root.visible, false);
  // A normal frame still observes the board's 500 ms layout interval.
  player.distance = 100;
  assert.deepEqual(frame(30_020)[0], ["车手", 0, "red", 1, 22]);
  player.lap = ghosts[2].lap = 3;
  assert.deepEqual(frame(60_000), [["车手", 0, "red", 1, 0], ["葱头", 3, "yellow", 2, 22]]);
  ghosts[2].lap = 4;
  assert.equal(frame(90_000).length, 2);
  assert.equal(storyRaceOutcome(session).cleared, false);
  lifecycle.reset();
  assert.equal(frame(90_001).length, 4);
  assert.ok(ghosts.every(ghost => ghost.view.root.visible));
  // Unexpected roster changes outside the knockout rule still fail closed.
  ghosts.pop();
  assert.throws(() => frame(90_002), /Rank board roster changed/);
  gameplayUi.dispose();
});
