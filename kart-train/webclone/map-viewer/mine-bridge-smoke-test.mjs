// Targeted regression for the user's upper wooden bridge report, not a full-map audit.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdirSync,writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
const {chromium}=createRequire(path.join(root,'.cache/map-viewer-test/package.json'))('playwright');
const output=path.join(root,'.cache/map-viewer/evidence'); mkdirSync(output,{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const page=await browser.newPage({viewport:{width:1680,height:1000},reducedMotion:'reduce'});
const errors=[],failures=[];
page.on('pageerror',e=>errors.push(e.message));
page.on('console',m=>{if(m.type()==='error')errors.push(m.text());});
page.on('requestfailed',r=>failures.push(`${r.url()} ${r.failure()?.errorText}`));
const state=()=>page.evaluate(()=>__sectionViewer.state());
async function wallMode(value){
  await page.locator('#walls').setChecked(value);
  await page.waitForFunction(value=>__sectionViewer.state().wallConstraintsEnabled===value&&!__sectionViewer.state().wallConstraintsComputing,value);
}
try {
  await page.goto(new URL('?track=mine_R01',process.env.VIEWER_URL||'http://127.0.0.1:8799/').href);
  await page.waitForFunction(()=>window.__sectionViewerError||window.__sectionViewer?.state().renderedFrames>0,null,{timeout:240000});
  assert.equal(await page.evaluate(()=>window.__sectionViewerError),undefined);
  const snapshot=await page.evaluate(()=>__sectionViewer.snapshot());
  await page.locator('[data-segment="mine_R01:S022"]').click();
  await page.waitForFunction(()=>!__sectionViewer.state().cameraTransitionActive);
  const original=await state();
  assert.equal(original.wallConstraintsEnabled,false);
  assert.deepEqual(original.selectedSourceTriangles,[478,479],'Keep the original confirmed lower deck');
  assert.ok(Math.abs(original.selectedSurfaceArea-2493.1730511493106)<1e-6);
  assert.equal(original.selectedCandidateSearchSkipped,null);
  assert.equal(original.selectedCandidateRoutes.length,1);
  assert.equal(original.selectedVisibleCandidateGaps,1);
  assert.equal(original.selectedCandidatesVisible,true);
  const decks=Array.from({length:18},(_,i)=>480+i);
  assert.ok(decks.every(i=>original.selectedAlternateTriangles.includes(i)),'Display BOTH upper decks, including landing after the real gap');
  assert.ok(decks.every(i=>!original.selectedSourceTriangles.includes(i)),'Jump candidacy never becomes confirmed yellow road');
  const gap=original.selectedCandidateRoutes[0].gaps[0];
  assert.ok(gap.horizontalDistance>29 && gap.horizontalDistance<30);
  assert.ok(gap.heightDelta< -5 && gap.heightDelta> -7);
  assert.match(await page.locator('#selection-note').innerText(),/候选旁路.*断口.*跳跃可达性未确认/);
  for(const i of [480,494,496]) {
    const source=await page.evaluate(i=>__sectionViewer.collisionSource(i),i);
    assert.ok(source.mesh[0].startsWith('RoadObj'));
    assert.ok(source.road.attributes.some(a=>a.name==='sound'&&a.value==='나무다리'),'Actual native wooden bridge collision metadata');
  }
  await page.locator('#slice').check();
  assert.ok((await state()).sliceCeiling>157,'Visible elevated candidate contributes to the slice ceiling');
  await page.locator('#slice').uncheck();
  await wallMode(true);
  const refined=await state();
  assert.deepEqual(refined.selectedCandidateRoutes,original.selectedCandidateRoutes);
  assert.deepEqual(refined.selectedAlternateTriangles,original.selectedAlternateTriangles);
  assert.equal(refined.selectedVisibleCandidateGaps,1);
  await page.screenshot({path:path.join(output,'mine_R01-S022-upper-bridge-fixed.png')});
  await page.locator('#side-surfaces').uncheck();
  const hidden=await state();
  assert.equal(hidden.selectedCandidatesVisible,false);
  assert.equal(hidden.selectedVisibleCandidateGaps,0);
  assert.equal(hidden.selectedSurfaceArea,refined.selectedSurfaceArea);
  await page.locator('#side-surfaces').check();
  assert.equal((await state()).selectedVisibleCandidateGaps,1);
  await wallMode(false);
  assert.equal((await state()).selectedSurfaceArea,original.selectedSurfaceArea);
  assert.deepEqual(await page.evaluate(()=>__sectionViewer.snapshot()),snapshot,'Keep original section graph, route samples, gates and mesh untouched');
  assert.equal((await state()).topologyEdgeCount,100,'No new native edges for guessed jumps');
  assert.ok((await page.evaluate(()=>__sectionViewer.report())).issues.some(i=>i.code==='INTERRUPTED_ALTERNATE_CANDIDATE'&&i.sections.includes('mine_R01:S022')));
  await page.setViewportSize({width:1100,height:800});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  assert.equal(await page.evaluate(()=>document.querySelector('#viewport').clientHeight>=150),true);
  assert.deepEqual(errors,[]); assert.deepEqual(failures,[]);
  const result={passed:true,confirmedSources:original.selectedSourceTriangles,candidateSources:original.selectedAlternateTriangles,
    gap,wallModePreservesCandidates:true,candidateToggleWorks:true,topologyEdges:100,errors,failures};
  writeFileSync(path.join(output,'mine_R01-upper-bridge-audit.json'),JSON.stringify(result,null,2));
  console.log(JSON.stringify(result));
}finally{await browser.close();}
