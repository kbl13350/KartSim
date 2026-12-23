import type { LicenseMissionSpec } from "../license/license-mission";
import type { RouteSection, RouteState } from "../world/route";
import { storyRaceOf } from "./story-race";

/** LevelContent values are in race order across laps. */
export type StoryCourseRule =
  | { kind: "MaxSpeed"; speeds: readonly number[] }
  | { kind: "TimeCheckPoint"; times: readonly number[] }
  | { kind: "ItemAttackCheckPoint"; times: readonly number[]; target: string; rockets: number; booster?: boolean }
  | { kind: "ItemAttack"; target: string; rockets: number }
  | { kind: "Delivery"; maxCollisions: number };

export type CourseReadout = { panel: "speed" | "passed" | "bonus" | "collisions" | "ammo"; value: number };

/** The same one-slot missile/target race as the rider school, with the chapter's shield model. */
export function storyCourseItems(rule?: StoryCourseRule): LicenseMissionSpec | undefined {
  if (rule?.kind !== "ItemAttackCheckPoint" && rule?.kind !== "ItemAttack") return undefined;
  const booster = rule.kind === "ItemAttackCheckPoint" && rule.booster;
  return {
    step: 14, mission: 36, rule: "item", progress: { objective: false },
    ...(rule.rockets ? {ammo:rule.rockets} : {}),
    setup: { slotCount: 1, slots: rule.rockets > 0 ? ["rocket"] : [],
      ...(!rule.rockets ? {cubeItem:booster ? "booster" : "rocket"} : {}),
      targetName: rule.target || undefined, targetArrow: !!rule.target, wrongWayOff: true, hideMiniMap: true },
  };
}

/** A retry reuses the selection and lifecycle, so the race reset explicitly replaces the run. */
class CourseRun {
  passed = 0;
  ammo = 0;
  targetsCleared = false;
  bonusMs = 0;
  collisions = 0;
  missed = false;
  blocked = false;
  lastCheckpoint?: RouteState;
  flash?: { until: number; value: CourseReadout };
  readonly gates: number[];
  readonly count: number;

  constructor(readonly rule: StoryCourseRule, sections: readonly Pick<RouteSection, "surface">[], laps: number) {
    // pirate_R02_sn05 ends with checkPoint9 after checkPoint7. LevelContent
    // still supplies eight values in race order. A gate can also span sections.
    this.gates = [...new Set(sections.map(section =>
      Number(/^checkpoint(\d+)$/i.exec(section.surface)?.[1] ?? 0)).filter(id => id > 0))].sort((a, b) => a - b);
    this.count = this.gates.length * laps;
    this.ammo = "rockets" in rule ? rule.rockets : 0;
  }

  speed(): number | undefined {
    if (this.rule.kind !== "MaxSpeed" || this.passed >= this.count) return undefined;
    // Older stages (steam, fengshen) supply a single lap for a multi-lap race.
    return this.rule.speeds[this.passed] ?? this.rule.speeds[this.passed % this.gates.length];
  }

  readout(now: number): CourseReadout | undefined {
    if (this.rule.kind === "Delivery") {
      // Older drive.xml defines collision="0" as no collision limit.
      if (this.rule.maxCollisions === 0) return undefined;
      return { panel: "collisions", value: Math.max(0, this.rule.maxCollisions - this.collisions) };
    }
    if (this.flash && this.flash.until > now) return this.flash.value;
    if ("rockets" in this.rule && this.rule.rockets)
      return {panel:"ammo",value:this.ammo};
    const speed = this.speed();
    if (speed !== undefined) return { panel: "speed", value: speed };
    return undefined;
  }
}

const runs = new WeakMap<StoryCourseRule, CourseRun>();

export function resetStoryCourse(selection: unknown, sections: readonly Pick<RouteSection, "surface">[]): void {
  const story = storyRaceOf(selection);
  if (story?.course) runs.set(story.course, new CourseRun(story.course, sections, story.laps ?? 1));
}

export function courseTimeLimit(rule: StoryCourseRule | undefined, base: number): number {
  return rule && base > 0 ? base + (runs.get(rule)?.bonusMs ?? 0) : base;
}

export function courseReadout(rule: StoryCourseRule, now: number): CourseReadout | undefined {
  return runs.get(rule)?.readout(now);
}

export function storyCourseCleared(rule: StoryCourseRule, elapsedMs: number, limitMs: number): boolean {
  const run = runs.get(rule);
  if (!run || run.missed || (limitMs > 0 && elapsedMs > courseTimeLimit(rule, limitMs))) return false;
  if (rule.kind === "Delivery") return rule.maxCollisions === 0 || run.collisions <= rule.maxCollisions;
  if (rule.kind === "ItemAttack") return run.targetsCleared;
  if (rule.kind === "ItemAttackCheckPoint") {
    if (rule.target && !run.targetsCleared && !run.count) return false;
    if (!rule.times.length && !run.count) return !!rule.booster;
    if (rule.target === "target_gate" && !run.targetsCleared) return false;
  }
  return run.count > 0 && run.passed === run.count;
}

export interface StoryCourseTrack {
  data: { firstSection: number };
  getRouteState(physics: object): RouteState;
  routeStates: WeakMap<object, RouteState>;
}

