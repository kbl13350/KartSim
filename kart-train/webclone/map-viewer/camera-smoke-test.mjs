// Exercise actual rendered camera motion, interruptions and accessibility preferences.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const { chromium } = createRequire(path.join(root, '.cache/map-viewer-test/package.json'))('playwright');
const output = path.join(root, '.cache/map-viewer/evidence');
mkdirSync(output, { recursive: true });
const base = process.env.VIEWER_URL || 'http://127.0.0.1:8799/';
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH ||
  'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 },
  reducedMotion: 'no-preference', recordVideo: { dir: path.join(root, '.cache/map-viewer/video-raw'),
    size: { width: 1440, height: 1000 } } });
const page = await context.newPage(), video = page.video();
const errors = [], failed = [], results = [];
page.on('pageerror', e => errors.push(e.message));
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
page.on('requestfailed', r => failed.push(`${r.url()} ${r.failure()?.errorText}`));
const state = () => page.evaluate(() => window.__sectionViewer.state());
const settle = () => page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
const node = id => page.locator(`[data-node="${id}"]`);
const closeVector = (a, b, tolerance = 1e-6) => assert.ok(a.every((v, i) => Math.abs(v - b[i]) < tolerance), `${a} != ${b}`);
const center = bounds => bounds.min.map((v, k) => (v + bounds.max[k]) / 2);
async function ready(track) {
  await page.waitForFunction(track => window.__sectionViewerError ||
    (window.__sectionViewer?.state().track === track && window.__sectionViewer.state().renderedFrames > 0),
  track, { timeout: 180000 });
  assert.equal(await page.evaluate(() => window.__sectionViewerError), undefined);
}
try {
  for (const track of ['beach_R04', 'village_R01', 'mine_R01']) {
    await page.goto(new URL(`?track=${track}`, base).href, { waitUntil: 'domcontentloaded' });
    await ready(track);
    assert.equal((await state()).cameraTransitionActive, false, 'Initial overview should be instant');
    // Observe from inside the page, so protocol latency cannot hide the initial pose.
    const flight = await page.evaluate(async id => {
      const read = () => {
        const s = window.__sectionViewer.state();
        return { camera: s.camera, target: s.target, active: s.cameraTransitionActive, progress: s.cameraTransitionProgress };
      };
      const before = read();
      document.querySelector(`[data-node="${id}"]`).dispatchEvent(new MouseEvent('click', { bubbles: true }));
      const immediate = read(), bounds = window.__sectionViewer.state().selectedBounds, samples = [];
      do {
        await new Promise(requestAnimationFrame);
        samples.push(read());
      } while (samples.at(-1).active);
      return { before, immediate, bounds, samples };
    }, `${track}:S025`);
    assert.equal(flight.immediate.active, true);
    closeVector(flight.before.camera, flight.immediate.camera);
    closeVector(flight.before.target, flight.immediate.target);
    const destination = center(flight.bounds);
    const axis = destination.map((v, k) => Math.abs(v - flight.before.target[k])).indexOf(
      Math.max(...destination.map((v, k) => Math.abs(v - flight.before.target[k]))));
    let previous = 0, early = false, late = false, angularTravel = 0;
    let angle = Math.atan2(flight.before.camera[0] - flight.before.target[0], flight.before.camera[2] - flight.before.target[2]);
    for (const sample of flight.samples) {
      assert.ok([...sample.camera, ...sample.target].every(Number.isFinite));
      assert.ok(sample.progress >= previous && sample.progress <= 1, 'Motion time advances monotonically');
      const fraction = (sample.target[axis] - flight.before.target[axis]) / (destination[axis] - flight.before.target[axis]);
      assert.ok(fraction >= -1e-8 && fraction <= 1 + 1e-8, 'Do not overshoot the target');
      if (sample.progress > .08 && sample.progress < .35) { assert.ok(fraction < sample.progress); early = true; }
      if (sample.progress > .65 && sample.progress < .92) { assert.ok(fraction > sample.progress); late = true; }
      const nextAngle = Math.atan2(sample.camera[0] - sample.target[0], sample.camera[2] - sample.target[2]);
      angularTravel += Math.abs(Math.atan2(Math.sin(nextAngle - angle), Math.cos(nextAngle - angle)));
      angle = nextAngle;
      previous = sample.progress;
    }
    assert.ok(early && late, 'Observe both the ease-in and ease-out portions of the rendered flight');
    assert.ok(angularTravel <= Math.PI + 1e-6, 'Take the short orbit rather than making a full spin');
    closeVector(flight.samples.at(-1).target, destination);
    assert.equal(flight.samples.at(-1).active, false);
    results.push({ track, sampledFrames: flight.samples.length, easeIn: early, easeOut: late });
  }

  const reroute = await page.evaluate(async () => {
    const read = () => {
      const s = window.__sectionViewer.state();
      return { camera: s.camera, target: s.target, selected: s.selected, active: s.cameraTransitionActive };
    };
    document.querySelector('[data-node="mine_R01:S026"]').dispatchEvent(new MouseEvent('click'));
    while (window.__sectionViewer.state().cameraTransitionProgress < .25) await new Promise(requestAnimationFrame);
    const before = read();
    document.querySelector('[data-segment="mine_R01:S060"]').click();
    return { before, after: read() };
  });
  assert.equal(reroute.before.active, true);
  assert.equal(reroute.after.active, true);
  assert.equal(reroute.after.selected, 'mine_R01:S060');
  closeVector(reroute.before.camera, reroute.after.camera);
  closeVector(reroute.before.target, reroute.after.target);
  await settle();
  closeVector((await state()).target, center((await state()).selectedBounds));

  await page.getByRole('button', { name: '上一段', exact: true }).click();
  assert.equal((await state()).cameraTransitionActive, true);
  await settle();
  await page.getByRole('button', { name: '全图', exact: true }).click();
  assert.equal((await state()).cameraTransitionActive, true);
  await settle();
  await page.keyboard.press('f');
  assert.equal((await state()).cameraTransitionActive, true);
  await settle();

  await node('mine_R01:S026').click();
  await page.waitForFunction(() => window.__sectionViewer.state().cameraTransitionProgress > .1);
  const rect = await page.locator('#viewport canvas').boundingBox();
  await page.mouse.move(rect.x + rect.width * .6, rect.y + rect.height * .4);
  await page.mouse.wheel(0, -120);
  assert.equal((await state()).cameraTransitionActive, false, 'Wheel takes over immediately');
  await node('mine_R01:S035').click();
  await page.waitForFunction(() => window.__sectionViewer.state().cameraTransitionProgress > .1);
  await page.mouse.move(rect.x + rect.width * .6, rect.y + rect.height * .4);
  await page.mouse.down();
  assert.equal((await state()).cameraTransitionActive, false, 'Drag takes over immediately');
  const beforeDrag = (await state()).camera;
  await page.mouse.move(rect.x + rect.width * .7, rect.y + rect.height * .45, { steps: 6 });
  await page.mouse.up();
  assert.notDeepEqual((await state()).camera, beforeDrag);

  await page.emulateMedia({ reducedMotion: 'reduce' });
  await node('mine_R01:S060').click();
  const reduced = await state();
  assert.equal(reduced.cameraTransitionActive, false, 'Honor the OS/browser reduced-motion preference');
  closeVector(reduced.target, center(reduced.selectedBounds));
  await page.emulateMedia({ reducedMotion: 'no-preference' });

  // The final few seconds of the actual browser recording demonstrate the passing behavior.
  await node('mine_R01:S025').click();
  await settle();
  const demoStart = Date.now();
  await page.waitForTimeout(350);
  for (const id of ['S026', 'S028', 'S035']) {
    await node(`mine_R01:${id}`).click();
    await settle();
    await page.waitForTimeout(450);
  }
  const demoSeconds = (Date.now() - demoStart) / 1000;
  assert.deepEqual(errors, []);
  assert.deepEqual(failed, []);
  await context.close();
  const artifact = path.join(output, 'mine_R01-camera-ease.mp4');
  execFileSync('ffmpeg', ['-y', '-v', 'error', '-sseof', String(-demoSeconds), '-i', await video.path(),
    '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', artifact]);
  console.log(JSON.stringify({ status: 'passed', results, checks: ['no-initial-flight', 'no-instant-jump',
    'ease-in-and-out', 'short-orbit', 'exact-final-target', 'reroute-without-jump', 'prev-overview-focus',
    'wheel-and-drag-interrupt', 'reduced-motion', 'no-browser-errors'], video: artifact }, null, 2));
} finally {
  await browser.close();
}
