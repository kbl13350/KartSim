// Check the loading boundary, not a catalog-wide map audit.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const { chromium } = createRequire(path.join(root, '.cache/map-viewer-test/package.json'))('playwright');
const output = path.join(root, '.cache/map-viewer/evidence');
mkdirSync(output, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH ||
  'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' });
const base = new URL('/', process.env.VIEWER_URL || 'http://127.0.0.1:8799/').href;
const errors = [], failures = [];
context.on('page', page => {
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
  page.on('requestfailed', request => failures.push(`${request.url()} ${request.failure()?.errorText}`));
});
const instrument = () => {
  window.__webglContexts = 0;
  const original = HTMLCanvasElement.prototype.getContext;
  HTMLCanvasElement.prototype.getContext = function(type, ...args) {
    if (/^webgl/.test(type)) window.__webglContexts++;
    return original.call(this, type, ...args);
  };
};
const state = page => page.evaluate(() => ({ ...window.__sectionViewerStartup(),
  webglContexts: window.__webglContexts, canvasCount: document.querySelectorAll('#viewport canvas').length,
  viewerReady: !!window.__sectionViewer, sections: document.querySelectorAll('[data-segment]').length }));
const catalogReady = page => page.waitForFunction(() => window.__sectionViewerStartup?.().catalogReady,
  null, { timeout: 180000 });
const assertNoScene = value => {
  assert.equal(value.viewerStarted, false); assert.equal(value.track, null);
  assert.equal(value.webglContexts, 0); assert.equal(value.canvasCount, 0);
  assert.equal(value.viewerReady, false); assert.equal(value.sections, 0);
};
try {
  const page = await context.newPage(), requests = [];
  page.on('request', request => requests.push(new URL(request.url()).pathname));
  await page.addInitScript(instrument);
  await page.addInitScript(() => {
    const callbacks = [];
    window.requestIdleCallback = callback => { callbacks.push(callback); return callbacks.length; };
    window.__runViewerIdle = () => callbacks.splice(0).forEach(callback => callback({ didTimeout: false, timeRemaining: () => 40 }));
  });
  await page.goto(base);
  await page.waitForFunction(() => window.__sectionViewerStartup);
  const initial = await state(page);
  assertNoScene(initial); assert.equal(initial.resources, 'idle');
  // A tiny shared API chunk is eager; discovery and game scene code remain lazy.
  assert.ok(!requests.some(url => /^\/chunks\/(viewer|viewer-resources)-/i.test(url) || url.startsWith('/p3553/') || url.startsWith('/api/sections')));
  assert.equal(await page.locator('#load-title').innerText(), '请选择要查看的赛道');
  await page.evaluate(() => window.__runViewerIdle());
  await catalogReady(page);
  const afterIdle = await state(page);
  assertNoScene(afterIdle); assert.equal(afterIdle.resources, 'ready');
  assert.ok(!requests.some(url => /^\/chunks\/viewer-[A-Z0-9]+\.js$/i.test(url) || url.startsWith('/api/sections')));
  await page.screenshot({ path: path.join(output, 'viewer-waiting-for-map.png') });
  await page.locator('#choose-map').click();
  assert.equal(await page.locator('#mapPickerConfirm').isDisabled(), true);
  await page.locator('#mapPickerSearch').fill('village_R03');
  await page.locator('[data-picker-track="village_R03"]').click();
  assertNoScene(await state(page));
  await page.locator('#mapPickerCancel').click();
  assertNoScene(await state(page));
  assert.equal(new URL(page.url()).search, '');
  await page.locator('#mapPickerOpen').click();
  assert.equal(await page.locator('#mapPickerConfirm').isDisabled(), true);
  await page.locator('#mapPickerSearch').fill('village_R03');
  await page.locator('[data-picker-track="village_R03"]').click();
  await page.locator('#mapPickerConfirm').click();
  await page.waitForFunction(() => window.__sectionViewerError ||
    (window.__sectionViewer?.state().renderedFrames > 0), null, { timeout: 240000 });
  assert.equal(await page.evaluate(() => window.__sectionViewerError), undefined);
  const afterConfirm = await state(page);
  assert.equal(afterConfirm.phase, 'ready'); assert.equal(afterConfirm.track, 'village_R03');
  assert.equal(afterConfirm.webglContexts, 1); assert.equal(afterConfirm.canvasCount, 1);
  assert.equal(afterConfirm.sections, 68);
  assert.equal(new URL(page.url()).searchParams.get('track'), 'village_R03');
  assert.equal(requests.filter(url => url === '/api/sections').length, 1);
  assert.equal(requests.filter(url => url === '/').length, 1, 'First choice reuses this page and shared resources');
  assert.equal(requests.filter(url => /\/viewer-resources-[^/]+\.js$/.test(url)).length, 1);
  await page.screenshot({ path: path.join(output, 'viewer-loaded-after-selection.png') });
  await page.close();

  // Clicking before the idle callback runs must start preparation immediately,
  // share one promise and still not instantiate a scene just for opening the picker.
  const early = await context.newPage(), earlyRequests = [];
  early.on('request', request => earlyRequests.push(new URL(request.url()).pathname));
  await early.addInitScript(instrument);
  await early.addInitScript(() => { window.requestIdleCallback = () => 1; });
  await early.goto(base);
  await early.locator('#choose-map').dblclick();
  await early.locator('#mapPickerDialog').waitFor({ state: 'visible', timeout: 180000 });
  assertNoScene(await state(early));
  assert.equal(earlyRequests.filter(url => /\/viewer-resources-[^/]+\.js$/.test(url)).length, 1);
  await early.locator('#mapPickerCancel').click();
  await early.close();

  const fallback = await context.newPage();
  await fallback.addInitScript(instrument);
  await fallback.addInitScript(() => { delete window.requestIdleCallback; });
  await fallback.goto(base);
  await catalogReady(fallback);
  assertNoScene(await state(fallback));
  await fallback.close();

  const retry = await context.newPage();
  let manifestRequests = 0;
  await retry.addInitScript(instrument);
  await retry.route('**/__p3553/resources', route => {
    manifestRequests++;
    return manifestRequests === 1 ? route.fulfill({ status: 200, contentType: 'application/json', body: '{}' }) : route.continue();
  });
  await retry.goto(base);
  await retry.waitForFunction(() => window.__sectionViewerStartup?.().resources === 'error', null, { timeout: 180000 });
  assertNoScene(await state(retry));
  assert.ok(await retry.locator('#choose-map').isEnabled());
  await retry.locator('#choose-map').click();
  await retry.locator('#mapPickerDialog').waitFor({ state: 'visible', timeout: 180000 });
  assertNoScene(await state(retry));
  assert.equal(manifestRequests, 2);
  await retry.locator('#mapPickerCancel').click();
  assert.equal(await retry.locator('#load-title').innerText(), '请选择要查看的赛道');
  assert.equal((await state(retry)).error, null);
  await retry.close();
  assert.deepEqual(errors, []); assert.deepEqual(failures, []);
  const result = { passed: true, initial, afterIdle, afterConfirm,
    sectionRequests: requests.filter(url => url === '/api/sections').length,
    checked: ['idle-only common preparation', 'no default scene/WebGL/sections', 'cancel does not load',
      'single map load on confirmation', 'reuse shared resources', 'early repeated picker open',
      'idle API fallback', 'shared resource failure/retry'], errors, failures };
  writeFileSync(path.join(output, 'viewer-startup-audit.json'), JSON.stringify(result, null, 2));
  console.log(JSON.stringify(result));
} finally { await browser.close(); }
