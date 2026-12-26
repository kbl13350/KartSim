// The web's side of the mode "surfaces" (tests/tracks/run.py): the time attack of trace-solo.ts, its kart put on every
// kind of road that a track has, by the surface and rail names the wheels report, then before, beside, on and under every
// moving obstacle. Rows and scripts are those of "solo".
//   node trace-surfaces.mjs <site folder> <folder with kart-profiles.json> <jobs.json> <out folder> [seconds]     as trace-track.mjs
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { openLibrary } from "./head-track";
import { openWebTrack, f32, type Point, type WebTrack } from "./web-race";
import { TrackPlan, type Placement } from "./track-plan";
import { SoloRun } from "./trace-solo";
import type { Job } from "./trace-track";

const FRAME = 16, TRIES = 20, TRIES_AT_OBSTACLE = 8, PLACES = 8, PUT_OFF = 60, SPOTS = 60, STEPS = 12, STEEP = 0.65, DEEP = -5;
/** Which way of the kart's middle the first wheel is: to body.right, forward. */
const WHEEL = [1, 1] as const;
/** Three times: from a stand, with speed, and sliding sideways, the forward key pressed only then. */
const VISITS = 3, SPEED = [0, 20, 4, 6, 0, 32, 2, 12], ASIDE = [0, 0, 14, 0, 8, -14, 0, 10];
/** An obstacle: run into, waited for under it, from its side, dropped on. Without a press nobody has to wait. */
const ON_OBSTACLE = 4, WAIT = 6500;
/** On a triangle that may move: this much of the way to its second and to its third corner. */
interface Spot { t: any; u: number; v: number }
/** spots: where a wheel comes to this road. `under`: nowhere, for another road lies on all of it; `wall`: it is so steep that no wheel's ray takes it, unless the kart is on a rail. `deep`: a kart so low is reset before its wheels are asked. */
interface Kind { index: number; name: string; spots: Spot[]; under: boolean; wall: boolean; deep: boolean; attempt: number }
/** room: the web takes the first eight obstacles in reach of a kart; whether this one was among them at any try. open: whether it ever looked out of the road. top: the highest it was seen. later: how often it was put off. */
interface Obstacle { index: number; animator: any; press: boolean; room: boolean; open: boolean; top: number; later: number; attempt: number }
type Goal = Kind | Obstacle;
const isObstacle = (goal: Goal | undefined): goal is Obstacle => !!goal && "animator" in goal;
const nameOfGoal = (goal: Goal): string => isObstacle(goal) ? `obstacle ${goal.index}` : `surface ${goal.index}`;

const attribute = (descriptor: any, name: string): string => descriptor?.road?.attributes.find((entry: any) => entry.name === name)?.value ?? "";
const descriptorOf = (t: any): any => t.roadDescriptor ?? t.origin?.roadDescriptor;
const nameOf = (descriptor: any): string => `${attribute(descriptor, "surface")}|${attribute(descriptor, "rail")}`;
const along = (p: Point, v: Point, metres: number): Point => ({ x: p.x + v.x * metres, y: p.y + v.y * metres, z: p.z + v.z * metres });
const single = (p: Point): Point => ({ x: f32(p.x), y: f32(p.y), z: f32(p.z) });
const dot = (a: Point, b: Point): number => a.x * b.x + a.y * b.y + a.z * b.z;
const unit = (v: Point): Point => { const length = Math.sqrt(dot(v, v)); return { x: v.x / length, y: v.y / length, z: v.z / length }; };
const size = ({ a, b, c }: any): number => { const u = along(b, a, -1), v = along(c, a, -1), x = u.y * v.z - u.z * v.y, y = u.z * v.x - u.x * v.z, z = u.x * v.y - u.y * v.x; return Math.sqrt(x * x + y * y + z * z) / 2; };

