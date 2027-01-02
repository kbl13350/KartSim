// The web's side of the mode "school" (tests/tracks/run.py): the rider school's and the story's races in the web's own
// time attack stage: a kart with items (license/license-item-race.ts with its real controller and authority), the course's
// tags, retire ground, checkpoints (story/story-course.ts) and races that end before the finish line; against SoloRace's
// begin, run and end. The mode "rivals": the drivers of story/story-ai.ts over their whole race, against rivals.h. And the
// mode "ways": how far the story's recorded rivals have come on the course, against kc_follow.
//   node trace-school.mjs <site folder> <folder with kart-profiles.json> <jobs.json> <out folder> [seconds]     as trace-track.mjs
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { Group } from "three";
import { ITEM_EFFECT_KINDS as EFFECTS } from "@head/driving/item-effects.ts";
import { ItemIdx } from "@head/item/item-catalog.ts";
import { itemCatalogFor } from "@head/item/item-race-map.ts";
import { LicenseItemRace, licenseItemPlan } from "@head/license/license-item-race.ts";
import { itemRaceVehicleSpec } from "@head/physics/item-race-tuning.ts";
import { bundledVehicleSpecCatalog } from "@head/physics/bundled.ts";
import type { BattleRun, Campaign } from "@head/season/api.ts";
import { campaignGrid } from "@head/season/campaign.ts";
import { createStoryAiRace, type StoryAi } from "@head/story/story-ai.ts";
import { ChaseJudge, chaseMetres } from "@head/story/story-chase.ts";
import { restoreStoryCheckpoint, type StoryCourseRule } from "@head/story/story-course.ts";
import { KnockoutRace } from "@head/story/story-knockout.ts";
import { StoryResources } from "@head/story/story-resources.ts";
import { storyGhostSources } from "@head/timeattack/ready-story.ts";
import { GhostRouteProgress } from "@head/timeattack/ghost-runtime.ts";
import { openLibrary } from "./head-track";
import { f32, hex, hex3, openWebTrack, Trace, type WebTrack } from "./web-race";
import { SoloRun } from "./trace-solo";
import type { Job } from "./trace-track";

const headLibrary: any = await import("@head/generated/library.js");
const headTimeAttack: any = await import("@head/generated/timeattack.js");
const headDriving: any = await import("@head/generated/driving.js");
const FRAME = 16;
const REVERSALS: Record<string, number> = { steering: 0, forwardBack: 1, all: 2 };
/** Where the web calls from tells what the engine decides itself. */
const calledBy = (name: string): boolean => new Error().stack!.includes(name);

export interface SchoolJob extends Job {
  school: { laps: number; course?: StoryCourseRule; timeLimitMs?: number;
    items?: { slotCount: number; slots: string[]; cubeItem?: string; targets: number; nonLimitItem?: boolean; oneTime?: boolean }; };
  way?: { chapter: string; stage: string; step: number; ksv: string; kind: string; laps: number; chase?: any; knockout?: any };
  rivals?: { ai?: StoryAi; campaign?: Campaign; run?: BattleRun; laps: number };
}

class SchoolRun extends SoloRun {
  private items: any; private opResults = 0; private entered: number[] = []; private checkpoint: any; private part = 0;
  private readonly met = { ops: 0, tags: 0, blocked: 0, checkpoints: 0, forced: 0, offCourse: 0, reversed: 0 };

