// Reported tomb leaks. coverage-audit.mjs covers the complete native section set.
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
const page = await browser.newPage({ viewport: { width: 1680, height: 1000 }, reducedMotion: 'reduce' });
const errors = [], failures = [];
page.on('pageerror', e => errors.push(e.message));
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
page.on('requestfailed', r => failures.push(`${r.url()} ${r.failure()?.errorText}`));
const state = () => page.evaluate(() => __sectionViewer.state());
async function walls(enabled) {
  await page.locator('#walls').setChecked(enabled);
  await page.waitForFunction(value => {
    const s = __sectionViewer.state();
    return s.wallConstraintsEnabled === value && !s.wallConstraintsComputing;
  }, enabled, { timeout: 60000 });
}
try {
  await page.goto(new URL('?track=tomb_R01', process.env.VIEWER_URL || 'http://127.0.0.1:8799/').href);
  await page.waitForFunction(() => window.__sectionViewerError || window.__sectionViewer?.state().renderedFrames > 0,
    null, { timeout: 240000 });
  assert.equal(await page.evaluate(() => window.__sectionViewerError), undefined);
  const snapshot = await page.evaluate(() => __sectionViewer.snapshot());
  const startChecks = [];
  for (const [label,expected,left,right] of [['S001',223.90,278,302],
    ['S002',2353.45,278,302],['S009',2678.30,358,382],['S013',646.78,398,422.5]]) {
    await page.locator(`[data-segment="tomb_R01:${label}"]`).click();
    await page.waitForFunction(() => !__sectionViewer.state().cameraTransitionActive);
    const before = await state();
    await walls(true);
    const after = await state();
    assert.equal(after.selectedWallSkipped,null,`${label} must finish within the existing default budget`);
    assert.ok(Math.abs(after.selectedSurfaceArea-expected)<.1);
    assert.deepEqual(after.selectedWallCoverageAudit.issues,[]);
    assert.ok(after.selectedSurfaceBounds.min[0]>left&&after.selectedSurfaceBounds.max[0]<right,
      `${label} stays between the actual collision walls`);
    if (label==='S009') {
      assert.equal(after.selectedWallSupportWidth,.25);
      assert.ok(after.selectedWallNarrowConnections>0);
      assert.match(await page.locator('#wall-note').innerText(),/未确认的窄连接/);
      const issues=await page.evaluate(()=>__sectionViewer.report().issues);
      assert.ok(issues.some(i=>i.code==='WALL_NARROW_CONNECTION'&&i.sections.includes('tomb_R01:S009')));
      assert.ok(!after.selectedSourceTriangles.includes(760),'The gate lip cannot relay reachability to the neighbouring road');
    }
    assert.deepEqual(after.camera,before.camera);
    assert.deepEqual(after.target,before.target);
    await page.locator('#focus').click();
    await page.waitForFunction(() => !__sectionViewer.state().cameraTransitionActive);
    await page.locator('#colors').uncheck();
    await page.screenshot({path:path.join(output,`tomb_R01-${label}-walls-fixed.png`)});
    await page.locator('#colors').check();
    await walls(false);
    const restored = await state();
    assert.equal(restored.selectedSurfaceArea,before.selectedSurfaceArea);
    assert.deepEqual(restored.selectedSurfaceBounds,before.selectedSurfaceBounds);
    assert.deepEqual(restored.selectedSourceTriangles,before.selectedSourceTriangles);
    startChecks.push({section:label,before:before.selectedSurfaceArea,after:after.selectedSurfaceArea,
      skipped:after.selectedWallSkipped,wallFaces:after.selectedWallFaces.length,
      narrowConnections:after.selectedWallNarrowConnections,restoredExactly:true});
  }
  await page.locator('[data-segment="tomb_R01:S005"]').click();
  await page.waitForFunction(() => !__sectionViewer.state().cameraTransitionActive);
  const original = await state();
  assert.equal(original.wallConstraintsEnabled, false);
  assert.ok(Math.abs(original.selectedSurfaceArea - 3247.369209663923) < 1e-5,
    'Preserve the original default coverage');
  await walls(true);
  const refined = await state();
  assert.equal(refined.selectedWallSkipped, null);
  assert.ok(refined.selectedWallFaces.length>=45);
  assert.ok(Math.abs(refined.selectedSurfaceArea - 738.5355288397076) < 1e-5,
    'The outer floor must not reconnect through the thin clipped gate triangle');
  assert.ok(refined.selectedSurfaceBounds.max[0] < 342);
  assert.ok(refined.selectedSurfaceBounds.min[2] > -482);
  assert.deepEqual(refined.camera, original.camera);
  assert.deepEqual(refined.target, original.target);
  await page.screenshot({ path: path.join(output, 'tomb_R01-S005-walls-fixed.png') });
  await walls(false);
  const restored = await state();
  assert.equal(restored.selectedSurfaceArea, original.selectedSurfaceArea);
  assert.deepEqual(restored.selectedSurfaceBounds, original.selectedSurfaceBounds);
  assert.deepEqual(restored.selectedSourceTriangles, original.selectedSourceTriangles);
  await walls(true);
  assert.equal((await state()).selectedSurfaceArea, refined.selectedSurfaceArea, 'Reuse the same refined cache');
  assert.deepEqual(await page.evaluate(() => __sectionViewer.snapshot()), snapshot);
  assert.deepEqual(errors, []);
  assert.deepEqual(failures, []);
  const result = { passed: true, track: 'tomb_R01', startChecks, section: 'S005',
    originalArea: original.selectedSurfaceArea, refinedArea: refined.selectedSurfaceArea,
    removedArea: refined.selectedWallRemovedArea, wallFaces: refined.selectedWallFaces.length,
    restoredExactly: true, errors, failures };
  writeFileSync(path.join(output, 'tomb_R01-S005-wall-audit.json'), JSON.stringify(result, null, 2));
  console.log(JSON.stringify(result));
} finally { await browser.close(); }
