import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { ITEM_RACE_TITLES, isValidRoomSnapshot } from "./room-validation";

globalThis.document = { createElement: () => ({ relList: { supports: () => true } }) } as unknown as Document;
const { G2, To, W6, _X, sR, tt } = await import("../generated/formats.js");
const { Io, Vw, X6, Zl, bI, ba, ko, w90 } = await import("../generated/library.js");
const { zo0 } = await import("../generated/world.js");

// Execute the immutable formatted release implementation with its released helpers.
const source = readFileSync(new URL("../../../recovered/formatted/index.js", import.meta.url), "utf8");
const constants = source.indexOf("const Uo = 39,");
const roomParser = source.indexOf("function bP(", constants);
const eventParser = source.indexOf("function zo0(", roomParser);
assert.ok(constants > 0 && roomParser > constants && eventParser > roomParser);
const release = new Function("W6", "To", "X6", "w90", "G2", "tt", "_X", "bI",
  "Zl", "sR", "ba", "ko", "Vw", "Io",
  `${source.slice(constants, eventParser)}\nreturn bP;`)(
    W6, To, X6, w90, G2, tt, _X, bI, Zl, sR, ba, ko, Vw, Io,
  ) as (value: unknown) => boolean;

type Fixture = Record<string, any>;
const copy = <T>(value: T): T => structuredClone(value);
const equipment = (): Fixture => ({
  itemIds: Object.fromEntries([
    1, 2, 3, 4, 8, 9, 10, 11, 12, 16, 17, 18, 20, 21, 52, 26, 27, 30, 31,
    32, 36, 43, 45, 44, 46, 58, 59, 61, 70, 68, 69, 71, 76, 77, 78,
  ].map(slot => [slot, slot === 1 || slot === 3 ? 1 : 0])),
  kartSerial: 0, valueAt3E: 0, exceedType: 0,
});
const member = (id: string, slot: number, team: number | null = null): Fixture => ({
  playerId: id, name: `Player ${id}`, slot, team, ready: true, equipment: equipment(),
});
const room = (options: { gameplay?: string; mode?: "individual" | "team";
  phase?: string; players?: number; trackId?: string; randomTrackCode?: number } = {}): Fixture => {
  const mode = options.mode ?? "individual";
  const gameplay = options.gameplay ?? "ordinary";
  const players = options.players ?? (gameplay === "roadblock" ? 5 : 2);
  const channelName = mode === "team" ? "speedTeamCombine" : "speedIndiCombine";
  const members = Array.from({ length: players }, (_, index) =>
    member(`p${index + 1}`, mode === "team" && index % 2 ? Math.floor(index / 2) + 4 : Math.floor(index / 2),
      mode === "team" ? (index % 2 ? 2 : 1) : null));
  if (mode === "individual") members.forEach((entry, index) => { entry.slot = index; });
  const value: Fixture = {
    roomId: "room-1", revision: 1, name: "Test Room", mode, capacity: 8,
    speedVersion: "国服", channelName, speed: 7, gameplay,
    resourceVersion: "p3553", hostId: "p1", phase: options.phase ?? "open", members,
  };
  if (options.randomTrackCode !== undefined) value.randomTrackCode = options.randomTrackCode;
  else if (gameplay === "roadblock" || gameplay === "lte") value.randomTrackCode = 0;
  else value.trackId = options.trackId ?? "village_R01";
  if (value.phase !== "open") {
    const raceTrack = gameplay === "lte" ? "jurassic_R02" : value.trackId ?? "village_R01";
    value.race = {
      raceId: "race-1", channelName, gameplay, trackId: raceTrack,
      loadingDeadline: 100, roster: copy(members), loadedIds: members.map(entry => entry.playerId),
    };
    if (gameplay === "roadblock") value.race.roadblock = {
      ruleset: "web-roadblock-v1", runnerId: "p1", limitMs: 180000,
      noRunnerManualReset: true,
    };
    if (gameplay === "lte") value.race.lte = { ruleset: "web-lte-v1", featureSet: "dodge-trial" };
    if (gameplay === "giant") value.race.giant = { ruleset: "p948-giant-p3553-web-v1" };
    if (gameplay === "rp") value.race.rp = {
      ruleset: "web-rp-speed-v1", poolRevision: "a".repeat(64),
      draws: Object.fromEntries(members.map(entry =>
        [entry.playerId, { kartId: 1, flyingPetId: 0 }])),
    };
    if (value.phase !== "loading") {
      value.race.startAt = 200;
      if (gameplay === "roadblock") value.race.finishDeadline = 180200;
    }
    if (value.phase === "finished") {
      if (gameplay === "roadblock") {
        value.race.finishDeadline = 180200;
        value.race.roadblockOutcome = { runnerWon: true, reason: "finish", endAt: 1200 };
        value.race.raceOverAt = 4200;
        value.race.results = [];
        value.race.finishes = [{ playerId: "p1", elapsedMs: 1000 }];
      } else {
        value.race.finishWindowMs = 10000;
        value.race.finishes = [{ playerId: "p1", elapsedMs: 1000 }];
        value.race.finishDeadline = 10200;
        value.race.raceOverAt = 16200;
        value.race.results = members.map((entry, index) => ({
          playerId: entry.playerId, rank: index + 1,
          elapsedMs: index === 0 ? 1000 : null, points: index === 0 ? 10 : 0,
        }));
        if (mode === "team") {
          value.race.winningTeam = 1;
          value.race.teamScores = { 1: 10, 2: 0 };
        }
      }
    }
  }
  return value;
};

