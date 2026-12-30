import { duoSeatTeam, flagTracks, isFlag, isDuo, specialModes, specialMode, validDuoRace, validFlagClock, validFlagState, type FlagState, type SpecialGameplay, type TeamNumber, type RotationChannel } from "./rotation-rules";
import { validTierRoom } from "./tier-rules";
import { validDraws, seasonRP, rpPool, type Draws } from "./season-rp";
/** Validation of the full `room` server event payload (release function `bP`). */

import { BRAVE_CAPACITIES, BRAVE_CHANNEL, BRAVE_TRACK_ID, isBraveRaceRules, isBraveRoster } from "./lobby-brave-mode";
import { isBrawl, isBrawlRaceRules, isBrawlTrack, roomSlotCount } from "./lobby-brawl-mode";
import { ITEM_CHANNELS, isItemChannel, isItemRaceRules, itemChannelMismatch } from "./lobby-item-mode";
import { isDeathmatchState, type DeathmatchState } from "./deathmatch-rules";
import { isDeathmatchTrack } from "./lobby-deathmatch-mode";
import { validateDeathmatchRace } from "./deathmatch-validation";

export type ResourceVersion = "p3528" | "p3543" | "p3553";
export type RoomMode = "individual" | "team";
export type Gameplay = SpecialGameplay | "ordinary" | "grip" | "shadow" | "roadblock" | "lte" | "giant" | "rp" | "rpSpeed" | "rpItem" | "tierSpeed" | "tierItem" |
  "item" | "brawl" | "brave" | "deathmatch";
export type RoomPhase = "open" | "loading" | "countdown" | "racing" | "finished";
export type ChannelName = RotationChannel | "speedIndiCombine" | "speedTeamCombine" |
  "speedIndiInfinit" | "speedTeamInfinit" | "itemIndiCombine" | "itemTeamCombine" | "bokbulbokSpeedIndi" | "bokbulbokItemNewItemIndi" |
  "tierMatching_speedIndi" | "tierMatching_itemNewItemIndi";

export interface RoomEquipment {
  itemIds: Record<number, number>;
  kartSerial: number;
  valueAt3E: number;
  exceedType: number;
  systemKart?: string;
  systemKartVariant?: string;
}

export interface RoomMember {
  gm?: boolean;
  playerId: string;
  name: string;
  slot: number;
  ready: boolean;
  team: TeamNumber | null;
  changing?: boolean;
  initial?: string;
  /** "mobile": at a phone client. */
  device?: string;
  equipment?: RoomEquipment;
  /** A 50人乱斗 AI racer (race rosters only). */
  ai?: true;
}

export interface ChatMessage {
  sequence: number;
  playerId: string;
  name: string;
  text: string;
  /** "mobile": said at a phone client. */
  device?: string;
}

export interface KickVote {
  voteId: string;
  targetId: string;
  eligibleIds: string[];
  yesIds: string[];
  noIds: string[];
  deadline: number;
}

// The released race validator coerces these IDs with String(), so the type
// cannot promise a string even when the matching roster ID is a string.
export interface RaceFinish { playerId: unknown; elapsedMs: number }
export interface RaceResult {
  playerId: unknown;
  rank: number;
  elapsedMs: number | null;
  points: number;
  /** 道具赛 result titles (ITEM_MODE.md C.9), internal keys; item races only. */
  titles?: ItemRaceTitle[];
}

/**
 * Item race result titles (`stage_mqGameFinal.rho/title_icons/namemap@zz.bml`,
 * ITEM_MODE.md C.9), in the namemap order.
 */
export const ITEM_RACE_TITLES = [
  "perfectAim", "ironWall", "turret", "flyKing", "carpetBomb", "cloudyDay", "magnetic",
  "invasion", "speedWar", "perfectStart", "onlyOne", "safetyFirst",
] as const;
export type ItemRaceTitle = (typeof ITEM_RACE_TITLES)[number];

function validTitles(value: unknown): value is ItemRaceTitle[] {
  return Array.isArray(value) && value.length <= ITEM_RACE_TITLES.length &&
    value.every(title => ITEM_RACE_TITLES.includes(title as ItemRaceTitle)) &&
    new Set(value).size === value.length;
}

