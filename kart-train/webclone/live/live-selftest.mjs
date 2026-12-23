// Self-test of the AI page; `python live.py selftest <map>` starts the page server and a headless browser and
// then runs this:
//   node live-selftest.mjs <browser debugging port> <page url> <drivers/<track>-ref.json>
// It opens the page, signs in to the offline account, starts a time-attack race on the driver's map through the
// "进入并观看" button in the AI driver list, lets the driver finish, and compares every physics tick with the
// race live-ref.ts ran in the training environment. Exit code 0: the kart did the same thing on every tick.
import { readFileSync } from "node:fs";

const [port, url, refPath, mode] = process.argv.slice(2);
// (live.py selftest --uncapped: the browser draws as fast as it can; --hz60: about 60 display frames per second)
const UNCAPPED = mode === "uncapped";
const SIXTY_HZ = mode === "60hz";
const ref = JSON.parse(readFileSync(refPath, "utf8"));
const kartId = ref.kart ?? 0;
const repeat = ref.repeat ?? 2;
// the page's own key for the driver (live-hook.ts driverKey): a 禁止 Link driver is another driver of the map and kart
const driverId = ref.track.toLowerCase() + (kartId ? `-k${kartId}` : "") + (ref.noLink ? "-nolink" : "") + (repeat === 2 ? "" : `-rpt${repeat}`);
const sleep = ms => new Promise(done => setTimeout(done, ms));
const fail = message => { console.log(`RESULT 没通过：${message}`); process.exit(1); };
process.on("uncaughtException", error => fail(`自检脚本自己出错了（${String(error?.message ?? error).split("\n")[0]}）`));

async function connect() {
  for (let attempt = 0; attempt < 60; attempt++) {  // the browser may still be starting
    try {
      const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
      const page = targets.find(target => target.type === "page");
      if (page) {
        const socket = new WebSocket(page.webSocketDebuggerUrl);
        await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
        return socket;
      }
    } catch { /* not up yet */ }
    await sleep(500);
  }
  return fail("后台浏览器没有启动起来");
}

const socket = await connect();
let nextId = 1;
const waiting = new Map();
socket.onmessage = event => {
  const message = JSON.parse(event.data);
  if (message.id && waiting.has(message.id)) { waiting.get(message.id)(message); waiting.delete(message.id); }
};
const send = (method, params = {}) => new Promise(resolve => {
  const id = nextId++;
  waiting.set(id, resolve);
  socket.send(JSON.stringify({ id, method, params }));
});
async function evaluate(expression) {
  const reply = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true, userGesture: true });
  const details = reply.result?.exceptionDetails;
  if (details) throw new Error(details.exception?.description ?? details.text);
  return reply.result?.result?.value;
}
/** Waits until the expression is truthy in the page (it may be loading: errors count as "not yet"). */
async function until(what, expression, seconds) {
  const end = Date.now() + seconds * 1000;
  for (;;) {
    let value;
    try { value = await evaluate(expression); } catch { value = undefined; }
    if (value) return value;
    if (Date.now() > end) return fail(`等了 ${seconds} 秒也没等到：${what}`);
    await sleep(500);
  }
}
const clickable = text => `[...document.querySelectorAll("button, [role=button], a")].find(element => (element.innerText || "").includes(${JSON.stringify(text)}))`;
const overlaysAre = hidden => `[".ks-language-picker", ".ks-ai-driver-hint", ".ks-ai-import"].every(selector => {
  const element = document.querySelector(selector);
  return !!element && (getComputedStyle(element).display === "none") === ${hidden};
})`;

