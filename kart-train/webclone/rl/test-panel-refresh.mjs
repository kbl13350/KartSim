// Run with node webclone/rl/test-panel-refresh.mjs [path/to/panel.html]. No running services required.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const documentSource = readFileSync(process.argv[2] || new URL("./panel.html", import.meta.url), "utf8");
const externalStyle = !documentSource.includes("<style>");
const externalScript = !documentSource.includes("<script>");
const externalScripts = [...documentSource.matchAll(/<script src="([^"]+)"><\/script>/g)].map(match => match[1]);
const source = externalScripts.length
  ? externalScripts.map(path => readFileSync(new URL("." + path, import.meta.url), "utf8")).join("\n")
  : documentSource.match(/<script>([\s\S]*?)<\/script>/)[1];
const styleSource = documentSource.match(/<style>([\s\S]*?)<\/style>/)?.[1]
  ?? readFileSync(new URL("./panel.css", import.meta.url), "utf8");
// Source assertions cover the served markup and its separated stylesheet and script.
const panelSource = [
  documentSource,
  ...(externalStyle ? [styleSource] : []),
  ...(externalScript ? [source] : []),
].join("\n");
const elements = new Map();
const element = id => {
  if (!elements.has(id)) elements.set(id, {
    id, innerHTML: "", disabled: true, tagName: "DIV", value: "", style: {}, dataset: {},
    scrollTop: 0, clientWidth: 0, clientHeight: 0,
    checked: undefined,
    listeners: {},
    addEventListener(type, listener) { this.listeners[type] = listener; },
    classList: { add() {}, remove() {}, toggle() {} },
    setAttribute() {},
    showModal() { this.open = true; },
    close() { this.open = false; },
    append() {},
    contains(active) { return active === this || active?.section === id; },
    remove() {},
  });
  return elements.get(id);
};
const handlers = { document: {}, window: {} };
const alerts = [];
const raceQuery = `mode=${encodeURIComponent("个人")}&speedVersion=${encodeURIComponent("国服")}&speedTier=${encodeURIComponent("标准")}`;
const document = {
  activeElement: null, hidden: false, body: { dataset: {} },
  getElementById: element,
  createElement: tagName => ({ tagName: String(tagName).toUpperCase(), className: "", textContent: "", remove() {}, append() {}, setAttribute() {} }),
  querySelector: selector => element(selector.slice(1)),
  querySelectorAll: () => [],
  addEventListener(type, listener) { handlers.document[type] = listener; },
};
const stored = {};
const context = vm.createContext({
  document,
  setTimeout() {},
  // These checks drive the hand-operated two-step page, so they open on 简单 as a returning user would;
  // the 新手 default of a first visit has its own section at the end.
  localStorage: { getItem: key => key === "panel.level" ? "simple" : null, setItem(key, value) { stored[key] = value; } },
  window: { scrollY: 0, addEventListener(type, listener) { handlers.window[type] = listener; },
    scrollTo({ top }) { this.scrollY = top; } },
  URLSearchParams,
  alert(message) { alerts.push(message); },
});
const run = code => vm.runInContext(code, context);
run(source.replace(/refresh\(\);\s*setInterval\(refresh, 5000\);/, ""));
const requestJson = run("get");
run(`
  window.realRenderActiveJobs = renderActiveJobs;
  window.realRefresh = refresh;
  renderMaps = renderTaskFilters = renderActiveJobs = renderPositions = loadCourse = () => {};
  renderAll = () => { renderOverview(); renderTrain(); renderCustom(); };
  const pending = [];
  get = path => new Promise((resolve, reject) => pending.push({path, resolve, reject}));
  const baseDetail = {track:S.track, jobs:[], replays:[], knobs:[], switches:[], gauge:100, recent:10};
  const baseOverview = {hub:true, web:false, live:false, localOnly:true, machines:[], staticVersion:'v1',
    maps:[{track:S.track,trainable:true}], karts:[{id:0,name:'test'}], activeJobs:[], tasks:[]};
  const baseCatalog = {version:'v1', maps:[{track:S.track,name:'Village',trainable:true}], karts:[{id:0,name:'test'}]};
  S.o = baseOverview; S.d = baseDetail;
  renderTrain(); renderCustom();
`);
const request = path => {
  const next = run("pending.shift()");
  assert.equal(next.path, path);
  return next;
};
const flush = async () => { for (let i = 0; i < 8; i++) await Promise.resolve(); };
const worker = (name, overrides = {}) => ({
  name, approved: true, online: true, local: true, localWorker: true, address: "127.0.0.1", cpus: 8,
  slots: 2, available: 2, running: 0, queued: 0, jobs: [], ...overrides,
});
const overview = (machines, extra = {}) => JSON.parse(run(`JSON.stringify({...baseOverview, ...${JSON.stringify(extra)}, staticVersion:S.staticCatalog?.version || baseOverview.staticVersion, machines:${JSON.stringify(machines)}})`));
const focus = (id, section, tagName, value) => {
  const field = element(id);
  Object.assign(field, { section, tagName, value });
  document.activeElement = field;
  return field;
};
const pollOverview = async (machines, extra = {}) => {
  run("S.view = 'new'");
  const refreshing = run("refresh()");
  let overviewRequest = request(`/api/overview?kart=0&${raceQuery}`);
  overviewRequest.resolve(overview(machines, extra));
  await flush();
  if (!run("S.staticCatalog")) {
    const catalog = request("/api/static");
    catalog.resolve(JSON.parse(run("JSON.stringify(baseCatalog)")));
    await flush();
  }
  const detail = request(`/api/map?track=${run("S.track")}&kart=0&repeat=2&${raceQuery}`);
  return { refreshing, detail };
};
const finish = async poll => {
  poll.detail.resolve(JSON.parse(run("JSON.stringify(baseDetail)")));
  await poll.refreshing;
};

// In local-only mode a worker that has not checked in yet is shown without remote controls.
const hours = focus("startHours", "train", "INPUT", "0.25");
const unchangedForm = element("train").innerHTML;
let poll = await pollOverview([worker("local-worker", { approved: false, online: false })]);
assert.match(element("checks").innerHTML, /本机 worker<\/b><span>未在线/);
assert.match(element("trainMachines").innerHTML, /待接入/);
assert.doesNotMatch(panelSource, /批准连接/);
assert.equal(element("train").innerHTML, unchangedForm, "typing must not replace the form");
assert.equal(document.activeElement, hours);
assert.equal(hours.value, "0.25");
assert.equal(element("taskStartButton").disabled, true);
assert.equal(element("taskNextButton").disabled, true);
await finish(poll);
assert.equal(alerts.length, 1, "an unavailable local worker raises one direct alert");
assert.match(alerts[0], /本机 worker 当前不可用/);
assert.equal(run("pending.length"), 0, "static catalog is requested only once across overview polls");

// A first page load while services are still starting must not warn about a worker that has not checked in yet.
run("S.workerAlerted = false");
const alertsBeforeStartup = alerts.length;
poll = await pollOverview([worker("local-worker", { approved: false, online: false })], { serviceStartup: { state: "starting" } });
await finish(poll);
assert.equal(alerts.length, alertsBeforeStartup, "worker startup does not raise a false unavailable alert");

// A changed static version reloads maps and karts before applying dynamic status.
const changed = run("refresh()");
  request(`/api/overview?kart=0&${raceQuery}`).resolve(JSON.parse(run("JSON.stringify({...baseOverview, staticVersion:'v2', machines:[]})")));
await flush();
const changedCatalog = request("/api/static");
changedCatalog.resolve(JSON.parse(run("JSON.stringify({...baseCatalog, version:'v2', maps:[...baseCatalog.maps,{track:'new_track',name:'New',trainable:true}]})")));
await flush();
const changedDetail = request(`/api/map?track=village_R01&kart=0&repeat=2&${raceQuery}`);
assert.ok(run("S.staticCatalog.maps.some(row => row.track === 'new_track')"));
changedDetail.resolve(JSON.parse(run("JSON.stringify(baseDetail)")));
await changed;

// Switching the selected map reuses the catalog and only loads that map's detail.
run("S.track = 'new_track'");
const mapChanged = run("refresh()");
request(`/api/overview?kart=0&${raceQuery}`).resolve(JSON.parse(run("JSON.stringify({...baseOverview, staticVersion:'v2', maps:[], machines:[]})")));
await flush();
const mapDetail = request(`/api/map?track=new_track&kart=0&repeat=2&${raceQuery}`);
mapDetail.resolve(JSON.parse(run("JSON.stringify({...baseDetail, track:'new_track'})")));
await mapChanged;
assert.equal(run("pending.length"), 0, "changing maps must not reload the static catalog");

// The local worker comes online while the custom form is edited; a stale external record must stay hidden.
const tag = focus("customTag", "custom", "INPUT", "my-experiment");
run(`S.custom.tag = 'my-experiment'; S.custom.hours = 0.75; S.custom.values['--seed'] = '7'`);
const remote = worker("remote-worker", { local: false, localWorker: false, address: "192.0.2.1" });
poll = await pollOverview([worker("local-worker"), remote]);
assert.match(element("trainMachines").innerHTML, /local-worker/);
assert.doesNotMatch(element("trainMachines").innerHTML, /remote-worker/);
assert.doesNotMatch(element("trainMachines").innerHTML, /批准连接/);
assert.match(element("customMachine").innerHTML, /local-worker/);
assert.doesNotMatch(element("customMachine").innerHTML, /remote-worker/);
assert.equal(element("taskStartButton").disabled, false);
assert.equal(element("taskNextButton").disabled, true, 'a fresh kart keeps step two disabled');
run("setTaskLevel('advanced')");
assert.equal(element("taskCustomButton").disabled, false);
assert.equal(element("taskStartButton").hidden, true);
assert.equal(element("taskNextButton").hidden, true);
run("setTaskLevel('simple')");
assert.equal(document.activeElement, tag);
assert.equal(tag.value, "my-experiment");
assert.equal(run("S.custom.values['--seed']"), "7");
await finish(poll);

// Keep the local choice, refresh availability even with the picker focused, and clear it when offline.
focus("customMachine", "custom", "SELECT", "local-worker");
run("S.custom.machine = 'local-worker'");
poll = await pollOverview([worker("local-worker", { available: 0, running: 2 })]);
assert.equal(run("S.custom.machine"), "local-worker");
assert.match(element("customMachine").innerHTML, /local-worker[^>]*selected[^>]*>本机 · local-worker · 位置已满，新任务排队/);
assert.equal(document.activeElement, element("customMachine"));
await finish(poll);
poll = await pollOverview([worker("local-worker", { online: false })]);
assert.equal(run("S.custom.machine"), null);
await finish(poll);

poll = await pollOverview([]);
assert.match(element("customMachine").innerHTML, /本机 worker 未在线/);
assert.equal(element("taskStartButton").disabled, true);
assert.equal(element("taskNextButton").disabled, true);
assert.doesNotMatch(element("train").innerHTML, /data-act=start/, 'the fixed dock is the only first-step start control');
assert.doesNotMatch(element("custom").innerHTML, /data-act=custom/, 'the fixed dock is the only advanced start control');
await finish(poll);

// An older overview must not roll back a newer worker list.
const old = run("refresh()"), oldOverview = request(`/api/overview?kart=0&${raceQuery}`);
poll = await pollOverview([worker("local-worker")]);
oldOverview.resolve(overview([]));
await old;
assert.equal(run("S.o.machines[0].name"), "local-worker");
await finish(poll);

// Slow map detail may finish after the next overview. It must still render, using the newest machine state.
// Otherwise a map response slower than the polling interval would be discarded forever.
const slow = await pollOverview([worker("local-worker")]);
poll = await pollOverview([worker("local-worker")]);
slow.detail.resolve({ ...JSON.parse(run("JSON.stringify(baseDetail)")), marker: "slow-but-valid" });
await slow.refreshing;
assert.equal(run("S.d.marker"), "slow-but-valid");
assert.equal(run("S.o.machines[0].name"), "local-worker");
await finish(poll);

// Legacy mode values must not bring back the removed mode switch.
poll = await pollOverview([worker("local-worker", { mode: "full", adaptive: true, slots: 4, available: 0, running: 4 })]);
assert.match(element("trainMachines").innerHTML, /自动负载平衡/);
assert.doesNotMatch(element("trainMachines").innerHTML, /data-act="mode"/);
await finish(poll);
poll = await pollOverview([worker("local-worker", { adaptive: false })]);
assert.match(element("trainMachines").innerHTML, /重启 worker 后启用动态调节/);
assert.match(element("trainMachines").innerHTML, /更新项目后重启后台服务/);
await finish(poll);

// Environment setup is managed per worker and never exposed as an offline action.
poll = await pollOverview([worker("gpu-worker", {environmentManage:true, environmentState:"ready",
  runtime:{device:"cuda", gpu:"RTX 5060 Ti", torch:"2.7.1+cu128", python:"worker/.venv/python"}})]);
