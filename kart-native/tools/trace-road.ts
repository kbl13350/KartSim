// trace-track.ts, mode "road": what stands still on a track. A ray goes to every triangle of the static road, the route is crossed
// at every gate, forward and back, sampled and searched for from beside it, and a reset looks for its place at every section.
// The scene's clock runs meanwhile, as in mode "world".
import { clearResetPose } from "@head/world/reset-clearance.ts";
import { routeSurfaceKind } from "@head/world/route-tag.ts";
import { Digest, f32, hex, hex3, kartParts, mixDescriptor, putDigest, type Point, type WebTrack } from "./web-race";
import { BOXES, RAYS, WorldRun } from "./trace-world";
import type { Job } from "./trace-track";

const KIND: Record<string, number> = { rail: 1, "rail-rain": 2, unclosed: 3, warpnext: 4 };
/** Places beside the checkpoint, which stand in walls far more often than a real one does. */
const ASIDE = [2, -2, 4, -4, 6, -6, 9, -9], AHEAD = f32(0.10000000149011612);

export class RoadRun extends WorldRun {
  private readonly gates: { section: number; edge: any }[]; private readonly places: number[];
  /** Stand for the kart: the route knows it by its object, the reset by its size. */
  private readonly owner = {}; private readonly kart: any;
  private readonly still: [string, Digest][]; private turn = 0;
  private readonly crossed = { forward: new Set<number>(), back: new Set<number>() }; private moved = 0; private found = 0;

  constructor(track: WebTrack, job: Job, karts: string) {
    super(track, job);
    const { sections } = track.world;
    this.gates = sections.flatMap((section: any, index: number) => section.outgoing.map((edge: any) => ({ section: index, edge })));
    this.places = sections.flatMap((section: any, index: number) => section.frames.length ? [index] : []);
    this.kart = { collisionShape: kartParts(karts, job.kart ?? 1587, 7).collisionShape };
    this.still = this.digests();
  }

  protected override get ticks(): number { return Math.max(300, Math.ceil(this.track.world.surface.triangles.length / RAYS), this.gates.length, this.places.length); }

  /** Everything the physics has of the course and of the static road, in one number each. */
  private digests(): [string, Digest][] {
    const { world } = this.track, { data } = world, sections = new Digest(), course = new Digest(), road = new Digest();
    const edges = (list: any[]) => {
      sections.mix(list.length);
      for (const { gate, section } of list) {
        for (const triangle of gate.triangles) for (const point of triangle.slice(0, 3)) sections.point(point);
        sections.point(gate.normal); sections.mix(gate.final ? 1 : 0); sections.mix(section);
      }
    };
    for (const section of world.sections) {
      sections.mix(section.length); sections.text(section.surface); sections.mix(KIND[routeSurfaceKind(section.surface)] ?? 0); sections.mix(section.frames.length);
      for (const frame of section.frames) { sections.point(frame.position); sections.point(frame.forward); sections.point(frame.up); }
      edges(section.outgoing); edges(section.incoming);
    }
    for (const value of [data.firstSection, data.lastSection, data.lapTarget]) course.mix(value);
    for (const point of [data.start.position, data.start.forward, data.start.up]) course.point(point);
    course.mix(data.railCaptureDistance ?? NaN);
    const rail = (config: any) => { for (const name of ["minVelocity", "maxVelocity", "accelFactor", "resistFactor", "gravityFactor"]) course.mix(config[name]); };
    course.mix(data.railConfig?.records.length ?? -1);
    for (const record of data.railConfig?.records ?? []) { course.text(record.id ?? ""); rail(record); }
    if (data.railConfig) rail(data.railConfig.defaultConfig);
    for (const t of world.surface.triangles) { for (const point of [t.a, t.b, t.c, t.normal, t.auxiliaryDirection]) road.point(point); mixDescriptor(road, t.roadDescriptor); }
    return [["sections", sections], ["course", course], ["road", road]];
  }

  protected override aim(tick: number): void {
    const { rng } = this, { triangles } = this.track.world.surface;
    this.rays = Array.from({ length: RAYS }, (_, i) => {
      const t = triangles[(tick * RAYS + i) % triangles.length];
      return { ...this.against(t, 0.2, 2), walls: Math.abs(t.normal.y) < 0.65 || rng() < 0.5 };
    });
    this.boxes = Array.from({ length: BOXES }, () => this.box(this.middle(triangles[Math.floor(rng() * triangles.length)])));
  }