console.log(`打开 AI 页面，进 ${ref.track} 的计时赛…`);
if (SIXTY_HZ) await send("Page.enable");
if (SIXTY_HZ) await send("Page.addScriptToEvaluateOnNewDocument", { source: `(() => {
  // Simulate a 60 Hz display: deliver at most one batch of animation-frame callbacks per 16.7 ms, while timers keep
  // their normal resolution. The old clock stepped once per display frame and therefore ran at only 96% here.
  const realFrame = window.requestAnimationFrame.bind(window);
  const queue = new Map();
  let nextId = 0, last = -Infinity, posted = false;
  const flush = timestamp => {
    posted = false;
    if (timestamp - last < 1000 / 60 - 1) { post(); return; }
    last = timestamp;
    const due = [...queue.values()]; queue.clear();
    for (const callback of due) callback(timestamp);
  };
  const post = () => { if (!posted) { posted = true; realFrame(flush); } };
  window.requestAnimationFrame = callback => { const id = ++nextId; queue.set(id, callback); post(); return id; };
  window.cancelAnimationFrame = id => { queue.delete(id); };
})();` });
// ?ai: the page opened for AI driving, as the panel's "AI 驾驶" link opens it (opened plainly it is the game itself).
await send("Page.navigate", { url: new URL("?ai", url).href });
await until("页面载入", `!!(window.__aiLive && window.__kartRenderQaApp && (document.querySelector("input[type=password]") || ${clickable("计时挑战赛")}))`, 90);
// The offline server takes any name and password; these are made up for the test.
await evaluate(`(() => {
  const secret = document.querySelector("input[type=password]"), name = document.querySelector("input[type=text]");
  if (!secret || !name) return "signed in already";
  const set = (input, value) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  };
  set(name, "aitest");
  set(secret, Math.random().toString(36).slice(2));
  const form = secret.closest("form");
  if (form?.requestSubmit) form.requestSubmit(); else secret.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", bubbles: true }));
  return "signed in";
})()`);
await until("进入大厅", `!!${clickable("计时挑战赛")}`, 90);
await until("大厅的计时赛入口已就绪", `(() => {
  const app = window.__kartRenderQaApp;
  return !!(app.ready && app.session?.selection && app.timeAttackReadyOptions && typeof app.ready.startRaceFromReady === "function");
})()`, 90);
await until("读入这个地图和车型的 AI 司机", `!window.__aiLive.loading && window.__aiLive.drivers.includes(${JSON.stringify(driverId)})`, 60);
await until("进入并观看按钮可用", `[...document.querySelectorAll("[data-ai-watch]")].some(element => element.dataset.aiWatch === ${JSON.stringify(driverId)} && !element.disabled)`, 30);
await sleep(3000);  // the ready screen is still fading in
if (!await evaluate(overlaysAre(false))) fail("准备界面没有显示语言切换和 AI 提示");

// Exercise the user-facing shortcut from the lobby, without manually selecting map/kart or opening Ready.
const started = await evaluate(`(() => {
  const button = [...document.querySelectorAll("[data-ai-watch]")].find(element => element.dataset.aiWatch === ${JSON.stringify(driverId)});
  if (!button || button.disabled) return "这个司机的进入并观看按钮尚未就绪";
  button.click();
  return "";
})()`);
if (started) fail(started);
await until("比赛开始、AI 接手", `!!window.__aiLive.race || window.__aiLive.text.includes("进入失败：")`, 120);
const startError = await evaluate(`window.__aiLive.text.includes("进入失败：") ? window.__aiLive.text : ""`);
if (startError) fail(`比赛没开起来：${startError}`);
if (await evaluate(`window.__aiLive.race?.kart`) !== kartId) fail(`AI 没有使用指定车型 ${kartId}`);
if (await evaluate(`window.__aiLive.race?.repeat`) !== repeat) fail(`AI 没有使用指定操作频率 repeat=${repeat}`);
if (!await evaluate(overlaysAre(true))) fail("AI 接手后没有隐藏语言切换和 AI 提示");
console.log(`AI 已接手，等它跑完（训练成绩 ${ref.seconds.toFixed(3)} 秒，页面按真实速度跑）…`);
// What the game takes from the kart model and training has as numbers (webclone/bench/kartenv.ts).
const kart = JSON.parse(await evaluate(`JSON.stringify(window.__aiLive.kart ?? null)`));
const rulesText = rules => rules ? `车身 ${JSON.stringify(rules.shape)}；变形动画各段时长（毫秒）${JSON.stringify(rules.clipMs)}` : "（没有记录）";
console.log(`网页里这辆车：${rulesText(kart)}`);
console.log(`训练端这辆车：${rulesText(ref.rules)}`);

