import test from "node:test";
import assert from "node:assert/strict";
import {
  specialModes,
  specialOpen,
  specialMode,
  validFlagState,
  validFlagClock,
  validDuoRace,
  heldMs,
  flagStandings,
  type FlagState,
} from "./rotation-rules";
import { quickJoinLobbyRoom, type LobbyControllerHost } from "./lobby-actions";
import { lobbyRiderSlots } from "./lobby-room-helpers";

test("rotation uses Shanghai midnight and never hides the separate flag team channel", () => {
  const friday = Date.parse("2027-01-01T00:00:00+08:00");
  const active = (t: number) => specialModes.filter((m) => specialOpen(m, t)).map((m) => m.gameplay);
  assert.deepEqual(active(friday - 1), ["speedDuo", "flagTeam"]);
  assert.deepEqual(active(friday), ["flagIndi", "flagTeam"]);
  assert.deepEqual(active(friday + 86400000), ["itemDuo", "miniBoost", "flagTeam"]);
  assert.deepEqual(active(friday + 172800000), ["flagIndi", "speedDuo", "miniGround", "flagTeam"]);
  assert.equal(specialOpen(specialMode("flagIndi")!, 0), false);
});

test("F5 cannot join the last channel when viewing a closed card", async () => {
  let chosen = "";
  const host = {
    lobby: { canQuickJoin: () => false },
    rooms: [{ count: 1, capacity: 2 }],
    join: () => {
      chosen = "join";
    },
    create: () => {
      chosen = "create";
    },
  } as unknown as LobbyControllerHost;
  await quickJoinLobbyRoom(host);
  assert.equal(chosen, "");
  host.lobby!.canQuickJoin = () => true;
  await quickJoinLobbyRoom(host);
  assert.equal(chosen, "join");
});

test("four duo teams use adjacent seats and finish points, with an item-mode first place override", () => {
  const members = Array.from({ length: 8 }, (_, i) => ({
    playerId: String(i),
    team: 1 + Math.floor(i / 2),
    slot: i,
  }));
  const slots = lobbyRiderSlots(
    { members: members.slice(0, 3), capacity: 6, mode: "team", gameplay: "speedDuo", closedSlots: [4] },
    "0",
  );
  assert.deepEqual(
    slots.filter((s) => s?.open).map((s) => s!.slot),
    [0, 1, 2, 3, 5],
  );
  const race = {
    roster: members,
    gameplay: "speedDuo",
    teamScores: { 1: 11, 2: 15, 3: 9, 4: 5 },
    winningTeam: 2,
    results: [0, 2, 3, 4, 5, 6, 7, 1].map((id, i) => ({
      playerId: String(id),
      points: [10, 8, 7, 5, 4, 3, 2, 1][i],
      elapsedMs: 90000 + i,
    })),
  };
  assert.ok(validDuoRace(race));
  assert.ok(!validDuoRace({ ...race, winningTeam: 1 }));
  assert.ok(!validDuoRace({ ...race, gameplay: "itemDuo" }));
  assert.ok(validDuoRace({ ...race, gameplay: "itemDuo", winningTeam: 1 }));
  assert.ok(!validDuoRace({ ...race, teamScores: { ...race.teamScores, 4: 6 } }));
  assert.ok(!validDuoRace({ ...race, roster: members.slice(1) }));
  assert.ok(!validDuoRace({ ...race, roster: [members[0], ...members.slice(0, 7)] }));
});

test("flag snapshots require finite poses, roster-bound holders and server-timed overtime", () => {
  const p = { x: 1, y: 2, z: 3 },
    q = { position: p, forward: p };
  const f: FlagState = {
    ruleset: "web-flag-v1",
    gameType: 7,
    spawns: Array(8).fill(q),
    center: p,
    position: p,
    goals: [p, p],
    since: 1000,
    dropAt: 0,
    readyAt: 0,
    sequence: 3,
    scores: [1, 1],
    players: { a: { heldMs: 4500, steals: 0, captures: 1 }, b: { heldMs: 0, steals: 1, captures: 1 } },
    holder: "b",
    overtime: false,
  };
  const ids = new Set(["a", "b"]);
  assert.equal(validFlagState(f, "flagTeam", ids), true);
  assert.equal(validFlagState({ ...f, holder: "c" }, "flagTeam", ids), false);
  assert.equal(validFlagState({ ...f, center: { ...p, y: NaN } }, "flagTeam", ids), false);
  assert.equal(validFlagState({ ...f, gameType: 8, overtime: true }, "flagIndi", ids), false);
  assert.equal(heldMs(f, "b", 6000), 5000);
  assert.deepEqual(flagStandings(f, Array.from(ids), 6000), ["b", "a"]);
  const room = { phase: "racing", mode: "team" },
    race = { startAt: 1000, finishDeadline: 181000, flag: f };
  assert.ok(validFlagClock(room, race));
  assert.ok(!validFlagClock(room, { ...race, finishDeadline: 241000 }));
  const extra = { ...race, finishDeadline: 241000, flag: { ...f, overtime: true } };
  assert.ok(validFlagClock(room, extra));
  const golden = {
    ...extra,
    finishDeadline: 184000,
    teamScores: { 1: 2, 2: 1 },
    winningTeam: 1,
    flag: { ...extra.flag, holder: "", scores: [2, 1], outcome: "golden" },
  };
  assert.ok(validFlagClock({ ...room, phase: "finished" }, golden));
  assert.ok(!validFlagClock({ ...room, phase: "finished" }, { ...golden, winningTeam: 2 }));
});
