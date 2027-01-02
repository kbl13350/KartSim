import { frameDistance, type Vec3 } from "../world/route";
import { storyRaceOf } from "./story-race";

/** The rival's recording runs startOffsetMs ahead (+) or behind (−). */
export interface ChaseRule {
  kind: "Tracing" | "Escape";
  startOffsetMs: number;
  /** Maximum gap while pursuing, or the gap to exceed to escape. */
  distanceM: number;
  rivalTimeMs: number;
}

export type ChaseVerdict = "cleared" | "failed";

/** Race ms at which the rival crosses the line. */
export function rivalFinishRaceMs(rule: ChaseRule): number {
  return rule.rivalTimeMs > 0 ? rule.rivalTimeMs - rule.startOffsetMs : Number.POSITIVE_INFINITY;
}

/**
 * SnDriveGame measures the straight line joining the two karts, even on
 * bends and slopes. One displayed metre is eight world units. Keep the
 * float32 gap for judging and truncate only when drawing tracingLeft.
 */
export function chaseMetres(player: Vec3, rival: Vec3): number {
  return Math.fround(frameDistance(player, rival) * 0.125);
}

/** Order comes from race progress, independent of the gap shown on the HUD. */
export class ChaseJudge {
  private verdict?: ChaseVerdict;

  constructor(readonly rule: ChaseRule) {}

  get result(): ChaseVerdict | undefined {
    return this.verdict;
  }

  update(raceMs: number, routeLead: number, gapM: number): ChaseVerdict | undefined {
    if (this.verdict || raceMs <= 0 || !Number.isFinite(routeLead) || !Number.isFinite(gapM)) return this.verdict;
    const { kind, distanceM, startOffsetMs } = this.rule;
    if (raceMs >= rivalFinishRaceMs(this.rule)) return (this.verdict = "failed");
    if (kind === "Tracing") {
      // A section projection can clamp both karts to its end. A tie alone cannot prove a pass.
      if (routeLead > 0) return (this.verdict = "cleared");
      if (gapM > distanceM) return (this.verdict = "failed");
    } else {
      if (gapM > distanceM) return (this.verdict = "cleared");
      // A delayed rival cannot catch the player before its own GO.
      if (raceMs > -startOffsetMs && routeLead < 0) return (this.verdict = "failed");
    }
    return undefined;
  }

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
    getPhysics(): { body: { position: Vec3 } };
    getTrack(): { getRouteState(owner: unknown): { distance: number } | undefined };
    handleTimeAttackActions?(actions: unknown[], rawNowMs: number): void;
  };
  /** stage-update samples the current frame into this buffer before judging. */
  ghostPoseBuffer: { position: Vec3 }[];
  ghostRouteProgress?: { distance(ghost: unknown): number };
  ui?: { action2D?: { setChaseDistance?(metres: number | undefined): void } };
}

const judges = new WeakMap<object, ChaseJudge>();

/** Show the gap and end the race once the chase is decided. No-op outside story chases. */
export function updateStoryChase(stage: ChaseStage, rawNowMs: number): void {
  const { host } = stage;
  const rule = storyRaceOf(host.session.selection)?.chase;
  if (!rule) return;
  const { lifecycle, ghosts, warpHud } = host.session;
  if (!lifecycle.startAtMs || lifecycle.phase < 2) judges.delete(lifecycle);
  const rival = stage.ghostPoseBuffer[0]?.position;
  const gap = rival && ghosts[0] && lifecycle.startAtMs && !lifecycle.finishAtMs
    ? chaseMetres(host.getPhysics().body.position, rival) : undefined;
  stage.ui?.action2D?.setChaseDistance?.(gap !== undefined && Number.isFinite(gap) && !warpHud?.hidden
    ? Math.min(999, Math.trunc(gap)) : undefined);
  if (gap === undefined || host.paused || lifecycle.phase !== 2 || !stage.ghostRouteProgress) return;
  const player = host.getTrack().getRouteState(host.getPhysics())?.distance;
  const opponent = stage.ghostRouteProgress.distance(ghosts[0]);
  if (player === undefined) return;
  // Retrying from the pause menu restarts the same lifecycle.
  let judge = judges.get(lifecycle);
  if (!judge) judges.set(lifecycle, judge = new ChaseJudge(rule));
  const raceMs = lifecycle.effectiveTime(rawNowMs) - lifecycle.startAtMs;
  const verdict = judge.update(raceMs, player - opponent, gap);
  if (!verdict || !lifecycle.forceFinish) return;
  const actions = lifecycle.forceFinish(rawNowMs, { failed: verdict === "failed" });
  if (actions.length) host.handleTimeAttackActions?.(actions, rawNowMs);
}