  protected override query(now: number): void {
    super.query(now);
    const { rng, script, trace, owner } = this, { world } = this.track, sections: any[] = world.sections, turn = this.turn++;
    script.push("d");
    for (const [name, digest] of this.still) putDigest(trace, `still.${name}`, digest);

    const number = turn % this.gates.length, gate = this.gates[number]!, corners: Point[] = gate.edge.gate.triangles.flatMap((triangle: Point[]) => triangle.slice(0, 3)), n = gate.edge.gate.normal;
    const middle = (axis: "x" | "y" | "z") => corners.reduce((sum, point) => sum + point[axis], 0) / corners.length;
    const at = { x: middle("x") + (rng() - 0.5) * 0.6, y: middle("y") + (rng() - 0.5) * 0.6, z: middle("z") + (rng() - 0.5) * 0.6 };
    const beside = (metres: number): Point => ({ x: f32(at.x + n.x * metres), y: f32(at.y + n.y * metres), z: f32(at.z + n.z * metres) });
    const before = beside(-0.2 - rng() * 2), behind = beside(0.2 + rng() * 2), lap = rng() < 0.4 ? world.data.lapTarget : 1;
    for (const [way, section, from, to] of [["forward", gate.section, before, behind], ["back", gate.edge.section, behind, before]] as const) {
      const completedDistance = f32(rng() * 5000);
      script.push(`g ${section} ${lap} ${hex(completedDistance)} ${hex3(from)} ${hex3(to)}`);
      world.routeStates.set(owner, { section, lap, localDistance: 0, completedDistance, distance: completedDistance, resetAux68: 0, resetAux74: 0, resetAux80: 0, resetAux8C: 0 });
      const state = world.updateRoute(owner, from, to);
      if (state.section !== section) this.crossed[way].add(number);
      for (const name of ["section", "lap", "localDistance", "completedDistance", "distance"]) trace.put(`route.${way}.${name}`, state[name]);
    }

    const near = this.route[Math.floor(rng() * this.route.length)]!, place = { x: f32(near.position.x + (rng() - 0.5) * 16), y: f32(near.position.y + rng() * 3), z: f32(near.position.z + (rng() - 0.5) * 16) };
    script.push(`a ${hex3(place)}`);
    const found = world.associateRoute(owner, place), state = world.getRouteState(owner);
    if (found) this.found++;
    trace.put("route.associated", found);
    for (const name of ["section", "localDistance", "distance"]) trace.put(`route.associated.${name}`, state[name]);

    const index = this.places[turn % this.places.length]!, section = sections[index], localDistance = f32(rng() * section.length), lookahead = f32(rng() * 80), choice = Math.floor(rng() * 3);
    script.push(`s ${index} ${hex(localDistance)} ${hex(lookahead)} ${choice}`);
    world.routeStates.set(owner, { ...state, section: index, localDistance });
    const digest = new Digest();
    let sampled = -1;
    try {
      const sample = world.sampleRoute(owner, lookahead, choice);
      sampled = Number(sample.sampled);
      if (sample.sampled) for (const point of [sample.point, sample.direction, sample.up]) digest.point(point);
    } catch { /* the route ends here */ }
    trace.put("route.sampled", sampled); putDigest(trace, "route.sampleHash", digest);

    const first = section.frames[0], { up, forward } = first;
    const right = { x: up.y * forward.z - up.z * forward.y, y: up.z * forward.x - up.x * forward.z, z: up.x * forward.y - up.y * forward.x };
    [0, ASIDE[Math.floor(rng() * ASIDE.length)]!].forEach((aside, i) => {
      const along = (axis: "x" | "y" | "z") => f32(f32(first.position[axis] + f32(forward[axis] * AHEAD)) + f32(right[axis] * aside));
      const pose = { position: { x: along("x"), y: along("y"), z: along("z") }, forward: { ...forward }, up: { ...up }, surface: section.surface };
      script.push(`c ${index} ${aside}`);
      const clear = clearResetPose(world, this.kart, section, pose), digest = new Digest();
      if (clear !== pose) this.moved++;
      for (const point of [clear.position, clear.forward, clear.up]) digest.point(point);
      putDigest(trace, `reset[${i}].hash`, digest);
    });
  }

  override coverage(): unknown {
    const count = this.gates.length, missing = (seen: Set<number>) => this.gates.flatMap((_, index) => seen.has(index) ? [] : [index]);
    return { ...super.coverage() as object, triangles: this.track.world.surface.triangles.length, gates: count, notForward: missing(this.crossed.forward), notBack: missing(this.crossed.back),
      places: this.places.length, moved: this.moved, associated: this.found };
  }
}
