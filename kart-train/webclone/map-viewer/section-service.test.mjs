import test from 'node:test';
import assert from 'node:assert/strict';
import { createEventHub, createSharedResourceService, createMapController } from './section-service.mjs';
import { createMapViewer, mountTrackPicker } from './map-viewer.mjs';

const deferred = () => {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
};
const tick = () => new Promise(resolve => setImmediate(resolve));
function harness(load = async () => {}, resources = createSharedResourceService(async version => ({ version }))) {
  const log = [], sessions = [], events = [];
  const controller = createMapController({ resources, root: {}, createSession: ({ signal, emit }) => {
    const session = { track: null, disposed: 0,
      async load({ track }) { this.track = track; log.push(`load:${track}`); await load(track, signal, emit); },
      dispose() { this.disposed++; log.push(`dispose:${this.track}`); },
      report() { return { track: this.track, stage: 'ready', issues: [] }; },
      state() { return { track: this.track, sectionCount: 3, ready: true }; },
      snapshot() { return { track: this.track }; }, collisionSource: index => ({ index }),
      selectSection(id) { emit('sectionchange', { sectionId: id }); return true; },
      overview() {}, focus() {},
    };
    sessions.push(session); return session;
  } });
  controller.on('*', event => events.push(event));
  return { controller, log, sessions, events };
}

test('shared preparation deduplicates work, separates versions and fans out isolated progress', async () => {
  const gate = deferred(), calls = [], first = [], second = [];
  const resources = createSharedResourceService(async (version, publish) => {
    calls.push(version); publish({ bytes: [1] }); await gate.promise; return { version };
  });
  const a = resources.prepare({ onProgress: event => { first.push(event); event.bytes.push(9); } });
  const b = resources.prepare({ onProgress: event => second.push(event) });
  const c = resources.prepare({ version: 'p3543' });
  assert.equal(resources.state(), 'loading');
  await tick(); gate.resolve();
  const [one, two, other] = await Promise.all([a, b, c]);
  assert.equal(one, two); assert.notEqual(one, other);
  assert.deepEqual(calls, ['p3553', 'p3543']);
  assert.deepEqual(second, [{ bytes: [1] }]); assert.equal(first.length, 1);
  assert.equal(resources.state(), 'ready');
  assert.equal(await resources.prepare(), one);
});

test('resource failure evicts only failed preparation and can retry', async () => {
  let count = 0;
  const resources = createSharedResourceService(async () => { if (++count === 1) throw new Error('offline'); return 7; });
  await assert.rejects(resources.prepare(), /offline/);
  assert.equal(resources.state(), 'idle'); assert.equal(await resources.prepare(), 7);
});

test('events isolate subscribers and support unsubscribe, abort and teardown', () => {
  const failures = [], received = [], abort = new AbortController();
  const hub = createEventHub(error => failures.push(error.message));
  hub.on('select', event => { event.point.push(8); throw new Error('consumer'); });
  const off = hub.on('*', event => received.push(event), { signal: abort.signal });
  hub.emit('select', { point: [1] });
  assert.deepEqual(received, [{ point: [1], type: 'select' }]);
  assert.deepEqual(failures, ['consumer']);
  off(); off(); hub.emit('other'); assert.equal(received.length, 1);
  hub.on('*', event => received.push(event), { signal: abort.signal }); abort.abort();
  hub.emit('other'); assert.equal(received.length, 1);
  hub.clear(); hub.emit('select', { point: [] }); assert.equal(failures.length, 1);
});

test('switch disposes old session before loading new; selection and snapshots use active session', async () => {
  const { controller, log, events, sessions } = harness();
  assert.equal(controller.selectSection('x'), false);
  await controller.load('beach'); await controller.load('beach');
  assert.equal(sessions.length, 1);
  assert.equal(controller.selectSection('S003'), true);
  assert.ok(events.some(e => e.type === 'sectionchange' && e.sectionId === 'S003'));
  await controller.load('mine');
  assert.deepEqual(log, ['load:beach', 'dispose:beach', 'load:mine']);
  assert.equal(controller.state().track, 'mine'); assert.deepEqual(controller.snapshot(), { track: 'mine' });
  assert.deepEqual(controller.collisionSource(2), { index: 2 });
  assert.equal(events.find(e => e.type === 'unload').track, 'beach');
  const report = controller.report(); report.issues.push('external'); assert.deepEqual(controller.report().issues, []);
  await controller.dispose(); assert.ok(sessions.every(s => s.disposed === 1));
});

