// Focused regression for reported failures, not an exhaustive per-map audit.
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
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' });
const errors = [];
page.on('pageerror', e => errors.push(e.message));
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
const state = () => page.evaluate(() => window.__sectionViewer.state());
async function select(label) {
  await page.locator(`[data-segment="northeu_R01:${label}"]`).click();
  await page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
  const s = await state();
  assert.equal(s.selectedSurfaceSkipped, null);
  assert.ok([...s.camera, ...s.target].every(Number.isFinite));
  return s;
}
async function screenshot(label) {
  await page.waitForFunction(() => window.__sectionViewer.state().renderedFrames > 1);
  await page.screenshot({ path: path.join(output, `northeu_R01-${label}-contact-fix.png`) });
}
try {
  await page.goto(new URL('?track=northeu_R01', process.env.VIEWER_URL || 'http://127.0.0.1:8799/').href);
  await page.waitForFunction(() => window.__sectionViewer || window.__sectionViewerError, null, { timeout: 240000 });
  assert.equal(await page.evaluate(() => window.__sectionViewerError), undefined);
  const initial = await page.evaluate(() => window.__sectionViewer.snapshot());
  const first = await select('S015');
  assert.equal(first.selectedSampleBreak.code, 'REMOTE_SAMPLE_JUMP');
  assert.equal(first.selectedSampleBreak.index, 7);
  assert.ok(first.selectedSampleBreak.distance > 597 && first.selectedSampleBreak.distance < 599);
  assert.equal(first.selectedDisplayedFrameCount, 7);
  assert.equal(first.selectedFrameCount, 12);
  assert.ok(first.selectedBounds.max[0] < 630 && first.selectedBounds.min[2] > -1260);
  await screenshot('S015');
  await page.locator('#raw-samples').check();
  assert.equal((await state()).selectedDisplayedFrameCount, 12);
  assert.ok((await state()).selectedBounds.max[0] > 1100);
  await page.locator('#raw-samples').uncheck();
  const checks = [];
  for (const [label, expectedSources] of [
    ['S045', [7021, 7023, 7025, 7027, 7029, 7031]],
    ['S051', [6239, 6240, 1530, 1531]],
    ['S060', [5803, 5804, 5805, 5806, 5807, 5808, 5809, 5810, 5811, 5812]],
  ]) {
    const s = await select(label);
    assert.ok(expectedSources.every(i => s.selectedSourceTriangles.includes(i)), `${label}: omitted road/ramp`);
    checks.push({ label, sources: s.selectedSourceTriangles, area: s.selectedSurfaceArea });
    await screenshot(label);
  }
  const side = await select('S069');
  assert.ok(side.selectedAlternateIslands > 0 && side.selectedAlternateTriangles.includes(5865));
  assert.ok(!side.selectedAlternateTriangles.includes(7917) && !side.selectedAlternateTriangles.includes(7918));
  assert.equal(side.selectedCandidatesVisible, true);
  assert.match(await page.locator('#selection-note').innerText(), /候选旁路.*未.*确认/);
  await screenshot('S069');
  await page.locator('#side-surfaces').uncheck();
  assert.equal((await state()).selectedCandidatesVisible, false);
  assert.equal((await state()).selectedSurfaceArea, side.selectedSurfaceArea);
  await page.locator('#side-surfaces').check();
  assert.deepEqual(await page.evaluate(() => window.__sectionViewer.snapshot()), initial, 'Preserve raw route and mesh');
  assert.equal((await select('S079')).selectedEndpointCapped, true);
  await page.setViewportSize({ width: 1100, height: 800 });
  await select('S069');
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  assert.deepEqual(errors, []);
  const result = { passed: true, checks, sampleBreak: first.selectedSampleBreak,
    candidateIslands: side.selectedAlternateIslands, candidateSources: side.selectedAlternateTriangles, errors };
  writeFileSync(path.join(output, 'northeu-edge-cases-audit.json'), JSON.stringify(result, null, 2));
  console.log(JSON.stringify({ passed: true, sampleBreak: first.selectedSampleBreak,
    connectedShortcuts: checks.map(c => c.label), candidateIslands: side.selectedAlternateIslands, errors }));
} finally {
  await browser.close();
}
