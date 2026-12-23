import { AccountServiceError, errorCode } from "../account/account-api";
import type { BrowserAccountSession } from "../account/browser-session";
import { loadStoryProgress, type StoryProgress } from "./story-progress";

export interface StoryInfo {
  kind: string;
  reward: string;
  goal?: number;
  minExp?: number;
  emblem?: number;
}
export type StorySnapshot = {
  progress: StoryProgress & { goals?: Record<string, number>; best?: Record<string, number> };
  steps: Record<number, StoryInfo>;
};
export type StoryRun = { key: string; track: string; chapter: number; step: number; start: number };
type Finish = { key: string; track: string; laps: number; elapsedMs: number };
type Receipt = Finish & { first: boolean; chapterComplete: boolean; reward?: string };
const pending = new WeakMap<BrowserAccountSession, Promise<Receipt>>();
function storageKey(session: BrowserAccountSession): string | undefined {
  const username = session.summary()?.account.username;
  return username ? "kartsim.story.pending." + JSON.stringify([session.backendOrigin, username]) : undefined;
}
export function storyError(e: unknown) {
  const table: Record<string, string> = {
    INVALID_STORY_STEP: "关卡资料已更新，请重新打开这一章。",
    STORY_LOCKED: "上一关尚未通关或已选择另一条路线。",
    STORY_RUN_EXPIRED: "本局已失效，请重新开始关卡。",
    INVALID_STORY_RESULT: "比赛用时、赛道或圈数与本关不符，未计入通关。",
    LOGIN_REQUIRED: "请登录账号后继续。",
    EXP_REQUIRED: "经验不足，请达到关卡要求后再试。",
  };
  return table[errorCode(e) ?? ""] ?? "暂时无法同步故事进度，请重新打开故事模式重试。";
}

async function sendFinish(session: BrowserAccountSession, result: Finish): Promise<Receipt> {
  const id = storageKey(session);
  const body = JSON.stringify(result);
  const forget = () => {
    try {
      if (id && localStorage.getItem(id) === body) localStorage.removeItem(id);
    } catch {
      /* Storage disabled. */
    }
  };
  try {
    if (id) localStorage.setItem(id, body);
  } catch {
    /* Still submit to the account. */
  }
  try {
    const answer = (await session.requestJson("/api/story/finish", { method: "POST", body })) as Receipt;
    if (answer?.key !== result.key || typeof answer.first !== "boolean") throw Error("BAD_RECEIPT");
    forget();
    if (answer.first) void session.refresh().catch(() => undefined);
    return answer;
  } catch (e) {
    if (
      e instanceof AccountServiceError &&
      e.status >= 400 &&
      e.status < 500 &&
      ![401, 408, 429].includes(e.status)
    )
      forget();
    throw e;
  }
}

export function finishStory(session: BrowserAccountSession, result: Finish): Promise<Receipt> {
  const call = sendFinish(session, result);
  pending.set(session, call);
  const release = () => {
    if (pending.get(session) === call) pending.delete(session);
  };
  void call.then(release, release);
  return call;
}
async function recover(session: BrowserAccountSession) {
  const running = pending.get(session);
  if (running) {
    await running;
    return;
  }
  const key = storageKey(session);
  if (!key) return;
  let previous: Finish | undefined;
  try {
    previous = JSON.parse(localStorage.getItem(key) ?? "null");
  } catch {
    return;
  }
  if (previous?.key) await finishStory(session, previous);
}
export async function fetchStory(session?: BrowserAccountSession, chapter?: number): Promise<StorySnapshot> {
  if (!session) return { progress: loadStoryProgress(), steps: {} };
  try {
    await recover(session);
    const result = (await session.requestJson(
      "/api/story" + (chapter ? "?chapter=" + chapter : ""),
    )) as StorySnapshot;
    if (!result?.progress?.cleared || !result.steps) throw Error("INVALID_STORY_STATE");
    return result;
  } catch (e) {
    throw Error(storyError(e));
  }
}
export async function beginStory(
  session: BrowserAccountSession,
  chapter: number,
  step: number,
  track: string,
) {
  try {
    await recover(session);
    const run = (await session.requestJson("/api/story/start", {
      method: "POST",
      body: JSON.stringify({ chapter, step, track }),
    })) as StoryRun;
    if (
      !run?.key ||
      run.chapter !== chapter ||
      run.step !== step ||
      run.track.toLowerCase() !== track.toLowerCase()
    )
      throw Error("INVALID_STORY_RUN");
    return run;
  } catch (e) {
    throw Error(storyError(e));
  }
}
export function multiplayerGoal(info: StoryInfo, amount = 0) {
  const meters = info.kind === "distance";
  const value = (n: number) =>
    meters ? (n / 1000).toLocaleString("zh-CN", { maximumFractionDigits: 3 }) : String(n);
  const goal = info.goal ?? 0;
  const name = meters ? "多人累计行驶" : info.kind === "finish" ? "多人比赛完赛" : "多人比赛行驶";
  return name + "  " + value(amount) + " / " + value(goal) + (meters ? " 公里" : " 回");
}
