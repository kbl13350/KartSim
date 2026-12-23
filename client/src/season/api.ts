import type { BrowserAccountSession } from "../account/browser-session";
import { AccountServiceError, errorCode } from "../account/account-api";
import { newRequestId } from "../shop/shop-api";

export type Range = { from: number; until: number };
export type Goods = { category: number; itemId: number; count: number; name: string; days?: number };
export type Reward = { stockId: number; name: string; items: Goods[] };
export type Stage = { level: number; points: number; stocks: number[]; upgrade?: number[] };
export type Track = { kind: string; item: number; price: number; stages: Stage[] };
export type PassQuest = { id: number; desc: string; points: number; goal: number };
export type Task = Range & {
  id: number;
  group: string;
  kind: number;
  desc: string;
  name: string;
  pre?: number;
  target?: number;
  rule?: string;
  shortcut?: number;
  game?: number;
  difficulty?: number;
  retry?: boolean;
  emblem?: number;
  goal: number;
  stocks: number[];
  reset: string;
};
export type Offer = Range & {
  id: string;
  group: string;
  label: string;
  limit: number;
  reset: string;
  order: number;
  costs: Goods[];
  stocks: number[];
};
export type Timed = Range & {
  id: number;
  title: string;
  minutes: number;
  stocks: number[];
  start: number;
  end: number;
};
export type BattleRider = {
  character: number;
  name: string;
  kart: number;
  color: number;
  dye: number;
  uniform?: number;
  balloon?: number;
  headBand?: number;
  goggle?: number;
  handGearL?: number;
};
export type BattleTeam = Range & {
  id: number;
  title: string;
  name: string;
  level: number;
  riders: BattleRider[];
  specials: string[];
};
export type BattleRules = { speedCm: number; useProb: number; useGap: number; saProb: number; saGap: number };
export type BattlePlan = { track: string; team: number; difficulty: number };
export type BattleRun = BattlePlan & { start: number; key: string; level: number };
export type Campaign = BattleTeam & {
  courses: { id: string; title: string; laps: number; minimum: number }[];
  teams: BattleTeam[];
  levels: BattleRules[][];
  factors: number[];
  thresholds: number[];
  points: number[];
  specialStart: number;
};
export interface Catalog {
  offers: Offer[];
  rewards: Record<number, Reward>;
  tasks: Task[];
  pass: Range & { id: number; name: string; tracks: Track[]; days: PassQuest[][] };
  back: Range & { id: number; days: number; offline: number; cost: Goods; stages: Stage[] };
  promises: Array<Range & { target: string; choices: Array<{ days: number; stages: Stage[] }> }>;
  attend: Range & { id: number; goals: number[]; stages: Stage[] };
  online: Timed[];
  jackpot: Timed & { winners: number; all: number[] };
  pixel: Range & { cost: Goods; stages: Stage[] };
  campaign: Campaign;
}
export type PixelRound = { key: string; start: number; end: number; seed: number; level: number };
export type PixelMove = { at: number; column: number };
export interface SeasonAccount {
  now: number;
  day: number;
  week: number;
  createdAt: number;
  wallet: { coupon: number; lucci: number; koin: number };
  tasks: Record<number, number>;
  usage: Record<string, number>;
  holdings: Record<string, number>;
  daily: number[];
  jackpot: number;
  state: {
    progress: Record<string, number>;
    claimed: Record<string, boolean>;
    passPoints: number;
    specialPoints: number;
    premium: boolean;
    special: boolean;
    attendance: number;
    lastVisit: number;
    online: Record<number, number>;
    onlineClaims: Record<number, number>;
    returnAt: number;
    returnDays: number;
    wishes: {
      day: number;
      changed: number;
      total: number;
      cards?: { id: number; progress: number; complete: boolean; stock: number }[];
    };
    promiseDays: number;
    promiseTarget: string;
    promiseAt: number;
    promiseCount: number;
    pixel?: PixelRound;
    battlePoints: number;
  };
}
export type SeasonView = { catalog: Catalog; account: SeasonAccount };
export type GarageChoice = { category: number; itemId: number; updated: number; count: number };
export type GaragePart = Goods & { quality: number; engine: number; value?: number };
export type Action = {
  scrap?: GarageChoice[];
  action: string;
  key?: string;
  index?: number;
  price?: number;
  stock?: number;
  moves?: PixelMove[];
  battle?: BattlePlan & { laps?: number; elapsedMs?: number; times?: number[] };
};
export type Result = {
  components?: GaragePart[];
  stocks?: number[];
  message: string;
  round?: PixelRound;
  score?: number;
  battle?: BattleRun;
};

