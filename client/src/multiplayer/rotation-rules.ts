import data from "./rotation.json";

export type SpecialGameplay = "speedDuo" | "itemDuo" | "miniGround" | "miniBoost" | "flagIndi" | "flagTeam";
export type RotationChannel = "RotationMode" | "flagTeam";
export type TeamNumber = 1 | 2 | 3 | 4;
export type RotationInfo = Omit<(typeof data.modes)[number], "gameplay" | "channel" | "tasks"> & {
  tasks: Array<{
    item?: { category: number; itemId: number; name: string; count: number; days: number };
    limit: number;
    lucci: number;
    rank: number;
    rp: number;
    stock: number;
    type: number;
  }>;
  gameplay: SpecialGameplay;
  channel: RotationChannel;
};
export const specialModes = data.modes as RotationInfo[];
export const flagTracks = data.tracks;
export const duoColors = data.duoColors;
export const duoPoints = data.duoPoints;
export const isFlag = (gameplay: unknown): gameplay is "flagTeam" | "flagIndi" =>
  gameplay === "flagTeam" || gameplay === "flagIndi";
export const isDuo = (gameplay: unknown): gameplay is "speedDuo" | "itemDuo" =>
  gameplay === "speedDuo" || gameplay === "itemDuo";

export function specialMode(gameplay: unknown): RotationInfo | undefined {
  return specialModes.find((m) => m.gameplay === gameplay);
}
export function specialModeName(gameplay: unknown): string | undefined {
  return specialMode(gameplay)?.name;
}
export function specialOpen(m: RotationInfo, now: number): boolean {
  const day = new Date(now + 8 * 3600000).getUTCDay();
  return now >= m.from && (!m.until || now < m.until) && (!m.days.length || m.days.includes(day));
}
export function teamNumber(value: unknown, duo: boolean): value is TeamNumber {
  return value === 1 || value === 2 || (duo && (value === 3 || value === 4));
}
export function duoSeatTeam(slot: number): TeamNumber {
  return (1 + Math.floor(slot / 2)) as TeamNumber;
}
export interface ArenaVector {
  x: number;
  y: number;
  z: number;
}
export interface FlagPose {
  position: ArenaVector;
  forward: ArenaVector;
}
export interface FlagPlayer {
  heldMs: number;
  captures: number;
  steals: number;
}
export interface FlagState {
  ruleset: "web-flag-v1";
  gameType: 7 | 8;
  spawns: FlagPose[];
  goals: [ArenaVector, ArenaVector];
  center: ArenaVector;
  position: ArenaVector;
  players: Record<string, FlagPlayer>;
  holder: string;
  since: number;
  readyAt: number;
  dropAt: number;
  sequence: number;
  scores: [number, number];
  overtime: boolean;
  outcome?: "timeout" | "left" | "golden";
}

type Data = Record<string, unknown>;
const dict = (x: unknown): x is Data => !!x && typeof x === "object" && !Array.isArray(x);
const count = (x: unknown) => Number.isSafeInteger(x) && Number(x) >= 0;
const vector = (x: unknown) => dict(x) && [x.x, x.y, x.z].every(Number.isFinite);

export function validFlagState(state: unknown, game: unknown, ids: Set<string>): state is FlagState {
  if (
    !dict(state) ||
    state.ruleset !== "web-flag-v1" ||
    state.gameType !== specialMode(game)?.gameType ||
    !vector(state.position) ||
    !vector(state.center) ||
    typeof state.holder !== "string" ||
    (state.holder !== "" && !ids.has(state.holder)) ||
    ![state.since, state.readyAt, state.dropAt, state.sequence].every(count) ||
    typeof state.overtime !== "boolean" ||
    (state.overtime && game !== "flagTeam") ||
    !Array.isArray(state.goals) ||
    state.goals.length !== 2 ||
    !state.goals.every(vector) ||
    !Array.isArray(state.scores) ||
    state.scores.length !== 2 ||
    !state.scores.every(count) ||
    !Array.isArray(state.spawns) ||
    state.spawns.length !== 8 ||
    !state.spawns.every((x) => dict(x) && vector(x.position) && vector(x.forward)) ||
    !dict(state.players) ||
    Object.keys(state.players).length !== ids.size
  )
    return false;
  for (const id of ids) {
    const p = state.players[id];
    if (!dict(p) || ![p.heldMs, p.captures, p.steals].every(count)) return false;
  }
  return (
    state.outcome === undefined ||
    state.outcome === "timeout" ||
    state.outcome === "left" ||
    (state.overtime && state.outcome === "golden")
  );
}

export function validFlagClock(room: Data, race: Data): boolean {
  const f = race.flag as FlagState;
  if (
    race.finishes !== undefined ||
    race.finishWindowMs !== undefined ||
    (room.phase === "finished") !== !!f.outcome
  )
    return false;
  if (room.phase === "loading") return race.finishDeadline === undefined;
  if (typeof race.startAt !== "number" || typeof race.finishDeadline !== "number") return false;
  const span = race.finishDeadline - race.startAt;
  if (span < 0 || (f.overtime && span < 180000) || span > (f.overtime ? 240000 : 180000)) return false;
  if ((!f.outcome || f.outcome === "timeout") && span !== (f.overtime ? 240000 : 180000)) return false;
  if (room.phase === "finished" && room.mode === "team") {
    if (!dict(race.teamScores) || race.teamScores[1] !== f.scores[0] || race.teamScores[2] !== f.scores[1])
      return false;
    if (f.outcome === "left") return race.winningTeam === undefined || teamNumber(race.winningTeam, false);
    const [a, b] = f.scores;
    return race.winningTeam === (a === b ? undefined : a > b ? 1 : 2);
  }
  return true;
}

export function validDuoRace(race: Data): boolean {
  if (!Array.isArray(race.roster) || race.roster.length < 4 || race.roster.length % 2 !== 0) return false;
  const counts = [0, 0, 0, 0, 0];
  for (const m of race.roster) {
    if (!dict(m) || !teamNumber(m.team, true)) return false;
    counts[m.team]!++;
  }
  if (counts.some((n) => n !== 0 && n !== 2)) return false;
  if (race.results === undefined) return true;
  if (!Array.isArray(race.results) || !dict(race.teamScores)) return false;
  const scores = [0, 0, 0, 0, 0];
  const order: number[] = [];
  for (const [i, result] of race.results.entries()) {
    if (!dict(result)) return false;
    const points = result.elapsedMs === null ? 0 : duoPoints[i + 1];
    const team = race.roster.find((m) => m.playerId === result.playerId)?.team;
    if (points === undefined || result.points !== points || !teamNumber(team, true)) return false;
    scores[team]! += points;
    order.push(team);
  }
  for (let team = 1; team <= 4; team++) if (scores[team] !== race.teamScores[team]) return false;
  const first = race.gameplay === "itemDuo" ? order[0] : order.find((i) => scores[i] === Math.max(...scores));
  return first !== undefined && first === race.winningTeam;
}

export function heldMs(f: FlagState, id: string, serverTime: number): number {
  const previous = f.players[id]?.heldMs ?? 0;
  return previous + (id === f.holder ? Math.max(0, serverTime - f.since) : 0);
}

export function flagStandings(f: FlagState, ids: string[], serverTime: number) {
  return ids
    .slice()
    .sort(
      (a, b) =>
        f.players[b]!.captures - f.players[a]!.captures ||
        heldMs(f, b, serverTime) - heldMs(f, a, serverTime) ||
        f.players[b]!.steals - f.players[a]!.steals,
    );
}
