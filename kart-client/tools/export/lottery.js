// 寻宝, 精品道具场 and BINGO2: the three stages as the web client's shop code lays them out on the original's 1920 x 1080 screen, the windows over them
// (兑换, 选择扭蛋, those of BINGO), and with ?part=films the scenes that move in them.
import { loadBmlShared } from "@game/ui/bml-canvas.ts";
import { loadBml, loadStrings, mapTree, nodeName, prepare } from "@game/ui/bml-kit.ts";
import { m4, sX, y9 } from "@game/generated/formats.js";
import { C8, fn, Iw, Rw, U1 } from "@game/generated/library.js";
import { windowData } from "@game/season/original.ts";
import { panelCamera, PlayPanels } from "@game/season/play-panel.ts";
import { attr, frameName, ShopLayout, shopColor, shopText, textAlignment, textButtonStyle, textRenderStyle } from "@game/shop/shop-original.ts";
import { frameVar, imageSeries, imageVar, loadLayoutArt } from "@game/shop/shop-assets.ts";
import { findIn, GACHA_ROOTS, loadLotteryStage, loadStageArt, TREASURE_ROOTS } from "@game/lottery/lottery-layout.ts";
import { TreasureHuntView } from "@game/lottery/treasure-hunt-view.ts";
import { GachaView } from "@game/lottery/gacha-view.ts";
import { loadBingoAssets } from "@game/lottery/bingo-view.ts";
import { bingoGrid, boardFolder, setsFolder } from "@game/lottery/bingo-dialogs.ts";
import { GACHA_GRID, gachaPickerDefinition, packWindowDefinition } from "@game/lottery/lottery-windows.ts";
import { LOTTERY_ICON_IMAGES, LOTTERY_ICON_ROOTS, RARITY_EFFECTS } from "@game/lottery/lottery-shell.ts";
import { cover } from "./art.js";
import { loadGame } from "./load.js";
import { layTrees, plain, post, spell } from "./trees.js";

const SCREEN = { x: 0, y: 0, width: 1920, height: 1080 }, common = "stage_/common";
const nobody = library => ({ root: document.body, library, api: {}, onClose() {}, session: { summary() {}, refresh: async () => {}, subscribe: () => () => {} } });
const said = map => plain([...map].filter(([, text]) => !/[\uac00-\ud7a3]/.test(text)));