assert.match(element("trainMachines").innerHTML, /RTX 5060 Ti/);
assert.match(element("trainMachines").innerHTML, /&#9889; GPU/);
assert.doesNotMatch(element("trainMachines").innerHTML, /&#128034; CPU/);
assert.match(element("trainMachines").innerHTML, /data-act="worker-environment"[^>]*>安装\/检查训练环境/);
await finish(poll);
poll = await pollOverview([worker("cpu-worker", {environmentManage:true, environmentState:"ready",
  runtime:{device:"cpu", torch:"2.7.1", python:"worker/.venv/python"}})]);
assert.match(element("trainMachines").innerHTML, /&#128034; CPU/);
assert.doesNotMatch(element("trainMachines").innerHTML, /&#9889; GPU/);
await finish(poll);
poll = await pollOverview([worker("unknown-worker", {environmentManage:true})]);
assert.doesNotMatch(element("trainMachines").innerHTML, /&#9889; GPU|&#128034; CPU/);
await finish(poll);
poll = await pollOverview([worker("gpu-worker", {environmentManage:true, environmentPending:true})]);
assert.match(element("trainMachines").innerHTML, /data-act="worker-environment"[^>]*disabled[^>]*>等待安装/);
await finish(poll);
poll = await pollOverview([worker("gpu-worker", {environmentManage:true, environmentState:"preparing"})]);
assert.match(element("trainMachines").innerHTML, /data-act="worker-environment"[^>]*disabled[^>]*>正在准备环境/);
await finish(poll);
poll = await pollOverview([worker("gpu-worker", {environmentManage:true, environmentState:"failed"})]);
assert.match(element("trainMachines").innerHTML, /data-act="worker-environment"[^>]*>重试安装环境/);
await finish(poll);
poll = await pollOverview([worker("gpu-worker", {environmentManage:true, online:false})]);
assert.match(element("trainMachines").innerHTML, /data-act="worker-environment"[^>]*disabled/);
await finish(poll);

// Returning to the tab requests fresh state immediately, even if a background timer was throttled.
run("let wakeups = 0; refresh = () => { wakeups++; }");
document.hidden = true;
handlers.document.visibilitychange();
assert.equal(run("wakeups"), 0);
document.hidden = false;
handlers.document.visibilitychange();
handlers.window.focus();
assert.equal(run("wakeups"), 2);
console.log("PASS local worker online/offline states, hidden remote records, focused forms/picker, dispatch buttons, stale overviews and tab wakeups");

run(`S.d.jobs = [
  {name:'import-best', model:true, best:null, imported:{filename:'village_R01-k1587-best-95.621.pt'}},
  {name:'import-last', last:true, best:null, imported:{filename:'village_R01-k1587-last-96.888.pt'}},
  {name:'normal', model:true, best:94, last:true}
]`);
const importedStarts = JSON.parse(run("JSON.stringify(customStarts())"));
assert.ok(importedStarts.some(([value, label]) => value === 'import-best' && label.includes('best-95.621.pt')));
assert.ok(importedStarts.some(([value, label]) => value === 'import-last:last' && label.includes('last-96.888.pt')));
assert.ok(importedStarts.some(([value]) => value === 'normal'));
console.log('PASS imported best/last models appear in continuation choices without claimed race scores');

run(`document.querySelector = selector => selector.startsWith('#jobs details') ? {dataset:{}} : document.getElementById(selector.slice(1));
S.d.jobs = [{name:'seeded', kart:0, model:true, last:true, best:95, races:[], recent:{median:null,finished:0,races:0}, active:true,
  status:'running', statusText:'训练中', stage:1, machine:'worker', planned:1, hours:0.2, extras:[], finishMode:{enabled:true},
  resources:null, collisions:null, oldRules:false, pace:null, init:'', start:null, seed:8042}]; S.d.allJobs = S.d.jobs; S.jobFilter='all'; renderJobs()`);
assert.match(element('jobs').innerHTML, /class="seedBadge"[^>]*>种子 8042<\/span>/);
console.log('PASS running and historical task rows show the seed in a separate badge');
run(`S.d.jobs[0].seed=null; renderJobs()`);
assert.match(element('jobs').innerHTML, /class="seedBadge"[^>]*>默认 1<\/span>/);
console.log('PASS tasks without an explicit seed show the trainer default clearly');
// 首次完赛: the hour of a run's first finished timed race, what a 跨赛道起步 run is compared by with a from-scratch one.
run(`S.d.jobs[0].firstFinish = 0.21; S.d.jobs[0].borrowTrack = 'forest_R02'; S.d.jobs[0].extras = ['跨赛道起步：森林 的模型']; renderJobs()`);
assert.match(element('jobs').innerHTML, /首次完赛 0\.21 h<\/small>/);
assert.match(element('jobs').innerHTML, /class="paramChip">跨赛道起步：森林 的模型<\/span>/);
run(`S.d.jobs[0].firstFinish = null; S.d.jobs[0].borrowTrack = null; S.d.jobs[0].extras = []; renderJobs()`);
assert.doesNotMatch(element('jobs').innerHTML, /首次完赛/);
console.log('PASS the task table shows when a run first finished a timed race');

// Model downloads belong to their task rows; the transfer dialog only keeps the global KSV tools.
run(`const card = jobCardHTML({name:'history-best', map:'village_R01', mapName:'城镇高速公路', kart:0,
  status:'done', statusText:'已结束', active:false, model:true, last:true, best:95.488, hours:1, planned:1,
  recent:{median:95.5,finished:1,races:1}, recentTimes:[95.488], lastRace:[0.2,'finished',95.488],
  extras:[], finishMode:{enabled:true}, resources:null, collisions:null, oldRules:false, stage:2, seed:1,
  machine:'本机', driver:{state:'current'}, imported:null, start:null, init:null, parent:null}, true); window.__historyCard = card`);
const historyCard = run("window.__historyCard");
assert.match(historyCard, /data-act="export-model" data-job="history-best" data-which="best"/);
assert.match(historyCard, /data-act="export-model" data-job="history-best" data-which="last"/);
assert.match(historyCard, /data-act="export-keys" data-job="history-best"[^>]*>导出指法</, 'the best model also exports its fingering');
assert.doesNotMatch(historyCard, /data-act="transfer-open"/);
run(`window.__noModelCard = jobCardHTML({name:'no-best', map:'village_R01', mapName:'城镇高速公路', kart:0,
  status:'done', statusText:'已结束', active:false, model:false, last:true, best:null, hours:1, planned:1,
  recent:{median:null,finished:0,races:1}, recentTimes:[], lastRace:[0.2,'fell',30],
  extras:[], finishMode:{enabled:true}, resources:null, collisions:null, oldRules:false, stage:1, seed:1,
  machine:'本机', driver:null, imported:null, start:null, init:null, parent:null}, true)`);
assert.doesNotMatch(run("window.__noModelCard"), /data-act="export-keys"/, 'no finished model, no fingering to export');
run(`S.o = {...S.o, tasks:[], jobs:[
  {name:'best-only', kart:0, model:true, best:95.488},
  {name:'last-only', kart:0, model:false, last:true, best:null},
  {name:'other-kart', kart:1587, model:true, best:96}
], karts:[{id:0,name:'练习车'},{id:1587,name:'另一辆车'}]}; S.transferJob=null; renderKsvTools()`);
assert.equal(run('S.transferJob'), 'best-only');
assert.match(element('bestKsvExport').innerHTML, /id="bestKsvJob"/);
assert.match(element('bestKsvExport').innerHTML, /data-act="ksv-best" data-job="best-only"/);
assert.doesNotMatch(element('bestKsvExport').innerHTML, /last-only/);
run(`S.o.tasks=[{id:'ksv-1',key:['ksv-best','best-only'],state:'running'}]; renderKsvTools()`);
assert.match(element('bestKsvExport').innerHTML, /disabled>正在制作 KSV/);
run(`S.o.tasks=[{id:'ksv-1',key:['ksv-best','best-only'],state:'done',download:'/api/ksv-best-download?id=ksv-1',text:'录像用时 95.488 秒'}]; renderKsvTools()`);
assert.match(element('bestKsvExport').innerHTML, /href="\/api\/ksv-best-download\?id=ksv-1"/);
assert.match(element('bestKsvExport').innerHTML, /95.488 秒/);
run(`S.o.tasks=[]; S.transferJob='other-kart'; renderKsvTools()`);
assert.equal(run('S.transferJob'), 'other-kart');
assert.match(element('bestKsvExport').innerHTML, /data-job="other-kart"/);
assert.match(element('bestKsvExport').innerHTML, /另一辆车/);
run(`S.o.jobs=[]; renderKsvTools()`);
assert.match(element('bestKsvExport').innerHTML, /还没有带 best.pt 的训练任务/);
console.log('PASS task-owned PT downloads and global KSV task selection');

// Native details owns content visibility; refreshes must preserve the user's expansion.
document.activeElement = null;
run('S.custom = freshCustom(); renderCustom()');
assert.doesNotMatch(element('custom').innerHTML, /id="customPositions" hidden/);
handlers.document.toggle({ target: { matches: selector => selector === '.positionPicker', open: true } });
run('S.custom.hours = 0.5; renderCustom()');
assert.match(element('custom').innerHTML, /class="positionPicker" open/);
handlers.document.toggle({ target: { matches: selector => selector === '.positionPicker', open: false } });
run('S.custom.hours = 0.75; renderCustom()');
assert.doesNotMatch(element('custom').innerHTML, /class="positionPicker" open/);
console.log('PASS advanced position settings expand, collapse and retain state across form refreshes');

// KSV 路线学习. A panel program from before it sends no KSV settings, and the block is left out.
run('S.custom = freshCustom(); renderCustom()');
assert.doesNotMatch(element('custom').innerHTML, /id="ksvOn"/);
{
  const knob = (name, label, high) => ({ name, label, integer: false, standard: 0, low: 0, high, help: `${label}的说明` });
  const knobsBefore = run('JSON.stringify(S.d.knobs)');
  run(`S.d.knobs = ${JSON.stringify([knob('--ksv-time-reward', 'KSV 速度奖励', 5), knob('--ksv-route-reward', 'KSV 路线奖励', 5),
    knob('--ksv-start', 'KSV 走线起步', 1), knob('--entropy', '探索力度', 0.2)])};
    S.ksvChoices = { track: S.track, loading: false, rows: [{ path: 'vega.ksv', name: 'vega.ksv', player: 'VEGA', seconds: 93.551, kartName: '棉花糖' }] };
    S.custom = freshCustom(); renderCustom()`);
  const form = () => element('custom').innerHTML;
  // Off: the switch alone, its three settings stay out of the ordinary setting boxes and out of the summary.
  assert.match(form(), /<details class="positionPicker ksvLearning" ><summary>KSV 路线学习/);
  assert.match(form(), /id="ksvOn" >/);
  assert.doesNotMatch(form(), /id="ksvPick"|data-knob="--ksv-start"/);
  assert.equal((form().match(/data-knob="--entropy"/g) || []).length, 1);
  // The block the user opened stays open across a redraw without touching the course-position block.
  handlers.document.toggle({ target: { matches: selector => selector === '.ksvLearning', open: true } });
  run('renderCustom()');
  assert.match(form(), /class="positionPicker ksvLearning" open/);
  assert.equal(run('S.custom.positionsOpen'), false);
  // On: first-try values, the library's recordings of this map, each setting once.
  handlers.document.change({ target: { id: 'ksvOn', checked: true, dataset: {}, blur() {} } });
  assert.equal(run('S.custom.values["--ksv-start"]'), '0.5');
  assert.equal(run('S.custom.values["--ksv-route-reward"]'), '0.3');
  assert.equal(run('S.custom.values["--ksv-time-reward"]'), undefined);
  assert.match(form(), /<option value="vega.ksv" >vega.ksv · VEGA · 93.551 秒 · 棉花糖<\/option>/);
  assert.match(form(), /<option value="__file__">从电脑里选一个 KSV 文件…<\/option>/);
  for (const flag of ['--ksv-start', '--ksv-route-reward', '--ksv-time-reward'])
    assert.equal((form().match(new RegExp(`data-knob="${flag}"`, 'g')) || []).length, 1, flag);
  assert.ok(form().indexOf('data-knob="--ksv-start"') < form().indexOf('data-knob="--ksv-route-reward"'), 'the start share comes first');
  // Without a reference nothing can be sent.
  const posts = [], notes = () => element('note').textContent || element('note').innerHTML;
  context.confirm = () => true;
  context.fetch = async (path, options) => {
    posts.push([path, options.headers['Content-Type'], options.headers['Content-Type'] === 'application/json' ? JSON.parse(options.body) : options.body]);
    return path === '/api/ksv-reference'
      ? { ok: true, json: async () => ({ ok: true, id: '0123456789ab', name: 'vega.ksv', player: 'VEGA', time: 93.551, starts: 341, track: 'village_R01' }) }
      : { ok: true, json: async () => ({ ok: true, text: '已派出' }) };
  };
  const button = { disabled: false, textContent: '开始' };
  run('S.custom.hours = 1');
  context.ksvButton = button;
  run('customSubmit(ksvButton, S.track, "城镇")');
  await flush();
  assert.deepEqual(posts, []);
  // Picking a library recording asks the panel to read it; the page keeps what came back.
  handlers.document.change({ target: { id: 'ksvPick', value: 'vega.ksv', dataset: {}, blur() {} } });
  await flush();
  assert.deepEqual(posts.shift(), ['/api/ksv-reference', 'application/json', { library: 'vega.ksv', track: run('S.track') }]);
  assert.equal(run('S.custom.ksv.id'), '0123456789ab');
  assert.match(form(), /已读取：vega.ksv · VEGA · 93.551 秒 · 341 个起步点/);
  assert.match(form(), /<option value="vega.ksv" selected>/);
  assert.match(run('customChanges().join("；")'), /KSV 走线起步 0 → 0.5；.*KSV 参考 vega.ksv|KSV 参考 vega.ksv/);
  run('customSubmit(ksvButton, S.track, "城镇")');
  await flush();
  const [path, , body] = posts.shift();
  assert.equal(path, '/api/do');
  assert.equal(body.action, 'custom');
  assert.equal(body.ksvReference, '0123456789ab');
  assert.deepEqual([body.settings['--ksv-start'], body.settings['--ksv-route-reward'], body.settings['--ksv-time-reward']], [0.5, 0.3, undefined]);
  // A recording with no clean moment cannot give starts: the share goes back to 0 and only the line reward is left.
  context.fetch = async () => ({ ok: true, json: async () => ({ ok: true, id: 'ba9876543210', name: 'drift.ksv', player: '', time: 90, starts: 0 }) });
  run('setKsvReference({ library: "drift.ksv" })');
  await flush();
  assert.equal(run('S.custom.values["--ksv-start"]'), '0');
  assert.match(form(), /没有可用的起步点/);
  // Switched off again, the KSV settings and the reference are not sent.
  handlers.document.change({ target: { id: 'ksvOn', checked: false, dataset: {}, blur() {} } });
  context.fetch = async (path, options) => { posts.push([path, JSON.parse(options.body)]); return { ok: true, json: async () => ({ ok: true, text: '已派出' }) }; };
  run('customSubmit(ksvButton, S.track, "城镇")');
  await flush();
  const sent = posts.shift()[1];
  assert.equal(sent.ksvReference, null);
  assert.deepEqual(Object.keys(sent.settings).filter(flag => flag.startsWith('--ksv')), []);
  // A reading that fails says why and leaves no reference behind.
  context.fetch = async () => ({ ok: false, json: async () => ({ error: '这份 KSV 是 beach_R01 的，不是当前地图 village_R01。' }) });
  run('S.custom.ksvOn = true; setKsvReference({ library: "beach.ksv" })');
  await flush();
  assert.equal(run('S.custom.ksv.id'), undefined);
  assert.match(form(), /这份 KSV 是 beach_R01 的/);
  run(`S.d.knobs = ${knobsBefore}; S.ksvChoices = null; S.custom = freshCustom(); renderCustom()`);
}
console.log('PASS KSV route learning: off by default, picks a library recording, sends its reference with the task');

// 跨赛道起步: models of other tracks are a group of their own in the start picker. They are never picked for you, the
// run keeps the first step's standard settings, and the form says which kind of start it sends.
{
  const posts = [];
  const custom = () => element('custom').innerHTML;
  const saved = run('JSON.stringify([S.d.jobs, S.d.crossStarts ?? null])');
  run(`S.d.jobs = [{name:'normal', kart:S.kart, model:true, best:94, last:true}];
    S.d.crossStarts = [
      {job:'village-fast', map:'village_R09', mapName:'老图', kart:S.kart, kartName:'本车型', sameKart:true, seconds:95.5, imported:false, oldRules:false, buildLabel:''},
      {job:'forest-import', map:'forest_R02', mapName:'森林', kart:1430, kartName:'测试车', sameKart:false, seconds:null, imported:true, oldRules:true, buildLabel:'满改'}];
    S.custom = freshCustom(); renderCustom()`);
  assert.equal(run('S.custom.start'), 'normal');  // this map's own model stays the default
  assert.deepEqual(JSON.parse(run('JSON.stringify(crossStarts())')), [
    ['cross:village-fast', '老图 · 本车型（本车） · 在那张图 95.50 秒'],
    ['cross:forest-import', '森林 · 测试车 · 改装 满改 · 导入的模型（未复测） · 旧规则']]);
  assert.match(custom(), /<optgroup label="其他赛道的模型（跨赛道起步）"><option value="cross:village-fast" >老图/);
  assert.match(custom(), /比两个任务在任务表里的“首次完赛”/);
  assert.equal(run('customStandard({ name: "--gauge-reward", standard: 0 })'), 0);  // continuing this map's model
  // Without a model of this map the form starts from scratch, not from another track.
  run('S.d.jobs = []; S.custom = freshCustom(); renderCustom()');
  assert.equal(run('S.custom.start'), '');
  handlers.document.change({ target: { id: 'customStart', value: 'cross:village-fast', dataset: {}, blur() {} } });
  assert.equal(run('customCross()'), true);
  assert.equal(run('customStandard({ name: "--gauge-reward", standard: 0 })'), run('S.d.gauge'));
  assert.match(run('customDiff()'), /等于“第一步”，只是网络不从零开始，而是继承另一张图的模型/);
  run('renderCustom()');
  assert.equal(run('S.custom.start'), 'cross:village-fast');  // a redraw keeps the choice
  assert.match(custom(), /<option value="cross:village-fast" selected>/);
  context.confirm = question => { posts.push(question); return true; };
  context.fetch = async (path, options) => { posts.push([path, JSON.parse(options.body)]); return { ok: true, json: async () => ({ ok: true, text: '已派出' }) }; };
  context.crossButton = { disabled: false, textContent: '开始' };
  run('S.custom.hours = 1; customSubmit(crossButton, S.track, "新图")');
  await flush();
  assert.match(posts.shift(), /起点：跨赛道起步 · 老图 · 本车型（本车）/);
  const [path, body] = posts.shift();
  assert.equal(path, '/api/do');
  assert.deepEqual([body.action, body.start, body.crossTrack], ['custom', 'village-fast', true]);
  assert.equal(body.settings['--gauge-reward'], undefined);  // the standard is left to the dispatcher
  // A model the list no longer offers falls back to the default start.
  run('S.d.crossStarts = []; renderCustom()');
  assert.equal(run('S.custom.start'), '');
  assert.doesNotMatch(custom(), /跨赛道起步/);
  // This map's own model is sent as before.
  run(`S.d.jobs = [{name:'normal', kart:S.kart, model:true, best:94, last:true}]; S.custom = freshCustom(); renderCustom(); S.custom.hours = 1;
    customSubmit(crossButton, S.track, "新图")`);
  await flush();
  posts.shift();
  assert.deepEqual((({ start, crossTrack }) => [start, crossTrack])(posts.shift()[1]), ['normal', false]);
  run(`[S.d.jobs, S.d.crossStarts] = ${saved}; S.custom = freshCustom(); renderCustom()`);
}
console.log('PASS cross-track start: other tracks\' models are offered apart, never by default, and sent with the first step\'s standard');

// 禁止 Link: the models trained with it are marked in both lists, picking one switches the option on for the new
// run, and the switch travels with the request like any other.
{
  const posts = [];
  const saved = run('JSON.stringify([S.d.jobs, S.d.crossStarts ?? null, S.d.switches])');
  run(`S.d.switches = [{name:'--no-link', label:'禁止 Link 漂移', help:''}, {name:'--flying', label:'飞行起步', help:''}];
    S.d.jobs = [{name:'plain', kart:S.kart, model:true, best:94, last:true, noLink:false},
                {name:'guarded', kart:S.kart, model:true, best:97, last:true, noLink:true}];
    S.d.crossStarts = [{job:'far-guarded', map:'village_R09', mapName:'老图', kart:S.kart, kartName:'本车型', sameKart:true, seconds:95.5, imported:false, oldRules:false, buildLabel:'', noLink:true}];
    S.custom = freshCustom(); renderCustom()`);
  const labels = Object.fromEntries(JSON.parse(run('JSON.stringify([...customStarts(), ...crossStarts()])')));
  assert.match(labels.guarded, /禁止 Link/);
  assert.match(labels['guarded:last'], /禁止 Link/);
  assert.doesNotMatch(labels.plain, /禁止 Link/);
  assert.match(labels['cross:far-guarded'], /禁止 Link$/);
  const pick = value => handlers.document.change({ target: { id: 'customStart', value, dataset: {}, blur() {} } });
  pick('plain');
  assert.equal(run('!!S.custom.switches["--no-link"]'), false, 'an ordinary model leaves the option off');
  pick('guarded:last');
  assert.equal(run('S.custom.switches["--no-link"]'), true, 'a 禁止 Link model switches it on');
  assert.equal(run('!!S.custom.switches["--flying"]'), false, 'and no other switch');
  handlers.document.change({ target: { dataset: { switch: '--no-link' }, checked: false } });
  assert.equal(run('S.custom.switches["--no-link"]'), false, 'it can still be switched off by hand');
  run('S.custom.switches = {}');
  pick('cross:far-guarded');
  assert.equal(run('S.custom.switches["--no-link"]'), true, 'also for a model of another track');
  context.confirm = question => { posts.push(question); return true; };
  context.fetch = async (path, options) => { posts.push([path, JSON.parse(options.body)]); return { ok: true, json: async () => ({ ok: true, text: '已派出' }) }; };
  context.linkButton = { disabled: false, textContent: '开始' };
  run('S.custom.hours = 1; customSubmit(linkButton, S.track, "新图")');
  await flush();
  assert.match(posts.shift(), /禁止 Link 漂移/);
  assert.deepEqual(posts.shift()[1].switches, ['--no-link']);
  // A panel program from before the switch has none to set: picking the model changes nothing.
  run('S.d.switches = []; S.custom.switches = {}');
  pick('guarded');
  assert.equal(run('JSON.stringify(S.custom.switches)'), '{}');
  run(`[S.d.jobs, S.d.crossStarts, S.d.switches] = ${saved}; S.custom = freshCustom(); renderCustom()`);
}
console.log('PASS 禁止 Link: its models are marked among the starts, and picking one switches the option on for the new run');

run(`S.o={...baseOverview,hub:true,serviceStartup:{state:'done'}}; renderChecks()`);
assert.match(element('checks').innerHTML, /data-act="services-stop" >停止后台服务/);
assert.match(element('checks').innerHTML, /环境检查/);
assert.match(element('checks').innerHTML, /检查中/);
run(`S.environment={state:'ready',items:[{name:'安装文件',status:'bad',detail:'缺 result_r01.ksv',fix:true},{name:'磁盘',status:'warn',detail:'剩余 5 GB',fix:false}],setup:'[缺] 示例'}; renderChecks()`);
assert.match(element('checks').innerHTML, /1 项需要处理/);
assert.match(element('checks').innerHTML, /data-act="environment-repair">修复/);
assert.match(element('checks').innerHTML, /setup 检查完整输出/);
run(`S.environment={state:'ready',items:[{name:'环境',status:'ok',detail:'正常',fix:false}],setup:''}; renderChecks()`);
assert.match(element('checks').innerHTML, /class="check environmentCheck ok"/);
assert.match(element('checks').innerHTML, />正常</);
run(`S.o.serviceStartup={state:'stopping',text:'正在回传'}; renderChecks()`);
assert.match(element('checks').innerHTML, /data-act="services-stop" disabled>正在停止/);
run(`S.o.hub=false; S.o.serviceStartup={state:'stopped'}; renderChecks()`);
assert.match(element('checks').innerHTML, /data-act="services-start" >启动后台服务/);
assert.doesNotMatch(element('checks').innerHTML, /离线驾驶/, 'offline driving leaves the diagnostics drawer');
assert.match(panelSource, /id="liveTop"[\s\S]*data-act="diagnostics-open"/, 'offline driving sits in the page toolbar before diagnostics');
run(`S.o={...baseOverview,live:false}; renderLiveControl()`);
assert.match(element('liveTop').innerHTML, /class="liveTopControls off"[\s\S]*游戏本体 \/ AI 司机[\s\S]*data-act="launch" data-what="live"[^>]*>启动</, 'the closed service offers one start action and explains what it launches');
assert.doesNotMatch(element('liveTop').innerHTML, /live-stop|live-restart/, 'closed service has nothing to stop or restart');
run(`S.o={...baseOverview,live:true}; renderLiveControl()`);
assert.match(element('liveTop').innerHTML, /class="liveTopControls on"[\s\S]*data-open="live"[^>]*>打开游戏/, 'the running service opens the game from the toolbar');
// The same page opened for AI driving (its 驾驶模式 panel and AI driver list) has a button of its own.
assert.match(element('liveTop').innerHTML, /data-open="live-ai"[^>]*>AI 驾驶/, 'and AI driving beside it');
assert.match(element('liveTop').innerHTML, /data-act="live-restart"[^>]*>重启/, 'the running service can reload the latest AI drivers');
assert.match(element('liveTop').innerHTML, /data-act="live-stop"[^>]*>关闭/, 'the running service can be closed');
assert.match(panelSource, /\.liveTopControls\.on \.liveTopState i \{[^}]*background: var\(--good\)/, 'the running indicator uses the live status colour');
console.log('PASS top service control switches between stop, progress and restart');

// An HTTP 500 is an API error, not proof that the panel window was closed.
context.AbortSignal = AbortSignal;
context.fetch = async () => ({ ok: false, status: 500, json: async () => ({ error: 'FileNotFoundError: missing helper' }) });
await assert.rejects(requestJson('/api/overview?kart=0'), /\/api\/overview\?kart=0: FileNotFoundError: missing helper/);
console.log('PASS API failures retain their endpoint and server error');

run(`S.o={...baseOverview,maps:[{track:'beach_R01',name:'Beach Disabled',kind:'竞速',laps:2,trainable:false,why:'有机关、有特殊路面'},{track:'village_R01',name:'Village',kind:'竞速',laps:3,trainable:true},{track:'mine_C04',name:'矿山 斜坡捷径（道具）',kind:'道具',laps:3,trainable:true,notes:['有会动的路面']},{track:'village_item01',name:'Village Item',kind:'道具',laps:2,trainable:true},{track:'village_R06_rvs',name:'Village 反向',kind:'竞速',laps:3,trainable:true},{track:'beach_R04',name:'Beach Speed',kind:'竞速',laps:1,trainable:true},{track:'xyy_R01',name:'',kind:'竞速',laps:2,trainable:true},{track:'transFormer_I01',name:'',kind:'道具',laps:2,trainable:false,why:'有机关'},{track:'transFormer_R01',name:'',kind:'竞速',laps:3,trainable:false,why:'特殊路面'},{track:'transFormer_R02',name:'',kind:'竞速',laps:1,trainable:false,why:'有机关'},{track:'ice_I08',name:'冰封的制动装置',kind:'道具',laps:1,trainable:false,why:'有机关'},{track:'mine_R05',name:'矿山支配者',kind:'竞速',laps:1,trainable:false,why:'路面数据不完整'},{track:'forest_F01',name:'草原竞技场',kind:'竞速',laps:2,trainable:false,why:'有机关'},{track:'tw_facelift_desert_I01',name:'',kind:'道具',laps:2,trainable:false,why:'有机关'}],karts:[{id:0,name:'test',grade:8},{id:1,name:'爆烈 C1',grade:1},{id:2,name:'棉花糖SR',grade:2},{id:3,name:'棉花糖Z7',grade:3},{id:4,name:'正义 HT+',grade:5},{id:5,name:'疾影 9',grade:6},{id:6,name:'龟龟车',grade:1},{id:7,name:'北京现代悦动PRO',grade:2},{id:8,name:'等离子PXT',grade:1},{id:9,name:'博特 Z7+',grade:3},{id:10,name:'六代概念车',grade:2},{id:11,name:'尖锋 SR-R',grade:2},{id:12,name:'练习用卡丁车 V1',grade:8}]}; setView('history'); renderTaskPickers()`);
assert.equal(document.body.dataset.view, 'history', 'module navigation changes the active view without reloading');
run(`S.o.karts.push({id:13,name:'测试彩条',grade:9,type:2,rarity:5},{id:14,name:'测试无色',grade:9,type:1}); renderKartPicker()`);
run(`S.kart=13; renderTaskPickers()`);
assert.equal(element('taskKartName').style.color, '#0afaf0', 'task cards color the kart name from itemNameLabel metadata');
assert.match(element('taskKartId').innerHTML, /#13<\/span><span class="kartGeneration"[^>]*>迅<\/span><span>竞速</, 'task cards show the id, generation and type');
assert.match(styleSource, /#taskKartId \.kartGeneration \{[^}]*color: var\(--generation-color/, 'task summary generation badges keep their own color');
const kartCards = element('kartPickerList').innerHTML;
assert.match(kartCards, /data-picker-kart="13"[^>]*style="--kart-bar:#59e4d9;--kart-ink:#062522"/, 'kart cards use the itemTitlePanel rarity bar');
assert.match(kartCards, /class="kartPickName">测试彩条</);
assert.match(kartCards, /data-picker-kart="13"[\s\S]*?kartPickCheck/, 'the selected kart card shows a check');
assert.match(kartCards, /data-picker-kart="14"[^>]*style="--kart-bar:#334155;--kart-ink:#e7eef7"/, 'karts without rarity metadata fall back to a neutral bar');
assert.match(kartCards, /data-picker-kart="14"[\s\S]*?class="kartPickId">#14<\/span><span class="kartGeneration"[^>]*>迅<\/span>[\s\S]*?class="kartPickType">道具/, 'kart cards show the id, generation and item type');
assert.equal(new Set(run('Object.values(KART_GENERATION_META).map(meta => meta[1])')).size, 16, 'every kart generation has its own badge color');
assert.equal(run("KART_GENERATION_META['6代 SR'][0]"), 'SR');
assert.equal(run("KART_GENERATION_META['1代 C1'][0]"), 'C1');
run(`S.kart=0; renderTaskPickers()`);
assert.equal(run('S.view'), 'history');
assert.equal(run('S.jobFilter'), 'history', 'history navigation excludes active jobs');
assert.match(panelSource, /<dialog id="mapPickerDialog"[^>]*aria-labelledby="mapPickerTitle"/);
assert.match(panelSource, /<h2 id="mapPickerTitle">选择赛道<\/h2>/);
assert.match(panelSource, /class="small mapPickerClose" data-act="picker-close" aria-label="关闭"/);
assert.match(panelSource, /data-act="map-picker-confirm" class="primary">确认<\/button><button type="button" data-act="picker-close">取消/);
assert.match(element('mapPickerList').innerHTML, /data-picker-track="village_R01"/);
assert.match(element('mapPickerList').innerHTML, /class="mapTile" data-picker-track="village_R01" aria-pressed="true">[\s\S]*class="mapTileSelected"/);
assert.match(element('mapPickerList').innerHTML, /class="mapTileCode">village_R01<\/span><span class="mapTileName">Village</, 'track cards show the raw track id above the display name');
assert.match(element('mapPickerList').innerHTML, /src="\/img\/village_R01"/);
assert.match(element('mapPickerList').innerHTML, /<img src="\/img\/village_R01"[^>]* draggable="false"/, 'track thumbnails cannot be dragged');
assert.match(element('mapPickerList').innerHTML, /竞速 · 3 圈/);
assert.match(element('mapPickerList').innerHTML, /data-picker-track="village_R06_rvs"[^>]*>[\s\S]*class="reverseMark"[\s\S]*\[反\]Village<\/span>/);
assert.doesNotMatch(element('mapPickerList').innerHTML, />Village 反向<\/span>/, 'reverse tracks move 反向 from a suffix to a [反] prefix');
assert.equal(run("trackDisplayName({track:'village_R06_rvs',name:'Village 反向'})"), '[反]Village');
assert.equal(run("trackDisplayName({track:'beach_DIY01',name:''})"), 'beach_DIY01', 'tracks without a name fall back to their id');
assert.doesNotMatch(panelSource, /id="maps"|id="filters"|data-only=/, 'the retired map sidebar is gone');
assert.doesNotMatch(panelSource, /function renderMaps/, 'the picker is the only track list');
run(`S.track='village_R06_rvs'; renderTaskPickers()`);
assert.equal(element('taskMapName').textContent, '[反]Village', 'the task picker also uses the [反] prefix');
assert.equal(element('taskMapPreview').className, 'taskSelectionPreview');
assert.match(element('taskMapPreview').innerHTML, /src="\/img\/village_R06_rvs"/, 'the selected map preview uses its real thumbnail');
assert.match(element('taskMapPreview').innerHTML, /class="previewReverse">反</, 'reverse map previews keep the reverse marker');
assert.match(element('taskMapPreview').innerHTML, /draggable="false"/, 'the selected map preview cannot be dragged');
assert.match(element('taskKartPreview').innerHTML, /src="\/kart-img\/0\.webp"/, 'the kart card shows the native vehicle render');
assert.match(element('taskKartPreview').innerHTML, /<svg class="kartGlyph" hidden/, 'the kart glyph stays as the image fallback');
assert.match(element('taskKartPreview').innerHTML, /draggable="false"/, 'the kart render cannot be dragged');
assert.doesNotMatch(element('taskKartPreview').innerHTML, /previewBadge/, 'the kart preview leaves the whole render visible instead of covering it with a badge');
run(`S.track='village_R01'; renderTaskPickers()`);
assert.match(element('taskMapPreview').innerHTML, /src="\/img\/village_R01"/, 'changing the map updates the selected preview');
assert.doesNotMatch(element('taskMapPreview').innerHTML, /previewBadge/, 'the map thumbnail stays unobstructed; type and laps move to the caption');
assert.match(element('taskMapTrack').textContent, /village_R01 · 竞速 · 3 圈/, 'the map caption keeps the id, type and lap count');
run(`S.track='missing'; renderTaskPickers()`);
assert.match(element('taskMapPreview').className, /taskSelectionPreview empty/, 'missing map selections use the placeholder state');
assert.match(element('taskMapPreview').innerHTML, /尚未选择/, 'the map placeholder explains that nothing is selected');
run(`S.track='village_R01'; renderTaskPickers()`);
assert.match(panelSource, /\.mapTile \.reverseMark \{[^}]*width: 48px; height: 48px/, 'picker reverse marks are twice the normal size');
assert.match(element('mapPickerList').innerHTML, /class="mapTile unavailable" data-picker-track="beach_R01"[^>]* aria-disabled="true" tabindex="-1" title="不能训练：有机关、有特殊路面"/);
assert.doesNotMatch(element('mapPickerList').innerHTML, /data-picker-track="beach_R01"[^>]* disabled/, 'unavailable cards avoid the native disabled state');
assert.match(element('mapPickerList').innerHTML, /data-picker-track="beach_R01"[\s\S]*class="mapTileImage"[\s\S]*class="mapTileReasons"[\s\S]*class="mapTileReason">有机关<\/span><span class="mapTileReason">有特殊路面<\/span>[\s\S]*<span class="mapTileName">/, 'reason tags overlay the thumbnail');
assert.doesNotMatch(element('mapPickerList').innerHTML, /mapTileUnavailable|>不可训练</, 'unavailable cards show reason tags instead of a generic label');
assert.match(element('mapPickerList').innerHTML, /data-picker-track="mine_C04"[^>]*title="新放行（实验）：有会动的路面"/, 'newly admitted tracks keep the former blocker as a hint');
assert.match(element('mapPickerList').innerHTML, /data-picker-track="mine_C04"[\s\S]*class="mapTileReason admitted">有会动的路面/, 'the admitted tag overlays the thumbnail in its own style');
assert.doesNotMatch(element('mapPickerList').innerHTML, /data-picker-track="mine_C04"[^>]* aria-disabled/, 'admitted tracks stay selectable');
assert.match(panelSource, /\.mapTileReason\.admitted \{[^}]*#ffe6a8/, 'admitted tags use the amber style');
assert.ok(element('mapPickerList').innerHTML.indexOf('village_R01') < element('mapPickerList').innerHTML.indexOf('village_R06_rvs'), 'normal runnable tracks appear before reverse runnable tracks');
assert.ok(element('mapPickerList').innerHTML.indexOf('beach_R04') < element('mapPickerList').innerHTML.indexOf('village_R06_rvs'), 'all normal runnable tracks precede reverse tracks');
assert.ok(element('mapPickerList').innerHTML.indexOf('village_R06_rvs') < element('mapPickerList').innerHTML.indexOf('beach_R01'), 'runnable tracks appear before disabled tracks');
assert.match(element('mapPickerCategories').innerHTML, /全部赛道/);
assert.match(element('mapPickerCategories').innerHTML, /data-map-category="城镇"/);
assert.match(element('mapPickerCategories').innerHTML, /data-map-category="滨海大道"/);
assert.match(element('mapPickerCategories').innerHTML, /data-map-category="喜羊羊"/);
assert.doesNotMatch(element('mapPickerCategories').innerHTML, /data-map-category="xyy"/, 'xyy tracks use their known Chinese category');
assert.match(element('mapPickerCategories').innerHTML, /data-map-category="变形金刚"/);
assert.doesNotMatch(element('mapPickerCategories').innerHTML, /data-map-category="transFormer_I01"/, 'transFormer tracks use their known Chinese category');
assert.match(element('mapPickerCategories').innerHTML, /data-map-category="冰河"/);
assert.match(element('mapPickerCategories').innerHTML, /data-map-category="矿山"/);
assert.match(element('mapPickerCategories').innerHTML, /data-map-category="森林"/);
assert.match(element('mapPickerCategories').innerHTML, /data-map-category="沙漠"/);
assert.doesNotMatch(element('mapPickerCategories').innerHTML, /data-map-category="冰封的制动装置"/, 'special ice names use the ice theme');
assert.doesNotMatch(element('mapPickerCategories').innerHTML, /data-map-category="矿山支配者"/, 'special mine names use the mine theme');
assert.equal(run("mapCategory({track:'ice_I08',name:'冰封的制动装置'})"), '冰河');
assert.equal(run("mapCategory({track:'mine_R05',name:'矿山支配者'})"), '矿山');
assert.equal(run("mapCategory({track:'tw_facelift_desert_I01',name:''})"), '沙漠', 'imported facelift tracks use their real theme segment');
assert.match(element('mapPickerList').innerHTML, /data-picker-track="xyy_R01"[\s\S]*>喜羊羊 狼堡<\/span>/, 'xyy cards use their original Chinese name');
assert.match(element('mapPickerList').innerHTML, /data-picker-track="transFormer_R02"[\s\S]*>变形金刚 赛博坦星球之谜<\/span>/, 'transFormer cards use their original Chinese name');
assert.match(panelSource, /\.mapTileImage \{[^}]*height: var\(--map-image-height, clamp\(112px, 12vw, 168px\)\)/, 'track thumbnails size to the fitted page height');
run('window.fittedMapMetrics = pickerPageMetrics("map", { clientWidth: 1000, clientHeight: 521 }, 376)');
assert.equal(run('window.fittedMapMetrics.perPage'), 12, 'a typical panel height fits three rows of four track cards');
assert.equal(run('window.fittedMapMetrics.imageHeight'), 116, 'track thumbnails shrink to fill the page instead of leaving an empty band');
run('window.fittedKartMetrics = pickerPageMetrics("kart", { clientWidth: 900, clientHeight: 521 }, 1544)');
assert.equal(run('window.fittedKartMetrics.perPage'), 15, 'the kart picker fits three rows of five kart cards');
assert.equal(run('window.fittedKartMetrics.imageHeight'), 106, 'kart renders grow to fill the page instead of leaving an empty band');
assert.match(panelSource, /\.mapTileImage img \{[^}]*object-fit: cover/, 'track thumbnails are not horizontally squashed');
assert.match(panelSource, /\.mapTileCaption \{[^}]*text-align: center/, 'raw ids and names share a compact caption');
assert.match(panelSource, /\.mapTileImage img \{[^}]*user-drag: none;[^}]*webkit-user-drag: none/, 'track thumbnails disable native dragging');
assert.match(panelSource, /\.taskContextCard \.taskSelectionPreview \{[^}]*width: 100%; height: 116px/, 'task context cards give the artwork most of the card height');
assert.match(panelSource, /\.taskSelectionPreview img \{[\s\S]*?\.taskContextCard \.kartPreview img \{[^}]*object-fit: contain/, 'the kart render uses contain after the shared cover rule so it is never cropped');
assert.match(panelSource, /\.trainColumns \{[^}]*grid-template-columns: minmax\(300px, 460px\) minmax\(0, 1fr\)/, 'worker status sits left, the two training steps stack on the right');
assert.match(panelSource, /\.trainColumns \.steps \{[^}]*grid-template-columns: 1fr/, 'the simple steps stack vertically beside the worker card');
assert.match(element('train').innerHTML, /class="trainColumns"[\s\S]*id="trainMachines"[\s\S]*id="trainStatusNote"[\s\S]*id="trainDestination"[\s\S]*class="steps"/, 'the worker column precedes the stacked steps');
assert.match(panelSource, /\.taskContextText \{[^}]*display: grid;[^}]*padding: 6px 10px 7px/, 'task context captions stay compact below the image instead of covering it');
assert.match(panelSource, /\.taskSelectionPreview img \{[^}]*object-fit: cover;[^}]*user-drag: none;[^}]*webkit-user-drag: none/, 'task selection images are cropped instead of squashed and cannot be dragged');
assert.match(panelSource, /id="taskMapPreview"[^>]*>[\s\S]*尚未选择/, 'the task map preview starts with a placeholder');
assert.match(panelSource, /id="taskKartPreview"[^>]*>[\s\S]*尚未选择/, 'the task kart preview starts with a placeholder');
assert.match(panelSource, /\.mapTile\.unavailable \.mapTileImage img \{[^}]*grayscale\(1\)/, 'unavailable tracks use a gray thumbnail without graying the reason tags');
assert.match(panelSource, /\.mapTileReasons \{[^}]*position: absolute;[^}]*bottom: 5px;[^}]*flex-wrap: wrap/, 'unavailable reasons overlay and wrap on the thumbnail');
assert.match(panelSource, /\.newTaskPage \{[^}]*display: grid;/, 'the inline task page owns its own layout');
assert.match(panelSource, /\.mapPickerGrid \{[^}]*overscroll-behavior: contain/, 'the track grid does not scroll-chain to its parent');
assert.match(panelSource, /\.mapPickerCategories \{[^}]*overscroll-behavior: contain/, 'the category list does not scroll-chain to its parent');
run(`S.mapPickerCategory='城镇'; renderMapPicker()`);
assert.match(element('mapPickerCategories').innerHTML, /data-map-category="城镇" aria-pressed="true"/);
assert.match(element('mapPickerList').innerHTML, /data-picker-track="village_R01"/);
assert.match(element('mapPickerList').innerHTML, /data-picker-track="village_item01"/);
assert.match(element('mapPickerList').innerHTML, /data-picker-track="village_R06_rvs"/);
assert.doesNotMatch(element('mapPickerList').innerHTML, /data-picker-track="beach_R04"/, 'name category hides other track groups');
element('mapPickerList').scrollTop = 420;
handlers.document.click({target:{closest: selector => selector === '[data-map-category]' ? {dataset:{mapCategory:'森林'}} : null}});
assert.equal(run('S.mapPickerCategory'), '森林');
assert.equal(element('mapPickerList').scrollTop, 0, 'switching categories returns the track grid to the top');
run(`S.mapPickerCategory='喜羊羊'; renderMapPicker()`);
assert.match(element('mapPickerList').innerHTML, /data-picker-track="xyy_R01"/);
assert.doesNotMatch(element('mapPickerList').innerHTML, /data-picker-track="village_R01"/, 'the xyy alias category filters xyy tracks');
run(`S.mapPickerCategory='变形金刚'; renderMapPicker()`);
assert.match(element('mapPickerList').innerHTML, /data-picker-track="transFormer_I01"/);
assert.match(element('mapPickerList').innerHTML, /data-picker-track="transFormer_R02"/);
assert.doesNotMatch(element('mapPickerList').innerHTML, /data-picker-track="xyy_R01"/, 'the transFormer alias category filters transFormer tracks');
run(`$("#mapPickerSearch").value='惊破天'; renderMapPicker()`);
assert.match(element('mapPickerList').innerHTML, /data-picker-track="transFormer_R01"/, 'search matches the restored Chinese track name');
assert.doesNotMatch(element('mapPickerList').innerHTML, /data-picker-track="transFormer_R02"/, 'Chinese-name search still narrows the cards');
run(`S.mapPickerCategory='全部赛道'; $("#mapPickerSpeed").checked=false; renderMapPicker()`);
assert.doesNotMatch(element('mapPickerList').innerHTML, /data-picker-track="village_R01"/, 'speed filter hides speed tracks when disabled');
run(`$("#mapPickerSpeed").checked=true; $("#mapPickerItem").checked=false; renderMapPicker()`);
assert.doesNotMatch(element('mapPickerList').innerHTML, /data-picker-track="village_item01"/, 'item filter hides item tracks when disabled');
run(`$("#mapPickerItem").checked=true; $("#mapPickerSearch").value='Village Item'; renderMapPicker()`);
assert.match(element('mapPickerList').innerHTML, /data-picker-track="village_item01"/);
assert.doesNotMatch(element('mapPickerList').innerHTML, /data-picker-track="village_R01"/, 'search narrows cards by track name');
run(`$("#mapPickerSearch").value='village_item01'; renderMapPicker()`);
assert.match(element('mapPickerList').innerHTML, /data-picker-track="village_item01"/, 'search also matches the track id');
run(`$("#mapPickerSearch").value='Beach Disabled'; renderMapPicker()`);
assert.match(element('mapPickerList').innerHTML, /data-picker-track="beach_R01"/, 'search includes disabled tracks');
run(`S.mapPickerDraft='village_R01'`);
handlers.document.click({target:{closest: selector => selector === '[data-picker-track]' ? {dataset:{pickerTrack:'beach_R01'},disabled:false,getAttribute:name => name === 'aria-disabled' ? 'true' : null} : null}});
assert.equal(run('S.mapPickerDraft'), 'village_R01', 'disabled tracks cannot be previewed');
run(`S.mapPickerDraft='beach_R01'; S.track='village_R01'; S.pickerReturn=false; confirmMapPicker()`);
assert.equal(run('S.track'), 'village_R01', 'confirm never applies a disabled track');
run(`S.view='new'; S.pickerReturn=false; S.track='village_R01'; openPicker('#mapPickerDialog')`);
assert.equal(run('S.view'), 'new', 'the inline task page remains active while its picker is open');
assert.doesNotMatch(panelSource, /id="taskDialog"/, 'the old outer task dialog is gone');
run(`$("#mapPickerDialog").close(); S.view='history'; S.pickerReturn=false; S.mapPickerDraft=null`);
run(`$("#mapPickerSearch").value=''; S.view='history'; S.pickerReturn=false; S.track='old_track'; openPicker('#mapPickerDialog')`);
assert.equal(run('S.mapPickerDraft'), 'old_track', 'opening the picker freezes the task track as a draft');
handlers.document.click({target:{closest: selector => selector === '[data-picker-track]' ? {dataset:{pickerTrack:'village_item01'}} : null}});
assert.equal(run('S.track'), 'old_track', 'clicking a card only previews it and must not change the task context');
assert.equal(run('S.mapPickerDraft'), 'village_item01');
assert.match(element('mapPickerList').innerHTML, /data-picker-track="village_item01"[^>]*aria-pressed="true"/);
run('confirmMapPicker()');
assert.equal(run('S.track'), 'village_item01', 'confirm applies the draft track');
assert.equal(run('S.mapPickerDraft'), null, 'confirm clears the draft');
run(`S.view='history'; S.pickerReturn=false; S.track='old_track'; openPicker('#mapPickerDialog')`);
handlers.document.click({target:{closest: selector => selector === '[data-picker-track]' ? {dataset:{pickerTrack:'village_R01'}} : null}});
element('mapPickerDialog').listeners.cancel({preventDefault(){}});
assert.equal(run('S.track'), 'old_track', 'cancel leaves the task track unchanged');
assert.equal(run('S.mapPickerDraft'), null, 'cancel clears the preview');
assert.equal(element('mapPickerDialog').open, false, 'Escape closes the map picker');
context.window.scrollY = 377;
const mapTrigger = { section: 'newTaskPage', focus(options) { this.focusOptions = options; } };
document.activeElement = mapTrigger;
run(`S.view='new'; S.pickerReturn=false; S.taskDraft={track:'village_R01',kart:0}; S.track='village_R01'; openPicker('#mapPickerDialog')`);
assert.equal(run('S.pickerReturnScroll'), 377, 'opening the picker remembers the inline task page scroll position');
context.window.scrollY = 999;
element('mapPickerDialog').listeners.cancel({preventDefault(){}});
assert.equal(context.window.scrollY, 377, 'closing the picker restores the inline task page scroll position');
assert.equal(run('S.pickerReturn'), false, 'returning from the picker ends the picker return state');
assert.equal(mapTrigger.focusOptions?.preventScroll, true, 'returning focus does not scroll the inline task page');
document.activeElement = null;
assert.match(element('kartPickerList').innerHTML, /data-picker-kart="0"/);
assert.match(element('kartPickerList').innerHTML, /class="kartPickButton[^"]*" data-picker-kart="0"[\s\S]*src="\/kart-img\/0\.webp"[\s\S]*draggable="false"/, 'kart picker rows show the native vehicle render');
assert.match(panelSource, /id="kartPickerCategories" aria-label="车型代数分类"/);
assert.match(panelSource, /id="kartPickerSearch"[^>]*placeholder="输入车型名称或编号"/);
const kartCategories = element('kartPickerCategories').innerHTML;
assert.match(kartCategories, /data-kart-category="全部车型" aria-pressed="true"/);
for (const [older, newer] of [["12代 迅", "11代 V1"], ["11代 V1", "10代 X"], ["10代 X", "9代 9"], ["9代 9", "8代半 HT+"], ["8代半 HT+", "8代 HT"], ["8代 HT", "7代半 Z7+"], ["7代半 Z7+", "7代 Z7"], ["7代 Z7", "6代 SR"], ["6代 SR", "SR-R 特殊"], ["SR-R 特殊", "5代 PRO"], ["5代 PRO", "4代 R4"], ["4代 R4", "3代 G3"], ["3代 G3", "2代 E2"], ["2代 E2", "1代 C1"], ["1代 C1", "其他"]])
  assert.ok(kartCategories.indexOf(older) < kartCategories.indexOf(newer), `kart generations run ${older} before ${newer}`);
for (const [name, category] of [["概念车I 迅", "12代 迅"], ["棉花糖 V1", "11代 V1"], ["棉花糖 X", "10代 X"], ["疾影 9", "9代 9"], ["正义 HT+", "8代半 HT+"], ["棉花糖 HT", "8代 HT"], ["博特 Z7+", "7代半 Z7+"], ["棉花糖Z7", "7代 Z7"], ["棉花糖SR", "6代 SR"], ["棉花糖 SR-R", "SR-R 特殊"], ["尖锋 SR-R（台服）", "SR-R 特殊"], ["爆烈 PRO", "5代 PRO"], ["爆烈 R4", "4代 R4"], ["爆烈 G3", "3代 G3"], ["爆烈 E2", "2代 E2"], ["爆烈 C1", "1代 C1"], ["龟龟车", "其他"]])
  assert.equal(run(`kartGeneration({name:${JSON.stringify(name)}})`), category, `${name} belongs to ${category}`);
assert.equal(run("kartGeneration({name:'迅影 Z7'})"), '7代 Z7', 'a kart whose name starts with 迅影 is not generation 迅');
assert.equal(run("kartGeneration({name:'等离子 HT+X'})"), '8代半 HT+', 'HT+ wins before the trailing X token');
assert.equal(run("kartGeneration({name:'pccafe9 (86)'})"), '其他', 'an internal id ending in 9 is not generation 9');
assert.equal(run("kartGeneration({name:'棉花糖SRX-9'})"), '6代 SR', 'SR variants win before their -9 suffix');
for (const [name, grade, category] of [["北京现代悦动PRO", 2, "6代 SR"], ["等离子PXT", 1, "其他"], ["六代概念车", 2, "6代 SR"], ["博特 Z7+", 3, "7代半 Z7+"], ["尖锋 SR-R", 2, "SR-R 特殊"], ["练习用卡丁车 V1", 8, "11代 V1"]])
  assert.equal(run(`kartGeneration({name:${JSON.stringify(name)},grade:${grade}})`), category, `catalog engineGrade ${grade} classifies ${name} as ${category}`);
assert.match(kartCategories, /data-kart-category="SR-R 特殊"[^>]*><i>特<\/i>SR-R 特殊/, 'SR-R has its own short badge');
run(`S.kartPickerCategory='1代 C1'; renderKartPicker()`);
assert.match(element('kartPickerCategories').innerHTML, /data-kart-category="1代 C1" aria-pressed="true"/);
assert.match(element('kartPickerList').innerHTML, /data-picker-kart="1"/);
assert.doesNotMatch(element('kartPickerList').innerHTML, /data-picker-kart="2"/, 'a generation category hides other generations');
assert.equal(element('kartPickerCount').textContent, '1 辆');
element('kartPickerList').scrollTop = 420;
handlers.document.click({target:{closest: selector => selector === '[data-kart-category]' ? {dataset:{kartCategory:'6代 SR'}} : null}});
assert.equal(run('S.kartPickerCategory'), '6代 SR');
assert.equal(element('kartPickerList').scrollTop, 0, 'switching kart generations returns the list to the top');
run(`S.kartPickerCategory='全部车型'; $("#kartPickerSearch").value='棉花糖'; renderKartPicker()`);
assert.match(element('kartPickerList').innerHTML, /data-picker-kart="2"/);
assert.match(element('kartPickerList').innerHTML, /data-picker-kart="3"/);
assert.doesNotMatch(element('kartPickerList').innerHTML, /data-picker-kart="1"/, 'kart search matches Chinese names');
element('kartPickerList').scrollTop = 300;
element('kartPickerSearch').value = 'Z7';
handlers.document.input({target:{id:'kartPickerSearch', value:'Z7'}});
assert.equal(element('kartPickerList').scrollTop, 0, 'typing in kart search returns the list to the top');
assert.match(element('kartPickerList').innerHTML, /data-picker-kart="3"/);
assert.doesNotMatch(element('kartPickerList').innerHTML, /data-picker-kart="2"/);
run(`S.kartPickerCategory='全部车型'; $("#kartPickerSearch").value='5'; renderKartPicker()`);
assert.match(element('kartPickerList').innerHTML, /data-picker-kart="5"/, 'kart search also matches the id');
run(`S.kartPickerCategory='全部车型'; $("#kartPickerSearch").value=''; renderKartPicker()`);

// Both pickers render one page at a time, and one wheel notch moves exactly one page.
element('mapPickerList').clientWidth = 900;
element('mapPickerList').clientHeight = 200;
run(`S.mapPickerCategory='全部赛道'; S.mapPickerPage=0; $("#mapPickerSearch").value=''; $("#mapPickerItem").checked=true; $("#mapPickerSpeed").checked=true; renderMapPicker()`);
assert.match(element('mapPickerList').innerHTML, /class="pickerPages"[\s\S]*class="pickerPageGrid"/, 'the map grid renders through a virtual page spacer');
assert.match(element('mapPickerPage').innerHTML, /第 1 \/ 4 页 · 14 条/, 'the map picker shows its current and total page');
assert.equal((element('mapPickerList').innerHTML.match(/data-picker-track=/g) || []).length, 4, 'only the current map page is rendered');
assert.match(element('mapPickerList').innerHTML, /data-picker-track="village_R01"/);
assert.doesNotMatch(element('mapPickerList').innerHTML, /data-picker-track="village_R06_rvs"/, 'the next map page is not mounted yet');
let wheelDefaultPrevented = false;
element('mapPickerList').listeners.wheel({deltaY: 120, ctrlKey: false, preventDefault() { wheelDefaultPrevented = true; }});
assert.equal(wheelDefaultPrevented, true, 'the map wheel handler owns the gesture so it does not scroll the parent dialog');
assert.equal(run('S.mapPickerPage'), 1);
assert.equal(element('mapPickerList').scrollTop, 200, 'one wheel notch moves the map list by one full page');
assert.match(element('mapPickerList').innerHTML, /data-picker-track="village_R06_rvs"/);
assert.doesNotMatch(element('mapPickerList').innerHTML, /data-picker-track="village_R01"/);
element('mapPickerList').listeners.keydown({key: 'End', preventDefault() {}});
assert.equal(run('S.mapPickerPage'), 3, 'End jumps to the last map page');
element('mapPickerList').scrollTop = 860;
handlers.document.click({target:{closest: selector => selector === '[data-map-category]' ? {dataset:{mapCategory:'城镇'}} : null}});
assert.equal(run('S.mapPickerPage'), 0, 'switching map categories resets virtual pagination');
assert.equal(element('mapPickerList').scrollTop, 0);
assert.match(element('mapPickerPage').innerHTML, /第 1 \/ 1 页/);
run(`S.mapPickerCategory='全部赛道'; S.mapPickerPage=0; $("#mapPickerSearch").value=''; $("#mapPickerItem").checked=true; $("#mapPickerSpeed").checked=true; renderMapPicker()`);
element('mapPickerList').listeners.wheel({deltaY: 120, ctrlKey: false, preventDefault() {}});
assert.equal(run('S.mapPickerPage'), 1);
element('mapPickerSearch').value = 'Beach Disabled';
handlers.document.input({target:{id:'mapPickerSearch', value:'Beach Disabled'}});
assert.equal(run('S.mapPickerPage'), 0, 'typing in map search resets virtual pagination');
assert.equal(element('mapPickerList').scrollTop, 0);
assert.match(element('mapPickerList').innerHTML, /data-picker-track="beach_R01"/);
assert.match(element('mapPickerList').innerHTML, /onload="this.parentElement.classList.add\('loaded'\)"/, 'track thumbnails end their loading state when decoded');
assert.match(element('mapPickerList').innerHTML, /onerror="this.style.display='none';this.parentElement.classList.add\('loaded'\)"/, 'failed track thumbnails also end the loading state');

element('kartPickerList').clientWidth = 900;
element('kartPickerList').clientHeight = 130;
run(`S.kartPickerCategory='全部车型'; S.kartPickerPage=0; $("#kartPickerSearch").value=''; renderKartPicker()`);
assert.match(element('kartPickerPage').innerHTML, /^第 1 \/ 3 页$/, 'the kart picker paginates its 15 test karts');
assert.equal((element('kartPickerList').innerHTML.match(/data-picker-kart=/g) || []).length, 5, 'only the current kart page is rendered');
element('kartPickerList').listeners.wheel({deltaY: 120, ctrlKey: false, preventDefault() {}});
assert.equal(run('S.kartPickerPage'), 1);
assert.equal(element('kartPickerList').scrollTop, 130, 'one wheel notch moves the kart list by one full page');
assert.match(element('kartPickerList').innerHTML, /onload="this.parentElement.classList.add\('loaded'\)"/, 'kart renders end their loading state when decoded');
assert.match(element('kartPickerList').innerHTML, /onerror="this.style.visibility='hidden';this.parentElement.classList.add\('loaded'\)"/, 'failed kart renders also end the loading state');
element('kartPickerList').scrollTop = 260;
element('kartPickerSearch').value = 'Z7';
handlers.document.input({target:{id:'kartPickerSearch', value:'Z7'}});
assert.equal(run('S.kartPickerPage'), 0, 'typing in kart search resets virtual pagination');
assert.equal(element('kartPickerList').scrollTop, 0);
element('mapPickerList').clientWidth = element('mapPickerList').clientHeight = 0;
element('kartPickerList').clientWidth = element('kartPickerList').clientHeight = 0;
assert.match(panelSource, /\.mapTileImage img \{[^}]*position: relative; z-index: 1/, 'track images paint above the loading skeleton');
assert.match(panelSource, /\.mapTileImage > \.mapTileKind, \.mapTileImage > \.mapTileSelected,\s*\.mapTileImage > \.mapTileReasons, \.mapTileImage > \.reverseMark \{ z-index: 2; \}/, 'tile badges, admitted tags and the reverse ring paint above the thumbnail');
assert.match(panelSource, /\.kartPickArt\.loaded::before, \.mapTileImage\.loaded::before \{ display: none/, 'loaded images hide their skeleton');
assert.match(panelSource, /#mapPickerList, #kartPickerList \{[^}]*scroll-snap-type: y mandatory/, 'picker lists snap in whole pages');

// The inline new-task page keeps map and kart as compact image cards, with four disabled setting menus beside them.
const taskSetupMarkup = panelSource.match(/<div class="taskSetupTop">([\s\S]*?)<\/div>\s*<p class="taskDraftNote">/)[1];
const mapCardAt = taskSetupMarkup.indexOf('data-act="task-map-open"');
const kartCardAt = taskSetupMarkup.indexOf('data-act="task-kart-open"');
assert.ok(mapCardAt >= 0 && mapCardAt < kartCardAt, 'the map and kart cards lead the task setup');
assert.ok(taskSetupMarkup.indexOf('id="taskMapPreview"') < taskSetupMarkup.indexOf('id="taskMapName"'), 'map artwork precedes its caption');
assert.ok(taskSetupMarkup.indexOf('id="taskKartPreview"') < taskSetupMarkup.indexOf('id="taskKartName"'), 'kart artwork precedes its caption');
assert.match(taskSetupMarkup, /class="taskConfigGrid"/, 'the settings share one compact menu group');
assert.equal((taskSetupMarkup.match(/<select[^>]*disabled/g) || []).length, 0, 'no setting menu is disabled in the markup');
assert.equal((taskSetupMarkup.match(/aria-label="(?:模式|速度版本|操作频率|物理引擎)"/g) || []).length, 4, 'each setting menu is labelled');
assert.match(taskSetupMarkup, /id="taskModeSelect"[^>]*aria-label="模式"/, 'mode is selectable');
assert.match(taskSetupMarkup, /id="taskSpeedSelect"[^>]*aria-label="速度版本"/, 'speed version is selectable');
assert.match(taskSetupMarkup, /class="taskConfigLabel">速度版本<button[^>]*data-act="speed-help-open"/, 'the speed label carries a help button');
assert.doesNotMatch(taskSetupMarkup, /id="taskModeSelect"[^>]*disabled/, 'mode can be changed');
assert.doesNotMatch(taskSetupMarkup, /id="taskSpeedSelect"[^>]*disabled/, 'speed can be changed');
assert.match(taskSetupMarkup, /id="taskFreqSelect"[^>]*aria-label="操作频率"/, 'frequency is a live setting');
assert.doesNotMatch(taskSetupMarkup, /id="taskFreqSelect"[^>]*disabled/, 'frequency can be changed');
assert.doesNotMatch(taskSetupMarkup, /taskFreqMeta|taskConfigMeta/, 'frequency has no extra row that changes the config-card height');
assert.match(taskSetupMarkup, /id="taskEngineSelect"[^>]*aria-label="物理引擎"[^>]*><option value="js">JS（原版）<\/option><option id="taskEngineNative" value="native">C\+\+ 原生（更快）</, 'the fourth menu chooses the physics engine: JS or the native one');
assert.match(panelSource, /newTaskPage[\s\S]*选好地图和车型后，直接在这里开始训练/, 'the inline page introduces the task form');
assert.match(panelSource, /模式、速度和操作频率都已参与派单与成绩隔离/, 'the note says race settings and frequency affect dispatch');
assert.match(panelSource, /\.taskSetupTop \{[^}]*grid-template-columns: minmax\(0, 560px\) minmax\(330px, 1fr\)/, 'map/kart cards and locked settings share the top row');
assert.match(panelSource, /\.taskConfigItem select \{[^}]*cursor: not-allowed/, 'disabled setting menus stay visibly non-interactive');
assert.match(panelSource, /\.taskConfigItem select:not\(:disabled\) \{[^}]*cursor: pointer/, 'frequency uses the normal select cursor');
assert.match(panelSource, /\.taskConfigItem select:disabled \{[^}]*opacity: 1/, 'dark select styling survives the disabled state');
assert.deepEqual(JSON.parse(run('JSON.stringify(TASK_DEFAULTS)')), { mode: '个人', speedVersion: '国服', speedTier: '标准', freq: '31.25' });
assert.deepEqual(JSON.parse(run('JSON.stringify(TASK_FREQUENCIES.map(row => [row.value, row.repeat]))')),
  [['62.5', 1], ['31.25', 2], ['20.8333', 3], ['15.625', 4], ['7.8125', 8], ['3.90625', 16], ['1.953125', 32], ['0.9765625', 64]],
  'frequency presets map to repeat values through the 0.9765625 Hz minimum');
assert.match(documentSource, /data-view="dimensions"[^>]*>当前维度</, 'the panel has a current-dimensions tab');
run("setView('dimensions')");
assert.equal(element("dimensionsPage").hidden, false, 'the current-dimensions tab opens its page');
assert.match(element("dimensionsBody").innerHTML, /当前观测维度/, 'the dimensions page names the current contract');
assert.match(element("dimensionsBody").innerHTML, /车辆状态 · 33 维[\s\S]*前方路线门 · 25 维[\s\S]*边界射线 · 22 维[\s\S]*终点信息 · 2 维/, 'the page groups all four observation ranges');
assert.equal((element("dimensionsBody").innerHTML.match(/class="obsIndex"/g) || []).length, 82, 'all 82 observation dimensions are listed');
assert.match(element("dimensionsBody").innerHTML, /class="obsIndex">81<\/td><td>距终点/, 'the final observation row is present');
run("openSpeedHelp()");
assert.equal(element("speedHelpDialog").open, true, 'the speed help button opens a dialog');
assert.match(documentSource, /id="speedHelpTitle">速度版本快慢对比/, 'the dialog ranks speed versions by top speed');
assert.match(element("speedHelpBody").innerHTML, /排名[\s\S]*版本[\s\S]*档位[\s\S]*相对标准/, 'the dialog shows a sortable speed comparison');
assert.match(element("speedHelpBody").innerHTML, /<td class="num">1<\/td><td>韩服复古<\/td><td>Pro<\/td><td class="num speedRelative">141\.3%/, 'the fastest tier is ranked first');
assert.match(element("speedHelpBody").innerHTML, /<td class="num">19<\/td><td>国服<\/td><td>S0<\/td><td class="num speedRelative">84\.1%/, 'the slowest tier is ranked last');
assert.doesNotMatch(element("speedHelpBody").innerHTML, /SpeedType|forwardAccel|dragFactor|driftEscapeForce|driftMaxGauge/, 'the comparison omits internal physics parameters');
run("closeSpeedHelp()");
assert.equal(element("speedHelpDialog").open, false, 'the speed help dialog closes cleanly');
run("setView('new')");
const taskCardEvent = act => {
  const card = {
    dataset: { act }, disabled: false,
    closest(selector) {
      if (selector === "button, [data-machine], [data-position-id]") return card;
      if (selector === "[data-task-level]" && document.body.dataset.taskLevel) return document.body;
      return null;
    },
  };
  return { target: card, stopPropagation() {} };
};
assert.equal(document.body.dataset.taskLevel, "simple", "the simple mode marker lives on the body for styling");
handlers.document.click(taskCardEvent("task-map-open"));
assert.equal(element("mapPickerDialog").open, true, "clicking the map card opens the map picker even with the body mode marker");
run("closePicker()");
handlers.document.click(taskCardEvent("task-kart-open"));
assert.equal(element("kartPickerDialog").open, true, "clicking the kart card opens the kart picker");
run("closePicker()");

run(`S.taskDraft={track:'village_R01',kart:0,mode:'个人',speedVersion:'国服',speedTier:'S1',freq:'31.25'}; S.track='village_R01'; S.kart=0; renderTaskPickers()`);
assert.equal(element('taskModeSelect').value, '个人', 'the mode menu reflects the draft');
assert.equal(element('taskSpeedSelect').value, '国服:S1', 'the speed menu reflects the human tier choice');
assert.equal(element('taskFreqSelect').value, '31.25');
assert.match(element('taskFreqSelect').title, /默认 · 32ms · repeat=2$/, 'the frequency details move into the select tooltip');
assert.match(element('taskFreqSelect').innerHTML, /31\.25 Hz（默认）/, 'the default frequency keeps its default label');
assert.match(element('taskFreqSelect').innerHTML, /20\.8333 Hz（建议下限）/, 'repeat 3 is marked as the recommended lower bound');
assert.match(element('taskFreqSelect').innerHTML, /15\.625 Hz（不推荐）/, 'slower frequencies are marked as not recommended');
assert.match(element('taskFreqSelect').innerHTML, /0\.9765625 Hz（最低 · 不推荐）/, 'the slowest frequency keeps its lowest label and warning');
assert.equal((element('taskFreqSelect').innerHTML.match(/不推荐/g) || []).length, 5, 'every frequency below the suggested lower bound carries one warning');
run(`S.taskDraft={track:'village_R01',kart:0,mode:'个人',speedVersion:'国服',speedTier:'标准',freq:'20.8333'}; renderTaskPickers()`);
assert.equal(element('taskFreqSelect').value, '20.8333');
assert.match(element('taskFreqSelect').title, /非默认 · 48ms · repeat=3$/, 'repeat 3 details live in the tooltip');
run(`S.taskDraft={track:'village_R01',kart:0,mode:'个人',speedVersion:'国服复古',speedTier:'L1',freq:'15.625'}; renderTaskPickers()`);
assert.equal(element('taskSpeedSelect').value, '国服复古:L1');
assert.equal(element('taskFreqSelect').value, '15.625');
assert.match(element('taskFreqSelect').title, /非默认 · 64ms · repeat=4$/, 'slower frequency details live in the tooltip');
run(`S.taskDraft={track:'village_R01',kart:0,...TASK_DEFAULTS}; renderTaskPickers()`);
assert.equal(element('taskSpeedSelect').value, '国服:标准');
assert.equal(run('S.taskDraft.track'), 'village_R01');
assert.equal(run('S.taskDraft.kart'), 0);
assert.match(panelSource, /\.newTaskPage \{[^}]*display: grid;[^}]*max-width: 1760px/, 'the inline task page owns the first workspace');
assert.match(documentSource, /id="taskLevelSwitch"[\s\S]*data-task-level="novice"[\s\S]*data-task-level="simple"[\s\S]*data-task-level="advanced"/, 'the task page offers novice, simple and advanced levels');
assert.match(documentSource, /<div id="customHome" hidden>/, 'advanced controls start hidden');
assert.match(documentSource, /id="taskStartButton"[^>]*data-act="start"/, 'step one has its own fixed action');
assert.match(documentSource, /id="taskNextButton"[^>]*data-act="next"/, 'step two has its own fixed action');
assert.match(documentSource, /id="taskCustomButton"[^>]*data-act="task-custom"[^>]*hidden/, 'advanced keeps one hidden fixed action');
assert.equal((documentSource.match(/data-act="start"/g) || []).length, 1, 'only the dock starts step one');
assert.equal((documentSource.match(/data-act="next"/g) || []).length, 1, 'only the dock starts step two');
assert.equal((documentSource.match(/data-act="task-custom"/g) || []).length, 1, 'only the dock starts advanced training');
assert.match(panelSource, /body\[data-view="new"\] \.taskPrimaryDock \{[^}]*display: flex/, 'the primary action appears only on the new-task page');
assert.match(panelSource, /\.taskPrimaryDock \{[^}]*position: fixed;[^}]*right: 24px;[^}]*bottom: 24px/, 'the primary action sits in the bottom-right of the viewport');
assert.match(panelSource, /\.taskPrimaryButton \{[^}]*min-height: 56px;[^}]*font-size: 15px/, 'both fixed actions are visually prominent');
assert.match(panelSource, /\.newTaskPage \[hidden\] \{ display: none !important; \}/, 'switching task level hides the inactive form despite layout display rules');

run(`S.o={...S.o, hub:true, machines:[{name:'local-worker',approved:true,online:true,local:true,localWorker:true,address:'127.0.0.1',slots:1,available:1,running:0}]};
  S.d={...baseDetail,jobs:[],replays:[],latestFirst:null,mapBest:80,allJobs:[{best:80}]};
  S.kart=1; setTaskLevel('simple'); renderTaskHint()`);
assert.match(element('hint').innerHTML, /这辆车在这张图还没有成绩/, 'another kart of the same map must not unlock the hint');
assert.doesNotMatch(element('hint').innerHTML, /第一步练完了/, 'another kart\'s score never counts as this kart\'s first step');
run(`S.d={...S.d,jobs:[{name:'own-first',stage:1,model:true,best:118.05}],latestFirst:{name:'own-first',seconds:118.05}}; renderTaskHint()`);
assert.match(element('hint').innerHTML, /第一步练完了，最好 118\.05 秒/, 'the selected kart\'s own first step is reported');
run("S.kart=0; S.d=baseDetail; renderTaskHint()");

run(`S.d={...baseDetail,jobs:[],replays:[],latestFirst:null,mapBest:80,allJobs:[{best:80}]};
  S.machine='local-worker'; S.borrow=null; S.fromFirst=false; setTaskLevel('simple')`);
assert.match(panelSource, /taskLevel: rememberedChoice\("panel\.level", \["novice", "simple", "advanced"\], "novice"\)/, 'a first visit lands on the novice level and the choice is remembered');
assert.match(element('taskLevelNote').textContent, /默认随机种子/, 'simple mode explains that dispatches use a random seed');
assert.equal(element('taskStartButton').disabled, false, 'step one is available for a fresh kart/map');
assert.equal(element('taskStartButton').textContent, '第一步 · 从零开始');
assert.equal(element('taskNextButton').disabled, true, 'another kart\'s score must not enable step two');
assert.equal(element('taskNextButton').textContent, '第二步 · 先练第一步');
assert.equal(element('train').hidden, false);
assert.equal(element('customHome').hidden, true, 'simple mode hides the advanced form');
run(`S.d={...baseDetail,jobs:[{name:'model-job',model:'best.pt',best:91.2}],latestFirst:{name:'model-job',seconds:91.2}}; syncTaskPrimary()`);
assert.equal(element('taskStartButton').disabled, false, 'step one stays available after a model exists');
assert.equal(element('taskNextButton').disabled, false, 'this kart\'s own first step enables step two');
assert.equal(element('taskNextButton').textContent, '第二步 · 接着练');
run(`S.custom.machine='local-worker'; setTaskLevel('advanced')`);
assert.equal(run("S.taskLevel"), 'advanced');
assert.equal(element('train').hidden, true, 'advanced mode hides the simple steps');
assert.equal(element('hint').hidden, true, 'advanced mode hides the simple-mode score hint');
assert.equal(element('hint').innerHTML, '');
assert.equal(element('customHome').hidden, false, 'advanced mode expands the custom form');
assert.equal(element('taskStartButton').hidden, true, 'advanced mode hides step one');
assert.equal(element('taskNextButton').hidden, true, 'advanced mode hides step two');
assert.equal(element('taskCustomButton').hidden, false, 'advanced mode shows its own action');
assert.equal(element('taskCustomButton').disabled, false);
assert.match(element('taskCustomButton').textContent, /开始进阶训练/);
run(`S.custom.machine=null; S.d=baseDetail; setTaskLevel('simple')`);
assert.equal(element('train').hidden, false, 'returning to simple restores its steps');
assert.equal(element('customHome').hidden, true, 'returning to simple collapses the custom form');
assert.match(panelSource, /\.machineHead b \{[^}]*display: flex;[^}]*min-width: 0;/, 'machine titles stay on one line');
assert.match(panelSource, /<b><span class="machineName">\$\{esc\(m\.name\)\}<\/span>/, 'machine names are wrapped so the 已选 chip cannot add a line');
assert.match(panelSource, /\.machinePick \{ position: absolute; top: -9px;/, 'the selected badge floats above the card without changing its height');

// The kart picker now shares the track picker shell and previews before applying.
assert.match(panelSource, /<dialog id="kartPickerDialog" class="pickerDialog mapPickerDialog kartPickerDialog"/, 'the kart picker uses the track picker shell');
assert.match(panelSource, /id="kartPickerTitle">选择训练车型<\/h2><button type="button" class="small mapPickerClose"/, 'the kart picker uses the centered title and close button');
assert.match(panelSource, /data-act="kart-picker-confirm" class="primary">确认<\/button><button type="button" data-act="picker-close">取消/, 'the kart picker has confirm and cancel actions');
run(`S.view='history'; S.pickerReturn=false; S.taskDraft={track:'village_R01',kart:0}; S.track='village_R01'; S.kart=0; openPicker('#kartPickerDialog')`);
assert.equal(run('S.kartPickerDraft'), 0, 'opening the kart picker drafts the current kart');
handlers.document.click({target:{closest: selector => selector === '[data-picker-kart]' ? {dataset:{pickerKart:'1'}} : null}});
assert.equal(run('S.kartPickerDraft'), 1, 'clicking a kart card only changes the preview');
assert.equal(run('S.kart'), 0, 'the task kart does not change before confirm');
run('confirmKartPicker()');
assert.equal(run('S.kart'), 1, 'confirm applies the previewed kart');
assert.equal(run('S.taskDraft.kart'), 1, 'confirm writes the kart into the task draft');
assert.equal(run('S.kartPickerDraft'), null, 'confirm clears the kart preview');
run(`S.view='history'; S.pickerReturn=false; S.taskDraft={track:'village_R01',kart:1}; S.track='village_R01'; S.kart=1; openPicker('#kartPickerDialog')`);
handlers.document.click({target:{closest: selector => selector === '[data-picker-kart]' ? {dataset:{pickerKart:'2'}} : null}});
element('kartPickerDialog').listeners.cancel({preventDefault(){}});
assert.equal(run('S.kart'), 1, 'cancel keeps the original kart');
assert.equal(run('S.kartPickerDraft'), null, 'cancel clears the kart preview');
assert.equal(element('kartPickerDialog').open, false, 'Escape closes the kart picker');

run("setView('current')");
assert.equal(run('S.jobFilter'), 'running', 'current navigation excludes completed jobs');
console.log('PASS module navigation and draft-confirm map/kart picker content');

run(`S.o={...baseOverview, recentWindow:10, jobs:[{
  name:'history-one',map:'village_R01',mapName:'Village',kart:0,kartName:'Test',machine:'worker',
  repeat:32,frequency:'1.953125 Hz',mode:'个人',speed:'国服 · 标准',
  status:'done',statusText:'完成',active:false,best:95.2,seed:42,hours:1,planned:1,started:1700000000,model:true,last:true,
  stage:2,recent:{median:95.8,finished:3,races:4},collisions:{best:1,last:2},
  resources:{best:{end_nitro:2},last:{end_nitro:1}},recentTimes:[96.1,95.5,95.2],
  lastRace:[1,'finished',95.2]
},{
  name:'history-old',map:'world_R06',mapName:'Old Map',kart:1587,kartName:'Old Kart',machine:'worker',
  status:'stopped',statusText:'终止',active:false,best:110,seed:null,hours:0.5,planned:0.5,started:1600000000,
  stage:1,recent:{median:null,finished:0,races:0},collisions:{best:0,last:0},
  resources:{best:null,last:null},recentTimes:[],lastRace:[0,'unfinished',null]
}]}; setView('history'); renderGlobalTasks()`);
assert.match(element('globalTasksBody').innerHTML, /history-one/);
assert.match(element('globalTasksBody').innerHTML, /class="historyTable"/, 'history tasks use the compact table');
assert.doesNotMatch(element('globalTasksBody').innerHTML, /class="runCard"/, 'history no longer renders large task cards');
assert.match(element('globalTasksBody').innerHTML, /historyThumb[^>]*><b[^>]*>地<\/b><img src="\/img\/village_R01"/, 'history rows keep a small track thumbnail');
assert.match(element('globalTasksBody').innerHTML, /<span class="historySub" title="任务名：history-one">history-one<\/span>/, 'history map names keep the task name underneath');
assert.match(element('globalTasksBody').innerHTML, /historyThumb kart[^>]*><b[^>]*>车<\/b><img src="\/kart-img\/0\.webp"/, 'history rows keep a small kart thumbnail');
assert.match(element('globalTasksBody').innerHTML, />1\.953125 Hz · 个人 · 国服 · 标准<\/span>/, 'history kart names keep rhythm, mode and speed underneath');
assert.match(element('globalTasksBody').innerHTML, /historyTime" role="cell">1:35:20<\/div>[\s\S]*?historyTime" role="cell">1:35:20<\/div>/, 'history rows show best and latest finish times');
assert.match(element('globalTasksBody').innerHTML, /<div class="num" role="cell">1 h<\/div>[\s\S]*?<div class="num" role="cell">42<\/div>/, 'history rows keep the duration and seed');
assert.match(element('globalTasksBody').innerHTML, /<div class="historyStatus" role="cell"><span class="state run">完成<\/span><\/div>[\s\S]*?<span class="state warn">终止<\/span>/, 'history rows say 完成 / 终止 in their own status column');
assert.match(element('globalTasksBody').innerHTML, /data-created="1700000000"/, 'history rows carry their creation time');
assert.ok(element('globalTasksBody').innerHTML.indexOf('history-one') < element('globalTasksBody').innerHTML.indexOf('history-old'), 'history rows sort by creation time, newest first');
assert.match(element('globalTasksBody').innerHTML, /class="jobMore historyMore"[\s\S]*data-act="analysis-job"[^>]*>成绩分析<\/button>[\s\S]*data-act="lineage"[\s\S]*data-which="best"[\s\S]*data-which="last"/, 'history actions live inside the row ellipsis menu');
assert.match(element('globalTasksBody').innerHTML, /<div class="historyActionCell" role="cell"><details/, 'the action cell contains only the ellipsis trigger');
assert.doesNotMatch(element('globalTasksBody').innerHTML, /data-act="stop"/, 'completed history tasks cannot be stopped');
assert.match(element('globalTasksBody').innerHTML, /<b>历史任务<\/b>/, 'the history module shows a page title');
assert.match(element('globalTasksBody').innerHTML, /按创建时间从新到旧/, 'the history table explains its sort order');
assert.match(panelSource, /\.historyHeader, \.historyRow \{ display: grid; grid-template-columns: 72px minmax\(0, 1fr\) 72px minmax\(0, 1fr\) minmax\(64px, \.7fr\) repeat\(5, minmax\(0, 1fr\)\) 48px/, 'history data columns share the available width evenly');
assert.match(panelSource, /\.historyRow \{ min-height: 51px;/, 'history rows are one and a half times as tall as before');
assert.match(panelSource, /\.historyThumb \{[^}]*width: 64px;[^}]*height: 100%/, 'history thumbnails fill the row height');
assert.match(panelSource, /\.historyNameCell \{ min-width: 0; padding: 0 8px 0 10px; display: flex; flex-direction: column;/, 'history names keep a visible gap from the thumbnail');
assert.match(panelSource, /\.historySub \{[^}]*font-size: 10px/, 'history rows keep the task name and rhythm/mode/speed subline compact');
assert.equal(run('S.view'), 'history', 'global task views do not require a map/kart draft');
const teamHistory = run(`historyRowHTML({...S.o.jobs[0], repeat:1, frequency:'62.5 Hz',
  mode:'组队', speedVersion:'国服复古', speedTier:'Pro', speed:'组队 · 国服复古 · Pro'})`);
assert.match(teamHistory, />62\.5 Hz · 组队 · 国服复古 · Pro<\/span>/, 'history shows the mode once even when the API speed label includes it');
assert.doesNotMatch(teamHistory, /组队 · 组队/, 'history does not duplicate team mode');
assert.deepEqual(JSON.parse(run(`JSON.stringify(jobRaceSettings({speed:'组队 · 韩服复古 · L1',repeat:4}))`)),
  {mode:'组队',speed:'韩服复古 · L1',frequency:'15.625 Hz'}, 'legacy speed labels and repeat values remain readable');
assert.deepEqual(JSON.parse(run(`JSON.stringify(jobRaceSettings({mode:'个人',speedVersion:'国服',speedTier:'S0',speed:'组队 · 国服复古 · Pro'}))`)),
  {mode:'个人',speed:'国服 · S0',frequency:'31.25 Hz'}, 'structured settings take priority over a stale display label');
const analysisOpen = run("openAnalysis('history-one')");
const analysisRequest = request('/api/job?name=history-one');
assert.equal(element('analysisDialog').open, true, 'score analysis opens as a modal dialog');
assert.match(element('analysisBody').innerHTML, /正在读取最好成绩和最近成绩/);
analysisRequest.resolve(JSON.parse(run(`JSON.stringify({
  name:'history-one',map:'village_R01',mapName:'Village',kart:0,kartName:'Test',status:'done',statusText:'完成',
  active:false,hours:1,planned:1,seed:42,recent:{median:95.8,finished:3,races:4},recentTimes:[96.1,95.5,95.2],
  collisions:{best:1,last:2},resources:{best:{end_nitro:2},last:{end_nitro:1}},
  canReplay:true,replay:null,
  bestRace:[0.8,'finished',95.2],lastRace:[1,'finished',95.2],
  races:[[0.2,'unfinished',0],[0.4,'finished',96.4],[0.6,'finished',96.1],[0.8,'finished',95.5],[1,'finished',95.2]],
  recentRaces:[[0.4,'unfinished',0],[0.6,'finished',96.1],[0.8,'finished',95.5],[1,'finished',95.2]]
})`)));
await analysisOpen;
assert.match(element('analysisBody').innerHTML, /class="raceMini best"[\s\S]*?class="raceMini last"/, 'the dialog shows best and latest scores');
assert.match(element('analysisBody').innerHTML, /<h3>成绩曲线<\/h3>[\s\S]*?<canvas id="analysisCurve"/, 'the dialog draws the whole-run score curve with axes');
assert.match(element('analysisBody').innerHTML, /历史最佳[\s\S]*?近 3 场中位[\s\S]*?近 3 场平均/, 'the curve has a visible legend for best, recent median and average');
assert.match(element('analysisBody').innerHTML, /已练 [\s\S]*?1 次未完赛/, 'the curve states how many attempts did not finish');
assert.match(element('analysisBody').innerHTML, /近 3 场中位[\s\S]*?近 3 场平均/, 'the curve reports the recent median and average reference lines');
assert.equal(run("medianValue([96, 100, 95])"), 96, 'median handles an odd number of finishes');
assert.equal(run("medianValue([96, 100, 95, 97])"), 96.5, 'median averages the two middle finishes');
assert.equal(run("averageValue([96, 100, 95])"), 97, 'average includes every finish');
assert.deepEqual(JSON.parse(run("JSON.stringify(rollingSeries([[0, 'finished', 100], [1, 'finished', 90], [2, 'finished', 80], [3, 'finished', 70]], 2))")),
                 { median: [[0, 100], [1, 95], [2, 85], [3, 75]], average: [[0, 100], [1, 95], [2, 85], [3, 75]] },
                 'the median and average move with the recent race window');
assert.match(element('analysisBody').innerHTML, /class="analysisRaces"/, 'the dialog lists recent races');
assert.match(element('analysisBody').innerHTML, /未完赛/, 'the recent list distinguishes unfinished races');
assert.match(element('analysisBody').innerHTML, /data-act="analysis-replay"[^>]*>生成并观看最好成绩回放<\/button>/, 'a missing replay is generated on demand');
assert.match(element('analysisMeta').textContent, /Village · Test · 完成/);
run("S.analysis.data.replay={id:'cached-replay',name:'history-one-best',stale:false,seconds:95.2,current:95.2}; renderAnalysisDialog()");
assert.match(element('analysisBody').innerHTML, /观看已生成回放/, 'a cached replay is opened directly');
run("S.analysis.data.replay={id:'cached-replay',name:'history-one-best',stale:false,keys:false,seconds:95.2,current:95.2}; renderAnalysisDialog()");
assert.match(element('analysisBody').innerHTML, /补上按键并观看回放/, 'a current replay without a key record is rebuilt rather than reopened');
assert.match(element('analysisBody').innerHTML, /没有按键记录/, 'the rebuild is explained before the click');
assert.equal(run("replayLacksKeys({stale:true,keys:false})"), false, 'an outdated replay stays watchable as history');
assert.equal(run("replayLacksKeys({stale:false})"), false, 'a replay that does not report its keys is opened as before');
run("S.analysis.data.replay={id:'old-replay',name:'history-one-solo',stale:true,seconds:96.1,current:95.2}; renderAnalysisDialog()");
assert.match(element('analysisBody').innerHTML, /观看已生成回放/, 'an older replay stays watchable while training improves');
assert.match(element('analysisBody').innerHTML, /按最新成绩重新生成/, 'an updated best score offers an explicit regeneration');
assert.match(element('analysisBody').innerHTML, /最好成绩已更新/, 'the stale replay explains why it is older');
run("closeAnalysis()");
assert.equal(element('analysisDialog').open, false, 'score analysis closes without changing modules');

const partialOpen = run("openAnalysis('mine-one')");
const partialRequest = request('/api/job?name=mine-one');
partialRequest.resolve(JSON.parse(run(`JSON.stringify({
  name:'mine-one',map:'mine_R01',mapName:'矿山 曲折滑坡',kart:0,kartName:'Test',status:'stopped',statusText:'终止',
  active:false,hours:0.6,planned:1,seed:42,recent:{median:null,finished:0,races:2},recentTimes:[],
  collisions:{best:null,last:null},resources:{best:null,last:null},canReplay:false,replay:null,
  bestRace:null,lastRace:[1.2,'timeout',0],
  recentRaces:[[0.6,'timeout',0],[1.2,'timeout',0]],
  progress:{last:{round:60,outcome:'timeout',progress:480,seconds:null,hours:0.6},
            farthest:{round:40,outcome:'timeout',progress:520,seconds:null,hours:0.4}},
  canLastReplay:true,canFarthestReplay:true,farthestFallback:false,lastReplay:null,farthestReplay:null
})`)));
await partialOpen;
assert.match(element('analysisBody').innerHTML, /data-act="analysis-partial-replay" data-source="last"[^>]*>生成最后一次回放<\/button>/, 'unfinished tasks generate the last replay');
assert.match(element('analysisBody').innerHTML, /data-act="analysis-partial-replay" data-source="farthest"[^>]*>生成最远一次回放<\/button>/, 'unfinished tasks generate the farthest replay');
assert.match(element('analysisBody').innerHTML, /最远一次跑到 520 米/, 'the dialog names the furthest progress');
assert.match(element('analysisBody').innerHTML, /第 40 轮之后已 20 轮没有超过最远进度/, 'the dialog calls out a long plateau after the furthest evaluation');
run("S.analysis.data.lastReplay={id:'last-replay',name:'mine-one-last',stale:false}; S.analysis.data.farthestReplay={id:'far-replay',name:'mine-one-farthest',stale:true}; renderAnalysisDialog()");
assert.match(element('analysisBody').innerHTML, /观看最后一次回放/, 'a cached last replay opens directly');
assert.match(element('analysisBody').innerHTML, /重新生成最远一次/, 'a stale farthest replay offers regeneration');
run("S.analysis.data.lastReplay={id:'old-last',name:'mine-one-last',stale:true}; S.analysis.data.farthestReplay=null; renderAnalysisDialog()");
assert.match(element('analysisBody').innerHTML, /生成最新一次回放/, 'a stale last replay regenerates from the newest evaluation snapshot by default');
assert.doesNotMatch(element('analysisBody').innerHTML, /观看旧回放/, 'a stale last replay no longer opens the old simplified result');
run("closeAnalysis()");

run("S.replays=[{id:'replay-one',name:'village_R01-s1-k1587-solo',participants:1,laps:2,seconds:118.85,track:{name:'Village'},kart:{name:'Test'}}]");
run("openReplay('replay-one')");
assert.equal(element('replayDialogTitle').textContent, 'Village · 完赛 1:58:85', 'the replay dialog title carries the finish time');
assert.match(element('replayDialogMeta').textContent, /1 位车手 · 2 圈/, 'the replay dialog keeps its task details');
assert.match(element('replayFrame').src, /embed=1/, 'the replay dialog opens the simplified player');
run("closeReplay()");

run("S.replays=[{id:'replay-ms',name:'mine_R01-last-ms',participants:1,laps:1,seconds:222.736,durationSeconds:222.736,finished:true,outcome:'finished',raceMs:222736,track:{name:'Village'},kart:{name:'Test'}}]");
run("openReplay('replay-ms')");
assert.equal(element('replayDialogTitle').textContent, 'Village · 完赛 3:42:74', 'a replay finish time in milliseconds is not printed as seconds');
run("closeReplay()");

run("S.replays=[{id:'partial-replay',name:'mine_R01-last',participants:1,laps:1,seconds:300,durationSeconds:300,finished:false,outcome:'timeout',distance:1234.5,raceMs:null,track:{name:'矿山 曲折滑坡'},kart:{name:'Test'}}]");
run("openReplay('partial-replay')");
assert.equal(element('replayDialogTitle').textContent, '矿山 曲折滑坡 · 未完赛 · 录制 5:00:00 · 最远 1235 米', 'an unfinished replay title shows its recording time and progress');
assert.match(element('replayDialogMeta').textContent, /最远 1235 米/, 'an unfinished replay keeps the furthest distance');
run("closeReplay()");
console.log('PASS global task history and score analysis share one compact table and dialog');

run("S.jobStatus={watching:'running'}; S.notes=[]; notifyJobChanges([{name:'watching',status:'failed',active:false,ended:Date.now()/1000,error:'ModuleNotFoundError: race_options'}])");
assert.equal(run("S.notes.length"), 1, 'a task turning failed raises one toast');
assert.equal(run("S.notes[0].ok"), false, 'the failure toast is an error');
assert.match(run("S.notes[0].text"), /报错退出/);
assert.match(run("S.notes[0].text"), /race_options/, 'the failure toast carries the exit reason');
run("notifyJobChanges([{name:'watching',status:'failed',active:false,ended:Date.now()/1000,error:'ModuleNotFoundError: race_options'}])");
assert.equal(run("S.notes.length"), 1, 'the same failure is not announced twice');
run("S.jobStatus={watching:'running'}; S.notes=[]; notifyJobChanges([{name:'watching',status:'stopped',active:false,ended:Date.now()/1000}])");
assert.equal(run("S.notes[0].ok"), true, 'a stopped task is not an error toast');
run("S.jobStatus=null; S.notes=[]; notifyJobChanges([{name:'ancient',status:'failed',active:false,ended:1}])");
assert.equal(run("S.notes.length"), 0, 'opening the page does not replay old failures');
console.log('PASS failed and stopped tasks raise one corner toast with the reason');

run("refresh = window.realRefresh; renderActiveJobs = window.realRenderActiveJobs; setView('current')");
const runningRefresh = run("refresh()");
request("/api/overview").resolve(JSON.parse(run(`JSON.stringify({...baseOverview, maps:[], karts:[],
  activeJobs:[{name:'live-one',map:'village_R01',mapName:'Village',kart:0,kartName:'Test',machine:'worker',best:95.2}]})`)));
await runningRefresh;
assert.match(element('activeJobs').innerHTML, /live-one/, 'running tasks render without an open task dialog');
assert.equal(element('activeJobs').hidden, false, 'the running task page is visible on the current module');
assert.match(element('activeJobs').innerHTML, /<h2>当前任务<\/h2>/, 'the current module shows a page title');
assert.match(element('activeJobs').innerHTML, /class="runSetting mode"><span>模式<\/span><b>个人<\/b>/, 'older tasks show the default solo mode');
assert.match(element('activeJobs').innerHTML, /class="runSetting speed"><span>速度<\/span><b>国服 · 标准<\/b>/, 'older tasks show the default speed');
console.log('PASS running tasks render on the current module without a task dialog');

run(`S.o = {...baseOverview, recentWindow:10, activeJobs:[{
  name:'live-rich', map:'village_R01', mapName:'Village', kart:0, kartName:'Test', machine:'worker',
  mode:'组队',speedVersion:'国服复古',speedTier:'Pro',speed:'组队 · 国服复古 · Pro',repeat:1,frequency:'62.5 Hz',
  statusText:'训练中', active:true, best:95.2, hours:0.5, planned:2, seed:7, started:1700000000, stage:2, evolution:3,
  extras:['学习率 0.0002'], finishMode:{enabled:true,source:'config'},
  pace:{speedup:12,driven:0.4,nextRace:120,updated:Date.now()/1000-8},
  recent:{median:95.8,finished:8,races:10}, collisions:{best:1,last:2},
  recentTimes:[96.1,95.9,95.8,95.6],
  races:[[0.1,'finished',96.4],[0.2,'finished',96.1],[0.3,'finished',95.9],[0.4,'finished',95.8],[0.5,'finished',95.6]],
  resources:{best:{outcome:'finished',end_nitro:3,end_gauge:0.2},last:{outcome:'finished',end_nitro:1}},
  lastRace:[0.5,'finished',95.6], parent:{name:'parent-one',which:'best',best:94.5,hours:2,planned:2}
}], jobs:[]}; renderActiveJobs()`);
assert.match(element('activeJobs').innerHTML, /class="runSetting mode"><span>模式<\/span><b>组队<\/b>/, 'running cards show the actual team mode');
assert.match(element('activeJobs').innerHTML, /class="runSetting speed"><span>速度<\/span><b>国服复古 · Pro<\/b>/, 'running cards show the speed version and tier');
assert.match(element('activeJobs').innerHTML, /<span>频率<\/span><b>62\.5 Hz<\/b>/, 'running cards show the operation frequency beside race settings');
assert.match(element('activeJobs').innerHTML, /计划进度/, 'running cards show the planned-hours progress');
assert.match(element('activeJobs').innerHTML, /成绩曲线[\s\S]*?近 4 场中位[\s\S]*?近 4 场平均/, 'running cards show the dynamic recent median and average legend');
assert.match(element('activeJobs').innerHTML, /12×/, 'running cards show the simulation speed');
assert.match(element('activeJobs').innerHTML, /上一代<\/span><b>「parent-one」/, 'running cards keep the parent task in details');
assert.match(element('activeJobs').innerHTML, /<span>种子<\/span><b>7<\/b>/, 'running cards keep the training seed in details');
assert.match(element('activeJobs').innerHTML, /data-act="lineage"/, 'running cards link straight to the lineage');
assert.match(element('activeJobs').innerHTML, /data-act="evolution-merge"[^>]*>进化赛 3</, 'running cards link to the record-breaking evolution race');
assert.match(element('activeJobs').innerHTML, /class="runPick runMapPick"/, 'running cards show the track tile in the picker style');
assert.match(element('activeJobs').innerHTML, /class="runPlanProgress"[^>]*role="progressbar"/, 'planned progress is a labelled header meter');
assert.doesNotMatch(element('activeJobs').innerHTML, /class="runProgress"/, 'the unlabelled decorative card-edge line is gone');
assert.match(element('activeJobs').innerHTML, /src="\/img\/village_R01"/, 'the track thumbnail reuses the map picker image');
assert.match(element('activeJobs').innerHTML, /src="\/kart-img\/0.webp"/, 'the kart thumbnail reuses the kart picker art');
assert.match(element('activeJobs').innerHTML, /data-countdown="\d+"/, 'the next race is a live countdown');
assert.match(element('activeJobs').innerHTML, /data-task-curve="live-rich"/, 'recent scores render as the full score curve');
assert.match(element('activeJobs').innerHTML, /class="delta (?:faster|slower)"/, 'score differences render as delta chips');
assert.match(element('activeJobs').innerHTML, /title="最近一场相对最佳成绩"/, 'the latest race compares against the task best');
assert.doesNotMatch(element('activeJobs').innerHTML, /最近一场相对上一次完赛/, 'the latest race no longer compares against the previous finish');
assert.match(element('activeJobs').innerHTML, /近 4 场中位比最佳/, 'the chart compares its recent median against the best time');
assert.match(element('activeJobs').innerHTML, /title="近 4 场完赛成绩中位相对历史最佳"/, 'the stability gap explains its sample and baseline');
assert.doesNotMatch(element('activeJobs').innerHTML, /最近一场相对近场中位数/, 'the chart no longer repeats the latest-race comparison');
const sparseTrend = run(`jobCardHTML({...S.o.activeJobs[0], recentTimes:[95.9,95.6],
  recent:{...S.o.activeJobs[0].recent, median:95.75, finished:2}}, false)`);
assert.doesNotMatch(sparseTrend, /中位比最佳/, 'the stability gap waits for at least three finishes');
assert.match(element('activeJobs').innerHTML, /class="raceMini best"[\s\S]*?class="raceMini last"/, 'best and latest races sit next to each other as reusable cards');
assert.equal((element('activeJobs').innerHTML.match(/class="raceMini /g) || []).length, 2, 'the race result card is reused for best and latest');
assert.match(element('activeJobs').innerHTML, /油量/, 'race cards show the finish-line fuel');
assert.match(element('activeJobs').innerHTML, /末500m/, 'race cards show the final 500 metre split');
assert.match(element('activeJobs').innerHTML, /碰撞/, 'race cards show the collision count');
assert.match(element('activeJobs').innerHTML, /class="runMain"/, 'the card body splits into performance and training status regions');
assert.match(element('activeJobs').innerHTML, /class="runPerformance"/, 'race results live in their own performance region');
assert.match(element('activeJobs').innerHTML, /class="runStatusPanel"/, 'the recent-score trend has its own status region');
assert.match(element('activeJobs').innerHTML, /class="runTrendBox"/, 'the trend chart gets a dedicated larger panel');
assert.match(element('activeJobs').innerHTML, /class="runMetric countdownMetric"/, 'the next race is a compact metric, not a separate tall card');
assert.match(element('activeJobs').innerHTML, /<\/section>\s*<\/div>\s*<div class="runMetrics">/, 'the shared runtime metrics span the card below both regions');
assert.match(element('activeJobs').innerHTML, /class="runDetails"/, 'inheritance and parameters move into a details disclosure');
assert.match(element('activeJobs').innerHTML, /<summary>任务详情<\/summary>/, 'the details disclosure is labelled in plain language');
assert.doesNotMatch(element('activeJobs').innerHTML, /data-job-details="live-rich" open/, 'task details start collapsed');
assert.match(element('activeJobs').innerHTML, /学习率 0\.0002/, 'training parameters remain available inside details');
assert.match(element('activeJobs').innerHTML, /终点信息已启用/, 'finish information remains available inside details');
assert.doesNotMatch(element('activeJobs').innerHTML, /本任务最佳|最新完赛|完赛用时/, 'race cards no longer repeat explanatory labels');
assert.doesNotMatch(element('activeJobs').innerHTML, /class="live"/, 'running status is not repeated with an extra dot');
assert.doesNotMatch(element('activeJobs').innerHTML, /raceMetricHead"><svg/, 'race metrics keep labels without one icon per metric');
handlers.document.toggle({ target: { matches: selector => selector === '.runDetails', open: true, dataset: { jobDetails: 'live-rich' } } });
run("renderActiveJobs()");
assert.match(element('activeJobs').innerHTML, /data-job-details="live-rich" open/, 'opening task details survives a poll re-render');
handlers.document.toggle({ target: { matches: selector => selector === '.runDetails', open: false, dataset: { jobDetails: 'live-rich' } } });
run("renderActiveJobs()");
assert.doesNotMatch(element('activeJobs').innerHTML, /data-job-details="live-rich" open/, 'closing task details also survives a poll re-render');
console.log('PASS running task cards carry the training details of the old task table');
assert.match(panelSource, /\.runCards \{ display: flex; flex-direction: column;/, 'running task cards always stack in one column');
assert.match(panelSource, /\.runMain \{ display: grid; grid-template-columns: minmax\(0, 1\.1fr\) minmax\(420px, \.9fr\)/, 'wide windows use the two-region result/status layout');
assert.match(panelSource, /@media \(max-width: 1180px\) \{ \.runMain \{ grid-template-columns: minmax\(0, 1fr\)/, 'narrow windows stack the two regions instead of squeezing them');
assert.match(panelSource, /\.raceMiniTime \{[^}]*font: 700 30px/, 'race result times lead the performance cards');
assert.match(panelSource, /\.raceMiniHead \{ display: grid; grid-template-columns: auto auto minmax\(0, 1fr\)/, 'best and latest use the same aligned result card structure');
assert.match(panelSource, /\.runMetric\.countdownMetric b \{[^}]*font-size: 28px/, 'the countdown stays compact inside the shared metric row');
assert.match(panelSource, /\.runMetrics \{ display: grid; grid-template-columns: repeat\(4, minmax\(0, 1fr\)\)/, 'all four training metrics share one compact row');
assert.match(panelSource, /\.runMetric \{ display: grid; grid-template-columns: max-content minmax\(0, 1fr\)/, 'runtime metric labels and values share one aligned line');
assert.match(panelSource, /\.runItem \.runActions \{ grid-column: 3; grid-row: 2 \/ 4; \}/, 'legacy list action placement stays scoped away from task-card actions');

const tabModules = [...panelSource.matchAll(/role="tab" data-view="([a-z]+)"/g)].map(match => match[1]);
assert.deepEqual(tabModules, ["new", "current", "history", "spectate", "demos", "dimensions"], "the panel exposes new, current, history, spectate, demos and dimensions in order");
assert.doesNotMatch(panelSource, /data-view-surface/, "module visibility follows the active tab instead of per-element flags");
assert.match(panelSource, /\.layout \{ display: block;/, "the page body uses one full-width column");
assert.doesNotMatch(panelSource, /grid-template-columns: (?:290px|246px)/, "the retired map sidebar no longer reserves a grid column");
assert.match(panelSource, /\[hidden\] \{ display: none !important; \}/, "module pages honour the hidden attribute");
assert.match(panelSource, /<dialog id="appearanceDialog" class="appearanceDialog"/, "appearance settings open in a dedicated dialog");
assert.match(panelSource, /data-act="appearance-open"/, "appearance settings have a single toolbar entry");
assert.doesNotMatch(panelSource, /data-view="appearance"/, "appearance is no longer a page module");
assert.match(panelSource, /<dialog id="diagnosticsDialog" class="panelDrawer diagnosticsDrawer"/, "service diagnostics opens in a drawer");
assert.match(panelSource, /id="checks"[\s\S]*data-act="transfer-open"[\s\S]*data-act="diagnostics"[\s\S]*id="updateForm"/, "the diagnostics drawer gathers environment checks, import/export, diagnostics and update settings");
assert.doesNotMatch(panelSource, /data-view="diagnostics"/, "diagnostics is no longer a page module");
assert.equal((panelSource.match(/data-act="task-open"/g) || []).length, 0, "new-task work lives on its own first page instead of an extra entry point");
assert.doesNotMatch(panelSource, /id="computerHelp"/, "the server page offers one add-server entry instead of two");
assert.match(panelSource, /<dialog id="analysisDialog" class="analysisDialog"/, "task scores open in a dialog");
assert.equal((panelSource.match(/data-view="replays"|data-view="servers"|data-view="analysis"/g) || []).length, 0, "old standalone replay, server and analysis pages are gone");
assert.match(panelSource, /id="appearanceBody">/, "appearance fields start expanded inside the dialog");
assert.doesNotMatch(panelSource, /id="appearanceBody" hidden/, "appearance fields no longer hide behind a toggle");
assert.match(panelSource, /class="small taskDialogClose" data-act="analysis-close" aria-label="关闭成绩分析">×/, "the analysis dialog closes with a compact icon button");
assert.match(panelSource, /"analysis-replay": \(\) => startAnalysisReplay\(\)/, "the analysis dialog starts replay generation from its own action");
assert.match(panelSource, /\.analysisReplay \{ display: flex;/, "the replay action keeps a dedicated dark panel instead of collapsing into the score blocks");
assert.match(panelSource, /没有进行中的任务/, "the current module explains its empty state");
assert.doesNotMatch(panelSource, /id="kartContext"|id="kartInput"/, "map and kart are chosen only inside the new-task page");
assert.doesNotMatch(panelSource, /data-act="job-context"/, "running tasks link to analysis instead of switching the page context");
assert.match(panelSource, /\.panelDrawer \{ width: min\(460px, calc\(100vw - 12px\)\)/, "diagnostics uses a bounded side drawer");
assert.match(panelSource, /--btn-line: 20px; --btn-pad-y: 6px; --btn-pad-x: 14px;/, "buttons share one size scale");
assert.match(panelSource, /button\.small \{ padding: var\(--btn-pad-y-sm\) var\(--btn-pad-x-sm\);/, "small buttons share the same scale");
assert.doesNotMatch(panelSource, /\.runItem button \{ padding: 3px 8px|\.jobActions button \{ padding: 3px 9px/, "row actions no longer override the button scale");

run("openAppearance()");
assert.equal(element('appearanceDialog').open, true, 'appearance opens as a modal');
assert.equal(document.body.dataset.view, 'current', 'opening appearance keeps the current module visible');
run("closeAppearance()");
assert.equal(element('appearanceDialog').open, false, 'appearance closes without changing modules');
run("openDiagnostics()");
assert.equal(element('diagnosticsDialog').open, true, 'diagnostics opens as a drawer');
assert.equal(document.body.dataset.view, 'current', 'opening diagnostics keeps the current module visible');
run("closeDiagnostics()");
assert.equal(element('diagnosticsDialog').open, false, 'diagnostics closes without changing modules');
run("setView('new')");
assert.equal(element('newTaskPage').hidden, false, 'new is the first workspace page');
assert.equal(element('activeJobs').hidden, true, 'new hides running tasks');
assert.equal(element('globalTasks').hidden, true, 'new hides history');
run("setView('history')");
assert.equal(element('globalTasks').hidden, false, 'history shows completed tasks');
assert.equal(element('newTaskPage').hidden, true, 'history hides the task form');
run("setView('current')");
assert.equal(element('activeJobs').hidden, false, 'current shows running tasks');
assert.equal(element('globalTasks').hidden, true, 'current hides the full task table');
assert.equal(element('newTaskPage').hidden, true, 'current hides the task form');
console.log('PASS three workflow modules share one layout while diagnostics and appearance open as overlays');

// ---- 新手模式（一键训练）: a first visit sees three numbered steps and one button ----
assert.ok(documentSource.indexOf('<script src="/panel-novice.js"></script>') > 0
  && documentSource.indexOf('<script src="/panel-novice.js"></script>') < documentSource.indexOf('<script src="/panel.js"></script>'),
  'the novice script loads before the page script that calls it');
assert.match(taskSetupMarkup, /id="noviceSide"[^>]*hidden/, 'the duration choice and start button sit beside the map and kart cards');
assert.match(taskSetupMarkup, /class="taskStepTag"[^>]*><i>1<\/i>选赛道[\s\S]*class="taskStepTag"[^>]*><i>2<\/i>选车/, 'the map and kart cards are numbered as steps one and two');
assert.match(documentSource, /id="novicePlans"[^>]*hidden/, 'plan progress has its own block above the cards');
assert.match(documentSource, /<details class="noviceHelp" id="noviceHelp" hidden>[\s\S]*第一次用？一分钟看懂/, 'a short explanation is offered to a first visit');
assert.match(panelSource, /body\[data-view="new"\]\[data-task-level="novice"\] \.taskPrimaryDock \{ display: none; \}/, 'the two-step dock is not shown to a novice');
assert.match(panelSource, /body\[data-task-level="novice"\] \.taskConfigGrid, body\[data-task-level="novice"\] \.taskDraftNote,/, 'race and rhythm menus are not shown to a novice');
assert.equal(run("noviceDuration(0.6)"), "36 分钟");
assert.equal(run("noviceDuration(3)"), "3 小时");
assert.equal(run("noviceDuration(2.5)"), "2.5 小时");
assert.equal(run("noviceFinishTime(0.5, new Date(2026, 0, 1, 10, 0).getTime())"), "10:30", 'the same day shows a clock time');
assert.equal(run("noviceFinishTime(1, new Date(2026, 0, 1, 23, 30).getTime())"), "明天 00:30", 'past midnight says tomorrow');
assert.equal(run("noviceFinishTime(60, new Date(2026, 0, 1, 10, 0).getTime())"), "1 月 3 日 22:00");

const novicePresetRows = "[{id:'quick',label:'体验一下',note:'先看看效果',hours:[0.4,0.6]},{id:'standard',label:'推荐',note:'够用',hours:[1,2],default:true},{id:'long',label:'冲成绩',note:'挂机',hours:[2,6]}]";
const noviceMachine = "{name:'local-worker',approved:true,online:true,local:true,localWorker:true,address:'127.0.0.1',slots:4,available:4,running:0}";
run(`S.view='new'; document.body.dataset.view='new'; S.track='village_R01'; S.kart=0; S.novicePreset=null; S.listsRefreshing=false;
  S.taskDraft={track:'village_R01',kart:0,...TASK_DEFAULTS};
  S.d={...baseDetail,jobs:[],replays:[]};
  S.o={...baseOverview,hub:true,serviceStartup:{state:'done'},machines:[${noviceMachine}],
    autopilot:{watching:true,plans:[],presets:${novicePresetRows}}};
  setTaskLevel('novice')`);
assert.equal(document.body.dataset.taskLevel, 'novice');
assert.equal(run("S.taskLevel"), 'novice');
assert.equal(element('train').hidden, true, 'novice hides the two manual steps');
assert.equal(element('hint').hidden, true);
assert.equal(element('customHome').hidden, true, 'novice hides the advanced form');
for (const id of ['taskStartButton', 'taskNextButton', 'taskCustomButton']) assert.equal(element(id).hidden, true, `${id} is not offered to a novice`);
for (const id of ['noviceSide', 'novicePlans', 'noviceHelp']) assert.equal(element(id).hidden, false, `${id} shows in novice mode`);
assert.match(element('taskLevelNote').textContent, /两段训练自动连着练完/);
assert.match(element('newTaskLead').textContent, /选赛道 → 选车 → 点“开始训练”/);
let noviceSide = element('noviceSide').innerHTML;
assert.match(noviceSide, /<i>3<\/i><div><b>想练多久？/, 'the duration is step three');
assert.match(noviceSide, /aria-checked="true" data-novice-preset="standard"/, 'the tuned recipe is preselected');
assert.match(noviceSide, /体验一下<\/b><strong>约 1 小时[\s\S]*推荐<\/b><strong>约 3 小时[\s\S]*冲成绩<\/b><strong>约 8 小时/, 'each choice shows the whole time of both steps');
assert.match(noviceSide, /data-act="novice-start" >开始训练 · 约 3 小时</, 'one enabled button starts both steps');
assert.match(noviceSide, /先“打基础”约 1 小时[\s\S]*再“提成绩”约 2 小时/, 'the two steps are explained in plain words');
assert.match(noviceSide, /noviceReady ok/, 'a ready computer says so');
assert.equal(element('novicePlans').innerHTML, '', 'no plan, no progress card');

// 学习链: a panel that sends its chain has the page name the later stages instead of one "提成绩".
const noviceChain = "[{key:'base',label:'打基础',goal:'学会跑完'},{key:'pace',label:'提速补弱',goal:'把老出事的弯练熟'},{key:'polish',label:'冲成绩',goal:'把动作收细'}]";
run(`S.o={...S.o,autopilot:{...S.o.autopilot,chain:${noviceChain}}}; renderNovice()`);
noviceSide = element('noviceSide').innerHTML;
assert.match(noviceSide, /按学习链连着练：先“打基础”约 1 小时[\s\S]*再用约 2 小时依次练“提速补弱”（把老出事的弯练熟），再“冲成绩”（把动作收细）/, 'the chain is explained stage by stage');
assert.doesNotMatch(noviceSide, /再“提成绩”约/);
run("S.o={...S.o,autopilot:{...S.o.autopilot,chain:undefined}}; renderNovice()");

run("setNovicePreset('long')");
assert.match(element('noviceSide').innerHTML, /aria-checked="true" data-novice-preset="long"[\s\S]*开始训练 · 约 8 小时/);
run("setNovicePreset('forever')");
assert.equal(run("S.novicePreset"), 'long', 'an unknown choice is ignored');

// One click sends the selected map, kart and duration with the default race and rhythm.
const novicePosts = [];
context.confirm = () => true;
context.fetch = async (path, options) => {
  novicePosts.push([path, JSON.parse(options.body)]);
  return { ok: true, json: async () => ({ ok: true, text: '开始了' }) };
};
const noviceClick = dataset => {
  const button = { dataset, disabled: false, textContent: 'x',
    closest(selector) { return selector === "button, [data-machine], [data-position-id]" ? button : null; } };
  handlers.document.click({ target: button, stopPropagation() {} });
  return button;
};
noviceClick({ act: 'novice-start' });
await flush();
assert.deepEqual(novicePosts.pop(), ['/api/do', { action: 'autopilot-start', track: 'village_R01', kart: 0, preset: 'long',
  repeat: 2, mode: '个人', speedVersion: '国服', speedTier: '标准' }]);
const presetButton = { dataset: { novicePreset: 'quick' },
  closest(selector) { return selector === '[data-novice-preset]' ? presetButton : null; } };
handlers.document.click({ target: presetButton, stopPropagation() {} });
assert.equal(run("S.novicePreset"), 'quick', 'clicking a duration card selects it');

// A kart that already finished this map only continues, and the times shown are step two's.
run(`S.d={...baseDetail,jobs:[{name:'has-model',model:true,best:91.2}],replays:[]}; renderNovice()`);
noviceSide = element('noviceSide').innerHTML;
assert.match(noviceSide, /约 36 分钟[\s\S]*约 2 小时[\s\S]*约 6 小时/);
assert.match(noviceSide, /在现有成绩上再练 · 约 36 分钟/);
assert.match(noviceSide, /已经有成绩了/);
run(`S.d={...baseDetail,jobs:[],replays:[]}; setNovicePreset('standard')`);

// A training of the same map and kart that was started by hand blocks a second one and is pointed at.
run(`S.d={...baseDetail,jobs:[{name:'village_R01-s2',active:true,stage:2,model:true,best:91.2}],replays:[]}; renderNovice()`);
noviceSide = element('noviceSide').innerHTML;
assert.match(noviceSide, /data-act="novice-start" disabled>这张图正在训练中/);
assert.match(noviceSide, /手动开始的训练正在进行（village_R01-s2）[\s\S]*“当前任务”页/);
run(`S.d={...baseDetail,jobs:[],replays:[]}; renderNovice()`);

// Why the button is unavailable is said in plain words, with the fix next to it.
run(`S.o={...S.o,machines:[]}; renderNovice()`);
noviceSide = element('noviceSide').innerHTML;
assert.match(noviceSide, /data-act="novice-start" disabled>/, 'no training program, no start');
assert.match(noviceSide, /noviceReady bad[\s\S]*训练程序没有在运行[\s\S]*data-act="services-start">启动训练程序/);
run(`S.o={...S.o,serviceStartup:{state:'starting'}}; renderNovice()`);
assert.match(element('noviceSide').innerHTML, /noviceReady warn[\s\S]*正在启动/);
run(`S.o={...S.o,serviceStartup:{state:'done'},machines:[{...${noviceMachine},available:0,running:4}]}; renderNovice()`);
assert.match(element('noviceSide').innerHTML, /同时最多练 4 个，现在都占着/);
run(`S.o={...S.o,machines:[${noviceMachine}],autopilot:undefined}; renderNovice()`);
noviceSide = element('noviceSide').innerHTML;
assert.match(noviceSide, /面板程序还是旧版本/, 'a panel program without plans asks for a restart');
assert.match(noviceSide, /data-novice-preset="quick"[\s\S]*data-novice-preset="long"/, 'the choices still render from the built-in list');
assert.match(noviceSide, /data-act="novice-start" disabled>/);
run(`S.o={...S.o,autopilot:{watching:false,plans:[],presets:${novicePresetRows}}}; renderNovice()`);
assert.match(element('noviceSide').innerHTML, /临时面板[\s\S]*不会自动接第二段/, 'a panel that does not follow plans warns before starting one');

// Plan cards: where it stands, when it ends, and what can be done now.
const novicePlan = extra => `{id:'ap-1',track:'village_R01',kart:0,repeat:2,race:['个人','国服','标准'],trackName:'城镇 高速公路',kartName:'练习车',
  preset:'standard',state:'running',phase:'step1',continued:false,extra:0,waiting:false,message:'',job:'village_R01-s1',jobs:['village_R01-s1'],
  bestJob:'village_R01-s1',created:1,updated:1,doneHours:0.1,totalHours:3,best:null,jobStatus:'running',canWatch:false,...${extra}}`;
const showPlan = extra => {
  run(`S.o={...S.o,autopilot:{watching:true,plans:[${novicePlan(extra)}],presets:${novicePresetRows}}}; renderNovice()`);
  return element('novicePlans').innerHTML;
};
let planCard = showPlan("{}");
assert.match(planCard, /class="novicePlan running"[\s\S]*class="state run">训练中<\/span><b>城镇 高速公路 · 练习车/);
assert.match(planCard, /novicePhase on"><i>1<\/i>打基础[\s\S]*novicePhase "><i>2<\/i>提成绩/, 'step one is the current phase');
assert.match(planCard, /已练 6 分钟 \/ 共约 3 小时 · 大约 [^·]+ 练完 · 还没有完整跑完过一场/);
assert.match(planCard, /暂时没有成绩是正常的/, 'the first minutes are explained');
assert.match(planCard, /aria-valuenow="3"/);
assert.match(planCard, /data-act="novice-stop" data-plan="ap-1">停止训练/);
assert.doesNotMatch(planCard, /novice-watch/, 'nothing to watch before a network is saved');
assert.match(element('noviceSide').innerHTML, /data-act="novice-start" disabled>这张图正在训练中/, 'the same map and kart cannot be started twice');
planCard = showPlan("{phase:'step2',doneHours:1.5,best:118.25,canWatch:true,jobs:['a','b'],job:'b',bestJob:'b'}");
assert.match(planCard, /novicePhase done"><i>✓<\/i>打基础[\s\S]*novicePhase on"><i>2<\/i>提成绩/);
assert.match(planCard, /目前最好成绩 <b class="noviceBest">1:58:25<\/b>/);
assert.match(planCard, /data-act="novice-watch" data-job="b"[^>]*>看它现在怎么跑/);
assert.match(planCard, /正在专心压时间/);
// A plan that follows the 学习链 shows every stage and ticks them off one by one.
const chained = "chain:{round:0,labels:['提速补弱','冲成绩'],stages:['pace','polish'],hours:[1,1]}";
planCard = showPlan(`{${chained},best:118.25,canWatch:true}`);
assert.match(planCard, /novicePhase on"><i>1<\/i>打基础<\/span><em><\/em><span class="novicePhase "><i>2<\/i>提速补弱<\/span><em><\/em><span class="novicePhase "><i>3<\/i>冲成绩/);
assert.match(planCard, /会自动进入学习链的下一段“提速补弱”/);
planCard = showPlan(`{${chained.replace('round:0', 'round:1')},phase:'step2',best:101.5,canWatch:true}`);
assert.match(planCard, /novicePhase done"><i>✓<\/i>打基础[\s\S]*novicePhase on"><i>2<\/i>提速补弱[\s\S]*novicePhase "><i>3<\/i>冲成绩/);
planCard = showPlan(`{${chained.replace('round:0', 'round:2')},phase:'step2',best:99.5,canWatch:true}`);
assert.match(planCard, /novicePhase done"><i>✓<\/i>提速补弱[\s\S]*novicePhase on"><i>3<\/i>冲成绩/);
planCard = showPlan(`{${chained.replace('round:0', 'round:1')},phase:'step2',continued:true,doneHours:0.05}`);
assert.match(planCard, /novicePhase on"><i>✓<\/i>已有基础[\s\S]*novicePhase on"><i>2<\/i>提速补弱/, 'a kart with a model starts at the second stage');
planCard = showPlan(`{${chained.replace('round:0', 'round:2')},state:'done',phase:'step2',doneHours:3,best:97.1,canWatch:true}`);
assert.match(planCard, /novicePhase done"><i>✓<\/i>打基础[\s\S]*novicePhase done"><i>✓<\/i>提速补弱[\s\S]*novicePhase done"><i>✓<\/i>冲成绩/);
planCard = showPlan("{message:'它还没学会完整跑完这张图，已自动加练第 1 轮（约 1 小时）。',extra:1}");
assert.match(planCard, /已自动加练第 1 轮/, 'an extra first step is announced');
planCard = showPlan("{continued:true,phase:'step2',doneHours:0.05}");
assert.match(planCard, /novicePhase on"><i>✓<\/i>已有基础[\s\S]*这一轮的成绩还没出来[\s\S]*已有成绩的基础上接着练/, 'a continued plan is not described as a beginner that cannot finish');
assert.doesNotMatch(planCard, /还在学怎么不撞墙|还没有完整跑完过一场/);
planCard = showPlan("{jobStatus:'queued'}");
assert.match(planCard, /正在排队/);
assert.doesNotMatch(planCard, /练完 ·/, 'a queued job has no finish time yet');
planCard = showPlan("{state:'done',phase:'step2',doneHours:3,best:112.1,canWatch:true,bestJob:'b'}");
assert.match(planCard, /class="novicePlan done"[\s\S]*练好了/);
assert.match(planCard, /style="width:100%"/);
assert.match(planCard, /class="primary" data-act="novice-watch" data-job="b"[^>]*>看 AI 跑一圈/, 'watching the result is the main action of a finished plan');
assert.match(planCard, /data-act="novice-again" data-plan="ap-1"[\s\S]*data-act="novice-dismiss" data-plan="ap-1">知道了/);
assert.match(planCard, /驾驶模式选“AI 开”/, 'a finished plan points at the live AI driver');
assert.doesNotMatch(element('noviceSide').innerHTML, /这张图正在训练中/, 'a finished plan frees the start button');
planCard = showPlan("{state:'interrupted',doneHours:0.4,message:'训练中途被打断了。点“继续训练”接着练，已经学到的不会丢。'}");
assert.match(planCard, /class="novicePlan interrupted"[\s\S]*被打断[\s\S]*已经学到的不会丢/);
assert.match(planCard, /class="primary" data-act="novice-resume" data-plan="ap-1">继续训练/);

// Plan buttons post the matching actions; putting a card away is silent.
noviceClick({ act: 'novice-resume', plan: 'ap-1' });
await flush();
assert.deepEqual(novicePosts.pop()[1], { action: 'autopilot-resume', plan: 'ap-1' });
noviceClick({ act: 'novice-stop', plan: 'ap-1' });
await flush();
assert.deepEqual(novicePosts.pop()[1], { action: 'autopilot-stop', plan: 'ap-1' });
const notesBeforeDismiss = run("S.notes.length");
noviceClick({ act: 'novice-dismiss', plan: 'ap-1' });
await flush();
assert.deepEqual(novicePosts.pop()[1], { action: 'autopilot-dismiss', plan: 'ap-1' });
assert.equal(run("S.notes.length"), notesBeforeDismiss, 'dismissing a card raises no toast');
showPlan("{state:'done',phase:'step2',preset:'quick',track:'village_R02',kart:7,repeat:4,race:['组队','国服','S1']}");
noviceClick({ act: 'novice-again', plan: 'ap-1' });
await flush();
assert.deepEqual(novicePosts.pop()[1], { action: 'autopilot-start', track: 'village_R02', kart: 7, preset: 'quick', repeat: 4,
  mode: '组队', speedVersion: '国服', speedTier: 'S1' }, '再练一会儿 repeats the plan it belongs to, not the current selection');

// 看 AI 跑: the best race when there is one, else how far it gets.
run(`window.watched=[]; openAnalysis = async job => { S.analysis = { job, data: window.fakeAnalysis }; };
  startAnalysisReplay = () => window.watched.push('best'); startPartialReplay = source => window.watched.push(source);`);
for (const [data, expected] of [["{canReplay:true,canLastReplay:true}", "best"], ["{replay:{id:'r'}}", "best"],
  ["{canFarthestReplay:true,canLastReplay:true}", "farthest"], ["{canLastReplay:true}", "last"], ["{}", undefined]]) {
  run(`window.watched=[]; window.fakeAnalysis=${data}`);
  await run("noviceWatch('job-a')");
  assert.equal(run("window.watched[0]"), expected, `watching ${data}`);
}

// Entering 新手 puts a hand-picked race and rhythm back to the defaults it trains with.
run(`setTaskLevel('simple'); S.taskDraft={track:'village_R01',kart:0,mode:'组队',speedVersion:'国服',speedTier:'S1',freq:'15.625'}; setTaskLevel('novice')`);
assert.deepEqual(JSON.parse(run('JSON.stringify(S.taskDraft)')),
  { track: 'village_R01', kart: 0, mode: '个人', speedVersion: '国服', speedTier: '标准', freq: '31.25' });
run("setTaskLevel('simple')");
assert.equal(stored["panel.level"], undefined, 'a level set by the page itself is not remembered');
const levelButton = { dataset: { taskLevel: 'novice' }, closest(selector) { return selector === 'button[data-task-level]' ? levelButton : null; } };
handlers.document.click({ target: levelButton, stopPropagation() {} });
assert.equal(stored["panel.level"], 'novice', 'a level the user clicks is remembered for the next visit');
run("setTaskLevel('simple')");
for (const id of ['noviceSide', 'novicePlans', 'noviceHelp']) assert.equal(element(id).hidden, true, `${id} hides outside novice mode`);
assert.equal(element('train').hidden, false, 'leaving novice restores the two manual steps');
console.log('PASS novice mode offers one button for both steps and reports plans in plain words');

// ---- AI 教练 and 下一轮训练 (panel-coach.js) ----
assert.ok(documentSource.indexOf('<script src="/panel-novice.js"></script>') < documentSource.indexOf('<script src="/panel-coach.js"></script>')
  && documentSource.indexOf('<script src="/panel-coach.js"></script>') < documentSource.indexOf('<script src="/panel.js"></script>'),
  'the coach script loads after the novice script and before the page script that calls it');
assert.match(documentSource, /class="pageTool coachTool" id="coachTool" data-act="coach-open"/, 'the coach has its own entry in the top bar');
assert.match(documentSource, /<dialog id="continueDialog"[\s\S]*id="continueFrom"[\s\S]*id="continueMode"[\s\S]*id="continueCoach"[^>]*hidden[\s\S]*id="continueHours"[\s\S]*id="continueConfirm" data-act="continue-confirm"/,
  'the next-round dialog asks for the model, the settings and the length, in that order');
assert.match(documentSource, /<dialog id="coachDialog"[\s\S]*id="coachBody"/);
context.clearTimeout = () => {};
context.localStorage.getItem = key => key in stored ? stored[key] : key === "panel.level" ? "simple" : null;
run("refresh = async () => {}");
context.pageGet = requestJson;  // the checks above queue every read by hand; these let reads reach the fetch below
run("get = pageGet");
const coachCalls = [];
let coachReplies = {};
context.fetch = async (path, options = {}) => {
  const body = options.body ? JSON.parse(options.body) : null;
  coachCalls.push([path, body]);
  const key = Object.keys(coachReplies).find(prefix => path.startsWith(prefix));
  const reply = key ? coachReplies[key] : { ok: true, text: '好了' };
  return { ok: true, status: 200, json: async () => (typeof reply === 'function' ? reply(body) : reply) };
};
const coachOff = "{configured:false,label:'DeepSeek',model:'deepseek-v4-pro'}";
const coachOn = "{configured:true,label:'DeepSeek',model:'deepseek-v4-pro'}";
const finishedJob = "{name:'village_R01-s2',map:'village_R01',mapName:'城镇 高速公路',kart:0,kartName:'练习车',speed:'个人 · 国服 · 标准',machine:'local-worker',active:false,model:true,last:true,best:103.01,planned:2,lastRace:[1.02,'finished',103.25]}";

// The novice page offers the coach, and one click starts a plan it leads.
run(`S.o={...S.o,machines:[${noviceMachine}],serviceStartup:{state:'done'},autopilot:{watching:true,plans:[],presets:${novicePresetRows}},coach:undefined,jobs:[${finishedJob}]};
  S.d={...baseDetail,jobs:[],replays:[]}; setTaskLevel('novice'); setNovicePreset('standard')`);
assert.doesNotMatch(element('noviceSide').innerHTML, /noviceCoach/, 'a panel program without a coach offers none');
run(`S.o={...S.o,coach:${coachOff}}; renderNovice()`);
assert.match(element('noviceSide').innerHTML, /class="noviceCoach" data-act="coach-open"[\s\S]*接入 AI 教练（可选）/, 'without a key the coach is an invitation to set it up');
assert.equal(element('coachTool').textContent, 'AI 教练');
run(`S.o={...S.o,coach:${coachOn}}; renderOverview()`);
assert.equal(element('coachTool').textContent, 'AI 教练 · DeepSeek', 'the top bar says which coach is connected');
assert.match(element('noviceSide').innerHTML, /role="switch" aria-checked="false" data-act="novice-coach-toggle"[\s\S]*AI 教练带练[\s\S]*<em>关<\/em>/, 'with a key it is a switch, off until asked for');
noviceClick({ act: 'novice-start' });
await flush();
assert.equal(coachCalls.pop()[1].coach, undefined, 'a plan is not coach-led unless the switch is on');
noviceClick({ act: 'novice-coach-toggle' });
assert.equal(stored['panel.noviceCoach'], '1', 'the choice is remembered');
assert.match(element('noviceSide').innerHTML, /class="noviceCoach on" role="switch" aria-checked="true"[\s\S]*已开启[\s\S]*总时长不变[\s\S]*<em>开<\/em>/);
noviceClick({ act: 'novice-start' });
await flush();
assert.deepEqual(coachCalls.pop(), ['/api/do', { action: 'autopilot-start', track: 'village_R01', kart: 0, preset: 'standard',
  repeat: 2, mode: '个人', speedVersion: '国服', speedTier: '标准', coach: true }]);
run(`S.o={...S.o,coach:${coachOff}}`);
assert.equal(run("noviceCoachOn()"), false, 'a remembered switch means nothing once the key is gone');

// Plan cards say when the coach leads, and a plan that left a model leads on to the next round.
run(`S.o={...S.o,coach:${coachOn}}`);
planCard = showPlan("{phase:'step2',doneHours:2,best:103.0,canWatch:true,jobs:['a','b'],job:'b',bestJob:'b',jobStatus:'done',coach:{round:1,rounds:2,notes:[],thinking:true},message:'这一轮练完了，AI 教练正在看成绩、安排下一轮，通常一分钟内就好。'}");
assert.match(planCard, /class="novicePlanCoach"><i>AI<\/i>教练带练 · 教练正在分析成绩/);
assert.match(planCard, /AI 教练正在看成绩/);
assert.doesNotMatch(planCard, /continue-open/, 'a running plan is not built upon');
planCard = showPlan("{phase:'step2',doneHours:2.1,best:102.4,canWatch:true,jobs:['a','b','c'],job:'c',bestJob:'c',jobStatus:'running',coach:{round:2,rounds:2,notes:[{round:2,headline:'收一收探索',changes:['探索力度 0.01 → 0.005']}],thinking:false}}");
assert.match(planCard, /教练带练 · 第 2 \/ 2 轮 · 已调整 1 次设置/);
planCard = showPlan("{state:'done',phase:'step2',doneHours:3,best:102.4,canWatch:true,bestJob:'village_R01-s2'}");
assert.match(planCard, /data-act="continue-open" data-job="village_R01-s2" data-mode="coach"[^>]*>下一轮训练…/, 'with a coach connected the next round opens on its advice');
assert.match(planCard, /点“下一轮训练…”，选这次的最好成绩当起点/);
run(`S.o={...S.o,coach:${coachOff}}`);
assert.match(showPlan("{state:'stopped',phase:'step2',doneHours:1,best:102.4,canWatch:true,bestJob:'village_R01-s2',message:'已停止。'}"),
  /data-act="continue-open" data-job="village_R01-s2" data-mode="same"/, 'a stopped plan with a model can be built upon too');
assert.doesNotMatch(showPlan("{state:'failed',phase:'step1',canWatch:false,message:'没练成'}"), /continue-open/, 'no model, no next round');

// 下一轮训练: this training's best or last model, its own settings, a length.
coachCalls.length = 0;
noviceClick({ act: 'continue-open', job: 'village_R01-s2' });
await flush();
assert.equal(element('continueDialog').open, true);
assert.equal(element('continueTitle').textContent, '下一轮训练 · village_R01-s2');
assert.match(element('continueMeta').textContent, /城镇 高速公路 · 练习车 · 个人 · 国服 · 标准 · 这次最好 1:43:01/);
assert.match(element('continueFrom').innerHTML, /class="nextChoice on" role="radio" aria-checked="true" data-next-from="best" ><b>这次的最好成绩 · 1:43:01<\/b>/, 'the best race is the default start');
assert.match(element('continueFrom').innerHTML, /data-next-from="last" ><b>这次最后的状态<\/b><small>训练结束那一刻的模型，最后一场 1:43:25/);
assert.match(element('continueMode').innerHTML, /class="nextChoice on"[^>]*data-next-mode="same"[\s\S]*data-next-mode="coach"[\s\S]*要先填 API Key/);
assert.equal(element('continueCoach').hidden, true);
assert.equal(element('continueHours').value, 2, 'the length starts at what the training was planned for');
assert.equal(element('continueConfirm').textContent, '开始这一轮');
assert.equal(element('continueConfirm').disabled, false);
assert.equal(coachCalls.length, 0, 'without a key nothing is asked of the panel');
noviceClick({ nextFrom: 'last' });
assert.match(element('continueFrom').innerHTML, /class="nextChoice on"[^>]*data-next-from="last"/);
element('continueHours').value = '1.5';
noviceClick({ act: 'continue-confirm' });
await flush();
assert.deepEqual(coachCalls.pop(), ['/api/do', { action: 'continue-job', job: 'village_R01-s2', hours: 1.5, machine: 'local-worker', from: 'last' }]);
assert.equal(element('continueDialog').open, false);
assert.equal(run("S.next"), null);

// Choosing the coach without a key leads to its settings instead of a dead end.
noviceClick({ act: 'continue-open', job: 'village_R01-s2', mode: 'coach' });
await flush();
assert.equal(element('continueCoach').hidden, false);
assert.match(element('continueCoach').innerHTML, /还没有接入 AI 教练[\s\S]*data-act="coach-open">设置 AI 教练/);
assert.equal(element('continueConfirm').disabled, true);
assert.equal(element('continueConfirm').textContent, '先让教练分析');
noviceClick({ nextMode: 'same' });
assert.equal(element('continueConfirm').disabled, false, 'the training can still be continued without the coach');
noviceClick({ act: 'continue-close' });

// With a key: ask, wait, read the advice, start from it.
run(`S.o={...S.o,coach:${coachOn}}`);
coachReplies = { '/api/coach-advice': { state: 'none', error: '' } };
coachCalls.length = 0;
noviceClick({ act: 'continue-open', job: 'village_R01-s2', mode: 'coach' });
await flush();
assert.deepEqual(coachCalls.map(call => call[0]), ['/api/coach-advice?job=village_R01-s2'], 'an advice given earlier is looked up, which costs nothing');
assert.match(element('continueCoach').innerHTML, /DeepSeek（deepseek-v4-pro）会读这次训练[\s\S]*data-act="coach-ask">让教练分析这次训练/);
assert.equal(element('continueConfirm').disabled, true);
coachReplies = { '/api/coach-advice': { state: 'running', error: '' }, '/api/do': { ok: true, state: 'running', text: '已经交给教练' } };
noviceClick({ act: 'coach-ask' });
assert.match(element('continueCoach').innerHTML, /class="coachThinking" role="status"><i><\/i>教练正在看这次训练的成绩/);
await flush();
assert.deepEqual(coachCalls.find(call => call[0] === '/api/do')[1], { action: 'coach-advise', job: 'village_R01-s2', force: false });
const coachAdvice = { state: 'done', error: '', stale: false, at: 1796400000, provider: 'DeepSeek', model: 'deepseek-v4-pro', applied: [],
  advice: { headline: '后半程进步变慢 <b>', trend: 'plateau', findings: ['最近 20 场中位数 103.5 秒'], start: 'last', hours: 1.5,
    settings: [{ flag: '--entropy', label: '探索力度', before: 0.01, value: 0.005, reason: '动作已经稳定' }],
    switches: [{ flag: '--explore', label: '探索模式', on: true, reason: '试试新跑法' }], expect: '预计再快半秒', stop: false } };
coachReplies = { '/api/coach-advice': coachAdvice };
await run("nextLoadAdvice(true)");
const advicePanel = element('continueCoach').innerHTML;
assert.match(advicePanel, /<span class="state warn">进步停滞<\/span><b>后半程进步变慢 &lt;b&gt;<\/b>/, 'what the model wrote is shown as text, never as markup');
assert.match(advicePanel, /<li>最近 20 场中位数 103\.5 秒<\/li>/);
assert.match(advicePanel, /<b>起点<\/b> <span class="coachFromTo">这次最后的状态<\/span>[\s\S]*<b>时长<\/b> <span class="coachFromTo">1\.5 小时（1 小时 30 分钟）<\/span>/);
assert.match(advicePanel, /<b>探索力度<\/b> <span class="coachFromTo">0\.01 → 0\.005<\/span><small>动作已经稳定<\/small>[\s\S]*<b>打开探索模式<\/b><small>试试新跑法<\/small>/);
assert.match(advicePanel, /预期：预计再快半秒[\s\S]*DeepSeek · deepseek-v4-pro[\s\S]*data-act="coach-ask" data-force="1"/);
assert.equal(element('continueHours').value, 1.5, "the coach's length becomes the dialog's");
assert.match(element('continueFrom').innerHTML, /class="nextChoice on"[^>]*data-next-from="last"/, "and so does the coach's start");
assert.equal(element('continueConfirm').disabled, false);
assert.equal(element('continueConfirm').textContent, '按教练的安排开始');
noviceClick({ nextFrom: 'best' });
await run("nextLoadAdvice(true)");
assert.match(element('continueFrom').innerHTML, /class="nextChoice on"[^>]*data-next-from="best"/, 'a choice made after the advice arrived is not taken back');
coachCalls.length = 0;
noviceClick({ act: 'continue-confirm' });
await flush();
assert.deepEqual(coachCalls[0], ['/api/do', { action: 'continue-job', job: 'village_R01-s2', hours: 1.5, machine: 'local-worker', from: 'best', coach: true }]);

// A failed analysis says why and offers another go; a training without a best race starts from its last network.
coachReplies = { '/api/coach-advice': { state: 'failed', error: 'API Key 不对或已经失效。' } };
noviceClick({ act: 'continue-open', job: 'village_R01-s2', mode: 'coach' });
await flush();
assert.match(element('continueCoach').innerHTML, /class="coachStatus bad" role="status">API Key 不对或已经失效。[\s\S]*data-act="coach-ask">再试一次[\s\S]*data-act="coach-open">检查设置/);
assert.equal(element('continueConfirm').disabled, true);
noviceClick({ act: 'continue-close' });
run(`S.o={...S.o,jobs:[{...${finishedJob},name:'never-finished',model:false,best:null,lastRace:[0.4,'fell',31.2]}]}`);
noviceClick({ act: 'continue-open', job: 'never-finished' });
assert.match(element('continueFrom').innerHTML, /data-next-from="best" disabled>[\s\S]*没有跑完过整场[\s\S]*class="nextChoice on"[^>]*data-next-from="last"[\s\S]*最后一场没跑完/);
noviceClick({ act: 'continue-close' });
run(`S.o={...S.o,jobs:[{...${finishedJob},active:true}]}`);
noviceClick({ act: 'continue-open', job: 'village_R01-s2' });
assert.equal(element('continueDialog').open, false, 'a training that is still running has no next round yet');

// The settings dialog: pick a service, type a key, never read one back.
coachReplies = { '/api/coach': body => body ? { settings: { provider: body.provider, label: 'OpenAI', model: body.model, baseUrl: body.baseUrl, proxy: body.proxy,
    fromEnv: false, hasKey: true, keyTail: 'wxyz', configured: true, providers: coachProviders.map(row => ({ ...row, hasKey: row.id === body.provider })) } }
  : { provider: 'deepseek', label: 'DeepSeek', model: 'deepseek-v4-pro', baseUrl: 'https://api.deepseek.com', proxy: '', fromEnv: false,
      hasKey: true, keyTail: 'cdef', configured: true, providers: coachProviders },
  '/api/do': { ok: true, text: '连接正常，OpenAI 的模型 gpt-6.2-astra 可以用。', models: ['gpt-6-luna', 'gpt-6.2-astra'] } };
const coachProviders = [
  { id: 'deepseek', label: 'DeepSeek', models: ['deepseek-v4-pro', 'deepseek-flash'], keyUrl: 'https://platform.deepseek.com/api_keys', note: '国内可以直接连', model: 'deepseek-v4-pro', baseUrl: 'https://api.deepseek.com', defaultBaseUrl: 'https://api.deepseek.com', hasKey: true },
  { id: 'openai', label: 'OpenAI', models: ['gpt-6.2-astra'], keyUrl: 'https://platform.openai.com/api-keys', note: '通常要填代理', model: 'gpt-6.2-astra', baseUrl: 'https://api.openai.com/v1', defaultBaseUrl: 'https://api.openai.com/v1', hasKey: false },
  { id: 'custom', label: '其他（OpenAI 兼容接口）', models: [], keyUrl: '', note: '中转服务', model: '', baseUrl: '', defaultBaseUrl: '', hasKey: false }];
coachCalls.length = 0;
noviceClick({ act: 'coach-open' });
await flush();
assert.equal(element('coachDialog').open, true);
let coachForm = element('coachBody').innerHTML;
assert.match(coachForm, /class="nextChoice on" role="radio" aria-checked="true" data-coach-provider="deepseek"><b>DeepSeek<\/b><small>已保存 Key[\s\S]*data-coach-provider="openai"><b>OpenAI<\/b><small>还没有填 Key/);
assert.match(coachForm, /id="coachKey" type="password" autocomplete="off"[^>]*placeholder="已保存（尾号 cdef）；不改就留空"/, 'a saved key is known by its last four characters only');
assert.match(coachForm, /id="coachModel"[^>]*value="deepseek-v4-pro"[\s\S]*<option value="deepseek-flash">/);
assert.match(coachForm, /href="https:\/\/platform\.deepseek\.com\/api_keys" target="_blank" rel="noopener noreferrer"/);
assert.match(coachForm, /<details class="coachAdvanced" >[\s\S]*value="https:\/\/api\.deepseek\.com"/, 'address and proxy stay folded while they are the defaults');
assert.match(coachForm, /data-act="coach-clear"[\s\S]*data-act="coach-test">保存并测试连接[\s\S]*data-act="coach-save">保存/);
assert.match(coachForm, /不会发送文件、文件夹路径或电脑名[\s\S]*不会出现在诊断包中/, 'what leaves the computer is said before a key is typed');
const providerButton = { dataset: { coachProvider: 'openai' }, disabled: false, closest(selector) { return selector === "button, [data-machine], [data-position-id]" ? providerButton : null; } };
handlers.document.click({ target: providerButton, stopPropagation() {} });
coachForm = element('coachBody').innerHTML;
assert.match(coachForm, /aria-checked="true" data-coach-provider="openai"[\s\S]*通常要填代理[\s\S]*placeholder="从服务商网站复制后粘贴到这里"[\s\S]*value="gpt-6\.2-astra"/);
assert.doesNotMatch(coachForm, /coach-clear/, 'there is no key of this service to delete');
element('coachKey').value = 'sk-typed-by-the-user-0001';
handlers.document.input({ target: { id: 'coachProxy', dataset: { coachField: 'proxy' }, value: ' http://127.0.0.1:7890 ' } });
handlers.document.input({ target: { id: 'coachKey', dataset: { coachField: 'apiKey' }, value: 'sk-typed-by-the-user-0001' } });
assert.equal(run("S.coachForm.apiKey"), undefined, 'the key is read from its box when saving, not kept in page state');
coachCalls.length = 0;
noviceClick({ act: 'coach-test' });
await flush(); await flush();
assert.deepEqual(coachCalls[0], ['/api/coach', { provider: 'openai', model: 'gpt-6.2-astra', baseUrl: 'https://api.openai.com/v1',
  proxy: 'http://127.0.0.1:7890', apiKey: 'sk-typed-by-the-user-0001', clearKey: false }]);
assert.deepEqual(coachCalls[1], ['/api/do', { action: 'coach-test' }]);
assert.equal(element('coachKey').value, '', 'a saved key leaves its box');
coachForm = element('coachBody').innerHTML;
assert.match(coachForm, /class="coachStatus ok" role="status">连接正常，OpenAI 的模型 gpt-6\.2-astra 可以用。/);
assert.match(coachForm, /<option value="gpt-6-luna"><option value="gpt-6\.2-astra">/, "the account's own models fill the list");
assert.doesNotMatch(coachForm, /sk-typed-by-the-user/);
noviceClick({ act: 'coach-close' });
assert.equal(element('coachDialog').open, false);
console.log('PASS the AI coach is set up in one dialog, leads novice plans, and advises the next round');

// 示范复盘: the page lists the player's recorded races, offers the AI jobs of the same map to compare with, and
// draws the corner-by-corner comparison the panel sends back.
{
  const calls = [];
  const side = (time, entry, low, exit, driftAt, gauge) => ({ time, entryKmh: entry, minKmh: low, exitKmh: exit, driftAt, driftS: 1.2,
    drifts: driftAt == null ? 0 : 1, gauge, boosts: [], hits: 0, lostKmh: 0 });
  const review = { names: ['你', 'AI'], seconds: [101.234, 97.744], lapLength: 3455, laps: 2, notes: ['两场不是同一辆车'],
    corners: [{ from: 220, to: 375, turn: 87, side: '左' }],
    segments: [{ lap: 1, kind: 'straight', name: '第 1 圈 · 弯 1 前的直道', from: 0, to: 220, a: side(3.1, 0, 0, 250, null, 0), b: side(3.0, 0, 0, 254, null, 0), delta: 0.1, findings: [] },
      { lap: 1, kind: 'corner', corner: 1, name: '第 1 圈 · 弯 1（左，约 87°）', from: 220, to: 375, turn: 87, side: '左',
        a: side(2.4, 240, 180, 230, 6, 0.4), b: side(1.9, 254, 252, 288, -57, 0.8), delta: 0.5, findings: ['你的漂移晚 63 米开始'] },
      { lap: 2, kind: 'straight', name: '第 2 圈 · 终点前的直道', from: 3455, to: 6910, a: null, b: side(40, 250, 200, 280, null, 0) }],
    slower: [{ name: '第 1 圈 · 弯 1（左，约 87°）', delta: 0.5, findings: ['你的漂移晚 63 米开始', '<b>出弯速度</b>：你 230，AI 288 km/h'] }], faster: [],
    totals: { corners: 0.5, straights: 0.1, driftS: [20.1, 31.6], boosts: [18, 32], hits: [3, 2] },
    profile: { step: 10, gap: [0, 0.05, 0.1, 0.4, 0.6, null] } };
  context.confirm = () => true;
  context.fetch = async (path, options) => {
    calls.push([path, options?.body && typeof options.body === 'string' ? JSON.parse(options.body) : null]);
    if (path === '/api/demos') return { ok: true, json: async () => ({ folder: '/demos', demos: [
      { file: 'village_R01-k1587-101.234s-a.json', track: 'village_R01', trackName: '城镇 高速公路', kart: 1587, kartName: '疾影 迅', laps: 2, seconds: 101.234,
        saved: 1796700000, presses: 812, player: true, build: '', notes: ['发车前就按住了前进'] },
      { file: 'village_R01-k1587-99.500s-b.json', track: 'village_R01', trackName: '城镇 高速公路', kart: 1587, kartName: '疾影 迅', laps: 2, seconds: 99.5,
        saved: 1796600000, presses: 790, player: false, build: '', notes: [] }],
      targets: { village_r01: [{ job: 'other-kart', kart: 1430, kartName: '别的车', best: 95, frequency: '31.25 Hz', oldRules: false },
        { job: 'ai-fast', kart: 1587, kartName: '疾影 迅', best: 97.744, frequency: '62.5 Hz', oldRules: false }] } }) };
    return { ok: true, json: async () => ({ ok: true, text: 'done', review }) };
  };
  const page = element('demosPage'), body = () => element('demosBody').innerHTML;
  run('setView("demos")');
  await flush(); await flush();
  assert.equal(calls.shift()[0], '/api/demos');
  assert.match(body(), /城镇 高速公路<\/b>/);
  assert.match(body(), /<b>1:41:23<\/b><small class="dim">101\.234 秒<\/small>/);
  assert.match(body(), /data-demo-pick="village_R01-k1587-101\.234s-a\.json" checked/, 'the newest demonstration is picked');
  assert.match(body(), /导入的文件/);
  assert.match(body(), /有 1 条说明/);
  // this kart's AI job first, then other karts, then the other demonstration of the map
  assert.deepEqual(JSON.parse(run('JSON.stringify(demoTargets(demoPicked()).map(([value]) => value))')),
    ['job:ai-fast', 'job:other-kart', 'demo:village_R01-k1587-99.500s-b.json']);
  assert.match(body(), /<option value="job:ai-fast" selected>AI · 疾影 迅（同车） · 1:37:74 · 62\.5 Hz · ai-fast<\/option>/);
  page.listeners.click({ target: { closest: selector => selector === '#demoReviewButton' ? {} : null } });
  await flush(); await flush();
  assert.deepEqual(calls.shift(), ['/api/do', { action: 'demo-review', demo: 'village_R01-k1587-101.234s-a.json', job: 'ai-fast' }]);
  assert.match(body(), /你 1:41:23（101\.234 秒） · AI 1:37:74（97\.744 秒）/);
  assert.match(body(), /弯道里你合计慢 0\.50 秒，直道上合计慢 0\.10 秒/);
  assert.match(body(), /<p class="warnText">两场不是同一辆车<\/p>/);
  assert.match(body(), /<polyline points="[^"]+" class="demoGap">/);
  assert.match(body(), /class="demoBand"/);
  assert.match(body(), /<b>第 1 圈 · 弯 1（左，约 87°）<\/b>：慢 0\.50 秒<ul><li>你的漂移晚 63 米开始<\/li><li>&lt;b&gt;出弯速度&lt;\/b&gt;/, 'findings are shown as text');
  assert.match(body(), /<td class="num">后 6 m \/ 前 57 m<\/td>/, 'where each began to drift, from the corner');
  assert.match(body(), /<td class="num demoSlow">\+0\.50<\/td>/);
  assert.match(body(), /有一场没有跑到这一段/);
  // comparing with the other demonstration sends its file instead of a job
  page.listeners.change({ target: { id: 'demoAgainst', value: 'demo:village_R01-k1587-99.500s-b.json', dataset: {} } });
  assert.doesNotMatch(body(), /demoSummary/, 'another choice clears the old comparison');
  page.listeners.click({ target: { closest: selector => selector === '#demoReviewButton' ? {} : null } });
  await flush(); await flush();
  assert.deepEqual(calls.shift(), ['/api/do', { action: 'demo-review', demo: 'village_R01-k1587-101.234s-a.json', other: 'village_R01-k1587-99.500s-b.json' }]);
  // picking another demonstration, a failed comparison, and a deletion
  page.listeners.change({ target: { dataset: { demoPick: 'village_R01-k1587-99.500s-b.json' } } });
  assert.match(body(), /data-demo-pick="village_R01-k1587-99\.500s-b\.json" checked/);
  context.fetch = async (path, options) => { calls.push([path, options?.body ? JSON.parse(options.body) : null]);
    return path === '/api/demos' ? { ok: true, json: async () => ({ demos: [], targets: {} }) } : { ok: true, json: async () => ({ ok: false, text: '另一份指法正在生成，请等它完成后再试。' }) }; };
  page.listeners.click({ target: { closest: selector => selector === '#demoReviewButton' ? {} : null } });
  await flush(); await flush();
  assert.match(body(), /role="alert">另一份指法正在生成/);
  calls.length = 0;
  page.listeners.click({ target: { closest: selector => selector === '[data-demo-delete]' ? { dataset: { demoDelete: 'village_R01-k1587-99.500s-b.json' } } : null } });
  await flush(); await flush(); await flush();
  assert.deepEqual(calls[0], ['/api/do', { action: 'demo-delete', demo: 'village_R01-k1587-99.500s-b.json' }]);
  assert.equal(calls[1][0], '/api/demos');
  assert.match(body(), /还没有示范。.*录制示范/);
  // a panel program from before this page has no list to give
  context.fetch = async () => ({ ok: false, status: 404, json: async () => ({}) });
  run('DEMOS.rows = null; void loadDemos()');
  await flush(); await flush();
  assert.match(body(), /面板程序还是更新之前开的那个/);
}
console.log('PASS demonstration review: lists the recorded races, compares one with an AI job or another race by corner, deletes, and degrades on an old panel');