function sameAsRelease(value: unknown, label: string): void {
  assert.equal(isValidRoomSnapshot(value), release(value), label);
}

test("all valid room phases, teams, and game modes match release", () => {
  const fixtures: Fixture[] = [];
  for (const phase of ["open", "loading", "countdown", "racing", "finished"]) {
    for (const gameplay of ["ordinary", "grip", "shadow", "rp", "lte", "giant", "roadblock"]) {
      for (const mode of gameplay === "roadblock" || gameplay === "giant" ?
        ["individual"] as const : ["individual", "team"] as const) {
        fixtures.push(room({ gameplay, mode, phase }));
      }
    }
  }
  for (const fixture of fixtures) {
    assert.equal(release(fixture), true,
      `fixture must be accepted by release: ${fixture.gameplay}/${fixture.mode}/${fixture.phase}`);
    sameAsRelease(fixture, `${fixture.gameplay}/${fixture.mode}/${fixture.phase}`);
  }
  const shadowInfinit = room({ gameplay: "shadow" });
  shadowInfinit.channelName = "speedIndiInfinit";
  shadowInfinit.speed = 4;
  sameAsRelease(shadowInfinit, "shadow at speed 4");
  for (const version of ["p3528", "p3543"]) {
    const legacyRoom = room();
    legacyRoom.resourceVersion = version;
    sameAsRelease(legacyRoom, `ordinary with ${version} assets`);
  }
});

test("generated room server event parser uses the handwritten validator", () => {
  const accepted = { type: "room", room: room({ phase: "racing", gameplay: "giant" }) };
  assert.deepEqual(zo0(accepted), accepted);
  const rejected = copy(accepted);
  rejected.room.race.giant.ruleset = "invalid";
  assert.equal(zo0(rejected), undefined);
});

test("an emptied random pool can return an open room with a display-policy error", () => {
  const returned = { ...room({ randomTrackCode: 0 }), raceError: "NO_ENABLED_TRACKS" };
  assert.equal(isValidRoomSnapshot(returned), true);
  const frame = { type: "room", room: returned };
  assert.deepEqual(zo0(frame), frame);
  assert.equal(isValidRoomSnapshot({ ...returned, raceError: "UNKNOWN_ERROR" }), false);
});

