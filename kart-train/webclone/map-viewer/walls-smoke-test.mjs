// Targeted opt-in experiment on the real 城镇高速公路, not a catalog-wide audit.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildSectionSurface, constrainSurfaceByWalls } from './section-surface.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const { chromium } = createRequire(path.join(root, '.cache/map-viewer-test/package.json'))('playwright');
const output = path.join(root, '.cache/map-viewer/evidence');
mkdirSync(output, { recursive: true });
const base = process.env.VIEWER_URL || 'http://127.0.0.1:8799/';
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH ||
  'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' });
const errors = [], failures = [];
context.on('page', page => {
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
  page.on('requestfailed', request => failures.push(`${request.url()} ${request.failure()?.errorText}`));
});
const page = await context.newPage();
const state = () => page.evaluate(() => window.__sectionViewer.state());
const ready = () => page.waitForFunction(() => window.__sectionViewerError || window.__sectionViewer?.state().renderedFrames > 0,
  null, { timeout: 240000 });
async function select(label) {
  await page.locator(`[data-segment="village_R01:${label}"]`).click();
  await page.waitForFunction(() => !window.__sectionViewer.state().cameraTransitionActive);
  return state();
}
async function walls(enabled) {
  await page.locator('#walls').setChecked(enabled);
  await page.waitForFunction(enabled => {
    const s = window.__sectionViewer.state();
    return s.wallConstraintsEnabled === enabled && !s.wallConstraintsComputing;
  }, enabled, { timeout: 60000 });
  await page.waitForFunction(() => document.querySelector('#loading').hidden);
}
const subtract = (a,b) => a.map((n,k) => n-b[k]);
const cross = (a,b) => [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const dot = (a,b) => a.reduce((sum,n,k) => sum+n*b[k],0);
const unit = a => a.map(n => n/Math.hypot(...a));
const vec = ([x,y,z]) => ({ x,y,z });
const center = polygon => [0,1,2].map(k => polygon.reduce((sum,p) => sum+p[k],0)/polygon.length);
function project(point, pose, rect) {
  const forward = unit(subtract(pose.target,pose.camera)), right = unit(cross(forward,[0,1,0])), up = cross(right,forward);
  const delta = subtract(point,pose.camera), depth = dot(delta,forward), tangent = Math.tan(pose.cameraFov*Math.PI/360);
  const x = dot(delta,right)/(depth*tangent*pose.cameraAspect), y = dot(delta,up)/(depth*tangent);
  return depth > 0 && Math.abs(x) < .9 && Math.abs(y) < .8
    ? { x: rect.x+(x+1)*rect.width/2, y: rect.y+(1-y)*rect.height/2 } : null;
}
function inside(point, polygon) {
  let positive = false, negative = false;
  for (let i=0;i<polygon.length;i++) {
    const a = polygon[i], b = polygon[(i+1)%polygon.length];
    const d = (b[0]-a[0])*(point[2]-a[2])-(b[2]-a[2])*(point[0]-a[0]);
    positive ||= d>1e-5; negative ||= d< -1e-5;
  }
  return !(positive && negative);
}

function rayHits(point,pose,patches) {
  const origin=pose.camera,direction=unit(subtract(point,origin));
  for (const patch of patches) for (let i=1;i+1<patch.vertices3d.length;i++) {
    // Picking uses Float32 native BufferGeometry, including narrow fragments.
    const [a,b,c]=[patch.vertices3d[0],patch.vertices3d[i],patch.vertices3d[i+1]].map(p=>p.map(Math.fround));
    const e1=subtract(b,a),e2=subtract(c,a),h=cross(direction,e2),det=dot(e1,h);
    if (Math.abs(det)<1e-9) continue;
    const s=subtract(origin,a),u=dot(s,h)/det;
    if (u<0||u>1) continue;
    const q=cross(s,e1),v=dot(direction,q)/det;
    if (v>=0&&u+v<=1&&dot(e2,q)/det>0) return true;
  }
  return false;
}

try {
  await page.goto(new URL('?track=village_R01',base).href);
  await ready();
  assert.equal(await page.evaluate(() => window.__sectionViewerError), undefined);
  const initial = await state();
  assert.equal(initial.track, 'village_R01');
  assert.equal(initial.sectionCount,61);
  assert.equal(initial.staticWallTriangles,0,'No wall index or wall surfaces on the default path');
  assert.equal(initial.wallConstraintsEnabled,false);
  assert.equal(initial.wallConstraintsReady,false);
  assert.equal(await page.locator('#walls').isChecked(),false);
  assert.match(await page.locator('#mapPickerOpen').innerText(),/高速公路/);
  const snapshot = await page.evaluate(() => window.__sectionViewer.snapshot());
  await page.evaluate(() => { window.__wallCanvas = document.querySelector('#viewport canvas'); });
  const original = await select('S036');
  await page.screenshot({ path:path.join(output,'village_R01-S036-walls-off.png') });
  const started = performance.now();
  await walls(true);
  const computationMs = performance.now()-started;
  const refined = await state();
  const collisionSnapshot=await page.evaluate(()=>__sectionViewer.snapshot({includeCollision:true}));
  assert.equal(refined.staticWallTriangles,collisionSnapshot.collisionTriangles.filter(t=>!t.reset).length);
  assert.equal(refined.selectedWallSkipped,null);
  assert.ok(refined.selectedSurfaceArea > 0 && refined.selectedSurfaceArea < original.selectedSurfaceArea*.5);
  assert.ok(refined.selectedWallFaces.length > 0);
  assert.deepEqual(refined.camera,original.camera,'The switch must keep the current camera position');
  assert.deepEqual(refined.target,original.target);
  assert.equal(await page.evaluate(() => document.querySelector('#viewport canvas') === __wallCanvas),true);
  assert.match(await page.locator('#wall-note').innerText(),/非车宽安全区/);
  assert.equal(new URL(page.url()).searchParams.get('walls'),'1');
  await page.screenshot({ path:path.join(output,'village_R01-S036-walls-on.png') });
  const checks = [{ section:'S036',before:original.selectedSurfaceArea,after:refined.selectedSurfaceArea,
    removed:refined.selectedWallRemovedArea,wallFaces:refined.selectedWallFaces.length }];
  await walls(false);
  const restored = await state();
  assert.equal(restored.selectedSurfaceArea,original.selectedSurfaceArea);
  assert.deepEqual(restored.selectedSourceTriangles,original.selectedSourceTriangles);
  assert.deepEqual(restored.selectedSurfaceBounds,original.selectedSurfaceBounds);
  assert.equal(restored.selectedMarkerCount,original.selectedMarkerCount);
  assert.equal(await page.locator('#wall-note').isVisible(),false);
  assert.equal(new URL(page.url()).searchParams.has('walls'),false);
  for (const section of ['S035','S031','S019']) {
    const before = await select(section);
    await walls(true);
    const after = await state();
    assert.equal(after.selectedWallSkipped,null);
    assert.ok(after.selectedSurfaceArea > 0 && after.selectedSurfaceArea <= before.selectedSurfaceArea);
    if (section==='S019') assert.ok(after.selectedSurfaceArea > before.selectedSurfaceArea*.95,'Preserve the steep ramp');
    checks.push({ section,before:before.selectedSurfaceArea,after:after.selectedSurfaceArea,removed:after.selectedWallRemovedArea });
    await walls(false);
    assert.equal((await state()).selectedSurfaceArea,before.selectedSurfaceArea);
  }
  assert.deepEqual(await page.evaluate(() => window.__sectionViewer.snapshot()),snapshot,'Never alter source routes/partition');

  // Find a real floor region removed by the walls and click it in both modes.
  // Rounded export geometry only locates a candidate point; the browser raycasts
  // the full-precision original/refined native picking meshes in both cases.
  const { collisionWalls } = await page.evaluate(() => window.__sectionViewer.snapshot({ includeWalls:true }));
  const floor = collisionSnapshot.collisionTriangles.filter(t=>Math.abs(t.normal[1])>.5).map(t=>({
    a:vec(t.a),b:vec(t.b),c:vec(t.c),normal:vec(t.normal),
    roadDescriptor:{road:{attributes:t.reset?[{name:'surface',value:'리셋'}]:[]}},
  }));
  const segment = snapshot.segments.find(s => s.id==='village_R01:S036');
  const before = buildSectionSurface(segment,floor);
  const after = constrainSurfaceByWalls(before,segment,{ query:(min,max) => collisionWalls.filter(w =>
    [0,1,2].every(k => w.min[k]<=max[k] && w.max[k]>=min[k])) });
  const removedPoints = before.patches.map(p => center(p.vertices3d)).filter(point =>
    !after.patches.some(p => inside(point,p.vertices3d)));
  await select('S036');
  const pickingPose = await state(), pickingRect = await page.locator('#viewport canvas').boundingBox();
  const point = removedPoints.find(point => project(point,pickingPose,pickingRect));
  assert.ok(point,'Find an actual removed surface inside the inspection camera');
  const pickingCheck = { point };

  await page.setViewportSize({ width:1100,height:800 });
  await select('S036'); await walls(true);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth>innerWidth),false);
  assert.equal(await page.evaluate(() => document.querySelector('#viewport').clientHeight>=150),true);

  // Fresh real scene: exercise rapid toggles and dispose during deferred work.
  const api = await context.newPage();
  await api.route('**/viewer.js',route => route.fulfill({ contentType:'text/javascript',body:'// API test host' }));
  await api.goto(base);
  await api.evaluate(async () => {
    const { createMapViewer } = await import('/map-viewer.js');
    window.viewer = createMapViewer();
    window.wallEvents=[]; viewer.on('*',e => wallEvents.push(e));
    await viewer.load('village_R01');
  });
  await api.waitForFunction(() => viewer.state().renderedFrames>0);
  await api.evaluate(() => viewer.selectSection('village_R01:S036'));
  await api.evaluate(() => {
    const toggle=document.querySelector('#walls');
    for (const value of [true,false,true,false]) {
      toggle.checked=value; toggle.dispatchEvent(new Event('change'));
    }
  });
  await api.waitForFunction(() => viewer.state().wallConstraintsReady && !viewer.state().wallConstraintsComputing);
  assert.equal(await api.evaluate(() => viewer.state().wallConstraintsEnabled),false);
  assert.equal(await api.evaluate(() => viewer.state().selectedSurfaceArea),original.selectedSurfaceArea);
  await api.evaluate(() => { const t=document.querySelector('#walls'); t.checked=true; t.dispatchEvent(new Event('change')); });
  await api.waitForFunction(() => viewer.state().wallConstraintsEnabled);
  await api.evaluate(() => viewer.selectSection('village_R01:S036'));
  await api.waitForFunction(() => !viewer.state().cameraTransitionActive);
  // Start from a different selection but retain the camera; an original stale
  // pick mesh would incorrectly select S036 at this real removed floor point.
  await api.evaluate(() => viewer.selectSection('village_R01:S001',{focus:false}));
  await api.waitForFunction(() => {
    const canvas=document.querySelector('#viewport canvas'),s=viewer.state();
    return Math.abs(s.cameraAspect-canvas.clientWidth/canvas.clientHeight)<1e-5;
  });
  // A newly removed thin cap may sit under a real fence. Verify an actual
  // unoccluded original-mesh hit first, then test this SAME point in both modes.
  // A merely projected polygon centroid is not proof that scenery permits it
  // to be selected through the normal user-facing road picking path.
  await api.locator('#walls').uncheck();
  let apiPoint;
  for (const candidate of removedPoints) {
    await api.evaluate(() => viewer.selectSection('village_R01:S001',{focus:false}));
    await api.waitForFunction(() => {
      const canvas=document.querySelector('#viewport canvas'),s=viewer.state();
      return Math.abs(s.cameraAspect-canvas.clientWidth/canvas.clientHeight)<1e-5;
    });
    const pose=await api.evaluate(() => viewer.state());
    // Removing a world point does not imply removing every surface further
    // along that camera ray (e.g. another part of the same bend). Such a hit is
    // legitimate. Select a ray with no remaining S036 intersection instead.
    if (rayHits(candidate,pose,after.patches)) continue;
    const pixel=project(candidate,pose,await api.locator('#viewport canvas').boundingBox());
    if (!pixel) continue;
    await api.mouse.click(pixel.x,pixel.y);
    if (await api.evaluate(() => viewer.state().selected==='village_R01:S036')) { apiPoint=candidate; break; }
  }
  assert.ok(apiPoint,'Find an actual unoccluded original S036 hit inside the removed region');
  pickingCheck.point=apiPoint;
  await api.locator('#walls').check();
  await api.evaluate(() => viewer.selectSection('village_R01:S001',{focus:false}));
  await api.waitForFunction(() => {
    const canvas=document.querySelector('#viewport canvas'),s=viewer.state();
    return Math.abs(s.cameraAspect-canvas.clientWidth/canvas.clientHeight)<1e-5;
  });
  const removedPixel = project(apiPoint,await api.evaluate(() => viewer.state()),await api.locator('#viewport canvas').boundingBox());
  assert.ok(removedPixel);
  await api.mouse.click(removedPixel.x,removedPixel.y);
  assert.notEqual(await api.evaluate(() => viewer.state().selected),'village_R01:S036','Removed road cannot hit stale original S036 geometry');
  pickingCheck.refinedSelection = await api.evaluate(() => viewer.state().selected);
  let retainedHit = false;
  for (const retained of after.patches.map(p => center(p.vertices3d))) {
    await api.evaluate(() => viewer.selectSection('village_R01:S001',{focus:false}));
    const retainedPixel = project(retained,await api.evaluate(() => viewer.state()),await api.locator('#viewport canvas').boundingBox());
    if (!retainedPixel) continue;
    await api.mouse.click(retainedPixel.x,retainedPixel.y);
    if (await api.evaluate(() => viewer.state().selected==='village_R01:S036')) { retainedHit = true; break; }
  }
  assert.equal(retainedHit,true,'Retained S036 road is still clickable with walls enabled');
  pickingCheck.retainedHit = retainedHit;
  await api.locator('#walls').uncheck();
  await api.evaluate(() => viewer.selectSection('village_R01:S001',{focus:false}));
  // The wall-support hint can wrap onto another line. Wait for the real render
  // camera to adopt the changed viewport before projecting a click coordinate.
  await api.waitForFunction(() => {
    const canvas=document.querySelector('#viewport canvas'),s=viewer.state();
    return Math.abs(s.cameraAspect-canvas.clientWidth/canvas.clientHeight)<1e-5;
  });
  const restoredPixel = project(apiPoint,await api.evaluate(() => viewer.state()),await api.locator('#viewport canvas').boundingBox());
  await api.mouse.click(restoredPixel.x,restoredPixel.y);
  assert.equal(await api.evaluate(() => viewer.state().selected),'village_R01:S036','Original picking restored when disabled');
  pickingCheck.restoredSelection = await api.evaluate(() => viewer.state().selected);
  await api.locator('#walls').uncheck();
  await api.evaluate(async () => { await viewer.clear(); await viewer.load('village_R01'); });
  await api.waitForFunction(() => viewer.state().renderedFrames>0);
  await api.evaluate(async () => {
    const t=document.querySelector('#walls'); t.checked=true; t.dispatchEvent(new Event('change'));
    await viewer.dispose();
  });
  await api.waitForTimeout(100);
  assert.equal(await api.locator('#viewport canvas').count(),0);
  assert.equal(await api.evaluate(() => viewer.state().phase),'disposed');
  assert.deepEqual(await api.evaluate(() => wallEvents.filter(e => e.type==='cleanupwarning')),[]);
  await api.close();

  await page.goto(new URL('?track=village_R01&walls=1',base).href);
  await ready();
  assert.equal((await state()).wallConstraintsEnabled,true,'Explicit trial URL opts in');
  await select('S036');
  assert.equal((await state()).selectedSurfaceArea,refined.selectedSurfaceArea);
  await walls(false);
  assert.equal((await state()).selectedSurfaceArea,original.selectedSurfaceArea);
  assert.deepEqual(errors,[]); assert.deepEqual(failures,[]);
  const result = { passed:true,track:'village_R01',defaultOff:true,computationMs,checks,pickingCheck,errors,failures };
  writeFileSync(path.join(output,'village_R01-wall-audit.json'),JSON.stringify(result,null,2));
  console.log(JSON.stringify(result));
} finally { await browser.close(); }