  constructor(track: WebTrack, readonly task: SchoolJob, karts: string, private readonly catalog: any) {
    super(track, task, karts);
    const { host, stage, world } = this as any, { school } = task, run = this;
    world.data.lapTarget = school.laps;
    // The course's hints are pictures only.
    stage.ui.action2D = new Proxy({}, { get: (_, name) => name === "licenseScenes" ? undefined : () => undefined });
    host.session.selection = { story: { laps: school.laps, course: school.course, timeLimitMs: school.timeLimitMs, ghosts: [],
      license: { step: 14, mission: 5, rule: school.items ? "item" : "time", setup: {}, progress: { objective: false } } } };
    host.warpNext.blocksDriving ??= () => host.warpNext.phase !== 0;
    const tag = stage.handleRouteSurfaceTag.bind(stage);
    stage.handleRouteSurfaceTag = (text: string, frame: unknown) => {
      if (/:in:next$/.test(text)) { const route = world.getRouteState(run.vehicle); run.entered.push(route.section, route.lap, Number(!!host.session.speedResetState.phase)); run.met.tags++; }
      tag(text, frame);
    };
    const { lifecycle } = host.session, finish = lifecycle.forceFinish.bind(lifecycle);
    lifecycle.forceFinish = (now: number, result: { failed: boolean }) => {
      const actions = finish(now, result);
      if (!actions.length) return actions;
      run.met.forced++;
      if (calledBy("failLicenseCourseOut")) run.met.offCourse++; else run.op(`f ${result.failed ? 1 : 0}`);
      return actions;
    };
    const reset = stage.initiateSpeedReset.bind(stage);
    stage.initiateSpeedReset = (player: boolean) => { if (calledBy("updateStoryCourse")) { run.op("u"); run.met.blocked++; } reset(player); };
    const laps = host.updateTimeAttackRoute;
    host.updateTimeAttackRoute = (now: number, before: number, after: number) => { run.mark(2, "|"); laps(now, before, after); };
    const snapshot = host.getDrivingSnapshot;
    host.getDrivingSnapshot = () => { if (run.part === 0 && calledBy("updateTimeAttackDriving") && !calledBy("checkAutomaticReset")) { run.mark(0, "("); if (!school.items) run.mark(1, ")"); } return snapshot(); };
  }

  private op(line: string): void { this.script.push(line); }
  /** A frame's parts in their order: 0 begin, 1 run, 2 end. */
  private mark(part: number, line: string): void { if (this.part !== part) throw new Error(`part ${part} of a frame after ${this.part}`); this.part++; this.script.push(line); }
  private result(value: unknown): void { this.opResults = (Math.imul(this.opResults, 31) + (value ? 2 : 1)) >>> 0; this.met.ops++; }

  /** Called by the web's own controller as well: every call becomes a line. */
  private watch(): void {
    const run = this, { vehicle } = this, effects = vehicle.itemEffects;
    const slots = vehicle.setItemSlots.bind(vehicle), booster = vehicle.startItemBooster.bind(vehicle), cancel = vehicle.cancelItemBooster.bind(vehicle);
    vehicle.setItemSlots = (list: number[]) => { run.op(`V ${list.length} ${list.join(" ")}`); slots(list); run.result(true); };
    vehicle.startItemBooster = (kind = "item", options: any = {}) => {
      run.op(`B ${["item", "animal", "super"].indexOf(kind)} ${options.durationMs ?? -1}`); const done = booster(kind, options); run.result(done); return done; };
    vehicle.cancelItemBooster = () => { run.op("Q"); const done = cancel(); run.result(done); return done; };
    const apply = effects.apply.bind(effects), end = effects.end.bind(effects), escape = effects.escapeHold.bind(effects);
    effects.apply = (kind: string, duration: number, o: any = {}) => {
      const n = (value: number | undefined) => hex(value ?? NaN), at = o.target?.();
      if (kind === "pull") run.op(at ? `Y ${hex(at.x)} ${hex(at.y)} ${hex(at.z)}` : "Y");
      run.op(`I ${EFFECTS.indexOf(kind as never)} ${duration} ${o.elapsedMs ?? 0} ${o.source ?? 0} ${REVERSALS[o.mode ?? "steering"]} ${o.quick ? 1 : 0} ${o.afterBoost === "extended" ? 2 : o.afterBoost === false ? 0 : 1} ${o.escapeImmunityMs ?? -1} ${o.escapeMinimumMs === false ? -2 : o.escapeMinimumMs ?? -1} ${o.direction ?? 0} ${o.airMs ?? -1} ${n(o.turns)} ${n(o.height)} ${n(o.speed)} ${n(o.acceleration)} ${n(o.maximumSpeed)}`);
      const done = apply(kind, duration, o); run.result(done); return done;
    };
    effects.end = (kind: string, source?: number) => { run.op(`X ${EFFECTS.indexOf(kind as never)} ${source ?? 0}`); const done = source === undefined ? end(kind) : end(kind, source); run.result(done); return done; };
    effects.escapeHold = (delay = 0, use?: number) => { run.op(`J ${delay} ${use ?? 0}`); const done = use === undefined ? escape(delay) : escape(delay, use); run.result(done); return done; };
  }