test("room fields, members, kick vote and equipment match release", () => {
  const base = room();
  const variants: Array<[string, (value: Fixture) => void]> = [
    ["empty id", value => { value.roomId = ""; }],
    ["control character", value => { value.name = "room\n"; }],
    ["revision fraction", value => { value.revision = 1.5; }],
    ["wrong channel", value => { value.channelName = "speedTeamCombine"; }],
    ["wrong resource version", value => { value.resourceVersion = "p3543"; value.gameplay = "rp"; }],
    ["invalid random code", value => { delete value.trackId; value.randomTrackCode = 9; }],
    ["valid random code", value => { delete value.trackId; value.randomTrackCode = 8; }],
    ["auto start", value => { value.autoStartAt = 0; }],
    ["negative auto start", value => { value.autoStartAt = -1; }],
    ["duplicate slot", value => { value.members[1].slot = 0; }],
    ["closed occupied slot", value => { value.closedSlots = [0]; }],
    ["closed empty slot", value => { value.closedSlots = [2]; }],
    ["missing host", value => { value.hostId = "absent"; }],
    ["invalid member team", value => { value.members[0].team = 3; }],
    ["missing equipment slot", value => { delete value.members[0].equipment.itemIds[1]; }],
    ["system kart without id", value => {
      value.members[0].equipment.itemIds[3] = 0;
      value.members[0].equipment.systemKart = "village_R01";
    }],
    ["invalid chat", value => { value.chat = [
      { sequence: 1, playerId: "p1", name: "Player p1", text: "   " },
    ]; }],
    ["valid kick vote", value => { value.kickVote = {
      voteId: "vote-1", targetId: "p2", eligibleIds: ["p1"],
      yesIds: ["p1"], noIds: [], deadline: 1200,
    }; }],
    ["invalid kick vote", value => { value.kickVote = {
      voteId: "vote-1", targetId: "p2", eligibleIds: ["p1", "p2"],
      yesIds: ["p1"], noIds: [], deadline: 1200,
    }; }],
  ];
  for (const [label, mutate] of variants) {
    const value = copy(base); mutate(value); sameAsRelease(value, label);
  }
});

test("race roster, results and mode-specific rules match release", () => {
  const fixtures = [
    room({ phase: "finished" }), room({ phase: "finished", mode: "team" }),
    room({ phase: "finished", gameplay: "rp" }),
    room({ phase: "finished", gameplay: "lte" }),
    room({ phase: "finished", gameplay: "giant" }),
    room({ phase: "finished", gameplay: "roadblock" }),
  ];
  const variants: Array<[string, number, (value: Fixture) => void]> = [
    ["roster duplicate", 0, value => { value.race.roster[1].playerId = "p1"; }],
    ["roster equipment missing", 0, value => { delete value.race.roster[0].equipment; }],
    ["loaded foreign id", 0, value => { value.race.loadedIds[0] = "foreign"; }],
    ["returned before finished", 0, value => { value.phase = "racing"; value.race.returnedIds = ["p1"]; }],
    ["finish window missing", 0, value => { delete value.race.finishWindowMs; }],
    ["result rank", 0, value => { value.race.results[0].rank = 2; }],
    ["result points", 0, value => { value.race.results[0].points = 11; }],
    ["team score too high", 1, value => { value.race.teamScores[1] = 40; }],
    ["team score missing", 1, value => { delete value.race.teamScores; }],
    ["RP draw missing", 2, value => { delete value.race.rp.draws.p2; }],
    ["RP hash uppercase", 2, value => { value.race.rp.poolRevision = "A".repeat(64); }],
    ["LTE wrong track", 3, value => { value.race.trackId = "village_R01"; }],
    ["Giant wrong ruleset", 4, value => { value.race.giant.ruleset = "bad"; }],
    ["Roadblock wrong runner", 5, value => { value.race.roadblock.runnerId = "foreign"; }],
    ["Roadblock timeout", 5, value => {
      value.race.roadblockOutcome = { runnerWon: false, reason: "timeout", endAt: 180200 };
      value.race.raceOverAt = 183200;
      delete value.race.finishes;
    }],
    ["Roadblock finish missing record", 5, value => { delete value.race.finishes; }],
    ["race finish ID uses released String coercion", 0, value => {
      value.members[0].playerId = "1";
      value.hostId = "1";
      value.race.roster[0].playerId = "1";
      value.race.loadedIds[0] = "1";
      value.race.finishes[0].playerId = 1;
      value.race.results[0].playerId = 1;
    }],
  ];
  for (const [label, index, mutate] of variants) {
    const value = copy(fixtures[index]!); mutate(value); sameAsRelease(value, label);
  }
});

