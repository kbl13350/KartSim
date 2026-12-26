// The web's side of the mode "player" (tests/tracks/run.py): the time attack with a player's keys, against the functions a
// player of the client races with: kc_reset, kc_start with the keys of the countdown, then kc_step with the keys held in
// every tick and kc_rescue; and against the structs the client shows and sounds (KcState, KcTrackState, KcSoundState).
// Everything is the web's loop for people but the frame at GO: that is a recorded run's, which only sets the kart's clock,
// for the client's ticks are counted from GO as there. After the finish or some time the race is started over.
//   node trace-player.mjs <site folder> <folder with kart-profiles.json> <jobs.json> <out folder> [seconds]     as trace-track.mjs
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { DrivingAction as A } from "@head/input/driving-input.ts";
import { openLibrary } from "./head-track";
import { hex, openWebTrack, type WebTrack } from "./web-race";
import { putShown, ShownCounts, type Heard } from "./shown-columns";
import { Tour, TrackPlan } from "./track-plan";
import { SoloRun } from "./trace-solo";
import type { Job } from "./trace-track";

const TICK = 16;
/** The plugin's race clock begins there. */
const FIRST = 10000;
/** KcKey, in the order in which the plugin takes keys that change in one tick. */
const KEYS: readonly number[] = [A.Forward, A.Reverse, A.SteerLeft, A.SteerRight, A.Drift, A.UseItemOrBooster, A.GaugeState, A.ReorderItems];
/** The bits of KcRaceEvent. */
const EVENTS: Record<string, number> = { lap: 32, "final-lap": 64, finish: 128, "show-result": 2048 };
type Change = [beforeMs: number, action: number, down: boolean];

class PlayerRun extends SoloRun {
  private readonly auto: boolean; private held = 0; private counting = false; private changes: Change[] = []; private early: number[] = []; private again = false;
  private counts = new ShownCounts(); private events = 0;
  private heard: Heard = { crash: 0, scrape: 0, landed: false, landing: 0, road: undefined, speed: 0 };

  constructor(track: WebTrack, job: Job, karts: string) {
    super(track, job, karts);
    this.auto = job.seed % 3 !== 0;
    this.vehicle.setDualBoostAuto(this.auto, this.parts.itemId);
    const { host, stage } = this, run = this, crash = this.vehicle.consumeCrashEffectRequest.bind(this.vehicle), act = stage.handleTimeAttackActions.bind(stage);
    host.audio.kartAudio = new Proxy({
      playCollision(strength: number) { run.heard.crash = strength; }, playSteeringCollision(gain: number) { run.heard.scrape = gain; }, playReset() { run.events |= 4096; },
      playLandingShock(landed: boolean, strength: number) { run.heard.landed = landed; run.heard.landing = strength; }, updateRoad(name: string | undefined, speed: number) { run.heard.road = name; run.heard.speed = speed; },
    } as any, { get: (own, name) => own[name] ?? (() => undefined) });
    // Without the picture the web leaves the request standing.
    host.session.crashEffect = { update() {}, reset() {} };
    host.session.trackEventEffects = { trigger() { run.counts.effects++; }, remove() {}, update() {} };
    this.vehicle.consumeCrashEffectRequest = () => { const hit = crash(); if (!this.counting) this.counts.crash += Number(hit); return hit; };
    stage.handleTimeAttackActions = (actions: { kind: string }[] | undefined, now: number) => { for (const { kind } of actions ?? []) this.events |= EVENTS[kind] ?? 0; act(actions, now); };
    const turn = track.turn;
    track.turn = now => host.session.lifecycle.phase === 2 ? turn(now) : [];
  }

  /** The rows only begin at GO. */
  protected override readonly fewest = 300;

