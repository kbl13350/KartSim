import { S } from '../race/race-format.mjs';
import { SRGBColorSpace } from 'three';
// Reuse the installed game's model, skinning, animation and effects owners.
import { Ca } from '@game/generated/library.js';
import { J5, We, y9, c5, wK } from '@game/generated/formats.js';
import { Ea, fr } from '@game/generated/vehicle.js';
import { Vg } from '@game/generated/world.js';
import { individualRiderDyes } from '@game/multiplayer/individual-rider-colors.ts';
import { TailLampTrailRuntime } from '@game/vehicle/tail-lamp-effect.ts';
import { SlipstreamVisual, loadSlipstreamVisual } from '@game/vehicle/slipstream-effects.ts';
import { updateVisibleWorldMatrices } from '@game/resources/visible-world-matrices.ts';
import { setSmallPartsDrawn, riderLod } from '@game/multiplayer/race-presenter-participants.ts';

// The release room palette has eight dyes. Spectator merges can carry many
// racers, so include the two remaining basic dyes and cycle colours by slot.
const spectatorRiderDyes = [...individualRiderDyes, 10, 8];
// KSV rows store a normalized steering input, while native rows store the
// physics wheel angle. The release visibly amplifies the physics angle by 3×,
// so feeding a normalized ±1 straight into it swings the front wheels ~172°.
// Keep a visible high-speed turn instead of collapsing to the near-zero angle
// of the native speed constraint.
const KSV_MAX_STEER_RADIANS = 0.22;
const KSV_STEER_SPEED_FLOOR = 0.35;
const KSV_STEER_CONSTRAINT = 30;

export function replaySteeringAngle(steering, speedMps) {
  const raw = Math.max(-1, Math.min(1, Number(steering) || 0));
  const speed = Math.max(0, Number(speedMps) || 0);
  const speedScale = KSV_STEER_SPEED_FLOOR
    + (1 - KSV_STEER_SPEED_FLOOR) * Math.exp(-speed / KSV_STEER_CONSTRAINT);
  return raw * KSV_MAX_STEER_RADIANS * speedScale;
}

export function prepareReplayShadow(shadow) {
  const material = shadow?.object?.material;
  if (!material?.map) return;
  // The release stores the soft-shadow mask as linear data and renders it
  // without an sRGB encode. Its 34/255 grey can also become brighter than a
  // dark track. Decode the mask as sRGB and use black so the alpha only
  // darkens the surface instead of producing a pale blue-grey patch.
  material.map.colorSpace = SRGBColorSpace;
  const pixels = material.map.image?.data;
  if (pixels) {
    for (let index = 0; index < pixels.length; index += 4) {
      pixels[index] = 0;
      pixels[index + 1] = 0;
      pixels[index + 2] = 0;
    }
  }
  material.map.needsUpdate = true;
  material.color?.setRGB(0, 0, 0);
  material.needsUpdate = true;
}

function racerSpec(entries, slot) {
  if (Array.isArray(entries)) {
    const found = entries[slot] ?? entries[0];
    return typeof found === "object" && found ? found : { kartId: found };
  }
  return typeof entries === "object" && entries ? entries : { kartId: entries };
}

/** KSV files can name karts from another client build; keep the race loading. */
export function raceKartIdentity(catalog, itemId, fallbackId) {
  return catalog.karts.find(row => row.itemId === itemId) ??
    catalog.karts.find(row => row.itemId === fallbackId) ??
    catalog.karts.find(row => row.itemId === 0) ?? catalog.karts[0];
}

