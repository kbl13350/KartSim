// Headless race environment built only from upstream KartSim modules:
// original road extraction, original triangle/OBB test, original route graph,
// original key accumulator and command routing (see timeattack/driving-input-bridge.ts).
// Input is six digital keys per tick, exactly what a keyboard player has.
import { readFileSync } from "node:fs";
import * as formats from "./src/generated/formats.js";
import * as driving from "./src/generated/driving.js";
import { extractTrackRoute, itemGameOnly } from "./src/resources/track-model-admission.ts";
import { admitMovingObstacle } from "./src/resources/moving-obstacle.ts";
import { buildObstacleManager, type ObstacleManager } from "./obstacle-scene";
import { START_OBSTACLE_PHASE_MS } from "./src/timeattack/lifecycle.ts";
import { createTrackWorld } from "./src/world/create-track-world.ts";
import { installWorldOverrides } from "./src/world/install.ts";
import { StaticTrackSurface } from "./src/world/static-track-surface.ts";
import { NormalRaceCoordinator } from "./src/vehicle/normal-race-coordinator.ts";
import { DrivingInputAccumulator, DrivingAction } from "./src/input/driving-input.ts";
import { bundledVehicleSpecCatalog } from "./src/physics/bundled";
import { vehiclePhysicsParameters } from "./src/driving/physics-parameters";
import { defaultCnSpeedType, speedBaseline } from "./src/physics/speed-baseline";
import { speedLevelStartForces } from "./src/physics/body-param";
import { routeSurfaceKind } from "./src/world/route-tag.ts";
import { kartProfile, type KartProfile } from "./kart-profile";
import { applyKartBuild } from "./kart-build";
import { shortestBranchForks } from "./route-shortcuts";
import type { RailRegistry } from "./rail-config";
import { admitStationaryRoads, type StationaryRoadAdmission } from "./stationary-roads";
import { placeAtStart, snapStartToGround } from "./src/timeattack/start-grid";
import { raceStartPosition } from "./src/vehicle/race-start-slots";
import { sampleRoute } from "./src/world/route.ts";
import { applyVirtualWalls } from "./virtual-walls.mjs";
import { isMovableRoad, movingRoadIssue } from "./src/resources/track-road-descriptor";

const F: any = formats, D: any = driving;

/**
 * How the dual booster (双喷: a second, stronger stage of a burning booster) gets armed.
 *  "auto"    the player's 自动双重加速 setting, which the game has on by default: the kart arms it by itself.
 *            Training runs like this.
 *  "keys"    the rule of the game's AI 榜, which turns that setting off for every AI run
 *            (client/src/app/race-configuration.ts): only a tap on the booster key while the booster burns arms it.
 *            For replaying a 指法 file the way the AI 榜 drives it.
 *  "assist"  the AI 榜's rule, and the environment taps the booster key itself on the first tick a tap arms the
 *            dual booster. The kart drives as it does with "auto", and the taps are key events like the driver's
 *            own (KartEnv.lastTap): a recorder writes them into the 指法 file, which then drives the same on the AI 榜.
 */
export type DualBoost = "auto" | "keys" | "assist";
const BOOST_TAP = [{ action: DrivingAction.UseItemOrBooster, down: true }, { action: DrivingAction.UseItemOrBooster, down: false }] as const;
/** The same tap while the driver holds the key: let go and press again, so the key ends up held as the driver has it. */
const BOOST_RETAP = [{ action: DrivingAction.UseItemOrBooster, down: false }, { action: DrivingAction.UseItemOrBooster, down: true }] as const;

// The release applies the SpeedType delta in race assembly (`h6`), after the catalog
// builds the car on the CN standard row. The catalog keeps that step out on purpose,
// so the headless environment has to apply the same delta or every other tier drives
// with the standard numbers.
const SPEED_TYPE_FIELDS = [
  "mass", "airFriction", "dragFactor", "forwardAccel", "backwardAccel", "gripBrake", "slipBrake",
  "maxSteerDeg", "steerConstraint", "frontGripFactor", "rearGripFactor", "driftTrigFactor",
  "driftTrigTime", "driftSlipFactor", "driftEscapeForce", "cornerDrawFactor", "driftMaxGauge",
  "transAccelFactor", "boostAccelFactor", "steerLeanFactor", "normalBoosterTime", "teamBoosterTime",
] as const;

/** The `h6` speed delta: the requested tier's fields minus the CN standard row. */
export function speedTypeSpec<T extends Record<string, any>>(spec: T, version: string, speed: number): T {
  const fields: any = speedBaseline(version as any, speed);
  const result: Record<string, any> = { ...spec };
  for (const name of SPEED_TYPE_FIELDS) {
    if (name === "driftMaxGauge" && fields.driftMaxGauge === 1) {
      result[name] = 1;
      continue;
    }
    if ((name === "normalBoosterTime" || name === "teamBoosterTime") && fields[name] === 2_000_000) {
      result[name] = 2_000_000;
      continue;
    }
    const delta = fields[name] - (defaultCnSpeedType as any)[name];
    if (delta !== 0) result[name] = Math.fround(result[name] + delta);
  }
  return result as T;
}