test("deterministic JSON mutation sweep matches release", () => {
  const seeds = [room(), room({ phase: "finished", mode: "team" }),
    room({ phase: "racing", gameplay: "roadblock" }),
    room({ phase: "finished", gameplay: "lte" })];
  const scalars: unknown[] = [undefined, null, false, 0, 1, -1, 1.5, "", "x", [], {}];
  let comparisons = 0;
  for (const seed of seeds) {
    for (const property of Object.keys(seed)) {
      for (const scalar of scalars) {
        const changed = copy(seed);
        changed[property] = scalar;
        sameAsRelease(changed, `${seed.gameplay}/${seed.phase}.${property}=${String(scalar)}`);
        comparisons++;
      }
    }
    if (seed.race) {
      for (const property of Object.keys(seed.race)) {
        for (const scalar of scalars) {
          const changed = copy(seed);
          changed.race[property] = scalar;
          sameAsRelease(changed, `${seed.gameplay}/${seed.phase}.race.${property}`);
          comparisons++;
        }
      }
    }
  }
  assert.ok(comparisons >= 500);
});

test("a player who joined after the start waits outside the race roster", () => {
  for (const phase of ["loading", "racing", "finished"]) {
    const value = room({ phase });
    value.members.push(member("late", 2));
    assert.equal(isValidRoomSnapshot(value), true, phase);
  }
});

/** An item room: the item channel of its mode, gameplay "item" and race.item. */
function itemRoom(options: { mode?: "individual" | "team"; phase?: string;
  randomTrackCode?: number } = {}): Fixture {
  const mode = options.mode ?? "individual";
  const value = room({ mode, phase: options.phase, randomTrackCode: options.randomTrackCode,
    trackId: "village_C01" });
  const channelName = mode === "team" ? "itemTeamCombine" : "itemIndiCombine";
  value.gameplay = "item";
  value.channelName = channelName;
  if (value.race) {
    value.race.gameplay = "item";
    value.race.channelName = channelName;
    value.race.item = { ruleset: "web-item-v1", table: mode === "team" ? "team" : "indi" };
  }
  return value;
}

test("item rooms are valid on the item channels in every phase", () => {
  for (const phase of ["open", "loading", "countdown", "racing", "finished"]) {
    for (const mode of ["individual", "team"] as const) {
      assert.equal(isValidRoomSnapshot(itemRoom({ phase, mode })), true, `${mode}/${phase}`);
    }
  }
  for (const code of [0, 3, 4, 5, 6, 7, 8, 20, 30]) {
    assert.equal(isValidRoomSnapshot(itemRoom({ randomTrackCode: code })), true, `random ${code}`);
  }
});