export interface RaceSnapshot {
  tierSeason?: number;
  tierAt?: number;
  raceId: string;
  channelName: ChannelName;
  gameplay?: Gameplay;
  trackId: string;
  loadingDeadline: number;
  roster: RoomMember[];
  loadedIds: string[];
  returnedIds?: string[];
  startAt?: number;
  finishWindowMs?: number;
  finishDeadline?: number;
  raceOverAt?: number;
  finishes?: RaceFinish[];
  results?: RaceResult[];
  chat?: ChatMessage[];
  flag?: FlagState;
  winningTeam?: TeamNumber;
  teamScores?: { 1: number; 2: number; 3?: number; 4?: number };
  rp?: Draws;
  lte?: { ruleset: "web-lte-v1"; featureSet: "dodge-trial" };
  giant?: { ruleset: "p948-giant-p3553-web-v1" };
  roadblock?: { ruleset: "web-roadblock-v1"; runnerId: unknown;
    limitMs: 180000; noRunnerManualReset: true };
  roadblockOutcome?: { runnerWon: boolean; reason: "finish" | "timeout" | "runner-left";
    endAt: number };
  /** Item race rules (ITEM_MODE.md 5); item rooms only. */
  item?: { ruleset: "web-item-v1"; table: "indi" | "team" };
  /** 50人乱斗 rules and AI racers (server-go/BRAWL.md); brawl rooms only. */
  brawl?: { ruleset: "web-brawl-v1"; aiIds: string[] };
  /** Original opposing-direction team speed rules. */
  brave?: { ruleset: "web-brave-v1"; forwardTeam: 1 | 2 };
  deathmatch?: DeathmatchState;
  startSlots?: Record<string, number>;
  /** Account rewards after the race (ECONOMY.md 2.1); see account/rewards.ts. */
  rewards?: Record<string, { exp: number; lucci: number }>;
  /** 隊伍隨機分配 (not in the release): the teams of this race were dealt at the start. */
  randomTeam?: boolean;
}

export interface RoomSnapshot {
  tierSeason?: number;
  tierAt?: number;
  roomId: string;
  revision: number;
  name: string;
  mode: RoomMode;
  capacity: number;
  speedVersion: "国服";
  channelName: ChannelName;
  speed: 4 | 7;
  gameplay?: Gameplay;
  resourceVersion: ResourceVersion;
  hostId: string;
  phase: RoomPhase;
  members: RoomMember[];
  trackId?: string;
  randomTrackCode?: number;
  autoStartAt?: number;
  closedSlots?: number[];
  kickVote?: KickVote;
  locked?: boolean;
  /** 隊伍隨機分配 (team rooms, not in the release): the host lets the server deal the teams at the start. */
  randomTeam?: boolean;
  chat?: ChatMessage[];
  raceError?: "LOAD_TIMEOUT" | "LOAD_FAILED" | "MEMBER_LEFT" | "HOST_CANCELLED" | "NO_ENABLED_TRACKS";
  race?: RaceSnapshot;
}

type Data = Record<string, unknown>;