// One physics tick at this game's top speed cannot lose this much route
// distance.  A bigger one-tick drop is the route graph reading a gate it was
// already past (overlapping sections on tracks such as mine_R01), not reversing.
const ROUTE_REWIND_M = 20;

/** True when a one-tick route loss is too large to be driving, and the kart moved forwards. */
export function isGlitchedRouteRewind(beforeDistance: number, afterDistance: number,
  moved: number, along: number): boolean {
  const lost = beforeDistance - afterDistance;
  return lost > ROUTE_REWIND_M && lost > moved + 5 && along > 0;
}

function shortcutBarrierTriangles(road: any): any[] {
  const sample = road.collisionTriangles.find((triangle: any) =>
    Math.abs(triangle.normal.y) > 0.65) ?? road.collisionTriangles[0];
  const point = (p: any) => ({ x: Number(p.x), y: Number(p.y), z: Number(p.z) });
  const barriers: any[] = [];
  for (const fork of shortestBranchForks(road.sections, road.firstSection)) {
    for (const edge of road.sections[fork.section].outgoing) {
      if (edge.section === fork.preferred) continue;
      const gate = edge.gate, normal = gate.normal;
      const length = Math.hypot(normal.x, normal.y, normal.z) || 1;
      const unit = { x: normal.x / length, y: normal.y / length, z: normal.z / length };
      for (const direction of [-1, 1]) {
        const offset = direction * 0.8;
        for (const triangle of gate.triangles ?? []) {
          if (!Array.isArray(triangle) || triangle.length < 3) continue;
          barriers.push({
            a: { ...point(triangle[0]), x: point(triangle[0]).x + unit.x * offset,
              y: point(triangle[0]).y + unit.y * offset, z: point(triangle[0]).z + unit.z * offset },
            b: { ...point(triangle[1]), x: point(triangle[1]).x + unit.x * offset,
              y: point(triangle[1]).y + unit.y * offset, z: point(triangle[1]).z + unit.z * offset },
            c: { ...point(triangle[2]), x: point(triangle[2]).x + unit.x * offset,
              y: point(triangle[2]).y + unit.y * offset, z: point(triangle[2]).z + unit.z * offset },
            normal: { x: unit.x * direction, y: unit.y * direction, z: unit.z * direction },
            roadDescriptor: sample?.roadDescriptor,
            auxiliaryDirection: { x: 0, y: 1, z: 0 },
          });
        }
      }
    }
  }
  return barriers;
}

/**
 * How many moving obstacles of a track the page runs in time attack. The harness simulates them through
 * obstacle-scene.ts, so this is only the reporting number used by track-survey; it no longer blocks a track.
 * pirate_R01 (see CLEAR_OBSTACLE_TRACKS) only counts obstacles close enough to the route: its five are scenery
 * 56-93 m away and never leave their mount, so they are not part of the drivable hazard set.
 */
export function pageMovingObstacles(parsed: any, trackId: string | undefined, sections?: readonly any[]): number {
  const scenery = trackId !== undefined && CLEAR_OBSTACLE_TRACKS.has(trackId) ? sections : undefined;
  let count = 0;
  for (const object of parsed.root?.trackObjects ?? []) {
    if (object.kind !== "ToMovableObject" || itemGameOnly(object)) continue;
    const admitted = admitMovingObstacle(object);
    // An admitted animator without triangles is decoration: the collision surface has nothing to test.
    if (admitted.status !== "admit" || admitted.collisionTriangleCount === 0) continue;
    if (scenery?.length) {
      // Model space is y-up: world x/z are (x, -y) of the node position (moving-obstacle.ts transformObstaclePoint).
      const position = object.object.position as number[];
      const x = position[0]!, z = -position[1]!;
      let nearest = Infinity;
      for (const section of scenery) for (const frame of section.frames) {
        const distance = Math.hypot(frame.position.x - x, frame.position.z - z);
        if (distance < nearest) nearest = distance;
      }
      if (nearest > OBSTACLE_CLEARANCE) continue;
    }
    count++;
  }
  return count;
}

/** Far enough that a kart on the route cannot touch it: half the widest road plus the object's own size and margin. */
const OBSTACLE_CLEARANCE = 40;

/**
 * Tracks whose animated obstacles are verified scenery, so track-survey counts only the ones near the route.
 * Only pirate_R01: measured 2026-11-23, its five obstacles sit 56-93 m from the route and never leave their mount
 * (two are fixed on a wall at normal.y≈0.03). Obstacle physics now loads the rest; this set is not an admission
 * exemption any more.
 */
const CLEAR_OBSTACLE_TRACKS = new Set(["pirate_R01"]);

/**
 * Runtime issues that still block. The page runs a ToMovableObject whose type is missing or `dummy` as GoItemDummy:
 * it only attaches the nested scene, and its item and collision callbacks are no-ops
 * (vehicle/track-object-admission.ts, `movable-dummy-visual-admitted`). The harness renders nothing for it and
 * registers no collision either, so those objects are not blockers; every other issue stands.
 */
