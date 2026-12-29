// Pictures and the film of the lobby's home page:  ?do=pictures | intro | localized
import { WebGLRenderer } from "three";
import { p2 } from "@game/generated/formats.js";
import art from "@game/ui/season-art.json";
import { loadTaskbarAssets } from "@game/ui/taskbar-assets.ts";
import { parseLevelTable } from "@game/ui/lobby-top-bar-assets.ts";
import { messengerTrayAlert } from "@game/ui/messenger-tray.ts";
import { Original, attr, named, nodeName } from "@game/season/original.ts";
import { ActionSceneView, loadActionScene } from "@game/story/mission-result-action.ts";
import { resolveLocalizedPngPath } from "@game/resources/localized-png.ts";
import { gameLocale, setGameLocale } from "@game/i18n/locale.ts";
import { controls } from "./localized-controls.js";
import { loadGame } from "./load.js";

const post = (name, body) => fetch(`/out/${name}`, { method: "POST", body });
const sheet = (width, height) => Object.assign(document.createElement("canvas"), { width, height });
const send = async (name, canvas, type = "image/png", quality) => post(`picture/${name}`, await new Promise(done => canvas.toBlob(done, type, quality)));

async function picture(library, path) {
  const file = library.canonicalCandidates(resolveLocalizedPngPath(library, path))[0];
  if (!file) return undefined;
  const image = await p2(await file.bytes()), canvas = sheet(image.width, image.height);
  canvas.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(image.pixels), image.width, image.height), 0, 0);
  return canvas;
}

async function first(library, folders, name) {
  for (const file of name.includes("@zz") ? [name.replace("@zz", "@cn"), name] : [name])
    for (const folder of folders) { const found = await picture(library, `${folder}/${file}.png`); if (found) return found; }
  throw Error(`no picture ${name}`);
}

const MENU = ["stage_/mainMenu", "stage_/common", "zeta_/cn/stage/mainMenu", "zeta_/cn_stage/mainMenu", "zeta_cn_stage_/mainMenu", "gui_/window/menu"];

async function navigation(library, about) {
  const events = { treasureHunt: "event_thg_0", gacha: "limitedGacha_0", bingo: "bingoGacha_0", online: "event_time_0", jackpot: "event_lucky_0", duel: "event_trackVS_",
    mix: "합성유도_@zz", pixel: "main_blockcatch_0", exchange: "event_exchange_0", attendance: "event_missioncheck_0", promise: "lobbybtn_dizniPromise_@zz",
    wish: "lobbybtn_dizniWish1_@zz", wishReady: "lobbybtn_dizniWish2_@zz" };
  for (const [id, series] of Object.entries(events))
    for (const [i, state] of ["", "-over", "-down"].entries())
      await send(`home-event-${id}${state}`, await first(library, MENU, series.replace(/(@zz)?$/, `${i + 1}$1`)));
  // The bar below, its buttons with their names.
  const tray = await loadTaskbarAssets(library);
  about.bar = tray.buttons.map(({ name, rect }) => ({ name, label: tray.labels.get(name) ?? name, at: [rect.x, rect.y, rect.width, rect.height] }));
  const bar = sheet(1600, 66), paint = bar.getContext("2d");
  paint.drawImage(tray.background.image, 0, 0);
  for (const [i, button] of tray.buttons.entries()) {
    const states = tray.images.get(button.node), { x, y, width, height } = button.rect;
    const put = (context, image, left, top) => context.drawImage(image.image, left + (width - image.width) / 2, top + (height - image.height) / 2);
    put(paint, states[0], x, y);
    for (const [at, state] of [[1, "over"], [2, "down"]]) {
      // The whole place anew: the state's picture may leave out what the first one has.
      const canvas = sheet(width, height), context = canvas.getContext("2d");
      context.drawImage(tray.background.image, -x, -y);
      put(context, states[at], 0, 0);
      await send(`home-bar${i}-${state}`, canvas);
    }
  }
  await send("home-bar", bar);
}