/** The stages: a control's place, pictures, frame and words with what the web's styles make of them (shop-widgets.ts). */
async function stages(library) {
  const out = {}, sent = new Map(), frames = new Set();
  const send = async (id, name, art) => {
    const url = art.properties.get(imageVar(name))?.slice(5, -2);
    if (!url) return undefined;
    const body = await (await fetch(url)).blob(), look = new Uint8Array(await crypto.subtle.digest("SHA-1", await body.arrayBuffer())).join();
    const own = (sent.get(name) ?? look) === look ? name : `${id}.${name}`;
    if (!sent.has(own)) { sent.set(own, look); await post(`picture/w-${spell(own)}`, body); }
    return own;
  };
  const lay = async (id, root, art, strings, more = []) => {
    const layout = new ShopLayout(root, SCREEN), write = async node => {
      const push = node.name === "TextButton" ? textButtonStyle(node) : undefined, frame = push?.frameName ?? frameName(node), at = layout.rect(node), series = attr(node, "autoLoadImage"), texture = attr(node, "texture") ?? attr(node, "image");
      if (frame) frames.add(frame);
      const { size, face, stroke } = textRenderStyle(push?.states[0].textRender ?? attr(node, "textRender")), { align, valign } = textAlignment(node), text = shopText(attr(node, node.name === "CaptionWindow" ? "caption" : "text"));
      const colors = push ? push.states.map(state => state.textColor) : ["textColor", "overTextColor", "clickedTextColor", "disabledTextColor"].map(name => attr(node, name) === undefined ? null : shopColor(attr(node, name)));
      const one = { kind: node.name, name: attr(node, "name"), at: [at.x, at.y, at.width, at.height], frame, hidden: attr(node, "visible") === "false" || undefined, series: series ? await Promise.all(imageSeries(series).map(async name => await send(id, name, art) ?? null)) : undefined,
        picture: texture ? await send(id, texture, art) : undefined, color: !frame && !texture && attr(node, "color") ? shopColor(attr(node, "color")) : undefined, text: /[\uac00-\ud7a3]/.test(text) ? undefined : text || undefined, size, face: face === "bold" ? undefined : face, stroke: stroke ? 1 : undefined,
        align: `${align} ${valign}`, wrap: attr(node, "multiLine") === "true" || attr(node, "autoWrap") === "true" || undefined, colors: colors.some(Boolean) ? colors : undefined, rim: stroke ? push?.states[0].textColor2 ?? shopColor(attr(node, "textColor2"), "#000000") : undefined,
        shift: attr(node, "stringPos")?.trim().split(/\s+/).map(Number), turn: attr(node, "rotateY") === undefined ? undefined : Number(attr(node, "rotateY")) };
      const parts = [];
      for (const child of node.children) if (!["StringBag", "Skip"].includes(child.name)) parts.push(await write(child));
      if (parts.length) one.parts = parts;
      return one;
    };
    out[id] = { ...await write(root), strings: said(strings) };
    for (const name of more) if (!await send(id, name, art)) console.warn(id, name);
  };
  const icons = await loadLayoutArt(library, LOTTERY_ICON_ROOTS, LOTTERY_ICON_IMAGES);
  for (const name of LOTTERY_ICON_IMAGES) await send("icon", name, icons);

  const hunt = await loadLotteryStage(library, TREASURE_ROOTS, "stage_window@zz"), board = new TreasureHuntView(nobody(library), hunt).layoutWindow;
  const effects = [...Object.values(RARITY_EFFECTS).map(name => `아이템출현광원_${name}`), "확정아이템획득_bg", "확정아이템획득_링", "newgacha_slot_epic", "newgacha_LeftSlot_epic", "newgacha_check_01", "newgacha_check_02"];
  await lay("hunt", board, await loadStageArt(library, TREASURE_ROOTS, [board], effects), hunt.strings, effects);

  const gacha = await loadLotteryStage(library, GACHA_ROOTS, "stage_window@zz", ["limitedItemCard", "rewardStockCard"]), use = new GachaView(nobody(library), gacha).layoutWindow;
  const more = ["통합가챠BG_1920", "num", "labelbox_2"], art = await loadStageArt(library, GACHA_ROOTS, [use, ...gacha.parts.values()], more);
  await lay("gacha", use, art, gacha.strings, more);
  for (const [name, part] of gacha.parts) await lay(name, part, art, new Map());
  const arrows = ["왼쪽화살_01", "오른화살_01"], ways = await loadLayoutArt(library, ["stage_/shuffleGacha"], arrows);
  for (const name of arrows) await send("gacha", name, ways);

  const bingo = await loadBingoAssets(library);
  await lay("bingo", bingo.window, bingo.art, bingo.strings, ["nonum", "물음표", "조명_01", "조명_02", "조명_03", ...Array.from({ length: 50 }, (_, i) => [`White_${i + 1}`, `Red_${i + 1}`]).flat()]);
  return { out, frames };
}

const DIALOGS = { start: "startDialog", reward: "rewardDialog", mileage: "mileagePrizeDialog", alert: "lotteryAlertDialog", choose: "bingoGachaSetSelect@cn", info: "bingoGachaSetShowAllRewars@cn", select: "bingoGachaSetSelectAskStart@cn", warning: "bingoGachaSetStartWarning@cn", card: "bingoGachaSetSelectButton@cn" };

