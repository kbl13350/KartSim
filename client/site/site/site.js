// The web site's few moving parts. Everything on the page can be read and used without them, in Chinese.
import { texts } from "./texts.js";

const $ = (name, from = document) => from.querySelector(`[data-${name}]`);

// ---- the language, chosen by language.js before anything was shown

const page = document.documentElement, column = { en: 0, ko: 1 }[page.lang];

/** A Chinese text of the page in its language, with the values for its {places}. */
function say(source, values = {}) {
  const text = column === undefined ? source : texts[source]?.[column] ?? source;
  return text.replace(/\{(\w+)\}/g, (place, name) => values[name] ?? place);
}

if (column !== undefined) {
  const words = document.createTreeWalker(page, NodeFilter.SHOW_TEXT);
  while (words.nextNode()) {
    const source = words.currentNode.data.trim();
    if (Object.hasOwn(texts, source)) words.currentNode.data = say(source);
  }
  for (const name of ["alt", "aria-label", "content"])
    for (const element of document.querySelectorAll(`[${name}]`)) element.setAttribute(name, say(element.getAttribute(name)));
}
page.classList.remove("translating");

const picker = $("language");
picker.value = page.lang;
picker.addEventListener("change", () => {
  const address = new URL(location.href);
  address.searchParams.delete("lang");
  // The game reads the same choice (client/src/i18n/locale.ts).
  try { localStorage.setItem("kartsim.language", picker.value); } catch { address.searchParams.set("lang", picker.value); }
  history.replaceState(null, "", address);
  location.reload();
});

// ---- the film and the keys that were down while it was driven

// Recorded with the film: [second, KartKeys bits] at every change, and the speed every 0.2 s.
const run = {"keys":[[0.0,0],[2.17,9],[2.2,89],[2.27,25],[2.3,21],[2.33,81],[2.4,65],[2.47,13],[2.5,65],[2.53,33],[2.57,29],[2.6,41],[2.63,113],[2.67,13],[2.7,77],[2.73,89],[2.9,53],[2.93,81],[2.97,69],[3.0,85],[3.1,100],[3.13,117],[3.17,68],[3.23,84],[3.27,68],[3.3,4],[3.33,68],[3.53,4],[3.57,68],[3.63,69],[3.67,5],[3.7,68],[3.77,69],[3.8,53],[3.83,117],[3.9,101],[3.93,69],[3.97,65],[4.0,53],[4.03,121],[4.1,57],[4.13,73],[4.17,41],[4.2,121],[4.27,57],[4.3,125],[4.33,49],[4.37,57],[4.4,89],[4.5,57],[4.53,25],[4.6,101],[4.63,97],[4.67,33],[4.7,113],[4.73,57],[4.77,49],[4.8,117],[4.83,125],[4.87,17],[4.9,93],[4.93,125],[5.0,41],[5.03,73],[5.1,89],[5.17,85],[5.2,17],[5.23,121],[5.3,117],[5.33,85],[5.4,65],[5.43,81],[5.47,97],[5.5,65],[5.53,97],[5.63,121],[5.73,89],[5.8,85],[5.83,69],[5.87,65],[5.9,69],[5.93,1],[5.97,81],[6.0,73],[6.03,5],[6.07,1],[6.1,65],[6.13,69],[6.2,65],[6.23,73],[6.33,9],[6.4,73],[6.43,9],[6.6,73],[6.63,9],[6.77,65],[6.8,73],[6.87,5],[6.9,101],[6.93,69],[7.03,101],[7.1,69],[7.2,101],[7.23,84],[7.27,5],[7.3,21],[7.4,53],[7.5,33],[7.53,53],[7.57,17],[7.6,81],[7.7,113],[7.73,17],[7.8,57],[7.83,33],[7.87,49],[7.9,113],[7.93,97],[8.07,101],[8.1,69],[8.13,97],[8.17,85],[8.2,65],[8.23,77],[8.27,65],[8.37,69],[8.47,53],[8.5,117],[8.53,89],[8.57,85],[8.6,101],[8.63,17],[8.67,1],[8.7,57],[8.73,121],[8.77,117],[8.87,69],[8.9,81],[8.93,65],[9.0,1],[9.03,73],[9.07,65],[9.1,69],[9.23,73],[9.3,5],[9.43,37],[9.47,33],[9.57,1],[9.67,33],[9.7,1],[9.93,53],[9.97,21],[10.0,53],[10.03,49],[10.07,85],[10.1,93],[10.13,57],[10.17,25],[10.2,57],[10.23,5],[10.27,21],[10.3,93],[10.33,25],[10.37,5],[10.57,9],[10.6,5],[10.63,37],[10.77,65],[10.8,73],[10.87,105],[10.9,97],[10.93,105],[11.0,73],[11.07,105],[11.13,73],[11.2,105],[11.27,73],[11.3,57],[11.33,121],[11.53,89],[11.6,57],[11.63,121],[11.77,89],[11.8,73],[11.83,33],[11.87,105],[11.9,121],[11.93,57],[11.97,121],[12.0,41],[12.07,105],[12.1,97],[12.13,117],[12.2,21],[12.3,85],[12.33,29],[12.4,21],[12.43,5],[12.57,37],[12.63,41],[12.67,33],[12.73,45],[12.77,109],[12.8,101],[12.9,97],[12.93,45],[12.97,101],[13.03,65],[13.07,33],[13.13,41],[13.17,101],[13.2,41],[13.23,109],[13.27,97],[13.3,41],[13.33,33],[13.37,101],[13.43,41],[13.6,109],[13.63,41],[13.67,9],[13.8,41],[13.83,9],[13.87,41],[13.9,105],[14.03,109],[14.07,41],[14.1,105],[14.13,97],[14.17,45],[14.2,5],[14.23,101],[14.53,69],[14.6,101],[14.63,117],[14.7,53],[14.77,49],[14.8,57],[14.83,121],[14.87,57],[14.9,25],[14.93,57],[14.97,121],[15.1,105],[15.17,97],[15.23,69],[15.27,37],[15.33,85],[15.37,37],[15.43,5],[15.5,1],[15.53,5],[15.57,37],[15.6,21],[15.73,53],[15.77,21],[15.8,85],[15.83,61]],"speed":[0,0,0,0,0,0,0,0,0,0,0,161,191,216,237,229,214,194,181,174,192,211,214,221,226,233,241,249,254,257,257,269,280,288,292,294,298,290,287,286,285,281,276,272,275,282,289,299,310,315,311,295,283,276,270,265,267,266,265,267,269,269,265,256,248,244,246,252,261,269,275,276,280,267,255,243,242,242,239,231]};

