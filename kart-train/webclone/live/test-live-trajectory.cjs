const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { buildSync } = require(path.resolve(__dirname, '../KartSim-src/client/node_modules/esbuild'));
const load = file => {
  const mod = {exports:{}};
  vm.runInNewContext(buildSync({entryPoints:[file],bundle:true,write:false,format:'cjs',target:'es2022'}).outputFiles[0].text,
    {module:mod,exports:mod.exports,TextDecoder});
  return mod.exports;
};
const {parseTrajectory,TrajectoryDriver,trajectoryDifference,standardProblems,rankingProblems,upgradeTrajectory,standardCore,
  actionOf,edgesBetween,driveByEdges,dualBoostAuto}=load(path.join(__dirname,'live-trajectory.ts'));
const copy = value => JSON.parse(JSON.stringify(value));
const keys={up:true,down:false,left:false,right:false,drift:false,boost:false,exceed:false};
const state=Array(11).fill(0);
// An export older than the standard: held keys per tick, no key events, no conversion.sourceConfiguration.
const fixture=()=>({format:'kart-ai-live-trajectory-v1',race:{trackId:'village_R01',kart:{itemId:1587},laps:2,raceMs:96,
  ticks:2,flyingPet:{equipped:false,itemId:null}}, timing:{tickMs:16,repeat:2,actionGranularity:'per-physics-tick'},start:[...state],
  ticks:[0,1].map(i=>({tick:i,timeMs:i*16,keys:{...keys,left:i===1},action:i,state:[...state]}))});
const parsed=parseTrajectory(fixture());
assert.equal(parsed.physicsVersion,1);
for (const physicsVersion of [1,2]) {
  const replay = {...fixture(),physicsVersion};
  assert.equal(parseTrajectory(standardCore(replay)).physicsVersion,physicsVersion);
}
for (const physicsVersion of [null,0,3,1.5,true,"2",[]]) {
  const replay = {...fixture(),physicsVersion};
  assert.throws(()=>parseTrajectory(replay),/physicsVersion/);
  assert.throws(()=>standardCore(replay),/physicsVersion/);
  assert.match(standardProblems(replay).join(),/physicsVersion/);
}
const driver=new TrajectoryDriver(parsed);
assert.equal(driver.beforeTick().left,false);
assert.equal(driver.beforeTick().left,true);
assert.throws(()=>driver.beforeTick(),/播放完毕/);
assert.ok(parsed.problems.length>0,'an export older than the standard still loads, and says it is not a standard file');
assert.deepEqual([...parsed.warnings],[]);
assert.deepEqual([parsed.region,parsed.speed,parsed.booster,parsed.startSlot],['国服',7,0,0]);
// What a file must have is checked strictly.
for(const mutate of [x=>x.format='other',x=>x.timing.tickMs=32,x=>x.ticks[1].tick=0,
  x=>x.ticks[1].timeMs=32,x=>delete x.ticks[0].keys.down,x=>x.ticks[0].keys.up='true',
  x=>x.race.kart.itemId=-1,x=>x.race.laps=0,x=>x.race.trackId='../x',x=>x.ticks=[]]) {
  const data=fixture(); mutate(data); assert.throws(()=>parseTrajectory(data));
}
// A malformed diagnostic extension is left out and named, never fatal: the game's AI 榜 does not read them at all.
for(const [mutate,warning,check] of [
  [x=>x.start[0]=NaN,/车辆状态/,t=>assert.equal(t.start,undefined)],
  [x=>x.ticks[0].state[0]=Infinity,/车辆状态/,t=>assert.equal(t.ticks[1].state,undefined)],
  [x=>x.race.ticks=3,/race\.ticks/,t=>assert.equal(t.ticks.length,2)],
  [x=>x.race.raceMs=-1,/raceMs/,t=>assert.equal(t.timed,false)],
  [x=>x.race.flyingPet={equipped:true,itemId:null},/飞宠/,t=>assert.equal(t.flyingPet.equipped,false)],
  [x=>x.environment={tuning:{},rules:{}},/车辆参数/,t=>assert.equal(t.environment,undefined)],
  [x=>x.timing.repeat=0,/repeat/,t=>assert.equal(t.repeat,1)]]) {
  const data=fixture(); mutate(data);
  const trajectory=parseTrajectory(data);
  assert.equal(trajectory.warnings.length,1); assert.match(trajectory.warnings[0],warning); check(trajectory);
}
assert.equal(trajectoryDifference(state,state),undefined);
const pulses=fixture();
pulses.ticks[0].edges=[{action:2,down:true},{action:5,down:true},{action:5,down:false}];
pulses.ticks[1].edges=[{action:2,down:false},{action:2,down:true},{action:0,down:true}];
const pulseDriver=new TrajectoryDriver(parseTrajectory(pulses));
pulseDriver.beforeTick();
assert.equal(pulseDriver.edges.length,3,'nitro pulse must survive even though boost is false');
pulseDriver.beforeTick();
assert.equal(pulseDriver.edges[0].action,2);
assert.equal(pulseDriver.edges[0].down,false,'forward release/press must stay ordered');
// The events are what is replayed: held keys that disagree with them are overruled, with a warning.
pulses.ticks[1].edges.pop();
const overruled=parseTrajectory(pulses);
assert.match(overruled.warnings.join(),/不一致/);
assert.equal(overruled.ticks[1].keys.left,false);
assert.match(trajectoryDifference([1,...state.slice(1)],state),/位置差 1.000/);

