// trace-track.ts, mode "solo": one kart in the web's own time attack stage (generated/timeattack.js: stage-update.ts,
// driving-loop.ts, race-reset.ts, …) and input bridge. The host around them holds the web's real parts where they reach
// the kart, and nothing where they only draw or sound. A driver follows the route and is put before every consumer.
import { PerspectiveCamera, Scene } from "three";
import { DrivingInputAccumulator, DrivingAction as A } from "@head/input/driving-input.ts";
import { AutoForwardAssist } from "@head/input/auto-forward.ts";
import { NitroSeamlessQueue } from "@head/input/nitro-seamless.ts";
import { KartPresentationView } from "@head/world/kart-presentation-view.ts";
import { TimeAttackLifecycle } from "@head/timeattack/lifecycle.ts";
import { updateKartBoosterState } from "@head/app/race-services.ts";
import { countTraps, f32, hex, hex3, kartAnimation, kartParts, newVehicle, random, Trace, traceKart, traceRace, traceTrack, watchRoads, type KartParts, type WebTrack } from "./web-race";
import { refusal, Tour, TrackPlan, type Placement } from "./track-plan";
import type { Job } from "./trace-track";

const timeattack: any = await import("@head/generated/timeattack.js");
const headVehicle: any = await import("@head/generated/vehicle.js");

const FRAME = 16, GO = 7000;
const vehicleOf = (host: any): any => host.session.physics;
/** Whatever is called on it does nothing. */
const silent = (): any => new Proxy({}, { get: (_, name) => name === "then" ? undefined : () => undefined, set: () => true });

export class SoloRun {
  readonly trace = new Trace(); readonly script: string[] = [];
  protected readonly rng: () => number; protected readonly parts: KartParts; protected readonly vehicle: any; protected readonly world: any;
  protected readonly host: any; protected readonly stage: any; private readonly bridge: any;
  protected readonly animation: any; protected tour: Tour | undefined; protected readonly wanted: Record<string, number[]> = {};
  protected now = 0; protected edges: { action: number; down: boolean }[] = []; private lost = false; protected presentation = 0;
  private reordered = false; protected gaugeFull = false; protected teleports = 0; protected resets = 0;
  protected readonly traps = { hits: 0, last: -1 };
  // the driver
  protected readonly keys = new Set<number>(); protected slow = 0; protected backUntil = 0; private driftUntil = 0; protected startPress = 0;
  private readonly seen = { onMoving: 0, movingFast: 0, movingNodes: new Set<unknown>(), warpPhases: new Set<number>(), warpsDone: 0, resetPhases: new Set<number>(),
    lifePhases: new Set<number>(), knockback: 0, trapped: 0, immune: 0, scaled: 0, gravity: 0, boosts: 0, sections: new Set<number>(), restarts: 0, obstacleHits: 0, effects: new Set<number>() };

  constructor(protected readonly track: WebTrack, protected readonly job: Job, karts: string) {
    this.rng = random(job.seed); this.world = track.world;
    const speed = job.speed ?? 7;
    this.parts = kartParts(karts, job.kart ?? 1587, speed, job.version);
    const vehicle = this.vehicle = newVehicle(this.parts, !!job.booster, speed);
    vehicle.setDualBoostAuto(true, this.parts.itemId);
    this.animation = kartAnimation(this.parts.profile);
    this.host = this.makeHost();
    this.stage = new timeattack.df0(this.host);
    this.bridge = new timeattack.n60(this.host);
    this.stage.setInterface({ action2D: silent(), result: silent(), trackInfoCard: silent(), dispose() {},
      gameplayUi: { reset() {}, startSlotReorder: () => { this.reordered = true; }, startBoostGaugeFull: () => { this.gaugeFull = true; }, startTeamBoostGaugeFull() {} } });
    // The record, the account and the way back to the garage are no part of the race.
    this.stage.showTimeAttackResult = () => {};
    const warp = this.stage.applyWarpNextAction.bind(this.stage);
    this.stage.applyWarpNextAction = (action: any) => { if (action.kind === "teleport") this.teleports++; if (action.kind === "finish-warp-letterbox") this.seen.warpsDone++; warp(action); };
    countTraps(track, this.traps);
    watchRoads(this.world, triangle => { this.lastMoving = triangle; }, triangle => { this.lastTouched = triangle; });
  }
  protected lastMoving: any; protected lastTouched: any;