/** Puts the kart on one kind after the other, on another triangle until the wheels report it, and to every obstacle until it is touched. */
class Rounds {
  /** What SoloRun's driver asks of a tour; he follows the route here. */
  readonly target = undefined; aimAt: Point | undefined;
  readonly kinds: Kind[]; readonly obstacles: Obstacle[]; readonly waiting: Goal[]; readonly failed: string[] = []; private readonly ridden = new Set<string>();
  private now: Goal | undefined; private leave = 0; private onIt = false; private since = 0; private clock = 0; private first = 0;
  /** Which obstacle a triangle of this tick is of, and those the kart touched. */
  private readonly owner = new WeakMap<object, number>(); private readonly touched = new Set<number>(); private readonly bumped = new Set<number>(); pressed = 0;

  constructor(private readonly track: WebTrack, private readonly plan: TrackPlan, private readonly rng: () => number, private readonly vehicle: any, targets?: string[]) {
    const kinds = new Map<string, any[]>(), { world } = track;
    for (const t of [...world.surface.triangles, ...world.movingSurface?.triangles ?? []]) {
      const name = nameOf(descriptorOf(t));
      if (name === "|") continue;
      const list = kinds.get(name); if (list) list.push(t); else kinds.set(name, [t]);
    }
    this.kinds = [...kinds].map(([name, all], index) => {
      const level = all.filter(t => t.normal.y >= STEEP), high = level.filter(t => Math.max(t.a.y, t.b.y, t.c.y) >= DEEP), wall = !level.length, deep = !wall && !high.length, flat = deep ? level : high;
      const triangles = (wall ? all : flat).map(t => [t, size(t)] as const).sort((a, b) => b[1] - a[1]).map(([t]) => t), spots = this.open(triangles, name, wall);
      return { index, name, attempt: -1, wall, deep, under: !wall && !spots.length, spots: spots.length ? spots : triangles.map(t => ({ t, u: 1 / 3, v: 1 / 3 })) };
    });
    this.obstacles = (world.data.obstacleAnimators ?? []).flatMap((animator: any, index: number) => {
      const triangles = animator.updateSnapshot(); return triangles.length ? [{ index, animator, attempt: -1, room: false, open: false, top: -Infinity, later: 0, press: triangles.some((t: any) => t.pressMode) }] : [];
    });
    const goals = [...this.kinds.flatMap(kind => Array<Goal>(VISITS).fill(kind)), ...this.obstacles.flatMap(one => Array<Goal>(ON_OBSTACLE).fill(one))].filter(goal => !targets || targets.includes(nameOfGoal(goal)));
    this.waiting = [0, 1, 2, 3].flatMap(turn => goals.filter((goal, at) => at - goals.indexOf(goal) === turn));
    this.watch();
  }

  get done(): boolean { return !this.waiting.length && !this.now; }
  /** Under a press, and in the first moment of a slide. */
  get still(): boolean {
    if (!this.now) return false;
    return isObstacle(this.now) ? this.now.press && this.now.attempt % ON_OBSTACLE === 1 : this.now.attempt % SPEED.length === 2 && this.clock < this.since + 100;
  }
  /** Obstacles no kart can meet: behind eight others, or under the road or below the height of a reset, at every moment they were looked at. */
  hidden(why: "room" | "open"): number[] { return this.obstacles.filter(one => one.later + one.attempt >= 0 && !(one[why] && (why === "room" || one.top >= DEEP)) && !this.touched.has(one.index)).map(one => one.index); }
  numbers(): object { return { surface: this.kinds.filter(kind => this.ridden.has(kind.name)).map(kind => kind.index), obstacle: [...this.touched].sort((a, b) => a - b) }; }
  forget(): void { if (this.now && !this.onIt) this.waiting.push(this.now); this.now = undefined; this.leave = 0; }

  next(now: number): Placement | undefined {
    this.clock = now;
    if (now < this.leave) return undefined;
    if (this.now && !this.onIt && this.now.attempt + 1 - this.first >= (isObstacle(this.now) ? TRIES_AT_OBSTACLE : TRIES)) { this.failed.push(nameOfGoal(this.now)); this.now = undefined; }
    if (this.onIt) this.now = undefined;
    if (!this.now) { this.now = this.choose(); this.first = (this.now?.attempt ?? 0) + 1; }
    this.onIt = false;
    if (!this.now) return undefined;
    this.now.attempt++; this.since = now;
    if (!isObstacle(this.now)) { this.leave = now + 450; return this.place(this.now); }
    this.leave = now + (this.still ? WAIT : 900);
    return this.beside(this.now);
  }

