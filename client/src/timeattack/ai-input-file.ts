import type { DrivingInputEvent } from "../input/driving-input";

export const AI_TICK_MS = 16;
export const MAX_AI_FILE_BYTES = 8 * 1024 * 1024;
export const MAX_AI_DURATION_MS = 600_000;
export interface AIConfig {
  trackId: string; kartId: number; laps: number; speed: number; booster: number;
  startSlot: number; durationMs: number;
}
export interface AIInputRecording extends AIConfig { ticks: DrivingInputEvent[][] }
const actions = new Set([0, 1, 2, 3, 4, 5, 6, 8, 11]);
function object(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("指法文件结构无效。");
  return value as Record<string, unknown>;
}
function integer(value: unknown, min: number, max: number): number {
  if (typeof value !== "number" || !Number.isInteger(value) || value < min || value > max)
    throw new Error("指法文件的比赛设置或时间轴无效。");
  return value;
}

/** Imported positions, tuning, action labels and claimed finish times never drive the kart. */
export function parseAIInput(bytes: Uint8Array): AIInputRecording {
  if (!bytes.length || bytes.length > MAX_AI_FILE_BYTES) throw new Error("指法 JSON 不能超过 8 MB。");
  let file: Record<string, unknown>;
  try { file = object(JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes))); }
  catch { throw new Error("无法读取指法 JSON 文件。"); }
  if (file.format !== "kart-ai-live-trajectory-v1" || object(file.timing).tickMs !== AI_TICK_MS)
    throw new Error("请选择 16 毫秒逐帧的 kart-ai-live-trajectory-v1 指法文件。");
  const source = object(object(file.conversion).sourceConfiguration), race = object(file.race);
  if (source.region !== "国服" || source.resourceVersion !== "p3553") throw new Error("当前支持国服 p3553 指法。");
  const trackId = race.trackId;
  if (typeof trackId !== "string" || !/^[a-z0-9_]{1,64}$/i.test(trackId) ||
      typeof source.track !== "string" || source.track.toLowerCase() !== trackId.toLowerCase())
    throw new Error("指法中的赛道设置不一致。");
  const kartId = integer(source.kart, 0, 32767);
  if (object(race.kart).itemId !== kartId || typeof source.personalNitro !== "boolean")
    throw new Error("指法中的车辆或比赛模式无效。");
  const laps = integer(race.laps, 1, 9), speed = integer(source.speed, 0, 9);
  const startSlot = integer(source.startSlot, 0, 8);
  if (!Array.isArray(file.ticks) || file.ticks.length < 1 || file.ticks.length * AI_TICK_MS > MAX_AI_DURATION_MS)
    throw new Error("指法需要包含按键帧，时长最多 10 分钟。");
  const ticks = file.ticks.map((value, index) => {
    const tick = object(value);
    if (tick.tick !== index || tick.timeMs !== index * AI_TICK_MS || !Array.isArray(tick.edges) || tick.edges.length > 64)
      throw new Error(`第 ${index + 1} 帧的时间或按键序列无效。`);
    return tick.edges.map(value => {
      const edge = object(value);
      if (typeof edge.action !== "number" || !actions.has(edge.action) || typeof edge.down !== "boolean")
        throw new Error(`第 ${index + 1} 帧包含不支持的按键。`);
      return { action: edge.action, down: edge.down };
    });
  });
  return { trackId, kartId, laps, speed, booster: source.personalNitro ? 0 : 1, startSlot,
    durationMs: ticks.length * AI_TICK_MS, ticks };
}

/** A wall-clock budget schedules fixed steps. Slow rendering never discards inputs. */
export class AIFrameClock {
  now = 0;
  private wall: number | undefined;
  private budget = 0;
  reset(now: number): void { this.now = Math.trunc(now); this.wall = undefined; this.budget = 0; }
  suspend(): void { this.wall = undefined; }
  advance(wall: number, paused: boolean, step: (now: number) => boolean | void,
    boundary: () => number | undefined = () => undefined): void {
    if (paused) { this.wall = wall; return; }
    if (this.wall === undefined) { this.wall = wall; return; }
    this.budget += Math.max(0, wall - this.wall); this.wall = wall;
    // Bound each render's work, retaining the debt for later frames.
    for (let i = 0; i < 32; i++) {
      const next = boundary();
      const delta = next !== undefined && next > this.now ? Math.min(AI_TICK_MS, next - this.now) : AI_TICK_MS;
      if (this.budget + 1e-7 < delta) break;
      this.budget -= delta; this.now += delta;
      if (step(this.now) === false) { this.budget = 0; break; }
    }
  }
}
