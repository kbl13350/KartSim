import { selectViewerTrack } from './picker-test-helpers.mjs';
// Real native-model regression for the three additional runtime-source maps.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const cases = [
  { track: 'northeu_R01', sections: 80, triangles: 7919, laps: 1,
    final: { from: 76, to: 77, name: 'end' }, tail: 'S079', sample: 'S031', slice: true,
    exportHash: 'bc3a61dcf23d5fbd2d2f6eb87f32470d88a920593eb214e79d0a94f336b09770' },
  { track: 'wkc_R02', sections: 90, triangles: 13906, laps: 1,
    final: { from: 86, to: 87, name: 'end' }, tail: 'S089', sample: 'S051', slice: false,
    exportHash: '5f4de9ce8a6be3ada9afc6d26310889df8b6d0b48e4b8be320a68b6742a097cb' },
  { track: 'maple_R03', sections: 74, triangles: 2373, laps: 2,
    final: null, tail: null, sample: 'S031', slice: false,
    exportHash: '21dd8f85c6db7a5d2e7f1114ebf9baf66543755cff67bb39cb2f758693ad54d2' },
];
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const { chromium } = createRequire(path.join(root, '.cache/map-viewer-test/package.json'))('playwright');
const output = path.join(root, '.cache/map-viewer/evidence');
mkdirSync(output, { recursive: true });
const base = process.env.VIEWER_URL || 'http://127.0.0.1:8799/';
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH ||
  'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' });
const errors = [], failed = [], results = [];
page.on('pageerror', e => errors.push(e.message));
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
page.on('requestfailed', r => failed.push(`${r.url()} ${r.failure()?.errorText}`));
const state = () => page.evaluate(() => window.__sectionViewer.state());
const settle = () => page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
async function ready(track) {
  await page.waitForFunction(track => window.__sectionViewerError ||
    (window.__sectionViewer?.state().track === track && window.__sectionViewer.state().renderedFrames > 0),
  track, { timeout: 240000 });
  assert.equal(await page.evaluate(() => window.__sectionViewerError), undefined);
}
async function select(id, topology = false) {
  const before = (await state()).renderedFrames;
  await page.locator(`[data-${topology ? 'node' : 'segment'}="${id}"]`).click();
  await page.waitForFunction(({ id, before }) => {
    const s = window.__sectionViewer.state();
    return s.selected === id && s.renderedFrames > before && !s.cameraTransitionActive;
  }, { id, before });
}
async function snapshot(track, name) {
  await settle();
  await page.screenshot({ path: path.join(output, `${track}-${name}.png`) });
}

// The old export is an optional independent check, never a viewer input or output.
function checkReadOnlyExport(config, reference) {
  if (!process.env.REFERENCE_ROOT) return false;
  const raw = readFileSync(path.join(process.env.REFERENCE_ROOT,
    `webclone/rl/section-visualizer/${config.track}.json`));
  assert.equal(createHash('sha256').update(raw).digest('hex'), config.exportHash);
  const previous = JSON.parse(raw.toString('utf8').replace(/^\uFEFF/, ''));
  assert.equal(reference.segments.length, previous.segments.length);
  const close = (actual, expected, label) => {
    assert.equal(actual.length, expected.length, label);
    for (let i = 0; i < actual.length; i++)
      assert.ok(Math.abs(actual[i] - expected[i]) <= .025, `${label}: ${actual[i]} != ${expected[i]}`);
  };
  for (const segment of reference.segments) {
    const source = previous.segments.find(s => s.sectionIds[0] === segment.sectionIds[0]);
    assert.ok(source, segment.id);
    assert.equal(source.frames3d.length, segment.frames3d.length);
    segment.frames3d.forEach((p, i) => close(p, source.frames3d[i], `${segment.id} frame ${i}`));
    for (const side of ['entryGates', 'exitGates']) {
      assert.equal(segment[side].length, source[side].length);
      for (const edge of segment[side]) {
        const old = source[side].find(e => e.section === edge.section && e.gate.name === edge.gate.name);
        assert.ok(old, `${segment.id} ${side}`);
        assert.equal(edge.gate.final, old.gate.final);
        close(edge.gate.normal, old.gate.normal, `${segment.id} normal`);
        assert.equal(edge.gate.triangles3d.length, old.gate.triangles3d.length);
        edge.gate.triangles3d.forEach((p, i) => close(p, old.gate.triangles3d[i], `${segment.id} gate`));
      }
    }
  }
  assert.equal(reference.surfacePartition.patches.length, previous.surfacePartition.patches.length);
  reference.surfacePartition.patches.forEach((patch, i) => {
    assert.equal(patch.triangleIndex, previous.surfacePartition.patches[i].triangleIndex);
    patch.vertices3d.forEach((p, k) => close(p, previous.surfacePartition.patches[i].vertices3d[k], `collision ${i}`));
  });
  return true;
}

