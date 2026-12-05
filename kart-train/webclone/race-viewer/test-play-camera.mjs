// Verify the spectator's "play" camera is the release chase camera, not a
// decorative orbit preset: centered, low, speed-sensitive, and boost-widened.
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
import { PerspectiveCamera } from 'three';
import { Ol } from '@game/generated/formats.js';
import { DEFAULT_CAMERA_MODE, restoreSpectatorCamera } from './camera-mode.mjs';
assert.equal(DEFAULT_CAMERA_MODE, 'play', 'replays open in the native play camera');
const spectator = new PerspectiveCamera(92, 16 / 9, .5, 15000);
spectator.matrixAutoUpdate = false;
restoreSpectatorCamera(spectator);
assert.equal(spectator.matrixAutoUpdate, true);
assert.equal(spectator.fov, 65, 'the spectator camera keeps the original field of view');
assert.equal(spectator.near, .15, 'the spectator camera keeps the original near plane');
const camera = () => {
  const drive = new Ol();
  drive.configureP3528ResolutionMode();
  return drive;
};

const body = speed => ({
  position: { x: 10, y: 4, z: -30 },
  right: { x: 1, y: 0, z: 0 },
  up: { x: 0, y: 1, z: 0 },
  forward: { x: 0, y: 0, z: 1 },
  linearVelocity: { x: 0, y: 0, z: speed },
});
const frameAt = (drive, time, speed, stateCode = 0) => drive.update({
  timestampMs: time, motionMode: 0, body: body(speed),
  wheelContact: true, motorcycleType: false, mrContact: false, hwContact: false,
  averageWheelHitNormal: { x: 0, y: 1, z: 0 }, effectiveReverseScalar: 1,
  stateCode, action8: false, eventScaleSecondary: { x: 1, y: 1, z: 1 },
});
const distance = frame => Math.hypot(frame.position.x - 10,
  frame.position.y - 4, frame.position.z + 30);

const restDrive = camera();
let rest;
for (let time = 0; time <= 2000; time += 16) rest = frameAt(restDrive, time, 0);
assert.ok(distance(rest) < 9, 'the play camera stays close at low speed');
assert.ok(rest.position.y - 4 < 5, 'the play camera stays low, unlike the spectator orbit');
assert.ok(Math.abs(rest.position.x - 10) < .01, 'the play camera is centered behind the kart');
assert.ok(rest.horizontalFovDegrees > 85 && rest.horizontalFovDegrees < 100,
  'the play camera uses the release 1080p base field of view');

const speedDrive = camera();
let fast;
for (let time = 0; time <= 2000; time += 16) fast = frameAt(speedDrive, time, 90);
assert.ok(distance(fast) > distance(rest) + 2, 'the play camera pulls back with speed');
assert.ok(fast.position.y > rest.position.y, 'the play camera rises slightly with speed');

const boostDrive = camera();
let boost;
for (let time = 0; time <= 2000; time += 16) boost = frameAt(boostDrive, time, 90, 14);
assert.ok(boost.horizontalFovDegrees > rest.horizontalFovDegrees + 30,
  'a boost widens the release camera field of view');

const target = new PerspectiveCamera(65, 16 / 9, .15, 15000);
boostDrive.apply(target, boost);
assert.equal(target.matrixAutoUpdate, false);
assert.ok(Math.abs(target.position.x - boost.position.x) < 1e-4);
assert.ok(Math.abs(target.position.y - boost.position.y) < 1e-4);
assert.ok(Math.abs(target.position.z - boost.position.z) < 1e-4);
assert.ok(target.fov > 60, 'the horizontal release FOV becomes the native wide vertical web FOV');
console.log('PASS play camera: low centered chase, speed pull-back, boost FOV and camera matrix');
`;
const result = await build({ stdin: { contents: source, resolveDir: here, sourcefile: 'play-camera-check.js' },
  bundle: true, write: false, platform: 'node', format: 'cjs', logLevel: 'warning',
  nodePaths: [path.join(client, 'node_modules')],
  plugins: [{ name: 'play-camera-check', setup(b) {
    b.onResolve({ filter: /^@game\// }, args => ({ path: path.join(client, 'src', args.path.slice(6)) }));
    b.onResolve({ filter: /\?raw$/ }, args => ({ path: path.resolve(args.resolveDir, args.path.slice(0, -4)), namespace: 'raw' }));
    b.onLoad({ filter: /.*/, namespace: 'raw' }, () => ({ contents: 'export default "";' }));
  } }] });
vm.runInNewContext(result.outputFiles[0].text, { require: createRequire(import.meta.url), console },
  { filename: 'play-camera-check.cjs' });