// The desktop export keeps the same controls and positions. Only the artwork changes.
async function localized({ library }) {
  const about = {};
  await navigation(library, about);
  await controls(library, send);
  const manifest = JSON.parse(await library.canonicalCandidates("locale_ui/manifest.json")[0].text());
  const folders = new Set(globalThis.languageFolders);
  about.files = [];
  for (const { canonicalPath: path, locale } of manifest.entries) {
    if (locale !== gameLocale() || !folders.has(path.slice(0, path.lastIndexOf("/")))) continue;
    const file = library.canonicalCandidates(resolveLocalizedPngPath(library, path))[0];
    if (!file) throw Error(`missing ${locale} picture ${path}`);
    await post(`file/${about.files.length}`, await file.bytes());
    about.files.push(path);
  }
  await post("home", JSON.stringify(about));
}

async function pictures({ library }) {
  const about = {};
  // What the season shows, with the times of the schedule.
  for (const [list, prefix] of [[art.promotions, "promo"], [art.popup, "popup"]]) {
    const names = [...new Set(list.map(entry => entry.name))];
    for (const [i, name] of names.entries()) await send(`home-${prefix}${i}`, await first(library, ["zeta_/cn/promote"], name));
    about[prefix] = list.filter(entry => entry.weight !== 0).map(entry => ({ from: entry.from, until: entry.until, picture: `home-${prefix}${names.indexOf(entry.name)}`, name: entry.name }));
  }
  // It shines through what is translucent in the room.
  about.still = art.loading.map(({ from, until }, i) => ({ from, until, picture: `home-still${i}` }));
  for (const [i, { normal }] of art.loading.entries()) await send(`home-still${i}`, await first(library, ["zeta_/cn/loading"], normal));
  const banners = ["블랙샤크 신 로딩페이지_1600", "스토커 신 로딩페이지_1600", "웨이브 신 로딩페이지_1600", "공동묘지페리_로딩페이지_1600"];
  for (const [i, name] of banners.entries()) await send(`home-banner${i}`, await first(library, ["zeta_/cn/loading"], name));
  await navigation(library, about);
  // The glove of every level, by the name the server tells.
  const table = parseLevelTable(await library.canonicalCandidates("etc_/level/leveltable@cn.xml")[0].text());
  about.gloves = [...new Set(table.map(row => row.glove))];
  for (const [i, glove] of about.gloves.entries()) await send(`home-glove${i}`, await picture(library, `etc_/level/${glove}.png`));
  for (const coin of ["cash", "lucci", "koin"]) await send(`home-coin-${coin}`, await picture(library, `dialog2_/personalShop/img_${coin}.png`));
  // The sign of an unread chat or a waiting friend request.
  const alert = messengerTrayAlert(library);
  while (!alert.badge()) await new Promise(done => setTimeout(done, 20));
  await send("home-alert", alert.badge());
  // Rows and gauge of the window 资源下载: left alone, with the mouse on it, chosen.
  const QUEST = ["dialog2_/questInfo2", "stage_/common"];
  for (const [name, file] of [["done", "완료"], ["part", "진행중"]])
    for (const [i, state] of [1, 2, 5].entries()) await send(`home-fetch-row-${name}${i}`, await first(library, QUEST, `btn_${file}_${state}`));
  for (const [name, file] of [["empty", "BG"], ["full", "On"]])
    for (const [off, end] of [["", ""], ["-off", "_비활성"]]) await send(`home-fetch-${name}${off}`, await first(library, QUEST, `img_questGage${file}${end}`));
  // The menu of the start button: its boxes, and its rows with their icons in each state.
  Object.defineProperty(window, "devicePixelRatio", { value: 2 });
  const root = document.body.appendChild(document.createElement("div"));
  root.style.cssText = "position:absolute;left:0;top:0;width:1600px;height:900px";
  let work = () => {};
  const u = await Original.load({ title: "", root, library, windows: { tray: "gui_/window/menu/tray@cn" }, folders: ["gui_/window/menu"], cancel() {}, paint: ui => work(ui) });
  const start = named(u.root("tray"), "startButton");
  const rows = start.children.flatMap(node => node.name === "Skip" ? node.children : []).filter(node => node.name === "Button");
  const { width, height } = u.c.layout(rows[0], { x: 0, y: 0, width: 1600, height: 900 });
  about.menu = { width, height, rows: rows.map(node => ({ name: nodeName(node), label: u.string("tray", attr(node, "text")?.match(/^#sb\(([^)]+)\)$/)?.[1] ?? "") || nodeName(node),
    text: (attr(node, "stringPos") ?? "0 0").split(" ").map(Number) })), title: u.string("tray", "goToMenu") };
  const snap = async (name, w, h, draw) => {
    // Its pictures are read while it is drawn.
    let before = "", missing;
    work = ui => { ui.ctx.clearRect(0, 0, 1600, 900); missing = draw(ui) === false; };
    for (let same = 0; same < 4;) { u.render(); const now = u.c.canvas.toDataURL(); same = now === before && !missing ? same + 1 : 0; before = now; await new Promise(done => setTimeout(done, 20)); }
    const out = sheet(w * 2, h * 2);
    out.getContext("2d").drawImage(u.c.canvas, 0, 0);
    await send(name, out);
  };
  for (const count of [3, 4, 5, 6, 7, 8, 9, 11])
    await snap(`home-menu-box${count}`, width + 16, count * height + 48, ui => ui.c.drawFrame("BlackCaptionWindow", 0, { x: 0, y: 0, width: width + 16, height: count * height + 48 }));
  // The plate of a short notice with one, two and three lines.
  for (const lines of [1, 2, 3]) await snap(`home-toast${lines}`, 640, 36 + lines * 26, ui => ui.c.drawFrame("BlackEdit", 0, { x: 0, y: 0, width: 640, height: 36 + lines * 26 }));
  for (const [i, node] of rows.entries())
    for (const state of [0, 1, 2, 3])
      await snap(`home-menu-row${i}-${state}`, width, height, ui => {
        ui.c.drawFrame(attr(node, "frame"), state, { x: 0, y: 0, width, height });
        const icon = ui.c.seriesSprite(attr(node, "iconSetRecur") + (attr(node, "iconInfix") ?? ""), state), [x, y] = (attr(node, "iconPos") ?? "0 0").split(" ").map(Number);
        if (!icon) return false;
        ui.ctx.drawImage(icon, x, y);
      });
  await post("home", JSON.stringify(about));
}

const number = (value, size) => Uint8Array.from({ length: size }, (_, i) => Math.floor(value / 256 ** (size - 1 - i)) % 256);
const text = value => new TextEncoder().encode(value);
const element = (id, ...parts) => { const body = new Blob(parts); return new Blob([number(id, Math.ceil(Math.log2(id) / 8)), number(1, 1), number(body.size, 7), body]); };

/** A WebM file of VP8 pictures. */
function webm(chunks, width, height, ms) {
  const clusters = [];
  for (const chunk of chunks) {
    if (chunk.key) clusters.push({ at: chunk.at, blocks: [element(0xe7, number(chunk.at, 4))] });
    const cluster = clusters.at(-1);
    cluster.blocks.push(element(0xa3, number(0x81, 1), number(chunk.at - cluster.at, 2), number(chunk.key ? 0x80 : 0, 1), chunk.data));
  }
  return new Blob([
    element(0x1a45dfa3, element(0x4286, number(1, 1)), element(0x42f7, number(1, 1)), element(0x42f2, number(4, 1)), element(0x42f3, number(8, 1)), element(0x4282, text("webm")), element(0x4287, number(2, 1)), element(0x4285, number(2, 1))),
    element(0x18538067,
      element(0x1549a966, element(0x2ad7b1, number(1e6, 4)), element(0x4489, new Uint8Array(new Float64Array([ms]).buffer).reverse()), element(0x4d80, text("kart-client")), element(0x5741, text("kart-client"))),
      element(0x1654ae6b, element(0xae, element(0xd7, number(1, 1)), element(0x73c5, number(1, 1)), element(0x83, number(1, 1)), element(0x86, text("V_VP8")), element(0xe0, element(0xb0, number(width, 2)), element(0xba, number(height, 2))))),
      ...clusters.map(({ blocks }) => element(0x1f43b675, ...blocks)))]);
}

/** Unity takes every film for one in the narrow range of BT.601, whatever the file says; what a browser records is in the full range of BT.709. */
function narrow({ data, width, height }) {
  const half = width / 2, size = width * height, out = new Uint8Array(size * 1.5);
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
    const at = (y * width + x) * 4, r = data[at] / 255, g = data[at + 1] / 255, b = data[at + 2] / 255;
    out[y * width + x] = 16.5 + 65.481 * r + 128.553 * g + 24.966 * b;
  }
  for (let y = 0; y < height; y += 2) for (let x = 0; x < width; x += 2) {
    const at = (y * width + x) * 4, down = at + width * 4, mean = part => (data[at + part] + data[at + 4 + part] + data[down + part] + data[down + 4 + part]) / 1020, r = mean(0), g = mean(1), b = mean(2), to = size + (y / 2) * half + x / 2;
    out[to] = 128.5 - 37.797 * r - 74.203 * g + 112 * b;
    out[to + size / 4] = 128.5 + 112 * r - 93.786 * g - 18.214 * b;
  }
  return out;
}

/** The film before the login, at its own speed however long the drawing takes. */
async function intro({ library }) {
  const clip = await loadActionScene(library, "zeta_/cn/logo/intro/bgIntro.1s", new Map(), { orthographic: true });
  const renderer = new WebGLRenderer({ antialias: true, preserveDrawingBuffer: true }), view = new ActionSceneView(), width = 1600, height = 900, RATE = 60;
  let order = 0;
  clip.model.scene.object.traverse(mesh => {
    if (!mesh.isMesh) return;
    mesh.renderOrder = order++;
    for (const material of [mesh.material].flat()) if (material.transparent) material.depthWrite = false;
  });
  renderer.setSize(width, height, false);
  clip.model.scene.reset(0);
  const canvas = sheet(width, height), context = canvas.getContext("2d", { willReadFrequently: true, alpha: false }), chunks = [];
  let broken;
  const encoder = new VideoEncoder({ error: error => broken = error, output: chunk => {
    const data = new Uint8Array(chunk.byteLength);
    chunk.copyTo(data);
    chunks.push({ key: chunk.type === "key", at: Math.round(chunk.timestamp / 1000), data });
  } });
  encoder.configure({ codec: "vp8", width, height, bitrate: 5e6, framerate: RATE, latencyMode: "quality" });
  for (let i = 0; i * 1000 / RATE < clip.durationMs; i++) {
    renderer.clear();
    view.draw(renderer, clip, Math.trunc(i * 1000 / RATE), { scale: 4 / 3 });
    context.fillRect(0, 0, width, height);
    context.drawImage(renderer.domElement, 0, 0);
    if (i % 120 === 0) await send(`home-intro-check${i / 2}`, canvas, "image/jpeg", 0.95);
    const frame = new VideoFrame(narrow(context.getImageData(0, 0, width, height)), { format: "I420", codedWidth: width, codedHeight: height, timestamp: i * 1e6 / RATE,
      colorSpace: { matrix: "smpte170m", primaries: "bt709", transfer: "iec61966-2-1", fullRange: false } });
    encoder.encode(frame, { keyFrame: i % RATE === 0 });
    frame.close();
    while (encoder.encodeQueueSize > 4 && !broken) await new Promise(done => setTimeout(done, 5));
    if (broken) throw broken;
  }
  await encoder.flush();
  await post("intro", webm(chunks, width, height, clip.durationMs));
  await post("length", `${clip.durationMs} ms, ${chunks.length} pictures`);
}

try {
  const query = new URLSearchParams(location.search);
  if (query.get("locale")) setGameLocale(query.get("locale"));
  const game = await loadGame();
  await { pictures, intro, localized }[query.get("do")](game);
  await post("done", "");
} catch (error) { await post("error", String(error?.stack ?? error)); }