const limit = Date.now() + (ref.seconds * 2 + 120) * 1000;
let said = 0;
let wallStart = 0;
for (;;) {
  const state = JSON.parse(await evaluate(`JSON.stringify({ done: !!window.__aiLive.last, ticks: window.__aiLive.race?.ticks ?? 0 })`));
  if (!wallStart && state.ticks > 0) wallStart = Date.now();
  if (state.done) break;
  if (Date.now() > limit) fail("AI 迟迟没有跑完");
  if (Date.now() - said > 20000) { said = Date.now(); console.log(`  …已跑 ${(state.ticks * ref.tickMs / 1000).toFixed(0)} 秒`); }
  await sleep(250);
}
const wallEnd = Date.now();
const live = JSON.parse(await evaluate(`(() => { const l = window.__aiLive.last; return JSON.stringify({ state: l.state, ms: l.ms, start: l.start, trace: l.trace, notes: l.notes, timing: l.timing,
  frames: window.__aiLive.clock.frames, steps: window.__aiLive.clock.steps }); })()`));
if (live.ms > 0) {
  if (!await evaluate(overlaysAre(true))) fail("AI 冲线后过早恢复了语言切换或 AI 提示");
  await until("进入结算画面", `window.__kartRenderQaApp.session.lifecycle.phase === 4`, 15);
  if (!await evaluate(overlaysAre(true))) fail("结算画面过早恢复了语言切换或 AI 提示");
  await until("回到准备界面并恢复语言切换和 AI 提示",
    `!!window.__kartRenderQaApp.ready.activeTimeAttackReady && (${overlaysAre(false)})`, 60);
  console.log("界面检查通过：冲线、结算时继续隐藏，返回准备界面后恢复。");
  const exportUi = JSON.parse(await evaluate(`(() => {
    const button = document.querySelector("[data-export-last]");
    const bar = button?.closest(".ks-drive-result");
    return JSON.stringify(button ? { text: button.textContent, disabled: button.disabled, hidden: !!bar?.hidden } : null);
  })()`));
  if (!exportUi || exportUi.disabled || exportUi.hidden) fail("AI 完成后没有出现“导出上一场指法”按钮");
  let exportResponse;
  for (let attempt = 0; attempt < 20; attempt++) {
    exportResponse = await fetch(new URL("ai/race-export", url));
    if (exportResponse.ok) break;
    await sleep(250);
  }
  if (!exportResponse?.ok) fail(`指法导出接口没有保存这场记录（HTTP ${exportResponse?.status ?? "?"}）`);
  const exported = await exportResponse.json();
  if (exported.race?.ticks !== live.trace.length) fail(`导出的指法只有 ${exported.race?.ticks ?? 0} 拍，页面记录是 ${live.trace.length} 拍`);
  console.log(`导出接口检查通过：${exportUi.text}，${exported.race.ticks} 拍。`);
}
const rate = wallStart ? live.ms / Math.max(1, wallEnd - wallStart) : 0;
if (wallStart) console.log(`墙钟 ${((wallEnd - wallStart) / 1000).toFixed(3)} 秒，页面 ${(live.ms / 1000).toFixed(3)} 秒，速率 ${(rate * 100).toFixed(2)}%`);
if (live.ms > 0 && live.timing?.decisions != null) {
  const decisionHz = live.timing.decisions / (live.ms / 1000);
  const keyFlipHz = (live.timing.keyFlips ?? 0) / (live.ms / 1000);
  console.log(`决策 ${live.timing.decisions} 次 / ${(live.ms / 1000).toFixed(3)} 秒 = ${decisionHz.toFixed(3)} Hz；`
    + `按键组变化 ${live.timing.keyChanges} 次；单个按键翻转 ${live.timing.keyFlips ?? 0} 次 = ${keyFlipHz.toFixed(3)} Hz`);
  if (Math.abs(decisionHz - 1000 / (ref.tickMs * repeat)) > 0.2)
    fail(`实际决策频率 ${decisionHz.toFixed(3)} Hz 与 repeat=${repeat} 不符`);
}
socket.close();