export function blockingRuntimeIssues(parsed: any, issues: readonly string[]): string[] {
  const visualOnly = new Set<string>();
  for (const object of parsed.root?.trackObjects ?? []) {
    if (object.kind !== "ToMovableObject") continue;
    const raw = object.property?.children
      .find((child: any) => child.name === "object")
      ?.attributes.find((attribute: any) => attribute.name === "type")?.value;
    const terminator = raw?.indexOf("\0") ?? -1;
    const type = raw === undefined ? undefined : raw.slice(0, terminator < 0 ? raw.length : terminator);
    if (type !== undefined && type !== "" && type !== "dummy") continue;
    visualOnly.add(object.name || `#${object.instanceOrdinal}`);
  }
  if (!visualOnly.size) return [...issues];
  return issues.filter(issue => {
    // Only the visual-only types may drop out: an `event` object that happens to share a name must still block.
    const text = /^ToMovableObject (.+?) 的 object type=(<missing>|<empty>|dummy)(?:\s|$)/.exec(issue);
    return !(text !== null && visualOnly.has(text[1]!));
  });
}

/** exceed: the kart's instant-acceleration gauge (the client's GaugeState action; Space in the user's real-game setup). */
export interface Keys { up?: boolean; down?: boolean; left?: boolean; right?: boolean; drift?: boolean; boost?: boolean; exceed?: boolean; upPulse?: boolean; boostPulse?: boolean; exceedPulse?: boolean }
export interface Obs {
  t: number; x: number; y: number; z: number; fx: number; fz: number; kmh: number;
  lap: number; section: number; gauge: number; nitro: number; boosting: boolean; drifting: boolean;
  exceedGauge: number; exceeding: boolean; transformed: boolean;
  wall: boolean; done: "" | "finished" | "fell" | "stuck"; raceMs: number;
}

const KEY_ORDER: [keyof Keys, number][] = [
  ["up", DrivingAction.Forward], ["down", DrivingAction.Reverse],
  ["left", DrivingAction.SteerLeft], ["right", DrivingAction.SteerRight],
  ["drift", DrivingAction.Drift], ["boost", DrivingAction.UseItemOrBooster],
  ["exceed", DrivingAction.GaugeState],
];

class TrackWorld {}
installWorldOverrides(TrackWorld);

/**
 * In the client the kart model's animation decides when the kart counts as transformed and feeds that
 * back into physics every frame (timeattack/stage-update.ts: kartView.update -> setAnimationSlot);
 * a transformed kart boosts with TransAccelFactor instead of BoostAccelFactor. Headless there is no
 * model, so this replays the same state machine (generated/library.js, the kart animation's update)
 * with each kart's own clips from the game resources. Missing clips stay missing, as on older models.
 * The lengths matter: after a dual booster the kart stays transformed (state 6) until that clip is over.
 * `python live.py selftest <map>` checks the resource-derived values and the race tick for tick.
 */
const NEXT_STATE: Record<number, number> = { 1: 2, 6: 2, 3: 0, 4: 5 };
class KartAnimation {
  state = 0;
  private enteredAt = 0;
  private override = 0;
  constructor(private readonly clips: Record<number, number>) {}

  private enter(state: number, time: number, duration: number): void {
    if (!(state in this.clips)) return;
    this.state = state; this.enteredAt = time; this.override = duration > 0 ? duration : 0;
  }

  update(time: number, charging: boolean, transformTime: number, dualMode: number, physicsState: number): number {
    if (dualMode === 1 || dualMode === 2) {
      if (charging && this.state === 2) this.enter(4, time, transformTime);
    } else if (physicsState !== 10 && (this.state === 4 || this.state === 5)) this.enter(6, time, 0);
    if (charging && (this.state === 0 || this.state === 3)) this.enter(1, time, transformTime);
    else if (!charging && (this.state === 1 || this.state === 2)) this.enter(3, time, 0);
    if (this.enteredAt === 0) this.enteredAt = time;
    const next = NEXT_STATE[this.state];
    if (this.state in this.clips && next !== undefined && time - this.enteredAt >= (this.override > 0 ? this.override : this.clips[this.state]!))
      this.enter(next, time, 0);
    return this.state;
  }

  enterDualUse(): number {
    if (this.state < 4) this.enter(4, 0, 1);
    return this.state;
  }
}

/** Surface labels the page itself classifies as cosmetics or no-ops (src/world/route-tag.ts). */
const PASSIVE_SURFACES = new Set(["empty", "noop", "rain", "snow", "lensflare", "flash", "shake", "wave", "zoom"]);
/** Route surfaces whose native consumer is wired by this harness (rail config/capture and vehicle modes). */
const HANDLED_SURFACES = new Set([...PASSIVE_SURFACES, "rail", "rail-rain"]);

