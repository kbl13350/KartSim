// Uses Playwright installed in this worktree's ignored .cache, never the reference checkout.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildSectionSurface, surfaceArea } from './section-surface.mjs';
import { selectViewerTrack } from './picker-test-helpers.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const requireTest = createRequire(path.join(root, '.cache/map-viewer-test/package.json'));
const { chromium } = requireTest('playwright');
const output = path.join(root, '.cache/map-viewer/evidence');
mkdirSync(output, { recursive: true });
const browser = await chromium.launch({
  executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: true,
});
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1 });
const errors = [], failed = [];
page.on('pageerror', error => { errors.push(error.message); console.error('PAGE ERROR:', error.message); });
page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
page.on('requestfailed', request => failed.push(`${request.url()} ${request.failure()?.errorText}`));
const state = () => page.evaluate(() => window.__sectionViewer.state());
try {
  await page.goto(process.env.VIEWER_URL || 'http://127.0.0.1:8799/', { waitUntil: 'domcontentloaded' });
  if (!new URL(page.url()).searchParams.get('track')) await selectViewerTrack(page, 'beach_R04');
  await page.waitForFunction(() => window.__sectionViewer || window.__sectionViewerError, null, { timeout: 180000 });
  const startupError = await page.evaluate(() => window.__sectionViewerError);
  assert.equal(startupError, undefined, startupError);
  await page.waitForFunction(() => window.__sectionViewer.state().renderedFrames > 0);
  let data = await state();
  assert.equal(data.sectionCount, 53);
  assert.equal(data.roadTriangles, 1704);
  assert.ok(data.nativeGameTriangles > 1000, 'Must render the native textured game scene');
  assert.equal(data.estimatedOwnership, true);
  assert.equal(await page.locator('.section-row').count(), 53);
  await page.screenshot({ path: path.join(output, 'beach_R04-overview.png') });
  const sectionData = await (await page.request.get((process.env.VIEWER_URL || 'http://127.0.0.1:8799/') + 'api/sections')).json();
  const v3 = ([x, y, z]) => ({ x, y, z });
  const sourceTriangles = sectionData.surfacePartition.patches.map(patch => {
    const [a, b, c] = patch.vertices3d;
    const u = b.map((v, k) => v - a[k]), v = c.map((n, k) => n - a[k]);
    const normal = [u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0]];
    return { a: v3(a), b: v3(b), c: v3(c), normal: v3(normal.map(n => n / Math.hypot(...normal))) };
  });
  const sectionSurface = id => buildSectionSurface(sectionData.segments.find(s => s.id === id), sourceTriangles);
  // Regressions from the original whole-triangle ownership overlay: S003 had no
  // owner faces, and S004 lost three connecting faces because a road edge was 11 cm
  // beyond the old all-vertices distance threshold.
  assert.equal(sectionData.surfacePartition.patches.filter(p => p.segmentId === 'beach_R04:S003').length, 0);
  await page.locator('[data-segment="beach_R04:S003"]').click();
  data = await state();
  assert.ok(data.selectedSurfaceArea > 46 && data.selectedSurfaceArea < 49, 'S003 needs its full-width 1.58 m strip');
  assert.ok(data.selectedSurfaceBounds.max[2] - data.selectedSurfaceBounds.min[2] < 1.7);
  assert.ok(data.selectedSurfaceBounds.min[1] > 198.4, 'Do not highlight the lower slab or decorative beams');
  await page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
  await page.screenshot({ path: path.join(output, 'beach_R04-section-S003-fixed.png') });
  await page.locator('[data-segment="beach_R04:S004"]').click();
  data = await state();
  assert.ok(data.selectedSurfaceArea > 2400 && data.selectedSurfaceArea < 2700);
  assert.ok(data.selectedSurfaceBounds.min[1] > 198.4, 'S004 must exclude its underside');
  const curved = sectionSurface('beach_R04:S004');
  for (const index of [592, 614, 654]) {
    assert.equal(sectionData.surfacePartition.patches[index].segmentId, null);
    assert.ok(data.selectedSourceTriangles.includes(index), `Missing connecting road face ${index}`);
    const covered = curved.patches.filter(p => p.triangleIndex === index).reduce((area, p) => area + surfaceArea(p.vertices3d), 0);
    assert.ok(Math.abs(covered - surfaceArea(sectionData.surfacePartition.patches[index].vertices3d)) < 1e-5,
      `The entire gap face ${index} must be covered once`);
  }
  await page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
  await page.screenshot({ path: path.join(output, 'beach_R04-section-S004-fixed.png') });
  const clickClippedSurface = async (id, sourceIds) => {
    await page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
    const pose = await state();
    const rect = await page.locator('#viewport canvas').boundingBox();
    const subtract = (a, b) => a.map((v, k) => v - b[k]);
    const dot = (a, b) => a.reduce((sum, v, k) => sum + v * b[k], 0);
    const cross = (a, b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
    const normalize = a => a.map(v => v / Math.hypot(...a));
    const forward = normalize(subtract(pose.target, pose.camera));
    const right = normalize(cross(forward, [0, 1, 0])), up = cross(right, forward);
    for (const patch of sectionSurface(id).patches) {
      if (sourceIds && !sourceIds.includes(patch.triangleIndex)) continue;
      const center = [0, 1, 2].map(k => patch.vertices3d.reduce((sum, p) => sum + p[k], 0) / patch.vertices3d.length);
      const delta = subtract(center, pose.camera), distance = dot(delta, forward);
      const tangent = Math.tan(pose.cameraFov * Math.PI / 360);
      const x = dot(delta, right) / (distance * tangent * pose.cameraAspect), y = dot(delta, up) / (distance * tangent);
      if (distance <= 0 || Math.abs(x) > .95 || Math.abs(y) > .9) continue;
      await page.mouse.click(rect.x + (x + 1) / 2 * rect.width, rect.y + (1 - y) / 2 * rect.height);
      if ((await state()).selected === id) return true;
    }
    return false;
  };
  assert.ok(await clickClippedSurface('beach_R04:S003'), 'Click the narrow S003 interval from S004 without selecting S004');
  assert.ok(await clickClippedSurface('beach_R04:S004', [592, 614, 654]), 'Clicking a formerly unassigned gap must select S004');
  await page.locator('[data-segment="beach_R04:S025"]').click();
  await page.waitForFunction(() => window.__sectionViewer.state().selected === 'beach_R04:S025');
  data = await state();
  assert.equal(data.view, 'section');
  assert.ok(data.selectedTriangleCount > 0);
  assert.equal(data.sliceActive, true);
  await page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
  await page.screenshot({ path: path.join(output, 'beach_R04-section-S025.png') });
  await page.getByRole('button', { name: '下一段', exact: true }).click();
  assert.equal((await state()).selected, 'beach_R04:S026');
  await page.getByRole('button', { name: '上一段', exact: true }).click();
  assert.equal((await state()).selected, 'beach_R04:S025');
  await page.locator('#search').fill('S053');
  assert.equal(await page.locator('.section-row:visible').count(), 1);
  await page.locator('[data-segment="beach_R04:S053"]').click();
  await page.getByRole('button', { name: '下一段', exact: true }).click();
  assert.equal((await state()).selected, 'beach_R04:S001', 'Use the real lap-return edge');
  await page.locator('#search').fill('');
  await page.locator('[data-segment="beach_R04:S025"]').click();
  await page.locator('#slice').uncheck();
  assert.equal((await state()).sliceActive, false);
  await page.locator('#slice').check();
  assert.equal((await state()).sliceActive, true);
  await page.locator('#scenery').uncheck();
  await page.waitForFunction(() => window.__sectionViewer.state().nativeGameTriangles === 0);
  await page.screenshot({ path: path.join(output, 'beach_R04-road-only.png') });
  await page.locator('#gates').uncheck();
  await page.locator('#colors').uncheck();
  await page.locator('#scenery').check();
  await page.locator('#gates').check();
  await page.locator('#colors').check();
  await page.locator('[data-segment="beach_R04:S051"]').click();
  assert.match(await page.locator('#route-note').innerText(), /end.*final=true/);
  assert.equal((await state()).selectedAfterFinal, false);
  await page.locator('[data-segment="beach_R04:S052"]').click();
  const runOff = await state();
  assert.deepEqual(runOff.finalEdges, [{ from: 50, to: 51, name: 'end' }]);
  assert.equal(runOff.lapTarget, 1);
  assert.equal(runOff.selectedAfterFinal, true);
  assert.equal(runOff.selectedEndpointCapped, true);
  assert.equal(runOff.selectedRemoteGateCount, 1);
  assert.equal(runOff.selectedVisibleRemoteGates, 0);
  assert.ok(runOff.selectedSurfaceArea > 0 && runOff.selectedSurfaceBounds.max[1] < 35);
  assert.ok(runOff.selectedBounds.max[1] < 50, 'Default focus must stay on the local run-off');
  assert.match(await page.locator('#route-note').innerText(), /end2.*167.1 m/);
  assert.match(await page.locator('#selection-note').innerText(), /原始采样末端/);
  await page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
  await page.screenshot({ path: path.join(output, 'beach_R04-S052-local-runoff.png') });
  await page.locator('#remote-gates').check();
  const remote = await state();
  assert.equal(remote.selectedVisibleRemoteGates, 1);
  assert.ok(remote.selectedBounds.max[1] > 200);
  assert.equal(remote.sliceActive, false, 'Show the tower as context for the remote gate');
  assert.equal(await page.locator('#slice').isDisabled(), true);
  assert.equal(remote.selectedSurfaceArea, runOff.selectedSurfaceArea);
  await page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
  await page.screenshot({ path: path.join(output, 'beach_R04-S052-remote-topology.png') });
  await page.locator('#remote-gates').uncheck();
  assert.equal((await state()).sliceActive, true, 'Restore the preferred local height slice');
  assert.equal(await page.locator('#slice').isDisabled(), false);
  await page.locator('[data-segment="beach_R04:S053"]').click();
  assert.equal((await state()).selectedAfterFinal, true);
  assert.equal(await page.locator('#remote-control').isVisible(), false);
  // Exercise every exported section, including the very short transition sections.
  const sectionIds = await page.locator('.section-row').evaluateAll(nodes => nodes.map(node => node.dataset.segment));
  for (const id of sectionIds) {
    await page.locator(`[data-segment="${id}"]`).click();
    const current = await state();
    assert.equal(current.selected, id);
    assert.ok(current.selectedFrameCount > 0 && current.selectedMarkerCount > 0, `${id}: missing route/gate geometry`);
    assert.ok(current.selectedTriangleCount > 0, `${id}: missing clipped interval surface`);
    assert.equal(await page.locator('#selection-note').isVisible(), current.selectedEndpointCapped || current.selectedGuideExtended);
    assert.ok([...current.camera, ...current.target].every(Number.isFinite), `${id}: invalid camera`);
  }
  await page.locator('[data-segment="beach_R04:S025"]').click();
  // Click actual projected collision triangles on S026 (not a DOM row).
  await page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
  const canvasForPick = await page.locator('#viewport canvas').boundingBox();
  const pose = await state();
  const subtract = (a, b) => a.map((v, i) => v - b[i]);
  const dot = (a, b) => a.reduce((v, n, i) => v + n * b[i], 0);
  const cross = (a, b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
  const normalize = a => a.map(v => v / Math.hypot(...a));
  const forward = normalize(subtract(pose.target, pose.camera));
  const right = normalize(cross(forward, [0, 1, 0]));
  const up = cross(right, forward);
  let picked = false;
  for (const patch of sectionData.surfacePartition.patches.filter(p => p.segmentId === 'beach_R04:S026')) {
    const center = [0, 1, 2].map(k => patch.vertices3d.reduce((sum, p) => sum + p[k], 0) / 3);
    const delta = subtract(center, pose.camera);
    const distance = dot(delta, forward);
    const tangent = Math.tan(pose.cameraFov * Math.PI / 360);
    const x = dot(delta, right) / (distance * tangent * pose.cameraAspect);
    const y = dot(delta, up) / (distance * tangent);
    if (distance <= 0 || Math.abs(x) > .9 || Math.abs(y) > .8) continue;
    await page.mouse.click(canvasForPick.x + (x + 1) / 2 * canvasForPick.width,
      canvasForPick.y + (1 - y) / 2 * canvasForPick.height);
    if ((await state()).selected === patch.segmentId) { picked = true; break; }
  }
  assert.ok(picked, 'Clicking a visible collision surface must select its section');
  const canvas = page.locator('#viewport canvas');
  const rect = await canvas.boundingBox();
  const before = (await state()).camera;
  await page.mouse.move(rect.x + rect.width * 0.65, rect.y + rect.height * 0.3);
  await page.mouse.down();
  await page.mouse.move(rect.x + rect.width * 0.8, rect.y + rect.height * 0.42, { steps: 12 });
  await page.mouse.up();
  await page.waitForTimeout(400);
  assert.notDeepEqual((await state()).camera, before, 'Orbit gesture must move the camera');
  await page.getByRole('button', { name: '全图', exact: true }).click();
  assert.equal((await state()).view, 'overview');
  await page.setViewportSize({ width: 1100, height: 800 });
  await page.waitForTimeout(400);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  assert.deepEqual(errors, [], `Browser errors: ${errors.join('\n')}`);
  assert.deepEqual(failed, [], `Failed requests: ${failed.join('\n')}`);
  console.log(JSON.stringify({ status: 'passed', checks: ['native-render', '53-sections', '3d-reference-parity',
    'all-53-sections', 'section-focus', 'real-prev-next', 'lap-wrap', 'search', 'road-only', 'height-slice',
    'S003-gate-clipped-strip', 'S004-connected-surface', 'no-underside-highlight', 'clipped-interval-click',
    'S052-finish-runoff', 'remote-topology-toggle', 'native-final-gate',
    'road-click', 'toggles', 'orbit', 'resize', 'no-browser-errors'],
    state: await state(), screenshots: output }, null, 2));
} catch (error) {
  await page.screenshot({ path: path.join(output, 'failure.png') }).catch(() => {});
  console.error('Body:', (await page.locator('body').innerText()).slice(0, 2500));
  console.error('Network failures:', failed);
  throw error;
} finally {
  await browser.close();
}