// ---- compare ----
const columns = ref.columns, SLOT = columns.indexOf("animationSlot");
const short = row => row.map(value => Number.isInteger(value) ? value : +value.toPrecision(12)).join(", ");
const differs = (a, b) => a.some((value, i) => value !== b[i]);
// Before the first tick the animation slot is where the kart model's animation happens to be (training starts from
// a number of its own); physics only asks whether that counts as transformed.
const transformed = slot => [2, 4, 5, 6].includes(slot);
const startDiffers = (a, b) => a.some((value, i) => i === SLOT ? transformed(value) !== transformed(b[i]) : value !== b[i]);
const expectedMs = Math.round(ref.seconds * 1000) - ref.tickMs;
console.log(`页面：${live.state}；${live.trace.length} 拍`);
console.log(`训练端：${ref.seconds.toFixed(3)} 秒；${ref.ticks.length} 拍（网页的表在发车那一拍是 0，训练端是 0.016，所以同样的跑法页面应显示 ${(expectedMs / 1000).toFixed(3)} 秒）`);
if (live.notes.length) console.log(`页面的提醒：${live.notes.join("；")}`);
console.log(`浏览器画了 ${live.frames} 帧，时钟走了 ${live.steps} 拍（从倒计时算起）`);
if (SIXTY_HZ) console.log("这次把页面限制在约 60 帧/秒，模拟普通显示器。");
if (UNCAPPED) console.log("这次让浏览器尽量快画，检查高刷新率下时钟仍按真实时间走。");
if (SIXTY_HZ && rate < 0.98) fail(`60 Hz 下页面只有 ${(rate * 100).toFixed(2)}% 的真实速度`);
let first = -1;
const common = Math.min(live.trace.length, ref.ticks.length);
for (let tick = 0; tick < common; tick++) {
  if (first < 0 && differs(live.trace[tick], ref.ticks[tick])) first = tick;
}
const startSame = !startDiffers(live.start, ref.start);
if (!startSame) console.log(`起跑前车的状态不同（${columns.join(", ")}）\n  页面   ${short(live.start)}\n  训练端 ${short(ref.start)}`);
if (first >= 0) {
  console.log(`第 ${first + 1} 拍开始不同（${columns.join(", ")}）`);
  for (let tick = Math.max(0, first - 1); tick <= Math.min(common - 1, first + 1); tick++)
    console.log(`  第 ${tick + 1} 拍\n    页面   ${short(live.trace[tick])}\n    训练端 ${short(ref.ticks[tick])}`);
}
const same = startSame && first < 0 && live.trace.length === ref.ticks.length && live.ms === expectedMs;
console.log(same
  ? `RESULT 通过：${ref.track} 全程 ${common} 拍，车的位置、速度、能量槽、加速器、状态、变形、按键和训练端逐拍相同；页面成绩 ${(live.ms / 1000).toFixed(3)} 秒。`
  : `RESULT 没通过：页面 ${live.trace.length} 拍 ${(live.ms / 1000).toFixed(3)} 秒，训练端 ${ref.ticks.length} 拍（页面应显示 ${(expectedMs / 1000).toFixed(3)} 秒），${first < 0 ? "共有的拍相同" : `第 ${first + 1} 拍起不同`}。`);
process.exit(same ? 0 : 1);