/** Only warps, license points and unfinished labels still need a consumer this harness lacks. */
export function unsupportedRouteSurfaces(sections: readonly { surface?: string }[],
  allowed: ReadonlySet<string> = new Set()): string[] {
  return [...new Set(sections.map(({ surface }) => surface ? routeSurfaceKind(surface) : undefined)
    .filter((kind): kind is string => !!kind && !HANDLED_SURFACES.has(kind) && !allowed.has(kind)))];
}

export function hasUnsupportedRouteSurface(sections: readonly { surface?: string }[],
  allowed: ReadonlySet<string> = new Set()): boolean {
  return unsupportedRouteSurfaces(sections, allowed).length > 0;
}

export class KartEnv {
  readonly world: any;
  readonly road: any;
  readonly trackId: string;
  readonly laps: number;
  readonly tickMs: number;
  readonly preStartTicks: number;
  booster = false; speedGrade = 7; speedVersion = "国服";
  readonly stationaryRoads: boolean;
  readonly allowNativeMovingRoads: boolean;
  readonly stationaryRoadAdmission: StationaryRoadAdmission[];
  readonly allowedRouteSurfaces: ReadonlySet<string>;
  readonly obstacleObjects: readonly any[];
  readonly obstacles?: ObstacleManager;
  private readonly vehicleArgs: [unknown, unknown];
  readonly profile: KartProfile;
  v: any; coord: any; acc!: DrivingInputAccumulator;
  now = 0; startAt = 0; held: Keys = {}; done: Obs["done"] = ""; raceMs = 0;
  /** Lifetime count of forced resets (fall rescue, rail reset, stall rescue). */
  rescues = 0;
  /** Who arms the dual booster; see DualBoost. */
  readonly dualBoost: DualBoost;
  readonly kartItemId: number;
  /** "assist": the key events the environment put in front of the driver's own in the last step(), if any. */
  lastTap?: readonly { action: number; down: boolean }[];
  /** "assist": how many times the environment has tapped the booster key since the race started. */
  taps = 0;
  private lowSpeedResetStartedAt = 0;
  lapTimes: number[] = []; private lastLap = 0; private lastLapAt = 0;
  private readonly visual: { autoChargeLowSpeed: number; driftGaugeReset: boolean; wheelPosition: number;
    transformTime: number; isTransformAutoCharge: boolean };
  private animation!: KartAnimation; private lastPhysicsState = 0;

