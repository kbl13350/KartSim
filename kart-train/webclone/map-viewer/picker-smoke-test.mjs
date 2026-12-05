// Exercise picker interactions on two small known maps, without a catalog-wide audit.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { selectViewerTrack } from './picker-test-helpers.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const { chromium } = createRequire(path.join(root, '.cache/map-viewer-test/package.json'))('playwright');
const output = path.join(root, '.cache/map-viewer/evidence');
mkdirSync(output, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH ||
  'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' });
const errors = [], failures = [];
page.on('pageerror', error => errors.push(error.message));
page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
page.on('requestfailed', request => failures.push(`${request.url()} ${request.failure()?.errorText}`));
const ready = track => page.waitForFunction(track => window.__sectionViewerError ||
  (window.__sectionViewer?.state().track === track && window.__sectionViewer.state().renderedFrames > 0),
track, { timeout: 240000 });
const visibleIds = () => page.locator('[data-picker-track]').evaluateAll(nodes => nodes.map(n => n.dataset.pickerTrack));
const assertFits = async () => {
  const size = await page.evaluate(() => {
    const dialog = document.getElementById('mapPickerDialog'), list = document.getElementById('mapPickerList');
    const box = dialog.getBoundingClientRect(), bounds = list.getBoundingClientRect();
    return { overflow: document.documentElement.scrollWidth > innerWidth || dialog.scrollWidth > dialog.clientWidth,
      box: [box.left, box.top, box.right, box.bottom], viewport: [innerWidth, innerHeight],
      cardsFit: [...list.querySelectorAll('[data-picker-track]')].every(card => {
        const r = card.getBoundingClientRect();
        return r.left >= bounds.left - 1 && r.right <= bounds.right + 1 &&
          r.top >= bounds.top - 1 && r.bottom <= bounds.bottom + 1;
      }) };
  });
  assert.equal(size.overflow, false); assert.equal(size.cardsFit, true, JSON.stringify(size));
  assert.ok(size.box[0] >= 0 && size.box[1] >= 0 && size.box[2] <= size.viewport[0] && size.box[3] <= size.viewport[1]);
};
try {
  await page.goto(new URL('?track=village_R03', process.env.VIEWER_URL || 'http://127.0.0.1:8799/').href);
  await ready('village_R03');
  assert.equal(await page.evaluate(() => window.__sectionViewerError), undefined);
  const original = await page.evaluate(() => window.__sectionViewer.state());
  const catalog = await page.evaluate(() => window.__sectionViewer.catalog().tracks);
  await page.locator('#mapPickerOpen').click();
  await assertFits();
  assert.equal(await page.locator('#mapPickerSearch').evaluate(n => n === document.activeElement), true);
  const firstPage = await visibleIds();
  assert.ok(firstPage.length > 0 && firstPage.length <= 16);
  const pageLabel = await page.locator('#mapPickerPage').innerText();
  await page.locator('#mapPickerList').hover();
  await page.mouse.wheel(0, 200);
  await page.waitForFunction(label => document.getElementById('mapPickerPage').textContent !== label, pageLabel);
  assert.notDeepEqual(await visibleIds(), firstPage);
  await page.locator('#mapPickerList').focus();
  await page.keyboard.press('Home');
  assert.deepEqual(await visibleIds(), firstPage);
  await page.keyboard.press('End');
  assert.ok((await visibleIds()).every(id => catalog.find(t => t.id === id).reverse));
  await assertFits();
  await page.keyboard.press('PageUp');
  assert.equal(await page.locator('#mapPickerList').evaluate(n => n === document.activeElement), true);
  await page.locator('[data-map-category="冰河"]').click();
  await page.locator('#mapPickerItem').uncheck();
  assert.ok((await visibleIds()).every(id => catalog.find(t => t.id === id).gameType !== 'item'));
  await page.locator('#mapPickerSpeed').uncheck();
  assert.equal((await visibleIds()).length, 0);
  assert.ok(await page.locator('.pickerEmpty').isVisible());
  await page.locator('#mapPickerItem').check();
  assert.ok((await visibleIds()).every(id => catalog.find(t => t.id === id).gameType === 'item'));
  await page.locator('#mapPickerSearch').fill('不存在的地图');
  assert.ok(await page.locator('.pickerEmpty').isVisible());
  await page.keyboard.press('Escape');
  // Native search fields consume the first Escape to clear their text.
  if (await page.locator('#mapPickerDialog').evaluate(n => n.open)) await page.keyboard.press('Escape');
  await page.locator('#mapPickerDialog').waitFor({ state: 'hidden' });
  assert.equal(await page.locator('#mapPickerDialog').evaluate(n => n.open), false);
  assert.equal(await page.locator('#mapPickerOpen').evaluate(n => n === document.activeElement), true);

  await page.locator('#mapPickerOpen').click();
  await page.locator('[data-map-category="滨海大道"]').click();
  await page.locator('#mapPickerSearch').fill('beach_R04');
  await page.locator('[data-picker-track="beach_R04"]').click();
  assert.equal(await page.locator('[data-picker-track="beach_R04"]').getAttribute('aria-pressed'), 'true');
  assert.equal(await page.evaluate(() => window.__sectionViewer.state().track), 'village_R03');
  // Modal keyboard shortcuts must not navigate the underlying route.
  await page.keyboard.press('ArrowRight'); await page.keyboard.press('f');
  assert.equal(await page.evaluate(() => window.__sectionViewer.state().selected), original.selected);
  assert.equal(await page.evaluate(() => window.__sectionViewer.state().view), original.view);
  await page.locator('#mapPickerCancel').click();
  assert.equal(await page.evaluate(() => window.__sectionViewer.state().track), 'village_R03');

  await page.locator('#mapPickerOpen').click();
  await page.locator('#mapPickerSearch').fill('village_R03_rvs');
  const reverse = page.locator('[data-picker-track="village_R03_rvs"]');
  assert.ok(await reverse.locator('.reverseMark').isVisible());
  const imageLoaded = await reverse.locator('img').evaluate(async image => {
    await image.decode(); return image.naturalWidth > 0;
  });
  assert.equal(imageLoaded, true);
  await page.locator('#mapPickerClose').click();
  await selectViewerTrack(page, 'beach_R04');
  await ready('beach_R04');
  assert.equal(await page.evaluate(() => window.__sectionViewerError), undefined);
  assert.equal(await page.locator('#mapPickerOpen').getAttribute('data-track'), 'beach_R04');
  assert.equal(await page.evaluate(() => window.__sectionViewer.state().sectionCount), 53);

  await page.locator('#mapPickerOpen').click();
  await page.locator('[data-map-category="城镇"]').click();
  await page.locator('#mapPickerSearch').fill('城镇');
  assert.ok((await visibleIds()).length > 0);
  await page.locator('#mapPickerSearch').fill('');
  await page.locator('[data-map-category="滨海大道"]').click();
  await page.locator('#mapPickerList').focus();
  await page.keyboard.press('PageDown');
  await page.locator('[data-picker-track="beach_R04"]').click();
  await page.locator('[data-picker-track="beach_R04"] img').evaluate(image => image.decode());
  await page.screenshot({ path: path.join(output, 'training-style-map-picker.png') });
  await page.setViewportSize({ width: 1100, height: 800 });
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await assertFits();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForFunction(() => getComputedStyle(document.querySelector('.pickerPageGrid')).gridTemplateColumns.split(' ').length === 2);
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await assertFits();
  await page.screenshot({ path: path.join(output, 'training-style-map-picker-mobile.png') });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.locator('#mapPickerClose').click();
  assert.deepEqual(errors, []); assert.deepEqual(failures, []);
  const result = { passed: true, catalogIds: catalog.length, boundedCards: firstPage.length,
    checked: ['category', 'Chinese/ID search', 'item/speed filters', 'reverse thumbnail', 'scroll/key paging',
      'draft/cancel/Escape', 'confirm map switch', 'modal shortcut isolation', 'desktop/mobile fit'], errors, failures };
  writeFileSync(path.join(output, 'map-picker-audit.json'), JSON.stringify(result, null, 2));
  console.log(JSON.stringify(result));
} finally { await browser.close(); }