test("item rooms reject mismatched channels, rules and random codes", () => {
  const variants: Array<[string, Fixture, (value: Fixture) => void]> = [
    ["item gameplay on a speed channel", itemRoom(), value => {
      value.channelName = "speedIndiCombine";
    }],
    ["ordinary room on an item channel", room(), value => {
      value.channelName = "itemIndiCombine";
    }],
    ["ordinary room without gameplay on an item channel", room(), value => {
      delete value.gameplay;
      value.channelName = "itemIndiCombine";
    }],
    ["grip on an item channel", room({ gameplay: "grip" }), value => {
      value.channelName = "itemIndiCombine";
    }],
    ["item channel with the wrong mode", itemRoom(), value => { value.mode = "team"; }],
    ["item channel at speed 4", itemRoom(), value => { value.speed = 4; }],
    ["item room before p3553", itemRoom(), value => { value.resourceVersion = "p3543"; }],
    ["竞速随机 in an item room", itemRoom({ randomTrackCode: 40 }), () => {}],
    ["race.item missing", itemRoom({ phase: "loading" }), value => { delete value.race.item; }],
    ["race.item ruleset", itemRoom({ phase: "racing" }), value => {
      value.race.item.ruleset = "web-item-v2";
    }],
    ["race.item team table in an individual room", itemRoom({ phase: "racing" }), value => {
      value.race.item.table = "team";
    }],
    ["race.item individual table in a team room", itemRoom({ phase: "racing", mode: "team" }),
      value => { value.race.item.table = "indi"; }],
    ["race.item in a speed race", room({ phase: "racing" }), value => {
      value.race.item = { ruleset: "web-item-v1", table: "indi" };
    }],
    ["race gameplay drifted", itemRoom({ phase: "racing" }), value => {
      value.race.gameplay = "ordinary";
    }],
  ];
  for (const [label, base, mutate] of variants) {
    const value = copy(base); mutate(value);
    assert.equal(isValidRoomSnapshot(value), false, label);
  }
  // The speed lobby keeps 竞速随机.
  assert.equal(isValidRoomSnapshot(room({ randomTrackCode: 40 })), true);
});

test("组队道具赛 is won by the first finisher's team", () => {
  const finished = itemRoom({ phase: "finished", mode: "team" });
  // p1 (team 1) finished first; points do not decide the winner.
  finished.race.teamScores = { 1: 10, 2: 18 };
  assert.equal(isValidRoomSnapshot(finished), true);
  const wrongTeam = copy(finished);
  wrongTeam.race.winningTeam = 2;
  assert.equal(isValidRoomSnapshot(wrongTeam), false);
  const blueFirst = copy(finished);
  blueFirst.race.results = [blueFirst.race.results[1], blueFirst.race.results[0]]
    .map((result: Fixture, index: number) => ({ ...result, rank: index + 1,
      elapsedMs: index === 0 ? 1000 : null }));
  blueFirst.race.finishes = [{ playerId: "p2", elapsedMs: 1000 }];
  blueFirst.race.winningTeam = 2;
  assert.equal(isValidRoomSnapshot(blueFirst), true);
  const noFinisher = copy(finished);
  noFinisher.race.results[0].elapsedMs = null;
  assert.equal(isValidRoomSnapshot(noFinisher), false);
  // The speed team rule is unchanged: the server may pick either team.
  const speed = room({ phase: "finished", mode: "team" });
  speed.race.winningTeam = 2;
  assert.equal(isValidRoomSnapshot(speed), true);
  const individual = itemRoom({ phase: "finished" });
  individual.race.winningTeam = 1;
  assert.equal(isValidRoomSnapshot(individual), false);
});

test("the generated room event parser accepts item rooms and room lists", () => {
  const accepted = { type: "room", room: itemRoom({ phase: "racing", mode: "team" }) };
  assert.deepEqual(zo0(accepted), accepted);
  const rejected = copy(accepted);
  delete rejected.room.race.item;
  assert.equal(zo0(rejected), undefined);
  const summary = { roomId: "room-1", name: "道具", mode: "team", capacity: 8,
    speedVersion: "国服", channelName: "itemTeamCombine", speed: 7, gameplay: "item",
    count: 2, locked: false, resourceVersion: "p3553", randomTrackCode: 3 };
  const rooms = { type: "rooms", page: 0, total: 1, rooms: [summary] };
  assert.deepEqual(zo0(rooms), rooms);
  assert.equal(zo0({ ...rooms, rooms: [{ ...summary, gameplay: "ordinary" }] }), undefined);
  assert.equal(zo0({ ...rooms, rooms: [{ ...summary, mode: "individual" }] }), undefined);
});

