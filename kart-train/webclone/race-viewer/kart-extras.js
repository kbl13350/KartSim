// The effects the game draws for the kart the player drives, for the karts of a replay:
//   every kart   drift marks and smoke, road dust, exhaust, crash sparks, the landing shock wave;
//   watched kart the speed air around it, the boost blur over the picture, and the camera's shake and wave on the
//                stretches of track that have them.
// All of them are the game's own classes, loaded by the game's own loaders (build.mjs exposes them) and fed what
// the game feeds them. A replay has no physics to ask, so extras-state.mjs works the answers out from the row.
import { spectatorVehicleAssetOps as ops, spectatorExhaustActive as exhaustActive } from '@game/generated/vehicle.js';
import { nP as CameraShake, iP as CameraWave, rP as GameRandom } from '@game/generated/world.js';
import { bundledVehicleSpecCatalog } from '@game/physics/bundled.ts';
import { updateDriftVisualView } from '@game/driving/presentation-view.ts';
import { roadDustEffectName } from '@game/vehicle/road-dust-effect.ts';
import { routeTagFamily } from '@game/world/route-tag.ts';
import { S } from '../race/race-format.mjs';
import { KartEvents, RouteFollower, fillVehicleContext, vehicleContext } from './extras-state.mjs';

const rayOrigin = { x: 0, y: 0, z: 0 }, rayDown = { x: 0, y: -2, z: 0 };
// A step of the replay clock longer than this is a seek, not playback (4× speed on a slow frame stays below it):
// marks and smoke do not stretch from where the kart was to where it is now.
const JUMP_MS = 500;

/** The physics numbers of a kart the effect loaders ask for; a kart the table does not know gets the common ones. */
function bodyOf(kartId) {
  try {
    const spec = bundledVehicleSpecCatalog().lookup(kartId, 7).spec;
    return { motorcycle: (spec.motorcycleType ?? 0) !== 0, effectSetup: Number(spec.effectSetupSelectorByte) || 0,
      boosterMs: Number(spec.normalBoosterTime) || 0 };
  } catch { return { motorcycle: false, effectSetup: 0, boosterMs: 0 }; }
}

/** One effect of one kart. A kart whose resources lack it races without it; the reason goes to the console once. */
async function optional(label, load) {
  try { return await load(); }
  catch (error) { console.warn(`回放特效未加载（${label}）：`, error); return undefined; }
}

export class RaceExtras {
  cars = []; watched = -1; previousTime = undefined;

  /** Loads the effects of every kart of the race. `karts` are the cars loadRaceKarts() returned. */
  static async load(library, map, scene, world, karts, kartIds, report, { boostBlur = true } = {}) {
    const extras = new RaceExtras();
    extras.world = world; extras.scene = scene;
    extras.boostBlurEnabled = Boolean(boostBlur);
    const random = new GameRandom();
    extras.shake = new CameraShake(random); extras.wave = new CameraWave();
    extras.route = new RouteFollower(world, extras.shake, extras.wave, routeTagFamily);
    extras.air = await optional('气流线', () => ops.loadZetAir(library, random));
    if (extras.air) scene.add(extras.air.object);
    for (let slot = 0; slot < karts.length; slot++) {
      report?.(`正在装配漂移、扬尘与碰撞特效 ${slot + 1} / ${karts.length}`, '读取原版的轮胎痕、漂移烟、沙尘、尾气和撞击特效…');
      const { asset } = karts[slot], kartScene = asset.imported.renderScene, body = bodyOf(kartIds[slot]);
      const own = { context: vehicleContext(), events: new KartEvents() };
      own.drift = await optional('漂移', () => ops.loadDriftEffects(library, random,
        ops.makeDriftSetup(asset.imported.model, kartScene, body.motorcycle, body.effectSetup), undefined));
      own.dust = await optional('扬尘', async () => ops.createRoadDust(library, kartScene, map.environment, map.stageBinding));
      own.exhaust = await optional('尾气', () => ops.loadExhaust(library, random, kartScene, asset.visual.attachments));
      own.crash = await optional('撞击', () => ops.loadCrash(library, random, map.environment, map.stageBinding));
      own.shockWave = await optional('冲击波', () => ops.loadShockWave(library, map.environment, map.stageBinding));
      if (extras.boostBlurEnabled) {
        own.blur = await optional('加速模糊', () => ops.loadMotionBlur(library, asset.visual, body.boosterMs));
      }
      for (const effect of [own.drift, own.exhaust, own.crash, own.shockWave]) if (effect?.object) scene.add(effect.object);
      extras.cars.push(own);
    }
    return extras;
  }

