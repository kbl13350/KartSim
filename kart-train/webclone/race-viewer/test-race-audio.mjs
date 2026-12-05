// Exercise the replay adapter with native audio runtimes and a deterministic Web Audio stand-in.
// node webclone/race-viewer/test-race-audio.mjs PATH_TO_INSTALLED_CLIENT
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
import { RaceAudio } from './race-audio.js';
import { KartAudioRuntime } from '@game/vehicle/kart-audio-runtime.ts';
import { SlipstreamAudio } from '@game/vehicle/slipstream-effects.ts';
import { ReplaySource } from './replay-source.mjs';
import { COLUMNS, S } from '../race/race-format.mjs';
const sources = [];
const param = () => ({ value: 0, setValueAtTime(value) { this.value = value; } });
const context = { state: 'running', currentTime: 0, resume: async () => {},
  createGain: () => ({ gain: param(), connect() { return this; }, disconnect() {} }),
  createBufferSource: () => {
    const source = { playbackRate: param(), loop: false, buffer: undefined,
      connect() { return this; }, disconnect() { this.disconnected = true; },
      start() { this.started = true; }, stop() { this.stopped = true; } };
    sources.push(source); return source;
  } };
const sample = { duration: 1, length: 44100, sampleRate: 44100 };
const collisionSample = { ...sample, name: 'native-collision' };
const ops = { route() {}, setLoop(s, enabled) { s.loop = enabled; },
  setGain(p, value) { if (p) p.value = value; }, roadSoundEnabled: () => false };
const audio = new RaceAudio({}, {}, 350, () => {});
audio.enabled = true; audio.context = context;
audio.kart = new KartAudioRuntime(context, sample, collisionSample, sample, sample, sample,
  new Map([[3, sample]]), true, sample, sample, sample, sample, sample, 350, new Map(), ops);
audio.draft = new SlipstreamAudio(context, sample, sample, { loop: ops.setLoop, connect() {} });
const row = Array(48).fill(0); row[17] = 50; row[28] = 3; row[39] = 1;
audio.update(0, row, 1, true, false);
assert.equal(audio.owner, 0);
assert.ok(audio.kart.source && audio.draft.charging);
const oldSources = sources.slice();
audio.update(7, row, 1.1, true, false);
assert.equal(audio.owner, 7);
assert.ok(oldSources.every(s => s.stopped && s.disconnected), 'switch must stop every old source');
assert.equal(sources.filter(s => s.started && !s.stopped && s.loop).length, 2,
  'exactly one motor and one charge loop may remain, regardless of slot');
row[39] = 0; row[41] = 1;
audio.update(7, row, 1.2, true, false, .5);
const burst = audio.draft.draft;
assert.ok(burst); assert.equal(burst.playbackRate.value, .5);
burst.onended();
audio.update(7, row, 1.3, true, false, .5);
assert.equal(audio.draft.draft, undefined, 'ended cue must not replay in the same burst window');
assert.equal(audio.counts.bursts, 1);
audio.update(7, row, 1.4, false, false);
assert.equal(audio.running, false);
assert.ok(sources.every(s => s.stopped || s.disconnected), 'pause must leave no active sources');
row[41] = 0;
audio.update(3, row, 2, true, false);
const beforeSeek = sources.slice();
audio.update(3, row, .5, true, false);
assert.ok(beforeSeek.every(s => s.stopped || s.disconnected), 'backward seek clears prior sources');
audio.disable();
assert.ok(sources.every(s => s.stopped || s.disconnected));
assert.equal(audio.snapshot().activeVehicles, 0);
audio.enabled = true;
audio.update(1, row, 3, true, true);
assert.equal(audio.running, false, 'finished kart remains silent');
document.hidden = true;
audio.update(1, row, 3, true, false);
assert.equal(audio.running, false, 'hidden replay remains silent');
document.hidden = false;
// Both visual snapshots contain zero strength. Separate tick events must still start native sounds.
audio.raceSource = new ReplaySource({ format: 'kart-race', version: 1,
  metadata: { track: { id: 'test', name: 'test', asset: 'track_/test/track.1s' },
    laps: 2, tickMs: 16, ticks: 250, presentationOffsetMs: 10480,
    kart: { id: 0, name: 'test', chargeBoostBySpeed: 350 }, audio: { collisionEvents: true },
    rules: { collisions: true, slipstream: { enabled: true, chargeMs: 2500, cooldownMs: 3000 } } },
  participants: [0, 1].map(slot => ({ slot, id: String(slot), name: String(slot) })),
  state: { columns: [...COLUMNS] },
  frames: [0, 250].map(tick => ({ tick, cars: [row.slice(), row.slice()] })),
  standings: [0, 1].map(slot => ({ rank: slot + 1, slot, outcome: 'timeout', raceMs: null })),
  events: [{ type: 'collision', kind: 'kart', slot: 0, timeMs: 16, strength: 8 },
    { type: 'collision', kind: 'wall', slot: 0, timeMs: 80, strength: 9 },
    { type: 'collision', kind: 'wall', slot: 1, timeMs: 2400, strength: 10 },
    { type: 'collision', kind: 'wall', slot: 0, timeMs: 2608, strength: 9 },
    { type: 'collision', kind: 'kart', slot: 1, timeMs: 2816, strength: 4 }] });