// The trainer's action id for held keys (bench/action-space.ts encodeAction).
const actionSpace=load(path.join(__dirname,'../bench/action-space.ts'));
for(let action=0;action<actionSpace.N_ACTIONS;action++) {
  const [steer,accel,drift,boost,exceed]=actionSpace.decodeAction(action);
  assert.equal(actionOf({left:steer===1||steer===3,right:steer===2||steer===3,up:accel===1,down:accel===2,
    drift:drift===1,boost:boost===1,exceed:exceed===1}),action);
}
assert.deepEqual(copy(edgesBetween({up:true,boost:true},{up:true,left:true,drift:true})),
  [{action:0,down:true},{action:4,down:true},{action:5,down:false}],'key changes are dispatched in KartEnv KEY_ORDER');

// 指法标准: the shared cases (also read by webclone/rl/test_fingering.py).
const {cases}=JSON.parse(fs.readFileSync(path.join(__dirname,'fingering-cases.json'),'utf8'));
// The game's own AI 榜 parser: the one of the KartSim repository this project sits in (its client folder, which the
// build copy follows only after the next setup), else the one of the client sources this project builds on.
const gameParser=[path.resolve(__dirname,'../../../client/src/timeattack/ai-input-file.ts'),
  path.resolve(__dirname,'../KartSim-src/client/src/timeattack/ai-input-file.ts')].find(file=>fs.existsSync(file));
const parseAIInput=gameParser?load(gameParser).parseAIInput:undefined;
if (parseAIInput) {
  const sample = cases.find(item => item.name === "core-only").file;
  for (const physicsVersion of [undefined,1,2,null,false,"2",3]) {
    const doc = {...sample,physicsVersion}, read = () => parseAIInput(new TextEncoder().encode(JSON.stringify(doc)));
    if (physicsVersion === undefined || physicsVersion === 1 || physicsVersion === 2)
      assert.equal(read().physicsVersion,parseTrajectory(doc).physicsVersion);
    else assert.throws(read,/physicsVersion/);
  }
}
const gameAccepts=file=>{ try { parseAIInput(new TextEncoder().encode(JSON.stringify(file))); return true; } catch { return false; } };
for(const item of cases) {
  const problems=standardProblems(copy(item.file));
  assert.equal(problems.length===0,item.standard,`${item.name}: ${problems.join('；')||'no problems'}`);
  assert.equal(rankingProblems(copy(item.file)).length===0,item.ranked,`${item.name}: AI 榜 admission`);
  if(parseAIInput) assert.equal(gameAccepts(copy(item.file)),item.ranked,`${item.name}: the game's AI 榜 parser must agree`);
  if(item.loads===false) { assert.throws(()=>parseTrajectory(copy(item.file)),undefined,item.name); continue; }
  const trajectory=parseTrajectory(copy(item.file));
  assert.equal(trajectory.problems.length===0,item.standard,item.name);
  assert.equal(trajectory.warnings.length>0,item.warns===true,`${item.name}: ${trajectory.warnings.join('；')}`);
  // 双喷: whether the keys count on the kart arming its dual booster by itself (the AI 榜 turns that off).
  assert.equal(dualBoostAuto(copy(item.file)),item.autoDualBoost===true,`${item.name}: automatic dual booster`);
  assert.equal(trajectory.dualBoostAuto,item.autoDualBoost===true,item.name);
  if(item.standard) {
    assert.equal(upgradeTrajectory(item.file),item.file,`${item.name}: a standard file is not rewritten`);
    // The core cannot say it counts on the automatic dual booster: there is none until the taps are in the file.
    if(item.autoDualBoost) assert.throws(()=>standardCore(copy(item.file)),/自动双喷/,item.name);
    const tapped=copy(item.file); tapped.race.dualBoostAuto=false;  // as bench/fingering-dual-boost.ts leaves it
    const core=standardCore(tapped);
    assert.deepEqual(copy(standardProblems(core)),[],item.name);
    assert.deepEqual(Object.keys(core),['format','timing','conversion','race','ticks']);
    assert.deepEqual(copy(parseTrajectory(core).ticks.map(tick=>tick.edges)),copy(trajectory.ticks.map(tick=>tick.edges)),
      `${item.name}: the core replays the same events`);
    if(parseAIInput) assert.equal(gameAccepts(core),item.ranked,`${item.name}: slimmed`);
  } else if(item.upgradable) {
    const upgraded=upgradeTrajectory(copy(item.file));
    assert.deepEqual(copy(standardProblems(upgraded)),[],item.name);
    assert.deepEqual(copy(parseTrajectory(upgraded).ticks.map(tick=>tick.keys)),copy(trajectory.ticks.map(tick=>tick.keys)),
      `${item.name}: upgrading keeps every tick's held keys`);
    assert.match(upgraded.race.trackId,/^[A-Za-z0-9_]+$/,`${item.name}: the game's track id`);
    if(parseAIInput) assert.equal(gameAccepts(upgraded),true,`${item.name}: upgraded, the game's AI 榜 parser accepts it`);
  } else assert.throws(()=>upgradeTrajectory(copy(item.file)),undefined,item.name);
}
// 帧长: a file is read, slimmed and replayed in its own tick length (16 or 8 ms), and the game's parser keeps it too.
{
  const fine=cases.find(item=>item.name==='tick-8-with-diagnostics').file, read=parseTrajectory(copy(fine));
  assert.deepEqual([read.tickMs,read.raceMs,read.seconds,read.ticks.length],[8,16,0.024,3]);
  assert.equal(standardCore(copy(fine)).timing.tickMs,8,'the slimmed file keeps the tick length');
  assert.deepEqual(standardCore(copy(fine)).ticks.map(tick=>tick.timeMs),[0,8,16]);
  assert.equal(standardCore(copy(cases.find(item=>item.name==='dual-boost-taps-written').file)).timing.tickMs,16);
  if(parseAIInput) {
    const game=parseAIInput(new TextEncoder().encode(JSON.stringify(fine)));
    assert.deepEqual([game.tickMs,game.durationMs],[8,24]);
    assert.equal(parseAIInput(new TextEncoder().encode(JSON.stringify(cases.find(item=>item.name==='core-only').file))).tickMs,16);
  }
  // Ten minutes: 37,500 ticks of 16 ms, 75,000 of 8 ms.
  const long=(tickMs,count)=>({...copy(cases.find(item=>item.name==='core-only').file),timing:{tickMs},
    ticks:Array.from({length:count},(_,tick)=>({tick,timeMs:tick*tickMs,edges:[]}))});
  for(const [tickMs,count,ok] of [[16,37500,true],[16,37501,false],[8,75000,true],[8,75001,false]]) {
    assert.equal(standardProblems(long(tickMs,count)).length===0,ok,`${count} ticks of ${tickMs} ms`);
    if(parseAIInput) assert.equal(gameAccepts(long(tickMs,count)),ok,`${count} ticks of ${tickMs} ms: the game's parser`);
  }
  assert.match(standardProblems(long(4,2)).join(),/16 或 8/);
  // An export older than the standard that was recorded in 8 ms ticks is upgraded in 8 ms ticks.
  const old=fixture(); old.timing.tickMs=8; old.ticks.forEach(tick=>{tick.timeMs=tick.tick*8;});
  const upgraded=upgradeTrajectory(old);
  assert.deepEqual([upgraded.timing.tickMs,standardProblems(upgraded).length,upgraded.ticks[1].timeMs],[8,0,8]);
}
const virtual=upgradeTrajectory(copy(cases.find(item=>item.name==='legacy-virtual-map').file));
assert.deepEqual([virtual.race.trackId,virtual.race.trainingMap,virtual.conversion.sourceConfiguration.track],
  ['village_R01','village_R01-vw-test','village_R01']);