  private makeHost(): any {
    const { track, vehicle, parts, job } = this, run = this, view = new KartPresentationView(new Scene(), { makeWheelPresentation: silent, makeBalloon: () => new Scene(), disposeObject() {} } as any);
    view.setModel(new Scene(), { attachments: [], ...parts.profile.visual }, this.animation);
    let boosterState = 0;
    const session: any = {
      lifecycle: new TimeAttackLifecycle(), speedResetState: headVehicle.pr(), coordinator: undefined, track: track.world, physics: vehicle,
      ghosts: [], rankColors: [], characterDecorations: [], pendingCharacterFinishMotion: 0, admission: track.map.admission,
      cameraMode: "ready", warpCameraFrozen: false, warpHud: { hidden: false }, warpBlackBar: { ratio: 0, setRatio(ratio: number) { this.ratio = ratio; } },
      // The picture of the warp's camera; without that camera the web stops the race.
      warpNextCamera: track.map.warpNextCamera && (() => {}),
      trackEventEffects: { trigger() {}, remove() {}, update() {} }, hazardTraps: track.traps,
      // kart-booster-effects.ts setState(): when the dual booster's use begins.
      kartEffects: { update() {}, setState: (state: number, mode: number) => { const changed = state !== boosterState; boosterState = state; return changed && mode === 3 && state === 10; } },
    };
    const host: any = {
      session,
      resourceVersion: "p3553", paused: false, frameTimeSeconds: 0, previousRenderTime: 0, currentGhostEquipment: () => undefined, workProfiler: undefined,
      // The browser adds fractions of a second here; the reference counts whole ms.
      get presentationClockMs() { return run.presentation; }, set presentationClockMs(value: number) { run.presentation = Math.round(value); },
      get currentPlayerSlot() { return job.slot ?? 0; }, set currentPlayerSlot(_: number) { /* the script's */ },
      shell: { started: true, halted: false, clearHalt() {} }, setPaused(paused: boolean) { host.paused = paused; },
      input: { drain: () => { const drained = { cancelled: run.lost, transitions: run.edges }; run.edges = []; run.lost = false; return drained; }, cancelAll() {}, setEnabled() {} },
      drivingInput: new DrivingInputAccumulator(), autoForward: new AutoForwardAssist(), nitroSeamless: new NitroSeamlessQueue(), warpNext: new headVehicle.Qk(),
      gamepad: { reset() {}, poll: () => [] }, getGamepadPads: () => [], getGamepadMap: () => ({}), resumeGamepadAutoForward() {}, getTachometer: () => undefined, getLampFlares: () => undefined,
      touchControls: silent(), lightFactor: silent(), cameraShake: silent(), cameraWave: silent(), driveCameraman: silent(), surroundCameraman: silent(), tachometerGaugePreserve: silent(),
      toonStageBinding: silent(), clientFramerate: silent(), hud: silent(), scene: { visible: true }, camera: new PerspectiveCamera(), kartView: view,
      audio: { kartAudio: silent(), countdownAudio: silent() }, gameOptions: {}, updateHud() {}, updateDevToolsTrackObjects() {}, updateActiveRaceCamera() {},
      returnToReady: () => Promise.resolve(), getPhysics: () => vehicle, getTrack: () => track.world, getLifecycle: () => session.lifecycle,
      getDrivingSnapshot: () => run.bridge.getDrivingSnapshot(), drainDrivingInput: (now: number, raw: number) => run.bridge.drainDrivingInput(now, raw),
      handleSpeedReset: (player: boolean) => run.stage.initiateSpeedReset(player), advanceResetCompletion: (now: number) => run.stage.advanceResetCompletion(now),
      handleTimeAttackActions: (actions: unknown, now: number) => run.stage.handleTimeAttackActions(actions, now),
      handleTimeAttackActionAudio: (action: unknown, now: number) => run.stage.handleTimeAttackActionAudio(action, now),
      updateTimeAttackRoute: (now: number, before: number, after: number) => run.stage.updateTimeAttackRoute(now, before, after),
      applyWarpNextActions: (actions: unknown) => run.stage.applyWarpNextActions(actions),
      updateKartBoosterState: (now: number, action8: unknown, animation: unknown) => updateKartBoosterState({ session, physics: vehicle, kartView: view } as any, now, action8, animation),
    };
    // The scene follows this camera, which stands still; nothing on the kart's way does.
    host.camera = track.camera;
    return host;
  }

