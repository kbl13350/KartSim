import data from "./tier.json";
import { tr } from "../i18n/locale";

export type TierMode = keyof typeof data.games;
export type TierSeason = (typeof data.seasons)[number];
export const tiers = data;
export function isTier(mode: unknown): mode is TierMode {
  return mode === "tierSpeed" || mode === "tierItem";
}
export function tierChannel(mode: TierMode) {
  return data.games[mode].channel;
}
export function tierName(mode: TierMode) {
  return tr(data.games[mode].name);
}
export function tierFromChannel(channel: unknown): TierMode | undefined {
  if (channel === tierChannel("tierSpeed")) return "tierSpeed";
  if (channel === tierChannel("tierItem")) return "tierItem";
  return;
}
export function tierOpen(s: TierSeason, at: number) {
  return at >= s.from && at < s.until && new Date(at + 8 * 3600000).getUTCHours() >= s.dailyHour;
}
/** Next change to the server's matching or claim window, in Beijing time. */
export function nextTierChange(season: TierSeason, now: number): number | undefined {
  const hour = 3600000, day = 24 * hour;
  const midnight = Math.floor((now + 8 * hour) / day) * day - 8 * hour;
  const changes = [season.from, season.until, season.reward.from, season.reward.until, season.period.until];
  if (now >= season.from && now < season.until) {
    changes.push(midnight + season.dailyHour * hour, midnight + day);
  }
  return changes.filter((time) => time > now).sort((a, b) => a - b)[0];
}
export function tierSeason(mode: TierMode, at: number) {
  const seasons = data.seasons.filter((s) => s.mode === mode);
  return (
    seasons.find((s) => s.period.from <= at && at < s.period.until) ??
    seasons.find((s) => s.from > at) ??
    seasons.at(-1)!
  );
}
export function tierLabel(grade: number) {
  if (grade === 1) return tr("王者");
  if (grade < 2 || grade > 26) return tr("定级中");
  return (
    tr(["钻石", "铂金", "黄金", "白银", "黄铜"][Math.floor((grade - 2) / 5)]!) + " " + (((grade - 2) % 5) + 1)
  );
}
export function tierGrade(mp: number) {
  return 26 - ([...data.grades].reverse().find((v) => mp >= v.minMP)?.rank ?? 0);
}
export function tierMapLevel(mp: number) {
  return Math.min(5, 6 - data.classes.findIndex((n) => mp >= n));
}

export function validTierRoom(v: Record<string, unknown>): boolean {
  if (!isTier(v.gameplay)) return v.tierSeason === undefined && v.tierAt === undefined;
  const s = data.seasons.find((s) => s.id === v.tierSeason && s.mode === v.gameplay);
  if (
    !s ||
    typeof v.tierAt !== "number" ||
    !Number.isSafeInteger(v.tierAt) ||
    !tierOpen(s, v.tierAt) ||
    v.channelName !== tierChannel(v.gameplay) ||
    v.capacity !== 8 ||
    v.mode !== "individual" ||
    v.resourceVersion !== "p3553" ||
    v.randomTrackCode !== undefined ||
    v.kickVote !== undefined ||
    v.autoStartAt !== undefined ||
    v.locked === true ||
    !Array.isArray(v.members) ||
    (v.phase === "open" && v.members.length !== 8) ||
    !v.members.every(
      (m) =>
        m?.equipment &&
        m.team === null &&
        !m.ai &&
        m.equipment.itemIds?.[3] >= 0 &&
        !data.excludedKarts.includes(m.equipment.itemIds[3]),
    ) ||
    !data.games[v.gameplay].levels.some((ids) => ids.includes(String(v.trackId)))
  )
    return false;
  const race = v.race as Record<string, unknown> | undefined;
  return (
    !race ||
    (race.tierSeason === s.id &&
      race.tierAt === v.tierAt &&
      Array.isArray(race.roster) &&
      race.roster.length === 8 &&
      race.trackId === v.trackId)
  );
}
export function assertTierRace(room: Record<string, unknown>, race: Record<string, unknown>) {
  if (
    !validTierRoom(room) ||
    race.tierSeason !== room.tierSeason ||
    race.tierAt !== room.tierAt ||
    (isTier(room.gameplay) &&
      (race.gameplay !== room.gameplay ||
        race.channelName !== room.channelName ||
        race.trackId !== room.trackId ||
        !Array.isArray(race.roster) ||
        race.roster.length !== 8))
  )
    throw Error("等级赛名单、赛季或地图不匹配");
}

export type TierQueue =
  | { type: "tier-queue"; waiting: false; code: string }
  | { type: "tier-queue"; waiting: true; season: number; mp: number; elapsedMs: number; count: number };
export function validTierQueue(v: Record<string, unknown>) {
  if (v.waiting === false) return typeof v.code === "string" && /^[A-Z_]{0,64}$/.test(v.code);
  const positive = (n: unknown): n is number => typeof n === "number" && Number.isSafeInteger(n) && n >= 0;
  return (
    v.waiting === true &&
    data.seasons.some((s) => s.id === v.season) &&
    positive(v.mp) &&
    positive(v.elapsedMs) &&
    positive(v.count) &&
    v.count > 0 &&
    v.count <= 8
  );
}