export async function loadRaceKarts(builder, library, map, scene, entries, report, count = 8) {
  const outlineBatch = new wK(); scene.add(outlineBatch.object);
  const catalog = await library.timeAttackGarageCatalog();
  const specs = Array.from({ length: count }, (_, slot) => racerSpec(entries, slot));
  const fallbackKartId = specs.find(spec =>
    catalog.karts.some(row => row.itemId === spec.kartId))?.kartId;
  const dao = catalog.characters.find(row => row.internalId?.toLowerCase() === 'dao')
    ?? catalog.characters.find(row => /character_\/dao\//i.test(row.path)) ?? catalog.characters[0];
  if (!dao) throw Error('游戏资源缺少车手');
  const characterItems = new Map();
  const linkedItems = new Map();
  const cars = [];
  for (let slot = 0; slot < count; slot++) {
    const spec = specs[slot];
    const kartId = spec.kartId;
    const identity = raceKartIdentity(catalog, kartId, fallbackKartId);
    if (!identity) throw Error(`游戏资源缺少比赛车型 ${kartId}`);
    // Karts with a hidden rider carry the body in the kart asset. A linked kart
    // (for example 呆萌狗 9, or the 奔跑 series) renders the linked actor as the
    // vehicle itself, so no ordinary rider may be mounted on top of it.
    let linked;
    if (identity.linkCharacterId) {
      if (identity.characterAniType !== 0)
        throw Error(`ItemKart ${identity.itemId} 出现未分析的 linked character flag 组合。`);
      if (!linkedItems.has(identity.linkCharacterId))
        linkedItems.set(identity.linkCharacterId,
          await library.timeAttackLinkedCharacterItem(identity.linkCharacterId));
      linked = linkedItems.get(identity.linkCharacterId);
    }
    const standaloneRider = !linked && !identity.hideChar;
    const rider = !standaloneRider ? undefined : spec.characterId == null ? dao
      : catalog.characters.find(row => row.itemId === spec.characterId) ?? dao;
    const character = linked ?? rider;
    let characterItem = linked;
    if (rider) {
      if (!characterItems.has(rider.itemId)) {
        characterItems.set(rider.itemId, await library.timeAttackCharacterItem(rider.itemId, rider.path));
      }
      characterItem = characterItems.get(rider.itemId);
    }
    const linkMode = linked ? identity.alwaysLinkCharacter ? 'always' : 'conditional' : undefined;
    report(`正在装配原版赛车与车手 ${slot + 1} / ${count}`, '读取赛车贴图、骨骼动作、车轮和氮气特效…');
    const dye = spectatorRiderDyes[slot % spectatorRiderDyes.length];
    const profile = { initial: '', equipment: { kartSerial: 0,
      itemIds: { ...Object.fromEntries(Array.from({ length: 80 }, (_, index) => [index, 0])),
        1: character?.itemId ?? 0, 3: kartId, 70: dye } } };
    const asset = await builder.loadVehicleRuntime(identity.path, identity.textureKey,
      identity.fixedPlateId, library, map.environment, map.stageBinding, profile,
      undefined, undefined, undefined, identity.systemKey, false, true);
    const riderAsset = characterItem ? await builder.loadCharacterAsset(character?.path, characterItem,
      asset.visual.reverse, linked ? 0 : identity.characterAniType, false,
      map.environment, map.stageBinding, linkMode, profile, outlineBatch) : undefined;
    const serializedRoot = J5(asset.imported.model);
    const mount = asset.imported.renderScene.bySource.get(serializedRoot.children[6]?.value);
    if (riderAsset) {
      if (!mount) throw Error('原版赛车缺少车手挂点');
      mount.clear(); mount.add(riderAsset.scene.object);
      riderAsset.scene.object.scale.setScalar(asset.visual.onCharacterSize);
    }
    const view = new Vg(scene);
    view.setModel(asset.imported.object, asset.visual, asset.imported.animation,
      asset.imported.model, asset.imported.scene);
    const effects = await Ca.load(library, { ...asset.visual, defaultExceedType: 0 },
      identity.engineGrade, asset.imported.renderScene, map.environment, map.stageBinding);
    const trails = await Ea.load(library, asset.visual, asset.imported.renderScene);
    scene.add(trails.object);
    const shadow = await fr.load(asset.resources.find(['shadow.png']), serializedRoot.simpleShadow,
      asset.imported.renderScene.bySource.get(serializedRoot), true);
    prepareReplayShadow(shadow);
    scene.add(shadow.object);
    const slipstream = await loadSlipstreamVisual(library, asset.imported.renderScene,
      map.environment, map.stageBinding, { decodeModel: y9, loadModel: c5 },
      (trail, burst) => new SlipstreamVisual(trail, burst));
    if (!slipstream?.burst) throw Error('游戏资源缺少原版尾流与爆发特效');
    // Three's normal scene walk visits hidden effects too. Each owner below updates
    // its visible matrices before drawing; suppress that redundant renderer walk.
    view.root.matrixWorldAutoUpdate = false;
    const palette = await We(library, dye, 70);
    cars.push({ asset, character: riderAsset?.scene, view, effects, trails, shadow, slipstream,
      audioConfig: { engineName: asset.visual.engineSound, generation: identity.engineGrade },
      color: `#${(palette.primary & 0xffffff).toString(16).padStart(6, '0')}`,
      modelPath: identity.path, characterPath: character?.path ?? null, previousTime: undefined,
      landing: 0, collision: 0, finished: false, motion: undefined });
  }
  cars.outlineBatch = outlineBatch;
  return cars;
}

export function updateNativeKart(car, row, time, ended, options = {}) {
  const discontinuity = car.previousTime === undefined || time < car.previousTime;
  if (discontinuity) {
    car.view.resetAnimation(); car.character?.reset();
    car.slipstream.reset(time);
    car.effects.setState(0, 0, false, false, time);
    car.trails.runtime = new TailLampTrailRuntime(car.trails.projection, car.trails.presentation);
    car.landing = row[S.landingSequence]; car.collision = row[S.collisionSequence]; car.finished = ended;
    car.pendingFinishMotion = undefined;
  }
  const speedMps = Math.hypot(row[S.vx], row[S.vy], row[S.vz]);
  // Merged KSV steering is stored as -dYaw for the viewer, the opposite of the
  // native physics convention (positive = left). Negate it before feeding the
  // wheel rig, exactly like the rider motion below.
  const steering = options.ksvSteering
    ? replaySteeringAngle(-row[S.steering], speedMps) : row[S.steering];
  const pose = { x: row[S.x], y: row[S.y], z: row[S.z],
    right: { x: row[S.rightX], y: row[S.rightY], z: row[S.rightZ] },
    up: { x: row[S.upX], y: row[S.upY], z: row[S.upZ] },
    forward: { x: row[S.forwardX], y: row[S.forwardY], z: row[S.forwardZ] },
    vx: row[S.vx], vy: row[S.vy], vz: row[S.vz], steering,
    motorcyclePresentation: row[S.motorcyclePresentation], wheelCompression: row.slice(S.wheel0, S.wheel3 + 1),
    visualScale: { x: row[S.scaleX], y: row[S.scaleY], z: row[S.scaleZ] } };
  car.view.update(pose, time, { displaySpeedKmh: row[S.kmh], physicsState: row[S.boosterState], dualMode: row[S.dualMode] });
  if (!car.finished && ended) car.pendingFinishMotion = 12;
  // The native ghost player drives the rider from the heading delta. Merged KSV
  // rows store its negation, so flip it back to make the rider lean into the
  // same direction as the front wheels above.
  const riderSteer = options.ksvSteering ? -row[S.rawSteer] : row[S.rawSteer];
  car.motion = { forwardSpeed: row[S.forwardSpeed], rawSteer: riderSteer, tireTransient: row[S.tireTransient],
    boosterState: row[S.boosterState], instantAccelerationActive: !!row[S.instantAccelerationActive], motorcycle: 0,
    visualScaleMode: row[S.visualScaleMode], landingTrigger: row[S.landingSequence] !== car.landing,
    collisionHit: row[S.collisionSequence] !== car.collision, collisionStrength: row[S.collisionStrength],
    ...(car.pendingFinishMotion ? { finishMotion: car.pendingFinishMotion } : {}) };
  car.landing = row[S.landingSequence]; car.collision = row[S.collisionSequence]; car.finished = ended; car.previousTime = time;
  if (car.effects.setState(row[S.boosterState], row[S.dualMode], false, !!row[S.instantAccelerationActive], time)) car.view.enterDualUse();
  car.trails.setState(row[S.boosterState], time);
  car.draftCharging = !!row[S.draftCharging] && !ended;
  car.draftBurst = !!row[S.draftBurst] && !ended;
}

export function renderNativeKart(car, time, camera, width, height, world, metrics, detail) {
  if (detail && !detail.visible && !detail.watched) {
    car.view.root.visible = false;
    car.trails.object.visible = false;
    car.shadow.hide();
    car.slipstream.update(time, false, false, camera, width, height);
    car.culled = true;
    return;
  }
  car.view.root.visible = true;
  if (car.culled) { car.trails.object.visible = true; car.culled = false; }
  const measure = (name, action) => metrics ? metrics.measure(name, action) : action();
  const lod = detail?.distance === undefined || detail.watched ? undefined
    : riderLod(detail.distance, detail.frame + detail.slot);
  // Preserve the native modelMount's authored matrix while skipping hidden FX.
  const updateMatrices = () => {
    const root = car.view.root;
    root.matrixWorld.copy(root.matrix); root.matrixWorldNeedsUpdate = false;
    for (const child of root.children) if (child.visible) updateVisibleWorldMatrices(child);
  };
  measure('matrices', updateMatrices);
  car.asset.imported.renderScene.setOutlinesSkipped?.(lod ? !lod.outlines : false);
  setSmallPartsDrawn(car.view.root, lod?.minimumPartRadius ?? 0);
  measure('kartScene', () => car.asset.imported.renderScene.update(camera, width, height));
  if (car.character) measure('rider', () => car.character.update(time, camera, width, height, car.motion,
    lod && car.motion?.finishMotion ? { ...lod, animate: true } : lod));
  car.pendingFinishMotion = undefined;
  if (!lod || lod.animate) measure('effects', () => car.effects.update(time, camera, width, height));
  measure('trails', () => car.trails.update(time, camera, true));
  measure('shadow', () => car.shadow.update(world, true));
  measure('draft', () => car.slipstream.update(time, car.draftCharging, car.draftBurst, camera, width, height));
  measure('matrices', updateMatrices);
}
