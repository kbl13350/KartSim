// trace-track.ts, mode "world": a track's scene for a minute without a kart. Rays and boxes stand where the kart's own
// queries would, in the coordinator of the web's race.
import { Digest, f32, hex, hex3, mixDescriptor, putDigest, random, routeFrames, Trace, traceTrack, type Point, type RoutePoint, type WebTrack } from "./web-race";
import type { Job } from "./trace-track";

const headVehicle: any = await import("@head/generated/vehicle.js");
const { createItemHazardField } = await import("@head/item/item-hazards.ts") as any;

export const RAYS = 24, BOXES = 8;
const PRESS: Record<string, number> = { "hard-stop": 1, directional: 2 };
export interface Ray { from: Point; move: Point; walls: boolean }
export interface Box { center: Point; axes: Point[]; halfExtents: number[] }

export class WorldRun {
  readonly trace = new Trace(); readonly script: string[] = [];
  protected readonly rng: () => number; protected readonly route: RoutePoint[];
  private coordinator: any; private now = 0; private position: Point = { x: 0, y: 0, z: 0 };
  protected rays: Ray[] = []; protected boxes: Box[] = [];
  private field: any; private cursor = 0; private stop = 0;
  private readonly seen = { rays: [0, 0, 0, 0], movingFast: 0, roadBoxes: 0, obstacleBoxes: 0, eventHits: new Set<number>(), eventAgain: 0, effects: 0,
    movingTriangles: new Set<number>(), activeEvents: new Set<number>(), activeObstacles: 0, trapsMoved: 0 };

  constructor(protected readonly track: WebTrack, protected readonly job: Job) {
    this.rng = random(job.seed); this.route = routeFrames(track.world.sections);
  }

  private restart(): void {
    const { track } = this, { world } = track;
    world.resetRender(0, track.camera, 1280, 720);
    if (track.traps) this.field = createItemHazardField(track.traps.source, track.traps.worldMatrix);
    this.script.push(`Z ${hex(0)}`);
    const route = { distance: 0 }, run = this;
    // The track as the coordinator sees it, without the route: there is no kart on it.
    const view: any = { runOuterRoutePass: () => route, getRouteState: () => route, completeRailContactLanding: () => false, completeWarpNextRailLanding: () => false };
    for (const name of ["updateObstacles", "registerObstaclePair", "commitObstacleSnapshot", "updateEvents", "registerEventPairs", "commitEventSnapshot"])
      view[name] = (...given: unknown[]) => world[name](...given);
    const kart = { body: { get position() { return run.position; } }, state: { trackProgress: 0 }, handleRouteSurfaceTag() {},
      update: (now: number) => { run.query(now); return { nowMs: now }; } };
    this.coordinator = new headVehicle.yL(track.map.admission, view, kart, undefined);
  }

  protected get ticks(): number { return this.job.ticks; }

  play(): void {
    const { job, track, ticks } = this, { world } = track;
    // The clock of the browser at the start: also one that passes 2^31 on the way.
    this.now = [1000, 100000, 2147483648 - 20000][job.seed % 3]!;
    const again = Math.floor(ticks * 0.5);
    for (let tick = 0; tick < ticks; tick++) {
      if (tick === 0 || tick === again) this.restart();
      // As a browser on a slow machine: a frame is left out now and then.
      this.now += tick % 97 === 96 ? 48 : 16;
      if (tick % 11 === 0) this.move();
      this.aim(tick);
      this.script.push(`T ${hex(this.now)} ${hex3(this.position)}`,
        ...this.rays.map(ray => `r ${hex3(ray.from)} ${hex3(ray.move)} ${ray.walls ? 1 : 0}`),
        ...this.boxes.map(box => `b ${hex3(box.center)} ${box.axes.map(hex3).join(" ")} ${box.halfExtents.map(hex).join(" ")}`));
      this.trace.put("now", this.now);
      world.updateMovingRoads(this.now);
      this.coordinator.run(this.now, {});
      world.consumeExpiredEventEffects();
      this.script.push(...track.turn(this.now), ".");
      track.render(this.now);
      const before = this.field?.entries.map((entry: any) => entry.position.x + entry.position.z);
      this.field?.update(this.now);
      this.field?.entries.forEach((entry: any, i: number) => { if (entry.position.x + entry.position.z !== before[i]) this.seen.trapsMoved++; });
      // The queries came first in the tick, so their columns stand first too.
      traceTrack(this.trace, track, this.field);
      this.trace.end();
      world.activeEventRuntimes.forEach((event: any) => this.seen.activeEvents.add(world.data.eventRuntimes.indexOf(event)));
      this.seen.activeObstacles = Math.max(this.seen.activeObstacles, world.obstacleSurface?.triangles.length ?? 0);
    }
  }