const film = $("film"), still = $("still"), caps = [...document.querySelectorAll("[data-key]")], dial = $("speed");
let shown = -1, frame = 0;

function present() {
  const now = film.currentTime;
  let low = 0, high = run.keys.length - 1;
  while (low < high) { const middle = (low + high + 1) >> 1; if (run.keys[middle][0] <= now) low = middle; else high = middle - 1; }
  const keys = run.keys[low][1];
  if (keys !== shown) { shown = keys; for (const cap of caps) cap.classList.toggle("down", (keys & cap.dataset.key) !== 0); }
  const at = Math.min(now / 0.2, run.speed.length - 1), from = Math.floor(at);
  dial.textContent = Math.round(run.speed[from] + ((run.speed[from + 1] ?? run.speed[from]) - run.speed[from]) * (at - from));
  if (!film.paused) frame = requestAnimationFrame(present);
}

function startFilm() {
  if (!film.src) film.src = matchMedia("(max-width: 760px)").matches ? film.dataset.small : film.dataset.wide;
  film.play().catch(() => { if (film.paused) still.textContent = say("播放画面"); });  // not allowed here: the picture stays, and so does the button
  still.hidden = false;
}

film.addEventListener("playing", () => { film.parentElement.classList.add("playing"); still.textContent = say("暂停画面"); cancelAnimationFrame(frame); frame = requestAnimationFrame(present); });
film.addEventListener("pause", () => { still.textContent = say("播放画面"); });
let stopped = matchMedia("(prefers-reduced-motion: reduce)").matches || navigator.connection?.saveData === true;
still.addEventListener("click", () => { stopped = !film.paused; if (stopped) film.pause(); else startFilm(); });
if (stopped) { still.hidden = false; still.textContent = say("播放画面"); }
let seen = false;
const begin = () => { if (seen && !stopped) startFilm(); };
new IntersectionObserver(([entry]) => {
  seen = entry.isIntersecting;
  if (!seen) film.pause();
  else if (document.readyState === "complete") begin();
  else addEventListener("load", begin, { once: true });
}).observe(film);

const top = $("top"), mark = () => top.classList.toggle("on", scrollY > innerHeight * 0.6);
addEventListener("scroll", mark, { passive: true });
mark();

// ---- the tracks

