import type { LicenseMissionSpec } from "../license/license-mission";
import type { ObserveState } from "../timeattack/replay-observe";
import type { ChaseRule } from "./story-chase";
import type { FormulaRaceRequest } from "../formula/formula-race";
import type { StoryCourseRule } from "./story-course";
import type { KnockoutRace } from "./story-knockout";

/**
 * A story race rides on the solo race selection: the race builder takes its
 * rival ghosts and lap count from here instead of the time attack record
 * store, the result screen skips saving records, and leaving the race hands
 * the outcome back to story mode.
 */

export interface StoryGhostSource {
  equipment: Record<string, unknown> & { startSlot?: number };
  record: unknown;
  timeBase?: string;
  /** The rival's playback runs this many ms ahead (+) or behind (−). */
  timeOffsetMs?: number;
  /** A story rival drawn as a solid kart, not the time attack's see-through Ghost. */
  solid?: boolean;
  /** Dedicated NPC karts already contain a rider model. */
  hideCharacter?: boolean;
}

export interface StoryRaceOutcome {
  /** The player crossed the finish line. */
  finished: boolean;
  /** Race time from GO, in milliseconds; 0 when not finished. */
  elapsedMs: number;
  /** A mission the race decided before the finish line (Tracing / Escape). */
  cleared?: boolean;
}

export interface StoryRaceRequest {
  ghosts: StoryGhostSource[];
  /** OB 观看: the race only plays its ghost; the local kart hides (replay-observe.ts). */
  observe?: ObserveState;
  laps?: number;
  /** Tracing (追击) / Escape (逃脱): judged every frame against the rival ghost. */
  chase?: ChaseRule;
  knockout?: KnockoutRace;
  course?: StoryCourseRule;
  /**
   * The step's time limit in ms from GO. The mission timer counts
   * it down and running out fails the race.
   */
  timeLimitMs?: number;
  /** 驾照考试: the step's own mission (license-mission.ts). */
  license?: LicenseMissionSpec;
  /** 极速方程: live NPC simulation and three-round championship. */
  formula?: FormulaRaceRequest;
  /** Put the player's own kart, rider and Ready options back. */
  restore(): void;
  /** Clear rule of a finished race, asked at the finish line for the mission result. */
  judge?(elapsedMs: number): boolean;
  /** Starts account settlement at the line, even if Ready is rebuilt much later. */
  onClear?(elapsedMs: number, completedLaps: number): void;
  /** Team item challenges count legal finishes, including a loss. */
  onFinish?(elapsedMs: number, completedLaps: number): void;
  /** Release a mode's session when a runtime error bypasses normal onReturn. */
  onAbort?(): void;
  /** Runs once Ready has been rebuilt after the race. */
  onReturn(outcome: StoryRaceOutcome): void;
}

export function storyRaceOf(selection: unknown): StoryRaceRequest | undefined {
  if (!selection || typeof selection !== "object") return undefined;
  const story = (selection as { story?: unknown }).story;
  return story && typeof story === "object" ? story as StoryRaceRequest : undefined;
}

/** Read the outcome from the running session before the race is released. */
export function storyRaceOutcome(session: unknown): StoryRaceOutcome {
  const lifecycle = (session as { lifecycle?: { finishElapsedMs?: number;
    forcedResult?: "cleared" | "failed" } } | undefined)?.lifecycle;
  const elapsedMs = lifecycle?.finishElapsedMs ?? 0;
  const forced = lifecycle?.forcedResult;
  const outcome: StoryRaceOutcome = { finished: elapsedMs > 0 && forced !== "failed", elapsedMs };
  // Carry an early mission decision through the transition back to Ready.
  if (forced !== undefined) outcome.cleared = forced === "cleared";
  return outcome;
}
