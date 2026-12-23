import { errorCode, parseAccountSummary } from "../account/account-api";
import type { BrowserAccountSession } from "../account/browser-session";
import type { ContestScore } from "../account/rewards";
import { seasonError, type Range, type Reward } from "../season/api";
import { storyGhostSources } from "./ready-story";
import type { StoryMission } from "../story/story-data";

export interface ContestSlot {
  track: string;
  engine: number;
}
export interface ContestWeek {
  id: number;
  daily: number;
  slots: ContestSlot[];
}
export interface ContestSeason extends Range {
  id: number;
  chapter: number;
  number: number;
  weeks: ContestWeek[];
  fee: number;
  ticket: { category: number; itemId: number; count: number };
  bonus: number;
  prizes: { grade: number; stocks: number[]; emblem?: number }[][];
}
export interface ContestCatalog {
  seasons: ContestSeason[];
  speed: number;
  grades: { grade: number; rank: number; percent: number }[];
  rewards: Record<number, Reward>;
}
export interface ContestPosition {
  points: number;
  rank: number;
  total: number;
  grade: number;
}
export interface ContestRider extends ContestPosition {
  name: string;
  club: string;
  me: boolean;
  reported: boolean;
}
export interface ContestBest extends Omit<ContestScore, "total" | "weekly" | "previous"> {
  track: string;
  time: number;
  kart: number;
}
export interface ContestRecord {
  positions: ContestPosition[];
  best: Record<number, ContestBest[]>;
}
export interface ContestPrize extends ContestPosition {
  at: number;
  week: number;
  season: number;
  stocks: number[];
  emblem: number;
}
export interface Board extends ContestRecord {
  now: number;
  season: number;
  week: number;
  period: number;
  open: boolean;
  used: Record<string, number>;
  tickets: number;
  ranks: ContestRider[];
  awards: ContestPrize[];
}
export type ContestView = { board: Board; catalog: ContestCatalog };
export function contestError(e: unknown) {
  const messages: Record<string, string> = {
    SEASON_CLOSED: "本周比赛已关闭，请查看赛程。",
    COMPETITIVE_KART: "请装备符合本周引擎要求的赛车。",
    PRICE_CHANGED: "每日参与次数已更新，请重新确认费用。",
    ITEM_NOT_ENOUGH: "竞争排位赛门票不足。",
    INSUFFICIENT_FUNDS: "金币不足。",
    SEASON_LIMIT: "本赛季举报次数已用完。",
    SEASON_LOCKED: "该车手已不在前100名。",
  };
  return messages[errorCode(e) ?? ""] ?? seasonError(e);
}
const path = "/api/timeattack/competitive";
export class ContestApi {
  constructor(readonly session: BrowserAccountSession) {}
  async view(season = 0, week = 0) {
    return (await this.session.requestJson(`${path}?season=${season}&week=${week}`)) as ContestView;
  }
  async rider(season: number, week: number, name: string) {
    return (await this.session.requestJson(
      `${path}?season=${season}&week=${week}&rider=${encodeURIComponent(name)}`,
    )) as ContestRecord;
  }
  async report(season: number, week: number, rider: string) {
    return await this.session.requestJson(path + "/report", {
      method: "POST",
      body: JSON.stringify({ season, week, rider }),
    });
  }
  async enter(
    requestId: string,
    season: number,
    week: number,
    trackId: string,
    kart: number,
    ticket: boolean,
  ) {
    const body = JSON.stringify({ requestId, season, week, trackId, kart, ticket });
    const send = () => this.session.requestJson(path + "/enter", { method: "POST", body });
    const result = (await send().catch((e) => {
      if (errorCode(e) !== "DATA_SERVICE_UNAVAILABLE") throw e;
      return send();
    })) as { summary: unknown };
    this.session.applySummary(parseAccountSummary(result.summary));
    if (ticket) void this.session.refresh().catch(() => {});
  }
  async ghost(season: number, week: number, track: string) {
    const res = await this.session.authorizedFetch(
      `${path}?season=${season}&week=${week}&ghost=${encodeURIComponent(track)}`,
    );
    if (!res.ok) throw Error("无法读取本周比赛录像");
    const bytes = new Uint8Array(await res.arrayBuffer());
    const mission = { kind: "Shadow", track, laps: 0, speed: 7, timeLimitMs: 600000 } as StoryMission;
    return storyGhostSources(bytes, track, mission, { karts: [], characters: [] }).sources[0];
  }
}