  /** The next one, an obstacle only if a kart that stood at it now would meet it; one that never has a chance comes last. */
  private choose(): Goal | undefined {
    for (let i = this.waiting.length; i > 0; i--) {
      const goal = this.waiting.shift()!;
      if (!isObstacle(goal) || goal.later >= PUT_OFF || this.reachable(goal)) return goal;
      goal.later++; this.waiting.push(goal);
    }
    return this.waiting.shift();
  }
  private reachable(goal: Obstacle): boolean {
    const { world } = this.track, triangles: any[] = goal.animator.updateSnapshot(), at = triangles[0].a;
    const room = world.data.obstacleAnimators.slice(0, goal.index).filter((other: any) => { const v = along(other.registrationCenter(), at, -1); return dot(v, v) < (4 * other.modelRadius()) ** 2; }).length < PLACES;
    const open = triangles.some(t => { const m = this.point(t, 1 / 3, 1 / 3), road = world.rayQuery(single({ ...m, y: m.y + 3 }), { x: 0, y: -3, z: 0 }, false); return !road || road.obstacleSource || road.point.y < Math.max(t.a.y, t.b.y, t.c.y); });
    goal.room ||= room; goal.open ||= open; goal.top = Math.max(goal.top, ...triangles.flatMap(t => [t.a.y, t.b.y, t.c.y]));
    return room && open;
  }

  /** Where the obstacle is at this moment. */
  private beside(goal: Obstacle): Placement {
    const { animator, attempt } = goal, { rng, track: { world } } = this, triangles: any[] = animator.updateSnapshot(), turn = attempt % ON_OBSTACLE, t = triangles[Math.floor(rng() * triangles.length)];
    const middle = { x: (t.a.x + t.b.x + t.c.x) / 3, y: (t.a.y + t.b.y + t.c.y) / 3, z: (t.a.z + t.b.z + t.c.z) / 3 }, near = this.plan.nearest(middle), way = near.forward;
    const flat = unit(Math.hypot(way.x, way.z) > 0.1 ? { x: way.x, y: 0, z: way.z } : { x: 0, y: 0, z: 1 }), aside = rng() < 0.5 ? 1 : -1;
    // Along the road, across it, or not from anywhere.
    const forward = turn === 2 ? { x: flat.z * aside, y: 0, z: -flat.x * aside } : flat, metres = [5, 0, 3.5, 0][turn]!, speed = [25, 0, 15, 0][turn]!;
    const from = along(middle, forward, -metres), top = Math.max(...triangles.flatMap(one => [one.a.y, one.b.y, one.c.y]));
    if (turn === 3) from.y = top + 0.4;
    else {
      const road = world.rayQuery(single({ x: from.x, y: middle.y + 1, z: from.z }), { x: 0, y: turn === 1 ? -40 : -4, z: 0 }, false);
      from.y = road && !road.obstacleSource ? road.point.y + 0.05 : middle.y - 0.5;
    }
    this.reachable(goal);
    return { section: near.section, position: single(from), forward: single(forward), up: { x: 0, y: 1, z: 0 }, lap: 1, completed: 0, velocity: single({ x: forward.x * speed, y: 0, z: forward.z * speed }) };
  }

  private point(t: any, u: number, v: number): Point { return along(along(t.a, along(t.b, t.a, -1), u), along(t.c, t.a, -1), v); }
  /** Points on which nothing else lies: the middle of the largest triangle, then all over the others. */
  private open(triangles: any[], name: string, walls: boolean): Spot[] {
    const { world } = this.track, found: Spot[] = [];
    const look = (t: any, u: number, v: number): void => {
      const at = this.point(t, u, v), hit = world.rayQuery(single(along(at, t.normal, 0.6)), single({ x: -t.normal.x, y: -t.normal.y, z: -t.normal.z }), walls);
      if (hit && nameOf(hit.roadDescriptor) === name) found.push({ t, u, v });
    };
    look(triangles[0], 1 / 3, 1 / 3);
    for (let i = 0; i < SPOTS * 4 && found.length < SPOTS; i++) {
      const u = this.rng(), v = this.rng(); look(triangles[Math.floor(this.rng() * triangles.length)], u + v > 1 ? 1 - u : u, u + v > 1 ? 1 - v : v);
    }
    if (!found.length) for (const t of triangles) for (let i = 0; i < STEPS; i++) for (let j = 0; i + j < STEPS; j++) look(t, (i + 1 / 3) / STEPS, (j + 1 / 3) / STEPS);
    return found;
  }