  /** The "kart" goes round: to every event, every obstacle and along the route. */
  private move(): void {
    const { world } = this.track, events = world.data.eventRuntimes ?? [], obstacles = world.data.obstacleAnimators ?? [];
    const round = this.stop++, step = (count: number, every: number): number => Math.floor(round / every) % count;
    let place: Point | undefined;
    if (round % 3 === 0 && events.length) place = events[step(events.length, 3)].animator.center;
    else if (round % 3 === 1 && obstacles.length) place = obstacles[step(obstacles.length, 3)].registrationCenter();
    place ??= this.route[Math.floor(this.rng() * this.route.length)]!.position;
    this.position = { x: f32(place.x + (this.rng() - 0.5)), y: f32(place.y), z: f32(place.z + (this.rng() - 0.5)) };
  }

  protected middle(t: { a: Point; b: Point; c: Point }): Point {
    const u = 0.2 + this.rng() * 0.3, v = 0.2 + this.rng() * 0.3, w = 1 - u - v;
    return { x: f32(t.a.x * u + t.b.x * v + t.c.x * w), y: f32(t.a.y * u + t.b.y * v + t.c.y * w), z: f32(t.a.z * u + t.b.z * v + t.c.z * w) };
  }

  protected against(t: any, near = 1, more = 3): Ray {
    const p = this.middle(t), n = t.normal, far = near + this.rng() * more;
    return { from: { x: f32(p.x + n.x * far), y: f32(p.y + n.y * far), z: f32(p.z + n.z * far) },
      move: { x: f32(-n.x * far * 2), y: f32(-n.y * far * 2), z: f32(-n.z * far * 2) }, walls: true };
  }

  protected box(center: Point): Box {
    const { rng } = this, turn = rng() * Math.PI * 2, tilt = (rng() - 0.5) * 0.6;
    const right = { x: f32(Math.cos(turn)), y: 0, z: f32(-Math.sin(turn)) };
    const forward = { x: f32(Math.sin(turn) * Math.cos(tilt)), y: f32(Math.sin(tilt)), z: f32(Math.cos(turn) * Math.cos(tilt)) };
    const up = { x: f32(forward.y * right.z - forward.z * right.y), y: f32(forward.z * right.x - forward.x * right.z), z: f32(forward.x * right.y - forward.y * right.x) };
    return { center, axes: [right, up, forward], halfExtents: [f32(0.6 + rng() * 0.6), f32(0.3 + rng() * 0.6), f32(1 + rng())] };
  }

  protected aim(tick: number): void {
    const { rng } = this, { world } = this.track, moving: any[] = world.movingSurface?.triangles ?? [], events: any[] = world.data.eventRuntimes ?? [];
    const obstacles: any[] = world.obstacleSurface?.triangles ?? [], against = (t: any): Ray => this.against(t), box = (center: Point): Box => this.box(center);
    const down = (p: Point, height: number): Ray => ({ from: { x: p.x, y: f32(p.y + height), z: p.z }, move: { x: 0, y: f32(-height * 2.5), z: 0 }, walls: false });
    this.rays = []; this.boxes = [];
    for (let i = 0; i < 16 && moving.length; i++) {
      const t = moving[this.cursor++ % moving.length]!;
      this.rays.push(Math.abs(t.normal.y) >= 0.65 && rng() < 0.75 ? down(this.middle(t), 0.5 + rng() * 2) : against(t));
    }
    for (let i = 0; i < 3 && obstacles.length; i++) this.rays.push(against(obstacles[Math.floor(rng() * obstacles.length)]!));
    if (events.length) this.rays.push(down(events[tick % events.length]!.animator.center, 2));
    while (this.rays.length < RAYS) {
      const p = this.route[Math.floor(rng() * this.route.length)]!.position;
      this.rays.push(rng() < 0.7 ? { ...down(p, 1 + rng() * 3), walls: rng() < 0.3 }
        : { from: { x: p.x, y: f32(p.y + 1), z: p.z }, move: { x: f32((rng() - 0.5) * 60), y: f32((rng() - 0.5) * 4), z: f32((rng() - 0.5) * 60) }, walls: rng() < 0.7 });
    }
    // Only what paired with the kart in the last tick answers, so the boxes stand there.
    const near = world.activeEventRuntimes.flatMap((event: any) => event.animator.triangles) as any[];
    if (tick % 4 === 0) for (let i = 0; i < 3 && near.length; i++) this.boxes.push(box(this.middle(near[Math.floor(rng() * near.length)])));
    for (let i = 0; i < 2 && obstacles.length; i++) this.boxes.push(box(this.middle(obstacles[Math.floor(rng() * obstacles.length)]!)));
    for (let i = 0; i < 2 && moving.length; i++) this.boxes.push(box(this.middle(moving[Math.floor(rng() * moving.length)]!)));
    while (this.boxes.length < BOXES) this.boxes.push(box(rng() < 0.3 ? this.position : this.route[Math.floor(rng() * this.route.length)]!.position));
    this.boxes.length = BOXES; this.rays.length = RAYS;
  }