const channelRules: Record<ChannelName, { mode: RoomMode; speed: 4 | 7 }> = {
  flagTeam: {mode:"team", speed:7},
  RotationMode: {mode:"individual", speed:7},
  tierMatching_speedIndi: { mode: "individual", speed: 7 },
  tierMatching_itemNewItemIndi: { mode: "individual", speed: 7 },
  bokbulbokSpeedIndi: { mode:"individual",speed:7 },
  bokbulbokItemNewItemIndi: { mode:"individual",speed:7 },
  speedIndiCombine: { mode: "individual", speed: 7 },
  speedTeamCombine: { mode: "team", speed: 7 },
  speedIndiInfinit: { mode: "individual", speed: 4 },
  speedTeamInfinit: { mode: "team", speed: 4 },
  itemIndiCombine: { mode: ITEM_CHANNELS.itemIndiCombine.mode, speed: 7 },
  itemTeamCombine: { mode: ITEM_CHANNELS.itemTeamCombine.mode, speed: 7 },
};
const gameplayNames = new Set<Gameplay>([
  ...specialModes.map(m => m.gameplay),
  "ordinary", "grip", "shadow", "roadblock", "lte", "giant", "rp", "rpSpeed", "rpItem", "tierSpeed", "tierItem", "item", "brawl", "brave", "deathmatch",
]);
const randomTrackCodes = new Set([0, 3, 4, 5, 6, 7, 8, 30, 40]);
/** Item rooms draw the item hot 1-5, all, new, crazy and reverse pools; 40 is 竞速随机. */
const itemRandomTrackCodes = new Set([0, 3, 4, 5, 6, 7, 8, 20, 30]);
const equipmentSlots = [
  1, 2, 3, 4, 8, 9, 10, 11, 12, 16, 17, 18, 20, 21, 52, 26, 27, 30, 31,
  32, 36, 43, 45, 44, 46, 58, 59, 61, 70, 68, 69, 71, 76, 77, 78,
];
const giantTracks = new Set([
  "village_R01", "village_I04", "village_I05", "forest_I03", "forest_I04",
  "forest_I05", "forest_I07", "desert_I03", "ice_I03", "tomb_I04",
  "pirate_I03", "moonhill_I01", "moonhill_I03", "gold_I01", "gold_I03",
  "china_I01", "china_I04",
]);
const lteTracks = new Set(["jurassic_R02", "beach_R05", "moonhill_R06"]);
const roadblockTracks = new Set([
  "desert_I01", "village_I02", "village_R01", "ice_I05", "ice_R04", "tomb_I01",
  "tomb_R01", "mine_I02", "fairy_I04", "china_I02", "castle_I02", "castle_I03",
  "castle_I06", "park_R01", "steam_I01", "jurassic_R01", "forest_I01_rvs",
  "forest_I05_rvs", "forest_I07_rvs", "village_I01_rvs", "village_I13_rvs",
  "ice_I02_rvs", "ice_I04_rvs", "northeu_I04_rvs",
]);

