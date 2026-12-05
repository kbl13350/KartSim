// Read-only survey of alternate-surface and interrupted-gap candidates.
// Usage: node shortcut-survey.mjs [track] [url]
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const track = process.argv[2] || "village_I02";
const base = process.argv[3] || process.env.VIEWER_URL || "http://127.0.0.1:8799/";
const requireViewer = createRequire(path.join(root, ".cache/map-viewer-test/package.json"));
let chromium;
try { ({ chromium } = requireViewer("playwright")); }
catch { ({ chromium } = requireViewer("playwright-core")); }
const browser = await chromium.launch({
  executablePath: process.env.CHROME_PATH || "C:/Program Files/Google/Chrome/Application/chrome.exe",
  headless: true,
});
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, reducedMotion: "reduce" });
const errors = [];
page.on("pageerror", error => errors.push(error.message));
page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });

try {
  const url = new URL(base);
  url.searchParams.set("track", track);
  await page.goto(url.href);
  await page.waitForFunction(track => window.__sectionViewerError ||
    (window.__sectionViewer?.state().track === track && window.__sectionViewer.state().renderedFrames > 0),
  track, { timeout: 240000 });
  assert.equal(await page.evaluate(() => window.__sectionViewerError), undefined);
  const snapshot = await page.evaluate(() => window.__sectionViewer.snapshot());
  const route = snapshot.segments.map(segment => ({
    id: segment.id,
    engineSection: segment.sectionIds[0],
    exits: segment.exitGates.map(exit => exit.section),
  }));
  const candidates = [];
  for (const segment of snapshot.segments) {
    await page.locator(`[data-segment="${segment.id}"]`).click();
    await page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
    const state = await page.evaluate(() => window.__sectionViewer.state());
    if (!state.selectedAlternateIslands && !state.selectedCandidateRoutes.length) continue;
    candidates.push({
      id: segment.id,
      engineSection: segment.sectionIds[0],
      alternateIslands: state.selectedAlternateIslands,
      alternateTriangles: state.selectedAlternateTriangles.length,
      candidateRoutes: state.selectedCandidateRoutes.map(route => ({
        entryGateIndex: route.entryGateIndex,
        exitGateIndex: route.exitGateIndex,
        islandIndices: route.islandIndices,
        sourceTriangles: route.sourceTriangles.length,
        gaps: route.gaps.map(gap => ({
          horizontalDistance: Number(gap.horizontalDistance.toFixed(2)),
          heightDelta: Number(gap.heightDelta.toFixed(2)),
        })),
      })),
    });
  }
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({ track, sections: snapshot.segments.length, route, candidates, errors }, null, 2));
} finally {
  await browser.close();
}