async function windows(library) {
  const { out, frames: used } = await stages(library), shared = await loadBmlShared(library, "KartSim Exported", []), trees = {}, more = {};
  const [frames, config] = await Promise.all(["frame", "config"].map(name => loadBml(library, "gui_/monocoque", name))), push = node => m4(node, config, frames);
  const closed = async (node, folder) => node.name === "CaptionWindow" && attr(node, "setCloseButton") ? C8(library, node, folder) : { ...node, children: await Promise.all(node.children.map(child => closed(child, folder))) };
  const window = async (name, definition, folder, roots, strings = new Map()) => { trees[name] = { root: prepare(library, await closed(definition, folder), roots), strings: new Map([...shared.strings, ...strings]), folders: roots, push }; };
  for (let rows = 1; rows <= 7; rows++) await window(`packs${rows}`, packWindowDefinition(Math.min(rows, 6), rows > 6), "dialog2_/buyAll", ["dialog2_/buyAll", "dialog2_/buyItem", common]);
  const picker = "dialog2_/eventMenuGachaMultiDialog", [dialog, card, words] = await Promise.all([loadBml(library, picker, "eventMenuGachaMultiDialog@zz"), loadBml(library, picker, "eventMenuGachaMultiButton@zz"), loadStrings(library, picker, "eventMenuGachaMultiDialog_stringBag")]);
  await window("picker", gachaPickerDefinition(dialog, card, GACHA_GRID.columns, GACHA_GRID.rows), picker, [picker, common], words);
  const data = {};
  for (const [name, file] of Object.entries(DIALOGS)) { const many = file.startsWith("bingoGachaSet"); data[name] = await windowData(library, `${many ? setsFolder : boardFolder}/${file}`, many ? "bingoGachaSetSelect_stringBag" : "bingoGacha_stringBag"); }
  for (const [name, { root, folder, strings }] of Object.entries(data)) {
    const grid = name === "choose" || name === "info" ? bingoGrid(root, data.card.root, 5) : undefined;
    trees[`bingo-${name}`] = { root: name === "card" ? { ...root, name: "ImageButton" } : grid?.root ?? root, strings: new Map([...shared.strings, ...strings]), folders: [folder, boardFolder, setsFolder, common] };
  }
  const laid = await layTrees(library, shared, trees, more, [...used, "Selectored", "BlackEdit", "DefaultTooltip", "DefaultTooltipNew", "DefaultFocusedButton"], true);
  for (const currency of ["cash", "lucci", "koin"]) await laid.file(`coin-${currency}`, `dialog2_/personalShop/img_${currency}.png`);
  await post("windows", JSON.stringify({ trees: { ...laid.trees, ...out }, frames: plain(laid.frames) }));
}

/**
 * A scene as pictures side by side, each with an empty pixel around it. The web client's own code draws it on black and on white, which tells how much of
 * the ground it covers; light that is only added covers as much as it shines.
 */
async function film(library, name, folder, panel, [width, height], length, step, shrink) {
  let changed = false, now = 1e6;
  const clock = performance.now.bind(performance), panels = new PlayPanels(library, () => { changed = true; }), rect = { x: 0, y: 0, width, height };
  const on = colour => { const g = new OffscreenCanvas(width, height).getContext("2d", { willReadFrequently: true }); g.colour = colour; return g; }, grounds = [on("black"), on("white")];
  const draw = () => { panels.begin(); return grounds.map(g => { g.fillStyle = g.colour; g.fillRect(0, 0, width, height); panels.show(g, folder, panel, rect); return g.getImageData(0, 0, width, height).data; }); };
  performance.now = () => now;
  draw();
  for (let i = 0; i < 200 && !changed; i++) await new Promise(done => setTimeout(done, 100));
  if (!changed) throw Error(`${name} did not load`);
  await new Promise(done => setTimeout(done, 1500));
  panels.begin(); panels.begin();
  const wide = Math.round(width * shrink), high = Math.round(height * shrink), one = new OffscreenCanvas(width, height), small = new OffscreenCanvas(wide, high), h = one.getContext("2d"), g = small.getContext("2d");
  g.imageSmoothingQuality = "high";
  let at = 0;
  for (let ms = 0; ms < length; ms += step, now += step) {
    const [dark, light] = draw(), made = new ImageData(width, height);
    for (let i = 0; i < dark.length; i += 4) {
      const cover = Math.max(255 - (light[i + 1] - dark[i + 1]), dark[i], dark[i + 1], dark[i + 2]);
      if (cover < 2) continue;
      for (let c = 0; c < 3; c++) made.data[i + c] = Math.min(255, dark[i + c] * 255 / cover);
      made.data[i + 3] = cover;
    }
    h.putImageData(made, 0, 0); g.clearRect(0, 0, wide, high); g.drawImage(one, 0, 0, wide, high);
    await post(`film/${name}-${String(at++).padStart(3, "0")}`, await small.convertToBlob({ type: "image/png" }));
  }
  performance.now = clock;
  panels.dispose();
  return { width, height, step, frames: at };
}

