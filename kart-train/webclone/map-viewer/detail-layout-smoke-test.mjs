// Optional section notes must not move navigation away from a repeated click.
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
const errors = [], failures = [], checks = [];
page.on('pageerror', e => errors.push(e.message));
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
page.on('requestfailed', r => failures.push(`${r.url()} ${r.failure()?.errorText}`));
const layout = () => page.evaluate(() => {
  const box = selector => {
    const r = document.querySelector(selector).getBoundingClientRect();
    return { x: r.x, y: r.y, width: r.width, height: r.height };
  };
  return { selected: __sectionViewer.state().selected,
    note: !document.querySelector('#selection-note').hidden,
    previous: box('#previous'), next: box('#next'), detail: box('.detail'), viewport: box('#viewport') };
});
const settled = () => page.waitForFunction(() => !__sectionViewer.state().cameraTransitionActive);
function stable(before, after) {
  for (const key of ['previous', 'next', 'detail', 'viewport'])
    for (const axis of ['x', 'y', 'width', 'height'])
      assert.ok(Math.abs(before[key][axis] - after[key][axis]) < .5,
        `${before.selected} -> ${after.selected}: ${key}.${axis} moved ${before[key][axis]} -> ${after[key][axis]}`);
}
try {
  await page.goto(new URL('?track=village_R03', process.env.VIEWER_URL || 'http://127.0.0.1:8799/').href);
  await page.waitForFunction(() => window.__sectionViewerError || window.__sectionViewer?.state().renderedFrames > 0,
    null, { timeout: 240000 });
  assert.equal(await page.evaluate(() => window.__sectionViewerError), undefined);
  for (const size of [{ width: 1680, height: 1000 }, { width: 1100, height: 800 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(size);
    await page.locator('[data-segment="village_R03:S005"]').click(); await settled();
    const before = await layout();
    assert.equal(before.note, false, 'S005 has no optional candidate warning');
    const point = { x: before.previous.x + before.previous.width / 2, y: before.previous.y + before.previous.height / 2 };
    // Use the same physical pointer position, not a locator which follows a moving button.
    await page.mouse.click(point.x, point.y); await settled();
    const candidate = await layout();
    assert.equal(candidate.selected, 'village_R03:S004');
    assert.equal(candidate.note, true);
    assert.match(await page.locator('#selection-note').innerText(), /2 组独立碰撞面/);
    stable(before, candidate);
    await page.mouse.click(point.x, point.y); await settled();
    const next = await layout();
    assert.equal(next.selected, 'village_R03:S003'); stable(before, next);
    await page.locator('#next').click(); await settled(); stable(before, await layout());
    await page.locator('#next').click(); await settled();
    assert.equal((await layout()).note, false); stable(before, await layout());
    await page.locator('[data-segment="village_R03:S054"]').click(); await settled(); stable(before, await layout());
    await page.locator('#jumps').check(); await settled(); stable(before, await layout());
    const body = page.locator('.detail-body');
    await body.evaluate(el => { el.scrollTop = el.scrollHeight; });
    stable(before, await layout());
    assert.equal(await page.locator('#side-surfaces-control').isVisible(), true);
    await page.locator('#side-surfaces').uncheck(); stable(before, await layout());
    await page.locator('#side-surfaces').check();
    await page.locator('#jumps').uncheck();
    await body.evaluate(el => { el.scrollTop = 0; });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    assert.ok((await layout()).viewport.height >= 150);
    if (size.width === 1100) {
      await page.screenshot({ path: path.join(output, 'detail-navigation-stable.png') });
      await page.locator('.detail').screenshot({ path: path.join(output, 'detail-navigation-fixed.png') });
    }
    checks.push({ size, before, candidate, next, repeatedCoordinate: point });
  }
  assert.deepEqual(errors, []); assert.deepEqual(failures, []);
  const result = { passed: true, checks, errors, failures };
  writeFileSync(path.join(output, 'detail-layout-audit.json'), JSON.stringify(result, null, 2));
  console.log(JSON.stringify(result));
} finally { await browser.close(); }
