// Where the drivers of trace-track.ts and trace-multi.ts go on a track of the newest web client: its route as points, and
// a place before every moving road, event, warp, trap and gate. The web itself has nothing of this.
import { routeGateCrossing } from "@head/world/gates.ts";
import { f32, routeFrames, type Point, type RoutePoint, type WebTrack } from "./web-race";

const headVehicle: any = await import("@head/generated/vehicle.js");

export interface Placement { section: number; position: Point; forward: Point; up: Point; velocity: Point; lap: number; completed: number }
export type TargetKind = "event" | "warp" | "trap" | "moving" | "gate" | "section" | "fall" | "finish";
export interface Target { kind: TargetKind; index: number; /** The triangles of a moving road, whether it is animated, and whether it is only a wall. */ parts?: any[]; moves?: boolean; wall?: boolean; /** Behind a gate. */ section?: number;
  /** The route's gate, from this section, and whether a warp begins behind it. */ edge?: any; from?: number; warps?: boolean;
  /** Where a moving road looks out from under the static one, or, `under`, points of one that never does. */ spots?: Point[]; under?: boolean }

const minus = (a: Point, b: Point): Point => ({ x: a.x - b.x, y: a.y - b.y, z: a.z - b.z });
const long = (v: Point): number => Math.hypot(v.x, v.y, v.z);
const single = (p: Point): Point => ({ x: f32(p.x), y: f32(p.y), z: f32(p.z) });
const drifts = (t: any): boolean => t.surfaceVelocity.x !== 0 || t.surfaceVelocity.y !== 0 || t.surfaceVelocity.z !== 0;
const LEVEL: Point = { x: 0, y: 1, z: 0 };

/** Whether the web's own code gave up a race, which it does with a message. Any other exception is a mistake, here or there, and no run may end with it. */
export const refusal = (error: unknown): boolean => (error as Error)?.constructor === Error;

const tries = (target: Target): number => target.kind === "gate" ? 10 : 8;

/** Makes the places for one track. */
export class TrackPlan {
  readonly route: RoutePoint[]; readonly targets: Target[] = [];
  /** Moving roads that lie under the static one everywhere: a wheel comes to them only when the kart is put in between. */
  readonly covered: number[] = [];
  private readonly lengthBefore: number[];

  constructor(private readonly track: WebTrack, private readonly rng: () => number, sectionTour: number, bodies: number, gates = false) {
    const { world } = track, sections = world.sections as any[];
    // No race comes to a section that leads nowhere, and the web's rails fail there.
    this.route = routeFrames(sections).filter(point => sections[point.section].outgoing.length);
    // The distance to each section along the first way out, as a race that came there would have it.
    this.lengthBefore = sections.map(() => 0);
    const met = new Set<number>();
    for (let at = world.data.firstSection, sum = 0; at !== undefined && !met.has(at); at = sections[at].outgoing[0]?.section) { met.add(at); this.lengthBefore[at] = sum; sum = f32(sum + sections[at].length); }
    (world.data.eventRuntimes ?? []).forEach((_: unknown, index: number) => this.targets.push({ kind: "event", index }));
    sections.forEach((section, index) => { if (headVehicle.Eg(section.surface) === "warpnext" && section.incoming.length) this.targets.push({ kind: "warp", index, section: index }); });
    (track.trapField?.entries ?? []).forEach((_: unknown, index: number) => this.targets.push({ kind: "trap", index }));
    const nodes = new Map<unknown, any[]>();
    for (const t of world.movingSurface?.triangles ?? []) { const node = t.origin.mesh.node, list = nodes.get(node); if (list) list.push(t); else nodes.set(node, [t]); }
    // Of many roads those with room to stand on, the largest first.
    const area = (list: any[]): number => list.reduce((sum, t) => sum + this.size(t) * (t.normal.y >= 0.7 ? 1 : 0.001), 0);
    [...nodes.values()].map((parts, index): Target & { size: number } => { const wall = !parts.some(t => t.normal.y >= 0.7); return { kind: "moving", index, parts, size: area(parts), wall, moves: !wall && this.animated(parts[0].origin.mesh.node) }; })
      .filter(road => {
        if (road.moves || road.wall || road.parts!.some(t => this.open(t))) return true;
        road.spots = this.spots(road.parts!, point => this.open(undefined, point) && road.parts!.includes(world.movingSurface.bestTriangle));
        if (road.spots.length) return true;
        this.covered.push(road.index);
        road.spots = this.spots(road.parts!, () => true); road.under = true;
        return bodies === Infinity;
      })
      .sort((a, b) => b.size - a.size).slice(0, bodies).forEach(({ size, ...road }) => this.targets.push(road));
    for (let i = 0; i < sectionTour; i++) this.targets.push({ kind: "section", index: this.route[Math.floor((i + this.rng()) * this.route.length / sectionTour)]!.section });
    this.targets.push({ kind: "fall", index: 0 });
    if (gates) {
      const list = sections.flatMap((section, from) => section.outgoing.filter((edge: any) => section.frames.length && sections[edge.section].frames.length).map((edge: any): Target => ({ kind: "gate", index: 0, from, edge, warps: headVehicle.Eg(sections[edge.section].surface) === "warpnext" })));
      list.forEach((gate, index) => { gate.index = index; });
      // The race ends behind the last lap's gate.
      const ends = ({ edge }: Target): number => Number(world.data.lapTarget === 1 && (edge.gate.final || edge.section === world.data.firstSection));
      this.targets.push(...list.sort((a, b) => ends(a) - ends(b)));
    }
  }