  /** kartItemId selects an identity from the game's item table. Its localized parameters, model bounds,
   *  engine grade and animations are exported by kart-profiles.ts. engineGrade is a diagnostic override.
   *  kartBuild is the kart's garage build (改装) as a kart-build.ts code; absent or empty is the stock kart. */
  constructor(options: { track: string; trackId?: string; param: string; laps: number; tickMs?: number; speedGrade?: number;
    engineGrade?: number; kartItemId?: number; kartBuild?: string; shortcutWalls?: boolean; booster?: boolean;
    version?: string; stationaryRoads?: boolean; allowNativeMovingRoads?: boolean;
    allowRouteSurfaces?: readonly string[]; railConfig?: RailRegistry;
    virtualWalls?: string; share?: KartEnv; dualBoost?: DualBoost }) {
    this.laps = options.laps;
    this.dualBoost = options.dualBoost ?? options.share?.dualBoost ?? "auto";
    this.kartItemId = options.kartItemId ?? options.share?.kartItemId ?? 0;
    this.trackId = options.trackId ?? "";
    // A race on a shared track runs at that track's tick length unless it names its own (16 ms, or the 8 ms of an 8 ms 指法).
    this.tickMs = options.tickMs ?? options.share?.tickMs ?? 16;
    this.booster = options.booster ?? false;
    this.speedGrade = options.speedGrade ?? 7;
    this.speedVersion = options.version ?? "国服";
    this.stationaryRoads = options.stationaryRoads ?? options.share?.stationaryRoads ?? true;
    this.allowNativeMovingRoads = options.allowNativeMovingRoads ?? options.share?.allowNativeMovingRoads ?? false;
    this.allowedRouteSurfaces = new Set(options.allowRouteSurfaces ?? options.share?.allowedRouteSurfaces);
    if (options.share) {
      if (this.stationaryRoads !== options.share.stationaryRoads)
        throw new Error("shared environments must use the same stationary-road admission");
      if (this.allowNativeMovingRoads !== options.share.allowNativeMovingRoads)
        throw new Error("shared environments must use the same native moving-road admission");
      if (this.allowedRouteSurfaces.size !== options.share.allowedRouteSurfaces.size
        || [...this.allowedRouteSurfaces].some(kind => !options.share.allowedRouteSurfaces.has(kind)))
        throw new Error("shared environments must use the same route-surface admission");
      this.stationaryRoadAdmission = options.share.stationaryRoadAdmission;
      // Many races can run on one loaded track: the world only keeps per-vehicle route state.
      this.world = options.share.world; this.road = options.share.road; this.vehicleArgs = options.share.vehicleArgs;
      this.visual = options.share.visual;
      this.profile = options.share.profile;
      this.obstacleObjects = options.share.obstacleObjects;
      this.obstacles = buildObstacleManager(this.obstacleObjects);
      this.booster = options.share.booster; this.speedGrade = options.share.speedGrade;
      this.speedVersion = options.share.speedVersion;
      this.preStartTicks = options.share.preStartTicks;
      return;
    }
    const parsed: any = F.y9(new Uint8Array(readFileSync(options.track)));
    const rawRoad: any = extractTrackRoute(parsed, "time-attack", {});
    const admission = this.stationaryRoads ? admitStationaryRoads(rawRoad)
      : { road: rawRoad, admitted: [], rejected: [] };
    const road: any = admission.road;
    this.stationaryRoadAdmission = admission.admitted;
    if (options.virtualWalls) {
      const document = JSON.parse(readFileSync(options.virtualWalls, "utf8"));
      applyVirtualWalls(road, document, { track: this.trackId || document?.track });
    }
    if (options.shortcutWalls) road.collisionTriangles = [...road.collisionTriangles, ...shortcutBarrierTriangles(road)];
    const runtimeIssues = blockingRuntimeIssues(parsed, road.runtimeIssues);
    const unconsumedDeferredRoads = road.deferredRoadTriangles.filter((triangle: any) =>
      !(this.allowNativeMovingRoads && isMovableRoad(triangle.roadDescriptor)
        && !movingRoadIssue(triangle.roadDescriptor, triangle.origin.mesh)));
    const unconsumedRoadIssues = road.roadIssues.filter((issue: any) =>
      !(this.allowNativeMovingRoads && isMovableRoad(issue.descriptor)
        && !movingRoadIssue(issue.descriptor, issue.mesh)));
    if (unconsumedDeferredRoads.length || unconsumedRoadIssues.length || runtimeIssues.length)
      throw new Error(`track needs consumers this harness does not wire: deferred=${unconsumedDeferredRoads.length} roadIssues=${unconsumedRoadIssues.length} runtimeIssues=${runtimeIssues.length}`
        + (admission.rejected.length ? `; ${admission.rejected[0]!.mesh}: ${admission.rejected[0]!.reason}` : ""));
    const unsupported = unsupportedRouteSurfaces(road.sections, this.allowedRouteSurfaces);
    if (unsupported.length)
      throw new Error(`track has special route surfaces (${unsupported.join(", ")}); not wired in this harness`);
    this.obstacleObjects = (parsed.root?.trackObjects ?? [])
      .filter((object: any) => object.kind === "ToMovableObject" && !itemGameOnly(object));
    this.obstacles = buildObstacleManager(this.obstacleObjects);
    this.road = road;
    const group = () => ({ name: "", matrixAutoUpdate: false, matrixWorldNeedsUpdate: false, add() { return undefined; } });
    this.world = createTrackWorld(TrackWorld as any, {
      resourceVersion: "p3553", trackId: "headless", sections: road.sections,
      firstSection: road.firstSection, lastSection: road.lastSection,
      roadIssues: [], deferredRoadTriangles: [], runtimeIssues: [],
      collisionTriangles: road.collisionTriangles, start: road.start, lapTarget: options.laps,
      railConfig: options.railConfig, railCaptureDistance: 4,
    } as any, group(), undefined, undefined, undefined, {
      makeGroup: group, p3553ObbQuery: D.Oo, legacyObbQuery: D.Oo,
      isRailDescriptor: (descriptor: unknown) => !!F.Ri(descriptor),
      movingDescriptorIssue: F.Fl,
      makeStaticSurface: (triangles: any, query: any) => new StaticTrackSurface(triangles, query, {
        p3553ObbQuery: D.Oo, p3553ObbBounds: D.di0, roadDescriptorIssue: F.Vm,
      }),
      makeMovingSurface: () => { throw new Error("moving road not wired"); },
      makeObstacleSurface: () => { throw new Error("obstacle not wired"); },
    } as any);

    const kartItemId = options.kartItemId ?? 0;
    const profile = this.profile = kartProfile(kartItemId);
    const identity = { itemId: kartItemId, systemKey: profile.systemKey };
    const spec = bundledVehicleSpecCatalog().createVehicleParameters(
      identity, this.speedGrade, profile.body, this.speedVersion as any);
    this.visual = { ...profile.visual };
    // The game tunes the catalog spec with the garage build first and applies the speed tier to the result.
    const tuned = applyKartBuild(spec.spec as any, profile.engineGrade, options.kartBuild, this.speedGrade, kartItemId);
    this.vehicleArgs = [
      // The game's speed step also moves the start boost with the level, by the kart file's own start factors.
      vehiclePhysicsParameters(speedLevelStartForces(speedTypeSpec(tuned as any, this.speedVersion, this.speedGrade) as any,
        profile.body, this.speedVersion as any, this.speedGrade) as any,
        this.visual, options.engineGrade ?? profile.engineGrade),
      { ...profile.box },
    ];
  }

