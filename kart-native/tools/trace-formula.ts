// The web's side of the mode "formula" (tests/tracks/run.py): 极速方程 (formula/formula-runtime.ts and formula-engine.ts)
// in the web's own time attack stage, against the plugin's formula.h behind the same race. The kart is set behind one
// driver after the other, follows him, and uses its boost when it is full.
//   node trace-formula.mjs <site folder> <folder with kart-profiles.json> <jobs.json> <out folder> [seconds]     as trace-track.mjs
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { FormulaRuntime } from "@head/formula/formula-runtime.ts";
import { FORMULA_GROUPS, FORMULA_PIT_SURFACES, getFormulaNpcTuning } from "@head/formula/formula-data.ts";
import { openLibrary } from "./head-track";
import { Digest, hex, openWebTrack, putDigest, type WebTrack } from "./web-race";
import { SoloRun } from "./trace-solo";
import type { Job } from "./trace-track";

const FRAME = 16;

class FormulaRun extends SoloRun {
  private readonly formula: FormulaRuntime; private readonly pits: any[];
  private readonly met = { boosts: 0, pitTicks: 0, draftTicks: 0, stunned: new Set<number>(), finished: 0, playerFinished: false, npcBoosts: 0 };
  private activated = false; private next = 9000;

  constructor(track: WebTrack, job: Job, karts: string) {
    super(track, job, karts);
    const { difficulty, round } = job.formula!, groupId = round === 3 ? 2 : 1;
    this.formula = this.host.session.formula = new FormulaRuntime({ difficulty, groupId, round, trackId: job.track, playerName: "自己" } as any, this.host, track.world, this.vehicle);
    this.pits = FORMULA_PIT_SURFACES.find(pit => pit.trackId === job.track)?.triangles as any[] ?? [];
  }

  protected override race(): void {
    const { job, formula, rng } = this, { difficulty, round } = job.formula!, groupId = round === 3 ? 2 : 1;
    this.now = 20000;
    this.script.push(`H 0 0 7`);
    const numbers: number[] = [];
    for (let rank = 1; rank <= 20; rank++) for (const rider of FORMULA_GROUPS.find(group => group.id === groupId)!.riders) {
      const tuning = getFormulaNpcTuning(groupId as any, rider.id, difficulty as any, rank, round as any);
      numbers.push(tuning.speed, tuning.accel, ...tuning.boostIntervalSeconds);
    }
    this.script.push(`F ${round} ${numbers.map(hex).join(" ")} ${this.pits.length} ${this.pits.flatMap(({ a, b, c }) => [a, b, c].flatMap(p => [p.x, p.y, p.z])).map(hex).join(" ")}`);
    this.restart();
    this.step(FRAME);
    let again = false;
    for (let tick = 1; tick < job.ticks && !formula.request.result; tick++) {
      if (job.formula!.restarts && !again && formula.state.timeMs > 25000) { again = true; this.restart(); this.next = 9000; this.step(FRAME); continue; }
      this.step(rng() < 0.004 ? 7 * FRAME : rng() < 0.01 ? 3 * FRAME : FRAME);
      this.met.draftTicks += Number(!!formula.state.draftingNpcId); this.met.pitTicks += Number(formula.state.inPit);
      for (const npc of formula.state.npcs) { if (npc.stunned) this.met.stunned.add(npc.id); this.met.npcBoosts += Number(npc.boosting); }
    }
    this.met.finished = formula.state.finishedCount; this.met.playerFinished = !!formula.state.finishedCount && this.host.session.lifecycle.finishElapsedMs > 0;
  }