  /** Which effects each kart has, for the page's own check and the tests. */
  snapshot() {
    const has = name => this.cars.filter(own => own[name]).length;
    return { karts: this.cars.length, drift: has('drift'), dust: has('dust'), exhaust: has('exhaust'), crash: has('crash'),
      shockWave: has('shockWave'), blur: has('blur'), air: !!this.air, routeSurface: this.route.surface,
      shaking: this.shake.activeCount > 0, waving: this.wave.enabled,
      drifting: this.cars.filter(own => own.context.driftVisualView.active && own.context.driftVisualView.contact).length,
      dustPlaying: this.cars.filter(own => own.dust?.playing).length,
      skidMarks: this.cars.filter(own => own.drift && (own.drift.activeSkids?.some(Boolean) || own.drift.finishedSkids?.length)).length,
      smoke: this.cars.reduce((sum, own) => sum + (own.drift?.particles?.length ?? 0), 0) };
  }

  /** A jump in time (seek, replay from the start): nothing carries over, as when the game restarts a race. */
  reset() {
    for (const own of this.cars) {
      own.events.reset();
      for (const effect of [own.drift, own.dust, own.exhaust, own.crash, own.shockWave, own.blur]) effect?.reset?.();
    }
    this.air?.reset?.();
    this.route.started = false; this.shake.leave(true); this.wave.leave();
  }

  /** Call once per drawn frame before the karts; true when the replay clock jumped. */
  begin(time, watched) {
    const jumped = this.previousTime === undefined || time < this.previousTime || time - this.previousTime > JUMP_MS;
    if (jumped) this.reset();
    if (watched !== this.watched) {
      // Another kart is watched: its own blur starts clean, and the camera follows its route from where it is.
      this.cars[this.watched]?.blur?.reset?.();
      this.route.started = false; this.shake.leave(true); this.wave.leave();
      this.watched = watched;
    }
    this.previousTime = time;
    return jumped;
  }

  /**
   * One kart for one frame, after renderNativeKart() has placed its model. `shown` is false for a kart the viewer
   * skipped (a field of more than eight thins out karts outside the view): it raises nothing, and what it left fades.
   */
  updateKart(slot, row, time, camera, width, height, root, shown) {
    const own = this.cars[slot];
    if (!own) return;
    rayOrigin.x = row[S.x]; rayOrigin.y = row[S.y] + 1; rayOrigin.z = row[S.z];
    // The ground under the kart, as the game finds it for a kart it only has a pose of: within a metre below.
    const ground = this.world.rayQuery(rayOrigin, rayDown, false);
    const context = fillVehicleContext(own.context, row, ground);
    const { landed, crashed } = own.events.read(row);
    const kmh = row[S.kmh], velocity = context.body.linearVelocity;
    own.drift?.update(time, updateDriftVisualView(context), this.world, shown);
    own.dust?.update(time, shown && ground ? roadDustEffectName(ground.roadDescriptor, kmh) : undefined, camera, width, height);
    own.exhaust?.update(time, kmh, velocity, camera, shown && exhaustActive(row[S.boosterState], row[S.dualBoosterState],
      row[S.dualMode], !!row[S.instantAccelerationActive]));
    own.shockWave?.update(time, shown && landed, root.matrixWorld, camera, width, height);
    own.crash?.update(time, shown && crashed, root.matrixWorld, camera, width, height);
  }

  /** The watched kart's own: the speed air around it and, with the driving camera, the boost blur's state. */
  updateWatched(slot, row, time, camera, driving) {
    const own = this.cars[slot];
    if (!own) return;
    this.air?.update(time, row[S.kmh], own.context.body.linearVelocity, camera, true);
    if (this.boostBlurEnabled) own.blur?.setState(row[S.boosterState], row[S.kmh], time, driving);
  }

  /** The boost blur over the finished picture, where the game draws it (on by default; disabled in `?render=1`). */
  renderPost(renderer, time) {
    if (this.boostBlurEnabled) this.cars[this.watched]?.blur?.render(renderer, time);
  }

  /**
   * What the driving camera looks at this frame: the watched kart's position moved by the camera shake and wave of
   * the stretch of track it is on, and that stretch's surface label (the camera's own zoom stretches read it).
   */
  driveCamera(row, time, body, snapped) {
    const position = body.position;
    const surface = snapped && !this.route.started ? this.route.reset(position) : this.route.update(position);
    const shake = this.shake.update(time, surface);
    const moved = { x: Math.fround(position.x + shake.x), y: Math.fround(position.y + shake.y), z: Math.fround(position.z + shake.z) };
    this.wave.update(time, surface, body, moved);
    return { position: moved, routeSurface: surface };
  }
}
