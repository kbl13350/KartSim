// What the game's own kart effects need to know about a kart, worked out from one row of a replay.
// The game asks its physics for these; a replay has no physics, only the recorded row and the track under the kart.
// Nothing here draws: kart-extras.js hands the results to the game's effect classes.
import { S } from '../race/race-format.mjs';

/** A wall hit harder than this throws the crash sparks (the game's track-collision.ts: strongLateralCollision). */
export const CRASH_IMPACT = 10;
/** A kart standing on its wheels (the game's initial-state.ts); also the baseline the skid marks compare with. */
export const RESTING_WHEEL_COMPRESSION = 0.5;

const vector = () => ({ x: 0, y: 0, z: 0 });
const set = (target, x, y, z) => { target.x = x; target.y = y; target.z = z; return target; };

/**
 * The slice of the game's vehicle that its presentation code reads (driving/presentation-view.ts
 * updateDriftVisualView), kept per kart and refilled from each row.
 */
export function vehicleContext() {
  return {
    body: { position: vector(), right: vector(), up: vector(), forward: vector(), linearVelocity: vector() },
    wheels: { roadDescriptor: undefined, compression: [0, 0, 0, 0], obstacleRayHit: false },
    runtime: { contactWorking: false, cachedDisplaySpeedKmh: 0, localForwardSpeed: 0, motionMode: 0, fullPhysicsBypass: false },
    state: { drifting: false, visualScale: { x: 1, y: 1, z: 1 } },
    driftVisualScratch: vector(),
    driftVisualView: { active: false, contact: false, speedKmh: 0, forwardSpeed: 0, motionMode: 0, roadSurface: undefined,
      rearWheelCompression: [0, 0], wheelCompressionBaseline: RESTING_WHEEL_COMPRESSION, obstacleWheelHit: false,
      fullPhysicsBypass: false, position: vector(), right: vector(), forward: vector(), up: vector(),
      presentationRight: vector(), presentationForward: vector(), presentationUp: vector() },
  };
}

/**
 * Refill a kart's context from a replay row.
 * `ground` is what a short ray down from the kart met (the track's rayQuery), or nothing when the kart is in the air:
 * a replay does not record wheel contact, and the game finds the ground of a kart it only has a pose for the same way.
 * A race recorded from the simulation carries the wheels' real compression. A KSV recording has none (zeros), so a
 * kart on the ground gets the resting value: its drift then leaves marks, as it did when it was driven.
 */
export function fillVehicleContext(context, row, ground) {
  const { body, wheels, runtime, state } = context;
  set(body.position, row[S.x], row[S.y], row[S.z]);
  set(body.right, row[S.rightX], row[S.rightY], row[S.rightZ]);
  set(body.up, row[S.upX], row[S.upY], row[S.upZ]);
  set(body.forward, row[S.forwardX], row[S.forwardY], row[S.forwardZ]);
  set(body.linearVelocity, row[S.vx], row[S.vy], row[S.vz]);
  const grounded = !!ground;
  const recorded = row[S.wheel0] !== 0 || row[S.wheel1] !== 0 || row[S.wheel2] !== 0 || row[S.wheel3] !== 0;
  for (let wheel = 0; wheel < 4; wheel++)
    wheels.compression[wheel] = recorded ? row[S.wheel0 + wheel] : grounded ? RESTING_WHEEL_COMPRESSION : 0;
  wheels.roadDescriptor = ground?.roadDescriptor;
  runtime.contactWorking = grounded;
  runtime.cachedDisplaySpeedKmh = row[S.kmh];
  runtime.localForwardSpeed = row[S.forwardSpeed];
  state.drifting = !!row[S.drifting];
  set(state.visualScale, row[S.scaleX] || 1, row[S.scaleY] || 1, row[S.scaleZ] || 1);
  return context;
}

/**
 * The one-shot events of a kart, from the counters a replay keeps for them.
 * The game raises its shock wave when the wheels touch down and its crash sparks on a hard wall hit; the replay
 * counts landings and hits, and records how hard the hit was.
 */
export class KartEvents {
  landing; collision;
  /** Forget the counters: the next row only sets them (after a seek nothing has "just happened"). */
  reset() { this.landing = undefined; this.collision = undefined; }
  /** {landed, crashed} for this row; each event is reported once. */
  read(row) {
    const landing = row[S.landingSequence], collision = row[S.collisionSequence];
    const landed = this.landing !== undefined && landing !== this.landing;
    const crashed = this.collision !== undefined && collision !== this.collision && row[S.collisionStrength] > CRASH_IMPACT;
    this.landing = landing; this.collision = collision;
    return { landed, crashed };
  }
}

/**
 * Follows one kart along the track's route sections by its positions, the way the game's route pass does for a
 * driven kart, and turns the surface labels it crosses into the camera's shake and wave (the game's
 * route-surface-listener.ts): entering a "shakeN,M" or "waveA,B,C,D" stretch starts the effect, leaving it ends it.
 * `world` is the game's track (resetRouteState, associateRoute, updateRoute, currentRouteSurface); `family` strips the
 * direction from a tag (world/route-tag.ts routeTagFamily).
 */
export class RouteFollower {
  key = {}; previous = vector(); surface = ''; started = false;
  constructor(world, shake, wave, family) {
    this.world = world; this.shake = shake; this.wave = wave; this.family = family;
  }
  /** Start (or start again after a jump in time or a change of kart) from this position. */
  reset(position) {
    this.shake.leave(true); this.wave.leave();
    this.started = false; this.surface = '';
    try {
      this.world.resetRouteState(this.key, position);
      this.world.associateRoute(this.key, position);
      this.surface = this.world.currentRouteSurface(this.key) ?? '';
      this.started = true;
    } catch { return this.surface; }
    // Already inside such a stretch: the effect is on, as if the kart had driven into it.
    if (this.surface.startsWith('shake')) this.shake.enter();
    if (this.surface.startsWith('wave')) this.wave.enter();
    set(this.previous, position.x, position.y, position.z);
    return this.surface;
  }
  /** Move to this position; returns the surface label of the section the kart is in now. */
  update(position) {
    if (!this.started) return this.reset(position);
    try {
      this.world.updateRoute(this.key, this.previous, position, tag => this.tag(tag));
      this.surface = this.world.currentRouteSurface(this.key) ?? '';
    } catch { return this.reset(position); }  // a recorded jump the route cannot follow: find the kart again
    set(this.previous, position.x, position.y, position.z);
    return this.surface;
  }
  tag(tag) {
    const effect = this.family(tag), entering = tag.includes(':in:');
    if (effect.startsWith('shake')) { if (entering) this.shake.enter(); else if (tag.includes(':out:')) this.shake.leave(true); }
    if (effect.startsWith('wave')) { if (entering) this.wave.enter(); else if (tag.includes(':out:')) this.wave.leave(); }
  }
}