export function isOpen(range: Range, now: number): boolean {
  return (!range.from || range.from <= now) && (!range.until || now < range.until);
}
export function beijing(time: number): string {
  return new Date(time + 28800_000).toISOString().slice(0, 16).replace("T", " ");
}
export function dates(range: Range): string {
  return [
    range.from ? beijing(range.from).slice(5) : "",
    range.until ? beijing(range.until - 1).slice(5) : "长期",
  ]
    .filter(Boolean)
    .join(" 至 ");
}
export function levelOf(track: Track, points: number): number {
  return track.stages.filter((s) => s.points <= points).length;
}
export function seasonError(error: unknown): string {
  const code = errorCode(error) ?? "";
  const errors: Record<string, string> = {
    SEASON_CLOSED: "活动时间已过或还未开始",
    SEASON_CLAIMED: "奖励已经领取",
    GARAGE_CHANGED: "车辆或部件状态已变化，请重新选择",
    QUANTITY_LIMIT: "超过部件碎片携带数量上限",
    SEASON_LOCKED: "尚未满足条件",
    SEASON_LIMIT: "已达到本期上限",
    SEASON_OWNED: "已永久拥有该道具",
    ITEM_NOT_ENOUGH: "材料不足，请检查奖励箱",
    INSUFFICIENT_FUNDS: "电池余额不足",
    PRICE_CHANGED: "价格已变化，请刷新后重试",
    LOGIN_REQUIRED: "请先登录账号",
    INVALID_CAMPAIGN_RESULT: "挑战赛已失效或成绩不符合本局条件，请重新开始",
    INVALID_SEASON_ACTION: "操作无效，请刷新后重试",
    REQUEST_ID_CONFLICT: "请求冲突，请刷新重试",
  };
  return errors[code] ?? (code ? "活动服务暂不可用 · " + code : "无法连接活动服务，请重试");
}
export class SeasonApi {
  private unresolved = new Map<string, string>();
  constructor(readonly session: BrowserAccountSession) {}
  async read(): Promise<SeasonView> {
    const body = (await this.session.requestJson("/api/season")) as SeasonView;
    if (
      !Number.isSafeInteger(body?.account?.now) ||
      !body.account.state ||
      !Array.isArray(body.catalog?.tasks) ||
      !Array.isArray(body.catalog.offers) ||
      !body.catalog.pass?.tracks?.length
    )
      throw Error("无效的赛季数据");
    return body;
  }
  async submit(input: Action): Promise<Result> {
    const command = JSON.stringify(input);
    const requestId = this.unresolved.get(command) ?? newRequestId();
    this.unresolved.set(command, requestId);
    try {
      const result = (await this.session.requestJson("/api/season/action", {
        method: "POST",
        body: JSON.stringify({ ...input, requestId }),
      })) as Result;
      if (typeof result?.message !== "string") throw Error("无效的活动回执");
      this.unresolved.delete(command);
      return result;
    } catch (error) {
      // A missing or unreadable receipt may be a committed transaction.
      // Retry the same request id until a definite client error or success.
      if (error instanceof AccountServiceError && error.status >= 400 && error.status < 500)
        this.unresolved.delete(command);
      throw error;
    }
  }
}