  protected override race(): void {
    const { job, host } = this, life = host.session.lifecycle;
    this.script.push(`H ${job.slot ?? 0} ${job.booster ? 1 : 0} ${job.speed ?? 7} ${this.auto ? 1 : 0}`);
    this.now = FIRST - TICK;
    this.begin();
    const plan = new TrackPlan(this.track, this.rng, 4, 8), { hits } = this.track;
    for (const { kind, index, moves } of plan.targets) for (const word of moves ? [kind, "carried"] : [kind]) (this.wanted[word] ??= []).push(index);
    const tour = this.tour = new Tour(this.track, plan, [...plan.targets], { events: () => [hits.events, hits.lastEvent], traps: () => [this.traps.hits, this.traps.last],
      teleports: () => this.teleports, resets: () => this.resets, finished: () => life.phase >= 3, section: () => this.track.world.getRouteState(this.vehicle).section, rides: () => this.vehicle.wheels.grounded ? this.lastMoving : undefined, touches: () => this.lastTouched });
    this.covered = plan.covered;
    let again = 0;
    for (let tick = 1; tick < job.ticks; tick++) {
      if (!again && (tick > job.ticks * 0.7 || (life.phase >= 3 && this.now - life.finishAtMs > 3600))) { again = tick; this.again = true; this.begin(); tour.waiting.length = 0; continue; }
      if (again && tick > again + 1200) break;
      this.step(TICK);
      // Every race has a finish.
      if (tick === Math.floor(job.ticks * 0.55)) tour.waiting.length = 0;
      if (!again && tour.done) tour.waiting.push({ kind: "finish", index: 0 });
    }
  }

  /**
   * kc_reset and kc_start: a restart, a frame at the same time and the countdown. Starting over takes half a second here: before
   * that, obstacles far from the kart would keep triangles of the last race (moving-obstacle.ts), in a rhythm it left behind.
   */
  private begin(): void {
    const { host, rng } = this, life = host.session.lifecycle, at = this.now += this.again ? 512 : TICK, from = this.script.length;
    this.restart(); this.held = 0; this.early = []; this.changes = this.countdown();
    this.counts = new ShownCounts(); this.teleports = this.resets = 0;
    this.traps.hits = 0; this.traps.last = -1; Object.assign(this.track.hits, { events: 0, lastEvent: -1, effect: -1, effectAt: 0 });
    this.startPress = this.changes.some(([, action, down]) => action === A.Forward && down) ? -1 : [16, 40, 100, 101, 180][Math.floor(rng() * 5)]!;
    this.counting = true;
    while (life.phase < 2) this.step(life.startAtMs ? Math.min(TICK, life.startAtMs - this.now) : 0);
    this.counting = false;
    this.script.length = from;
    this.script.push(`S ${hex(at)} ${this.early.length / 2} ${this.early.join(" ")}`);
  }

  /** What a player may do before GO: the start boost pressed in time, too early, by letting go; drift held; anything besides. */
  private countdown(): Change[] {
    const { rng } = this, within = () => Math.floor(rng() * 101), long = () => 101 + Math.floor(rng() * 1500), F = A.Forward, D = A.Drift, some: Change[] = [];
    const one = Math.floor(rng() * 9), first = long(), second = within();
    if (one === 0) some.push([second, F, true]);
    if (one === 1) some.push([first, F, true]);
    if (one === 2) some.push([first, D, true], [second, F, true]);
    if (one === 3) some.push([first + 500, D, true], [Math.min(first, 950), F, true]);
    if (one === 4) some.push([first, F, true], [second, F, false]);
    if (one === 5) some.push([first + 200, D, true], [first, F, true], [90, F, false], [30, F, true]);
    if (one === 6) some.push([first, rng() < 0.5 ? A.SteerLeft : A.SteerRight, true], [second, F, true]);
    if (one === 7) some.push([first, D, true], [first - 50, D, false], [second, F, true], [Math.floor(second / 2), D, true]);
    for (let other = Math.floor(rng() * 4); other > 0; other--) {
      const action = KEYS[Math.floor(rng() * KEYS.length)]!, down = long() * 3;
      if (action !== F && action !== D) some.push([down, action, true], [Math.floor(down * rng()), action, false]);
    }
    return some.sort((a, b) => b[0] - a[0]);
  }

  protected override step(elapsed: number): void {
    const { host } = this, life = host.session.lifecycle, now = this.now + elapsed;
    // The frame at GO is a recorded run's, whose keys still are the player's: the lifecycle knows of no recording.
    host.session.selection = life.phase === 1 && now === life.startAtMs
      ? { aiRace: { cursor: 0, input: { ticks: { length: 1e9 } }, clock: { tickMs: TICK, advance: (wall: number, _: boolean, step: (now: number) => unknown) => step(wall) } } } : undefined;
    this.events = 0; this.heard = { crash: 0, scrape: 0, landed: false, landing: 0, road: undefined, speed: 0 };
    super.step(elapsed);
  }