  /** Whether a ray from just above ends on this triangle, or at this place on any moving road. */
  private open(t: any, at: Point = this.centre(t)): boolean {
    const { world } = this.track;
    return (!t || t.normal.y >= 0.7) && world.rayQuery(single({ ...at, y: at.y + 0.5 }), { x: 0, y: -1, z: 0 }, false) === world.movingSurface.hit && (!t || world.movingSurface.bestTriangle === t);
  }
  /** Points all over a road's level triangles, those that pass. */
  private spots(parts: any[], pass: (point: Point) => boolean): Point[] {
    const steps = 12, found: Point[] = [];
    for (const { a, b, c } of parts.filter(t => t.normal.y >= 0.7)) for (let i = 0; i < steps; i++) for (let j = 0; i + j < steps; j++) {
      const u = (i + 1 / 3) / steps, v = (j + 1 / 3) / steps, w = 1 - u - v, point = { x: a.x * u + b.x * v + c.x * w, y: a.y * u + b.y * v + c.y * w, z: a.z * u + b.z * v + c.z * w };
      if (pass(point)) found.push(point);
    }
    return found;
  }
  private centre(t: any): Point { return { x: (t.a.x + t.b.x + t.c.x) / 3, y: (t.a.y + t.b.y + t.c.y) / 3, z: (t.a.z + t.b.z + t.c.z) / 3 }; }

  private animated(node: unknown): boolean {
    const { store } = this.track.map.renderScene;
    for (let at = store.indexBySource.get(node) ?? -1; at >= 0; at = store.parent[at]) if (store.animatedTransform[at]) return true;
    return false;
  }

  trap(index: number): Point { return (this.track.traps.field ?? this.track.trapField).entries[index].position; }

  private size(t: any): number {
    const u = minus(t.b, t.a), v = minus(t.c, t.a);
    return long({ x: u.y * v.z - u.z * v.y, y: u.z * v.x - u.x * v.z, z: u.x * v.y - u.y * v.x }) / 2;
  }

  nearest(p: Point): RoutePoint {
    let best = this.route[0]!, distance = Infinity;
    for (const point of this.route) { const far = long(minus(point.position, p)); if (far < distance) { distance = far; best = point; } }
    return best;
  }

  /** So many metres before this point along the route, across the sections before it. */
  private back(from: RoutePoint, metres: number): RoutePoint {
    const sections = this.track.world.sections as any[];
    let { section, index } = from, point = from.position, left = metres;
    for (let step = 0; step < 4000 && left > 0; step++) {
      if (index > 0) index--;
      else { const before = sections[section].incoming[0]?.section; if (before === undefined || !sections[before].frames.length) break; section = before; index = sections[before].frames.length - 1; }
      const next = sections[section].frames[index].position; left -= long(minus(next, point)); point = next;
    }
    return { section, index, ...sections[section].frames[index] };
  }

  private ground(p: Point, height = 4): Point {
    const hit = this.track.world.rayQuery({ x: f32(p.x), y: f32(p.y + height), z: f32(p.z) }, { x: 0, y: -40, z: 0 }, false);
    return hit ? { x: f32(p.x), y: f32(hit.point.y + 0.05), z: f32(p.z) } : single(p);
  }

