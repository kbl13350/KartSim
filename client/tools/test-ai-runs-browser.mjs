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
// The AI 榜 refuses a 指法 it already has, whoever uploaded it, and a test database keeps earlier runs' uploads.
// So every upload here is a 指法 of its own: the file with a few last ticks whose key taps no other file has.
const nonce=[...crypto.getRandomValues(new Uint8Array(6))];let variants=0;
function own(path) {
  const file=JSON.parse(readFileSync(path,'utf8')),number=++variants;
  for(const byte of [...nonce,number]){
    const tick=file.ticks.length,edges=[];
    [0,1,2,3,4,5,6,8].forEach((action,bit)=>{if(byte>>bit&1)edges.push({action,down:true},{action,down:false})});
    file.ticks.push({tick,timeMs:tick*16,edges});
  }
  const out=`${output}input-${number}.json`;writeFileSync(out,JSON.stringify(file));return out;
}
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
  const page=await context.newPage(); page.setDefaultTimeout(10000); page.on('pageerror',error=>{errors.push(error.message);console.error('BROWSER',error.message)});
  page.on('console',m=>{if(m.type()==='error'||m.type()==='warning')console.error('CONSOLE',m.text())});
  await page.goto(new URL('/play/', origin).href);
  await page.waitForFunction(()=>!!window.__kartRenderQaApp?.readyCoordinator?.activeHome,null,{timeout:60000});
  return {page,token,context};
}
async function openAI(page) {
  await page.waitForFunction(()=>!!window.__kartRenderQaApp?.readyCoordinator?.activeHome,null,{timeout:30000});
  if(await page.evaluate(()=>!!window.__kartRenderQaApp.readyCoordinator.aiRankingWindow))return;
  await page.evaluate(()=>{const h=window.__kartRenderQaApp.hud; if(!h.qaOriginal){h.qaOriginal=h.showDebugText.bind(h);h.showDebugText=(message,kind)=>{if(kind==='error')console.error(message);h.qaOriginal(message,kind)}}window.__kartRenderQaApp.readyCoordinator.activeHome.setPage('single')});
  const r=await page.evaluate(()=>window.__kartRenderQaApp.readyCoordinator.activeHome.single.regions.find(r=>r.key==='aiRanking').rect);
  await page.mouse.click(r.x+r.width/2,r.y+r.height/2);
  await page.waitForFunction(()=>!!window.__kartRenderQaApp.readyCoordinator.aiRankingWindow,null,{timeout:45000}).catch(async error=>{
    await page.screenshot({path:output+'open-error.png'});console.error(await page.locator('body').innerText());throw error;
  });
}
async function click(page,label) {
  const r=await page.evaluate(label=>{
    const main=window.__kartRenderQaApp.readyCoordinator.aiRankingWindow;
    const w=main.selectionDialog?.view ? main.selectionDialog : main;
    const b=w.view.buttons.find(b=>b.label===label);
    if(!b||b.disabled)throw Error('Unavailable '+label);return b.rect;
  },label);
  await page.mouse.click(r.x+r.width/2,r.y+r.height/2);
}
async function pickTrack(page,id) {
  await click(page,'选择赛道');
  await page.waitForFunction(()=>!!window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog?.hits);
  const r=await page.evaluate(id=>{
    const picker=window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog;
    picker.selectedTrackId=id;picker.render();return picker.hits.find(h=>h.kind==='confirm').rect;
  },id);
  await page.mouse.click(r.x+r.width/2,r.y+r.height/2);
  await page.waitForFunction(id=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow?.options.trackId===id &&
    !window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.options.ai.busy,id);
}
async function garageHit(page,kind,id) {
  const r=await page.evaluate(({kind,id})=>{
    const view=window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog.view;
    const hit=view.hits.find(h=>h.kind===kind&&(id===undefined||h.value?.itemId===id));
    if(!hit)throw Error('Missing garage hit '+kind+' '+id);return hit.rect;
  },{kind,id});
  await page.mouse.click(r.x+r.width/2,r.y+r.height/2);
}
async function openKart(page) {
  await click(page,'选择车辆（原厂）');
  await page.waitForFunction(()=>!!window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog?.view?.livePanels);
  const info=await page.evaluate(()=>{
    const v=window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog.view;
    return {paper:v.options.catalog.karts.some(k=>/dummybox/i.test(k.internalId)||/[纸紙]箱/.test(k.title)),
      stock:v.options.stockKartSelection, count:v.options.catalog.karts.length, taiwan:v.options.catalog.karts.some(k=>k.itemId===50119),
      categories:v.topTabs.map(t=>t.category), gear:v.options.catalog.equipment.length,
      system:v.options.catalog.karts.filter(k=>k.itemId===0).map(k=>k.systemKey),
      selected:v.draftProfile.equipment.itemIds[3],selectedSystem:v.draftProfile.equipment.systemKart};
  });
  assert.equal(info.paper,false,'paper kart offered');assert.equal(info.stock,true);
  assert.ok(info.count>1000,'AI garage did not include the full catalog');assert.equal(info.taiwan,true);
  assert.deepEqual(info.categories,['kart']);assert.equal(info.gear,0);
  assert.deepEqual(info.system,['practiceKart']);
  if(info.selected===0)assert.equal(info.selectedSystem,'practiceKart');
  return info;
}
async function searchKart(page,id) {
  const input=page.getByRole('textbox',{name:'搜索车辆名称或编号'});
  await input.fill(id===0?'练习用卡丁车 V1':String(id));await input.press('Enter');
  await garageHit(page,'item',id);
}
async function pickKart(page,id) {
  await openKart(page);await searchKart(page,id);await garageHit(page,'confirm');
  await page.waitForFunction(()=>!window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.options.ai.busy);
}
async function records(page,mine=false) {
  await click(page,mine?'我的上传':'全部记录');
  await page.waitForFunction(()=>!!window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog?.data);
}
let starts=0;
async function start(page,path) {
  await openAI(page);
  const main=await page.evaluate(()=>({track:window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.options.trackId,
    kart:window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.options.ai.kartTitle}));
  if(main.track!=='village_R01')await pickTrack(page,'village_R01');
  if(main.kart.replace(/\s/g,'')!=='疾影迅')await pickKart(page,1587);
  return startSelected(page,path);
}
async function startSelected(page,path) {
  await page.waitForFunction(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow?.view.buttons.some(b=>b.label==='开始 (F5)'&&!b.disabled));
  const chooser=page.waitForEvent('filechooser');if(starts++%2)await click(page,'开始 (F5)');else await page.keyboard.press('F5');await (await chooser).setFiles(path);
  await page.waitForFunction(()=>window.__kartRenderQaApp.shell.started,null,{timeout:30000});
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
// An upload through the API, in the race the game's own uploads here use.
async function upload(token,path) {
  const body=new FormData();body.set('requestId',crypto.randomUUID());body.set('file',new Blob([readFileSync(path)]),'again.json');
  body.set('selection',JSON.stringify({trackId:'village_R01',kartId:1587,laps:2,speed:7,booster:0}));
  const response=await fetch(backend+'/api/ai-runs',{method:'POST',headers:{Authorization:`Bearer ${token}`},body});
  return {status:response.status,body:await response.json()};
}
async function remove(token,id) {
  assert.equal((await fetch(`${backend}/api/ai-runs/${id}`,{method:'DELETE',headers:{Authorization:`Bearer ${token}`}})).status,200);
}
async function download(token,id,kind) {
  const response=await fetch(`${backend}/api/ai-runs/${id}/${kind}`,{headers:{Authorization:`Bearer ${token}`}});
  assert.equal(response.status,200);return Buffer.from(await response.arrayBuffer());
}
try {
  const owner=await account('A'), page=owner.page;
  let rankedCharges=0;page.on('request',r=>{if(r.url().includes('/api/timeattack/ranked/enter'))rankedCharges++});
  const before=await page.evaluate(()=>({selection:window.__kartRenderQaApp.session.selection,options:window.__kartRenderQaApp.timeAttackReadyOptions}));
  const balance=async()=>{const r=await fetch(backend+'/api/account',{headers:{Authorization:`Bearer ${owner.token}`}});assert.equal(r.status,200);return (await r.json()).wallet};
  const walletBefore=await balance();
  // Seed a validated finished KSV to inspect the native ranking rows even if the long input does not finish.
  const seedBody=new FormData();seedBody.set('requestId',crypto.randomUUID());seedBody.set('file',new Blob([readFileSync(own(fixture))]),'native-ranking.json');
  const seeded=await fetch(backend+'/api/ai-runs',{method:'POST',headers:{Authorization:`Bearer ${owner.token}`},body:seedBody});
  assert.equal(seeded.status,200);const seed=await seeded.json();
  const seedResult=new FormData();seedResult.set('result',JSON.stringify({status:'finished',elapsedMs:32,runMs:32,runtimeVersion:'p3553-ai1-layout-fixture'}));
  seedResult.set('replay',new Blob([readFileSync(fileURLToPath(new URL('../../testdata/ai-runs/finished.ksv',import.meta.url)))]),'finished.ksv');
  assert.equal((await fetch(`${backend}/api/ai-runs/${seed.id}/result`,{method:'POST',headers:{Authorization:`Bearer ${owner.token}`},body:seedResult})).status,200);
  await openAI(page);await pickTrack(page,'village_R01');
  await page.waitForFunction(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.ranking?.rows.length>0);
  await page.waitForFunction(()=>!!window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.options.preview);
  await page.screenshot({path:output+'native-ranking.png'});
  await pickTrack(page,'village_R02');
  await page.waitForFunction(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.ranking?.trackId==='village_R02');
  assert.equal(await page.evaluate(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.ranking.rows.length),0,'other track inherited a ranking');
  await pickTrack(page,'village_R01');
  // The AI 榜 is one race a track: 标准速度, 个人赛 and the track's own lap count. None of the three can be chosen.
  await page.waitForFunction(()=>{const r=window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.ranking;return r?.trackId==='village_R01'&&r?.laps===2&&r?.speed===7&&r?.booster===0});
  assert.deepEqual(await page.evaluate(()=>{const w=window.__kartRenderQaApp.readyCoordinator.aiRankingWindow;
    return [w.options.ai.laps,w.options.settings.speed,w.options.settings.booster,typeof w.options.ai.onLaps];}),[2,7,0,'undefined']);
  assert.ok(await page.evaluate(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.ranking.rows.length)>0,'the seeded run is on the list of the fixed race');
  console.log('PASS: native ranked layout, track rankings under the fixed speed, mode and lap count, stock vehicle preview');
  const profileBefore=await page.evaluate(()=>window.__kartRenderQaApp.userProfile);
  const previousKart=await page.evaluate(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.options.ai.kartTitle);
  const catalog=await openKart(page);
  await page.waitForFunction(()=>{
    const v=window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog.view,p=v.livePanels;
    return p.isPreviewReady&&p.kartLoading.size===0&&p.karts.size>=v.liveCards().length;
  },null,{timeout:45000});
  assert.equal(await page.evaluate(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog.view.livePanels.kartFailed.size),0);
  await page.screenshot({path:output+'native-kart-picker.png'});
  await searchKart(page,50119);await garageHit(page,'cancel');
  assert.equal(await page.evaluate(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.options.ai.kartTitle),previousKart);
  await pickKart(page,50119);
  assert.deepEqual(await page.evaluate(()=>window.__kartRenderQaApp.userProfile),profileBefore,'AI selection changed account equipment');
  const taiwanId=await startSelected(page,own(fixture));
  assert.equal(await page.evaluate(()=>window.qaAI.input.kartId),50119);
  await cadence(page,60);const taiwanRun=await finished(page);assert.equal(taiwanRun.error,undefined);
  await page.waitForFunction(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.options.ai.message?.includes('已保存'));
  assert.deepEqual(await download(owner.token,taiwanId,'replay'),Buffer.from(taiwanRun.replay));
  console.log('PASS: native full garage, cancel/stock profile isolation, Taiwan run and KSV',catalog.count,taiwanId);

  // Switch back from a catalog kart to the starter, then reopen the picker with a zero ID.
  await pickKart(page,0);
  assert.equal((await openKart(page)).selected,0);
  await garageHit(page,'confirm');
  const practiceId=await startSelected(page,own(fixture));
  assert.deepEqual(await page.evaluate(()=>[window.qaAI.input.kartId,window.__kartRenderQaApp.session.selection.vehicleSystemKey]),[0,'practiceKart']);
  await cadence(page,60);const practiceRun=await finished(page);assert.equal(practiceRun.error,undefined);
  await page.waitForFunction(()=>{const ai=window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.options.ai;
    return ai.message?.includes('已保存')&&ai.pending===0});
  assert.deepEqual(await download(owner.token,practiceId,'replay'),Buffer.from(practiceRun.replay));
  console.log('PASS: practice V1 selection, run and KSV',practiceId);

  // One 指法 under two frame schedules. The AI 榜 keeps one record of a 指法, so the first is deleted before the second is sent.
  const same=own(source);
  const id144=await start(page,same);await cadence(page,144);const run144=await finished(page);assert.equal(run144.error,undefined);
  await page.waitForFunction(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.options.ai.message?.includes('已保存'));
  assert.deepEqual(await upload(owner.token,same),{status:409,body:{error:'AI_RUN_DUPLICATE',self:true}});
  await remove(owner.token,id144);
  const id30=await start(page,same);await cadence(page,30);const run30=await finished(page);assert.equal(run30.error,undefined);
  await page.waitForFunction(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.options.ai.message?.includes('已保存'));
  assert.deepEqual(run30.result,run144.result);assert.deepEqual(run30.replay,run144.replay,'actual physics/KSV differs across frame schedules');
  writeFileSync(output+'sample.ksv',Buffer.from(run30.replay));
  assert.deepEqual(await page.evaluate(()=>({selection:window.__kartRenderQaApp.session.selection,options:window.__kartRenderQaApp.timeAttackReadyOptions})),before);
  console.log('PASS: real resources, 30/144 Hz + stalls, identical KSV, restored selection/settings',run30.result);
  // The same 指法 again is refused in the game with the reason on screen; the AI 榜 stays open (a race would close it).
  // The start() of the next step finds the file chooser open again: the refused file is not offered a second time.
  await openAI(page);
  const againChooser=page.waitForEvent('filechooser');await click(page,'开始 (F5)');await (await againChooser).setFiles(same);
  await page.waitForFunction(()=>{const ai=window.__kartRenderQaApp.readyCoordinator.aiRankingWindow?.options.ai;return ai?.message?.includes('不能重复上传')&&!ai.busy});
  console.log('PASS: the same 指法 is refused by the API and in the game');
  // A failed POST keeps the result through a full page reload and an idempotent retry.
  await page.route('**/api/ai-runs/*/result',route=>route.fulfill({status:503,contentType:'application/json',body:'{"error":"TEST_UNAVAILABLE"}'}));
  const failedId=await start(page,own(fixture));await cadence(page,30);await finished(page);
  await page.waitForFunction(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.options.ai.pending===1);
  const localDownload=page.waitForEvent('download');await click(page,'下载待保存录像');await (await localDownload).saveAs(output+'unsaved.ksv');
  await page.reload();await openAI(page);await page.waitForFunction(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.options.ai.pending===1);
  await page.unroute('**/api/ai-runs/*/result');await click(page,'重试保存（1）');
  await page.waitForFunction(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.options.ai.pending===0);
  assert.deepEqual(await download(owner.token,failedId,'replay'),readFileSync(output+'unsaved.ksv'));
  console.log('PASS: save failure, local download, reload and retry');
  const pendingBody=new FormData();pendingBody.set('requestId',crypto.randomUUID());pendingBody.set('file',new Blob([readFileSync(own(fixture))]),'pending.json');
  pendingBody.set('selection',JSON.stringify({trackId:'village_R02',kartId:1228,laps:3,speed:4,booster:1}));
  const pendingResponse=await fetch(backend+'/api/ai-runs',{method:'POST',headers:{Authorization:`Bearer ${owner.token}`},body:pendingBody});
  assert.equal(pendingResponse.status,200);const pending=await pendingResponse.json();
  await page.reload();await openAI(page);await records(page,true);
  await page.waitForFunction(id=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog.data?.rows.some(r=>r.id===id),pending.id);
  await page.evaluate(id=>{const w=window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog;w.selected=id;w.render()},pending.id);
  await click(page,'重新跑图');await page.waitForFunction(()=>window.__kartRenderQaApp.shell.started);
  assert.deepEqual(await page.evaluate(()=>{const ai=window.__kartRenderQaApp.session.selection.aiRace;window.qaAI=ai;return {trackId:ai.input.trackId,kartId:ai.input.kartId,laps:ai.input.laps,speed:ai.input.speed,booster:ai.input.booster}}),{trackId:'village_R02',kartId:1228,laps:3,speed:4,booster:1});
  await cadence(page,30);await finished(page);
  console.log('PASS: pending upload rerun from My Uploads',pending.id);
  // Restart and cancel a pending full run through the same application controls.
  const cancelled=own(source),cancelId=await start(page,cancelled);
  // The shell starts before the first lifecycle tick enables countdown pause.
  await page.waitForFunction(()=>window.__kartRenderQaApp.session.lifecycle.phase===1);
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
  // A cancelled run never reached its end and does not hold its 指法: the same file is accepted again.
  await page.waitForFunction(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow?.options.ai.message?.includes('已取消'),null,{timeout:30000});
  const freed=await upload(owner.token,cancelled);assert.equal(freed.status,200);await remove(owner.token,freed.body.id);
  console.log('PASS: pause, human input isolation, restart and cancellation',cancelId);
  const viewer=await account('B');await openAI(viewer.page);await pickTrack(viewer.page,'village_R01');await records(viewer.page);
  assert.deepEqual(await download(viewer.token,id30,'source'),readFileSync(same));
  assert.deepEqual(await upload(viewer.token,same),{status:409,body:{error:'AI_RUN_DUPLICATE',self:false}},'another account uploaded the same 指法');
  assert.deepEqual(await download(viewer.token,id30,'replay'),Buffer.from(run30.replay));
  // Test databases can already contain many uploads. Locate this run across pages.
  while(!await viewer.page.evaluate(id=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog.data?.rows.some(r=>r.id===id),id30)) {
    const current=await viewer.page.evaluate(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog.data.page);
    await click(viewer.page,'下一页');
    await viewer.page.waitForFunction(page=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog.data?.page===page+1,current);
  }
  await viewer.page.evaluate(id=>{const w=window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog;w.selected=id;w.render()},id30);
  // 查看跑法: the uploaded 指法 drives the ordinary race with its keys on screen, and saves nothing.
  await click(viewer.page,'查看跑法');
  await viewer.page.waitForFunction(id=>window.__kartRenderQaApp.shell.started&&window.__kartRenderQaApp.session.selection?.aiRace?.id===id&&!!document.querySelector('.ai-keys'),id30,{timeout:30000});
  assert.equal(await viewer.page.evaluate(()=>window.__kartRenderQaApp.session.selection.story),undefined,'查看跑法 is not the KSV viewer');
  await viewer.page.screenshot({path:output+'viewer.png'});
  await viewer.page.evaluate(()=>window.__kartRenderQaApp.returnToReady());
  await viewer.page.waitForFunction(()=>!document.querySelector('.ai-keys'));await openAI(viewer.page);
  assert.deepEqual(await download(viewer.token,id30,'replay'),Buffer.from(run30.replay),'watching a run changed its saved recording');
  await viewer.page.screenshot({path:output+'ranking.png'});
  await records(viewer.page);
  while(!await viewer.page.evaluate(id=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog.data?.rows.some(r=>r.id===id),taiwanId)) {
    const current=await viewer.page.evaluate(()=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog.data.page);
    await click(viewer.page,'下一页');
    await viewer.page.waitForFunction(page=>window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog.data?.page===page+1,current);
  }
  await viewer.page.evaluate(id=>{const w=window.__kartRenderQaApp.readyCoordinator.aiRankingWindow.selectionDialog;w.selected=id;w.render()},taiwanId);
  if(taiwanRun.result.status==='finished'){
    // 与 AI 对战: the run's recording is the Ghost of a race the viewer drives.
    await click(viewer.page,'与 AI 对战');
    await viewer.page.waitForFunction(()=>window.__kartRenderQaApp.shell.started&&window.__kartRenderQaApp.session.selection?.story?.ghosts?.length===1,null,{timeout:30000});
    assert.equal(await viewer.page.evaluate(()=>window.__kartRenderQaApp.session.selection.story.observe),undefined,'the player drives this race');
    assert.equal(await viewer.page.evaluate(()=>window.__kartRenderQaApp.session.selection.story.ghosts[0].equipment.kart),50119);
  } else {
    // An unfinished run has no 对战; its 指法 can still be watched.
    await click(viewer.page,'查看跑法');
    await viewer.page.waitForFunction(()=>window.__kartRenderQaApp.shell.started&&!!document.querySelector('.ai-keys'),null,{timeout:30000});
    assert.equal(await viewer.page.evaluate(()=>window.__kartRenderQaApp.session.selection.aiRace.input.kartId),50119);
  }
  await viewer.page.screenshot({path:output+'taiwan-viewer.png'});

  assert.equal(rankedCharges,0,'AI must never call the paid ranked entry');
  assert.deepEqual(await balance(),walletBefore,'AI changed account currency');
  assert.deepEqual(errors,[]);
  writeFileSync(output+'verification.json',JSON.stringify({id30,id144,failedId,cancelId,taiwanId,catalogCount:catalog.count,result:run30.result,errors},null,2));
  console.log('PASS: other account downloads, 查看跑法 and 与 AI 对战');
} finally {await browser.close()}
