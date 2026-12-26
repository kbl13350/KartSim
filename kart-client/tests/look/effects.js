// Drives karts along given states and draws what they show with the web client's own code, for tests/effects_look.py:  ?data=<its address>
import { LinearSRGBColorSpace, NoToneMapping, PerspectiveCamera, Scene, Vector3, WebGLRenderer } from "three";
import { J5, c5, f4 as renderWorld, y9 } from "@game/generated/formats.js";
import { JI, ReadyCamera, fr as Shadow, h6, kartResources, vehicleAssetOps as ops, wk as putOn } from "@game/generated/vehicle.js";
import { kv as applyTrackFog } from "@game/generated/world.js";
import { ghostTrailState } from "@game/timeattack/ghost-visual-helpers.ts";
import { groundRoadDust } from "@game/vehicle/road-dust-effect.ts";
import { SlipstreamVisual, loadSlipstreamVisual } from "@game/vehicle/slipstream-effects.ts";
import { kartView, loadGame, loadStage, loadTrack } from "../../tools/export/load.js";

const DATA = new URLSearchParams(location.search).get("data"), COLUMNS = 50, START = 100000;
const send = (name, body) => fetch(`${DATA}/${name}`, { method: "POST", body, mode: "no-cors" });
const PROFILE = (item, garage) => ({ initial: "", garage: garage && { version: 1, builds: { [`${item}:0`]: garage } }, equipment: { kartSerial: 0, itemIds: { ...Object.fromEntries(Array.from({ length: 80 }, (_, index) => [index, 0])), 2: 1, 3: item } } });
/** The game's own chance, begun anew for each effect as KartChance is. */
const chance = seed => { let state = seed >>> 0; return { next: () => (state = Math.imul(state, 214013) + 2531011 >>> 0) >>> 16 & 32767 }; };
const plane = { rayQuery: (from, by) => from.y >= 0 && from.y + by.y <= 0 ? { point: { x: from.x - by.x * from.y / by.y, y: 0, z: from.z - by.z * from.y / by.y }, normal: { x: 0, y: 1, z: 0 } } : undefined };

// A run is written down for its ghost with fewer states (Gh0 and GD of timeattack.js, which it does not export), and read again (BD, RD, ID).
const WRITTEN = { 1: 7, 2: 3, 3: 1, 4: 2, 5: 1, 6: 1, 7: 1, 8: 1, 13: 5, 14: 6, 18: 4 }, READ = [0, 3, 4, 2, 18, 13, 14, 1];

const tracks = new Map();