function record(value: unknown): value is Data {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function text(value: unknown, min: number, max: number): value is string {
  return typeof value === "string" && [...value].length >= min &&
    [...value].length <= max && !/[\u0000-\u001f\u007f]/u.test(value);
}

function integer(value: unknown, min: number, max: number): value is number {
  return Number.isSafeInteger(value) && Number(value) >= min && Number(value) <= max;
}

function finiteNonnegative(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= 0;
}

function trackId(value: unknown): value is string {
  return typeof value === "string" && /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(value);
}

function validGameplay(value: unknown): value is Gameplay {
  return typeof value === "string" && gameplayNames.has(value as Gameplay);
}

function channel(value: unknown): value is ChannelName {
  return typeof value === "string" && Object.hasOwn(channelRules, value);
}

function gameplayForChannel(gameplay: unknown, channelName: unknown,
  version: unknown): boolean {
  if ((gameplay !== undefined && !validGameplay(gameplay)) || !channel(channelName) ||
      itemChannelMismatch(gameplay, channelName)) return false;
  if (specialMode(gameplay)) return version === "p3553";
  if (gameplay === "brave") return channelName === BRAVE_CHANNEL && version === "p3553";
  if (gameplay === "deathmatch") return channelName === "speedTeamCombine" && version === "p3553";
  if (gameplay === "item") return version === undefined || version === "p3553";
  if (gameplay === "roadblock" || gameplay === "giant" || isBrawl(gameplay)) {
    return channelName === "speedIndiCombine" && (version === undefined || version === "p3553");
  }
  if (seasonRP(gameplay) || gameplay === "rp") return version === undefined || version === "p3553";
  if (gameplay === "lte") {
    return channelRules[channelName].speed === 7 && (version === undefined || version === "p3553");
  }
  return gameplay === undefined || gameplay === "ordinary" ||
    ((gameplay === "shadow" || channelRules[channelName].speed === 7) &&
      (version === undefined || version === "p3553"));
}

function validChat(value: unknown): value is ChatMessage {
  return record(value) && integer(value.sequence, 1, Number.MAX_SAFE_INTEGER) &&
    text(value.playerId, 1, 64) && text(value.name, 1, 18) &&
    text(value.text, 1, 120) && !!value.text.trim() &&
    (value.device === undefined || text(value.device, 1, 16));
}

function validChatList(value: unknown): value is ChatMessage[] {
  return Array.isArray(value) && value.length <= 32 && value.every(validChat);
}

function validEquipment(value: unknown): value is RoomEquipment {
  if (!record(value) || !record(value.itemIds)) return false;
  const ids = value.itemIds;
  const unsigned = (entry: unknown, max: number): boolean =>
    Number.isInteger(entry) && Number(entry) >= 0 && Number(entry) <= max;
  return Object.keys(ids).length === equipmentSlots.length &&
    equipmentSlots.every(slot => unsigned(ids[slot], 65535)) &&
    Number(ids[1]) > 0 && unsigned(value.kartSerial, 65535) &&
    unsigned(value.valueAt3E, 255) && unsigned(value.exceedType, 65535) &&
    (ids[3] === 0 ? trackId(value.systemKart) : value.systemKart === undefined) &&
    (value.systemKartVariant === undefined ||
      (ids[3] === 0 && trackId(value.systemKartVariant)));
}

function validMembers(value: unknown, capacity: number, hostId: string, slotCount = 8,
  aiAllowed = false, duo = false): { ids: Set<string>; slots: Set<number> } | undefined {
  if (!Array.isArray(value) || value.length < 1 || value.length > capacity) return undefined;
  const ids = new Set<string>();
  const slots = new Set<number>();
  for (const member of value) {
    if (!record(member) || !text(member.playerId, 1, 64) ||
        !text(member.name, 1, 18) || !integer(member.slot, 0, slotCount - 1) ||
        (member.ai !== undefined && (member.ai !== true || !aiAllowed)) ||
        typeof member.ready !== "boolean" ||
        (duo ? member.slot >= capacity || member.team !== duoSeatTeam(member.slot) :
          member.team !== null && member.team !== 1 && member.team !== 2) ||
        ids.has(member.playerId) || slots.has(member.slot) ||
        (member.gm !== undefined && typeof member.gm !== "boolean") ||
        (member.changing !== undefined && typeof member.changing !== "boolean") ||
        (member.initial !== undefined && !text(member.initial, 0, 64)) ||
        (member.device !== undefined && !text(member.device, 1, 16)) ||
        (member.equipment !== undefined && !validEquipment(member.equipment))) return undefined;
    ids.add(member.playerId);
    slots.add(member.slot);
  }
  return ids.has(hostId) ? { ids, slots } : undefined;
}

function validKickVote(value: unknown, memberIds: Set<string>, hostId: string,
  phase: unknown, slotCount = 8): value is KickVote {
  if (!record(value) || !text(value.voteId, 1, 64) ||
      !text(value.targetId, 1, 64) || !Array.isArray(value.eligibleIds) ||
      !Array.isArray(value.yesIds) || !Array.isArray(value.noIds) ||
      !finiteNonnegative(value.deadline)) return false;
  const eligible = new Set<unknown>(value.eligibleIds);
  return eligible.size === value.eligibleIds.length && value.eligibleIds.length <= slotCount - 1 &&
    value.eligibleIds.every((id: unknown) => text(id, 1, 64)) &&
    value.yesIds.every((id: unknown) => eligible.has(id)) &&
    value.noIds.every((id: unknown) => eligible.has(id)) &&
    new Set([...value.yesIds, ...value.noIds]).size ===
      value.yesIds.length + value.noIds.length &&
    phase === "open" && memberIds.has(value.targetId) &&
    !value.eligibleIds.some((id: string) => !memberIds.has(id) || id === value.targetId) &&
    value.yesIds.includes(hostId) && !value.eligibleIds.includes(value.targetId);
}

function validModeData(race: Data, gameplay: Gameplay, rosterIds: Set<string>): boolean {
  if (seasonRP(gameplay) && !rpPool(gameplay)!.tracks.includes(String(race.trackId))) return false;
  if (gameplay === "rp" || seasonRP(gameplay) ? !validDraws(race.rp, [...rosterIds], gameplay) :
    race.rp !== undefined) return false;
  if (gameplay === "lte" ?
      !(record(race.lte) && race.lte.ruleset === "web-lte-v1" &&
        race.lte.featureSet === "dodge-trial" && lteTracks.has(String(race.trackId))) :
      race.lte !== undefined) return false;
  if (gameplay === "giant" ?
      !(record(race.giant) && race.giant.ruleset === "p948-giant-p3553-web-v1" &&
        giantTracks.has(String(race.trackId))) : race.giant !== undefined) return false;
  const special = specialMode(gameplay);
  if (isFlag(gameplay) ? !flagTracks.includes(String(race.trackId)) ||
      !validFlagState(race.flag, gameplay, rosterIds) : race.flag !== undefined) return false;
  if (gameplay === "item" || gameplay === "rpItem" || gameplay === "tierItem" || special?.item ?
      !isItemRaceRules(race.item, race.channelName === "itemTeamCombine" || !!special?.team) :
      race.item !== undefined) return false;
  if (isBrawl(gameplay) ?
      !(isBrawlRaceRules(race.brawl, race.roster as unknown[]) && isBrawlTrack(race.trackId)) :
      race.brawl !== undefined) return false;
  if (gameplay === "brave" ?
      !(isBraveRaceRules(race.brave) && race.trackId === BRAVE_TRACK_ID &&
        isBraveRoster(race.roster)) : race.brave !== undefined) return false;
  if (gameplay === "deathmatch" ? !isDeathmatchState(race.deathmatch, rosterIds) : race.deathmatch !== undefined) return false;
  return true;
}

function validDeathmatchRace(room: Data, race: Data, rosterIds: Set<string>): boolean {
  try { validateDeathmatchRace(room, race); } catch { return false; }
  const state = race.deathmatch as DeathmatchState;
  if (race.roadblock !== undefined || race.roadblockOutcome !== undefined ||
      race.finishWindowMs !== undefined || race.finishes !== undefined ||
      (race.chat !== undefined && !validChatList(race.chat)) ||
      !record(race.teamScores) || race.teamScores[1] !== state.scores[1] || race.teamScores[2] !== state.scores[2]) return false;
  if (room.phase === "loading") return race.startAt === undefined && race.finishDeadline === undefined &&
    race.raceOverAt === undefined && race.results === undefined && state.outcome === undefined && race.winningTeam === undefined;
  if (!finiteNonnegative(race.startAt) || !Array.isArray(race.loadedIds) || race.loadedIds.length !== 8) return false;
  if (room.phase !== "finished") return race.finishDeadline === race.startAt + state.timeLimitMs &&
    race.raceOverAt === undefined && race.results === undefined && state.outcome === undefined && race.winningTeam === undefined;
  const outcome = state.outcome;
  if (!outcome || outcome.endedAt < race.startAt || outcome.endedAt > race.startAt + state.timeLimitMs ||
      race.finishDeadline !== outcome.endedAt || race.raceOverAt !== outcome.endedAt + 3000 ||
      (outcome.winningTeam === 0 ? race.winningTeam !== undefined : race.winningTeam !== outcome.winningTeam) ||
      !Array.isArray(race.results) || race.results.length !== rosterIds.size) return false;
  const seen = new Set<string>();
  return race.results.every((result: unknown, index: number) => {
    if (!record(result) || !rosterIds.has(String(result.playerId)) || seen.has(String(result.playerId)) ||
        result.rank !== index + 1 || result.elapsedMs !== null || !integer(result.points, 0, Number.MAX_SAFE_INTEGER) ||
        result.points !== state.players[String(result.playerId)]?.kills || result.titles !== undefined) return false;
    seen.add(String(result.playerId));
    return true;
  });
}

function validRoadblockRace(room: Data, race: Data, rosterIds: Set<string>): boolean {
  const rules = race.roadblock;
  if (!record(rules) || rules.ruleset !== "web-roadblock-v1" ||
      !rosterIds.has(String(rules.runnerId)) || rules.limitMs !== 180000 ||
      rules.noRunnerManualReset !== true ||
      (race.roster as unknown[]).length < 5 || !roadblockTracks.has(String(race.trackId)) ||
      race.finishWindowMs !== undefined || race.winningTeam !== undefined ||
      race.teamScores !== undefined) return false;
  if (room.phase === "loading") {
    return race.startAt === undefined && race.finishDeadline === undefined &&
      race.roadblockOutcome === undefined && race.results === undefined &&
      race.raceOverAt === undefined && race.finishes === undefined;
  }
  if (!finiteNonnegative(race.startAt) || !Array.isArray(race.loadedIds) ||
      race.loadedIds.length < 5 || !race.loadedIds.includes(rules.runnerId) ||
      race.finishDeadline !== race.startAt + 180000) return false;
  if (room.phase !== "finished") {
    return race.roadblockOutcome === undefined && race.results === undefined &&
      race.raceOverAt === undefined && race.finishes === undefined;
  }
  const outcome = race.roadblockOutcome;
  if (!record(outcome) || typeof outcome.runnerWon !== "boolean" ||
      !["finish", "timeout", "runner-left"].includes(String(outcome.reason)) ||
      !finiteNonnegative(outcome.endAt) || outcome.endAt < race.startAt ||
      outcome.endAt > race.finishDeadline ||
      outcome.runnerWon !== (outcome.reason === "finish") ||
      race.raceOverAt !== outcome.endAt + 3000 ||
      !Array.isArray(race.results) || race.results.length !== 0 ||
      (outcome.reason === "timeout" && outcome.endAt !== race.finishDeadline)) return false;
  if (outcome.reason === "finish") {
    return Array.isArray(race.finishes) && race.finishes.length === 1 &&
      record(race.finishes[0]) && race.finishes[0].playerId === rules.runnerId &&
      race.finishes[0].elapsedMs === outcome.endAt - race.startAt;
  }
  return race.finishes === undefined;
}

function validOrdinaryRace(room: Data, race: Data, rosterIds: Set<string>): boolean {
  if (race.roadblock !== undefined || race.roadblockOutcome !== undefined ||
      (race.finishWindowMs !== undefined && race.finishWindowMs !== 10000) ||
      (race.chat !== undefined && !validChatList(race.chat))) return false;
  if (race.finishes !== undefined) {
    if (!Array.isArray(race.finishes) || race.finishes.length > (race.roster as unknown[]).length ||
        !race.finishes.every(finish => record(finish) &&
          rosterIds.has(String(finish.playerId)) && integer(finish.elapsedMs, 0, 4294967294)) ||
        new Set(race.finishes.map(finish => finish.playerId)).size !== race.finishes.length) return false;
  }
  for (const deadline of [race.finishDeadline, race.raceOverAt]) {
    if (deadline !== undefined && !finiteNonnegative(deadline)) return false;
  }
  const flag = isFlag(room.gameplay);
  const duo = isDuo(room.gameplay);
  const item = isItemChannel(room.channelName) || specialMode(room.gameplay)?.item;
  if (flag && !validFlagClock(room, race) || duo && !validDuoRace(race)) return false;
  if (!flag && race.finishDeadline !== undefined &&
      (!(race.finishes as unknown[] | undefined)?.length || race.finishWindowMs !== 10000)) return false;
  if (room.phase === "finished") {
    if (race.finishDeadline === undefined ||
        race.raceOverAt !== Number(race.finishDeadline) + 6000 ||
        !Array.isArray(race.results) ||
        race.results.length !== (race.loadedIds as unknown[]).length) return false;
    if (room.mode === "team" && !flag && !duo) {
      if (race.winningTeam !== 1 && race.winningTeam !== 2) return false;
      if (!record(race.teamScores) || !integer(race.teamScores[1], 0, 39) ||
          !integer(race.teamScores[2], 0, 39)) return false;
      // 组队道具赛: the first finisher's team wins; points do not decide it.
      if (item &&
          !firstFinisherTeamWon(race, race.winningTeam)) return false;
    } else if (room.mode !== "team" && (race.winningTeam !== undefined || race.teamScores !== undefined)) return false;
    const seen = new Set<string>();
    for (const [index, result] of race.results.entries()) {
      if (!record(result) || !(race.loadedIds as unknown[]).includes(String(result.playerId)) ||
          seen.has(String(result.playerId)) || result.rank !== index + 1 ||
          !(result.elapsedMs === null || integer(result.elapsedMs, 0, 4294967294)) ||
          typeof result.points !== "number" || !integer(result.points + 5, 0, 15) ||
          (result.titles !== undefined &&
            (!item || !validTitles(result.titles)))) return false;
      seen.add(String(result.playerId));
    }
  } else if (race.raceOverAt !== undefined || race.results !== undefined ||
      race.winningTeam !== undefined || race.teamScores !== undefined) return false;
  return room.phase === "loading" ? race.startAt === undefined :
    finiteNonnegative(race.startAt) && (race.loadedIds as unknown[]).length > 0;
}

/** The rank 1 result finished and belongs to the winning team. */
function firstFinisherTeamWon(race: Data, winningTeam: 1 | 2): boolean {
  const first = (race.results as unknown[])[0];
  if (!record(first) || first.elapsedMs === null) return false;
  const member = (race.roster as unknown[]).find(entry =>
    record(entry) && entry.playerId === String(first.playerId));
  return record(member) && member.team === winningTeam;
}

/** Marks the roster pass of isValidRoomSnapshot, where AI racers may appear. */
const rosterCheck = Symbol("roster");

/** Mirrors the released client's acceptance boundary for JSON room snapshots. */
export function isValidRoomSnapshot(value: unknown): value is RoomSnapshot {
  if (!record(value) || !text(value.roomId, 1, 64) ||
      !integer(value.revision, 1, Number.MAX_SAFE_INTEGER) || !text(value.name, 1, 18) ||
      (value.mode !== "individual" && value.mode !== "team") ||
      !integer(value.capacity, 2, roomSlotCount(value.gameplay)) || value.speedVersion !== "国服" ||
      !channel(value.channelName) ||
      (value.channelName === "RotationMode" ? (specialMode(value.gameplay)?.team ? "team" : "individual") :
        channelRules[value.channelName].mode) !== value.mode ||
      channelRules[value.channelName].speed !== value.speed ||
      !gameplayForChannel(value.gameplay, value.channelName, value.resourceVersion) ||
      !["p3528", "p3543", "p3553"].includes(String(value.resourceVersion)) ||
      !text(value.hostId, 1, 64) ||
      !["open", "loading", "countdown", "racing", "finished"].includes(String(value.phase)) ||
      (value.trackId !== undefined && !trackId(value.trackId)) ||
      (value.randomTrackCode !== undefined &&
        (typeof value.randomTrackCode !== "number" ||
          !(value.gameplay === "item" || specialMode(value.gameplay)?.item ? itemRandomTrackCodes : randomTrackCodes)
            .has(value.randomTrackCode) || value.resourceVersion !== "p3553" ||
          value.trackId !== undefined)) ||
      (value.trackId === undefined && value.randomTrackCode === undefined) ||
      (value.autoStartAt !== undefined &&
        (value.phase !== "open" || !finiteNonnegative(value.autoStartAt))) ||
      (value.closedSlots !== undefined &&
        (!Array.isArray(value.closedSlots) || value.closedSlots.length > roomSlotCount(value.gameplay) ||
          new Set(value.closedSlots).size !== value.closedSlots.length ||
          !value.closedSlots.every(slot => integer(slot, 0, roomSlotCount(value.gameplay) - 1))))) return false;
  // A race roster (validated as members below) carries a 50人乱斗 race's AI racers.
  const members = validMembers(value.members, value.capacity, value.hostId,
    roomSlotCount(value.gameplay),
    isBrawl(value.gameplay) && (value as Record<symbol, unknown>)[rosterCheck] === true, isDuo(value.gameplay));
  if (!members || (value.locked !== undefined && typeof value.locked !== "boolean") ||
      (value.chat !== undefined && !validChatList(value.chat))) return false;
  if (value.kickVote !== undefined &&
      !validKickVote(value.kickVote, members.ids, value.hostId, value.phase,
        roomSlotCount(value.gameplay))) return false;
  if (value.randomTeam !== undefined &&
      (typeof value.randomTeam !== "boolean" || value.mode !== "team")) return false;
  const capacity = value.capacity as number;
  const gameplay: Gameplay = value.gameplay === undefined ? "ordinary" : value.gameplay as Gameplay;
  if (!validTierRoom(value)) return false;
  if (isDuo(gameplay) && (capacity < 4 || capacity % 2 !== 0)) return false;
  if (isFlag(gameplay) && (value.randomTrackCode !== undefined ? value.randomTrackCode !== 0 :
      !flagTracks.includes(String(value.trackId)))) return false;
  if ((seasonRP(gameplay) && (value.randomTrackCode !== undefined ? value.randomTrackCode !== 0 :
        !rpPool(gameplay)!.tracks.includes(String(value.trackId)))) ||
      (gameplay === "brave" &&
        (!BRAVE_CAPACITIES.includes(capacity as 4 | 6 | 8) || value.trackId !== BRAVE_TRACK_ID ||
          value.randomTrackCode !== undefined)) ||
      (gameplay === "deathmatch" && (capacity !== 8 ||
        (Array.isArray(value.closedSlots) && value.closedSlots.length !== 0) ||
        (value.randomTrackCode !== undefined ? value.randomTrackCode !== 0 : !isDeathmatchTrack(value.trackId)))) ||
      (gameplay === "roadblock" &&
        (capacity < 5 || value.randomTrackCode !== 0 || value.trackId !== undefined)) ||
      (gameplay === "lte" && (value.randomTrackCode !== 0 || value.trackId !== undefined)) ||
      (gameplay === "giant" &&
        (value.randomTrackCode !== undefined ? value.randomTrackCode !== 0 :
          !giantTracks.has(String(value.trackId ?? "")))) ||
      (isBrawl(gameplay) &&
        (value.randomTrackCode !== undefined ? value.randomTrackCode !== 0 :
          !isBrawlTrack(value.trackId))) ||
      (Array.isArray(value.closedSlots) && value.closedSlots.some(slot =>
        members.slots.has(slot) ||
        (value.mode === "team" && !isDuo(gameplay) ? slot % 4 >= capacity / 2 : slot >= capacity))) ||
      (value.raceError !== undefined &&
        !["LOAD_TIMEOUT", "LOAD_FAILED", "MEMBER_LEFT", "HOST_CANCELLED", "NO_ENABLED_TRACKS"]
          .includes(String(value.raceError)))) return false;
  if (value.phase === "open") return value.race === undefined;
  const race = value.race;
  if (!record(race) || race.channelName !== value.channelName ||
      race.tierSeason !== value.tierSeason || race.tierAt !== value.tierAt ||
      !gameplayForChannel(race.gameplay, race.channelName, value.resourceVersion) ||
      (race.gameplay === undefined ? "ordinary" : race.gameplay) !== gameplay ||
      !text(race.raceId, 1, 64) || !trackId(race.trackId) ||
      (value.randomTrackCode === undefined && race.trackId !== value.trackId) ||
      !finiteNonnegative(race.loadingDeadline) ||
      !Array.isArray(race.roster) || !Array.isArray(race.loadedIds) ||
      !isValidRoomSnapshot({ ...value, phase: "open", race: undefined, members: race.roster,
        // Brave start positions are drawn from all four positions on each side.
        ...(gameplay === "brave" ? { closedSlots: undefined } : {}),
        [rosterCheck]: true })) return false;
  if (race.randomTeam !== undefined &&
      (typeof race.randomTeam !== "boolean" || value.mode !== "team")) return false;
  const rosterIds = new Set<string>(race.roster.map((member: RoomMember) => member.playerId));
  if (race.roster.some((member: RoomMember) => !member.equipment) ||
      new Set(race.loadedIds).size !== race.loadedIds.length ||
      // Members outside the roster joined after the start and wait for the next race.
      !race.loadedIds.every((id: unknown) => typeof id === "string" && rosterIds.has(id)) ||
      (race.returnedIds !== undefined &&
        (value.phase !== "finished" || !Array.isArray(race.returnedIds) ||
          new Set(race.returnedIds).size !== race.returnedIds.length ||
          !race.returnedIds.every((id: unknown) => typeof id === "string" && rosterIds.has(id)))) ||
      !validModeData(race, gameplay, rosterIds)) return false;
  return gameplay === "deathmatch" ? validDeathmatchRace(value, race, rosterIds) :
    gameplay === "roadblock" ? validRoadblockRace(value, race, rosterIds) :
    validOrdinaryRace(value, race, rosterIds);
}
