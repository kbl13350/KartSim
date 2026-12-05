// Explicit one-map audit. Loads original assets read-only; writes evidence only
// to this checkout. Does not turn a geometric check into a drivability claim.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildSectionSurface, constrainSurfaceByWalls } from './section-surface.mjs';
import { createWallIndex } from './section-walls.mjs';
import { sectionGateLayout, analyzeRouteTopology } from './section-route.mjs';
import { auditWallCoverage } from './section-coverage-audit.mjs';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
const track=process.argv[2];
if (!track||!/^[A-Za-z0-9_]+$/.test(track)) throw new Error('Usage: node coverage-audit.mjs TRACK [--screenshots] [--require-complete]');
const screenshots=process.argv.includes('--screenshots');
const output=path.join(root,'.cache/map-viewer/evidence',`${track}-coverage-audit`);
mkdirSync(output,{recursive:true});
const {chromium}=createRequire(path.join(root,'.cache/map-viewer-test/package.json'))('playwright');
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const page=await browser.newPage({viewport:{width:1680,height:1000},reducedMotion:'reduce'});
const errors=[],failures=[],sections=[];
page.on('pageerror',e=>errors.push(e.message));
page.on('console',m=>{if(m.type()==='error')errors.push(m.text());});
page.on('requestfailed',r=>failures.push(`${r.url()} ${r.failure()?.errorText}`));
const vec=([x,y,z])=>({x,y,z});
try {
  const url=new URL(process.env.VIEWER_URL||'http://127.0.0.1:8799/');
  url.searchParams.set('track',track);url.searchParams.set('walls','1');
  await page.goto(url.href);
  await page.waitForFunction(()=>window.__sectionViewerError||window.__sectionViewer?.state().renderedFrames>0,null,{timeout:240000});
  assert.equal(await page.evaluate(()=>window.__sectionViewerError),undefined);
  const snapshot=await page.evaluate(()=>__sectionViewer.snapshot({includeCollision:true}));
  const sourceText=JSON.stringify(snapshot);
  const collision=snapshot.collisionTriangles.map(t=>({a:vec(t.a),b:vec(t.b),c:vec(t.c),normal:vec(t.normal),
    roadDescriptor:{road:{attributes:t.reset?[{name:'surface',value:'리셋'}]:[]}}}));
  const triangles=collision.filter(t=>Math.abs(t.normal.y)>.5),wallIndex=createWallIndex(collision);
  assert.equal(triangles.length,snapshot.surfacePartition.patches.length);
  const raw=[];
  for (const segment of snapshot.segments) raw[segment.sectionIds[0]]={outgoing:segment.exitGates};
  const topology=analyzeRouteTopology(raw,snapshot.segments.find(s=>s.id===snapshot.startSegment).sectionIds[0]);
  if (screenshots) await page.locator('#colors').uncheck();
  for (const segment of snapshot.segments) {
    const context={afterFinal:topology.afterFinal.has(segment.sectionIds[0])};
    const reachable=topology.reachable.has(segment.sectionIds[0]);
    const before=reachable?buildSectionSurface(segment,triangles,undefined,context):{area:0,points:[],patches:[]};
    const after=constrainSurfaceByWalls(before,segment,wallIndex,undefined,context);
    const audit=auditWallCoverage(before,after,sectionGateLayout(segment,undefined,context).frames);
    await page.locator(`[data-segment="${segment.id}"]`).click();
    await page.waitForFunction(()=>!__sectionViewer.state().cameraTransitionActive);
    const state=await page.evaluate(()=>__sectionViewer.state());
    const skipped=state.selectedWallSkipped??state.selectedSurfaceSkipped;
    if (!skipped) {
      assert.ok(Math.abs(state.selectedSurfaceArea-after.area)<.02,`${segment.id}: live and reproducible offline geometry agree`);
      assert.deepEqual(audit.issues.filter(code=>code!=='WALL_GUIDE_COVERAGE_LOSS'),[],`${segment.id}: geometry invariants`);
      assert.deepEqual(state.selectedWallCoverageAudit,audit,`${segment.id}: live audit is exposed`);
    }
    if (screenshots) {
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      await page.screenshot({path:path.join(output,`${segment.id.split(':').at(-1)}.png`)});
    }
    sections.push({id:segment.id,reachable,beforeArea:before.area,area:state.selectedSurfaceArea,
      bounds:state.selectedSurfaceBounds,skipped,audit,sourceTriangles:state.selectedSourceTriangles,
      beforeSourceTriangles:[...new Set(before.patches.map(p=>p.triangleIndex))],
      envelopeWarning:state.selectedEnvelopeSearchSkipped,narrowConnections:state.selectedWallNarrowConnections});
  }
  await page.locator('#walls').uncheck();
  for (const row of sections) {
    await page.locator(`[data-segment="${row.id}"]`).click();
    const state=await page.evaluate(()=>__sectionViewer.state());
    assert.ok(Math.abs(state.selectedSurfaceArea-row.beforeArea)<.02,`${row.id}: original area restored`);
    assert.deepEqual(state.selectedSourceTriangles,row.beforeSourceTriangles,`${row.id}: original picking sources restored`);
    row.restored=true;
  }
  assert.equal(JSON.stringify(await page.evaluate(()=>__sectionViewer.snapshot({includeCollision:true}))),sourceText,
    'Full original collision geometry and topology remain unchanged');
  assert.deepEqual(errors,[]);assert.deepEqual(failures,[]);
  const skipped=sections.filter(s=>s.skipped).map(s=>({id:s.id,code:s.skipped}));
  const review=sections.filter(s=>s.audit.issues.length).map(s=>({id:s.id,codes:s.audit.issues}));
  const result={track,checked:sections.length,skipped,review,
    scope:'All native sections; collision geometry, guide support, exact restoration and screenshots. No vehicle physics certification.',
    sections,errors,failures};
  writeFileSync(path.join(output,'audit.json'),JSON.stringify(result,null,2));
  console.log(JSON.stringify({track,checked:sections.length,skipped,review,output,errors,failures}));
  if (process.argv.includes('--require-complete')) { assert.deepEqual(skipped,[]);assert.deepEqual(review,[]); }
} finally { await browser.close(); }