  /** In the road's own plane, which may be steep. Every other time the first wheel, whose road counts, comes to the spot instead of the kart's middle. */
  private place({ spots, attempt }: Kind): Placement {
    const { t, u, v } = spots[attempt ? Math.floor(this.rng() * spots.length) : 0]!, at = this.point(t, u, v), up: Point = t.normal, near = this.plan.nearest(at), way = near.forward;
    let forward = along(way, up, -dot(way, up));
    if (dot(forward, forward) < 1e-3) forward = along({ x: 0, y: 1, z: 0 }, up, -up.y);
    forward = unit(forward);
    const turn = attempt % SPEED.length, { rawHalfWidth, rawHalfLength } = this.vehicle.collisionShape, reach = this.vehicle.tuning.wheelPosition;
    // Forward and up and the driver's left, body.right, make the kart's frame.
    const left = { x: up.y * forward.z - up.z * forward.y, y: up.z * forward.x - up.x * forward.z, z: up.x * forward.y - up.y * forward.x };
    const spot = turn % 4 < 2 ? at : along(along(at, left, -WHEEL[0] * rawHalfWidth * reach), forward, -WHEEL[1] * rawHalfLength * reach);
    const slide = ASIDE[turn]!, drift: Point = t.surfaceVelocity ?? { x: 0, y: 0, z: 0 };
    return { section: near.section, position: single(along(spot, up, 0.15)), forward: single(forward), up: single(up), lap: 1, completed: 0, velocity: single(along(along(drift, forward, SPEED[turn]!), left, slide)) };
  }

  private readonly met = new Set<string>();
  /** A strong jump has thrown the kart away before the tick is over, so every road the wheels name in between counts too. */
  private watch(): void {
    const { wheels } = this.vehicle, { met } = this;
    let road = wheels.roadDescriptor;
    Object.defineProperty(wheels, "roadDescriptor", { get: () => road, set: value => { road = value; if (value) met.add(nameOf(value)); }, configurable: true, enumerable: true });
    const { world } = this.track, { owner, bumped } = this;
    for (const { animator, index } of this.obstacles) {
      const snapshot = animator.updateSnapshot.bind(animator);
      animator.updateSnapshot = () => { const triangles = snapshot(); for (const t of triangles) owner.set(t, index); return triangles; };
    }
    if (!this.obstacles.length) return;
    const boxes = world.queryObstacleObb.bind(world), rays = world.rayQuery.bind(world);
    world.queryObstacleObb = (box: unknown) => {
      const found = boxes(box);
      if (found.length) for (const t of world.obstacleSurface.triangles) if (world.triangleObbQuery(t, box)) bumped.add(owner.get(t)!);
      return found;
    };
    world.rayQuery = (from: unknown, move: unknown, walls: boolean) => {
      const hit = rays(from, move, walls), surface = world.obstacleSurface;
      if (hit && hit === surface?.hit) bumped.add(owner.get(surface.bestTriangle)!);
      return hit;
    };
  }

  check(now: number): void {
    this.clock = now;
    const { bumped, vehicle } = this, squeezed = vehicle.state.visualScale.y !== 1 && bumped.size > 0;
    if (squeezed) this.pressed++;
    for (const index of bumped) this.touched.add(index);
    // Somebody who waits under a press waits for the press itself.
    if (isObstacle(this.now) && bumped.has(this.now.index) && !this.onIt && (!this.still || squeezed)) { this.onIt = true; this.leave = now + (squeezed ? 2500 : 700); }
    bumped.clear();
    this.met.delete("|");
    for (const name of this.met) this.ridden.add(name);
    // Others are ridden on the way; this one's effect is waited for, which may last for seconds.
    if (this.now && !isObstacle(this.now) && this.met.has(this.now.name) && !this.onIt) { this.onIt = true; this.leave = now + 1300; }
    this.met.clear();
  }
}