  // ---- the race

  protected restart(): void {
    this.script.push(`Z ${hex(this.now)}`); this.stage.restartRace(); this.keys.clear(); this.seen.restarts++;
    this.tour?.forget(); this.backUntil = this.driftUntil = 0;
    this.startPress = [-260, -100, -99, 0, 40, 100, 101, 180][Math.floor(this.rng() * 8)]!;
  }

  play(): void {
    // Where the web's own code gives up its race stops with a message; the ticks before it still count.
    try { this.race(); }
    catch (error) {
      if (!refusal(error) || this.trace.rows.length < this.fewest) throw error;
      this.stopped = `tick ${this.trace.rows.length}: ${(error as Error).message}`;
      this.script.length = this.whole; this.trace.drop();
    }
  }
  /** Through gates, all or the ones named. */
  private get gates(): boolean { return !!this.job.gates || !!this.job.targets?.some(text => text.startsWith("gate ")); }
  /** Rows without which a run says nothing. */
  protected readonly fewest: number = 500;
  private stopped: string | undefined; private whole = 0; protected covered: number[] = [];

  protected race(): void {
    const { job, host } = this, life = host.session.lifecycle;
    this.now = 20000 + (job.seed % 5) * 1000;
    this.script.push(`H ${job.slot ?? 0} ${job.booster ? 1 : 0} ${job.speed ?? 7}`);
    this.restart();
    this.step(FRAME);
    // The moving things have places now. All roads, for what the report calls missing is this race's list.
    const plan = new TrackPlan(this.track, this.rng, 12, Infinity, this.gates), { hits } = this.track;
    for (const { kind, index, moves } of plan.targets) for (const word of moves ? [kind, "carried"] : [kind]) (this.wanted[word] ??= []).push(index);
    const targets = plan.targets.filter(target => job.gates ? target.kind === "gate" : !job.targets || job.targets.some(text => text.replace("carried", "moving") === `${target.kind} ${target.index}`));
    const tour = this.tour = new Tour(this.track, plan, [...targets], { events: () => [hits.events, hits.lastEvent], traps: () => [this.traps.hits, this.traps.last],
      teleports: () => this.teleports, resets: () => this.resets, finished: () => life.phase >= 3, section: () => this.track.world.getRouteState(vehicleOf(host)).section, rides: () => vehicleOf(host).wheels.grounded ? this.lastMoving : undefined, touches: () => this.lastTouched });
    this.covered = plan.covered;
    let again = false;
    for (let tick = 1; tick < job.ticks; tick++) {
      // One start over, best in the middle of a warp or a trap's effect.
      const busy = host.warpNext.phase !== 0 || this.vehicle.itemEffects?.effects.size > 0;
      if (!again && life.phase === 2 && this.now - life.startAtMs > 5000 && (tour.done || (busy && tour.waiting.length <= targets.length * 0.5))) {
        again = true; this.restart(); this.step(FRAME); continue;
      }
      const left = life.startAtMs - this.now;
      // Most starts have a frame exactly on GO, as the web's own AI race has.
      this.step(job.seed % 4 !== 3 && left > FRAME && left < 2 * FRAME ? left - FRAME : tick % 311 === 310 ? 3 * FRAME : FRAME);
      if (life.phase >= 3 && this.now - life.finishAtMs > 3600) break;
      if (tour.done && job.gates) break;
      if (tour.done) tour.waiting.push({ kind: "finish", index: 0 });
    }
  }

