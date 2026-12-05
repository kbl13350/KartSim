// Exercise real native scenes through the public API; no catalog-wide map audit.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { selectViewerTrack } from './picker-test-helpers.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const { chromium } = createRequire(path.join(root, '.cache/map-viewer-test/package.json'))('playwright');
const output = path.join(root, '.cache/map-viewer/evidence');
mkdirSync(output, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH ||
  'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' });
const base = process.env.VIEWER_URL || 'http://127.0.0.1:8799/';
const errors = [], failures = [], requests = [];
context.on('page', page => {
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
  page.on('requestfailed', request => {
    // The test intentionally cancels one pending section request.
    if (!(request.url().includes('track=mine_R01') && /ERR_ABORTED/.test(request.failure()?.errorText)))
      failures.push(`${request.url()} ${request.failure()?.errorText}`);
  });
});
const rendered = page => page.waitForFunction(() => window.viewer.state().renderedFrames > 0, null, { timeout: 240000 });
try {
  // The actual standalone page now switches scenes without navigating or losing its shell.
  const page = await context.newPage();
  let navigations = 0;
  page.on('request', request => {
    requests.push(new URL(request.url()).pathname);
    if (request.isNavigationRequest() && request.resourceType() === 'document') navigations++;
  });
  await page.goto(new URL('?track=beach_R04', base).href);
  await page.waitForFunction(() => window.__sectionViewer?.state().renderedFrames > 0, null, { timeout: 240000 });
  await page.evaluate(() => { window.__shellIdentity = document.querySelector('header'); });
  await selectViewerTrack(page, 'village_R03');
  await page.waitForFunction(() => window.__sectionViewer?.state().track === 'village_R03' &&
    window.__sectionViewer.state().renderedFrames > 0, null, { timeout: 240000 });
  assert.equal(navigations, 1);
  assert.equal(await page.evaluate(() => window.__shellIdentity === document.querySelector('header')), true);
  assert.equal(await page.locator('#viewport canvas').count(), 1);
  assert.equal(await page.locator('[data-segment^="beach_R04:"]').count(), 0);
  assert.equal(requests.filter(url => url === '/__p3553/resources').length, 1);
  await page.locator('[data-node="village_R03:S010"]').click();
  await page.screenshot({ path: path.join(output, 'viewer-in-place-map-switch.png') });
  await page.close();

  // Use the existing HTML template as another host, without the standalone adapter.
  const api = await context.newPage(), apiRequests = [];
  api.on('request', request => apiRequests.push(new URL(request.url()).pathname));
  await api.route('**/viewer.js', route => route.fulfill({ contentType: 'text/javascript', body: '// host supplies its own controller' }));
  await api.addInitScript(() => {
    const activeFrames = new Set(), observers = new Set(), keyListeners = new Set(), contexts = [];
    const raf = requestAnimationFrame, caf = cancelAnimationFrame;
    window.requestAnimationFrame = callback => {
      const id = raf(time => { activeFrames.delete(id); callback(time); }); activeFrames.add(id); return id;
    };
    window.cancelAnimationFrame = id => { activeFrames.delete(id); caf(id); };
    const NativeObserver = ResizeObserver;
    window.ResizeObserver = class extends NativeObserver {
      observe(...args) { observers.add(this); return super.observe(...args); }
      disconnect() { observers.delete(this); super.disconnect(); }
    };
    const add = window.addEventListener, remove = window.removeEventListener;
    window.addEventListener = function(type, fn, ...args) {
      if (type === 'keydown') keyListeners.add(fn); return add.call(this, type, fn, ...args);
    };
    window.removeEventListener = function(type, fn, ...args) {
      if (type === 'keydown') keyListeners.delete(fn); return remove.call(this, type, fn, ...args);
    };
    const getContext = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function(type, ...args) {
      const gl = getContext.call(this, type, ...args);
      if (/^webgl/.test(type) && gl && !contexts.some(item => item.gl === gl)) {
        const item = { gl, canvas: this, draws: 0, losses: 0 }; contexts.push(item);
        const extension = gl.getExtension('WEBGL_lose_context'), lose = extension.loseContext.bind(extension);
        extension.loseContext = () => { item.losses++; lose(); };
        for (const name of ['drawArrays', 'drawElements']) {
          const draw = gl[name]; gl[name] = function(...values) { item.draws++; return draw.apply(this, values); };
        }
      }
      return gl;
    };
    window.__lifecycle = () => ({ frames: activeFrames.size, observers: observers.size, keys: keyListeners.size,
      contexts: contexts.map(item => ({ connected: item.canvas.isConnected, draws: item.draws, losses: item.losses })) });
  });
  await api.goto(base);
  await api.evaluate(async () => {
    window.sdk = await import('/map-viewer.js');
    window.host = document.createElement('div');
    for (const node of [...document.body.children]) if (node.tagName !== 'SCRIPT') host.append(node);
    document.body.append(host);
    window.template = host.innerHTML;
    window.events = [];
    window.viewer = sdk.createMapViewer({ root: host });
    viewer.on('*', event => events.push(event));
    const [a, b] = await Promise.all([sdk.mapResources.prepare(), sdk.mapResources.prepare()]);
    window.sharedIdentity = a === b;
    window.sharedBaseline = __lifecycle();
    await viewer.load('beach_R04');
  });
  await rendered(api);
  // Native shared code installs one document-lifetime popup key guard. Scene
  // cleanup must return to that baseline, without removing another feature's guard.
  const baseline = await api.evaluate(() => sharedBaseline);
  assert.equal(await api.evaluate(() => sharedIdentity), true);
  await api.evaluate(async () => {
    const tracks = (await sdk.mapResources.prepare()).catalog.tracks;
    const picker = sdk.mountTrackPicker({ root: host, tracks, currentTrack: 'beach_R04', onConfirm() {} });
    picker.open(); picker.dispose();
    if (host.querySelector('#mapPickerDialog').open || host.querySelector('#mapPickerCategories').children.length)
      throw new Error('Picker teardown left an open dialog or category nodes');
    window.pickerConfirmations = 0;
    const replacement = sdk.mountTrackPicker({ root: host, tracks, currentTrack: 'beach_R04',
      onConfirm() { pickerConfirmations++; } });
    replacement.open(); host.querySelector('#mapPickerConfirm').click(); replacement.dispose();
    if (pickerConfirmations !== 1) throw new Error('Picker remount duplicated confirmation listeners');
  });
  assert.equal(apiRequests.filter(url => url === '/__p3553/resources').length, 1);
  assert.equal(await api.evaluate(() => { try { sdk.createMapViewer({ root: host }); return false; } catch { return true; } }), true);
  await api.locator('[data-segment="beach_R04:S003"]').click();
  await api.locator('[data-node="beach_R04:S004"]').click();
  await api.evaluate(() => viewer.selectSection('beach_R04:S003'));
  await api.waitForFunction(() => !viewer.state().cameraTransitionActive);
  // Keep the S003 camera but change selection, so a real road click must emit a new selection.
  await api.evaluate(() => viewer.selectSection('beach_R04:S053', { focus: false }));
  const canvas = await api.locator('#viewport canvas').boundingBox();
  for (const [x, y] of [[.5,.5],[.4,.5],[.6,.5],[.5,.6],[.5,.4],[.3,.6],[.7,.6]]) {
    await api.mouse.click(canvas.x + canvas.width*x, canvas.y + canvas.height*y);
    if (await api.evaluate(() => events.some(e => e.type === 'roadclick'))) break;
  }
  const interactionEvents = await api.evaluate(() => events.filter(e => ['sectionchange','roadclick'].includes(e.type)));
  for (const source of ['list', 'topology', 'api', 'road'])
    assert.ok(interactionEvents.some(e => e.type === 'sectionchange' && e.source === source), `Missing ${source} event`);
  assert.ok(interactionEvents.some(e => e.type === 'roadclick' && e.point.length === 3));
  const firstState = await api.evaluate(() => __lifecycle());
  assert.equal(firstState.frames, 1); assert.equal(firstState.observers, 1); assert.equal(firstState.keys, baseline.keys + 1);
  await api.evaluate(() => viewer.load('village_R03'));
  await rendered(api);
  const switched = await api.evaluate(() => __lifecycle());
  assert.equal(switched.contexts[0].connected, false); assert.equal(switched.contexts[0].losses, 1);
  assert.equal(switched.frames, 1); assert.equal(switched.observers, 1); assert.equal(switched.keys, baseline.keys + 1);
  await api.locator('#viewport canvas').focus();
  await api.locator('#next').click();
  const next = await api.evaluate(() => viewer.snapshot().segments.find(s => s.id === viewer.state().selected).successors[0]);
  await api.keyboard.press('ArrowRight');
  assert.equal(await api.evaluate(() => viewer.state().selected), next, 'One key must advance exactly one segment');
  const stoppedDraws = switched.contexts[0].draws;

  let release, intercepted;
  const hold = new Promise(resolve => { release = resolve; });
  const pending = new Promise(resolve => { intercepted = resolve; });
  await api.route('**/api/sections?track=mine_R01', async route => {
    intercepted(); await hold; await route.continue().catch(() => {});
  });
  await api.evaluate(() => { window.staleLoad = viewer.load('mine_R01').then(() => 'unexpected', error => error.name); });
  await pending;
  await api.evaluate(() => viewer.load('beach_R04'));
  release();
  assert.equal(await api.evaluate(() => staleLoad), 'AbortError');
  await rendered(api);
  assert.equal(await api.evaluate(() => viewer.state().track), 'beach_R04');
  assert.equal(await api.evaluate(() => __lifecycle().contexts[0].draws), stoppedDraws);
  assert.equal(await api.evaluate(() => events.some(e => e.type === 'loadend' && e.track === 'mine_R01')), false);
  await api.evaluate(() => viewer.clear());
  let cleared = await api.evaluate(() => ({ ...__lifecycle(), phase: viewer.state().phase,
    canvases: host.querySelectorAll('canvas').length, sections: host.querySelectorAll('[data-segment]').length }));
  assert.equal(cleared.phase, 'waiting'); assert.equal(cleared.canvases, 0); assert.equal(cleared.sections, 0);
  assert.equal(cleared.frames, 0); assert.equal(cleared.keys, baseline.keys); assert.equal(cleared.observers, 0);
  assert.ok(cleared.contexts.every(item => !item.connected && item.losses === 1));
  assert.match(await api.evaluate(() => viewer.load('missing_R999').then(() => '', e => e.message)), /CATALOG_TRACK_NOT_FOUND/);
  assert.ok(await api.evaluate(() => viewer.report().issues.some(i => i.severity === 'fatal')));
  await api.evaluate(() => viewer.load('beach_R04'));
  await rendered(api);

  // Two roots really coexist using one resource service; removing one leaves the other active.
  await api.evaluate(async () => {
    window.otherHost = document.createElement('div'); otherHost.innerHTML = template;
    otherHost.style.cssText = 'position:absolute;left:-10000px;top:0;width:1100px;height:800px';
    document.body.append(otherHost);
    window.other = sdk.createMapViewer({ root: otherHost });
    await other.load('village_R03');
    other.selectSection('village_R03:S010', { focus: false });
  });
  assert.equal(await api.evaluate(() => new Set([...document.querySelectorAll('marker')].map(m => m.id)).size), 2);
  const primarySelection = await api.evaluate(() => viewer.state().selected);
  const otherNext = await api.evaluate(() => other.snapshot().segments.find(s => s.id === other.state().selected).successors[0]);
  await api.evaluate(() => otherHost.querySelector('#next').focus({ preventScroll: true }));
  await api.keyboard.press('ArrowRight');
  assert.equal(await api.evaluate(() => viewer.state().selected), primarySelection);
  assert.equal(await api.evaluate(() => other.state().selected), otherNext);
  await api.evaluate(() => viewer.dispose());
  assert.equal(await api.evaluate(() => other.state().selected), otherNext);
  assert.equal(await api.evaluate(() => other.state().ready), true);
  assert.equal(await api.evaluate(() => viewer.load('beach_R04').then(() => false, () => true)), true);
  await api.evaluate(async () => {
    await other.dispose(); otherHost.remove();
    window.viewer = sdk.createMapViewer({ root: host });
    viewer.on('*', event => events.push(event)); await viewer.load('village_R03');
  });
  await rendered(api);
  await api.locator('[data-node="village_R03:S010"]').click();
  await api.screenshot({ path: path.join(output, 'viewer-reused-after-dispose.png') });
  await api.evaluate(() => viewer.dispose());
  const disposed = await api.evaluate(() => __lifecycle());
  assert.equal(disposed.frames, 0); assert.equal(disposed.observers, 0); assert.equal(disposed.keys, baseline.keys);
  assert.ok(disposed.contexts.every(item => !item.connected && item.losses === 1));
  assert.equal(apiRequests.filter(url => url === '/__p3553/resources').length, 1);
  assert.equal(await api.evaluate(() => events.filter(e => e.type === 'cleanupwarning').length), 0);
  assert.deepEqual(errors, []); assert.deepEqual(failures, []);
  const result = { passed: true, navigations, sharedManifestLoads: 1, realScenesDisposed: disposed.contexts.length,
    baseline, cleared, disposed, eventSources: [...new Set(interactionEvents.filter(e => e.source).map(e => e.source))],
    checked: ['in-place picker switch', 'resource deduplication', 'native render and road picking',
      'list/topology/API/road events', 'latest load wins', 'clear and retry', 'error recovery',
      'independent roots', 'dispose and remount', 'no retained canvas/RAF/keyboard/observer'], errors, failures };
  writeFileSync(path.join(output, 'viewer-lifecycle-audit.json'), JSON.stringify(result, null, 2));
  console.log(JSON.stringify(result));
} finally { await browser.close(); }