test("item race results may carry the known titles (ITEM_MODE.md C.9), nothing else may", () => {
  const finished = itemRoom({ phase: "finished" });
  finished.race.results[0].titles = ["perfectAim", "turret", "perfectStart", "onlyOne", "safetyFirst"];
  finished.race.results[1].titles = [];
  assert.equal(isValidRoomSnapshot(finished), true);
  const every = copy(finished);
  every.race.results[0].titles = [...ITEM_RACE_TITLES];
  assert.equal(isValidRoomSnapshot(every), true);
  assert.equal(ITEM_RACE_TITLES.length, 12);
  for (const [label, titles] of [
    ["unknown title", ["perfectAim", "fastest"]],
    ["duplicate title", ["turret", "turret"]],
    ["not a list", "turret"],
    ["not strings", [1]],
  ] as const) {
    const value = copy(finished);
    value.race.results[0].titles = titles;
    assert.equal(isValidRoomSnapshot(value), false, label);
  }
  const speed = room({ phase: "finished" });
  speed.race.results[0].titles = ["perfectAim"];
  assert.equal(isValidRoomSnapshot(speed), false, "speed races have no titles");
});

test("隊伍隨機分配 is a boolean of team rooms, on the room and on its race", () => {
  const team = room({ mode: "team" });
  team.randomTeam = true;
  assert.equal(isValidRoomSnapshot(team), true);
  team.randomTeam = false;
  assert.equal(isValidRoomSnapshot(team), true);
  team.randomTeam = "yes";
  assert.equal(isValidRoomSnapshot(team), false);
  const solo = room();
  solo.randomTeam = true;
  assert.equal(isValidRoomSnapshot(solo), false);
  const racing = room({ mode: "team", phase: "loading" });
  racing.randomTeam = true;
  racing.race.randomTeam = true;
  assert.equal(isValidRoomSnapshot(racing), true);
  racing.race.randomTeam = 1;
  assert.equal(isValidRoomSnapshot(racing), false);
  const soloRace = room({ phase: "loading" });
  soloRace.race.randomTeam = true;
  assert.equal(isValidRoomSnapshot(soloRace), false);
});

test("seasonal RP snapshots require the complete matching draw for every player", async () => {
  const { wI, Z00, t7, mI } = await import("../generated/library.js");
  const { default: data } = await import("./rp.json", { with: { type: "json" } });
  for (const gameplay of ["rpSpeed", "rpItem"] as const) {
    const pool = data[gameplay];
    for (const { lucky, level, slots } of pool.sets) {
      const items = Object.fromEntries(slots.map(({ category, grade }) =>
        [category, pool.pool.find((e) => e.category === category && e.grade === grade)!.id]));
      const draw = { items, lucky, level, kartId: items[3], flyingPetId: items[52] ?? 0 };
      const v = room({ gameplay, trackId: pool.tracks[0], phase: "loading" });
      v.channelName = v.race.channelName = pool.channel;
      v.race.rp = { ruleset: "web-rp-v2", poolRevision: data.version, draws: { p1: draw, p2: copy(draw) } };
      if (gameplay === "rpItem") v.race.item = { ruleset: "web-item-v1", table: "indi" };
      const event = { type: "room", room: v };
      assert.equal(isValidRoomSnapshot(v), true);
      assert.deepEqual(zo0(event), event);
      assert.equal(ba(v.race.rp, ["p1", "p2"]), true);
      assert.equal(To(gameplay, pool.channel, "p3553"), true);
      assert.equal(To(gameplay, pool.channel, "p3543"), false);
      assert.equal(To("ordinary", pool.channel, "p3553"), false);
      const profile = { equipment: equipment(), garage: {} };
      profile.equipment.itemIds[9] = 999;
      profile.equipment.itemIds[10] = 1;
      const temp = Z00(profile, draw);
      assert.deepEqual(temp.equipment, wI(profile.equipment, draw));
      assert.equal(temp.garage, undefined);
      assert.equal(profile.equipment.itemIds[9], 999);
      for (const id of [3, 8, 9, 10, 11, 21, 52]) assert.equal(temp.equipment.itemIds[id], items[id] ?? 0);
      assert.equal(temp.equipment.itemIds[7], undefined);
      const frozen = mI(v.race.rp);
      assert.equal(t7(frozen, v.race.rp), true);
      v.race.rp.draws.p1.items[3] = 9999;
      assert.equal(t7(frozen, v.race.rp), false);
      assert.equal(zo0(event), undefined);
      v.race.rp = frozen;
      for (const mutate of [
        (r: Fixture) => { delete r.rp.draws.p2; },
        (r: Fixture) => { r.rp.poolRevision = "b".repeat(64); },
        (r: Fixture) => { r.rp.draws.p1.level = 999; },
        (r: Fixture) => { r.trackId = "village_R01"; },
        (r: Fixture) => { r.item = { ruleset: "web-item-v1", table: "team" }; },
      ]) {
        const bad = copy(event);
        mutate(bad.room.race);
        assert.equal(zo0(bad), undefined, mutate.toString());
      }
    }
  }
});