  protected step(elapsed: number): void {
    this.now += elapsed;
    const { host, stage, vehicle, seen } = this, session = host.session, life = session.lifecycle;
    this.script.push(`T ${hex(this.now)}`);
    this.reordered = this.gaugeFull = false; this.lastMoving = this.lastTouched = undefined;
    this.drive();
    host.frameTimeSeconds = elapsed / 1000;
    const phase = session.speedResetState.phase;
    this.script.push(...this.track.turn(this.now), ".");
    stage.update({ nowMs: this.now });
    // One can begin in the frame in which the last one ends.
    const staged = session.speedResetState.phase; if (staged && (!phase || staged < phase)) this.resets++;
    if (vehicle.wheels.grounded && this.lastMoving) {
      const speed = vehicle.wheels.surfaceVelocity; seen.onMoving++;
      if (speed.x || speed.y || speed.z) seen.movingFast++;
      seen.movingNodes.add(this.lastMoving.origin.mesh.node);
    }
    seen.warpPhases.add(host.warpNext.phase); seen.resetPhases.add(session.speedResetState.phase); seen.lifePhases.add(life.phase); seen.sections.add(this.world.getRouteState(vehicle).section);
    const effects = vehicle.itemEffects; if (effects?.effects.get("trap")) seen.trapped++; if (effects?.effects.get("knockback")) seen.knockback++; if (effects?.immune) seen.immune++;
    if (vehicle.runtime.eventScaleTarget.x !== vehicle.runtime.eventScaleStart.x) seen.scaled++;
    if (this.track.hits.effect >= 0) seen.effects.add(this.track.hits.effect);
    this.row(); this.whole = this.script.length;
    this.tour?.check(this.now);
  }

  protected row(): void {
    const { trace, host, stage, vehicle, track, world } = this, session = host.session, life = session.lifecycle;
    trace.put("now", this.now);
    traceKart(trace, vehicle, world.getRouteState(vehicle), this.animation, host.drivingInput.snapshot());
    traceTrack(trace, track, track.traps?.field);
    traceRace(trace, { vehicle, warp: host.warpNext, coordinator: session.coordinator, resetState: session.speedResetState, lowSpeedAt: stage.lowSpeedResetStartedAtMs,
      lapTiming: life.lapTiming, teleports: this.teleports, resets: this.resets, traps: this.traps }, track);
    for (const name of ["phase", "countdownSubstate", "startAtMs", "finishAtMs", "finishElapsedMs"]) trace.put(`life.${name}`, life[name]);
    trace.put("kartVisible", host.kartView.root.visible); trace.put("camera.frozen", session.warpCameraFrozen); trace.put("hud.hidden", session.warpHud.hidden);
    trace.put("blackBar", session.warpBlackBar.ratio); trace.put("mode.reordered", this.reordered); trace.put("mode.gaugeFull", this.gaugeFull);
    trace.end();
  }

  // ---- the driver

  protected press(action: number, down: boolean): void {
    if (down === this.keys.has(action)) return;
    if (down) this.keys.add(action); else this.keys.delete(action);
    this.edges.push({ action, down });
  }

  protected put(at: Placement): void {
    const { vehicle, world, host } = this;
    this.script.push(`P ${at.section} ${hex3(at.position)} ${hex3(at.forward)} ${hex3(at.up)} ${hex3(at.velocity)} ${at.lap} ${hex(at.completed)}`);
    world.warpRouteToSection(vehicle, at.section);
    world.routeStates.set(vehicle, { ...world.getRouteState(vehicle), lap: at.lap, completedDistance: f32(at.completed), distance: f32(at.completed) });
    vehicle.completeCheckpointPose({ position: at.position, forward: at.forward, up: at.up }, true);
    vehicle.restoreResetInteraction();
    vehicle.body.linearVelocity = { ...at.velocity };
    host.session.coordinator.synchronizePositionAnchor();
  }

  protected drive(): void {
    const { rng, host, vehicle, tour } = this, life = host.session.lifecycle, race = life.startAtMs ? this.now - life.startAtMs : -GO;
    this.edges = [];
    // Where the first frame of a section hangs over a pit one reset follows the other: a kart on its way to a gate is taken from the third phase, in which it drives.
    const { phase } = host.session.speedResetState, free = life.phase === 2 && race > 1200 && host.warpNext.phase === 0 && (phase === 0 || (phase === 3 && this.gates));
    // First the road from the start, then every place in turn.
    const placement = tour && free && race > 5000 ? tour.next(this.now) : undefined;
    if (placement) { this.backUntil = this.slow = 0; this.put(placement); }
    if (life.phase === 2 && rng() < 0.0007) { this.lost = true; this.keys.clear(); this.script.push("C"); }
    else if (life.phase < 3) this.steer(race);
    const effects = vehicle.itemEffects;
    // Half of the bubbles are beaten, the others run out.
    if (effects?.effects.get("trap") && this.traps.hits % 2 && rng() < 0.4) this.press(rng() < 0.5 ? A.SteerLeft : A.SteerRight, rng() < 0.5);
    if (life.phase === 2 && race > 1500 && rng() < (tour?.target ? 0.0004 : 0.002)) this.edges.push({ action: A.Reset, down: true }, { action: A.Reset, down: false });
    this.script.push(`K ${this.edges.length}${this.edges.map(edge => ` ${edge.action} ${edge.down ? 1 : 0}`).join("")}`);
    this.edges.forEach(edge => Object.assign(edge, { sourceKind: "keyboard" }));
  }