  private place(section: number, position: Point, towards: Point, speed: number, drift: Point = { x: 0, y: 0, z: 0 }, up: Point = LEVEL): Placement {
    const flat = { x: towards.x, y: 0, z: towards.z }, length = long(flat) || 1;
    const forward = single(length === 1 && !flat.x && !flat.z ? { x: 0, y: 0, z: 1 } : { x: flat.x / length, y: 0, z: flat.z / length });
    return { section, position: single(position), forward, up: single(up), lap: 1, completed: this.lengthBefore[section]!,
      velocity: single({ x: forward.x * speed + drift.x, y: drift.y, z: forward.z * speed + drift.z }) };
  }

  /** The place for a try at a target; later tries stand nearer. Undefined: it cannot be reached at all. */
  before(target: Target, attempt: number): Placement | undefined {
    const { world } = this.track, away = [16, 7, 0, 3, 0.5][attempt % 5]!, speed = [26, 18, 9, 30, 4][attempt % 5]!;
    if (target.kind === "event") {
      const event = world.data.eventRuntimes[target.index], t = event.animator.triangles[Math.floor(this.rng() * event.animator.triangles.length)];
      const at = attempt % 5 < 2 || !t ? event.animator.center : { x: (t.a.x + t.b.x + t.c.x) / 3, y: (t.a.y + t.b.y + t.c.y) / 3, z: (t.a.z + t.b.z + t.c.z) / 3 };
      const near = this.nearest(at), way = near.forward;
      const from = { x: at.x - way.x * away, y: at.y - (away > 3 ? way.y * away : 0), z: at.z - way.z * away };
      return this.place(near.section, away > 3 ? this.ground(from) : from, away > 0 ? minus(at, from) : way, speed);
    }
    if (target.kind === "trap") {
      const at = this.trap(target.index), near = this.nearest(at), way = near.forward;
      const from = { x: at.x - way.x * away, y: at.y, z: at.z - way.z * away };
      return this.place(near.section, this.ground(from, 1), away > 0 ? minus(at, from) : way, speed);
    }
    if (target.kind === "warp") {
      const section = target.section!, before = world.sections[section].incoming[attempt % world.sections[section].incoming.length].section;
      const gate = world.sections[before].outgoing.find((edge: any) => edge.section === section)?.gate, first = world.sections[section].frames[0];
      const centre = gate ? gate.triangles.flat().reduce((sum: Point, p: Point) => ({ x: sum.x + p.x / 6, y: sum.y + p.y / 6, z: sum.z + p.z / 6 }), { x: 0, y: 0, z: 0 }) : first.position;
      const last = world.sections[before].frames.at(-1) ?? first, way = attempt < 2 ? last.forward : first.forward;
      const metres = [12, 25, 5, 2, 8][attempt % 5]!, from = { x: centre.x - way.x * metres, y: Math.max(last.position.y, centre.y - 3) - way.y * metres, z: centre.z - way.z * metres };
      return this.place(before, attempt % 2 ? { ...from, y: centre.y } : this.ground(from), way, 28);
    }
    if (target.kind === "moving") {
      const flat = target.parts!.filter(t => t.normal.y >= 0.7), open = flat.filter(t => this.open(t));
      // A road that tips over may have no flat side in this tick.
      const list = target.wall || !flat.length ? target.parts! : open.length ? open : flat;
      const t = attempt % 2 ? list[Math.floor(this.rng() * list.length)] : list.reduce((best, one) => this.size(one) > this.size(best) ? one : best, list[0]);
      const at = target.spots ? { ...target.spots[Math.floor(this.rng() * target.spots.length)]! } : this.centre(t), near = this.nearest(at);
      if (target.wall) {
        // Into it, from one side and from the other, on the ground if there is some.
        const side = attempt % 4 < 2 ? 1 : -1, metres = [5, 3, 5, 2][attempt % 4]!, from = { x: at.x + side * t.normal.x * metres, y: at.y, z: at.z + side * t.normal.z * metres };
        const ground = this.ground(from, 1);
        return this.place(near.section, at.y - ground.y < 6 ? ground : from, minus(at, from), 25);
      }
      // Under the static road the wheels' rays have to begin between the two.
      at.y += target.under ? -0.1 * (1 + attempt % 8 + this.rng()) : 0.15;
      return this.place(near.section, at, near.forward, attempt % 3 === 2 ? 15 : 0, t.surfaceVelocity);
    }
    if (target.kind === "gate") {
      const { gate } = target.edge, n: Point = gate.normal, corners: Point[] = gate.triangles.flatMap((triangle: Point[]) => triangle.slice(0, 3));
      const middle = (axis: "x" | "y" | "z") => corners.reduce((sum, point) => sum + point[axis], 0) / corners.length, centre = { x: middle("x"), y: middle("y"), z: middle("z") };
      // A gate may be far wider than the road, which is where the frames before and behind it are. A few stand behind a wall: past that a kart comes from less than a tick away, or over it.
      const { sections } = this.track.world, top: Point = { ...centre, y: 0.1 * centre.y + 0.9 * Math.max(...corners.map(point => point.y)) }, last: Point = sections[target.from!].frames.at(-1).position, first: Point = sections[target.edge.section].frames[0].position;
      const [metres, over, high] = ([[6, centre], [6, last], [3, centre], [2, last], [6, first], [0.3, last, true], [0.3, centre], [3, last, true], [12, last], [3, top, true]] as [number, Point, boolean?][])[attempt % 10]!;
      // Along the gate's normal, which need not be that of its triangles (pirate_I04).
      const [a, b, c] = corners as [Point, Point, Point], u = minus(b, a), v = minus(c, a), plane = { x: u.y * v.z - u.z * v.y, y: u.z * v.x - u.x * v.z, z: u.x * v.y - u.y * v.x }, dot = (p: Point): number => p.x * plane.x + p.y * plane.y + p.z * plane.z;
      const back = metres + dot(minus(over, a)) / dot(n), from = { x: over.x - n.x * back, y: over.y - n.y * back, z: over.z - n.z * back };
      const way = { x: n.x * metres * 2, y: n.y * metres * 2, z: n.z * metres * 2 }, passes = (p: Point) => routeGateCrossing(gate, single(p), single({ x: p.x + way.x, y: p.y + way.y, z: p.z + way.z })) > 0;
      // On the road, unless the gate hangs in the air.
      const low = this.ground(from), position = !high && passes(low) ? low : from;
      return { ...this.place(target.from!, position, n, 0), velocity: single({ x: n.x * 28, y: n.y * 28, z: n.z * 28 }) };
    }
    if (target.kind === "fall") {
      const point = this.route[Math.floor(this.rng() * this.route.length)]!;
      return this.place(point.section, { x: point.position.x + 400, y: -4, z: point.position.z }, point.forward, 5);
    }
    const section = target.kind === "finish" ? world.data.lastSection : target.index, sections = world.sections as any[];
    const frames = sections[section].frames as any[];
    if (!frames.length) return undefined;
    const point = target.kind === "finish" ? this.back({ section, index: frames.length - 1, ...frames.at(-1) }, 12) : { section, index: 0, ...frames[0] };
    const placement = this.place(point.section, this.ground(point.position, 1.5), point.forward, 22);
    if (target.kind === "finish") placement.lap = world.data.lapTarget;
    return placement;
  }
}