  private itemRace(): void {
    const { catalog, vehicle, world, rng } = this, { items, course } = this.task.school;
    if (!items) return;
    const frames = world.data.sections.flatMap((section: any) => section.frames);
    const boards = Array.from({ length: items.targets }, (_, i) => {
      const frame = frames[Math.floor(frames.length * (i + 1) / (items.targets + 1))], right = { x: frame.forward.z, y: 0, z: -frame.forward.x };
      return { id: `target${i}`, role: "board", name: "海盗船长", alive: true, pose: { ...frame, right }, ground: frame.position };
    });
    const targets = { targets: boards, object: undefined, reset() { for (const board of boards) board.alive = true; }, hit(board: any) { board.alive = false; }, update() {}, dispose() {} };
    const spec = { ...(this.host.session.selection.story.license), setup: { ...items, startTutoScene: undefined }, ammo: course && "rockets" in course ? course.rockets : undefined };

    targets.object = new Group() as any;
    this.items = this.host.session.licenseItems = new (LicenseItemRace as any)(spec, licenseItemPlan(spec as any, catalog), catalog, vehicle, targets, undefined, undefined, undefined, this.job.track);
    const update = this.items.update.bind(this.items);
    this.items.update = (host: unknown, now: number) => {
      update(host, now);
      if (this.items.racing) {
        // Boxes and hits of any kind, whether the course has them or not; at a gate its wall may still be up.
        if (rng() < 0.01) this.items.controller.cube(1 + Math.floor(rng() * 50));
        if (rng() < 0.004) boards[Math.floor(rng() * boards.length)]?.alive && (boards.find(board => board.alive)!.alive = false);
        if (rng() < 0.004) this.items.authority.attack([ItemIdx.waterFly, ItemIdx.devil, ItemIdx.rocket, ItemIdx.waterBomb, ItemIdx.ufo][Math.floor(rng() * 5)], "license-attacker", 300 + Math.floor(rng() * 900),
          { point: { x: vehicle.body.position.x, y: -vehicle.body.position.z, z: vehicle.body.position.y } });
        if (rng() < 0.003) vehicle.itemEffects.apply(EFFECTS[Math.floor(rng() * 7)]!, 300 + Math.floor(rng() * 2500), { source: 90 + Math.floor(rng() * 4), mode: ["steering", "forwardBack", "all"][Math.floor(rng() * 3)] });
        if (rng() < 0.002) vehicle.startItemBooster(["item", "animal", "super"][Math.floor(rng() * 3)]);
        this.met.reversed += Number(vehicle.itemEffects.steeringInverted || vehicle.itemEffects.forwardBackSwapped);
      }
      this.mark(1, ")");
    };
  }

