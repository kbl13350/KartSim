// Exercise the shipped page with a minimal DOM; no browser dependencies.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

let input = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', chunk => { input += chunk; });
process.stdin.on('end', async () => {
  if (!input.trim()) {
    const page = fs.readFileSync(require('node:path').join(__dirname, 'worker_dashboard.py'), 'utf8');
    input = JSON.stringify(page.split('<script>', 2)[1].split('</script>', 1)[0]);
  }
  const elements = new Map();
  const intervals = new Map();
  let diagnosticRequests = 0;
  let diagnosticClick;
  const context = vm.createContext({
    document: { getElementById(id) {
      if (!elements.has(id)) elements.set(id, { textContent: '', innerHTML: '', addEventListener(type, callback) {
        if (id === 'diagnostics' && type === 'click') diagnosticClick = callback;
      } });
      return elements.get(id);
    }, createElement() { return { click() {} }; } },
    fetch: url => {
      if (url === '/diagnostics.zip') diagnosticRequests++;
      return new Promise(() => {});
    },
    URL: { createObjectURL() { return 'blob:test'; }, revokeObjectURL() {} },
    setInterval(callback, ms) { intervals.set(ms, callback); },
    window: { addEventListener() {} },
  });
  vm.runInContext(JSON.parse(input), context);
  vm.runInContext('draw=()=>{}', context);
  const state = {
    worker: 'test', updated: Date.now() / 1000,
    runs: [{ name: 'active', round: 7, best: 48, last: 49, evaluations: [] }],
  };
  const render = value => {
    context.fixture = value;
    vm.runInContext('render(fixture)', context);
  };
  const text = id => elements.get(id).textContent;
  const html = id => elements.get(id).innerHTML;

  render(state);
  assert.equal(typeof diagnosticClick, 'function', 'diagnostics button must be wired');
  const button = elements.get('diagnostics');
  const firstExport = diagnosticClick();
  const duplicateExport = diagnosticClick();
  assert.equal(diagnosticRequests, 1, 'repeated clicks must not start duplicate archives');
  assert.equal(button.disabled, true);
  assert.equal(button.textContent, '正在生成…');
  assert.equal(typeof firstExport.then, 'function');
  assert.equal(typeof duplicateExport.then, 'function');
  assert.match(html('runs'), /active/);
  assert.equal(text('status'), '');

  // A remote client receives the server's actionable local-only hint.
  vm.runInContext('diagnosticBusy=false', context);
  context.fetch = () => Promise.resolve({
    ok: false,
    text: () => Promise.resolve('请在训练机本机打开 http://127.0.0.1:8892 导出'),
  });
  context.setTimeout = () => 0;
  await diagnosticClick();
  assert.match(button.textContent, /请在训练机本机打开 http:\/\/127\.0\.0\.1:8892 导出/);
  render({ ...state, stale: true });
  assert.match(html('runs'), /active/);
  assert.match(text('status'), /状态更新延迟/);
  assert.match(html('runs'), /状态待确认/);
  assert.ok(!html('runs').includes('训练中'));
  render({ ...state, stale: true, status_error: true });
  assert.match(html('runs'), /active/);
  assert.match(text('status'), /暂时无法读取状态/);

  // Older APIs clear the runs array after 20s and have no stale flag.
  render({ ...state, updated: state.updated - 30, runs: [] });
  assert.match(html('runs'), /active/);
  assert.match(text('status'), /状态更新延迟/);
  assert.ok(!html('runs').includes('当前没有进行中的任务'));

  // A fresh, explicitly idle snapshot must discard the cached task.
  render({ ...state, runs: [], stale: false });
  assert.match(html('runs'), /当前没有进行中的任务/);
  assert.equal(text('status'), '');
  render({ ...state, updated: null, runs: [], stale: true, status_error: true });
  assert.match(html('runs'), /暂时无法确认任务状态/);
  assert.ok(!html('runs').includes('active'));
  render(state);
  assert.match(html('runs'), /训练中/);
  assert.equal(text('status'), '');

  const schedule = {mode:'training', next_race_seconds:30, progress_updated:190};
  context.schedule = schedule;
  context.clock = {observed_at:200, received_at:100000, updated:200, stale:false};
  const countdownAt = now => vm.runInContext(`countdown(schedule,clock,${now})`, context);
  assert.equal(countdownAt(100000), '约 20 秒');
  assert.equal(countdownAt(105000), '约 15 秒');
  assert.equal(countdownAt(120000), '等待实测启动');
  assert.equal(countdownAt(200000), '进度更新延迟');
  context.schedule = {...schedule,evaluating:true};
  assert.equal(countdownAt(100000), '正在实测');
  context.clock = {...context.clock,stale:true};
  assert.equal(countdownAt(100000), '状态待确认');
  context.clock = {...context.clock,stale:false};
  for (const [mode, expected] of [['helper','模拟辅助任务，无独立实测'],['benchmark','吞吐测试，不安排实测'],['race','仅实测任务']]) {
    context.schedule = {...schedule,mode};
    assert.equal(countdownAt(100000), expected);
  }
  context.schedule = {mode:'training'};
  assert.equal(countdownAt(100000), '等待训练进度');
  assert.ok(intervals.has(1000), 'countdown must update every second');

  const multiple = {...state, observed_at:Date.now()/1000, runs:[
    {...state.runs[0],map:'pirate_R01',kart:1587,laps:2,rules:5,best:112,speedup:320},
    {...state.runs[0],name:'second',map:'village_R01',kart:1587,laps:3,rules:5,best:50,speedup:200},
    {...state.runs[0],name:'third',map:'pirate_R01',kart:1636,laps:2,rules:5,best:114,speedup:100},
    {...state.runs[0],name:'fourth',map:'pirate_R01',kart:1587,laps:1,rules:5,best:60},
  ]};
  render(multiple);
  context.rows = multiple.runs;
  const groups = JSON.parse(vm.runInContext('JSON.stringify(groupRuns(rows).map(m=>({name:m.name,groups:[...m.groups.values()]})))',context));
  assert.equal(groups.length,2);
  assert.equal(groups[0].groups.length,3,'different karts and lap counts must not share a best');
  assert.equal(groups[1].groups[0].runs[0].best,50);
  assert.ok(!html('summary').includes('当前最快'), 'no global best across maps');
  assert.match(html('runs'), /pirate_R01/);
  assert.match(html('runs'), /village_R01/);
  assert.match(html('runs'), /320×/);
  assert.match(html('runs'), /距离下次实测/);
  intervals.get(1000)();
  assert.equal(text('countdown0'),'等待训练进度');

  render({...state,runs:[{...state.runs[0],name:'<img src=x>',map:'<script>bad</script>'}]});
  assert.ok(!html('runs').includes('<script>'));
  assert.ok(!html('runs').includes('<img src=x>'));
  console.log('PASS: status recovery, map and kart grouping, countdown, pace, escaping and diagnostic export guard');
});
