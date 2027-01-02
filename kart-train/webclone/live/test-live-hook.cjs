const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { transformSync } = require(path.resolve(__dirname, '../KartSim-src/client/node_modules/esbuild'));
class Element {
  constructor() { this.children = []; this.style = {}; this.dataset = {}; this.hidden = false; const classes = new Set(); this.classList = {
    add: name => classes.add(name), remove: name => classes.delete(name), contains: name => classes.has(name),
    toggle: (name, force) => force ? classes.add(name) : classes.delete(name),
  }; }
  appendChild(child) { this.children.push(child); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  setAttribute() {}
  addEventListener(event, handler) { (this.events ??= {})[event] = handler; }
}
const document = { head: new Element(), body: new Element(), documentElement: new Element(), createElement: () => new Element() };
const events = {};
const actions = { Forward: 2, Reverse: 3, SteerLeft: 0, SteerRight: 1, Drift: 4, UseItemOrBooster: 5, ReorderItems: 6, GaugeState: 8, Reset: 11 };
const keys = { up: false, down: false, left: false, right: false, drift: false, boost: false, exceed: false };
const clock = { held: false, hold(ms, step, now) { this.held = true; this.now = now; }, release() { this.held = false; }, stretchNext() {} };
class Driver { ticks = 0; beforeTick() { this.ticks++; return keys; } afterTick() {} }
const mode = process.argv[2] || 'keys';
let keyStyle = 'current';
const shape = { rawHalfWidth: 0.75, rawHalfLength: 0.95, scaleX: 1, scaleY: 1, rawHeight: 1 };
const visual = { autoChargeLowSpeed: 110, transformTime: 700, isTransformAutoCharge: true };
const file = { track: 'test', name: 'test', kart: 0, kartName: '练习车', seconds: 1, laps: 1, tickMs: 16, repeat: 2, driverVersion: 8,
 tuning: { chargerEnabled: true }, rules: { shape: { ...shape }, clipMs: {}, visual: { ...visual } }, profileDigest: 'verified' };
if(mode==='tuning') file.tuning.chargerEnabled=false;
if(mode==='shape') file.rules.shape.rawHalfLength=0.8;
if(mode==='clips') file.rules.clipMs[1]=666;
if(mode==='visual') file.rules.visual.autoChargeLowSpeed=160;
if(mode==='default-repeat') delete file.repeat;
if(mode==='legacy') delete file.profileDigest;
if(mode==='version') file.driverVersion=5;
if(mode==='watch-kart') file.kart=1636;
let appearanceCalls = 0;
const modules = {
  './live-appearance': { startWithAppearance: async (host, selection) => { appearanceCalls++; return host.startRace(selection); } },
  './live-clock': { clock }, './live-policy': { Policy: class {} },
  './live-observe': { Observer: class {}, buildLiveTrack() {} }, './live-driver': { Driver },
  './src/input/driving-input': { DrivingAction: actions },
  './src/timeattack/lifecycle': { START_OBSTACLE_PHASE_MS: 464 },
};
const trajectoryModule = { exports: {} };
vm.runInNewContext(transformSync(fs.readFileSync(path.join(__dirname, 'live-trajectory.ts'), 'utf8'), {
  loader: 'ts', format: 'cjs', target: 'es2022',
}).code, { module: trajectoryModule, exports: trajectoryModule.exports });
modules['./live-trajectory'] = trajectoryModule.exports;
const moduleOut = { exports: {} };
const window = { addEventListener: (event, handler) => { events[event] = handler; } };
const posts = [];
const preferences = new Map();
const context = vm.createContext({ document, window, location: { search: mode === 'plain' ? '' : '?ai' },  // ?ai: opened for AI driving, as the panel's link does
  module: moduleOut, exports: moduleOut.exports, console: { ...console, error() {} },
  localStorage: { getItem: key => preferences.get(key) ?? null, setItem: (key,value) => preferences.set(key,value) },
  require: name => modules[name], fetch: async (path, options) => { if (path === '/ai/appearance') return { ok: true, status: 200, json: async () => ({ settings: { keyStyle } }) };
    if (options?.method === 'POST') posts.push(JSON.parse(options.body));
    return { ok: true, status: 200, json: async () => path === '/ai/drivers' ? [{ track: 'test' }] : file }; } });
const source = fs.readFileSync(path.join(__dirname, 'live-hook.ts'), 'utf8');
vm.runInContext(transformSync(source, { loader: 'ts', format: 'cjs', target: 'es2022' }).code, context);
(async () => {
  for (let i = 0; i < 12; i++) await Promise.resolve();
    if (mode !== 'plain') assert.equal(window.__aiLive.drivers.length, 1);
  const held = new Set(), transitions=[];
  const synchronized = [];
  /*======
   * 中文：给模拟物理加上 startRaceBooster 与计数，用于验证钩子不会替玩家补发满时长起步喷（保留原生 timing 技巧）。
   * EN: Add startRaceBooster and a counter to the mock physics, verifying the hook never grants a start boost for the player.
   *======*/
  let boostStarts = 0;
  const physics = { dualBoostAuto: true, setDualBoostAuto(enabled) { this.dualBoostAuto = enabled; },
    startRaceBooster() { boostStarts++; this.runtime.physicsState = 1; this.runtime.stateRemainingMs = 1400; },
    synchronizeClock: now => synchronized.push(now), tuning: { chargerEnabled: true, startBoosterTimeSpeed: 1400 }, collisionShape: { ...shape }, body: { position: {x:0,y:0,z:0}, linearVelocity: {x:0,y:0,z:0} }, state: {boostGauge:0,nitro:0}, runtime: {physicsState:0,animationSlot:0,stateRemainingMs:0} };
  const lifecycle = { phase: 1, startAtMs: 100 };
  const host = { kartView: { animation: { clips: [] }, visualConfig: { ...visual } }, userProfile: { equipment: { itemIds: { 52: 789 } } }, session: { lifecycle, selection: {} }, input: { isEnabled: true, records: [], cancelGameplayInput() { held.clear(); },
      setTouchAction(action, down) { transitions.push({action,down}); if (down) held.add(action); else held.delete(action); } },
    drivingInput: { mode: 'player' },
    getPhysics: () => physics, getTrack: () => ({ data: { trackId: 'test', sections: [], lapTarget: 1 }, surface: {}, getRouteState: () => ({ section: 0 }) }),
    shell: { halted: false } };
  const hook = moduleOut.exports;
  if (mode === 'plain') {
    // Opened as the game (no ?ai): nothing is drawn over it, no driver file is read, nobody takes the wheel.
    assert.equal(window.__aiLive.aiPage, false);
    assert.deepEqual([window.__aiLive.mode, window.__aiLive.enabled, window.__aiLive.drivers.length], ['manual', false, 0]);
    assert.equal(document.body.children.length, 0, 'no 驾驶模式 panel, no AI driver list, no key display');
    hook.aiReadyShown({});
    hook.aiBeforePlacement(host);
    hook.aiBeforeInput({ host }, 16);  // the countdown of a time-attack race on a map that has an AI driver
    lifecycle.phase = 2; hook.aiBeforeInput({ host }, 132);
    assert.equal(window.__aiLive.race, undefined, 'the player drives');
    assert.equal(host.drivingInput.mode, 'player');
    assert.equal(clock.held, false);
    assert.equal(transitions.length, 0);
    assert.equal(hook.aiKeepsRecord(host), true, 'and the race is the player\'s own record');
    assert.equal(hook.aiAllowsDrivingStep({ host }, 148), true);
    events.keydown?.({ code: 'F8', repeat: false, preventDefault() { throw new Error('F8 is not taken from the game here'); } });
    window.__aiLive.enabled = true;
    assert.equal(window.__aiLive.enabled, false, 'AI driving is not switched on in a page opened as the game');
    assert.equal(document.body.children.length, 0);
    assert.equal(posts.length, 0, 'nothing is exported either');
    console.log('PASS opened without ?ai the page is the plain game: no panels, no AI driver, the player drives and keeps the record');
    return;
  }
  const controls=document.body.children.find(el=>el.className==='ks-ai-import');
  const descendants=el=>[el,...el.children.flatMap(descendants)];
  const findControl=text=>descendants(controls).find(el=>el.textContent===text);
  const changeMode=mode=>descendants(controls).find(el=>el.dataset.driveMode===mode).events.click();
  assert.equal(window.__aiLive.mode,'ai');
  assert.equal(window.__aiLive.enabled,true);
  if(mode==='countdown') {
    for (const firstFrame of [16,17,31,32]) {
      changeMode('manual'); changeMode('ai');
      const countdown = {phase:1,startAtMs:7000+firstFrame};
      host.session.lifecycle=countdown;
      hook.aiBeforeInput({host},firstFrame);
      assert.equal(clock.now,firstFrame);
      assert.equal(synchronized.at(-1),firstFrame);
      assert.equal(hook.aiAllowsDrivingStep({host},firstFrame),true);
      assert.equal(hook.aiAllowsDrivingStep({host},firstFrame),false);
      assert.equal(hook.aiAllowsDrivingStep({host},firstFrame+16),true);
      assert.equal(hook.aiAllowsDrivingStep({host},firstFrame+16),false);
      const calls=synchronized.length;
      hook.aiBeforeInput({host},firstFrame);
      hook.aiBeforeInput({host},firstFrame+16);
      assert.equal(synchronized.length,calls+2,'early countdown frames must not advance physics');
      const warmupAt=countdown.startAtMs-480;
      hook.aiBeforeInput({host},warmupAt-16);
      assert.equal(synchronized.at(-1),warmupAt-16);
      hook.aiBeforeInput({host},warmupAt);
      assert.equal(synchronized.at(-1),warmupAt);
      const warmupCalls=synchronized.length;
      hook.aiBeforeInput({host},warmupAt+16);
      hook.aiBeforeInput({host},warmupAt+32);
      assert.equal(synchronized.length,warmupCalls,'the last 30 countdown ticks must advance physics');
      countdown.phase=2;
      hook.aiBeforeInput({host},countdown.startAtMs);
      assert.equal(window.__aiLive.race.ticks,1);
    }
    clock.release();
    assert.equal(hook.aiAllowsDrivingStep({host},100),true);
    assert.equal(hook.aiAllowsDrivingStep({host},100),true);
    console.log('PASS takeover pauses countdown physics, then settles the kart for the trained 30 ticks');return;
  }
  assert.deepEqual(descendants(controls).filter(el=>el.dataset.driveMode).map(el=>el.dataset.driveMode),['ai','replay','record','manual']);
  if(mode==='keys-setting') {
    const setting=descendants(controls).find(el=>el.className==='ks-drive-key-setting');
    const checkbox=setting.children[0];assert.equal(checkbox.checked,true);assert.equal(setting.hidden,false);
    hook.aiBeforePlacement(host);hook.aiBeforeInput({host},0);
    lifecycle.phase=2;keys.up=true;hook.aiBeforeInput({host},100);
    const keyBox=document.body.children.find(el=>el.className==='ks-ai-keys');
    assert.equal(keyBox.hidden,false);assert.ok(held.has(2));
    checkbox.checked=false;checkbox.events.change();assert.equal(keyBox.hidden,true);
    assert.equal(preferences.get('kart.live.showKeys'),'0');
    hook.aiBeforeInput({host},116);assert.equal(keyBox.hidden,true);assert.ok(held.has(2));
    checkbox.checked=true;checkbox.events.change();assert.equal(keyBox.hidden,false);
    assert.equal(preferences.get('kart.live.showKeys'),'1');assert.ok(held.has(2));
    checkbox.checked=false;checkbox.events.change();changeMode('manual');assert.equal(setting.hidden,true);
    changeMode('replay');assert.equal(setting.hidden,false);assert.equal(checkbox.checked,false);
    console.log('PASS key visibility defaults on, persists, shares AI/replay setting and never changes held driving keys');return;
  }
  if(mode==='appearance-routing') {
    let starts=0;
    const selection={characterItemId:2},startHost={startRace:async value=>{assert.equal(value,selection);starts++;}};
    await hook.aiStartRace(startHost,selection);assert.equal(appearanceCalls,1);
    changeMode('manual');await hook.aiStartRace(startHost,selection);
    changeMode('replay');await hook.aiStartRace(startHost,selection);
    assert.equal(starts,3);assert.equal(appearanceCalls,3);
    console.log('PASS AI, manual and replay Ready launches all apply global appearance');return;
  }
  if(mode==='build') {
    // One kart, two drivers: trained on the stock kart and on a garage build (改装). The page takes the one
    // whose kart numbers are the kart's numbers now; with neither it falls back to the stock one, which then refuses.
    const picked = JSON.parse(vm.runInContext(`drivers.clear();
      const stock = {track:'test',name:'原装',kart:7,seconds:90,repeat:2,tuning:{forwardAccel:2300}};
      const built = {track:'test',name:'改装',kart:7,seconds:88,repeat:2,build:'c132393',buildLabel:'魔方 最高速度3',tuning:{forwardAccel:2303.5}};
      drivers.set(driverKey('test',7,2,stock),stock); drivers.set(driverKey('test',7,2,built),built);
      JSON.stringify({ keys: [...drivers.keys()],
        stock: driverFor('test',7,undefined,{tuning:{forwardAccel:2300}}).name,
        built: driverFor('test',7,undefined,{tuning:{forwardAccel:2303.5}}).name,
        neither: driverFor('test',7,undefined,{tuning:{forwardAccel:1}}).name,
        beforeTheKartExists: driverFor('test',7).name,
        label: driverRace(built), refusal: tuningDifferences(built,{tuning:{forwardAccel:2300}}) })`, context));
    assert.deepEqual(picked, { keys: ['test-k7','test-k7-kbc132393'], stock: '原装', built: '改装', neither: '原装',
      beforeTheKartExists: '原装', label: '个人 · 标准 · 改装 魔方 最高速度3', refusal: ['forwardAccel'] });
    // Only the built driver exists: it is still offered, and its mismatch names the build to set in the garage.
    physics.tuning = { forwardAccel: 2300 };
    host.session.selection = { vehicleItemId: 7 };
    vm.runInContext(`drivers.delete('test-k7'); Object.assign(drivers.get('test-k7-kbc132393'), {laps:1,tickMs:16,driverVersion:8})`, context);
    hook.aiBeforePlacement(host); hook.aiBeforeInput({host},0);
    assert.equal(window.__aiLive.race, undefined);
    assert.match(window.__aiLive.text, /带改装训练的（魔方 最高速度3），请先在车库把这辆车改成同样的改装/);
    console.log('PASS a kart with a garage build gets the driver trained on that build, and a mismatch says which build');return;
  }
  if(mode==='nolink') {
    // 禁止 Link: such a driver has its own key and label. Alone it still takes over; beside an ordinary driver of the
    // same map and kart the ordinary one goes first, whichever was loaded first; a row the player picked stays picked.
    const picked = JSON.parse(vm.runInContext(`drivers.clear();
      const guarded = {track:'test',name:'禁Link',kart:7,seconds:91,repeat:1,noLink:true};
      const plain = {track:'test',name:'普通',kart:7,seconds:90,repeat:1};
      drivers.set(driverKey('test',7,1,guarded),guarded);
      const alone = driverFor('test',7).name;
      drivers.set(driverKey('test',7,1,plain),plain);
      const both = driverFor('test',7).name;
      pinnedDriver = guarded;
      const pinned = driverFor('test',7).name;
      pinnedDriver = undefined;
      JSON.stringify({ keys: [...drivers.keys()], defaultRhythm: driverKey('test',7,2,guarded), alone, both, pinned,
        label: driverRace(guarded), plainLabel: driverRace(plain) })`, context));
    assert.deepEqual(picked, { keys: ['test-k7-nolink-rpt1','test-k7-rpt1'], defaultRhythm: 'test-k7-nolink', alone: '禁Link',
      both: '普通', pinned: '禁Link', label: '个人 · 标准 · 禁止 Link', plainLabel: '个人 · 标准' });
    console.log('PASS a 禁止 Link driver has its own key and label, and gives way to an ordinary driver unless it was picked');return;
  }
  if(mode==='roster') {
    vm.runInContext(`drivers.clear();
      for (const entry of [
        {track:'z_map',name:'地图 Z',kart:1,kartName:'慢车',seconds:80},
        {track:'a_map',name:'<地图 A>',kart:2,kartName:'<车型>',seconds:90},
        {track:'z_map',name:'地图 Z',kart:3,kartName:'快车',seconds:60},
        {track:'a_map',name:'<地图 A>',kart:4,kartName:'最快车',seconds:50}
      ]) drivers.set(driverKey(entry.track,entry.kart),entry);
      showIdle();`,context);
    const hint=document.body.children.find(el=>el.className==='ks-ai-driver-hint');
    const rows=descendants(hint).filter(el=>el.className==='ks-ai-list')[0].children[1].children;
    assert.deepEqual(rows.map(row=>row.children.slice(0,3).map(cell=>cell.textContent)),[
      ['<地图 A>','最快车','0:50:00'],['<地图 A>','<车型>','1:30:00'],
      ['地图 Z','快车','1:00:00'],['地图 Z','慢车','1:20:00']
    ]);
    assert.equal(rows[2].className,'ks-ai-map-start');
    changeMode('manual'); changeMode('ai');
    assert.equal(descendants(hint).filter(el=>el.className==='ks-ai-list').length,1);
    console.log('PASS driver table groups maps, sorts times within maps and renders names as text'); return;
  }
  if(mode.startsWith('watch') || mode.startsWith('replay-watch')) {
    const replayWatch=mode.startsWith('replay-watch');
    const scenario=replayWatch?mode.slice('replay-'.length):mode;
    if(replayWatch) {
      const initial=Array(11).fill(0);
      const recording={format:'kart-ai-live-trajectory-v1',race:{trackId:'test',trackName:'test',kart:{itemId:1636,name:'测试车'},
        laps:1,raceMs:16,ticks:1,flyingPet:{equipped:scenario.endsWith('-pet'),itemId:scenario.endsWith('-pet')?789:null}},
        timing:{tickMs:16,repeat:1,actionGranularity:'per-physics-tick'},start:initial,
        ticks:[{tick:0,timeMs:0,keys:{...keys},action:0,state:initial}]};
      const input=controls.children.find(el=>el.type==='file');
      const start=descendants(controls).find(el=>Object.hasOwn(el.dataset,'replayStart'));
      assert.equal(start.hidden,true);assert.equal(start.disabled,true);
      if(scenario==='watch-filename') {
        for(const name of ['invalid.txt','../drive.json','CON.json','drive?.json']) {
          input.files=[{name,size:500,text:async()=>{throw Error('must reject before reading');}}];
          await input.events.change();
          assert.match(descendants(controls).find(el=>el.className==='ks-drive-status').textContent,/文件名不合法/);
          assert.equal(start.hidden,true);assert.equal(window.__aiLive.mode,'ai');
        }
        console.log('PASS illegal replay filenames refused before reading or launching');return;
      }
      input.files=[{name:'海湾-指法.JSON',size:500,text:async()=>JSON.stringify(recording)}];
      await input.events.change();assert.equal(start.hidden,false);assert.equal(start.disabled,false);
      file.kart=1636;
    }
    let release;
    const pending = new Promise(resolve => { release=resolve; });
    let starts=0;
    const previous={mapPath:'old-map',trackId:'old',vehiclePath:'old-kart',vehicleItemId:99,
      characterPath:'rider',characterItemId:2,story:{test:true},ranked:{test:true}};
    const previousOptions={speed:4,booster:1,showGhost:true};
    const previousProfile={equipment:{itemIds:{52:123,1:2,2:7}},nickname:'fixture'};
    let selection=previous,options=previousOptions,profile=previousProfile;
    const shell={current:'Ready',started:false,isReadyStageOpening:false};
    const controller={disposed:false,host:{shell,getSelection:()=>selection,getReadyOptions:()=>options,
      setSelection:value=>{selection=value;},setReadyOptions:value=>{options=value;},
      getProfile:()=>profile,setProfile:value=>{profile=value;},
      getLibrary:()=>({timeAttackTrackCatalog:async()=>{await pending;return scenario==='watch-missing-map'?[]:[{id:'TeSt',path:'right-map'}];},
        timeAttackGarageCatalog:async()=>({equipment:scenario==='watch-missing-pet'?[]:[{category:52,itemId:789}],karts:scenario==='watch-missing-kart'?[]:[
          {itemId:0,path:'wrong-kart',systemKey:'another-system'},
          {itemId:0,path:'practice-kart',systemKey:'practiceKart'},
          {itemId:1636,path:'light-kart',systemKey:undefined}]})})},
      readyModalBusy:()=>false,randomTrackSession:{selectGroup:value=>{controller.group=value;}},
      activeRandomGroup:{id:'old-group'},
      startRaceFromReady:async(s,o)=>{starts++;selection=s;options=o;
        if(scenario!=='watch-failure'){shell.started=true;shell.current='TimeAttack';}}};
    hook.aiReadyShown(controller);
    if(scenario==='watch-pin-repeat') {
      vm.runInContext(`drivers.clear();
        const base=${JSON.stringify(file)};
        drivers.set(driverKey('test',0,16),{...base,name:'fast',repeat:16});
        drivers.set(driverKey('test',0,32),{...base,name:'slow',repeat:32});
        showIdle();`,context);
    }
    const watch=()=>descendants(document.body).find(el=>replayWatch?Object.hasOwn(el.dataset,'replayStart')
      :el.dataset.aiWatch===(scenario==='watch-pin-repeat'?'test-rpt32':`test${file.kart?'-k'+file.kart:''}`));
    assert.equal(watch().disabled,false);
    if(scenario==='watch-busy') {
      shell.modal='settings';watch().events.click();
      assert.equal(starts,0);assert.match(window.__aiLive.text,/关闭其他窗口/);
      console.log('PASS watch refuses modal navigation without changing selection');return;
    }
    watch().events.click();watch().events.click();
    assert.equal(watch().disabled,true);assert.equal(watch().textContent,'正在准备…');
    assert.equal(window.__aiLive.mode,replayWatch?'replay':'ai');changeMode('manual');assert.equal(window.__aiLive.mode,replayWatch?'replay':'ai');
    if(replayWatch) {
      assert.equal(findControl('选择指法 JSON').disabled,true);
      assert.equal(findControl('清除文件').disabled,true);
    }
    if(scenario==='watch-navigate') shell.current='Garage';
    release();
    for(let i=0;i<30;i++) await Promise.resolve();
    assert.equal(watch().disabled,false);
    if(scenario==='watch-pin-repeat') {
      assert.equal(starts,1);
      hook.aiBeforeInput({host},0);
      assert.ok(window.__aiLive.race);
      assert.equal(window.__aiLive.race.name,'slow','the clicked driver must be the one that takes over');
      assert.equal(window.__aiLive.race.repeat,32,'the clicked driver keeps its rhythm');
      console.log('PASS clicked AI driver remains pinned instead of falling back to another rhythm');return;
    }
    if(scenario==='watch-failure'||scenario.startsWith('watch-missing')||scenario==='watch-navigate') {
      assert.equal(selection,previous);assert.equal(options,previousOptions);
      assert.equal(profile,previousProfile);
      assert.equal(controller.activeRandomGroup.id,'old-group');
      assert.match(window.__aiLive.text,/进入失败/);
      assert.equal(starts,scenario==='watch-failure'?1:0);
      console.log('PASS watch failure retains prior selection/options and enables retry');return;
    }
    assert.equal(starts,1);assert.equal(selection.trackId,'TeSt');assert.equal(selection.mapPath,'right-map');
    assert.equal(selection.vehicleItemId,file.kart);assert.equal(selection.vehiclePath,file.kart?'light-kart':'practice-kart');
    assert.equal(selection.vehicleSystemKey,file.kart?undefined:'practiceKart');assert.equal(selection.characterPath,'rider');
    assert.equal(selection.story,undefined);assert.equal(selection.ranked,undefined);
    assert.equal(options.speed,7);assert.equal(options.booster,0);assert.equal(options.showGhost,false);
    assert.equal(controller.group,undefined);
    if(replayWatch) {
      assert.equal(profile.equipment.itemIds[52],scenario.endsWith('-pet')?789:undefined);
      assert.equal(profile.equipment.itemIds[1],2);assert.equal(profile.equipment.itemIds[2],7);
      assert.equal(previousProfile.equipment.itemIds[52],123,'account profile must not be mutated');
      assert.equal(window.__aiLive.mode,'replay');
    }
    console.log('PASS watch launches exact map/system kart, removes special race options and prevents duplicate starts');return;
  }
  if(mode==='return-ready') {
    hook.aiBeforePlacement(host);hook.aiBeforeInput({host},0);
    lifecycle.phase=2;keys.up=true;hook.aiBeforeInput({host},100);
    assert.ok(window.__aiLive.race);assert.ok(held.has(2));
    assert.equal(host.drivingInput.mode, 'ai-v1');
    hook.aiReadyShown();
    assert.equal(host.drivingInput.mode, 'player');
    assert.equal(window.__aiLive.race,undefined);assert.equal(held.size,0);
    assert.equal(document.documentElement.classList.contains('ks-ai-race-screen'),false);
    assert.equal(hook.aiKeepsRecord(host),false);
    console.log('PASS returning to Ready releases the old driver and restores the roster before another shortcut');return;
  }
  if(mode==='manual') {
    changeMode('manual');
    hook.aiBeforePlacement(host); hook.aiBeforeInput({host},0);
    assert.equal(host.currentPlayerSlot,undefined); assert.equal(window.__aiLive.race,undefined);
    assert.equal(host.drivingInput.mode, 'player');
    assert.equal(hook.aiKeepsRecord(host),true); assert.equal(transitions.length,0);
    assert.ok(document.documentElement.classList.contains('ks-ai-race-screen'),'manual races hide the overlays too');
    changeMode('replay');
    const nextLifecycle={phase:1,startAtMs:200}; host.session.lifecycle=nextLifecycle;
    hook.aiBeforeInput({host},100);
    assert.equal(window.__aiLive.race,undefined,'empty replay mode must never fall back to AI');
    assert.equal(host.drivingInput.mode, 'player');
    assert.equal(hook.aiKeepsRecord(host),true);
    changeMode('ai'); nextLifecycle.startAtMs=300; hook.aiBeforeInput({host},100);
    assert.ok(window.__aiLive.race); keys.up=true; nextLifecycle.phase=2; hook.aiBeforeInput({host},300);
    const activeRace=window.__aiLive.race; changeMode('ai');
    assert.deepEqual(window.__aiLive.race,activeRace,'clicking the selected mode must not interrupt driving');
    assert.equal(host.drivingInput.mode, 'ai-v1');
    assert.ok(held.has(2)); changeMode('manual');
    assert.equal(host.drivingInput.mode, 'player');
    assert.equal(window.__aiLive.race,undefined); assert.equal(held.size,0);
    assert.equal(hook.aiKeepsRecord(host),false,'AI-assisted race remains excluded after returning to manual');
    changeMode('ai'); hook.aiBeforeInput({host},316);
    assert.equal(window.__aiLive.race,undefined,'changing mode mid-race must not retake control');
    console.log('PASS default AI, explicit manual, empty replay, mode switch releases keys and preserves assisted-race exclusion'); return;
  }
  if (mode === 'record') {
    // 录制示范: the player drives; the page writes down what their keys do to every physics tick, and the kart after it.
    const actionsOf = { ArrowUp: [2], ArrowLeft: [0], ShiftLeft: [4], KeyR: [11], KeyZ: [99] };
    Object.assign(host.input, { keyboardActions: new Set(), touchActions: new Set(), keyMap: {}, resolveActions: code => actionsOf[code] ?? [] });
    host.getReadyOptions = () => ({ speed: 7, version: '国服', booster: 0 });
    host.session.selection.vehicleItemId = 1587;
    // what the game does with a frame's key records right after the hook has looked at them (GameplayInputQueue.drain)
    const drain = () => { for (const record of host.input.records.splice(0)) for (const action of actionsOf[record.code] ?? [])
      if (record.down) host.input.keyboardActions.add(action); else host.input.keyboardActions.delete(action); };
    const frame = (now, ...records) => { host.input.records.push(...records); hook.aiBeforeInput({ host }, now); drain(); };
    assert.deepEqual(JSON.parse(JSON.stringify(hook.playerEdges({ records: [{ action: 5, down: true }, { action: 5, down: true }, { code: 'ArrowUp', down: true }],
      keyboardActions: new Set(), touchActions: new Set(), keyMap: {}, resolveActions: code => actionsOf[code] ?? [] }))),
      [{ action: 5, down: true }, { action: 2, down: true }], 'a touch button already down is not pressed twice');
    changeMode('record');
    assert.equal(window.__aiLive.mode, 'record');
    /*======
     * 中文：先模拟真实输入队列带时间戳（hasTimedInput=true），确认录制开始后被屏蔽为 false，杜绝 1 ms replayBefore 循环。
     * EN: Simulate a timed input queue (hasTimedInput=true), then assert demo recording hides it to prevent the 1 ms replayBefore loop.
     *======*/
    Object.defineProperty(host.input, 'hasTimedInput', { configurable: true, get: () => true });
    hook.aiBeforePlacement(host);
    assert.equal(host.currentPlayerSlot, 0, 'the same start slot as the drivers');
    frame(0);                                        // the countdown: the race is taken for recording
    assert.ok(window.__aiLive.race); assert.equal(clock.held, true, 'the page runs in whole 16 ms steps, as in training');
    assert.equal(host.input.hasTimedInput, false, 'demo recording disables the 1 ms timed-input replay loop');
    assert.equal(host.drivingInput.mode, 'ai-v1', 'recorded demonstrations use the same drift rules as playback');
    assert.equal(hook.aiKeepsRecord(host), true, 'the player drove: the race stays their own record');
    frame(84, { code: 'ArrowUp', down: true });      // forward goes down during the countdown and stays down
    /*======
     * 中文：模拟 GO 前 100 ms 窗口内提前点燃的起步喷（剩余 1368 ms），验证倒计时阶段钩子不清理、不补发，
     *      保留游戏原生「提前点燃并烧时长」的行为与起步 timing 技巧。
     * EN: Simulate an early start boost (1368 ms left) inside the GO-100 ms window and assert the countdown leaves
     *     it untouched, preserving the native early ignition, burned duration and start-timing skill.
     *======*/
    physics.runtime.physicsState = 1; physics.runtime.stateRemainingMs = 1368;
    frame(96);
    assert.equal(physics.runtime.physicsState, 1, 'pre-GO start boost is not cleared during the countdown');
    assert.equal(physics.runtime.stateRemainingMs, 1368, 'and its remaining duration is preserved');
    assert.equal(boostStarts, 0, 'the hook does not start a boost for the player');
    /*======
     * 中文：再模拟 GO 帧排空输入时游戏自己点燃起步喷（phase 已切到 RACING），验证钩子在 GO 快照前既不清理
     *      也不因按住前进直接补满 1400 ms，起步喷完全取决于玩家的原生 timing。
     * EN: Also simulate the game igniting the boost on the GO frame (phase already RACING); assert the hook neither
     *     clears it before the GO snapshot nor grants a free 1400 ms just because forward is held.
     *======*/
    physics.runtime.physicsState = 1; physics.runtime.stateRemainingMs = 1400;
    lifecycle.phase = 2;
    frame(100, { code: 'ArrowLeft', down: true }, { code: 'KeyZ', down: true });   // tick 0
    assert.equal(boostStarts, 0, 'holding forward does not grant a full start boost on tick 0');
    assert.equal(physics.runtime.stateRemainingMs, 1400, 'the game-native boost state is left as-is');
    assert.equal(transitions.length, 0, 'nothing is pressed for the player');
    assert.ok(host.input.keyboardActions.has(0), 'and no key is taken away from them');
    /*======
     * 中文：模拟 1 ms 浏览器抖动帧与重复的待处理按键记录：不产生幽灵拍、不写重复边沿，并剥离 DOM 时间戳。
     * EN: Simulate a 1 ms browser stutter frame and a repeated pending key record: no ghost tick, no duplicate edge,
     *     and DOM timestamps are stripped.
     *======*/
    host.input.records.push({ code: 'ArrowLeft', down: true, atMs: 101 });
    hook.aiBeforeInput({ host }, 101);
    assert.equal(host.input.records[0]?.atMs, undefined, 'demo recording strips DOM timestamps so the game stays on whole 16 ms ticks');
    physics.body.position.x = 1;
    frame(116, { code: 'ShiftLeft', down: true }, { code: 'ShiftLeft', down: false }, { code: 'ShiftLeft', down: true });   // tick 1
    hook.aiBeforeInput({ host }, 116);               // a display frame without a physics step
    physics.body.position.x = 2;
    frame(132, { code: 'ArrowLeft', down: false }, { code: 'KeyR', down: true });   // tick 2
    physics.body.position.x = 3;
    lifecycle.phase = 3; lifecycle.finishElapsedMs = 48; lifecycle.finishAtMs = 148;
    frame(148);
    const saved = window.__aiLive.last;
    assert.equal(window.__aiLive.race, undefined); assert.equal(clock.held, false);
    /*======
     * 中文：退出录制后输入队列的 hasTimedInput 覆盖被撤销，恢复原有计时输入行为。
     * EN: The hasTimedInput override is removed when leaving the demo, restoring the original input queue behavior.
     *======*/
    assert.equal(Object.getOwnPropertyDescriptor(host.input, 'hasTimedInput'), undefined, 'the input queue is restored after leaving');
    assert.equal(host.drivingInput.mode, 'player');
    assert.equal(transitions.length, 0, 'the end of the race lets go of nothing either');
    assert.equal(saved.race.drivenBy, 'player');
    assert.deepEqual([saved.race.trackId, saved.race.kart.itemId, saved.race.raceMs, saved.race.ticks, saved.timing.tickMs, saved.timing.repeat],
      ['test', 1587, 48, 3, 16, 1]);
    assert.deepEqual(JSON.parse(JSON.stringify(saved.ticks.map(tick => tick.edges))), [
      [{ action: 2, down: true }, { action: 0, down: true }],                          // held since the countdown, then this frame's press; the unknown key is left out
      [{ action: 4, down: true }, { action: 4, down: false }, { action: 4, down: true }],   // a pulse inside one tick keeps its order
      [{ action: 0, down: false }, { action: 11, down: true }]]);                      // the reset key is a driving action too
    // values made inside the page's context are compared as plain data
    const plain = value => JSON.parse(JSON.stringify(value));
    assert.deepEqual(plain(saved.ticks.map(tick => [tick.keys.up, tick.keys.left, tick.keys.drift])), [[true, true, false], [true, true, true], [true, false, true]]);
    assert.deepEqual(plain(saved.ticks.map(tick => tick.state[0])), [1, 2, 3], 'the kart after each tick');
    assert.deepEqual(plain(saved.ticks.map(tick => tick.action)), [4, 13, 12], 'the trainer\'s action id of the held keys');
    /*======
     * 中文：导出的 GO 快照如实记录游戏原生的起步喷状态（physicsState=1），钩子不改写入值。
     * EN: The exported GO snapshot records the game-native start-boost state as-is (physicsState=1), untouched by the hook.
     *======*/
    assert.equal(saved.start[8], 1, 'the exported GO snapshot reflects the native start boost without hook interference');
    assert.match(saved.state, /示范录制完成/);
    assert.deepEqual(plain(trajectoryModule.exports.standardProblems(plain(saved))), [], 'the recording is a standard 指法 file');
    assert.equal(trajectoryModule.exports.parseTrajectory(plain(saved)).ticks.length, 3);
    for (let i = 0; i < 6; i++) await Promise.resolve();
    assert.equal(posts.at(-1).race.drivenBy, 'player', 'handed to the live server, which keeps finished demonstrations');
    assert.equal(hook.aiKeepsRecord(host), true);
    // F8 stops a recording; an unfinished race has no race time, so the server does not keep it.
    const next = { phase: 1, startAtMs: 1100 }; host.session.lifecycle = next;
    frame(1000); next.phase = 2; frame(1100, { code: 'ArrowUp', down: true }); frame(1116);
    events.keydown({ code: 'F8', repeat: false, preventDefault() {} });
    assert.equal(window.__aiLive.mode, 'manual'); assert.equal(window.__aiLive.race, undefined);
    assert.deepEqual([window.__aiLive.last.race.raceMs, window.__aiLive.last.race.drivenBy], [0, 'player']);
    assert.match(window.__aiLive.last.state, /示范录制已停止/);
    assert.equal(hook.aiKeepsRecord(host), true);
    console.log('PASS record mode writes the player\'s own key events and the kart of every tick, presses nothing, keeps the record theirs');
    return;
  }
  if(!mode.startsWith('replay')) changeMode('ai');
  if(mode.startsWith('replay')) {
    const initial = [0,0,0,0,0,0,0,0,0,0,0];
    const recording = {format:'kart-ai-live-trajectory-v1',race:{trackId:'test',trackName:'test',kart:{itemId:0,name:'练习车'},
      laps:1,raceMs:32,ticks:2,flyingPet:{equipped:true,itemId:789}},
      timing:{tickMs:16,repeat:2,actionGranularity:'per-physics-tick'},start:initial,
      ticks:[{tick:0,timeMs:0,keys:{...keys,up:true},action:10,state:[...initial.slice(0,10),10]},
             {tick:1,timeMs:16,keys:{...keys,left:true},action:20,state:[...initial.slice(0,10),20]}]};
    if(mode==='replay-track') recording.race.trackId='other';
    if(mode==='replay-pet') recording.race.flyingPet.itemId=123;
    if(mode==='replay-start') recording.start=[10,...initial.slice(1)];
    if(mode==='replay-early-boost') {
      recording.start[8]=1; recording.ticks[0].state[8]=1; recording.ticks[1].state[8]=1;
    }
    if(mode==='replay-drift') recording.ticks[1].state[0]=10;
    if(mode==='replay-environment'||mode==='replay-tuning') {
      recording.environment={tuning:{...file.tuning},rules:JSON.parse(JSON.stringify(file.rules))};
      if(mode==='replay-tuning') recording.environment.tuning.chargerEnabled=false;
    }
    if(mode==='replay-laps') recording.race.laps=2;
    if(mode==='replay-edges') {
      recording.ticks[0].edges=[{action:2,down:true},{action:5,down:true},{action:5,down:false}];
      recording.ticks[1].edges=[{action:2,down:false},{action:2,down:true},{action:2,down:false},{action:0,down:true}];
    }
    const input=controls.children.find(el=>el.type==='file');
    input.files=[{name:'drive.json',size:500,text:async()=>JSON.stringify(recording)}];
    await input.events.change();
    if(mode==='replay-switch-ai') {
      changeMode('ai'); hook.aiBeforeInput({host},0);
      assert.ok(window.__aiLive.race);
      lifecycle.phase=2; hook.aiBeforeInput({host},100);
      assert.equal(held.size,0,'policy keys must not be replaced by imported replay keys');
      changeMode('manual'); assert.equal(window.__aiLive.last.playback,undefined,'AI mode must use its policy even with a recording loaded');
      changeMode('replay');
      host.session.lifecycle={phase:1,startAtMs:200}; hook.aiBeforeInput({host},100);
      assert.ok(window.__aiLive.race,'switching modes must retain the imported recording');
      host.session.lifecycle.phase=2; hook.aiBeforeInput({host},200);
      assert.ok(held.has(2)); changeMode('manual'); assert.ok(window.__aiLive.last.playback);
      console.log('PASS imported recording is retained across modes and never overrides the AI policy'); return;
    }
    hook.aiBeforePlacement(host);
    if(mode!=='replay-track') assert.equal(host.currentPlayerSlot,0);
    hook.aiBeforeInput({host},0);
    if(['replay-track','replay-pet','replay-tuning','replay-laps'].includes(mode)) {
      assert.equal(host.drivingInput.mode, 'player');
      assert.equal(window.__aiLive.race,undefined); assert.equal(held.size,0); assert.equal(window.__aiLive.enabled,false);
      console.log('PASS '+mode+' mismatch refused before pressing keys'); return;
    }
    assert.equal(host.drivingInput.mode, 'ai-v1');
    lifecycle.phase=2;
    hook.aiBeforeInput({host},100);
    if(mode==='replay-start') {
      assert.equal(host.drivingInput.mode, 'player');
      assert.equal(held.size,0); assert.match(window.__aiLive.last.state,/起步状态不匹配/);
      console.log('PASS mismatched initial state refuses playback'); return;
    }
    /*======
     * 中文：回放 GO 前已点燃的起步喷时，按记录还原剩余时长（1400 - 85*16 = 40 ms）与 boostTime，
     *      随后照常严格比对 GO 快照和逐拍轨迹，不豁免校验。
     * EN: When replaying a pre-GO start boost, restore its remaining duration (1400 - 85*16 = 40 ms) and
     *     boostTime from the recording, then still compare the GO snapshot and every tick strictly.
     *======*/
    if(mode==='replay-early-boost') {
      assert.equal(physics.runtime.physicsState,1,'replay restores the GO-started boost state');
      assert.equal(physics.runtime.stateRemainingMs,40,'with the remaining duration inferred from the last boosted tick');
      assert.equal(physics.state.boostTime,0.04,'and the matching boost timer');
    }
    assert.ok(held.has(2)); assert.ok(!held.has(0));
    if(mode==='replay-edges') assert.equal(JSON.stringify(transitions),JSON.stringify(recording.ticks[0].edges));
    if(mode==='replay-f8') {
      events.keydown({code:'F8',repeat:false,preventDefault(){}});
      assert.equal(host.drivingInput.mode, 'player');
      assert.equal(held.size,0); assert.equal(window.__aiLive.race,undefined);
      assert.equal(hook.aiKeepsRecord(host),false);
      console.log('PASS replay F8 releases keys and preserves record exclusion'); return;
    }
    hook.aiBeforeInput({host},100); // duplicate display frame cannot consume the next tick
    assert.equal(window.__aiLive.race.ticks,1);
    hook.aiBeforeInput({host},116);
    assert.ok(!held.has(2)); assert.ok(held.has(0),'keys must change every tick even when repeat=2');
    if(mode==='replay-finish') { lifecycle.phase=3; lifecycle.finishElapsedMs=32; lifecycle.finishAtMs=132; }
    hook.aiBeforeInput({host},132);
    assert.equal(held.size,0,'end of stream must release keys');
    assert.equal(host.drivingInput.mode, 'player');
    assert.equal(window.__aiLive.last.ticks.length,2);
    assert.equal(hook.aiKeepsRecord(host),false,'replays cannot become player records');
    assert.ok(window.__aiLive.last.environment.rules.visual);
    trajectoryModule.exports.parseTrajectory(window.__aiLive.last);
    if(mode==='replay-edges') assert.equal(JSON.stringify(window.__aiLive.last.ticks.map(t=>t.edges)),JSON.stringify(recording.ticks.map(t=>t.edges)),'export preserves ordered pulses');
    if(mode==='replay-finish') assert.match(window.__aiLive.last.state,/按键重放跑完.*用时与原记录一致/);
    assert.equal(window.__aiLive.last.playback.firstDifference!==null,mode==='replay-drift');
    if(mode==='replay-finish') {
      const resultBar=descendants(controls).find(el=>el.className==='ks-drive-result');
      assert.equal(resultBar.hidden,false,'finished replay offers the export action');
      assert.match(resultBar.children[0].textContent,/上一场/);
      assert.equal(resultBar.children[1].dataset.exportLast!==undefined,true);
      assert.equal(resultBar.children[1].disabled,false);
    }
    // Invalid import retains the previous usable recording and reports the problem inline.
    input.files=[{name:'invalid.json',size:20,text:async()=>'{}'}]; await input.events.change();
    assert.match(descendants(controls).find(el=>el.className==='ks-drive-status').textContent,/导入失败/);
    const toggle=findControl('收起'); const details=descendants(controls).find(el=>el.className==='ks-drive-details');
    toggle.events.click(); assert.equal(input.hidden,true); assert.equal(details.hidden,true);
    assert.equal(toggle.textContent,'展开');
    toggle.events.click(); assert.equal(details.hidden,false);
    console.log('PASS '+mode+' imports through UI, replays every physics tick, ignores duplicate frames, reports drift and releases keys'); return;
  }
  if(mode==='default-repeat') {
    assert.deepEqual([...window.__aiLive.drivers],['test'],'missing repeat must use the default driver key');
    hook.aiBeforeInput({ host }, 0);
    assert.equal(window.__aiLive.race.repeat,2,'missing repeat must report the default decision rhythm');
    lifecycle.phase=2; hook.aiBeforeInput({host},116);
    hook.aiReadyShown();
    const exported=window.__aiLive.last;
    assert.equal(exported.race.repeat,2);
    assert.equal(exported.timing.repeat,2);
    assert.equal(exported.timing.decisionMs,32);
    assert.equal(exported.timing.decisionHz,31.25);
    console.log('PASS: missing repeat defaults to 2 everywhere, including the exported timing'); return;
  }
  hook.aiBeforeInput({ host }, 0);
  if(mode!=='keys') {
    assert.equal(window.__aiLive.enabled,false,'inconsistent configuration must disable AI takeover');
    assert.equal(window.__aiLive.race,undefined);
    assert.equal(held.size,0,'failed validation cannot press any key');
    console.log(`PASS: ${mode} mismatch refuses takeover before any input`);
    return;
  }
  const box = document.body.children.find(el => el.className === 'ks-ai-keys');
  assert.equal(host.drivingInput.mode, 'ai-v1', 'AI driving uses v1 from the countdown');
  assert.ok(box && !box.hidden);
  assert.equal(window.__aiLive.keyStyle, 'current');
  assert.equal(box.dataset.style, 'current');
  const lights = box.children[1].children.flatMap(el => el.children);
  assert.equal(lights.length, 7);
  lifecycle.phase = 2;
  let now = 100;
  for (const [name, action] of [['up', 2], ['down', 3], ['left', 0], ['right', 1], ['drift', 4], ['boost', 5], ['exceed', 8]]) {
    const light = lights.find(el => el.dataset.key === name);
    keys[name] = true; hook.aiBeforeInput({ host }, now += 16);
    assert.ok(held.has(action) && light.classList.contains('is-held'), name + ' lights on press');
    keys[name] = false; hook.aiBeforeInput({ host }, now += 16);
    assert.ok(!held.has(action) && !light.classList.contains('is-held'), name + ' resets on release');
  }
  keys.up = keys.down = true;
  hook.aiBeforeInput({ host }, now += 16);
  events.keydown({ code: 'F8', repeat: false, preventDefault() {} });
  assert.equal(host.drivingInput.mode, 'player', 'F8 restores manual drift rules immediately');
  assert.ok(box.hidden && lights.every(el => !el.classList.contains('is-held')));
  assert.equal(held.size, 0);
  assert.equal(window.__aiLive.enabled, false);
  assert.ok(document.documentElement.classList.contains('ks-ai-race-screen'),'F8 must not restore menus during a race');
  hook.aiReadyShown();
  assert.ok(!document.documentElement.classList.contains('ks-ai-race-screen'),'returning to Ready restores the menus');
  const exported = window.__aiLive.last;
  assert.equal(exported.format, 'kart-ai-live-trajectory-v1');
  assert.equal(exported.race.flyingPet.itemId, 789);
  assert.equal(exported.race.kart.name, '练习车');
  assert.equal(exported.timing.tickHz, 62.5);
  assert.equal(exported.timing.decisionHz, 31.25);
  assert.ok(exported.ticks.every(tick => tick.keys && Object.keys(tick.keys).length === 7));
  // Every export is a 指法标准 file: the race it was driven in, and for every tick the key events really dispatched.
  const plain = JSON.parse(JSON.stringify(exported));
  assert.deepEqual(JSON.parse(JSON.stringify(trajectoryModule.exports.standardProblems(plain))), []);
  assert.deepEqual(plain.conversion.sourceConfiguration, {track: plain.race.trackId, kart: plain.race.kart.itemId, region: '国服',
    speed: 7, resourceVersion: 'p3553', personalNitro: true, startSlot: 0});
  // 双喷: the page drove with the player's automatic dual booster, and the file says so (the AI 榜 turns it off).
  assert.equal(plain.race.dualBoostAuto, true);
  assert.equal(trajectoryModule.exports.dualBoostAuto(plain), true);
  const replayed = {};
  for (const tick of plain.ticks) {
    for (const edge of tick.edges) replayed[trajectoryModule.exports.EDGE_KEY[edge.action]] = edge.down;
    for (const [key, down] of Object.entries(tick.keys)) assert.equal(!!replayed[key], down, `tick ${tick.tick}: the events leave ${key} as recorded`);
  }
  assert.ok(plain.ticks.some(tick => tick.edges.length > 0));
  assert.equal(posts.at(-1).ticks.length, exported.ticks.length);
  for (const style of ['compact', 'minimal', 'current']) {
    keyStyle = style; hook.aiReadyShown();
    await new Promise(resolve => setTimeout(resolve, 0));
    assert.equal(window.__aiLive.keyStyle, style);
    assert.equal(box.dataset.style, style);
  }
  console.log('PASS: all seven AI keys light and reset, F8 clears them, and compact/minimal/current styles follow settings.');
})();