async function drive(game, stage, karts, renderer, gl, order) {
  const { library, builder } = game, { width: W, height: H, seed } = order, rows = new Float32Array(await (await fetch(`${DATA}/states/${order.name}`)).arrayBuffer());
  const identity = karts.find(row => order.kart === 0 ? row.systemKey === "practiceKart" : row.itemId === order.kart);
  const garage = order.coat || order.build ? { ...JSON.parse(order.build || "{}"), ...order.coat && { cosmetics: { family: identity.engineGrade === 9 ? "xun" : "classic", coating: order.coat } } } : undefined;
  const asset = await builder.loadVehicleRuntime(identity.path, identity.textureKey, identity.fixedPlateId, library, stage.environment, stage.binding, PROFILE(order.kart, garage), garage && order.kart, garage && identity.engineGrade, undefined, identity.systemKey, false, false);
  const own = order.kart === 0 ? (await kartResources(library, identity.path, identity.systemKey)).parameter.value : undefined, grade = identity.engineGrade ?? 0;
  const spec = h6(JI({ itemId: identity.itemId, systemKey: identity.systemKey }, 7, own, "国服").spec, "国服", 7), { imported } = asset, kartScene = imported.renderScene;
  const [skid, tailLamp, boosterEffect] = order.worn, visual = await putOn(library, asset.visual, { family: grade === 9 ? "xun" : "classic", ...(tailLamp && { tailLamp }), ...(boosterEffect && { boosterEffect }) });
  let track, map, scene = new Scene();
  if (order.track) {
    if (!tracks.has(order.trackId)) tracks.set(order.trackId, await loadTrack(game, order.trackId));
    map = tracks.get(order.trackId); track = map.world;
    scene.matrixWorldAutoUpdate = scene.matrixAutoUpdate = scene.matrixWorldNeedsUpdate = false;
    scene.add(track.group);
    applyTrackFog(scene, track);
  }
  const view = kartView(asset, scene), common = [stage.environment, stage.binding];
  const boosters = await ops.loadEffects(library, { ...visual, defaultExceedType: spec.defaultExceedType }, grade, kartScene, ...common, undefined, undefined, undefined);
  const trails = await ops.loadTrails(library, visual, kartScene, order.ghost ? "shadow-driving" : undefined);
  const drift = await ops.loadDriftEffects(library, chance(seed), ops.makeDriftSetup(imported.model, kartScene, spec.motorcycleType !== 0, spec.effectSetupSelectorByte), skid ? (await library.timeAttackDecorationItem(27, skid)).internalId : undefined);
  const blur = await ops.loadMotionBlur(library, visual, spec.normalBoosterTime), air = await ops.loadZetAir(library, chance(seed)), shock = await ops.loadShockWave(library, ...common);
  const crash = await ops.loadCrash(library, chance(seed), ...common), charger = await ops.loadCharger(library, kartScene, ...common), dust = ops.createRoadDust(library, kartScene, ...common);
  const slip = await loadSlipstreamVisual(library, kartScene, ...common, { decodeModel: y9, loadModel: c5 }, (first, burst) => new SlipstreamVisual(first, burst));
  scene.add(trails.object, drift.object, air.object, shock.object, crash.object);
  // The game loads each dust when the wheels first meet it; here the pictures wait for it.
  for (const name of order.dusts) dust.load(name);
  await Promise.all([...dust.slots.values()].map(slot => slot.loading));
  let shadow;
  if (order.shadow) {
    const root = J5(imported.model);
    shadow = await Shadow.load(asset.resources.find(["shadow.png"]), root.simpleShadow, imported.scene.bySource.get(root), true);
    scene.add(shadow.object);
  }
  const camera = new PerspectiveCamera(60, W / H, 1.5, track ? track.cameraFar ?? 300 : 300), ground = track ?? plane, pixels = new Uint8Array(W * H * 4);
  const clear = order.track ? [0, 0, 0] : [order.back >> 16 & 255, order.back >> 8 & 255, order.back & 255].map(value => value / 255);
  if (track) track.resetRender(START, camera, W, H);
  view.resetAnimation();
  let flight;
  if (order.ready) {
    const file = library.files.find(entry => entry.sourceName.toLowerCase() === "stage_common.rho" && entry.name.toLowerCase() === "readycamera.1s");
    flight = new ReadyCamera(y9(await file.bytes()));
    flight.start();
  }
  // As if the game began with this kart.
  for (const clock of stage.binding.coatingClocks.values()) Object.assign(clock, { position: 0, direction: 1, deadline: 0 });
  let landings = -1, hits = -1, lastTeam = false, trail = 0, shot = 0, pose;
  for (let row = 0; shot < order.shots.length; row++) {
    const one = column => rows[row * COLUMNS + column], three = column => ({ x: -one(column) || 0, y: one(column + 1), z: one(column + 2) });
    const now = Math.floor(START + row * 1000 / 60 + 1e-6), at = three(0), velocity = three(12), speed = one(22);
    const status = order.ghost ? (WRITTEN[one(24)] ?? 0) | (one(24) === 10 ? 8192 : 0) : 0, state = !order.ghost ? one(24) : status & 8192 ? 10 : READ[status], dual = !order.ghost ? one(25) : status & 8192 ? 3 : 0;
    const scale = { x: one(15), y: one(16), z: one(17) }, axes = { right: three(3), up: three(6), forward: three(9) };
    if (!pose) pose = {};
    Object.assign(pose, { ...at, ...axes, visualScale: scale, wheelCompression: [18, 19, 20, 21].map(one), steering: one(35), vx: velocity.x, vy: velocity.y, vz: velocity.z, motorcyclePresentation: 0 });
    camera.position.copy(three(39)); camera.up.copy(three(45)); camera.fov = one(48);
    camera.lookAt(new Vector3().copy(three(39)).add(new Vector3().copy(three(42))));
    camera.updateProjectionMatrix(); camera.updateMatrixWorld(true);
    flight?.apply(camera, now, { position: at, ...axes });
    if (track) track.updateRender(START + one(49), camera, W, H);
    stage.binding.beginFrame(now);
    view.update(pose, now, { displaySpeedKmh: speed, physicsState: state, dualMode: dual });
    view.root.updateMatrixWorld(true);
    kartScene.update(camera, W, H);
    asset.particleModification?.update(now, row < order.countdown, camera, W, H);
    blur?.setState(state, speed, now, order.blur);
    const landed = landings >= 0 && one(30) > landings, hit = hits >= 0 && one(31) > hits && one(32) > 10, mine = !order.others;
    [landings, hits] = [one(30), one(31)];
    if (mine) {
      air.update(now, speed, velocity, camera, true);
      shock.update(now, landed, view.root.matrixWorld, camera, W, H);
      crash.update(now, hit, view.root.matrixWorld, camera, W, H);
    }
    charger.update(now, one(33) !== 0 && !order.ghost, order.others ? Math.max(1, Math.trunc(Math.fround(spec.chargerSystemUseTime))) : Math.max(1, one(34)), camera, W, H);
    dust?.update(now, track && one(28) && !order.ghost ? groundRoadDust(track, at, speed) : undefined, camera, W, H);
    shadow?.update(ground, true);
    if (mine) {
      const under = track?.rayQuery({ x: at.x, y: at.y + 1, z: at.z }, { x: 0, y: -2, z: 0 }, false)?.roadDescriptor;
      const length = Math.hypot(velocity.x, velocity.y, velocity.z), ahead = length ? { x: velocity.x / length, y: velocity.y / length, z: velocity.z / length } : axes.forward, up = axes.up;
      const right = length ? { x: up.y * ahead.z - up.z * ahead.y, y: up.z * ahead.x - up.x * ahead.z, z: up.x * ahead.y - up.y * ahead.x } : axes.right;
      drift.update(now, { active: one(27) !== 0, contact: one(28) !== 0, speedKmh: speed, forwardSpeed: one(23), roadSurface: under?.road.attributes.find(attribute => attribute.name === "surface")?.value,
        motionMode: one(29), position: at, visualScale: scale, right: axes.right, forward: axes.forward, up, presentationRight: right, presentationForward: ahead, presentationUp: up,
        rearWheelCompression: [one(20), one(21)], wheelCompressionBaseline: 0.5, obstacleWheelHit: one(38) !== 0, fullPhysicsBypass: false }, ground, true);
    }
    if (state === 3 || state === 4) lastTeam = state === 4;
    if (boosters.setState(state, dual, state === 4 || state === 10 && lastTeam, one(26) !== 0, now)) view.enterDualUse();
    boosters.update(now, camera, W, H);
    if (order.ghost) trail = ghostTrailState(status, trail, { kartId: order.kart, engineGrade: grade }, booster => READ[booster]);
    trails.setState(order.ghost ? trail : state, now);
    trails.update(now, camera, true);
    slip?.update(now, one(36) !== 0 && !order.ghost, one(37) !== 0 && !order.ghost, camera, W, H);
    const wanted = row === order.shots[shot];
    if (!wanted && !order.blur) continue;
    renderer.setRenderTarget(null);
    renderer.autoClear = false;
    renderer.state.buffers.depth.setMask(true);
    gl.clearColor(...clear, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    if (track?.skydome) renderWorld(renderer, track.skydome, camera);
    renderWorld(renderer, scene, camera);
    if (order.blur) blur?.render(renderer, now);
    if (!wanted) continue;
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.readPixels(0, 0, W, H, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
    renderer.resetState();
    await send(`shot/${order.name}/${shot++}`, pixels);
  }
  for (const effect of [boosters, trails, drift, blur, air, shock, crash, charger, dust, slip, shadow]) effect?.dispose?.();
  if (track) scene.remove(track.group);
  view.clearModel();
}

try {
  const game = await loadGame(), stage = await loadStage(game), karts = (await game.library.timeAttackGarageCatalog()).karts;
  const canvas = new OffscreenCanvas(16, 16), renderer = new WebGLRenderer({ canvas, antialias: false, alpha: false, preserveDrawingBuffer: true });
  renderer.outputColorSpace = LinearSRGBColorSpace;  // as the race's (qe in generated/app.js)
  renderer.toneMapping = NoToneMapping;
  const gl = renderer.getContext();
  for (;;) {
    const text = await (await fetch(`${DATA}/next`)).text();
    if (!text) break;
    const order = JSON.parse(text);
    renderer.setSize(order.width, order.height, false);
    let problem;
    try { await drive(game, stage, karts, renderer, gl, order); } catch (error) { problem = String(error?.stack ?? error); }
    await send(`${problem ? "failed" : "ready"}/${order.name}`, problem ?? "ok");
    await fetch("/out/order", { method: "POST", body: order.name });
  }
  await fetch("/out/done", { method: "POST", body: "" });
} catch (error) { await fetch("/out/error", { method: "POST", body: String(error?.stack ?? error) }); }