  protected steer(race: number): void {
    const { rng, vehicle, world, tour } = this, { body } = vehicle, speed = Math.hypot(body.linearVelocity.x, body.linearVelocity.z), racing = race >= 0;
    let goal = tour?.aimAt;
    if (goal && (goal.x - body.position.x) * body.forward.x + (goal.z - body.position.z) * body.forward.z < 0) goal = tour!.aimAt = undefined;
    if (!goal) {
      try { const sample = world.sampleRoute(vehicle, 6 + speed * 0.55); if (sample.sampled) goal = sample.point; } catch { /* the route ends here */ }
      goal ??= { x: body.position.x + body.forward.x, y: 0, z: body.position.z + body.forward.z };
    }
    const dx = goal!.x - body.position.x, dz = goal!.z - body.position.z;
    // body.right points to the driver's left (the game's frame is mirrored).
    const angle = Math.atan2(-(dx * body.right.x + dz * body.right.z), dx * body.forward.x + dz * body.forward.z), wanted = race >= this.startPress;
    if (racing && wanted && speed < 3) this.slow++; else if (this.backUntil < race) this.slow = 0;
    if (this.slow > 60) { this.backUntil = race + 900; this.slow = 0; }
    const back = racing && race < this.backUntil, still = !!tour?.still;
    this.press(A.Forward, wanted && !back && !still);
    this.press(A.Reverse, back && !still);
    this.press(A.SteerLeft, back ? angle > 0.06 : angle < -0.06);
    this.press(A.SteerRight, back ? angle < -0.06 : angle > 0.06);
    if (racing && Math.abs(angle) > 0.32 && speed > 14 && race > this.driftUntil) this.driftUntil = race + 220 + rng() * 500;
    this.press(A.Drift, racing && race < this.driftUntil && Math.abs(angle) > 0.05);
    this.press(A.UseItemOrBooster, racing && (rng() < 0.03 || (this.keys.has(A.UseItemOrBooster) && rng() < 0.6)));
    this.press(A.GaugeState, racing && (this.keys.has(A.GaugeState) ? rng() < 0.7 : rng() < 0.004));
    this.press(A.ReorderItems, this.keys.has(A.ReorderItems) ? rng() < 0.5 : rng() < 0.004);
  }

  coverage(): unknown {
    const { seen, world, vehicle, wanted, tour } = this, list = (values: Iterable<number>) => [...values].sort((a, b) => a - b);
    return { wanted, reached: tour!.numbers(), covered: this.covered, stopped: this.stopped,
      failed: tour!.failed, left: tour!.waiting.map(target => `${target.kind} ${target.index}`),
      movingRoads: new Set((world.data.movingRoadTriangles ?? []).map((t: any) => t.origin.mesh.node)).size, onMoving: seen.onMoving, movingWithVelocity: seen.movingFast, movingNodes: seen.movingNodes.size,
      eventHits: this.track.hits.events, eventEffects: list(seen.effects), teleports: this.teleports, warpsDone: seen.warpsDone, warpPhases: list(seen.warpPhases), trapHits: this.traps.hits, trapped: seen.trapped, knockback: seen.knockback, immune: seen.immune,
      resets: this.resets, resetPhases: list(seen.resetPhases), lifePhases: list(seen.lifePhases), restarts: seen.restarts, scaled: seen.scaled, boosters: vehicle.runtime.resultBoosterCount, sections: `${seen.sections.size}/${world.sections.length}` };
  }
}