const strip = $("strip"), back = $("back"), next = $("next");
const turn = (way) => strip.scrollBy({ left: way * (strip.firstElementChild.offsetWidth + 22), behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
back.addEventListener("click", () => turn(-1));
next.addEventListener("click", () => turn(1));
const ends = () => { back.disabled = strip.scrollLeft < 8; next.disabled = strip.scrollLeft + strip.clientWidth > strip.scrollWidth - 8; };
strip.addEventListener("scroll", ends, { passive: true });
addEventListener("resize", ends);
ends();

// ---- the downloads

const agent = navigator.userAgent, platform = navigator.userAgentData?.platform || navigator.platform || "";
const device = /Android/i.test(agent) ? "android"
  : /iPhone|iPad|iPod/i.test(agent) || /^(?:iOS|iPadOS)$/i.test(platform) || /mac/i.test(platform) && navigator.maxTouchPoints > 1 ? "ios"
  : /mac/i.test(platform) ? "macos" : /Win/.test(platform) ? "windows" : null;
const offers = { macos: "下载 Mac 客户端", android: "下载安卓客户端", windows: "下载 Windows 客户端", ios: "下载 iOS 客户端" };

/** The answer of the server's own files or services; null when there is none (or the page of something else). */
async function read(path) {
  try {
    const answer = await fetch(path, { cache: "no-cache", signal: AbortSignal.timeout?.(8000) });
    return answer.ok ? await answer.json() : null;
  } catch { return null; }
}

const chips = { "macos arm64": "Apple 芯片（M1 起）", "android arm64-v8a": "64 位手机和平板", "windows x64": "64 位" };
const packageExtensions = { macos: "zip", windows: "zip", android: "apk", ios: "ipa" };
// The manifest stays on the site. Open /?download=origin#download to use its local copies.
const downloadHost = location.origin === "https://kartweb.app" && new URLSearchParams(location.search).get("download") !== "origin"
  ? "https://kartweb.org" : "";
const release = await read("/download/latest.json");
const packages = release?.packages && typeof release.packages === "object" ? release.packages : {};
for (const row of document.querySelectorAll("[data-platform]")) {
  const get = $("get", row);
  if (!get) continue;
  const file = packages[row.dataset.platform];
  const name = file?.file;
  if (typeof name !== "string" || !/^\w[\w.-]*$/.test(name) || name.includes("..") ||
      !name.endsWith(`.${packageExtensions[row.dataset.platform]}`)) {
    get.textContent = say("暂时无法下载");
    continue;
  }
  const link = document.createElement("a");
  link.className = "button";
  link.href = `${downloadHost}/download/${name}`;
  const signing = $("user-signing", row);
  if (signing) {
    signing.hidden = file.signing != null && file.signing !== "user";
    if (!signing.hidden) link.setAttribute("aria-describedby", signing.id);
  }
  link.textContent = row.dataset.platform === "ios" ? say("下载 IPA") : say("下载");
  link.setAttribute("aria-label", say("下载 {name} 客户端", { name: row.querySelector("h3").textContent }));
  get.replaceWith(link);
  if (typeof file.requires === "string") {
    const system = file.requires.replace(/^(macOS \d+)\.0$/, "$1"), chip = chips[`${row.dataset.platform} ${file.arch}`];
    $("needs", row).textContent = chip ? say("{system} 或更新，{chip}", { system, chip: say(chip) }) : say("{system} 或更新", { system });
  }
  if (row.dataset.platform === device) {
    row.classList.add("yours");
    row.querySelector("h3").dataset.yours = say("你的设备");
    $("client").textContent = say(offers[device] ?? "下载客户端");
  }
  if (file.bytes > 0) $("size", row).textContent = `${Math.round(file.bytes / 1e6)} MB`;
  if (/^[0-9a-f]{64}$/.test(file.sha256)) { $("sum", row).textContent = `SHA-256 ${file.sha256}`; $("sum", row).hidden = false; }
}
if (Object.keys(packages).length && typeof release.version === "string") {
  const day = /^(\d{4})-(\d\d)-(\d\d)$/.exec(release.released ?? "");
  $("version").textContent = day
    ? say("客户端版本 {version}，{day}发布", { version: release.version,
      day: new Intl.DateTimeFormat(page.lang, { dateStyle: "long", timeZone: "UTC" }).format(Date.UTC(day[1], day[2] - 1, day[3])) })
    : say("客户端版本 {version}", { version: release.version });
  $("version").hidden = false;
}

// ---- who is there

const servers = (await read("/multiplayer/game-servers"))?.servers;
if (Array.isArray(servers) && servers.length) {
  const players = servers.reduce((sum, server) => sum + (Number.isInteger(server.players) ? server.players : 0), 0);
  $("live").textContent = players > 0 ? say("现在有 {count} 人在线", { count: players }) : say("服务器开着，等你来开第一局");
  $("live").hidden = false;
}