audio.reset();
audio.update(0, row, 0, true, false);
audio.update(0, row, .048, true, false, .5);
const impact = audio.kart.collisionSource;
assert.ok(impact?.started, 'odd-tick car contact must actually start a native source');
assert.equal(impact.buffer, collisionSample);
assert.ok(Math.abs(audio.kart.collisionGain.gain.value - .8) < 1e-6);
assert.equal(impact.playbackRate.value, .5);
assert.equal(audio.snapshot().collisionKind, 'kart');
assert.equal(audio.counts.collisions, 1);
impact.onended();
audio.update(0, row, .048, true, false);
assert.equal(audio.kart.collisionSource, undefined, 'no repeating a consumed event');
audio.update(0, row, .096, true, false);
assert.equal(audio.counts.collisions, 1, 'native cooldown rejects rapid contacts and counter counts starts');
audio.update(0, row, 2.5, true, false);
assert.equal(audio.kart.collisionSource, undefined, 'unwatched car wall hit must remain silent');
audio.update(0, row, 2.64, true, false);
const wall = audio.kart.collisionSource;
assert.ok(wall?.started, 'wall impact starts the native sample after cooldown');
assert.equal(audio.snapshot().collisionKind, 'wall');
assert.equal(audio.counts.collisions, 2);
audio.update(1, row, 2.7, true, false);
assert.ok(wall.stopped && wall.disconnected, 'switch must stop the old car collision sound');
assert.equal(audio.kart.collisionSource, undefined, 'switch must not replay earlier collisions of new car');
audio.update(1, row, 2.84, true, false);
assert.ok(audio.kart.collisionSource?.started);
assert.equal(audio.counts.collisions, 3);
audio.disable();
assert.ok(sources.every(s => s.stopped || s.disconnected), 'mute clears collision sources too');
console.log('PASS native audio: one watched kart, pause/seek/mute/finish, burst edge, replay speed, wall/car event sources, cooldown and switching');
`;
const result = await build({ stdin: { contents: source, resolveDir: here, sourcefile: 'audio-check.js' },
  bundle: true, write: false, platform: 'node', format: 'cjs', logLevel: 'warning',
  plugins: [{ name: 'native-audio-check', setup(b) {
    b.onResolve({ filter: /^@game\/generated\// }, args => ({ path: args.path, namespace: 'audio-ops' }));
    b.onLoad({ filter: /.*/, namespace: 'audio-ops' }, () => ({ contents:
      'export const Q9 = () => {}, he = () => {}, spectatorAudioLoadOps = {}; export const w4 = (s, v) => { s.loop = v; };' }));
    b.onResolve({ filter: /^@game\// }, args => ({ path: path.join(client, 'src', args.path.slice(6)) }));
  } }] });
const requireHere = createRequire(import.meta.url);
vm.runInNewContext(result.outputFiles[0].text,
  { require: requireHere, console, document: { hidden: false } }, { filename: 'native-audio-check.cjs' });