try {
  for (const config of cases) {
    const { track } = config;
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(new URL(`?track=${track}`, base).href, { waitUntil: 'domcontentloaded' });
    await ready(track);
    const initial = await state();
    assert.equal(initial.sectionCount, config.sections);
    assert.equal(initial.reachableSectionCount, config.sections);
    assert.equal(initial.roadTriangles, config.triangles);
    assert.equal(initial.topologyEdgeCount, config.sections);
    assert.equal(initial.lapTarget, config.laps);
    assert.deepEqual(initial.finalEdges, config.final ? [config.final] : []);
    assert.ok(initial.nativeGameTriangles > 1000);
    assert.equal(initial.provenance.source, 'runtime');
    assert.equal(initial.provenance.variant, 'default');
    assert.equal(initial.modelPath, `track_/${track}/track.1s`);
    assert.equal(initial.provenance.modelPath, initial.modelPath);
    assert.match(initial.provenance.sha256, /^[0-9a-f]{64}$/);
    assert.equal(await page.locator('#slice').isChecked(), config.slice);
    await snapshot(track, 'overview');
    const reference = await page.evaluate(() => window.__sectionViewer.snapshot());
    const independentParity = checkReadOnlyExport(config, reference);
    assert.deepEqual(await (await page.request.get(new URL(`api/sections?track=${track}`, base).href)).json(),
      { track, source: 'runtime' });
    assert.equal(await page.locator('.topology-node').count(), config.sections);
    const drawn = await page.locator('.topology-edge').evaluateAll(items => items.map(item => ({
      from: item.dataset.from, to: item.dataset.to, final: item.dataset.final === 'true',
    })));
    assert.deepEqual(drawn, reference.edges.map(e => ({ from: e.from, to: e.to, final: e.gate.final })));
    assert.equal(await page.locator('.topology-edge.back').count(), 1);
    const rows = [], capped = [];
    for (const segment of reference.segments) {
      await select(segment.id);
      const s = await state();
      assert.equal(s.selectedFrameCount, segment.frames3d.length);
      assert.equal(s.selectedReachable, true);
      assert.ok(s.selectedTriangleCount > 0 && s.selectedSurfaceArea > 0, `${segment.id}: local highlight`);
      assert.equal(s.selectedGuideExtended, false);
      assert.ok([...s.camera, ...s.target].every(Number.isFinite));
      assert.equal(await page.locator(`[data-node="${segment.id}"]`).getAttribute('aria-current'), 'true');
      assert.equal(s.selectedAfterFinal, config.final ? segment.sectionIds[0] > config.final.from : false);
      if (s.selectedEndpointCapped) capped.push(segment.id);
      rows.push({ id: segment.id, triangles: s.selectedTriangleCount, area: s.selectedSurfaceArea,
        capped: s.selectedEndpointCapped, afterFinal: s.selectedAfterFinal });
    }
    assert.deepEqual(capped, config.tail ? [`${track}:${config.tail}`] : []);
    await page.getByRole('button', { name: '下一段', exact: true }).click();
    assert.equal((await state()).selected, `${track}:S001`);
    await page.getByRole('button', { name: '上一段', exact: true }).click();
    assert.equal((await state()).selected, reference.segments.at(-1).id);
    if (config.tail) {
      await select(`${track}:${config.tail}`, true);
      await page.locator('#slice').check();
      const local = await state();
      assert.equal(local.selectedAfterFinal, true);
      assert.equal(local.selectedEndpointCapped, true);
      assert.equal(local.selectedRemoteGateCount, 1);
      assert.equal(local.selectedVisibleRemoteGates, 0);
      assert.equal(local.sliceActive, true);
      const segment = reference.segments.find(s => s.id === local.selected);
      assert.equal(segment.entryGates[0].gate.final, false, 'the actual final is on an earlier section');
      const remoteBottom = Math.min(...segment.exitGates[0].gate.triangles3d.map(p => p[1]));
      assert.ok(local.selectedBounds.max[1] < remoteBottom);
      assert.match(await page.locator('#route-note').innerText(), /本段位于显式 final 终点之后.*end2/);
      await snapshot(track, `${config.tail}-local-runoff`);
      await page.locator('#remote-gates').check();
      await settle();
      const remote = await state();
      assert.equal(remote.selectedVisibleRemoteGates, 1);
      assert.equal(remote.sliceActive, false);
      assert.equal(await page.locator('#slice').isDisabled(), true);
      assert.ok(remote.selectedBounds.max[1] > local.selectedBounds.max[1]);
      assert.equal(remote.selectedSurfaceArea, local.selectedSurfaceArea);
      await snapshot(track, `${config.tail}-remote-topology`);
      await page.locator('#remote-gates').uncheck();
      assert.equal((await state()).sliceActive, true);
      assert.equal(await page.locator('#slice').isDisabled(), false);
    } else {
      await select(reference.segments.at(-1).id);
      assert.equal(await page.locator('#route-note').isVisible(), false);
      assert.equal(await page.locator('#remote-control').isVisible(), false);
    }
    await select(`${track}:${config.sample}`, true);
    await snapshot(track, `section-${config.sample}`);
    await page.locator('#search').fill('S011');
    assert.equal(await page.locator('.section-row:visible').count(), 1);
    await select(`${track}:S011`);
    await page.locator('#search').fill('');
    await page.locator('#scenery').uncheck();
    await page.waitForFunction(() => window.__sectionViewer.state().nativeGameTriangles === 0);
    await page.locator('#colors').uncheck();
    await page.locator('#colors').check();
    await page.locator('#scenery').check();
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    assert.equal(await page.evaluate(id => {
      document.querySelector(`[data-node="${id}"]`).dispatchEvent(new MouseEvent('click', { bubbles: true }));
      return window.__sectionViewer.state().cameraTransitionActive;
    }, `${track}:S012`), true);
    await settle();
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.setViewportSize({ width: 1100, height: 800 });
    await select(`${track}:${config.sample}`);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    await selectViewerTrack(page, 'beach_R04');
    await ready('beach_R04');
    assert.equal((await state()).sectionCount, 53);
    await selectViewerTrack(page, track);
    await ready(track);
    assert.equal((await state()).sectionCount, config.sections);
    assert.equal((await state()).provenance.sha256, initial.provenance.sha256);
    checkReadOnlyExport(config, await page.evaluate(() => window.__sectionViewer.snapshot()));
    const result = { track, sections: config.sections, nonemptyHighlights: rows.length,
      triangles: config.triangles, laps: config.laps, capped, independentParity, provenance: initial.provenance };
    results.push(result);
    writeFileSync(path.join(output, `${track}-audit.json`), JSON.stringify({ result, rows, errors, failed }, null, 2));
    console.log(JSON.stringify(result));
  }
  assert.deepEqual(errors, []);
  assert.deepEqual(failed, []);
  console.log(JSON.stringify({ status: 'passed', checks: ['native-three-map-render', '244-local-highlights',
    'complete-topology-parity', 'two-multi-section-finish-tails', 'remote-gate-toggle-and-local-bounds',
    'ordinary-maple-lap', 'real-closure', 'selection-sync', 'animated-selection', 'search', 'toggles',
    'resize', 'map-switch-both-ways', 'no-browser-errors'], results, screenshots: output }, null, 2));
} catch (error) {
  await page.screenshot({ path: path.join(output, 'runtime-tracks-failure.png') }).catch(() => {});
  console.error((await page.locator('body').innerText()).slice(0, 2600), errors, failed);
  throw error;
} finally {
  await browser.close();
}
