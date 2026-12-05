// A slow/backgrounded browser used to exhaust the map-wide five-second timer
// and cache unrefined floor estimates for S039–S044. Exercise the real page
// under CPU throttling, including initial surface estimation and wall refinement.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const { chromium } = createRequire(path.join(root, '.cache/map-viewer-test/package.json'))('playwright');
const output = path.join(root, '.cache/map-viewer/evidence/tomb_R01-tail-budget');
mkdirSync(output, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH ||
  'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
const page = await browser.newPage({ viewport: { width: 1680, height: 1000 }, reducedMotion: 'reduce' });
const errors = [], failures = [], checked = [], tail = [];
page.on('pageerror', e => errors.push(e.message));
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
page.on('requestfailed', r => failures.push(`${r.url()} ${r.failure()?.errorText}`));
const cdp = await page.context().newCDPSession(page);
const state = () => page.evaluate(() => __sectionViewer.state());
async function select(id) {
  await page.locator(`[data-segment="${id}"]`).click();
  await page.waitForFunction(() => !__sectionViewer.state().cameraTransitionActive);
  return state();
}
// Measured collision-wall envelopes for both bends and the narrow finish lane.
// These check the full retained extents/area, independently of guide support.
const shapes = {
  S039: [1115.4911, [298.8637, -144.7849], [350.0286, -108.0401]],
  S040: [1134.3674, [278.0401, -179.5064], [316.0186, -128.1167]],
  S041: [2658.4963, [278.04, -278.7848], [301.9624, -179.5025]],
  S042: [994.6408, [278.0418, -320.3624], [301.9624, -278.7841]],
  S043: [461.0989, [278.0401, -330.0001], [301.9618, -320.36]],
  S044: [226.7913, [278.0399, -339.4811], [301.9601, -329.9999]],
};
try {
  await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 });
  await page.goto(new URL('?track=tomb_R01', process.env.VIEWER_URL || 'http://127.0.0.1:8799/').href);
  await page.waitForFunction(() => window.__sectionViewerError || window.__sectionViewer?.state().renderedFrames > 0,
    null, { timeout: 240000 });
  assert.equal(await page.evaluate(() => window.__sectionViewerError), undefined);
  const snapshot = await page.evaluate(() => __sectionViewer.snapshot({ includeCollision: true }));
  const started = Date.now();
  await page.locator('#walls').check();
  await page.waitForFunction(() => __sectionViewer.state().wallConstraintsEnabled &&
    !__sectionViewer.state().wallConstraintsComputing, null, { timeout: 120000 });
  const wallComputationMs = Date.now() - started;
  // Allow regular-speed rendering/inspection after stressing both estimators.
  await cdp.send('Emulation.setCPUThrottlingRate', { rate: 1 });
  for (const segment of snapshot.segments) {
    const after = await select(segment.id);
    assert.equal(after.selectedSurfaceSkipped, null, `${segment.id}: base solver completed`);
    assert.equal(after.selectedWallSkipped, null, `${segment.id}: wall solver completed`);
    assert.ok(after.selectedSurfaceArea > 0);
    assert.deepEqual(after.selectedWallCoverageAudit.issues, []);
    checked.push({ id: segment.id, area: after.selectedSurfaceArea, before: after.selectedBeforeWallArea,
      bounds: after.selectedSurfaceBounds, sources: after.selectedSourceTriangles });
  }
  for (const [label, [area, min, max]] of Object.entries(shapes)) {
    const after = await select(`tomb_R01:${label}`);
    assert.ok(Math.abs(after.selectedSurfaceArea - area) < .1, `${label}: refined area, not fallback`);
    for (const [i, axis] of [0, 2].entries()) {
      assert.ok(Math.abs(after.selectedSurfaceBounds.min[axis] - min[i]) < .02, `${label}: min extent`);
      assert.ok(Math.abs(after.selectedSurfaceBounds.max[axis] - max[i]) < .02, `${label}: max extent`);
    }
    await page.locator('#colors').uncheck();
    await page.screenshot({ path: path.join(output, `${label}-fixed.png`) });
    tail.push({ id: after.selected, area: after.selectedSurfaceArea, bounds: after.selectedSurfaceBounds });
  }
  await page.locator('#walls').uncheck();
  for (const row of checked) {
    const restored = await select(row.id);
    assert.equal(restored.selectedSurfaceArea, row.before, `${row.id}: original coverage restored`);
  }
  await page.locator('#walls').check();
  for (const row of checked.slice(-7)) {
    const after = await select(row.id);
    assert.equal(after.selectedSurfaceArea, row.area, `${row.id}: cache retains completed refinement`);
    assert.deepEqual(after.selectedSurfaceBounds, row.bounds);
    assert.deepEqual(after.selectedSourceTriangles, row.sources);
  }
  assert.deepEqual(await page.evaluate(() => __sectionViewer.snapshot({ includeCollision: true })), snapshot);
  assert.deepEqual(errors, []); assert.deepEqual(failures, []);
  const result = { passed: true, cpuRate: 4, wallComputationMs, checked: checked.length, tail,
    restored: checked.length, collisionAndRouteUnchanged: true, errors, failures };
  writeFileSync(path.join(output, 'audit.json'), JSON.stringify(result, null, 2));
  console.log(JSON.stringify(result));
} finally { await browser.close(); }