// Inside the KartSim repository: the fixture the game's own AI 榜 tests use is a standard file and loads here.
const gameFixture=path.resolve(__dirname,'../../../testdata/ai-runs/input.json');
if(fs.existsSync(gameFixture)) {
  const file=JSON.parse(fs.readFileSync(gameFixture,'utf8'));
  assert.deepEqual(copy(standardProblems(file)),[]);
  assert.deepEqual(copy(rankingProblems(file)),[]);
  assert.equal(parseTrajectory(file).ticks.length,file.ticks.length);
}

// driveByEdges: a file's ordered events reach the env as they are; after the env's own rescue the held keys are pressed again.
const dispatched=[], pressed=[];
const env={rescues:0,held:{},acc:{dispatch:(events,route,mode)=>{
  assert.equal(mode,'ai-v1','trajectory replay must use v1 drift rules');
  dispatched.push(events.map(event=>`${event.action}${event.down?'+':'-'}`).join(' '));route('effect');}},
  route(){},applyKeys(held){pressed.push(Object.keys(held).filter(key=>held[key]).join(' '));}};
const drive=driveByEdges(env);
drive.edges=[{action:2,down:true},{action:5,down:true},{action:5,down:false}]; env.applyKeys({});
assert.deepEqual([dispatched[0],env.held.up,env.held.boost],['2+ 5+ 5-',true,false]);
env.rescues=1; drive.edges=[{action:0,down:true}]; env.applyKeys({});
assert.deepEqual([dispatched.length,pressed[0]],[1,'up left']);
drive.edges=[{action:6,down:true}]; env.applyKeys({});
assert.equal(dispatched[1],'6+','reorder-items is dispatched and holds no key');
drive.edges=[{action:11,down:true}];
assert.throws(()=>env.applyKeys({}),/复位键/);
console.log(`PASS trajectory validation, per-tick playback, 指法标准 cases (${cases.length}${parseAIInput?', checked against the game\'s AI 榜 parser':''}), upgrade, core and event replay`);