  protected override drive(): void {
    const { formula, vehicle, rng, host } = this, life = host.session.lifecycle, { state } = formula, engine = formula.engine as any;
    this.edges = [];
    const racing = life.phase === 2;
    if (racing && host.session.speedResetState.phase === 0 && state.timeMs > this.next && !(this.job.formula!.stops && state.timeMs > 60000)) {
      this.next = state.timeMs + 4000 + rng() * 5000;
      const running = state.npcs.filter((npc: any) => npc.finishedMs === undefined), pit = this.pits.length && rng() < 0.25 ? this.pits[Math.floor(rng() * this.pits.length)] : undefined;
      if (running.length) {
        // Behind a driver, or in the pit lane, on the lap of the first.
        const npc = running[Math.floor(rng() * running.length)]!, distance = npc.distance - 12 - rng() * 10, lap = Math.floor(distance / engine.lapLength), local = distance - lap * engine.lapLength;
        const order = engine.circuit.findLastIndex((part: any) => part.start <= local), part = engine.circuit[order], pose = engine.pose(distance, npc.id % 2 ? 1.7 : -1.7, true);
        const position = pit ? { x: (pit.a.x + pit.b.x + pit.c.x) / 3, y: (pit.a.y + pit.b.y + pit.c.y) / 3 + 0.3, z: (pit.a.z + pit.b.z + pit.c.z) / 3 } : pose.position, f = Math.fround, point = (p: any) => ({ x: f(p.x), y: f(p.y), z: f(p.z) });
        this.put({ section: this.track.world.sections.indexOf(part.section), position: point(position), forward: point(pose.forward), up: point(pose.up),
          velocity: point({ x: pose.forward.x * 50, y: pose.forward.y * 50, z: pose.forward.z * 50 }), lap: lap + 1, completed: lap * engine.lapLength + part.start } as any);
      }
    }
    const ahead = state.npcs.map((npc: any) => ({ npc, x: npc.position.x - vehicle.body.position.x, z: npc.position.z - vehicle.body.position.z })).filter(({ x, z }: any) => {
      const along = x * vehicle.body.forward.x + z * vehicle.body.forward.z; return along > 1 && along < 40 && Math.hypot(x, z) < 1.3 * along; }).sort((a: any, b: any) => Math.hypot(a.x, a.z) - Math.hypot(b.x, b.z))[0];
    (this as any).tour = { aimAt: racing && ahead ? ahead.npc.position : undefined, forget() {}, check() {} };
    if (life.phase < 3) this.steer(this.now - life.startAtMs);
    if (racing && rng() < 0.2) {
      this.script.push("A");
      if (formula.activate()) this.met.boosts++;
    }
    this.script.push(`K ${this.edges.length}${this.edges.map(edge => ` ${edge.action} ${edge.down ? 1 : 0}`).join("")}`);
    this.edges.forEach(edge => Object.assign(edge, { sourceKind: "keyboard" }));
  }

  /** The race's row, and behind it the formula's. */
  protected override row(): void {
    const { trace, formula } = this, { state, engine } = formula, end = trace.end.bind(trace);
    trace.end = () => trace.rows[0]!;
    super.row();
    trace.end = end;
    for (const name of ["timeMs", "charge", "boosting", "boostRemainingMs", "inPit", "hits", "playerRank", "finishedCount", "raceOver"] as const) trace.put(`formula.${name}`, state[name]);
    trace.put("formula.draft", state.draftingNpcId ?? 0); trace.put("formula.deadline", state.finishDeadlineMs ?? Infinity);
    for (const npc of state.npcs) {
      const place = new Digest(); place.point(npc.position); place.point(npc.right); place.point(npc.up); place.point(npc.forward);
      trace.put(`npc${npc.id}.distance`, npc.distance); trace.put(`npc${npc.id}.speed`, npc.speedKmh); trace.put(`npc${npc.id}.boosting`, npc.boosting); trace.put(`npc${npc.id}.stunned`, npc.stunned);
      putDigest(trace, `npc${npc.id}.pose`, place);
    }
    const table = new Digest();
    for (const row of engine.standings()) { table.mix(row.id); table.mix(row.distance); table.mix(row.finishedMs ?? Infinity); table.mix(row.points); }
    putDigest(trace, "formula.standings", table);
    trace.end();
  }

  override coverage(): unknown { return { reached: {}, ...this.met, stunned: this.met.stunned.size }; }
}

const [site, karts, jobsPath, outFolder, seconds = "1e9"] = process.argv.slice(2);
const library = await openLibrary(site!);
mkdirSync(outFolder!, { recursive: true });
let failed = 0;
for (const [index, job] of (JSON.parse(readFileSync(jobsPath!, "utf8")) as Job[]).entries()) {
  const begun = performance.now(), { name, track } = job;
  if (index && begun > Number(seconds) * 1000) break;
  try {
    const run = new FormulaRun(await openWebTrack(library, track, "time-attack", true, job.lentCamera), job, karts!), file = path.join(outFolder!, name);
    run.play();
    writeFileSync(`${file}.names.txt`, run.trace.names.join("\n") + "\n");
    writeFileSync(`${file}.script`, run.script.join("\n") + "\n");
    writeFileSync(`${file}.js.bin`, run.trace.bytes());
    console.log(`RESULT ${JSON.stringify({ name, mode: "formula", track, ticks: run.trace.rows.length, values: run.trace.names.length, runMs: Math.round(performance.now() - begun), coverage: run.coverage() })}`);
  } catch (error) {
    failed++;
    console.log(`FAILED ${JSON.stringify({ name, mode: "formula", track, error: String((error as Error)?.stack ?? error).slice(0, 1500) })}`);
  }
}
process.exit(failed ? 1 : 0);
