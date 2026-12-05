import { selectViewerTrack } from './picker-test-helpers.mjs';
// End-to-end checks against the actual loaded mine model and original route data.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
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
const select = id => page.locator(`[data-segment="mine_R01:${id}"]`).click();
const snapshot = async name => {
  await page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
  await page.screenshot({ path: path.join(output, `mine_R01-${name}.png`) });
};
async function ready(track) {
  await page.waitForFunction(track => window.__sectionViewerError ||
    (window.__sectionViewer?.state().track === track && window.__sectionViewer.state().renderedFrames > 0),
  track, { timeout: 180000 });
  assert.equal(await page.evaluate(() => window.__sectionViewerError), undefined);
}
try {
  await page.goto(new URL('?track=mine_R01', base).href, { waitUntil: 'domcontentloaded' });
  await ready('mine_R01');
  const initial = await state();
  assert.equal(initial.sectionCount, 101);
  assert.equal(initial.reachableSectionCount, 99);
  assert.equal(initial.roadTriangles, 6444);
  assert.equal(initial.lapTarget, 1);
  assert.deepEqual(initial.finalEdges, [{ from: 98, to: 99, name: 'end' }]);
  assert.ok(initial.nativeGameTriangles > 1000, 'Use the real textured game model');
  assert.equal(await page.locator('.section-row.unreachable').count(), 2);
  assert.equal(await page.locator('#slice').isChecked(), true);
  await snapshot('overview');
  const reference = await (await page.request.get(new URL('api/sections?track=mine_R01', base).href)).json();
  const empty = [], capped = [], branched = [];
  for (const segment of reference.segments) {
    await select(segment.id.split(':').at(-1));
    const data = await state();
    assert.equal(data.selected, segment.id);
    assert.equal(data.selectedFrameCount, segment.frames3d.length);
    assert.equal(data.selectedReachable, !reference.audit.unreachableSections.includes(segment.id));
    assert.ok([...data.camera, ...data.target].every(Number.isFinite));
    if (data.selectedReachable) {
      assert.ok(data.selectedSurfaceArea > 0 && data.selectedTriangleCount > 0, `${segment.id}: no local road highlight`);
    } else {
      assert.equal(data.selectedSurfaceArea, 0);
      assert.match(await page.locator('#selection-note').innerText(), /不可达残留/);
      empty.push(segment.id);
    }
    if (data.selectedEndpointCapped) capped.push(segment.id);
    if (data.selectedEntryCount > 1 || data.selectedExitCount > 1) branched.push(segment.id);
  }
  assert.deepEqual(empty, ['mine_R01:S100', 'mine_R01:S101']);
  assert.deepEqual(capped, ['mine_R01:S098']);
  assert.deepEqual(branched, ['mine_R01:S026', 'mine_R01:S035']);
  await select('S026');
  assert.equal((await state()).selectedExitCount, 2);
  await snapshot('split-S026');
  await page.getByRole('button', { name: '后继 S028', exact: true }).click();
  assert.equal((await state()).selected, 'mine_R01:S028');
  await select('S026');
  await page.getByRole('button', { name: '后继 S027', exact: true }).click();
  assert.equal((await state()).selected, 'mine_R01:S027');
  await select('S035');
  assert.equal((await state()).selectedEntryCount, 2);
  await page.getByRole('button', { name: '前驱 S042', exact: true }).click();
  assert.equal((await state()).selected, 'mine_R01:S042');
  await select('S097');
  assert.equal((await state()).selectedAfterFinal, false);
  assert.match(await page.locator('#route-note').innerText(), /end.*final=true/);
  await select('S098');
  const tail = await state();
  assert.equal(tail.selectedAfterFinal, true);
  assert.equal(tail.selectedEndpointCapped, true);
  assert.equal(tail.selectedRemoteGateCount, 1);
  assert.equal(tail.selectedVisibleRemoteGates, 0);
  // The original local finish gate is 100 m tall (-2.73..97.27); keep it
  // intact, while excluding the unrelated pre-start gate at 204..234 m.
  const runOffReference = reference.segments.find(s => s.id === 'mine_R01:S098');
  const localMaxHeight = Math.max(...runOffReference.frames3d.map(p => p[1]),
    ...runOffReference.entryGates.flatMap(e => e.gate.triangles3d.map(p => p[1])));
  assert.ok(Math.abs(tail.selectedBounds.max[1] - localMaxHeight) < .03 && tail.selectedSurfaceBounds.max[1] < 15);
  assert.match(await page.locator('#route-note').innerText(), /end2.*196.0 m/);
  await snapshot('finish-runoff-S098');
  await page.locator('#remote-gates').check();
  const remote = await state();
  assert.equal(remote.selectedVisibleRemoteGates, 1);
  assert.equal(remote.sliceActive, false);
  assert.ok(remote.selectedBounds.max[1] > 230);
  assert.equal(remote.selectedSurfaceArea, tail.selectedSurfaceArea);
  await snapshot('remote-topology-S098');
  await page.locator('#remote-gates').uncheck();
  assert.equal((await state()).sliceActive, true);
  await select('S099');
  await page.getByRole('button', { name: '下一段', exact: true }).click();
  assert.equal((await state()).selected, 'mine_R01:S001', 'Use the real closure, never the residual S100/S101');
  await page.getByRole('button', { name: '上一段', exact: true }).click();
  assert.equal((await state()).selected, 'mine_R01:S099');
  await page.locator('#search').fill('S100');
  assert.equal(await page.locator('.section-row:visible').count(), 1);
  await select('S100');
  assert.equal(await page.locator('#next').isDisabled(), true);
  await page.locator('#search').fill('');
  await select('S060');
  await snapshot('section-S060');
  await page.locator('#scenery').uncheck();
  await page.waitForFunction(() => window.__sectionViewer.state().nativeGameTriangles === 0);
  await page.locator('#scenery').check();
  await page.locator('#slice').uncheck();
  assert.equal((await state()).sliceActive, false);
  await page.locator('#slice').check();
  assert.equal((await state()).sliceActive, true);
  await selectViewerTrack(page, 'beach_R04');
  await ready('beach_R04');
  assert.equal((await state()).sectionCount, 53);
  await selectViewerTrack(page, 'mine_R01');
  await ready('mine_R01');
  assert.equal((await state()).sectionCount, 101);
  assert.equal((await state()).provenance.sha256, initial.provenance.sha256);
  await page.setViewportSize({ width: 1100, height: 800 });
  await select('S026');
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  assert.deepEqual(errors, []);
  assert.deepEqual(failed, []);
  console.log(JSON.stringify({ status: 'passed', checks: ['native-mine-render', '101-original-nodes',
    '99-reachable-highlights', '2-explicit-remnants', 'split-and-merge-navigation', 'native-final-gate',
    'same-finish-tail-rule', 'remote-full-height-toggle', 'actual-lap-closure', 'search', 'toggles',
    'map-switch-both-ways', 'resize', 'no-browser-errors'], capped, branched, state: await state(), screenshots: output }, null, 2));
} catch (error) {
  await page.screenshot({ path: path.join(output, 'mine-failure.png') }).catch(() => {});
  console.error((await page.locator('body').innerText()).slice(0, 2600), errors, failed);
  throw error;
} finally {
  await browser.close();
}