  private newVehicle(): any {
    const v: any = new D.AL(this.vehicleArgs[0], this.vehicleArgs[1], this.booster, this.speedGrade === 4);
    // The game's own switch, with the kart exceptions it makes (driving/vehicle-commands.ts). "auto" leaves the
    // vehicle as it is built, which is that switch turned on.
    if (this.dualBoost !== "auto") v.setDualBoostAuto(false, this.kartItemId);
    this.v = v; this.lastTap = undefined;
    return v;
  }

  reset(preStart?: (msToStart: number) => Keys, startSlot?: number): Obs {
    const v: any = this.newVehicle();
    // The page casts down to the road after placing the kart. Even a sub-millimetre difference
    // at the start can eventually change the policy's decisions, so use the same placement owner.
    const stage: any = {
      host: { getPhysics: () => v, getTrack: () => this.world, currentPlayerSlot: 0, session: { ghosts: [] } },
      traceGround: (origin: any, direction: any) => {
        const hit = this.world.rayQuery(origin, direction, false);
        return hit ? { ...hit.point } : undefined;
      },
      snapStartToGround: (point: any) => snapStartToGround(stage, point), seedGhostStart() {},
    };
    if (startSlot === undefined) placeAtStart(stage, { slotOffset: () => 0 });
    else {
      v.resetFromRouteFrame(this.world.getStart());
      v.body.position = raceStartPosition(v.body.position, v.body.right, startSlot, stage.traceGround);
      this.world.resetRouteState(v, v.body.position);
      v.state.trackProgress = this.world.getRouteState(v).distance;
    }
    v.setRaceMotionLocked(true);
    this.coord = new NormalRaceCoordinator("solo", this.world, v, () => {},
      { isSoloMode: () => true, isMultiplayerMode: () => false });
    this.acc = new DrivingInputAccumulator();
    this.held = {}; this.done = ""; this.raceMs = 0; this.lapTimes = []; this.taps = 0;
    this.lowSpeedResetStartedAt = 0;
    this.animation = new KartAnimation(this.profile.clipMs); this.lastPhysicsState = 0;
    this.now = 10_000;
    // The page re-anchors its track scene at START - START_OBSTACLE_PHASE_MS, matching the
    // 464 ms obstacle phase produced by the trainer's established 30-tick warm-up. The kart is
    // locked either way; this only puts moving obstacles in the same pose at GO.
    this.preStartTicks = Math.round(START_OBSTACLE_PHASE_MS / this.tickMs) + 1;
    this.startAt = this.now + this.preStartTicks * this.tickMs;
    this.obstacles?.reset(this.startAt + this.tickMs - START_OBSTACLE_PHASE_MS);
    // Countdown: motion is locked but keys are already live. preStart gets the ms left until START
    // (0 on the START tick itself), so a driver can press forward exactly on START.
    for (let i = 0; i < this.preStartTicks; i++) {
      this.now += this.tickMs;
      if (preStart) this.applyKeys(preStart(this.startAt - this.now));
      // Countdown locks driving controls, while the page still runs wheel/suspension physics.
      // Merely synchronizing the clock loses the settled ground state on some start grids.
      this.runCoordinator();
    }
    v.setRaceMotionLocked(false);
    v.synchronizeClock(this.now);
    this.lastLap = this.world.getRouteState(v).lap; this.lastLapAt = this.startAt;
    return this.obs(false);
  }

  /** Standing start at an arbitrary pose inside a route section: no countdown, no start boost. */
  resetAt(section: number, frame: { position: unknown; forward: unknown; up: unknown }): Obs {
    const v: any = this.newVehicle();
    v.resetFromRouteFrame({ ...this.world.getStart(), ...frame });
    this.world.resetRouteState(v, v.body.position);
    this.world.warpRouteToSection(v, section);
    this.world.routeStates.set(v, { ...this.world.getRouteState(v), lap: 1 });
    v.state.trackProgress = this.world.getRouteState(v).distance;
    v.setRaceMotionLocked(true);
    this.coord = new NormalRaceCoordinator("solo", this.world, v, () => {},
      { isSoloMode: () => true, isMultiplayerMode: () => false });
    this.acc = new DrivingInputAccumulator();
    this.held = {}; this.done = ""; this.raceMs = 0; this.lapTimes = []; this.lowSpeedResetStartedAt = 0; this.taps = 0;
    this.animation = new KartAnimation(this.profile.clipMs); this.lastPhysicsState = 0;
    this.now = 10_000;
    this.obstacles?.reset(this.now + this.tickMs);
    for (let i = 0; i < 5; i++) { this.now += this.tickMs; v.updateLockedIngameClock(this.now); }
    this.startAt = this.now - 60_000;
    v.setRaceMotionLocked(false);
    v.synchronizeClock(this.now);
    this.lastLap = 1; this.lastLapAt = this.now;
    return this.obs(false);
  }