test('latest load wins and stale scene events do not escape', async () => {
  const started = deferred(), finish = deferred();
  const { controller, sessions, events, log } = harness(async (id, signal, emit) => {
    if (id === 'slow') { started.resolve(); await finish.promise; assert.equal(signal.aborted, true); emit('stale'); }
  });
  const a = controller.load('slow'); const rejected = assert.rejects(a, { name: 'AbortError' });
  await started.promise;
  const b = controller.load('latest'); finish.resolve();
  await Promise.all([rejected, b]);
  assert.equal(controller.state().track, 'latest'); assert.equal(sessions[0].disposed, 1);
  assert.deepEqual(log, ['load:slow', 'dispose:slow', 'load:latest']);
  assert.ok(!events.some(e => e.type === 'stale' || (e.type === 'error')));
  await controller.dispose();
});

test('clear cancels resource wait immediately without cancelling shared cache', async () => {
  const ready = deferred(); let sessions = 0;
  const resources = createSharedResourceService(() => ready.promise);
  const controller = createMapController({ resources, root: {}, createSession() { sessions++; throw new Error('not expected'); } });
  const loading = controller.load('one'); const rejected = assert.rejects(loading, { name: 'AbortError' });
  await tick(); await controller.clear(); await rejected;
  assert.equal(controller.state().phase, 'waiting'); assert.equal(sessions, 0);
  ready.resolve({ cached: true }); assert.deepEqual(await resources.prepare(), { cached: true });
  await controller.dispose();
});

test('clear releases session and permits reload, dispose is idempotent and final', async () => {
  const { controller, sessions, events } = harness();
  await controller.load('one'); await controller.clear();
  assert.equal(controller.state().phase, 'waiting'); assert.equal(controller.snapshot(), null);
  assert.equal(controller.report().track, null); assert.equal(controller.selectSection('S001'), false);
  assert.ok(events.some(e => e.type === 'clear'));
  await controller.load('two');
  const first = controller.dispose(), second = controller.dispose(); assert.equal(first, second);
  await first;
  assert.equal(controller.state().phase, 'disposed'); assert.ok(sessions.every(s => s.disposed === 1));
  await assert.rejects(controller.load('three'), /disposed/);
});

test('load immediately after clear reloads even when requesting the previous track', async () => {
  const { controller, sessions } = harness();
  await controller.load('same');
  const clearing = controller.clear(), loading = controller.load('same');
  await Promise.all([clearing, loading]);
  assert.equal(sessions.length, 2); assert.equal(sessions[0].disposed, 1);
  assert.equal(controller.state().ready, true);
  await controller.dispose();
});

test('load failure disposes partial scene, reports error and permits retry', async () => {
  let attempts = 0;
  const { controller, sessions, events } = harness(async () => { if (++attempts === 1) throw new Error('missing model'); });
  await assert.rejects(controller.load('one'), /missing model/);
  assert.equal(controller.state().phase, 'error'); assert.equal(sessions[0].disposed, 1);
  assert.equal(controller.report().issues[0].severity, 'fatal');
  assert.equal(events.filter(e => e.type === 'error').length, 1);
  await controller.load('one'); assert.equal(controller.state().ready, true);
  await controller.dispose();
});

test('controller instances share resources while keeping selection and lifetime independent', async () => {
  let preparations = 0;
  const resources = createSharedResourceService(async () => { preparations++; return {}; });
  const a = harness(undefined, resources), b = harness(undefined, resources);
  await Promise.all([a.controller.load('one'), b.controller.load('two')]);
  a.controller.selectSection('S001');
  assert.equal(preparations, 1);
  assert.equal(b.events.some(e => e.type === 'sectionchange'), false);
  await a.controller.dispose(); assert.equal(b.controller.state().ready, true);
  await b.controller.dispose();
});

test('public API stays lazy, validates host and releases viewport ownership on dispose', async () => {
  assert.equal(typeof mountTrackPicker, 'function');
  assert.throws(() => createMapViewer({ root: {} }), /DOM template/);
  const viewport = {}, root = { querySelector: () => viewport };
  const first = createMapViewer({ root });
  assert.equal(first.state().phase, 'waiting');
  assert.throws(() => createMapViewer({ root: { querySelector: () => viewport } }), /already has a controller/);
  await first.dispose();
  const replacement = createMapViewer({ root });
  await replacement.dispose(); // No native imports, network or DOM mutations needed.
});
