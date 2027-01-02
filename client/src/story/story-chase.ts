import { storyRaceOf } from "./story-race";

/**
 * Story Tracing (追击) and Escape (逃脱): the rival is a ghost that sets off
 * startOffset ms ahead of (Tracing) or behind (Escape) the player, and the gap
 * between them is measured along the route and converted to displayed metres.
 *
 * Tracing: pass the rival before it finishes; once within `distance` metres,
 * falling more than that behind fails. (The release's own check is not in the
 * data: with a head start the rival begins further away than the limit on most
 * steps, so the limit applies from the first time the player closes in.)
 * Escape: lead by the mission's distance to clear immediately; being caught
 * (gap 0) once the rival has set off fails. Finishing ahead also clears.
 */

export interface ChaseRule {
  kind: "Tracing" | "Escape";
  startOffsetMs: number;
  /** Tracing maximum deficit / Escape target lead, in displayed metres. */
  distanceM: number;
  /** The rival recording's own race time (KSV bestTimeMs). */
  rivalTimeMs: number;
}

export type ChaseVerdict = "cleared" | "failed";

/**
 * Route coordinates are track units, not displayed metres. The original
 * water-bomb ratio (211 raw units / 60 m = 3.52) gave 3.5 units per metre;
 * at the player's request the chase HUD/tolerance is halved once more, so
 * this story-only conversion is now 7 raw units per displayed metre.
 */
export const ROUTE_UNITS_PER_METRE = 7;

/** Race ms at which the rival crosses the line. */
export function rivalFinishRaceMs(rule: ChaseRule): number {
  return rule.rivalTimeMs > 0 ? rule.rivalTimeMs - rule.startOffsetMs : Number.POSITIVE_INFINITY;
}

/** The tracingPanel number: metres the rival leads (Tracing) or trails (Escape). */
export function chaseHudMetres(rule: ChaseRule, leadM: number): number {
  const metres = rule.kind === "Tracing" ? -leadM : leadM;
  return Math.min(999, Math.max(0, Math.trunc(metres)));
}

/** Per race: arms the distance check and remembers the verdict. */
export class ChaseJudge {
  private armed = false;
  private verdict?: ChaseVerdict;

  constructor(readonly rule: ChaseRule) {}

  get result(): ChaseVerdict | undefined {
    return this.verdict;
  }

  /**
   * One racing frame. `raceMs` is the time since GO, `leadM` the displayed
   * metres the player is ahead of the rival (negative: behind).
   */
  update(raceMs: number, leadM: number): ChaseVerdict | undefined {
    if (this.verdict || raceMs <= 0 || !Number.isFinite(leadM)) return this.verdict;
    const { kind, distanceM, startOffsetMs } = this.rule;
    if (kind === "Tracing") {
      const behind = -leadM;
      if (raceMs >= rivalFinishRaceMs(this.rule)) return (this.verdict = "failed");
      if (behind <= 0) return (this.verdict = "cleared");
      if (behind <= distanceM) this.armed = true;
      if (this.armed && behind > distanceM) return (this.verdict = "failed");
    } else {
      if (leadM >= distanceM) return (this.verdict = "cleared");
      // The pursuit begins when the delayed rival sets off. Waiting at the
      // start until it has gone by must not bypass the catch check.
      if (raceMs >= Math.max(0, -startOffsetMs) && leadM <= 0) return (this.verdict = "failed");
    }
    return undefined;
  }

  /** At the finish line: Escape is cleared; Tracing only ahead of the rival. */
  finish(elapsedMs: number): boolean {
    if (this.verdict) return this.verdict === "cleared";
    const cleared = elapsedMs < rivalFinishRaceMs(this.rule);
    this.verdict = cleared ? "cleared" : "failed";
    return cleared;
  }
}

/** The finish-line rule without per-frame state, for StoryRaceRequest.judge. */
export function chaseFinishCleared(rule: ChaseRule, elapsedMs: number): boolean {
  return new ChaseJudge(rule).finish(elapsedMs);
}

// ---------------------------------------------------------------------------
// Per-frame hook in the time attack stage update.

interface ChaseLifecycle {
  phase: number;
  startAtMs: number;
  finishAtMs: number;
  effectiveTime(rawNowMs: number): number;
  forceFinish?(rawNowMs: number, result: { failed: boolean }): unknown[];
}

export interface ChaseStage {
  host: {
    paused: boolean;
    session: {
      selection?: unknown;
      lifecycle: ChaseLifecycle;
      ghosts: unknown[];
      warpHud?: { hidden?: boolean };
    };
    getPhysics(): unknown;
    getTrack(): { getRouteState(owner: unknown): { distance: number } | undefined };
    handleTimeAttackActions?(actions: unknown[], rawNowMs: number): void;
  };
  ghostRouteProgress?: { distance(ghost: unknown): number };
  ui?: { action2D?: { setChaseDistance?(metres: number | undefined): void } };
}

const judges = new WeakMap<object, ChaseJudge>();

/** Displayed metres the player is ahead of the first ghost (negative: behind). */
export function chaseLeadMetres(stage: ChaseStage): number | undefined {
  const ghost = stage.host.session.ghosts[0];
  if (!ghost || !stage.ghostRouteProgress) return undefined;
  const player = stage.host.getTrack().getRouteState(stage.host.getPhysics())?.distance;
  if (player === undefined) return undefined;
  return Math.fround((player - stage.ghostRouteProgress.distance(ghost)) / ROUTE_UNITS_PER_METRE);
}

/** Show the gap and end the race once the chase is decided. No-op outside story chases. */
export function updateStoryChase(stage: ChaseStage, rawNowMs: number): void {
  const { host } = stage;
  const rule = storyRaceOf(host.session.selection)?.chase;
  if (!rule) return;
  const lifecycle = host.session.lifecycle;
  const lead = chaseLeadMetres(stage);
  const live = lead !== undefined && lifecycle.startAtMs !== 0 && lifecycle.finishAtMs === 0;
  if (!lifecycle.startAtMs || lifecycle.phase < 2) judges.delete(lifecycle);
  stage.ui?.action2D?.setChaseDistance?.(live && !host.session.warpHud?.hidden
    ? chaseHudMetres(rule, lead!) : undefined);
  if (!live || host.paused || lifecycle.phase !== 2) return;
  // Retrying from the pause menu restarts the same lifecycle.
  let judge = judges.get(lifecycle);
  if (!judge) judges.set(lifecycle, judge = new ChaseJudge(rule));
  const raceMs = lifecycle.effectiveTime(rawNowMs) - lifecycle.startAtMs;
  const verdict = judge.update(raceMs, lead!);
  if (!verdict || !lifecycle.forceFinish) return;
  const actions = lifecycle.forceFinish(rawNowMs, { failed: verdict === "failed" });
  if (actions.length) host.handleTimeAttackActions?.(actions, rawNowMs);
}
