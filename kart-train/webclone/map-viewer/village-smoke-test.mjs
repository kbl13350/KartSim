import { selectViewerTrack } from './picker-test-helpers.mjs';
// Real game/browser regression for the second map; dependencies stay in this worktree.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildSectionSurface } from './section-surface.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const { chromium } = createRequire(path.join(root, '.cache/map-viewer-test/package.json'))('playwright');
const output = path.join(root, '.cache/map-viewer/evidence');
mkdirSync(output, { recursive: true });
const base = process.env.VIEWER_URL || 'http://127.0.0.1:8799/';
const browser = await chromium.launch({
  executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true,
});
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1 });
const errors = [], failed = [];
page.on('pageerror', e => errors.push(e.message));
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
page.on('requestfailed', r => failed.push(`${r.url()} ${r.failure()?.errorText}`));
const state = () => page.evaluate(() => window.__sectionViewer.state());
async function ready(track) {
  await page.waitForFunction(track => window.__sectionViewerError ||
    (window.__sectionViewer?.state().track === track && window.__sectionViewer.state().renderedFrames > 0), track,
  { timeout: 180000 });
  assert.equal(await page.evaluate(() => window.__sectionViewerError), undefined);
}
try {
  await page.goto(new URL('?track=village_R01', base).href, { waitUntil: 'domcontentloaded' });
  await ready('village_R01');
  const initial = await state();
  assert.equal(initial.sectionCount, 61);
  assert.equal(initial.roadTriangles, 1180);
  assert.ok(initial.nativeGameTriangles > 1000, 'Render real textured village geometry');
  assert.equal(await page.title(), 'village_R01 · 3D 分段查看器');
  assert.equal(await page.locator('#mapPickerOpen').getAttribute('data-track'), 'village_R01');
  assert.equal(await page.locator('#slice').isChecked(), false, 'Keep village buildings intact by default');
  assert.equal(await page.locator('.section-row').count(), 61);
  await page.screenshot({ path: path.join(output, 'village_R01-overview.png') });
  const reference = await (await page.request.get(new URL('api/sections?track=village_R01', base).href)).json();
  const extended = [];
  for (const segment of reference.segments) {
    await page.locator(`[data-segment="${segment.id}"]`).click();
    const data = await state();
    assert.equal(data.selected, segment.id);
    assert.equal(data.selectedFrameCount, segment.frames3d.length);
    assert.ok(data.selectedSurfaceArea > 0 && data.selectedTriangleCount > 0, `${segment.id} needs a highlighted surface`);
    assert.ok([...data.camera, ...data.target].every(Number.isFinite));
    assert.ok(data.selectedSurfaceBounds.max[1] - data.selectedSurfaceBounds.min[1] < 30, 'Do not color distant floors');
    assert.equal(data.selectedGuideExtended, reference.surfacePartition.gateTailEstimates.includes(segment.id));
    assert.equal(await page.locator('#selection-note').isVisible(), data.selectedGuideExtended);
    if (data.selectedGuideExtended) {
      extended.push(segment.id);
      const gate = segment.exitGates[0].gate;
      const center = [0, 2].map(k => (Math.min(...gate.triangles3d.map(p => p[k])) + Math.max(...gate.triangles3d.map(p => p[k]))) / 2);
      assert.ok([0, 2].every((k, i) => center[i] >= data.selectedSurfaceBounds.min[k] - 2 &&
        center[i] <= data.selectedSurfaceBounds.max[k] + 2), `${segment.id}: highlight must reach the distant exit`);
    }
  }
  assert.equal(extended.length, 3);
  await page.locator('[data-segment="village_R01:S061"]').click();
  await page.getByRole('button', { name: '下一段', exact: true }).click();
  assert.equal((await state()).selected, 'village_R01:S001');
  await page.getByRole('button', { name: '上一段', exact: true }).click();
  assert.equal((await state()).selected, 'village_R01:S061');
  await page.locator('#search').fill('S010');
  assert.equal(await page.locator('.section-row:visible').count(), 1);
  await page.locator('[data-segment="village_R01:S010"]').click();
  await page.locator('#search').fill('');
  await page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
  await page.screenshot({ path: path.join(output, 'village_R01-section-S010.png') });
  await page.locator('[data-segment="village_R01:S019"]').click();
  const ramp = await state();
  assert.ok(ramp.selectedSurfaceBounds.max[1] - ramp.selectedSurfaceBounds.min[1] > 19);
  await page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
  await page.screenshot({ path: path.join(output, 'village_R01-ramp-S019.png') });
  await page.locator('[data-segment="village_R01:S034"]').click();
  assert.ok((await state()).selectedSurfaceBounds.max[2] - (await state()).selectedSurfaceBounds.min[2] > 100,
    'The 0.93 m native sample must not truncate its gate-bounded highway interval');
  await page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
  await page.screenshot({ path: path.join(output, 'village_R01-tail-S034.png') });
  // Select S011 by hitting its clipped physical road from the neighboring S010 view.
  await page.locator('[data-segment="village_R01:S010"]').click();
  await page.locator('#scenery').uncheck();
  await page.waitForFunction(() => window.__sectionViewer.state().nativeGameTriangles === 0);
  const vec = ([x, y, z]) => ({ x, y, z });
  const cross = (a, b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
  const sub = (a, b) => a.map((v, k) => v - b[k]);
  const norm = a => a.map(v => v / Math.hypot(...a));
  const dot = (a, b) => a.reduce((sum, n, k) => sum + n * b[k], 0);
  const triangles = reference.surfacePartition.patches.map(({ vertices3d: [a, b, c] }) =>
    ({ a: vec(a), b: vec(b), c: vec(c), normal: vec(norm(cross(sub(b, a), sub(c, a)))) }));
  const targetId = 'village_R01:S011';
  const target = buildSectionSurface(reference.segments.find(s => s.id === targetId), triangles);
  await page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
  const pose = await state(), rect = await page.locator('#viewport canvas').boundingBox();
  const forward = norm(sub(pose.target, pose.camera)), right = norm(cross(forward, [0, 1, 0])), up = cross(right, forward);
  let picked = false;
  for (const patch of target.patches) {
    const center = [0, 1, 2].map(k => patch.vertices3d.reduce((sum, p) => sum + p[k], 0) / patch.vertices3d.length);
    const delta = sub(center, pose.camera), distance = dot(delta, forward), tangent = Math.tan(pose.cameraFov * Math.PI / 360);
    const x = dot(delta, right) / (distance * tangent * pose.cameraAspect), y = dot(delta, up) / (distance * tangent);
    if (distance <= 0 || Math.abs(x) > .9 || Math.abs(y) > .85) continue;
    await page.mouse.click(rect.x + (x + 1) / 2 * rect.width, rect.y + (1 - y) / 2 * rect.height);
    if ((await state()).selected === targetId) { picked = true; break; }
  }
  assert.ok(picked, 'Click a neighboring village road interval');
  await page.locator('#colors').uncheck();
  await page.locator('#gates').uncheck();
  await page.locator('#slice').uncheck();
  assert.equal((await state()).sliceActive, false);
  await page.locator('#scenery').check();
  await page.locator('#colors').check();
  await page.locator('#gates').check();
  await page.locator('#slice').check();
  // Use the actual UI map selector both ways; no stale road, count, or map identity.
  await selectViewerTrack(page, 'beach_R04');
  await page.waitForURL('**/?track=beach_R04');
  await ready('beach_R04');
  assert.equal((await state()).sectionCount, 53);
  assert.equal((await state()).roadTriangles, 1704);
  assert.notEqual((await state()).provenance.sha256, initial.provenance.sha256);
  await selectViewerTrack(page, 'village_R01');
  await page.waitForURL('**/?track=village_R01');
  await ready('village_R01');
  assert.equal((await state()).sectionCount, 61);
  await page.setViewportSize({ width: 1100, height: 800 });
  await page.waitForTimeout(400);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  assert.deepEqual(errors, []);
  assert.deepEqual(failed, []);
  console.log(JSON.stringify({ status: 'passed', checks: ['native-village-render', '61-highlighted-sections',
    '3d-reference-parity', 'gate-tail-completion', 'slope-height', 'real-prev-next-lap', 'search', 'road-click',
    'toggles', 'map-switch-both-ways', 'resize', 'no-browser-errors'], extended, state: await state(), screenshots: output }, null, 2));
} catch (error) {
  await page.screenshot({ path: path.join(output, 'village-failure.png') }).catch(() => {});
  console.error((await page.locator('body').innerText()).slice(0, 2400), errors, failed);
  throw error;
} finally {
  await browser.close();
}
