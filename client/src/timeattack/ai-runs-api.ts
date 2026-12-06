import type { AIConfig } from "./ai-input-file";
import type { AccountSession } from "../account/account-session";

export type AIStatus = "pending" | "finished" | "unfinished" | "cancelled";
export interface AIRunRow extends AIConfig {
  id: number; accountId: string; nickname: string; filename: string; trackName: string; kartName: string;
  status: AIStatus; elapsedMs: number; runMs: number; runtimeVersion: string; hasReplay: boolean;
  createdAt: number; rank: number; self: boolean;
}
export interface AIRunResult {
  status: Exclude<AIStatus, "pending">; elapsedMs: number; runMs: number; runtimeVersion: string;
}
export interface AIRunPage { rows: AIRunRow[]; total: number; page: number; pageSize: number }
export type AISelection = Pick<AIConfig, "trackId" | "kartId" | "laps" | "speed" | "booster">;
export interface AIFilter { status?: AIStatus; trackId?: string; laps?: number; speed?: number; booster?: number; mine?: boolean; page?: number }
const errors: Record<string, string> = {
  INVALID_AI_INPUT: "指法格式、车型或时间轴无效。", INVALID_AI_RESULT: "录像与本次跑图信息不一致，请重新跑图。",
  AI_RUN_NOT_FOUND: "记录不存在或无权修改。", AI_RUN_CONFLICT: "该记录已保存其他结果，请刷新列表。",
  LOGIN_REQUIRED: "请先登录。", INVALID_TRACK: "该赛道暂不支持。", TOO_MANY_ATTEMPTS: "操作过于频繁，请稍后重试。",
  AI_KART_NOT_ALLOWED: "AI 榜只能使用原厂车辆，不能选择纸箱车。",
};
/** The server refused the request; `code` is its reason, for a caller that treats one differently. */
export class AIRunError extends Error {
  constructor(message: string, readonly code: string) { super(message); }
}
/** The upload is a 指法 the AI 榜 already has: the same keys in the same race. `self`: the record in the way is the player's own. */
export const AI_RUN_DUPLICATE = "AI_RUN_DUPLICATE";
function duplicateMessage(self: unknown): string {
  return self === true
    ? "你已经上传过这份指法，相同的指法不能重复上传。可在“我的上传”里查看成绩或重新跑图。"
    : "已有玩家上传过相同的指法，相同的指法不能重复上传。";
}
async function response(session: AccountSession, path: string, init?: RequestInit): Promise<Response> {
  const res = await session.authorizedFetch(path, init);
  if (!res.ok) {
    const body = await res.json().catch(() => ({})) as { error?: string; self?: unknown }, code = body?.error ?? "";
    throw new AIRunError(code === AI_RUN_DUPLICATE ? duplicateMessage(body.self)
      : errors[code] ?? `请求失败（${res.status}），请稍后重试。`, code);
  }
  return res;
}
function row(value: unknown): AIRunRow {
  if (!value || typeof value !== "object") throw new Error("AI 榜返回数据无效。");
  const r = value as AIRunRow;
  if (!Number.isSafeInteger(r.id) || r.id < 1 || typeof r.trackId !== "string" ||
      !["pending", "finished", "unfinished", "cancelled"].includes(r.status) || typeof r.nickname !== "string")
    throw new Error("AI 榜返回记录无效。");
  return r;
}
export async function listAIRuns(session: AccountSession, filter: AIFilter): Promise<AIRunPage> {
  const query = new URLSearchParams();
  for (const [k, v] of Object.entries(filter)) if (v !== undefined && v !== "") query.set(k, String(v));
  const data = await (await response(session, `/api/ai-runs?${query}`)).json() as AIRunPage;
  if (!Array.isArray(data.rows) || !Number.isInteger(data.total) || data.total < 0) throw new Error("AI 榜列表无效。");
  return { ...data, rows: data.rows.map(row) };
}
export async function uploadAIInput(session: AccountSession, file: Blob, filename: string, requestId: string,
  selection: AISelection): Promise<AIRunRow> {
  const body = new FormData(); body.set("requestId", requestId); body.set("file", file, filename);
  body.set("selection", JSON.stringify(selection));
  return row(await (await response(session, "/api/ai-runs", { method: "POST", body })).json());
}
export async function saveAIResult(session: AccountSession, id: number, result: AIRunResult, replay?: Uint8Array): Promise<AIRunRow> {
  const body = new FormData(); body.set("result", JSON.stringify(result));
  if (replay?.length) body.set("replay", new Blob([Uint8Array.from(replay)]), `ai-${id}.ksv`);
  return row(await (await response(session, `/api/ai-runs/${id}/result`, { method: "POST", body })).json());
}
export async function downloadAIFile(session: AccountSession, id: number, kind: "source" | "replay"): Promise<Uint8Array> {
  return new Uint8Array(await (await response(session, `/api/ai-runs/${id}/${kind}`)).arrayBuffer());
}
export async function deleteAIRun(session: AccountSession, id: number): Promise<void> {
  await response(session, `/api/ai-runs/${id}`, { method: "DELETE" });
}