/** What a tour asks of the race it runs in. */
export interface TourRace {
  events(): readonly [hits: number, last: number]; traps(): readonly [hits: number, last: number];
  teleports(): number; resets(): number; finished(): boolean;
  /** The route's section under the kart. */
  section(): number;
  /** The triangle of a moving road under the wheels in this tick. */
  rides(): any;
  /** The triangle of a moving road the kart's box stood in. */
  touches(): any;
}

/** Brings one kart to every target, one after the other, each with several tries. */
export class Tour {
  target: Target | undefined; attempt = 0; aimAt: Point | undefined;
  /** `carried`: the moving roads that moved under the wheels. */
  readonly reached = new Map<TargetKind | "carried", Set<number>>(); readonly failed: string[] = [];
  private from = 0; private reachedAt: number | undefined; private since = 0; private leave = 0;
  private before = { events: 0, traps: 0, teleports: 0, resets: 0 };

  constructor(private readonly track: WebTrack, private readonly plan: TrackPlan, readonly waiting: Target[], private readonly race: TourRace) {}

  get done(): boolean { return !this.waiting.length && !this.target; }
  /** The race starts over: what was tried stays tried. */
  forget(): void { if (this.target && this.reachedAt === undefined) this.waiting.push(this.target); this.target = this.aimAt = this.reachedAt = undefined; this.leave = 0; }
  /** Stands on a moving road and lets it carry him. */
  get still(): boolean { return this.target?.kind === "moving" && !this.target.wall && this.attempt % 3 !== 2; }