  /** play(), which waits after every frame: the item authority answers when the browser has nothing else to do. */
  async run(): Promise<void> {
    const { task, host, rng } = this, { school } = task, life = host.session.lifecycle;
    if (school.items) this.watch();
    this.itemRace();
    this.now = 20000 + (task.seed % 5) * 1000;
    this.script.push(`H ${task.slot ?? 0} 0 ${task.speed ?? 7} ${school.items ? 1 : 0} ${school.items?.slotCount ?? 2} ${school.laps} ${(this as any).world.data.licenseEvents ? 1 : 0}`);
    this.restart(); this.follow();
    this.step(FRAME); await this.settle();
    let again = false;
    for (let tick = 1; tick < task.ticks; tick++) {
      if (!again && task.seed % 3 === 0 && life.phase === 2 && this.now - life.startAtMs > 9000) { again = true; this.restart(); this.follow(); this.step(FRAME); await this.settle(); continue; }
      // Past the timer nobody waits in some of the runs.
      if (life.phase === 2 && !school.timeLimitMs && rng() < 0.00005) host.handleTimeAttackActions(life.forceFinish(this.now, { failed: rng() < 0.5 }), this.now);
      this.step(tick % 311 === 310 ? 3 * FRAME : FRAME); await this.settle();
      if (life.phase >= 3 && this.now - life.finishAtMs > 2500) break;
    }
    this.items?.dispose();
  }
  private follow(): void { this.checkpoint = undefined; if (this.task.school.course?.kind === "ItemAttackCheckPoint") this.script.push("c -1"); }

  private async settle(): Promise<void> {
    for (let i = 0; i < 12; i++) await Promise.resolve();
    // The last gate that was passed, as a reset would find it.
    const { host, vehicle } = this as any, map = new WeakMap(), here = { mine: true };
    restoreStoryCheckpoint(host.session.selection, { data: { firstSection: -1 }, getRouteState: () => here, routeStates: map } as any, vehicle);
    const found = map.get(vehicle);
    if (!found || found.mine || JSON.stringify(found) === JSON.stringify(this.checkpoint)) return;
    for (let i = 0; i < this.lastEntered.length; i += 3) if (this.lastEntered[i] === found.section && this.lastEntered[i + 1] === found.lap) { this.script.push(`c ${i / 3}`); this.checkpoint = found; this.met.checkpoints++; return; }
    throw new Error("a checkpoint that was not entered");
  }
  private lastEntered: number[] = [];

  protected override step(elapsed: number): void { this.part = 0; this.entered = []; super.step(elapsed); }

  protected override row(): void {
    // super.step() has put the frame's end into the script before the web ran: it belongs after what the web told.
    const at = this.script.lastIndexOf("."); this.script.splice(at, 1);
    if (this.part !== 3) throw new Error(`a frame with ${this.part} parts`);
    this.script.push(".");
    const { trace, vehicle, host } = this as any, effects = vehicle.itemEffects;
    this.lastEntered = this.entered;
    trace.put("ops", this.opResults); trace.put("forced", { failed: 2, cleared: 1 }[host.session.lifecycle.forcedResult as string] ?? 0);
    trace.put("entered", this.entered.length / 3); trace.put("entered.last", this.entered.length ? this.entered.at(-3)! * 1000 + this.entered.at(-2)! * 2 + this.entered.at(-1)! : -1);
    for (const kind of EFFECTS) trace.put(`fx.${kind}`, effects?.effects.get(kind) ? Math.max(1, Math.ceil(effects.remainingMs(kind))) : 0);
    super.row();
  }
  override coverage(): unknown { const { vehicle, host, trace } = this as any; return { met: this.met, wanted: {}, reached: {}, ticks: trace.rows.length, resets: this.resets, boosters: vehicle.runtime.resultBoosterCount, phase: host.session.lifecycle.phase, lap: (this as any).world.getRouteState(vehicle).lap }; }
}

/** The kart with items, as race-asset-builder.ts makes it. */
function armed(run: any, slotCount: number): any {
  const { parts, job } = run, { profile } = parts, spec: any = bundledVehicleSpecCatalog().createVehicleParameters({ itemId: parts.itemId, systemKey: profile.systemKey }, job.speed ?? 7, profile.body, "国服" as any).spec;
  const tuned: any = itemRaceVehicleSpec(spec, { kind: "item" }, profile.body, undefined);
  return new headDriving.AL({ ...parts.physicsParams, boostAccelFactorOnlyItem: tuned.boostAccelFactorOnlyItem, itemBoosterTime: tuned.itemBoosterTime, itemSlotCapacity: slotCount }, parts.collisionShape, false, job.speed === 4, false, headLibrary.vI(2));
}

