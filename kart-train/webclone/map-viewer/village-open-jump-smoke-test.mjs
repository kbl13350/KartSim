// Only the user's reported plaza and ramp, plus opt-in/lifecycle isolation.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdirSync,writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { selectViewerTrack } from './picker-test-helpers.mjs';
import { buildSectionSurface,surfaceArea } from './section-surface.mjs';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
const {chromium}=createRequire(path.join(root,'.cache/map-viewer-test/package.json'))('playwright');
const output=path.join(root,'.cache/map-viewer/evidence');mkdirSync(output,{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const page=await browser.newPage({viewport:{width:1680,height:1100},reducedMotion:'reduce'});
const errors=[],failures=[];
page.on('pageerror',e=>errors.push(e.message));
page.on('console',m=>{if(m.type()==='error')errors.push(m.text());});
page.on('requestfailed',r=>failures.push(`${r.url()} ${r.failure()?.errorText}`));
const state=()=>page.evaluate(()=>__sectionViewer.state());
async function select(label){
  await page.locator(`[data-segment="village_R03:${label}"]`).click();
  await page.waitForFunction(()=>!__sectionViewer.state().cameraTransitionActive);return state();
}
async function walls(enabled){
  await page.locator('#walls').setChecked(enabled);
  await page.waitForFunction(v=>__sectionViewer.state().wallConstraintsEnabled===v&&!__sectionViewer.state().wallConstraintsComputing,enabled);
}
try {
  await page.goto(new URL('?track=village_R03',process.env.VIEWER_URL||'http://127.0.0.1:8799/').href);
  await page.waitForFunction(()=>window.__sectionViewerError||window.__sectionViewer?.state().renderedFrames>0,null,{timeout:240000});
  assert.equal(await page.evaluate(()=>window.__sectionViewerError),undefined);
  const snapshot=await page.evaluate(()=>__sectionViewer.snapshot());
  const plaza=await select('S003');
  assert.equal(plaza.jumpAnalysisEnabled,false);assert.deepEqual(plaza.selectedJumpRoutes,[]);
  assert.equal(plaza.selectedEnvelopeSearchSkipped,null);assert.ok(plaza.selectedEnvelopeExpansions>=2);
  assert.ok(plaza.selectedSurfaceBounds.min[0]<104&&plaza.selectedSurfaceBounds.max[0]>327);
  assert.ok(plaza.selectedSurfaceArea>37000&&plaza.selectedSurfaceArea<38000);
  assert.ok(plaza.selectedSourceTriangles.includes(3141)&&plaza.selectedSourceTriangles.includes(3231));
  await page.locator('#side-surfaces').uncheck();
  await page.locator('#focus').click();await page.waitForFunction(()=>!__sectionViewer.state().cameraTransitionActive);
  await page.screenshot({path:path.join(output,'village_R03-S003-full-plaza.png')});
  await page.locator('#side-surfaces').check();
  await walls(true);const plazaWalls=await state();
  // The old ±4 m seed band also seeded a detached fountain platform 1 m above
  // the roadway. Compare the actual road level, not the old combined area.
  const full=await page.evaluate(()=>__sectionViewer.snapshot({includeCollision:true}));
  const vec=([x,y,z])=>({x,y,z});
  const floors=full.collisionTriangles.filter(t=>Math.abs(t.normal[1])>.5).map(t=>({
    a:vec(t.a),b:vec(t.b),c:vec(t.c),normal:vec(t.normal),
    roadDescriptor:{road:{attributes:t.reset?[{name:'surface',value:'리셋'}]:[]}},
  }));
  const segment=full.segments.find(s=>s.id==='village_R03:S003');
  const originalSurface=buildSectionSurface(segment,floors);
  const guideHeight=segment.frames3d[0][1];
  const raised=originalSurface.patches.filter(p=>p.vertices3d.every(v=>v[1]>guideHeight+.8));
  const raisedArea=raised.reduce((n,p)=>n+surfaceArea(p.vertices3d),0);
  assert.ok(raisedArea>3000&&raisedArea<3100,'Identify the actual detached raised platform');
  const roadArea=originalSurface.area-raisedArea;
  assert.ok(plazaWalls.selectedSurfaceArea>roadArea*.99&&plazaWalls.selectedSurfaceArea<=roadArea,
    'Retain over 99% of the full circular road while removing unreachable raised seeds');
  assert.ok(plazaWalls.selectedSurfaceBounds.min[0]<104&&plazaWalls.selectedSurfaceBounds.max[0]>327);
  assert.ok(raised.every(p=>!plazaWalls.selectedSourceTriangles.includes(p.triangleIndex)));
  assert.deepEqual(plazaWalls.selectedWallCoverageAudit.issues,[]);
  await walls(false);assert.equal((await state()).selectedSurfaceArea,plaza.selectedSurfaceArea);

  const original=await select('S054');
  await page.locator('#jumps').check();
  const jump=await state();
  assert.equal(jump.selectedJumpSkipped,null);assert.equal(jump.selectedJumpRoutes.length,1);
  const route=jump.selectedJumpRoutes[0];
  assert.equal(route.targetSegment,'village_R03:S056');
  assert.deepEqual(route.rampTriangles,[750,751]);assert.deepEqual(route.viaSections,['village_R03:S055']);
  assert.ok(route.horizontalDistance>65&&route.horizontalDistance<85);
  assert.ok(route.to[1]<route.from[1]);assert.ok(route.path.some(p=>p[1]>route.from[1]+3));
  assert.equal(jump.selectedVisibleJumpArcs,1);
  assert.equal(jump.selectedSurfaceArea,original.selectedSurfaceArea);
  assert.deepEqual(jump.selectedSourceTriangles,original.selectedSourceTriangles);
  assert.match(await page.locator('#jump-note').innerText(),/简化弹道.*未验证车辆物理/);
  await page.locator('#slice').check();
  assert.ok((await state()).sliceCeiling>Math.max(...route.path.map(p=>p[1])));
  await page.locator('#slice').uncheck();
  await page.locator('#focus').click();await page.waitForFunction(()=>!__sectionViewer.state().cameraTransitionActive);
  // Inspect from the opposite side of the native scene's visibility sectors.
  // This is an ordinary OrbitControls drag/zoom on the actual rendered map.
  const viewport=await page.locator('#viewport canvas').boundingBox();
  const x=viewport.x+viewport.width*.5,y=viewport.y+viewport.height*.5;
  await page.mouse.move(x,y);await page.mouse.down();
  await page.mouse.move(x+viewport.height/4,y,{steps:20});await page.mouse.up();
  for(let i=0;i<10;i++)await page.mouse.wheel(0,-100);
  await page.waitForTimeout(600);
  await page.screenshot({path:path.join(output,'village_R03-S054-to-S056-jump.png')});
  await page.locator('#side-surfaces').uncheck();assert.equal((await state()).selectedVisibleJumpArcs,0);
  await page.locator('#side-surfaces').check();assert.equal((await state()).selectedVisibleJumpArcs,1);
  await walls(true);assert.deepEqual((await state()).selectedJumpRoutes,jump.selectedJumpRoutes);
  await walls(false);
  await page.locator('[data-jump-target="village_R03:S056"]').click();
  assert.equal((await state()).selected,'village_R03:S056');
  await select('S054');await page.locator('#jumps').uncheck();
  const restored=await state();
  assert.equal(restored.selectedVisibleJumpArcs,0);assert.deepEqual(restored.selectedJumpRoutes,[]);
  assert.deepEqual(restored.selectedSourceTriangles,original.selectedSourceTriangles);
  assert.equal(restored.selectedSurfaceArea,original.selectedSurfaceArea);
  assert.equal(restored.selectedMarkerCount,original.selectedMarkerCount);
  assert.deepEqual(await page.evaluate(()=>__sectionViewer.snapshot()),snapshot);
  assert.equal(restored.topologyEdgeCount,68);
  await page.setViewportSize({width:1100,height:800});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  assert.equal(await page.evaluate(()=>document.querySelector('#viewport').clientHeight>=150),true);
  // Enabling on a new scene must not reuse the old ramp/landing cache.
  await page.locator('#jumps').check();
  await selectViewerTrack(page,'beach_R04');
  await page.waitForFunction(()=>window.__sectionViewer?.state().track==='beach_R04'&&__sectionViewer.state().renderedFrames>0,null,{timeout:240000});
  const switched=await state();
  assert.ok(switched.selectedJumpRoutes.every(r=>r.targetSegment.startsWith('beach_R04:')));
  assert.equal(await page.locator('[data-jump-target^="village_R03:"]').count(),0);
  assert.equal(await page.locator('#viewport canvas').count(),1);
  assert.deepEqual(errors,[]);assert.deepEqual(failures,[]);
  const audit={passed:true,plazaArea:plaza.selectedSurfaceArea,plazaBounds:plaza.selectedSurfaceBounds,
    plazaWallArea:plazaWalls.selectedSurfaceArea,route,confirmedUnchanged:true,nativeEdges:68,errors,failures};
  writeFileSync(path.join(output,'village_R03-open-jump-audit.json'),JSON.stringify(audit,null,2));
  console.log(JSON.stringify({...audit,route:{...route,path:`${route.path.length} samples`}}));
}finally{await browser.close();}