  /** The time-attack low-height reset: re-enter at the current section's first clear frame. */
  resetFromCurrentSection(): void {
    const previous = this.world.getRouteState(this.v);
    const now = this.now, startAt = this.startAt, lastLap = this.lastLap, lastLapAt = this.lastLapAt;
    const lapTimes = this.lapTimes.slice(), section = previous.section, taps = this.taps;
    const frame = this.road.sections[section]?.frames?.[0];
    if (!frame) { this.done = "fell"; return; }
    this.resetAt(section, { position: frame.position, forward: frame.forward, up: frame.up });
    const restored = { ...this.world.getRouteState(this.v), lap: previous.lap,
      completedDistance: previous.completedDistance, distance: previous.distance };
    this.world.routeStates.set(this.v, restored);
    this.v.state.trackProgress = restored.distance;
    this.now = now; this.startAt = startAt; this.lastLap = lastLap; this.lastLapAt = lastLapAt;
    this.lapTimes = lapTimes; this.done = ""; this.offRouteBottomTicks = 0; this.taps = taps;
    this.v.synchronizeClock(this.now);
    this.rescues++;
  }

  /**
   * The time the game gives a key event of this tick, which decides whether a press or release of 前进 is still
   * inside the 起步加速 window (START ± 100 ms; a release there starts the start booster over).
   *
   * A player's key is stamped with the frame it is read in, and so is a key of the offline page's AI driver: this
   * tick's time. The AI 榜 replays a 指法 one tick behind that: tick 0 runs in the first frame after START and is
   * stamped START itself (client/src/timeattack/driving-input-bridge.ts, `nowMs - ai.clock.tickMs`). Its window
   * therefore reaches one tick further into the file: at 16 ms, ticks 0 to 6 instead of 0 to 5.
   */
  private commandTime(): number {
    return this.dualBoost === "auto" || this.now <= this.startAt ? this.now : this.now - this.tickMs;
  }

  private route(effect: any): void {
    const v = this.v, snapshot = this.acc.snapshot();
    switch (effect.kind) {
      case "drift-start": case "drift-stop": case "reverse-down": case "reverse-up":
        v.handleDrivingCommand(effect, snapshot); return;
      case "forward-down": case "forward-up":
        v.handleDrivingCommand(effect, snapshot);
        if (Math.abs(this.commandTime() - this.startAt) <= 100) v.startRaceBooster();
        return;
      case "use-item-or-booster":
        v.handleDrivingCommand(effect, snapshot); return;
      case "instant-acceleration":
        if (!v.runtime.raceMotionLocked) v.handleDrivingCommand(effect, snapshot);
        return;
    }
  }

  step(keys: Keys): Obs {
    this.lastTap = undefined;
    if (this.done) return this.obs(false);
    const v = this.v;
    this.now += this.tickMs;
    if (this.dualBoost === "assist") this.lastTap = this.tapDualBooster(keys);
    this.applyKeys(keys);
    return this.advance();
  }

  /**
   * "assist": tap the booster key when the tap arms the dual booster. Dual-booster state 8 says the booster has
   * burnt long enough, the kart is fast enough and nothing has armed it yet (driving/booster-state.ts). A press of
   * the booster key then arms it and does nothing else: a burning booster cannot be started a second time.
   */
  private tapDualBooster(keys: Keys): typeof BOOST_TAP | typeof BOOST_RETAP | undefined {
    const runtime = this.v.runtime;
    if ((runtime.physicsState !== 3 && runtime.physicsState !== 4) || runtime.dualBoosterState !== 8) return undefined;
    if (keys.boost && !this.held.boost) return undefined;  // the driver presses the key on this very tick
    const tap = this.held.boost ? BOOST_RETAP : BOOST_TAP;
    this.acc.dispatch(tap, effect => this.route(effect));
    this.taps++;
    return tap;
  }

  private applyKeys(keys: Keys): void {
    const events: { action: number; down: boolean }[] = [];
    for (const [name, action] of KEY_ORDER) {
      if (
        (name === "up" && keys.upPulse && this.held.up && keys.up !== false) ||
        (name === "boost" && keys.boostPulse && this.held.boost && !!keys.boost) ||
        (name === "exceed" && keys.exceedPulse && this.held.exceed && !!keys.exceed)
      ) {
        events.push({ action, down: false }, { action, down: true });
        this.held[name] = true;
        continue;
      }
      const want = !!keys[name];
      if (want !== !!this.held[name]) { events.push({ action, down: want }); this.held[name] = want; }
    }
    if (events.length) this.acc.dispatch(events, effect => this.route(effect));
  }