export interface StoryCourseStage {
  host: {
    session: {
      selection?: unknown;
      lifecycle: {
        phase: number;
        startAtMs: number;
        finishAtMs: number;
        effectiveTime(now: number): number;
        forceFinish(now: number, result: { failed: boolean }): unknown[];
      };
      licenseItems?: { authority?: {remainingAmmo?:number}; targets: { targets: readonly { id: string; alive: boolean }[] } };
      speedResetState?: { phase?: number };
    };
    getPhysics(): { displaySpeedKmh(): number; timeAttackResultCounts(): { crashCount: number } };
    getTrack(): StoryCourseTrack;
    handleTimeAttackActions(actions: unknown[], rawNowMs: number): void;
  };
  initiateSpeedReset(allowCurrentSpeed: boolean): void;
}

/** Called while the route advances, before the lifecycle can accept a finish on this same gate. */
export function storyCourseTag(stage: StoryCourseStage, tag: string, rawNowMs: number): void {
  const match = /^checkpoint(\d+):in:next$/i.exec(tag);
  if (!match) return;
  const { host } = stage;
  const { selection, lifecycle, licenseItems, speedResetState } = host.session;
  const story = storyRaceOf(selection);
  const rule = story?.course;
  if (!rule || rule.kind === "Delivery" || rule.kind === "ItemAttack" || lifecycle.phase !== 2 || lifecycle.finishAtMs ||
      speedResetState?.phase) return;
  const run = runs.get(rule);
  if (!run || run.missed || run.blocked || run.passed >= run.count) return;
  const track = host.getTrack();
  const route = track.getRouteState(host.getPhysics());
  const gate = Number(match[1]);
  // Crossing the starting line (mabi, olympos) or an open course's final
  // gate (pirate, abyss) advances the lap before its checkpoint tag arrives.
  const lap = Math.min(route.lap - Number(route.section === track.data.firstSection), story.laps ?? 1);
  // Never award a second bonus on reversing across a gate or respawning on it.
  const index = run.gates.indexOf(gate);
  if (index < 0 || (lap - 1) * run.gates.length + index !== run.passed) return;
  const now = lifecycle.effectiveTime(rawNowMs);
  const limit = courseTimeLimit(rule, story.timeLimitMs ?? 0);
  if (limit && now - lifecycle.startAtMs > limit) {
    run.missed = true;
    return;
  }
  if (rule.kind === "MaxSpeed") {
    const speed = host.getPhysics().displaySpeedKmh();
    const minimum = run.speed();
    if (minimum === undefined || !Number.isFinite(speed) || speed < minimum) {
      run.missed = true;
      return;
    }
    run.flash = { until: now + 750, value: { panel: "passed", value: Math.floor(speed) } };
  } else {
    if (rule.kind === "ItemAttackCheckPoint" && rule.target) {
      const target = licenseItems?.targets.targets.find(entry => entry.id === `target${gate - 1}`);
      if (!target || target.alive) {
        // The holographic wall is still up. Restart from the last cleared
        // checkpoint so a missed shot can be retried at the preceding cube.
        run.blocked = true;
        return;
      }
      run.lastCheckpoint = { ...route };
    }
    const bonus = rule.times[run.passed] ?? 0;
    run.bonusMs += bonus;
    if (bonus > 0) run.flash = { until: now + 1200, value: { panel: "bonus", value: bonus / 1000 } };
  }
  run.passed++;
}

/** Apply setResetPosToLastCheckPoint to manual resets as well as blocked gates. */
export function restoreStoryCheckpoint(selection: unknown, track: Partial<StoryCourseTrack>, physics: object): void {
  const rule = storyRaceOf(selection)?.course;
  if (rule?.kind !== "ItemAttackCheckPoint" || !track.data || !track.getRouteState || !track.routeStates) return;
  const run = runs.get(rule);
  if (!run) return;
  const route = run.lastCheckpoint ?? { ...track.getRouteState(physics), section: track.data.firstSection,
    lap: 1, localDistance: 0, distance: 0, completedDistance: 0 };
  track.routeStates.set(physics, { ...route });
}

/** Runs after physics and before lap completion, including the frame crossing the finish line. */
export function updateStoryCourse(stage: StoryCourseStage, rawNowMs: number): void {
  const { host } = stage;
  const { selection, lifecycle } = host.session;
  const rule = storyRaceOf(selection)?.course;
  if (!rule || lifecycle.phase !== 2 || lifecycle.finishAtMs) return;
  const run = runs.get(rule);
  if (!run) return;
  if (rule.kind === "ItemAttack" || rule.kind === "ItemAttackCheckPoint") {
    const items=host.session.licenseItems;
    const targets=items?.targets.targets;
    run.targetsCleared=!!targets?.length && targets.every(t=>!t.alive);
    run.ammo=items?.authority?.remainingAmmo??run.ammo;
  }
  if (run.blocked) {
    run.blocked = false;
    stage.initiateSpeedReset(false);
  }
  if (rule.kind === "Delivery" && rule.maxCollisions > 0) {
    // Use the same debounced impacts the race result shows, including retries.
    run.collisions = host.getPhysics().timeAttackResultCounts().crashCount;
    if (run.collisions > rule.maxCollisions) run.missed = true;
  }
  if (!run.missed) return;
  const actions = lifecycle.forceFinish(rawNowMs, { failed: true });
  if (actions.length) host.handleTimeAttackActions(actions, rawNowMs);
}
