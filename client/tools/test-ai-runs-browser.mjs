// Run against an isolated kart-data database and a built client (no HMR).
// npm run build; npx vite preview --port 8781
// PLAYWRIGHT_MODULE=/path/to/playwright/index.mjs AI_INPUT_FIXTURE=/path/to/input.json node tools/test-ai-runs-browser.mjs
import assert from 'node:assert/strict';
import { readFileSync, mkdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE ?? 'playwright');
const origin = process.env.TEST_ORIGIN ?? 'http://127.0.0.1:8781';
const backend = process.env.TEST_BACKEND ?? 'http://127.0.0.1:8787';
const fixture = fileURLToPath(new URL('../../testdata/ai-runs/input.json', import.meta.url));
const source = process.env.AI_INPUT_FIXTURE ?? fixture;
const output = fileURLToPath(new URL('../../output/ai-runs/', import.meta.url));
mkdirSync(output, { recursive: true });
const browser = await chromium.launch({ headless:true,
  executablePath:process.env.CHROME_PATH ?? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' });
const errors=[];
async function account(suffix) {
  const response=await fetch(backend+'/multiplayer/auth/register',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({username:`ai${Date.now().toString().slice(-10)}${suffix}`,nickname:`AI验收${suffix}${Date.now().toString().slice(-6)}`,password:'AI-Test-pass-123'})});
  assert.equal(response.status,200); const {token}=await response.json();
  const starter=await fetch(backend+'/api/account/starter',{method:'POST',headers:{'Content-Type':'application/json',Authorization:`Bearer ${token}`},body:JSON.stringify({character:2,paint:6,dye:4})});
  assert.equal(starter.status,200);
  const context=await browser.newContext({viewport:{width:1600,height:900}});
  await context.addInitScript(({backend,token})=>localStorage.setItem('kartsim.multiplayer.session:'+backend,token),{backend,token});
  const page=await context.newPage(); page.setDefaultTimeout(10000); page.on('pageerror',error=>errors.push(error.message));
  await page.goto(origin);
  await page.waitForFunction(()=>!!window.__kartRenderQaApp?.readyCoordinator?.activeHome,null,{timeout:60000});
  return {page,token,context};
}
async function openAI(page) {
  await page.waitForFunction(()=>!!window.__kartRenderQaApp?.readyCoordinator?.activeHome,null,{timeout:30000});
  if(await page.evaluate(()=>!!window.__kartRenderQaApp.readyCoordinator.aiRankingWindow))return;
  await page.evaluate(()=>window.__kartRenderQaApp.readyCoordinator.activeHome.setPage('single'));
  const r=await page.evaluate(()=>window.__kartRenderQaApp.readyCoordinator.activeHome.single.regions.find(r=>r.key==='aiRanking').rect);
  await page.mouse.click(r.x+r.width/2,r.y+r.height/2);
  await page.waitForFunction(()=>!!window.__kartRenderQaApp.readyCoordinator.aiRankingWindow);
}
async function click(page,label) {
  const r=await page.evaluate(label=>{const b=window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.view.buttons.find(b=>b.label===label);if(!b||b.disabled)throw Error('Unavailable '+label);return b.rect},label);
  await page.mouse.click(r.x+r.width/2,r.y+r.height/2);
}
async function start(page,path) {
  await openAI(page);
  const chooser=page.waitForEvent('filechooser'); await click(page,'上传指法'); await (await chooser).setFiles(path);
  await page.waitForFunction(()=>!!window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog?.hits);
  const mapConfirm=await page.evaluate(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog.hits.find(h=>h.kind==='confirm').rect);
  await page.mouse.click(mapConfirm.x+mapConfirm.width/2,mapConfirm.y+mapConfirm.height/2);
  await page.waitForFunction(()=>!!window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog?.view);
  assert.equal(await page.evaluate(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog.filtered()
    .some(k=>/dummybox/i.test(k.internalId)||/[纸紙]箱/.test(k.title))),false,'paper kart offered in selector');
  const kartConfirm=await page.evaluate(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog.view.buttons.find(b=>b.label==='确认车辆').rect);
  await page.mouse.click(kartConfirm.x+kartConfirm.width/2,kartConfirm.y+kartConfirm.height/2);
  await page.waitForFunction(()=>!!window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.preview);
  await click(page,'上传并跑图'); await page.waitForFunction(()=>window.__kartRenderQaApp.shell.started);
  return page.evaluate(()=>{window.qaAI=window.__kartRenderQaApp.session.selection.aiRace;return window.qaAI.id});
}
async function cadence(page,fps) {
  await page.evaluate(fps=>{
    const ai=window.__kartRenderQaApp.session.selection.aiRace, advance=ai.clock.advance.bind(ai.clock);
    let wall=performance.now(),frame=0; ai.clock.suspend();
    // Exercise the actual stage/physics/recorder under synthetic RAF scheduling.
    // Batch twelve rendered intervals per browser callback to keep the smoke test short.
    ai.clock.advance=function(_wall,paused,step,boundary){for(let i=0;i<12&&!ai.result;i++){
      wall+=1000/fps+(frame++===60?350:0);advance(wall,paused,step,boundary);
    }};
  },fps);
}
async function finished(page) {
  await page.waitForFunction(()=>!!window.qaAI?.result&&!!window.__kartRenderQaApp.readyCoordinator.aiRankingWindow,null,{timeout:45000});
  return page.evaluate(()=>({result:window.qaAI.result,error:window.qaAI.error,replay:Array.from(window.qaAI.replay??[])}));
}
async function download(token,id,kind) {
  const response=await fetch(`${backend}/api/ai-runs/${id}/${kind}`,{headers:{Authorization:`Bearer ${token}`}});
  assert.equal(response.status,200);return Buffer.from(await response.arrayBuffer());
}
try {
  const owner=await account('A'), page=owner.page;
  const before=await page.evaluate(()=>({selection:window.__kartRenderQaApp.session.selection,options:window.__kartRenderQaApp.timeAttackReadyOptions}));
  const id30=await start(page,source);await cadence(page,30);const run30=await finished(page);assert.equal(run30.error,undefined);
  const id144=await start(page,source);await cadence(page,144);const run144=await finished(page);assert.equal(run144.error,undefined);
  assert.deepEqual(run30.result,run144.result);assert.deepEqual(run30.replay,run144.replay,'actual physics/KSV differs across frame schedules');
  writeFileSync(output+'sample.ksv',Buffer.from(run30.replay));
  assert.deepEqual(await page.evaluate(()=>({selection:window.__kartRenderQaApp.session.selection,options:window.__kartRenderQaApp.timeAttackReadyOptions})),before);
  console.log('PASS: real resources, 30/144 Hz + stalls, identical KSV, restored selection/settings',run30.result);
  // A failed POST keeps the result through a full page reload and an idempotent retry.
  await page.route('**/api/ai-runs/*/result',route=>route.fulfill({status:503,contentType:'application/json',body:'{"error":"TEST_UNAVAILABLE"}'}));
  const failedId=await start(page,fixture);await cadence(page,30);await finished(page);
  await page.waitForFunction(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.pending===1);
  const localDownload=page.waitForEvent('download');await click(page,'下载待保存录像');await (await localDownload).saveAs(output+'unsaved.ksv');
  await page.reload();await openAI(page);await page.waitForFunction(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.pending===1);
  await page.unroute('**/api/ai-runs/*/result');await click(page,'重试保存（1）');
  await page.waitForFunction(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.pending===0);
  assert.deepEqual(await download(owner.token,failedId,'replay'),readFileSync(output+'unsaved.ksv'));
  console.log('PASS: save failure, local download, reload and retry');
  const pendingBody=new FormData();pendingBody.set('requestId',crypto.randomUUID());pendingBody.set('file',new Blob([readFileSync(fixture)]),'pending.json');
  pendingBody.set('selection',JSON.stringify({trackId:'village_R02',kartId:1228}));
  const pendingResponse=await fetch(backend+'/api/ai-runs',{method:'POST',headers:{Authorization:`Bearer ${owner.token}`},body:pendingBody});
  assert.equal(pendingResponse.status,200);const pending=await pendingResponse.json();
  await page.reload();await openAI(page);await click(page,'我的上传');await click(page,'全部地图');
  await page.waitForFunction(id=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.data?.rows.some(r=>r.id===id),pending.id);
  await page.evaluate(id=>{const w=window.__kartRenderQaApp.readyCoordinator.aiRankingWindow;w.selected=id;w.render()},pending.id);
  await click(page,'重新跑图');await page.waitForFunction(()=>window.__kartRenderQaApp.shell.started);
  assert.deepEqual(await page.evaluate(()=>{const ai=window.__kartRenderQaApp.session.selection.aiRace;window.qaAI=ai;return {trackId:ai.input.trackId,kartId:ai.input.kartId}}),{trackId:'village_R02',kartId:1228});
  await cadence(page,30);await finished(page);
  console.log('PASS: pending upload rerun from My Uploads',pending.id);
  // Restart and cancel a pending full run through the same application controls.
  const cancelId=await start(page,source);
  await page.keyboard.press('Escape');assert.equal(await page.evaluate(()=>window.__kartRenderQaApp.paused),true);
  await page.keyboard.press('Escape');
  if(source!==fixture){
    await page.waitForFunction(()=>window.qaAI.cursor>3,null,{timeout:15000});
    await page.keyboard.press('Escape');const paused=await page.evaluate(()=>window.qaAI.cursor);
    await page.keyboard.down('ArrowDown');await page.waitForTimeout(250);assert.equal(await page.evaluate(()=>window.qaAI.cursor),paused);await page.keyboard.up('ArrowDown');
    await page.evaluate(()=>window.__kartRenderQaApp.restartRaceFromPause());
    assert.ok(await page.evaluate(()=>window.qaAI.cursor===0&&!window.qaAI.result));
  }
  await page.evaluate(()=>window.__kartRenderQaApp.returnToReady());
  await page.waitForFunction(()=>window.qaAI.result?.status==='cancelled');
  console.log('PASS: pause, human input isolation, restart and cancellation',cancelId);
  const viewer=await account('B');await openAI(viewer.page);
  assert.deepEqual(await download(viewer.token,id30,'source'),readFileSync(source));
  assert.deepEqual(await download(viewer.token,id30,'replay'),Buffer.from(run30.replay));
  // Test databases can already contain many uploads. Locate this run across pages.
  while(!await viewer.page.evaluate(id=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.data?.rows.some(r=>r.id===id),id30)) {
    const current=await viewer.page.evaluate(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.data.page);
    await click(viewer.page,'下一页');
    await viewer.page.waitForFunction(page=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.data?.page===page+1,current);
  }
  await viewer.page.evaluate(id=>{const w=window.__kartRenderQaApp.readyCoordinator.aiRankingWindow;w.selected=id;w.render()},id30);
  await click(viewer.page,'观看录像');
  await viewer.page.waitForFunction(()=>!!window.__kartRenderQaApp.session.selection?.story?.observe?.console,null,{timeout:15000});
  assert.equal(await viewer.page.evaluate(()=>window.__kartRenderQaApp.session.ghosts.length),1);
  await viewer.page.screenshot({path:output+'viewer.png'});
  await viewer.page.evaluate(()=>window.__kartRenderQaApp.returnToReady());await openAI(viewer.page);
  await viewer.page.screenshot({path:output+'ranking.png'});
  assert.deepEqual(errors,[]);
  writeFileSync(output+'verification.json',JSON.stringify({id30,id144,failedId,cancelId,result:run30.result,errors},null,2));
  console.log('PASS: other account downloads and replay viewer');
} finally {await browser.close()}
