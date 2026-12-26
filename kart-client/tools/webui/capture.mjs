// node capture.mjs <step>…   drives a locally served web client in headless Chrome at 1600x900.
// Pictures go to $OUT/<name>.png, written-down pages to $OUT/<name>.json with their images in $OUT/img.
// steps: record:name  wait:s  click:x,y  move:x,y  key:Name[*ms]  press:x,y  release:x,y  shot:name  film:name,s  js:code  type:text
// SITE is the address of the web client. PAGE=<file> runs that script in the page; its __tick(host), if there is one, is called for each frame of a race.
import { spawn } from "node:child_process"; import { writeFileSync, existsSync, readFileSync, mkdirSync } from "node:fs";
const OUT = process.env.OUT ?? "web"; mkdirSync(`${OUT}/img`, { recursive: true });
const port = 9400 + Math.floor(Math.random() * 400), profile = process.env.PROFILE ?? "web-profile";
const chrome = spawn("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", ["--headless=new", `--remote-debugging-port=${port}`, `--user-data-dir=${process.cwd()}/${profile}`, "--window-size=1600,900", "--hide-scrollbars", "--mute-audio", "--no-first-run", "--autoplay-policy=no-user-gesture-required", "--use-angle=metal", "about:blank"], { stdio: "ignore" });
const sleep = s => new Promise(r => setTimeout(r, s * 1000));
const limit = setTimeout(() => { console.log("time limit"); chrome.kill(); process.exit(1); }, (+process.env.LIMIT || 100) * 1000);
let target; for (let i = 0; i < 200 && !target; i++) { await sleep(.2); try { target = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === "page"); } catch {} }
if (!target) { console.log("no Chrome"); chrome.kill(); process.exit(1); }
const ws = new WebSocket(target.webSocketDebuggerUrl); await new Promise(r => ws.onopen = r);
let id = 0; const waiting = new Map(); ws.onmessage = m => { const d = JSON.parse(m.data); if (d.method === "Fetch.requestPaused") return patch(d.params); if (d.method === "Runtime.exceptionThrown") console.log("page:", d.params.exceptionDetails.exception?.description?.slice(0, 200)); waiting.get(d.id)?.(d.result ?? d); };
const send = (method, params = {}) => new Promise(r => { waiting.set(++id, r); ws.send(JSON.stringify({ id, method, params })); });
const js = async code => (await send("Runtime.evaluate", { expression: code, awaitPromise: true, returnByValue: true })).result?.value;
await send("Emulation.setDeviceMetricsOverride", { width: +(process.env.W ?? 1600), height: +(process.env.H ?? 900), deviceScaleFactor: +(process.env.SCALE ?? 1), mobile: false }); await send("Runtime.enable");
const shot = async name => writeFileSync(`${OUT}/${name}.png`, Buffer.from((await send("Page.captureScreenshot", { format: "png" })).data, "base64"));
const click = async (x, y, type = "click", button = "left", times = 1) => { await send("Input.dispatchMouseEvent", { type: "mouseMoved", x, y }); if (type === "move") return; for (let clickCount = 1; clickCount <= times; clickCount++) { await sleep(.08); await send("Input.dispatchMouseEvent", { type: "mousePressed", x, y, button, clickCount }); await sleep(.06); await send("Input.dispatchMouseEvent", { type: "mouseReleased", x, y, button, clickCount }); } };
// The race's own overlays (HUD, tachometer) are lists of drawing commands: keep the latest of each.
// With js:__finish=1 a race ends at once, for its result page.
async function patch({ requestId, responseHeaders, request }) {
  const { body, base64Encoded } = await send("Fetch.getResponseBody", { requestId });
  let text = base64Encoded ? Buffer.from(body, "base64").toString() : body;
  if (/\/app-/.test(request.url)) text = text.replace("t.routeProgress>t.finishThreshold&&", "(t.routeProgress>t.finishThreshold||globalThis.__finish)&&");
  if (process.env.PAGE && /\/app-/.test(request.url)) {
    const stage = /(\w+)\.session\.warpCameraFrozen&&\1\.session\.warpNextCamera\(\1\.camera\)/;
    if (!stage.test(text)) console.log("the race's stage was not found");
    text = text.replace(stage, (all, host) => `(globalThis.__race=${host},globalThis.__tick?.(${host}),${all})`);
  }
  const place = "render(e,t,n){e.getViewport(this.savedViewport);let r=e.autoClear;e.autoClear=!1;try{for(let r of this.commands)";
  if (/library-/.test(request.url) && text.split(place).length !== 2) console.log("the overlay renderer was not found");
  text = text.replace(place, place.replace("{", "{(globalThis.__overlays??=new Map).set(this,{commands:this.commands,w:t,h:n,at:performance.now()});"));
  await send("Fetch.fulfillRequest", { requestId, responseCode: 200, responseHeaders: responseHeaders.filter(h => !/content-(length|encoding)/i.test(h.name)), body: Buffer.from(text).toString("base64") });
}
await send("Network.enable"); await send("Network.setBypassServiceWorker", { bypass: true });
await send("Fetch.enable", { patterns: ["library", "app"].map(file => ({ urlPattern: `*/assets/${file}-*.js`, requestStage: "Response" })) });
await send("Page.enable"); await send("Page.addScriptToEvaluateOnNewDocument", { source: readFileSync(new URL("record.js", import.meta.url), "utf8") });
if (process.env.INJECT) await send("Page.addScriptToEvaluateOnNewDocument", { source: readFileSync(process.env.INJECT, "utf8") });  // answers of the server made up for a state that is hard to reach
if (process.env.PAGE) await send("Page.addScriptToEvaluateOnNewDocument", { source: readFileSync(process.env.PAGE, "utf8") });
const record = async name => { const text = await js("window.__recorded()"); if (!text) return console.log("nothing recorded for", name); const page = JSON.parse(text); for (const [id, data] of Object.entries(page.images)) writeFileSync(`${OUT}/img/${id}.png`, Buffer.from(data.split(",")[1], "base64")); writeFileSync(`${OUT}/${name}.json`, JSON.stringify(page.layers)); await shot(name); console.log(name, page.layers.length, "layers", Object.keys(page.images).length, "images"); };
// A page without its 3D parts, on transparent ground, twice the size.
const SHEER = `${process.env.KEEPART ? "" : ".startup-loading{visibility:hidden!important}"}.ks-lobby-scene{visibility:hidden!important}html,body,#app,.ks-shell,.ks-root,.ks-lobby{background:transparent!important}.ks-language-picker{display:none!important}canvas.plate-gone,.plate-gone{visibility:hidden!important}.plate-dumb{color:transparent!important;text-shadow:none!important}`;
const plate = async (name, clip) => {
  await js(`(()=>{let s=document.querySelector('#plate-style');if(!s){s=document.createElement('style');s.id='plate-style';document.head.append(s)}s.textContent=${JSON.stringify(SHEER)};
    const gl=${JSON.stringify((process.env.KEEP ?? "").split(","))};
    for(const e of document.querySelectorAll('.plate-gone,.plate-dumb'))e.classList.remove('plate-gone','plate-dumb');
    for(const c of document.querySelectorAll('canvas'))if(window.__isgl(c))c.classList.add('plate-gone');
    for(const e of document.querySelectorAll('body *')){if(e.tagName==='CANVAS'||e.id==='plate-style')continue;const b=e.getBoundingClientRect();if(!b.width)continue;
      for(const h of window.__hide??[])if(b.left>=h[0]-.5&&b.top>=h[1]-.5&&b.right<=h[2]+.5&&b.bottom<=h[3]+.5)e.classList.add(h[4]==='all'?'plate-gone':'plate-dumb')}
    for(const p of document.querySelectorAll('body>p,p'))if(/已读取资源|已加载发布版/.test(p.textContent))p.classList.add('plate-gone')})()`);
  await send("Emulation.setDefaultBackgroundColorOverride", { color: { r: 0, g: 0, b: 0, a: 0 } });
  const { data } = await send("Page.captureScreenshot", { format: "png", ...(clip ? { clip: { x: clip[0], y: clip[1], width: clip[2], height: clip[3], scale: 1 } } : {}) });
  await send("Emulation.setDefaultBackgroundColorOverride", {});
  await js(`for(const e of document.querySelectorAll('.plate-gone,.plate-dumb'))e.classList.remove('plate-gone','plate-dumb');document.querySelector('#plate-style').textContent=''`);
  writeFileSync(`${OUT}/${name}.png`, Buffer.from(data, "base64"));
};
await send("Page.navigate", { url: process.env.SITE ?? "http://127.0.0.1:8780/play/" });
const account = `${profile}.json`;
for (let i = 0; i < 80 && !await js("!!document.querySelector('.ks-lobby') || document.querySelectorAll('input').length > 2"); i++) await sleep(.3);
if (!await js("!!document.querySelector('.ks-lobby')")) {
  if (process.env.RAW !== "1") {
    let a = existsSync(account) ? JSON.parse(readFileSync(account)) : null; const fresh = !a;
    if (fresh) { const r = () => Math.random().toString(36).slice(2, 10); a = { name: "kc_" + r(), pass: r() + r(), nick: "对照" + r().slice(0, 4) }; writeFileSync(account, JSON.stringify(a)); await click(883, 554); await sleep(1); }
    await js(`(()=>{const v=${JSON.stringify(fresh ? [a.name, a.nick, a.pass, a.pass] : [a.name, a.pass])};[...document.querySelectorAll('input')].filter(i=>i.type!=='file').forEach((i,k)=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(i,v[k]);i.dispatchEvent(new Event('input',{bubbles:true}))})})()`);
    await click(715, fresh ? 624 : 554);
    for (let i = 0; i < 60 && !await js("!!document.querySelector('.ks-lobby')"); i++) await sleep(.3);
    if (fresh) { await sleep(3); await click(800, 730); await sleep(2); await click(800, 730); }
  }
}
for (const step of process.argv.slice(2)) {
  const at = step.indexOf(":"), name = step.slice(0, at), value = step.slice(at + 1);
  if (name === "wait") await sleep(+value);
  if (name === "click" || name === "move") await click(...value.split(",").map(Number), name);
  if (name === "menu" || name === "twice") await click(...value.split(",").map(Number), "click", name === "menu" ? "right" : "left", name === "twice" ? 2 : 1);
  if (name === "wheel") { const [x, y, dy] = value.split(",").map(Number); await send("Input.dispatchMouseEvent", { type: "mouseWheel", x, y, deltaX: 0, deltaY: dy }); }
  if (name === "shot") await shot(value);
  // As many pictures as the machine makes in that time.
  if (name === "film") { const [file, seconds] = value.split(","), until = Date.now() + seconds * 1000; for (let i = 0; Date.now() < until; i++) writeFileSync(`${OUT}/${file}-${String(i).padStart(3, "0")}.jpg`, Buffer.from((await send("Page.captureScreenshot", { format: "jpeg", quality: 88 })).data, "base64")); }
  if (name === "hide") await js(`window.__hide=${JSON.stringify(value ? value.split(";").map(r => r.split(",").map((v, i) => i < 4 ? +v : v)) : [])}`);
  if (name === "plate") { const [file, ...clip] = value.split(","); await plate(file, clip.length ? clip.map(Number) : null); }
  if (name === "sent") for (const [i, data] of (await js("window.__sent()")).entries()) writeFileSync(`${OUT}/${value}-${i}.png`, Buffer.from(data.split(",")[1], "base64"));
  // look:page/button,x,y,w,h   the button with the mouse on it and pressed (let go elsewhere, so nothing happens)
  if (name === "look") {
    const [file, x, y, w, h] = value.split(",").map((v, i) => i ? +v : v), [cx, cy] = [x + w / 2, y + h / 2];
    await click(cx, cy, "move"); await sleep(.25); await plate(`${file}-over`, [x, y, w, h]);
    await send("Input.dispatchMouseEvent", { type: "mousePressed", x: cx, y: cy, button: "left", clickCount: 1 }); await sleep(.15); await plate(`${file}-down`, [x, y, w, h]);
    await send("Input.dispatchMouseEvent", { type: "mouseMoved", x: 1100, y: 3, button: "left" }); await send("Input.dispatchMouseEvent", { type: "mouseReleased", x: 1100, y: 3, button: "left", clickCount: 1 }); await sleep(.1);
  }
  if (name === "press" || name === "release") { const [x, y] = value.split(",").map(Number); await send("Input.dispatchMouseEvent", { type: name === "press" ? "mousePressed" : "mouseReleased", x, y, button: "left", clickCount: 1 }); }
  if (name === "record") await record(value);
  if (name === "js") console.log(await js(value));
  if (name === "type") await send("Input.insertText", { text: value });
  if (name === "down" || name === "up" || name === "key") {
    const [key, ms] = value.split("*"), code = { ArrowUp: 38, ArrowLeft: 37, ArrowRight: 39, ArrowDown: 40, Enter: 13, Escape: 27, ShiftLeft: 16, ControlLeft: 17, Tab: 9, Space: 32 }[key] ?? key.charCodeAt(0);
    const p = { key: { ShiftLeft: "Shift", ControlLeft: "Control", Space: " " }[key] ?? key, code: key, windowsVirtualKeyCode: code, ...({ Enter: { text: "\r" }, Space: { text: " " } }[key] ?? {}) };
    if (name !== "up") await send("Input.dispatchKeyEvent", { type: "keyDown", ...p }); if (name === "key") await sleep((ms ?? 60) / 1000); if (name !== "down") await send("Input.dispatchKeyEvent", { type: "keyUp", ...p });
  }
}
clearTimeout(limit); await send("Browser.close").catch(() => 0); process.exit(0);
