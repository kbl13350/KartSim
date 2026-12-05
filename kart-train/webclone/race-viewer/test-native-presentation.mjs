// Verify the optimized adapter against native transforms and LOD, without loading game archives.
import { createRequire } from 'node:module';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';
const here = path.dirname(fileURLToPath(import.meta.url));
const client = path.resolve(process.argv[2] ?? process.env.KART_RACE_PROBE_CLIENT
  ?? path.join(here, '../KartSim-src/client'));
const { build } = createRequire(path.join(client, 'package.json'))('esbuild');
const source = `
import assert from 'node:assert/strict';
import { Group, Mesh, BoxGeometry, MeshBasicMaterial, PerspectiveCamera, SRGBColorSpace } from 'three';
import { KartPresentationView } from '@game/world/kart-presentation-view.ts';
import { prepareReplayShadow, raceKartIdentity, renderNativeKart, replaySteeringAngle, updateNativeKart } from './native-kart.js';
import { S } from '../race/race-format.mjs';
const camera = new PerspectiveCamera();
const shadowPixels = new Uint8Array([34, 34, 34, 255, 34, 34, 34, 0]);
const shadowMap = { colorSpace: '', image: { data: shadowPixels }, needsUpdate: false };
const shadowColor = { setRGB(red, green, blue) { this.rgb = [red, green, blue]; } };
const shadowMaterial = { map: shadowMap, color: shadowColor, needsUpdate: false };
prepareReplayShadow({ object: { material: shadowMaterial } });
assert.equal(shadowMap.colorSpace, SRGBColorSpace, 'the replay shadow mask is decoded as sRGB');
assert.deepEqual([...shadowPixels], [0, 0, 0, 255, 0, 0, 0, 0],
  'the replay shadow keeps only its alpha mask');
assert.equal(shadowMap.needsUpdate, true);
assert.deepEqual(shadowColor.rgb, [0, 0, 0], 'the replay shadow only darkens the surface');
assert.equal(shadowMaterial.needsUpdate, true);
assert.equal(replaySteeringAngle(1, 0), 0.22, 'KSV steering uses a visible low-speed wheel angle');
assert.equal(replaySteeringAngle(-1, 0), -0.22);
assert.ok(replaySteeringAngle(1, 0) * 3 * 180 / Math.PI < 40,
  'the native 3× presentation stays below a 40° low-speed lock');
assert.ok(replaySteeringAngle(1, 55) > 0.09,
  'high speed keeps a visible KSV front-wheel turn');
assert.ok(replaySteeringAngle(1, 1000) >= 0.075,
  'the speed floor prevents the KSV front wheels from appearing locked straight');
const catalog = { karts: [{ itemId: 1493, path: 'kart_/available/model.1s' },
  { itemId: 0, path: 'kart_/practice/model.1s' }] };
assert.equal(raceKartIdentity(catalog, 1441, 1493).itemId, 1493,
  'a KSV kart missing from this client uses the first playable race kart');
assert.equal(raceKartIdentity(catalog, 0, undefined).itemId, 0);
const pose = { x: 12, y: 3, z: -40, right: { x: 1, y: 0, z: 0 },
  up: { x: 0, y: 1, z: 0 }, forward: { x: 0, y: 0, z: 1 }, visualScale: { x: 1, y: 1, z: 1 } };
const setup = () => {
  const view = new KartPresentationView(new Group(), {});
  const body = new Mesh(new BoxGeometry(2, 1, 3), new MeshBasicMaterial());
  body.position.set(1, 2, 3); view.modelMount.add(body);
  view.updatePose(pose);
  return { view, body };
};
const baseline = setup(); baseline.view.root.updateMatrixWorld(true);
const { view, body } = setup(); view.root.matrixWorldAutoUpdate = false;
const hidden = new Group(); hidden.visible = false;
let hiddenUpdates = 0;
hidden.updateMatrix = () => { hiddenUpdates++; };
view.modelMount.add(hidden);
const effect = new Group(); effect.visible = false; effect.position.set(4, 0, 0); view.modelMount.add(effect);
const calls = { scene: 0, rider: 0, effects: 0, shadow: 0 };
let lod, skipped, draft;
const car = { view, asset: { imported: { renderScene: {
  setOutlinesSkipped(value) { skipped = value; },
  update() { calls.scene++; assert.deepEqual(body.matrixWorld.elements, baseline.body.matrixWorld.elements); }
} } }, character: { update(...args) { calls.rider++; lod = args[5]; } },
  effects: { update() { calls.effects++; effect.visible = true; } },
  trails: { object: new Group(), update() {} },
  shadow: { object: new Group(), update() { calls.shadow++; this.object.visible = true; }, hide() { this.object.visible = false; } },
  slipstream: { update(...args) { draft = args; } },
  motion: {}, draftCharging: true, draftBurst: false };
const render = detail => renderNativeKart(car, 1000, camera, 900, 600, {}, undefined,
  { visible: true, watched: false, distance: 20, frame: 0, slot: 0, ...detail });
render({ watched: true });
assert.equal(hiddenUpdates, 0, 'hidden effects must never enter matrix traversal');
assert.deepEqual(body.matrixWorld.elements, baseline.body.matrixWorld.elements,
  'native modelMount transform must match full traversal');
assert.equal(effect.matrixWorld.elements[12], 16, 'newly visible effects get current transforms in the same frame');
assert.equal(lod, undefined, 'watched kart keeps full native detail');
assert.equal(draft[1], true);
const before = { ...calls };
render({ visible: false });
assert.deepEqual(calls, before, 'off-camera cars skip presentation work');
assert.equal(view.root.visible, false); assert.equal(car.trails.object.visible, false);
assert.equal(car.shadow.object.visible, false); assert.equal(draft[1], false);
render({ distance: 120, frame: 1 });
assert.ok(view.root.visible && car.trails.object.visible && car.shadow.object.visible,
  'camera re-entry restores model, trails and shadow');
assert.equal(lod.animate, false); assert.equal(lod.outlines, false); assert.equal(skipped, true);
assert.equal(calls.effects, before.effects, 'far effects use the native staggered update');
car.motion = { finishMotion: 12 };
render({ distance: 120, frame: 1 });
assert.equal(lod.animate, true, 'one-shot finish motion must not be skipped by LOD');
render({ watched: true, visible: false, distance: 120 });
assert.equal(lod, undefined); assert.equal(skipped, false);
assert.equal(hiddenUpdates, 0);
const row = Array(48).fill(0);
row[S.x] = pose.x; row[S.y] = pose.y; row[S.z] = pose.z;
row[S.rightX] = row[S.upY] = row[S.forwardZ] = row[S.scaleX] = row[S.scaleY] = row[S.scaleZ] = 1;
car.previousTime = 999; car.finished = false;
car.effects.setState = () => false; car.trails.setState = () => {};
updateNativeKart(car, row, 1000, true);
render({ visible: false });
updateNativeKart(car, row, 1016, true);
assert.equal(car.motion.finishMotion, 12, 'off-camera finish remains pending until the rider updates');
render({ distance: 120, frame: 1 });
assert.equal(lod.animate, true);
updateNativeKart(car, row, 1032, true);
assert.equal(car.motion.finishMotion, undefined, 'finish edge is consumed once after presentation');
const riderCalls = calls.rider;
const noRider = { ...car, character: undefined };
updateNativeKart(noRider, row, 1048, false);
renderNativeKart(noRider, 1048, camera, 900, 600, {}, undefined,
  { watched: true, visible: true, distance: 20, frame: 2, slot: 0 });
assert.equal(calls.rider, riderCalls, 'hidden/linked-rider karts skip the standalone rider update');
row[S.steering] = 1; row[S.rawSteer] = 1;
updateNativeKart(car, row, 1064, false, { ksvSteering: true });
assert.equal(view.presentationState.steering, replaySteeringAngle(-1, 0),
  'merged KSV steering is negated into the native wheel convention');
assert.equal(car.motion.rawSteer, -1,
  'KSV rider motion uses the same native sign as the wheel steering');
updateNativeKart(car, row, 1080, false);
assert.equal(view.presentationState.steering, 1, 'native rows keep their physics steering angle');
assert.equal(car.motion.rawSteer, 1, 'native rows keep their input steering sign');
console.log('PASS native presentation: transform parity, hidden effects, same-frame effects, camera culling/re-entry, watched detail, LOD, finish edge and rider-less karts');
`;
const result = await build({ stdin: { contents: source, resolveDir: here, sourcefile: 'presentation-check.js' },
  bundle: true, write: false, platform: 'node', format: 'cjs', logLevel: 'warning',
  nodePaths: [path.join(client, 'node_modules')],
  plugins: [{ name: 'native-presentation-check', setup(b) {
    b.onResolve({ filter: /^@game\/generated\// }, args => ({ path: args.path, namespace: 'unused-loaders' }));
    b.onLoad({ filter: /.*/, namespace: 'unused-loaders' }, () => ({ contents:
      'export const Ca = {}, J5 = () => {}, We = () => {}, y9 = () => {}, c5 = () => {}, wK = class {}, Ea = {}, fr = {}, Vg = class {};' }));
    b.onResolve({ filter: /^@game\// }, args => ({ path: path.join(client, 'src', args.path.slice(6)) }));
    b.onResolve({ filter: /\?raw$/ }, args => ({ path: path.resolve(args.resolveDir, args.path.slice(0, -4)), namespace: 'raw' }));
    b.onLoad({ filter: /.*/, namespace: 'raw' }, () => ({ contents: 'export default "";' }));
  } }] });
vm.runInNewContext(result.outputFiles[0].text, { require: createRequire(import.meta.url), console },
  { filename: 'native-presentation-check.cjs' });