  protected query(now: number): void {
    const { trace, seen } = this, { world, hits } = this.track, moving = world.movingSurface;
    this.rays.forEach((ray, i) => {
      const hit = world.rayQuery(ray.from, ray.move, ray.walls), digest = new Digest(), name = `ray[${i}]`;
      const source = !hit ? 0 : hit === world.obstacleSurface?.hit ? 3 : hit === moving?.hit ? 2 : 1;
      if (hit) {
        digest.point(hit.point); digest.point(hit.normal); digest.point(hit.auxiliaryDirection); digest.point(hit.surfaceVelocity);
        mixDescriptor(digest, hit.roadDescriptor);
      } else digest.a = digest.b = 0;
      seen.rays[source]!++;
      if (source === 2) {
        seen.movingTriangles.add(moving.triangles.indexOf(moving.bestTriangle));
        if (Math.hypot(hit.surfaceVelocity.x, hit.surfaceVelocity.y, hit.surfaceVelocity.z) > 0) seen.movingFast++;
      }
      trace.put(`${name}.fraction`, hit ? hit.fraction : -1); trace.put(`${name}.source`, source); putDigest(trace, `${name}.hash`, digest);
    });
    this.boxes.forEach((box, i) => {
      const road = new Digest(), obstacle = new Digest(), event = new Digest(), name = `box[${i}]`;
      const roads: any[] = world.queryObb(box), obstacles: any[] = world.queryObstacleObb(box), earlier = hits.events;
      const events: any[] = world.queryEventObb(box, now);
      for (const contact of roads) { road.point(contact.point); road.point(contact.normal); }
      for (const contact of obstacles) { obstacle.point(contact.normal); obstacle.point(contact.motion); obstacle.mix(contact.velFactor); obstacle.mix(PRESS[contact.pressMode] ?? 0); }
      for (const hit of events) { event.mix(hit.scalePercent ?? NaN); event.mix(hit.gravity ?? NaN); event.mix(hit.effect ? 1 : 0); }
      if (hits.events > earlier) { if (seen.eventHits.has(hits.lastEvent)) seen.eventAgain++; seen.eventHits.add(hits.lastEvent); }
      seen.effects += events.filter(hit => hit.effect).length;
      if (roads.length) seen.roadBoxes++; if (obstacles.length) seen.obstacleBoxes++;
      trace.put(`${name}.road`, roads.length); putDigest(trace, `${name}.roadHash`, road);
      trace.put(`${name}.obstacles`, obstacles.length); putDigest(trace, `${name}.obstaclesHash`, obstacle);
      trace.put(`${name}.events`, events.length); putDigest(trace, `${name}.eventsHash`, event);
    });
  }

  coverage(): unknown {
    const { seen } = this, { data } = this.track.world;
    return { moving: data.movingRoadTriangles.length, obstacles: data.obstacleAnimators.length, events: data.eventRuntimes.length, traps: this.field?.entries.length ?? 0,
      rays: seen.rays, movingHit: seen.movingTriangles.size, movingWithVelocity: seen.movingFast, roadBoxes: seen.roadBoxes, obstacleBoxes: seen.obstacleBoxes, obstaclesActive: seen.activeObstacles,
      eventsPaired: [...seen.activeEvents].sort((a, b) => a - b), eventsHit: [...seen.eventHits].sort((a, b) => a - b), eventsAgain: seen.eventAgain, effects: seen.effects, trapsMoved: seen.trapsMoved };
  }
}
