// Real three-map topology, interaction and layout regression; reference checkout stays read-only.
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
const errors = [], failed = [], results = [];
page.on('pageerror', e => errors.push(e.message));
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
page.on('requestfailed', r => failed.push(`${r.url()} ${r.failure()?.errorText}`));
const state = () => page.evaluate(() => window.__sectionViewer.state());
const node = id => page.locator(`[data-node="${id}"]`);
async function ready(track) {
  await page.waitForFunction(track => window.__sectionViewerError ||
    (window.__sectionViewer?.state().track === track && window.__sectionViewer.state().renderedFrames > 0),
  track, { timeout: 180000 });
  assert.equal(await page.evaluate(() => window.__sectionViewerError), undefined);
}
async function synced(id) {
  assert.equal((await state()).selected, id);
  assert.equal(await node(id).getAttribute('aria-current'), 'true');
  assert.equal(await page.locator('.topology-node[aria-current="true"]').count(), 1);
  assert.equal(await page.locator(`.section-row[data-segment="${id}"]`).getAttribute('aria-current'), 'true');
  const inView = await node(id).evaluate(item => {
    const a = item.getBoundingClientRect(), b = document.getElementById('topology-scroll').getBoundingClientRect();
    return a.top >= b.top && a.bottom <= b.bottom && a.left >= b.left && a.right <= b.right;
  });
  assert.ok(inView, `${id}: selected node should be visible in the topology`);
}
try {
  for (const [track, count] of [['mine_R01', 101], ['beach_R04', 53], ['village_R01', 61]]) {
    await page.goto(new URL(`?track=${track}`, base).href, { waitUntil: 'domcontentloaded' });
    await ready(track);
    const reference = await (await page.request.get(new URL(`api/sections?track=${track}`, base).href)).json();
    assert.equal(await page.locator('.topology-node').count(), count);
    const drawn = await page.locator('.topology-edge').evaluateAll(items => items.map(item => ({
      from: item.dataset.from, to: item.dataset.to, final: item.dataset.final === 'true',
    })));
    assert.deepEqual(drawn, reference.edges.map(edge => ({ from: edge.from, to: edge.to, final: edge.gate.final })));
    assert.equal(await page.locator('.topology-edge.back').count(), 1);
    await synced(reference.startSegment);

    const target = `${track}:${track === 'mine_R01' ? 'S026' : 'S025'}`;
    await node(target).click();
    await synced(target);
    assert.equal((await state()).view, 'section');
    assert.ok((await state()).selectedTriangleCount > 0);
    await page.getByRole('button', { name: '下一段', exact: true }).click();
    await synced(reference.segments.find(item => item.id === target).successors[0]);
    await page.locator(`[data-segment="${target}"]`).click();
    await synced(target);
    const neighbors = reference.edges.filter(edge => edge.from === target || edge.to === target);
    assert.equal(await page.locator('.topology-edge.connected').count(), neighbors.length);
    await page.locator('#topology-scroll').evaluate(item => { item.scrollTop = 0; });
    await page.locator('#topology-locate').click();
    await synced(target);

    if (track === 'mine_R01') {
      assert.match(await page.locator('#topology-summary').innerText(), /S026.*分流.*1 入 \/ 2 出/);
      const branch = reference.segments.find(item => item.id === target);
      assert.deepEqual(branch.successors, ['mine_R01:S027', 'mine_R01:S028']);
      const positions = await Promise.all(branch.successors.map(id => node(id).getAttribute('transform')));
      assert.notEqual(positions[0], positions[1]);
      await page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
      await page.screenshot({ path: path.join(output, 'mine_R01-topology-split.png') });
      await node('mine_R01:S028').focus();
      await page.keyboard.press('Enter');
      await synced('mine_R01:S028');
      await node('mine_R01:S035').click();
      assert.match(await page.locator('#topology-summary').innerText(), /汇流.*2 入 \/ 1 出/);
      await node('mine_R01:S098').click();
      await synced('mine_R01:S098');
      assert.equal(await page.locator('.topology-edge.finish').count(), 1);
      assert.match(await page.locator('.topology-edge.finish').getAttribute('data-from'), /S097$/);
      assert.match(await page.locator('.topology-edge.finish').getAttribute('data-to'), /S098$/);
      assert.equal(await page.locator('.topology-node.unreachable').count(), 2);
      assert.equal(await page.locator('.topology-edge[data-from="mine_R01:S100"],.topology-edge[data-to="mine_R01:S100"]').count(), 0);
      await page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
      await page.screenshot({ path: path.join(output, 'mine_R01-topology-finish.png') });
      await node('mine_R01:S100').click();
      await synced('mine_R01:S100');
      assert.equal((await state()).selectedReachable, false);
      assert.match(await page.locator('#topology-summary').innerText(), /不可达残留/);
      assert.equal(await page.locator('#next').isDisabled(), true);
      await page.locator('#search').fill('S100');
      await node('mine_R01:S099').click();
      await synced('mine_R01:S099');
      assert.equal(await page.locator('.topology-node').count(), 101, 'Search must preserve topology context');
      await page.locator('#search').fill('');
    } else {
      assert.equal(await page.locator('.topology-node.unreachable').count(), 0);
      assert.equal(await page.locator('.topology-edge.finish').count(), track === 'beach_R04' ? 1 : 0);
    }
    for (const size of [{ width: 1100, height: 800 }, { width: 1440, height: 1000 }]) {
      await page.setViewportSize(size);
      await page.locator(`[data-segment="${target}"]`).click();
      await synced(target);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
      const panels = await page.locator('#sections,.topology,#viewport').evaluateAll(items => items.map(item => {
        const r = item.getBoundingClientRect(); return { x: r.x, right: r.right, width: r.width, height: r.height };
      }));
      assert.ok(panels[0].right <= panels[1].x && panels[1].right <= panels[2].x);
      assert.ok(panels[2].width > 600 && panels[2].height > 200, 'Keep a useful 3D viewport');
    }
    results.push({ track, nodes: count, edges: drawn.length });
  }
  assert.deepEqual(errors, []);
  assert.deepEqual(failed, []);
  console.log(JSON.stringify({ status: 'passed', results, checks: ['exact-original-edges', 'cycle-safe-layout',
    'split-and-merge', 'final-and-post-final', 'isolated-remnants', 'node-click-and-keyboard',
    'selection-sync-and-locate', 'search-keeps-context', 'side-by-side-layout', 'resize', 'no-browser-errors'], screenshots: output }, null, 2));
} finally {
  await browser.close();
}