  /** In a tick in which the kart is free to be moved. */
  next(now: number): Placement | undefined {
    if (now < this.leave) return undefined;
    // A road that rests is worth a wait of some seconds.
    if (this.target?.moves && this.reachedAt === undefined && this.from + 5000 > now && !this.target.parts!.some(drifts)) return undefined;
    this.from = now;
    if (this.target) {
      if (this.reachedAt === undefined && ++this.attempt < tries(this.target)) return this.go(this.target, now);
      if (this.reachedAt === undefined) this.failed.push(`${this.target.kind} ${this.target.index}`);
      this.target = this.aimAt = undefined;
    }
    const target = this.waiting.shift();
    if (!target) return undefined;
    this.attempt = 0;
    return this.go(target, now);
  }

  private go(target: Target, now: number): Placement | undefined {
    const placement = this.plan.before(target, this.attempt), { race } = this;
    this.target = target; this.reachedAt = undefined; this.since = now; this.aimAt = undefined;
    this.leave = now + (target.kind === "section" ? 1200 : target.kind === "warp" ? 2600 : target.kind === "moving" ? 700 : target.kind === "gate" ? 900 : 1500);
    if (!placement) { this.attempt = tries(target); return undefined; }
    this.before = { events: race.events()[0], traps: race.traps()[0], teleports: race.teleports(), resets: race.resets() };
    // Towards an event or a trap the driver keeps his eyes on it.
    if (target.kind === "event") this.aimAt = { ...this.track.world.data.eventRuntimes[target.index].animator.center };
    if (target.kind === "trap") this.aimAt = { ...this.plan.trap(target.index) };
    return placement;
  }

  /** After every tick. */
  check(now: number): void {
    const { target, race, before } = this;
    if (!target || this.reachedAt !== undefined) return;
    const [hits, last] = race.events(), [traps, lastTrap] = race.traps(), ride = race.rides();
    const done = target.kind === "event" ? hits > before.events && last === target.index
      : target.kind === "trap" ? traps > before.traps && lastTrap === target.index
      : target.kind === "warp" ? race.teleports() > before.teleports
      : target.wall ? !!race.touches() && target.parts!.some(part => part.origin === race.touches().origin)
      : target.kind === "moving" ? !!ride && target.parts!.some(part => part.origin === ride.origin) && (!target.moves || drifts(ride) || this.attempt > 5)
      // Some warps are over in the tick in which they begin, and some sections too short to end a tick in.
      : target.kind === "gate" ? race.section() === target.edge.section || race.finished() || !!target.warps && race.teleports() > before.teleports || this.through(target, race.section())
      : target.kind === "fall" ? race.resets() > before.resets
      : target.kind === "finish" ? race.finished() : now - this.since > 300;
    if (!done) return;
    this.reachedAt = now;
    for (const kind of target.kind === "moving" && !target.wall && drifts(ride) ? ["moving", "carried"] as const : [target.kind])
      this.reached.set(kind, (this.reached.get(kind) ?? new Set()).add(target.index));
    // Stay for what follows: the ride on a road, the bubble, the way out of a warp.
    this.leave = now + (target.kind === "moving" ? 900 : target.kind === "trap" ? 5200 : target.kind === "warp" ? 2500 : target.kind === "event" ? 1200 : target.kind === "fall" ? 4500 : target.kind === "gate" ? 100 : 900);
  }

  /** Whether the kart is already behind the section after a gate, to which only that gate leads. */
  private through({ edge, from }: Target, section: number): boolean {
    const { sections } = this.track.world;
    return sections[from!].outgoing.length === 1 && section !== from && sections[edge.section].outgoing.some((next: any) => next.section === section);
  }

  /** The numbers of the reached places by their kind. */
  numbers(): Record<string, number[]> { return Object.fromEntries([...this.reached].map(([kind, set]) => [kind, [...set].sort((a, b) => a - b)])); }
}