// ---- the drivers

async function rivals(library: any, track: WebTrack, job: SchoolJob, catalog: any): Promise<{ trace: Trace; script: string[]; coverage: unknown; play: { config: object; ticks: number[] } }> {
  const { campaign, run, laps } = job.rivals!, ai = job.rivals!.ai ?? campaignGrid(campaign!, run!), trace = new Trace(), script: string[] = [], { world } = track;
  world.data.lapTarget = laps;
  const main: any = await createStoryAiRace(library, ai, job.track, laps), line = main.racers.map((one: any) => one.path.length > 2 ? one.path.map((p: any) => ({ ...p })) : []);
  main.bindRoute({ ...world.data, sections: world.data.sections }, world);
  script.push(`H ${laps} ${main.racers.length}`);
  main.racers.forEach((one: any, i: number) => {
    script.push(`L ${line[i].length} ${hex(one.config.speed)} ${hex(one.config.accel)} ${line[i].map(hex3).join(" ")}`);
    const advance = one.advance.bind(one);
    one.advance = (ms: number) => { script.push(`v ${i} ${hex(ms)} ${hex((one.elapsed < one.boostUntil ? 1.35 : 1) * (one.elapsed < one.slowUntil ? .4 : 1))} ${hex(one.elapsed)}`); advance(ms); };
    const hit = one.hit.bind(one);
    one.hit = (item: number, behaviour: any) => { const before = one.stoppedUntil, done = hit(item, behaviour); if (done.result === "hit" && behaviour.effect !== "slow") script.push(`h ${i}`); void before; return done; };
  });
  // What the drivers decide, for the client's own check of it (StoryRivals.cs): boxes on their way, whom they attack, their lead and effects.
  const frames = world.data.sections.flatMap((section: any) => section.frames), radius = catalog.cube.states.get("Stay")?.size ?? 2;
  const cubes: any = ai.freeItems || ai.mode === "speed" ? undefined : { cubes: Array.from({ length: 8 }, (_, id) => ({ id, position: { ...frames[Math.floor(frames.length * (id + 0.5) / 8)].position } })), position: () => undefined };
  const attacks: unknown[] = [], ticks: number[] = [], who = (id: string) => main.racers.find((one: any) => one.target.id === id);
  let now = 0;
  const authority: any = { options: { playerId: "me" }, attack(item: number, from: string, etaMs: number, { targets, point }: any = {}) {
    const landing = point && who(from).bombLanding();
    attacks.push({ ms: now, item, from, etaMs, targets, point: landing && [landing.x, landing.y, landing.z] });
  } };
  let draws = job.seed; const chance = Math.random;
  Math.random = () => { draws = Math.imul(draws, 48271) >>> 0; return draws / 4294967296; };
  try {
    const player = { ...main.racers[0].path[0] };
    for (let tick = 1; tick < job.ticks && main.racers.some((one: any) => one.target.alive); tick++) {
      now = tick * FRAME;
      let distance = 0;
      if (ai.mode === "speed") main.updateSpeed(now);
      else {
        // The player keeps near the first driver, before him and behind him in turn.
        Object.assign(player, main.racers[0].target.pose.position);
        distance = main.racers[0].distances[main.racers[0].segment] + Math.sin(now / 5000) * 60;
        main.update(now, now, player, distance, catalog, cubes, authority, undefined);
        if (tick % 700 === 0) for (const one of main.racers) one.hit(tick % 1400 ? ItemIdx.rocket : ItemIdx.waterBomb, catalog.get(tick % 1400 ? ItemIdx.rocket : ItemIdx.waterBomb).behaviour);
      }
      script.push(".");
      ticks.push(player.x, player.y, player.z, distance);
      for (const one of main.racers) ticks.push(one.target.pose.position.x, one.target.pose.position.y, one.target.pose.position.z, one.lead, one.boostUntil, one.shieldUntil, one.angelUntil, one.held ?? -1, one.target.alive ? 1 : 0);
      main.racers.forEach((one: any, i: number) => {
        const { pose } = one.target, name = `r${i}`;
        for (const what of ["position", "right", "up", "forward"]) for (const axis of ["x", "y", "z"]) trace.put(`${name}.${what}.${axis}`, pose[what][axis]);
        const from = one.distances[one.segment], to = one.distances[one.segment + 1];
        trace.put(`${name}.distance`, one.target.alive ? from + (to - from) * (one.offset / one.path[one.segment].distanceTo(one.path[one.segment + 1])) : from);
        trace.put(`${name}.finishMs`, one.target.alive ? -1 : one.finishMs);
        const landing = one.bombLanding(); for (const axis of ["x", "y", "z"]) trace.put(`${name}.ahead.${axis}`, landing[axis]);
      });
      trace.end();
    }
  } finally { Math.random = chance; }
  return { trace, script, coverage: { reached: {}, wanted: {}, drivers: main.racers.length, attacks: attacks.length, finished: main.racers.filter((one: any) => !one.target.alive).length, lines: line.map((one: any[]) => one.length) },
    play: { config: { name: job.name, track: job.track, laps, ai, campaign, run, seed: job.seed, radius, boxes: cubes?.cubes.map((one: any) => [one.position.x, one.position.y, one.position.z]) ?? [], attacks }, ticks } };
}

