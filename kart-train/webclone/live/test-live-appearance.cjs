const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {transformSync} = require('../KartSim-src/client/node_modules/esbuild');
let settings = {character:3,paint:1,dye:9,driverName:'小蓝',keyStyle:'compact'}, failFetch = false, failStart = false, starts = 0;
const profile = {equipment:{itemIds:{1:2,2:4,70:4,52:789},kartSerial:12},garage:{kept:true}};
let currentProfile = profile;
const selection = {characterItemId:2,characterPath:'old-rider',vehicleItemId:1636,mapPath:'track'};
let currentSelection = selection;
let captured;
const notices=[];
const host = {shell:{started:false},getProfile:()=>currentProfile,setProfile:value=>{currentProfile=value;},
  hud:{showDebugText:message=>notices.push(message)},
  getSelection:()=>currentSelection,setSelection:value=>{currentSelection=value;},getLibrary:()=>({timeAttackGarageCatalog:async()=>({
    characters:[{itemId:2,path:'old-rider'},{itemId:3,path:'new-rider'}],equipment:[{category:2,itemId:1},{category:70,itemId:9}]})}),
  startRace:async value=>{starts++;captured={selection:value,profile:currentProfile};
    if(failStart) throw Error('asset failure');host.shell.started=true;}};
const output = {exports:{}};
vm.runInNewContext(transformSync(fs.readFileSync(path.join(__dirname,'live-appearance.ts'),'utf8'),{
  loader:'ts',format:'cjs',target:'es2022'}).code,{module:output,exports:output.exports,AbortSignal,
  fetch:async(url,options)=>{assert.equal(url,'/ai/appearance');assert.equal(options.cache,'no-store');
    if(failFetch) throw Error('network');return{ok:true,json:async()=>({settings})};}});
(async()=>{
  const start=()=>output.exports.startWithAppearance(host,currentSelection);
  // Login/Ready is already dressed before any race is started.
  const ready=await output.exports.prepareReadyAppearance(host,currentSelection);
  assert.equal(starts,0);assert.equal(ready.selection.characterItemId,3);
  assert.equal(ready.profile,currentProfile);assert.equal(ready.profile.equipment.itemIds[2],1);
  assert.equal(ready.profile.equipment.itemIds[70],9);
  await start();
  assert.equal(captured.selection.characterItemId,3);assert.equal(captured.selection.characterPath,'new-rider');
  assert.equal(captured.selection.vehicleItemId,1636);
  assert.deepEqual(JSON.parse(JSON.stringify(captured.profile.equipment.itemIds)),{1:3,2:1,70:9,52:789});
  assert.equal(captured.profile.equipment.kartSerial,12);assert.equal(captured.profile.garage,profile.garage);
  assert.equal(currentProfile.equipment.itemIds[1],3);assert.equal(profile.equipment.itemIds[1],2);
  // Returning to Ready must keep the global avatar, instead of reverting to account defaults.
  await output.exports.prepareReadyAppearance(host,currentSelection);
  assert.equal(currentSelection.characterItemId,3);
  settings={character:null,paint:1,dye:null,driverName:'小蓝',keyStyle:'compact'};await start();
  assert.equal(captured.selection.characterItemId,2);assert.deepEqual(JSON.parse(JSON.stringify(captured.profile.equipment.itemIds)),{1:2,2:1,70:4,52:789});
  settings={character:null,paint:null,dye:null,driverName:'AI车手',keyStyle:'current'};await start();
  assert.deepEqual(JSON.parse(JSON.stringify(captured.profile.equipment.itemIds)),profile.equipment.itemIds);
  const beforeFailure=currentProfile,beforeFailureSelection=currentSelection;
  settings={character:3,paint:1,dye:9,driverName:'小蓝',keyStyle:'compact'};host.shell.started=false;failStart=true;
  await assert.rejects(start,/asset failure/);assert.equal(currentProfile,beforeFailure);assert.equal(currentSelection,beforeFailureSelection);
  failStart=false;
  const previousStarts=starts;
  for(const bad of [{character:999,paint:null,dye:null},{character:null,paint:9,dye:null},{character:true,paint:null,dye:null},{}]) {
    settings=bad;await assert.rejects(start);assert.equal(currentProfile,beforeFailure);
  }
  failFetch=true;await assert.rejects(start,/network/);assert.equal(starts,previousStarts);
  const failedReady=await output.exports.prepareReadyAppearance(host,currentSelection);
  assert.equal(failedReady.profile,beforeFailure);assert.match(notices[0],/外观设置暂未应用/);
  // A garage change while a global override is active becomes the new default when clearing that field.
  failFetch=false;settings={character:3,paint:1,dye:9,driverName:'小蓝',keyStyle:'compact'};
  await output.exports.prepareReadyAppearance(host,currentSelection);
  host.setProfile({...currentProfile,equipment:{...currentProfile.equipment,itemIds:{...currentProfile.equipment.itemIds,2:7}}});
  settings={character:null,paint:null,dye:null,driverName:'AI车手',keyStyle:'current'};
  await output.exports.prepareReadyAppearance(host,currentSelection);
  assert.equal(currentProfile.equipment.itemIds[2],7);assert.equal(currentSelection.characterItemId,2);
  assert.equal(currentProfile.equipment.itemIds[52],789);
  console.log('PASS login and Ready appearance, every driving mode, defaults, garage edits and failure recovery');
})().catch(error=>{console.error(error);process.exitCode=1});
