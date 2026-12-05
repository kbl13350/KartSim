import { selectViewerTrack } from './picker-test-helpers.mjs';
// Actual native Christmas ice model: no use of the incompatible base-model JSON.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const { chromium } = createRequire(path.join(root, '.cache/map-viewer-test/package.json'))('playwright');
const output = path.join(root, '.cache/map-viewer/evidence');
mkdirSync(output, { recursive: true });
const base = process.env.VIEWER_URL || 'http://127.0.0.1:8799/';
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH ||
  'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1 });
const errors = [], failed = [];
page.on('pageerror', e => errors.push(e.message));
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
page.on('requestfailed', r => failed.push(`${r.url()} ${r.failure()?.errorText}`));
const state = () => page.evaluate(() => window.__sectionViewer.state());
const settle = () => page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
const select = async id => {
  await page.locator(`[data-segment="ice_I01:${id}"]`).click();
  await settle();
};
const snapshot = async name => {
  await settle();
  await page.screenshot({ path: path.join(output, `ice_I01-${name}.png`) });
};
async function ready(track) {
  await page.waitForFunction(track => window.__sectionViewerError ||
    (window.__sectionViewer?.state().track === track && window.__sectionViewer.state().renderedFrames > 0),
  track, { timeout: 180000 });
  assert.equal(await page.evaluate(() => window.__sectionViewerError), undefined);
}
try {
  await page.goto(new URL('?track=ice_I01', base).href, { waitUntil: 'domcontentloaded' });
  await ready('ice_I01');
  const initial = await state();
  assert.equal(initial.sectionCount, 33);
  assert.equal(initial.reachableSectionCount, 33);
  assert.equal(initial.roadTriangles, 2446);
  assert.equal(initial.lapTarget, 3);
  assert.equal(initial.topologyEdgeCount, 33);
  assert.deepEqual(initial.finalEdges, []);
  assert.ok(initial.nativeGameTriangles > 1000);
  assert.match(initial.modelPath, /track_xmas\.1s$/);
  assert.equal(initial.provenance.modelPath, initial.modelPath);
  assert.equal(initial.provenance.source, 'runtime');
  assert.equal(initial.provenance.variant, 'xmas');
  assert.match(initial.provenance.sha256, /^[0-9a-f]{64}$/);
  assert.match(await page.locator('#model-source').innerText(), /圣诞版.*运行时分段/);
  assert.equal(await page.locator('#slice').isChecked(), false);
  await snapshot('overview');
  const request = await (await page.request.get(new URL('api/sections?track=ice_I01', base).href)).json();
  assert.deepEqual(request, { track: 'ice_I01', source: 'runtime' });
  const reference = await page.evaluate(() => window.__sectionViewer.snapshot());
  assert.equal(reference.surfacePartition.exactOwnership, false);
  assert.equal(reference.surfacePartition.method, 'runtime-gate-clipped');
  const drawn = await page.locator('.topology-edge').evaluateAll(items => items.map(item => ({
    from: item.dataset.from, to: item.dataset.to, final: item.dataset.final === 'true',
  })));
  assert.deepEqual(drawn, reference.edges.map(e => ({ from: e.from, to: e.to, final: e.gate.final })));
  assert.equal(await page.locator('.topology-edge.back').count(), 1);
  // Visit all sections with instant camera motion, then explicitly test animated input below.
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const rows = [];
  for (const segment of reference.segments) {
    await select(segment.id.split(':').at(-1));
    const s = await state();
    assert.equal(s.selected, segment.id);
    assert.equal(s.selectedFrameCount, segment.frames3d.length);
    assert.equal(s.selectedReachable, true);
    assert.equal(s.selectedEndpointCapped, false);
    assert.equal(s.selectedAfterFinal, false);
    assert.ok(s.selectedTriangleCount > 0 && s.selectedSurfaceArea > 0, `${segment.id}: local highlight`);
    assert.ok([...s.camera, ...s.target].every(Number.isFinite));
    assert.equal(await page.locator(`[data-node="${segment.id}"]`).getAttribute('aria-current'), 'true');
    rows.push({ id: segment.id, triangleCount: s.selectedTriangleCount, area: s.selectedSurfaceArea });
  }
  await page.getByRole('button', { name: '下一段', exact: true }).click();
  assert.equal((await state()).selected, 'ice_I01:S001', 'actual loop closes S033 → S001');
  await page.getByRole('button', { name: '上一段', exact: true }).click();
  assert.equal((await state()).selected, 'ice_I01:S033');
  assert.equal(await page.locator('#route-note').isVisible(), false, 'gate name end is not an explicit final');
  await select('S013');
  await page.locator('#slice').check();
  await page.waitForFunction(() => window.__sectionViewer.state().sliceActive);
  await snapshot('cave-S013-sliced');
  await select('S022');
  await snapshot('cave-exit-S022');
  await select('S025');
  await page.locator('#slice').uncheck();
  await snapshot('ice-field-S025');
  await page.locator('#search').fill('S013');
  assert.equal(await page.locator('.section-row:visible').count(), 1);
  await select('S013');
  await page.locator('#search').fill('');
  await page.locator('#slice').check();
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  const active = await page.evaluate(() => {
    document.querySelector('[data-node="ice_I01:S014"]').dispatchEvent(new MouseEvent('click', { bubbles: true }));
    return window.__sectionViewer.state().cameraTransitionActive;
  });
  assert.equal(active, true);
  await settle();
  assert.equal((await state()).selected, 'ice_I01:S014');
  await page.locator('#scenery').uncheck();
  await page.waitForFunction(() => window.__sectionViewer.state().nativeGameTriangles === 0);
  await page.locator('#colors').uncheck();
  await page.locator('#colors').check();
  await page.locator('#scenery').check();
  await selectViewerTrack(page, 'beach_R04');
  await ready('beach_R04');
  assert.equal((await state()).sectionCount, 53);
  assert.notEqual((await state()).provenance.source, 'runtime');
  await selectViewerTrack(page, 'ice_I01');
  await ready('ice_I01');
  assert.equal((await state()).sectionCount, 33);
  assert.equal((await state()).provenance.sha256, initial.provenance.sha256);
  await page.setViewportSize({ width: 1100, height: 800 });
  await select('S013');
  await page.locator('#slice').check();
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  assert.deepEqual(errors, []);
  assert.deepEqual(failed, []);
  // Optional regression against the untouched reference checkout, never modify it.
  if (process.env.REFERENCE_ROOT) {
    const raw = readFileSync(path.join(process.env.REFERENCE_ROOT, 'webclone/rl/section-visualizer/ice_I01.json'));
    assert.equal(createHash('sha256').update(raw).digest('hex'),
      '3c83b534cbc71dc8a1fb7b517e65cc7f557b2aca16e5d8629e8ac1401b42c43e');
    assert.equal(JSON.parse(raw.toString('utf8').replace(/^\uFEFF/, '')).segments.length, 32);
  }
  writeFileSync(path.join(output, 'ice_I01-audit.json'), JSON.stringify({ initial, rows, errors, failed }, null, 2));
  console.log(JSON.stringify({ status: 'passed', checks: ['native-xmas-model', 'matching-runtime-route',
    '33-nonempty-highlights', 'actual-3-lap-closure', 'no-inferred-final', 'topology-sync', 'cave-slice',
    'animated-selection', 'search', 'toggles', 'map-switch-both-ways', 'resize', 'no-browser-errors'],
  initial, screenshots: output }, null, 2));
} catch (error) {
  await page.screenshot({ path: path.join(output, 'ice-failure.png') }).catch(() => {});
  console.error((await page.locator('body').innerText()).slice(0, 2600), errors, failed);
  throw error;
} finally {
  await browser.close();
}