// ---- the recorded rivals

/** The race that a story's recording runs, with a player who drives the way of the first in it, a little faster and slower in turn. */
async function ways(library: any, track: WebTrack, job: SchoolJob): Promise<{ trace: Trace; script: string[]; coverage: unknown; way: { config: object; ticks: number[] } }> {
  const task = job.way!, trace = new Trace(), script: string[] = [], { world } = track;
  world.data.lapTarget = task.laps;
  const { sources, timeMs } = storyGhostSources(await new StoryResources(library).loadGhost(task.chapter, { readyStage: task.stage } as any, task.ksv), job.track, { ...task, track: job.track } as any, { karts: [], characters: [] } as any);
  const owners: any[] = [...sources, {}].map((_, i) => ({ i }));
  const route = new GhostRouteProgress<any>({
    resetRouteState(owner: any, at: any) { script.push(`b ${owner.i} ${hex3(at)}`); return world.resetRouteState(owner, at); },
    updateRoute(owner: any, before: any, next: any) { script.push(`w ${owner.i} ${hex3(next)}`); return world.updateRoute(owner, before, next); },
    getRouteState: (owner: any) => world.getRouteState(owner),
  } as any);
  const playbacks = sources.map((one: any) => new headTimeAttack.nf0(one.record)), pose = (sample: any) => headTimeAttack.LL("sample" in sample ? sample.sample : sample, headTimeAttack.kL()).position;
  // stamp 0 lies at the world's origin; the grid is where the first place after it is
  owners.forEach((owner, i) => route.seed(owner, pose((playbacks[i] ?? playbacks[0]!).sample(100))));
  const judge = task.chase && new ChaseJudge({ ...task.chase, kind: task.kind, rivalTimeMs: timeMs } as any), knockout = task.knockout && new KnockoutRace(task.knockout, task.laps);
  const ticks: number[] = [], GO = 7000, seen = { cleared: 0, failed: 0, out: 0 };
  let lead = 0, verdict = 0;
  for (let tick = 1; tick < job.ticks; tick++) {
    const raceMs = tick * FRAME;
    const positions = playbacks.map((one: any, i: number) => {
      const at = Math.max(0, raceMs + GO + ((sources[i] as any).timeOffsetMs ?? 0));
      const position = pose(one.sample(at));
      route.update(owners[i], one, at, position);
      return position;
    });
    lead += FRAME * (0.02 + 0.09 * Math.sin(raceMs / 9000 + job.seed));
    const mine = Math.max(100, raceMs + GO + lead);
    const position = pose(playbacks[0]!.sample(mine));
    route.update(owners.at(-1), playbacks[0]!, mine, position);
    const states = owners.map(owner => world.getRouteState(owner)), player = states.at(-1)!;
    if (judge && !verdict) verdict = { cleared: 1, failed: 2 }[judge.update(raceMs, player.distance - states[0]!.distance, chaseMetres(position, positions[0])) as string] ?? 0;
    if (knockout && !verdict) { knockout.update(player, states.slice(0, -1)); if (knockout.failed) verdict = 2; }
    ticks.push(raceMs, player.lap, f32(player.distance), verdict, knockout ? [...knockout.eliminated].reduce((all, i) => all | 1 << i, 0) : 0, ...states.slice(0, -1).flatMap(state => [f32(state.distance), state.lap]), position.x, position.y, position.z);
    states.forEach((state, i) => { trace.put(`w${i}.distance`, f32(state.distance)); trace.put(`w${i}.lap`, state.lap); });
    script.push("."); trace.end();
    if (states.every(state => state.lap > task.laps)) break;
  }
  if (verdict) seen[verdict === 1 ? "cleared" : "failed"]++;
  seen.out = knockout?.eliminated.size ?? 0;
  return { trace, script, coverage: { reached: {}, wanted: {}, rivals: sources.length, ...seen }, way: { config: { name: job.name, track: job.track, ...task }, ticks } };
}

