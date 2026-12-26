// The web's side of the mode "recorded" (tests/tracks/run.py): the time attack as the web plays a recorded run
// (timeattack/ai-race.ts), against the plugin's solo functions, which players race with: kc_reset, then kc_step_events
// in every tick. The rows begin with the frame at GO and end before the one that crosses the line for the last time.
//   node trace-recorded.mjs <site folder> <folder with kart-profiles.json> <jobs.json> <out folder> [seconds]     as trace-track.mjs
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { AIFrameClock } from "@head/timeattack/ai-input-file.ts";
import type { AIRaceRequest } from "@head/timeattack/ai-race.ts";
import { DrivingAction as A } from "@head/input/driving-input.ts";
import { openLibrary } from "./head-track";
import { openWebTrack, type WebTrack } from "./web-race";
import { Tour, TrackPlan } from "./track-plan";
import { SoloRun } from "./trace-solo";
import type { Job } from "./trace-track";

const TICK = 16;
/** The plugin's race clock begins there (SOLO_CLOCK_MS), one step after the web's restart. */
const FIRST = 10000;
Object.assign((globalThis as any).document, { addEventListener() {}, removeEventListener() {} });

class RecordedRun extends SoloRun {
  private readonly ai: AIRaceRequest;

  constructor(track: WebTrack, job: Job, karts: string) {
    super(track, job, karts);
    const clock = new AIFrameClock(), reset = clock.reset.bind(clock);
    clock.reset = () => reset(FIRST - TICK, TICK);
    // The driver writes each tick's keys just before it is played.
    const ticks: { action: number; down: boolean }[][] = []; ticks.length = 1e6;
    this.ai = { id: 1, cursor: 0, clock, restore() {}, onReturn() {}, onResult() {},
      input: { trackId: job.track, kartId: job.kart!, laps: 1, speed: job.speed ?? 7, booster: job.booster ? 1 : 0, startSlot: 0, durationMs: 600_000, tickMs: TICK, ticks } as any };
    this.host.session.selection = { aiRace: this.ai };
    this.vehicle.setDualBoostAuto(false, this.parts.itemId);
    const turn = track.turn;
    track.turn = now => this.host.session.lifecycle.phase === 2 ? turn(now) : [];
  }

  /** The rows only begin at GO. */
  protected override readonly fewest = 300;

  protected override race(): void {
    const { job, host, stage } = this, life = host.session.lifecycle;
    this.now = FIRST - TICK;
    this.script.push(`H 0 ${job.booster ? 1 : 0} ${job.speed ?? 7}`);
    this.restart();
    stage.update({ nowMs: this.now });
    // The plugin runs the countdown by itself.
    while (life.phase < 2) { this.step(life.startAtMs ? Math.min(TICK, life.startAtMs - this.now) : TICK); this.script.length = 1; }
    const plan = new TrackPlan(this.track, this.rng, 6, 14), { hits } = this.track;
    for (const { kind, index, moves } of plan.targets) for (const word of moves ? [kind, "carried"] : [kind]) (this.wanted[word] ??= []).push(index);
    const tour = this.tour = new Tour(this.track, plan, [...plan.targets], { events: () => [hits.events, hits.lastEvent], traps: () => [this.traps.hits, this.traps.last],
      teleports: () => this.teleports, resets: () => this.resets, finished: () => life.phase >= 3, section: () => this.track.world.getRouteState(this.vehicle).section, rides: () => this.vehicle.wheels.grounded ? this.lastMoving : undefined, touches: () => this.lastTouched });
    this.covered = plan.covered;
    for (let tick = 1; tick < job.ticks && !this.ai.result; tick++) {
      this.step(TICK);
      if (tour.done) tour.waiting.push({ kind: "finish", index: 0 });
    }
    // The web's race is over with the line, the plugin's kart rolls on as a player's does: of this frame only the time counts.
    if (this.ai.result) { this.trace.rows.pop(); this.script[this.script.length - 1] = `F ${this.ai.result.elapsedMs}`; }
  }

  protected override row(): void { if (this.host.session.lifecycle.phase >= 2) super.row(); }

  protected override drive(): void {
    const { rng, host, vehicle, tour, ai } = this, life = host.session.lifecycle, race = this.now - life.startAtMs;
    this.edges = [];
    if (life.phase !== 2) return;
    const free = race > 1200 && host.warpNext.phase === 0 && host.session.speedResetState.phase === 0;
    const placement = tour && free && race > 5000 ? tour.next(this.now) : undefined;
    if (placement) { this.backUntil = this.slow = 0; this.put(placement); }
    this.steer(race);
    // In a recorded run no key breaks a bubble.
    if (vehicle.itemEffects?.effects.get("trap") && rng() < 0.4) this.edges.push({ action: A.SteerLeft, down: true }, { action: A.SteerLeft, down: false });
    if (race > 1500 && rng() < 0.0006) this.edges.push({ action: A.Reset, down: true }, { action: A.Reset, down: false });
    this.script.push(`K ${this.edges.length}${this.edges.map(edge => ` ${edge.action} ${edge.down ? 1 : 0}`).join("")}`);
    ai.input.ticks[ai.cursor] = this.edges as any;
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
    const run = new RecordedRun(await openWebTrack(library, track, "time-attack", true, job.lentCamera), job, karts!), file = path.join(outFolder!, name);
    run.play();
    writeFileSync(`${file}.names.txt`, run.trace.names.join("\n") + "\n");
    writeFileSync(`${file}.script`, run.script.join("\n") + "\n");
    writeFileSync(`${file}.js.bin`, run.trace.bytes());
    console.log(`RESULT ${JSON.stringify({ name, mode: "recorded", track, ticks: run.trace.rows.length, values: run.trace.names.length, runMs: Math.round(performance.now() - begun), coverage: run.coverage() })}`);
  } catch (error) {
    failed++;
    console.log(`FAILED ${JSON.stringify({ name, mode: "recorded", track, error: String((error as Error)?.stack ?? error).slice(0, 1500) })}`);
  }
}
process.exit(failed ? 1 : 0);
