import { selectViewerTrack } from './picker-test-helpers.mjs';
// One discovery example + error recovery. Deliberately does not audit every map.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const { chromium } = createRequire(path.join(root, '.cache/map-viewer-test/package.json'))('playwright');
const output = path.join(root, '.cache/map-viewer/evidence');
mkdirSync(output, { recursive: true });
const base = process.env.VIEWER_URL || 'http://127.0.0.1:8799/';
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH ||
  'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' });
const errors = [], pageErrors = [];
page.on('pageerror', e => pageErrors.push(e.message));
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
const ready = () => page.waitForFunction(() => window.__sectionViewer || window.__sectionViewerError,
  null, { timeout: 240000 });
try {
  await page.goto(new URL('?track=village_R03', base).href);
  await ready();
  assert.equal(await page.evaluate(() => window.__sectionViewerError), undefined);
  const result = await page.evaluate(() => ({ state: window.__sectionViewer.state(),
    catalog: window.__sectionViewer.catalog(), report: window.__sectionViewer.report() }));
  assert.ok(result.catalog.tracks.length > 7);
  assert.equal(result.state.track, 'village_R03');
  assert.equal(result.state.sectionCount, 68);
  assert.equal(result.state.lapTarget, 1);
  assert.equal(result.state.provenance.source, 'runtime');
  assert.equal(result.state.modelPath, result.catalog.tracks.find(t => t.id === 'village_R03').path);
  assert.ok(result.catalog.tracks.some(t => t.reverse && /track_rvs\.1s$/i.test(t.path)));
  assert.ok(result.report.issues.some(i => i.code === 'ESTIMATED_SURFACE_OWNERSHIP'));
  await page.locator('[data-node="village_R03:S010"]').click();
  await page.waitForFunction(() => window.__sectionViewer.state().renderedFrames > 1);
  assert.equal(await page.locator('[data-segment="village_R03:S010"]').getAttribute('aria-current'), 'true');
  await page.locator('#diagnostics-summary').click();
  assert.ok(await page.locator('#diagnostics-list').isVisible());
  await page.screenshot({ path: path.join(output, 'village_R03-native-discovery.png') });
  await page.setViewportSize({ width: 1100, height: 800 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  assert.deepEqual(errors, []);
  assert.deepEqual(pageErrors, []);
  await page.goto(new URL('?track=does_not_exist_R999', base).href);
  await ready();
  assert.match(await page.evaluate(() => window.__sectionViewerError), /CATALOG_TRACK_NOT_FOUND/);
  assert.ok(await page.locator('#mapPickerOpen').isEnabled());
  assert.ok(await page.evaluate(() => window.__sectionViewerReport().issues.some(i => i.severity === 'fatal')));
  await selectViewerTrack(page, 'village_R03');
  await ready();
  assert.equal(await page.evaluate(() => window.__sectionViewer.state().track), 'village_R03');
  assert.equal(await page.evaluate(() => window.__sectionViewerError), undefined);
  assert.ok(errors.every(e => e.includes('CATALOG_TRACK_NOT_FOUND')));
  assert.deepEqual(pageErrors, []);
  writeFileSync(path.join(output, 'native-discovery-audit.json'), JSON.stringify(result, null, 2));
  console.log(JSON.stringify({ passed: true, catalogCount: result.catalog.tracks.length,
    catalogIssues: result.catalog.issues, sample: 'village_R03', sections: result.state.sectionCount,
    reverseChoices: result.catalog.tracks.filter(t => t.reverse).length,
    diagnostics: result.report.issues, unknownTrackRecovery: true, pageErrors }));
} finally { await browser.close(); }