/** The scene behind the 精品道具场 as pieces that move, on a stage of 1600 x 900 (load of play-panel.ts). */
async function ground(library, query) {
  const folder = GACHA_ROOTS[0], source = findIn((await loadLotteryStage(library, GACHA_ROOTS, "stage_window@zz")).window, "bg1920"), width = 1600, height = 900;
  const node = { ...source, children: [], attributes: [...source.attributes.filter(({ name }) => !["name", "visible", "stop", "windowRect", "leftTopWH", "windowSize", "adjust", "align", "clearZBefore"].includes(name)),
    ...Object.entries({ name: "bg1920", visible: "true", stop: "false", windowRect: `0 0 ${width} ${height}`, clearZBefore: "true" }).map(([name, value]) => ({ name, value }))] };
  const [binding] = await sX(node, async scene => { const file = U1(library, [folder, common], scene, ".1s"); return { scene: y9(await file.bytes()), canonicalPath: file.canonicalPath ?? file.virtualPath ?? `${folder}/${scene}.1s` }; });
  const { view, projection } = panelCamera(binding, width, height), viewport = { x: 0, y: 0, width, height };
  const commands = [{ kind: "play-1s-panel", node, binding, view, projection, viewport, steps: ["clear-depth", "draw-scene"] }];
  const scene = await Rw(binding, library, { convertClientCoordinates: false }), runtime = new Iw(binding, scene, 0), overlay = new fn(new Map([[node, runtime]]));
  const length = runtime.state.durationMs;
  console.log(JSON.stringify({ length, loop: binding.loop, state: runtime.state, roots: scene.rootObjects?.length }));
  // The arrows at the title lie exactly as deep as the ground, which is drawn over them.
  const hidden = [];
  for (const root of scene.rootObjects) root.traverse(mesh => { if (mesh.isMesh && /^(Object00[1-6]|Plane026)_Geom$/.test(mesh.name)) hidden.push(mesh); });
  for (const mesh of hidden) mesh.removeFromParent();
  if (hidden.length !== 7) throw Error(`${hidden.length} arrows`);
  const odd = {}, made = await cover("ground", scene.rootObjects, (renderer, ms) => { renderer.clear(); overlay.update(commands, ms); overlay.render(renderer, width, height); }, Number(query.get("ms")) || length - 1, odd);
  await post("ground", JSON.stringify({ ...made, odd }));
}

/** The bar over a full line of BINGO2: the web client's frame of two rows, which its style draws out. */
async function bar(library) {
  const [, url] = /url\("(.*)"\)/.exec((await loadLayoutArt(library, [common], [], ["BlueGuage"])).properties.get(frameVar("BlueGuage", 0, "image")));
  await post("picture/w-line", await (await fetch(url)).blob());
}

async function films(library, query) {
  const about = {}, only = query.get("only")?.split(",");
  const gacha = (await loadLotteryStage(library, GACHA_ROOTS, "stage_window@zz")).window, bingo = (await loadBingoAssets(library)).window;
  const small = node => attr(node, "leftTopWH").split(" ").slice(2).map(Number);
  const mileage = (await windowData(library, `${boardFolder}/${DIALOGS.mileage}`, "bingoGacha_stringBag")).root.children.find(node => node.name === "Play1SPanel");
  const list = { mileage: [boardFolder, mileage, [512, 372], 4000, 40, 1], ground: [GACHA_ROOTS[0], findIn(gacha, "bg1920"), [1920, 1080], 8000, 100, 0.25], check: [boardFolder, findIn(bingo, "circleCheck"), small(findIn(bingo, "circleCheck")), 760, 40, 1], last: [boardFolder, findIn(bingo, "circleCheckSmall"), small(findIn(bingo, "circleCheckSmall")), 760, 40, 1] };
  for (const [name, [folder, panel, size, length, step, shrink]] of Object.entries(list)) if (!only || only.includes(name)) {
    about[name] = { ...await film(library, name, folder, panel, size, Number(query.get("ms")) || length, Number(query.get("step")) || step, Number(query.get("shrink")) || shrink), panel: Object.fromEntries(panel.attributes.map(({ name, value }) => [name, value])) };
  }
  await post("films", JSON.stringify(about));
}

try {
  const query = new URLSearchParams(location.search), { library } = await loadGame();
  if (query.get("part") === "films") await films(library, query); else if (query.get("part") === "ground") { await ground(library, query); await films(library, new URLSearchParams("only=mileage")); } else if (query.get("part") === "bar") await bar(library); else { await windows(library); await bar(library); }
  await post("done", "");
} catch (error) { await post("error", String(error?.stack ?? error)); }