test("tier counters refresh at Beijing opening, midnight, reward and season boundaries", async () => {
  const { tiers, nextTierChange } = await import("./tier-rules");
  const hour = 3600000;
  for (const season of tiers.seasons) {
    const midnight = season.from + (24 - season.dailyHour) * hour;
    assert.equal(nextTierChange(season, season.from - 1), season.from);
    assert.equal(nextTierChange(season, season.from), midnight);
    assert.equal(nextTierChange(season, midnight), season.from + 24 * hour);
    assert.equal(nextTierChange(season, season.until - 1), season.until);
    assert.equal(nextTierChange(season, season.until), season.reward.from);
    assert.equal(nextTierChange(season, season.reward.from), season.reward.until);
    assert.equal(nextTierChange(season, season.reward.until), season.period.until);
    assert.equal(nextTierChange(season, season.period.until), undefined);
  }
});

test("tier identity binds a season, eight racers, a matching map and a channel", async () => {
  const { tiers, tierChannel, tierOpen, tierLabel, tierMapLevel, tierGrade, isTier } = await import("./tier-rules");
  const { SX } = await import("../generated/formats.js");
  assert.equal(tierLabel(tierGrade(4000)), "王者");
  assert.equal(tierLabel(tierGrade(1499)), "黄铜 5");
  assert.equal(tierLabel(tierGrade(1999)), "黄铜 1");
  assert.equal(tierLabel(tierGrade(2000)), "白银 5");
  assert.equal(tierMapLevel(4000), 5);
  assert.equal(tierMapLevel(1499), 1);
  for (const season of tiers.seasons) {
    assert.ok(tierOpen(season, season.from));
    assert.equal(tierOpen(season, season.from - 1), false);
    assert.equal(tierOpen(season, season.until), false);
    assert.equal(tierOpen(season, season.from + 14 * 3600_000), false);
    const gameplay = season.mode;
    assert.ok(isTier(gameplay));
    const frame = { type: "tier-queue", season: season.id, count: 1, mp: 1499, waiting: true, elapsedMs: 0 };
    assert.deepEqual(zo0(frame), frame);
    assert.equal(zo0({ ...frame, count: 9 }), undefined);
    for (const phase of ["open", "loading", "racing", "finished"]) {
      const v = room({ gameplay, trackId: tiers.games[gameplay].levels[0]![0], phase, players: 8 });
      v.channelName = tierChannel(gameplay);
      v.tierSeason = season.id;
      v.tierAt = season.from;
      if (v.race) {
        v.race.channelName = v.channelName;
        v.race.tierSeason = v.tierSeason;
        v.race.tierAt = v.tierAt;
        if (gameplay === "tierItem") v.race.item = { ruleset: "web-item-v1", table: "indi" };
      }
      const message = { type: "room", room: v };
      assert.deepEqual(zo0(message), message);
      assert.equal(SX(v), gameplay === "tierItem" ? 2 : 1);
      assert.equal(To("ordinary", v.channelName, "p3553"), false);
      for (const change of [{ tierAt: 1 }, { tierSeason: 999 }, { trackId: "typo_R01" }, { mode: "team" }]) {
        assert.equal(zo0({ type: "room", room: { ...v, ...change } }), undefined);
      }
      if (v.race) v.race.roster.pop();
      else v.members.pop();
      assert.equal(zo0(message), undefined);
    }
  }
});