  protected override drive(): void {
    const { rng, host, vehicle, tour } = this, life = host.session.lifecycle, race = life.startAtMs ? this.now - life.startAtMs : -7000;
    this.edges = [];
    let reset = false;
    if (this.counting) {
      while (this.changes.length && -this.changes[0]![0] <= race) { const [, action, down] = this.changes.shift()!; this.press(action, down); }
    } else {
      const free = life.phase === 2 && race > 1200 && host.warpNext.phase === 0 && host.session.speedResetState.phase === 0;
      const placement = tour && free && race > 5000 ? tour.next(this.now) : undefined;
      // Now and then the wrong way round, which the client tells its driver.
      if (placement && tour!.target!.kind === "section" && rng() < 0.3) for (const way of [placement.forward, placement.velocity]) { way.x = -way.x; way.z = -way.z; }
      if (placement) { this.backUntil = this.slow = 0; this.put(placement); }
      if (life.phase < 3) this.steer(race); else for (const key of [...this.keys]) this.press(key, false);
      // Half of the bubbles are beaten, the others run out.
      if (vehicle.itemEffects?.effects.get("trap") && this.traps.hits % 2 && rng() < 0.4) { const side = rng() < 0.5 ? A.SteerLeft : A.SteerRight; if (this.keys.has(side)) this.keys.delete(side); else this.keys.add(side); }
      reset = life.phase === 2 && race > 1500 && rng() < 0.0008;
    }
    // A key that went down and up again within the tick is not seen, neither by the client.
    let held = 0;
    KEYS.forEach((key, bit) => { if (this.keys.has(key)) held |= 1 << bit; });
    this.edges = KEYS.flatMap((action, bit) => (held ^ this.held) >> bit & 1 ? [{ action, down: !!(held >> bit & 1) }] : []);
    if (this.counting && held !== this.held) this.early.push(-race, held);
    this.held = held;
    if (reset) this.edges.push({ action: A.Reset, down: true }, { action: A.Reset, down: false });
    this.edges.forEach(edge => Object.assign(edge, { sourceKind: "keyboard" }));
    this.script.push(`k ${held} ${reset ? 1 : 0}`);
  }

  protected override row(): void {
    const { host, vehicle, counts, track } = this, { lifecycle: life, speedResetState: reset, warpHud } = host.session, { warpNext } = host;
    // stage-render.ts, with every picture.
    const kept = vehicle.consumeTimeAttackTachometerGaugePreserve(), booster = vehicle.consumeTimeAttackTachometerNormalBooster();
    if (life.phase < 2) return;
    if (!this.counting) { counts.motions(vehicle.runtime); counts.full += Number(this.gaugeFull); counts.kept += Number(kept); counts.boosters += Number(booster !== undefined); }
    counts.teleports = this.teleports; counts.resets = this.resets;
    // The client shows a finish one tick earlier than the web, whose recorded runs count so (KcState::finishMs).
    const finished = life.finishAtMs !== 0, finishMs = finished ? life.finishElapsedMs - TICK : 0;
    putShown(this.trace, { vehicle, track, counts, heard: this.heard, warpNext, warpAgeMs: this.presentation - warpNext.startMs, reset, traps: this.traps, animation: this.animation, now: this.now,
      raceMs: finished ? finishMs : this.now - life.startAtMs, finished, finishMs, events: this.events, racing: life.phase === 2, warpHudHidden: warpHud.hidden });
    super.row();
  }
}

const [site, karts, jobsPath, outFolder, seconds = "1e9"] = process.argv.slice(2);
const library = await openLibrary(site!);
mkdirSync(outFolder!, { recursive: true });
let failed = 0;
for (const [index, job] of (JSON.parse(readFileSync(jobsPath!, "utf8")) as Job[]).entries()) {
  const begun = performance.now(), { name, track } = job;
  if (index && begun > Number(seconds) * 1000) break;
  try {
    const run = new PlayerRun(await openWebTrack(library, track, "time-attack", true, job.lentCamera), job, karts!), file = path.join(outFolder!, name);
    run.play();
    writeFileSync(`${file}.names.txt`, run.trace.names.join("\n") + "\n");
    writeFileSync(`${file}.script`, run.script.join("\n") + "\n");
    writeFileSync(`${file}.js.bin`, run.trace.bytes());
    console.log(`RESULT ${JSON.stringify({ name, mode: "player", track, ticks: run.trace.rows.length, values: run.trace.names.length, runMs: Math.round(performance.now() - begun), coverage: run.coverage() })}`);
  } catch (error) {
    failed++;
    console.log(`FAILED ${JSON.stringify({ name, mode: "player", track, error: String((error as Error)?.stack ?? error).slice(0, 1500) })}`);
  }
}
process.exit(failed ? 1 : 0);
