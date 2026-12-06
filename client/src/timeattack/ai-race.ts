import type { AIFrameClock, AIInputRecording } from "./ai-input-file";
import type { AIRunResult } from "./ai-runs-api";
import { encodeRunReplay } from "./ranked-race";

declare const __AI_RUNTIME_VERSION__: string;
export const AI_RUNTIME_VERSION = typeof __AI_RUNTIME_VERSION__ === "string" ? __AI_RUNTIME_VERSION__ : "p3553-ai1-development";

export interface AIRaceRequest {
  id: number;
  input: AIInputRecording;
  clock: AIFrameClock;
  cursor: number;
  result?: AIRunResult;
  replay?: Uint8Array;
  error?: string;
  removeVisibilityListener?: () => void;
  restore(): void;
  onReturn(): void;
  onResult(result: AIRunResult, replay?: Uint8Array): void;
}
const byLifecycle = new WeakMap<object, AIRaceRequest>();
export function aiRaceOf(selection: unknown): AIRaceRequest | undefined {
  return (selection as { aiRace?: AIRaceRequest } | undefined)?.aiRace;
}
export function aiRaceForLifecycle(lifecycle: object): AIRaceRequest | undefined { return byLifecycle.get(lifecycle); }
export function resetAIRace(lifecycle: object, selection: unknown, now: number): void {
  const ai = aiRaceOf(selection);
  byLifecycle.delete(lifecycle);
  if (!ai) return;
  byLifecycle.set(lifecycle, ai);
  ai.removeVisibilityListener?.();
  ai.cursor = 0; ai.result = undefined; ai.replay = undefined; ai.error = undefined; ai.clock.reset(now, ai.input.tickMs);
  if (typeof document !== "undefined") {
    const listener = () => ai.clock.suspend();
    document.addEventListener("visibilitychange", listener);
    ai.removeVisibilityListener = () => document.removeEventListener("visibilitychange", listener);
  }
}
export interface AIRaceResultHost {
  session: { selection?: unknown; lifecycle: { finishElapsedMs?: number; forcedResult?: string } };
  ghostRecorder?: { finish(): Array<{ record: { stamps: unknown[] } }> };
  currentGhostEquipment?(): Record<string, unknown>;
}

/** Capture before releasing the scene. A finished run is never converted to a cancellation on exit. */
export function captureAIResult(host: AIRaceResultHost, cancelled = false): void {
  const ai = aiRaceOf(host.session.selection);
  if (!ai || ai.result) return;
  ai.removeVisibilityListener?.(); ai.removeVisibilityListener = undefined;
  const finished = !cancelled && (host.session.lifecycle.finishElapsedMs ?? 0) > 0 && host.session.lifecycle.forcedResult !== "failed";
  const result: AIRunResult = { status: cancelled ? "cancelled" : finished ? "finished" : "unfinished",
    elapsedMs: finished ? ai.cursor * ai.clock.tickMs : 0, runMs: ai.cursor * ai.clock.tickMs, runtimeVersion: AI_RUNTIME_VERSION };
  try {
    const recorded = host.ghostRecorder?.finish()[0];
    const equipment = host.currentGhostEquipment?.();
    if (recorded && recorded.record.stamps.length >= 2 && equipment && ai.cursor > 0)
      ai.replay = encodeRunReplay(recorded, equipment, ai.input.trackId, result.elapsedMs, ai.input.speed);
    if (!cancelled && !ai.replay) throw new Error("本次跑图没有生成完整的录像，请重新跑图。");
    ai.result = result;
    ai.onResult(result, ai.replay);
  } catch (error) {
    ai.error = error instanceof Error ? error.message : String(error);
    // Freeze after an encoding error; the original input remains pending and can be rerun.
    ai.result = result;
  }
}