class SurfaceRun extends SoloRun {
  private rounds!: Rounds;

  // As on the way through the gates the kart may be taken out of a reset's third phase: where one reset follows the other it would never be free.
  constructor(track: WebTrack, job: Job, karts: string) { super(track, { ...job, gates: true }, karts); }

  protected override race(): void {
    const { job, host } = this, life = host.session.lifecycle;
    this.now = 20000 + (job.seed % 5) * 1000;
    this.script.push(`H ${job.slot ?? 0} ${job.booster ? 1 : 0} ${job.speed ?? 7}`);
    this.restart();
    // The other modes press forward around GO; here it is held from long before.
    this["startPress"] = [-6900, -3000, -1000, -500][job.seed % 4]!;
    this.step(FRAME);
    this.rounds = new Rounds(this.track, new TrackPlan(this.track, this.rng, 0, 0), this.rng, this.vehicle, job.targets);
    this.wanted.surface = this.rounds.kinds.filter(kind => !kind.under && !kind.wall && !kind.deep).map(kind => kind.index);
    this.tour = this.rounds as any;
    for (let tick = 1; tick < job.ticks && !this.rounds.done && life.phase < 3; tick++) this.step(FRAME);
  }

  override coverage(): unknown {
    const { kinds, waiting, obstacles } = this.rounds, crowded = this.rounds.hidden("room"), buried = this.rounds.hidden("open");
    this.wanted.obstacle = obstacles.map(one => one.index).filter(index => !crowded.includes(index) && !buried.includes(index));
    return { ...super.coverage() as object, surfaces: kinds.map(kind => kind.name), under: kinds.filter(kind => kind.under).map(kind => kind.name), walls: kinds.filter(kind => kind.wall).map(kind => kind.name),
      deep: kinds.filter(kind => kind.deep).map(kind => kind.name), left: waiting.map(nameOfGoal), pressed: this.rounds.pressed, crowded, buried };
  }
}

const [site, karts, jobsPath, outFolder, seconds = "1e9"] = process.argv.slice(2);
if (!outFolder) { console.error("usage: node trace-surfaces.mjs <site folder> <karts folder> <jobs.json> <out folder> [seconds]"); process.exit(2); }
const jobs: Job[] = JSON.parse(readFileSync(jobsPath!, "utf8"));
mkdirSync(outFolder, { recursive: true });
const library = await openLibrary(site!);
let failed = 0;
for (const job of jobs) {
  const begun = performance.now();
  if (job !== jobs[0] && begun > Number(seconds) * 1000) break;
  try {
    const track = await openWebTrack(library, job.track, "time-attack", true, job.lentCamera), loaded = performance.now();
    const run = new SurfaceRun(track, job, karts!); run.play();
    const file = path.join(outFolder, job.name);
    writeFileSync(`${file}.names.txt`, run.trace.names.join("\n") + "\n");
    writeFileSync(`${file}.script`, run.script.join("\n") + "\n");
    writeFileSync(`${file}.js.bin`, run.trace.bytes());
    console.log(`RESULT ${JSON.stringify({ name: job.name, mode: job.mode, track: job.track, ticks: run.trace.rows.length, values: run.trace.names.length, loadMs: Math.round(loaded - begun), runMs: Math.round(performance.now() - loaded), coverage: run.coverage() })}`);
    track.map.renderScene?.dispose(); track.map.skydome?.dispose(); track.map.environment?.dispose?.();
  } catch (error) {
    failed++;
    console.log(`FAILED ${JSON.stringify({ name: job.name, mode: job.mode, track: job.track, error: String((error as Error)?.stack ?? error).slice(0, 1500) })}`);
  }
}
process.exit(failed ? 1 : 0);