  private advance(): Obs {
    const v = this.v;
    const routeBefore = this.world.getRouteState(v);
    const positionBefore = { x: v.body.position.x, y: v.body.position.y, z: v.body.position.z };
    const rescuesBefore = this.rescues;
    this.runCoordinator();
    v.updateModeInventory();
    const input = v.consumeKartAnimationInput();
    if (input) {
      // world/kart-presentation-view.ts updateAnimation
      const charging = (this.visual.isTransformAutoCharge && input.displaySpeedKmh > this.visual.autoChargeLowSpeed) ||
        (input.physicsState > 2 && input.physicsState < 12);
      v.setAnimationSlot(this.animation.update(this.now, charging, this.visual.transformTime,
        input.dualMode, input.physicsState));
    }
    // vehicle/kart-booster-effects.ts setState: changing into dual-booster use plays the dual transform.
    const physicsState = v.runtime.physicsState;
    if (physicsState !== this.lastPhysicsState) {
      this.lastPhysicsState = physicsState;
      if (physicsState === 10 && v.runtime.dualBoosterMode === 3) v.setAnimationSlot(this.animation.enterDualUse());
    }
    const wall = !!v.runtime.collisionMotionHit;
    const route = this.world.getRouteState(v);
    if (route.lap !== this.lastLap) {
      if (route.lap > this.lastLap && this.lastLap >= 1) {
        this.lapTimes.push(this.now - this.lastLapAt);
        this.lastLapAt = this.now;
      }
      this.lastLap = route.lap;
      if (route.lap > this.laps) { this.done = "finished"; this.raceMs = this.now - this.startAt; }
    }
    if (!this.done && v.body.position.y < -5) this.resetFromCurrentSection();
    // The game consumes reset-surface requests after each physics step. The
    // request is also used by off-course reset planes, not only rail tracks.
    if (!this.done && v.consumeRailResetRequest()) this.resetFromCurrentSection();
    if (!this.done && !Number.isFinite(v.body.position.x)) this.done = "fell";
    if (!this.done && v.consumeAutomaticResetRequest()) this.done = "stuck";
    if (!this.done) {
      const velocity = v.body.linearVelocity;
      const lowSpeedWithThrottle = (this.held.up || this.held.down) &&
        velocity.x * velocity.x + velocity.y * velocity.y + velocity.z * velocity.z <= 1;
      if (!lowSpeedWithThrottle) this.lowSpeedResetStartedAt = 0;
      else if (!this.lowSpeedResetStartedAt) this.lowSpeedResetStartedAt = this.now;
      else if (this.now - this.lowSpeedResetStartedAt > 2000) {
        this.lowSpeedResetStartedAt = 0;
        this.resetFromCurrentSection();
      }
    }
    this.repairBackwardRouteJump(routeBefore, positionBefore, rescuesBefore);
    return this.obs(wall);
  }

  /** Undo a backwards section transition that contradicts the kart's own movement along the road. */
  private repairBackwardRouteJump(before: any, positionBefore: { x: number; y: number; z: number },
    rescuesBefore: number): void {
    if (this.done || this.rescues !== rescuesBefore) return;
    const after = this.world.getRouteState(this.v);
    if (after.lap !== before.lap || before.distance - after.distance <= ROUTE_REWIND_M) return;
    const section = this.world.sections[before.section];
    if (!section) return;
    const sample = sampleRoute(this.world.sections, before, 0, 0);
    if (!sample.sampled) return;
    const dx = this.v.body.position.x - positionBefore.x;
    const dy = this.v.body.position.y - positionBefore.y;
    const dz = this.v.body.position.z - positionBefore.z;
    const moved = Math.hypot(dx, dy, dz);
    const along = dx * sample.direction.x + dy * sample.direction.y + dz * sample.direction.z;
    // A section-length backward jump while the kart moved forwards along the
    // route is the overlapping-gate false positive; real reversing moves the
    // kart backwards along that same direction.
    if (!isGlitchedRouteRewind(before.distance, after.distance, moved, along)) return;
    const localDistance = Math.min(section.length, before.localDistance + along);
    const restored = { ...before, localDistance,
      distance: Math.fround(before.completedDistance + localDistance) };
    this.world.routeStates.set(this.v, restored);
    this.v.state.trackProgress = restored.distance;
  }

  private runCoordinator(): void {
    const step = () => { this.coord.run(this.now, this.acc.snapshot()); };
    if (this.obstacles) this.obstacles.run(this.world, this.now, step);
    else step();
  }

  obs(wall: boolean): Obs {
    const v = this.v, p = v.body.position, f = v.body.forward, route = this.world.getRouteState(v);
    const max = Math.max(v.tuning.driftMaxGauge, 1);
    return {
      t: (this.now - this.startAt) / 1000, x: p.x, y: p.y, z: p.z, fx: f.x, fz: f.z,
      kmh: v.displaySpeedKmh(), lap: route.lap, section: route.section,
      gauge: (v.runtime.committedGauge + (v.runtime.pendingGauge ?? 0)) / max,
      nitro: v.state.nitro ?? 0, boosting: (v.state.boostTime ?? 0) > 0,
      drifting: !!(v.runtime.activeDrift ?? v.state.activeDrift),
      exceedGauge: v.runtime.instantGauge ?? 0, exceeding: !!v.runtime.instantAccelerationActive,
      transformed: [2, 4, 5, 6].includes(v.runtime.animationSlot),
      wall, done: this.done, raceMs: this.raceMs,
    };
  }
}