const [site, karts, jobsPath, outFolder, seconds = "1e9"] = process.argv.slice(2);
if (!outFolder) { console.error("usage: node trace-school.mjs <site folder> <karts folder> <jobs.json> <out folder> [seconds]"); process.exit(2); }
const jobs: SchoolJob[] = JSON.parse(readFileSync(jobsPath!, "utf8"));
mkdirSync(outFolder, { recursive: true });
const library = await openLibrary(site!), catalog = await itemCatalogFor(library);
let failed = 0;
for (const job of jobs) {
  const begun = performance.now();
  if (job !== jobs[0] && begun > Number(seconds) * 1000) break;
  try {
    const track = await openWebTrack(library, job.track);
    let told: { trace: Trace; script: string[]; coverage: unknown; play?: { config: object; ticks: number[] }; way?: { config: object; ticks: number[] } };
    if (job.way) told = await ways(library, track, job);
    else if (job.rivals) told = await rivals(library, track, job, catalog);
    else {
      // An item race has no traps of the ordinary kind (timeattack/race-asset-builder.ts).
      const run: any = new SchoolRun(job.school.items ? { ...track, traps: undefined, trapField: undefined } : track, job, karts!, catalog);
      if (job.school.items) { run.vehicle = armed(run, job.school.items.slotCount); run.vehicle.setDualBoostAuto(true, run.parts.itemId); run.host.session.physics = run.vehicle; run.host.getPhysics = () => run.vehicle; }
      await run.run();
      told = { trace: run.trace, script: run.script, coverage: run.coverage() };
    }
    const file = path.join(outFolder, job.name);
    writeFileSync(`${file}.names.txt`, told.trace.names.join("\n") + "\n");
    writeFileSync(`${file}.script`, told.script.join("\n") + "\n");
    writeFileSync(`${file}.js.bin`, told.trace.bytes());
    for (const kind of ["play", "way"] as const) if (told[kind]) { writeFileSync(`${file}.${kind}.json`, JSON.stringify(told[kind]!.config)); writeFileSync(`${file}.${kind}.bin`, new Float64Array(told[kind]!.ticks)); }
    console.log(`RESULT ${JSON.stringify({ name: job.name, mode: job.mode, track: job.track, ticks: told.trace.rows.length, values: told.trace.names.length, runMs: Math.round(performance.now() - begun), coverage: told.coverage })}`);
  } catch (error) {
    failed++;
    console.log(`FAILED ${JSON.stringify({ name: job.name, mode: job.mode, track: job.track, error: String((error as Error)?.stack ?? error).slice(0, 1500) })}`);
  }
}
process.exit(failed ? 1 : 0);
