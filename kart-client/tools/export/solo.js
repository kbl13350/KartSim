// The pictures and words of the single player pages, painted with the web client's own code: today's backdrops and
// promotions, the track picker's parts, the settings window's pages and parts. Texts are written twice the size.
import { p2, s2, T } from "@game/generated/formats.js";
import { _7 as TrackPicker, oy as Settings } from "@game/generated/ui.js";
import { _P as defaults, Br as keys, ut as actions, SP as keyName, CP as keyAllowed, xP as scanCode, sa0 as padName, Di as speedChoices, VP as speedName, Qd as versions } from "@game/generated/world.js";
import { MainMenuView, loadMainMenuAssets } from "@game/ui/main-menu-view.ts";
import art from "@game/ui/season-art.json";
import { resolveLocalizedPngPath } from "@game/resources/localized-png.ts";
import { trackPickerThemesForTracks } from "@game/ui/track-picker-window-assets.ts";
import { raceWindow } from "@game/ui/race-loading-window.ts";
import { itemModelNames } from "@game/menus/item-icons.ts";
import { SHOP_PREVIEW_CATEGORIES, createItemPictures } from "@game/timeattack/shop-preview.ts";
import { setGameLocale, gameLocale } from "@game/i18n/locale.ts";
import { loadGame } from "./load.js";

const about = {}, SCALE = 2, pads = defaults.gamepadMap;
const sheet = (width, height) => Object.assign(document.createElement("canvas"), { width, height });
const send = async (name, canvas) => fetch(`/out/picture/${name}`, { method: "POST", body: await new Promise(done => canvas.toBlob(done, "image/png")) });

/** What `draw` paints inside the box, twice the size. */
async function painted(name, [x, y, width, height], draw) {
  const canvas = sheet(width * SCALE, height * SCALE), context = canvas.getContext("2d");
  context.scale(SCALE, SCALE);
  context.translate(-x, -y);
  context.imageSmoothingQuality = "high";
  draw(context);
  await send(name, canvas);
}

/** Frames keep their edges of one pixel sharp when they are painted twice the size. */
const sharp = dependencies => ({ ...dependencies, paintFrame(context, ...rest) { context.imageSmoothingEnabled = false; dependencies.paintFrame(context, ...rest); context.imageSmoothingEnabled = true; } });

async function picture(library, path) {
  const file = library.canonicalCandidates(resolveLocalizedPngPath(library, path))[0];
  if (!file) throw Error(`no picture ${path}`);
  const image = await p2(await file.bytes()), canvas = sheet(image.width, image.height);
  canvas.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(image.pixels), image.width, image.height), 0, 0);
  return canvas;
}

async function season(library) {
  const list = (rows, prefix) => { const names = [...new Set(rows.map(row => row.name))]; return { names, rows: rows.map(row => ({ from: row.from, until: row.until, picture: `${prefix}${names.indexOf(row.name)}` })) }; };
  const loading = list(art.loading.map(row => ({ ...row, name: row.normal })), "backdrop"), promotions = list(art.promotions.filter(row => row.weight > 0), "promotion");
  for (const [i, name] of loading.names.entries()) await send(`season-backdrop${i}`, await picture(library, `zeta_/cn/loading/${name}.png`));
  for (const [i, name] of promotions.names.entries()) await send(`season-promotion${i}`, await picture(library, `zeta_/cn/promote/${name}.png`));
  for (const [i, name] of ["블랙샤크 신 로딩페이지_1600", "스토커 신 로딩페이지_1600", "웨이브 신 로딩페이지_1600", "공동묘지페리_로딩페이지_1600"].entries()) await send(`season-banner${i}`, await picture(library, `zeta_/cn/loading/${name}.png`));
  const words = sheet(1600 * SCALE, 900 * SCALE);
  (await raceWindow(library))(words.getContext("2d"));
  await send("season-loading", words);
  about.season = { backdrops: loading.rows, promotions: promotions.rows };
}

async function picker(library) {
  const groups = await library.timeAttackRandomTrackGroups(), names = await library.timeAttackRandomTrackNames(), tracks = await library.timeAttackTrackCatalog();
  const dependencies = sharp(TrackPicker.dependencies), { assets, randomAvailable, randomError } = await dependencies.loadAssets(library, groups, true);
  if (!randomAvailable) throw randomError;
  const states = async (name, images) => { for (const [i, image] of images.entries()) await send(`${name}${i}`, image.image); };
  await send("picker-main", assets.main.image);
  await states("picker-theme", assets.themeButton);
  await states("picker-theme-chosen", assets.selectedThemeButton);
  await states("picker-star", assets.favoriteButton);
  await states("picker-star-chosen", assets.selectedFavoriteButton);
  await states("picker-card", assets.cardFrame);
  await states("picker-mark", assets.favoriteMark);
  await states("picker-radio", assets.randomRadioButton);
  await states("picker-close", assets.closeButton);
  for (const [name, image] of Object.entries({ chosen: assets.selectedCard, difficulty: assets.difficultyLabel, bars: assets.difficulty, reverse: assets.reverseStamp, duel: assets.duelMark,
    list: assets.randomDescriptionBackground, "list-title": assets.randomDescriptionTitle })) await send(`picker-${name}`, image.image);
  const frame = (name, frame, source, width, height) => painted(name, [0, 0, width, height], context => dependencies.paintFrame(context, frame, source.image, { x: 0, y: 0, width, height }));
  for (const [i, check] of assets.checkFrames.entries()) await frame(`picker-check${i}`, check, assets.frame, 20, 20);
  about.ink = {};
  for (const name of ["confirm", "cancel"]) for (const [i, state] of assets.buttons.get(name).style.states.entries()) {
    await frame(`picker-${name}${i}`, state.frame, assets.textButtonFrame, 146, 48);
    (about.ink[name] ??= []).push([state.textRender, state.textColor]);
  }
  const bar = assets.scrollbars.get("thumbListBar");
  await frame("picker-bar", bar.areaFrame, assets.frame, 12, 40);
  for (const i of [2, 3]) await frame(`picker-thumb${i}`, bar.buttonFrames[i], assets.frame, 12, 40);
  about.minimum = [...assets.scrollbars.values()].map(skin => skin.minButtonHeight);
  const cards = [...assets.randomCards.keys()];
  for (const [i, token] of cards.entries()) await send(`picker-random${i}`, assets.randomCards.get(token).image);
  const themes = trackPickerThemesForTracks(assets.themes, tracks, assets.supplementalThemes);
  for (const [i, theme] of themes.entries()) await send(`picker-icon${i}`, theme.icon.image);
  about.themes = themes.map(theme => ({ id: theme.id, title: theme.title }));
  about.groups = groups.map(group => ({ id: group.id, type: group.randomType, item: group.gameType === "item", level: group.level, card: cards.indexOf(group.cardToken), token: group.cardToken, tracks: group.trackIds,
    shown: (group.displayTrackIds ?? group.trackIds).map(id => names.get(id) ?? tracks.find(track => track.id === id)?.title ?? id) }));
  about.said = Object.fromEntries(["AddFavoriteTrack", "DeleteFavoriteTrack", "AddFavoriteTrackError2", "notice", "fvrTrack_helpstring"].map(name => [name, assets.strings.get(name)]));
  // The notice, as it stands with one line.
  const notice = assets.notice, layout = dependencies.noticeLayout(notice.definition, notice.frame);
  await painted("picker-notice", [layout.window.x, layout.window.y, layout.window.width, layout.window.height], context => dependencies.paintNotice(context, notice, layout, assets.strings.get("notice"), [], TrackPicker.family ?? "P3528 Source Han Sans CN Track Select"));
  about.notice = Object.fromEntries(["window", "message", "icon"].map(name => [name, [layout[name].x, layout[name].y, layout[name].width, layout[name].height]]));
}

async function settings(library) {
  Object.defineProperty(window, "devicePixelRatio", { value: SCALE, configurable: true });
  document.body.style.margin = 0;
  const root = Object.assign(document.createElement("div"), { style: "position:relative;width:1600px;height:900px" });
  document.body.append(root);
  const calls = { onPreview() {}, onConfirm() {}, onCancel() {}, onActivate() {}, onResources() {} };
  const page = await Settings.load({ library, root, initial: { ...defaults, keyMap: { ...keys }, gamepadMap: { ...pads } }, initialSpeed: 7, ...calls });
  const dependencies = page.dependencies = sharp(page.dependencies), { assets } = page, tabs = dependencies.tabs, fill = page.context.fillRect;
  // The native client keeps the original one-line key error and the same fixed button coordinates.
  if (gameLocale() !== "zh-CN") {
    assets.strings.set("invalidKey", gameLocale() === "ko" ? "이 키는 조작 키로 지정할 수 없습니다." : "This key cannot be used for driving.");
    for (const [key, text] of assets.strings) if (text === "Windowed mode (F11)") assets.strings.set(key, "Window mode (F11)");
  }
  page.context.fillRect = function (x, y, width, height) { if (width < 1600) fill.call(this, x, y, width, height); };  // without the shade over the page
  await new Promise(done => setTimeout(done, 300));
  const places = {}, shown = () => Object.fromEntries([...page.controls].filter(([, control]) => page.renderedControls.has(control)).map(([id, control]) => [id, [parseFloat(control.style.left) * 16, parseFloat(control.style.top) * 9, parseFloat(control.style.width) * 16, parseFloat(control.style.height) * 9].map(v => Math.round(v * 100) / 100)]));
  // The live things are left out: check marks, buttons that light up, sliders, lists.
  const live = ["drawCheck", "drawRadio", "drawCombo", "drawVolume", "drawImageButton", "drawKeyScroll", "drawKeyEdit"], own = {};
  const frames = {}, note = kind => function (...rest) { const box = rest.find(each => each?.width !== undefined); frames[`${kind}:${rest[0].name ? T(rest[0], "name") ?? "" : ""}`] = [box.x, box.y, box.width, box.height]; return own[kind].apply(this, rest); };
  for (const name of [...live, "drawButton", "drawLabel"]) { own[name] = page[name]; }
  about.settings = {};
  for (const [i, tab] of tabs.entries()) {
    page.tab = tab;
    for (const name of [...live, "drawButton"]) page[name] = note(name);
    for (const key of Object.keys(frames)) delete frames[key];
    try { page.render(); } catch { /* the web client has no fourth page: its window stays empty */ }
    places[i] = { controls: shown(), frames: { ...frames } };
    await send(`settings-full${i}`, page.canvas);
    for (const name of live) page[name] = name === "drawCheck" || name === "drawRadio" ? function (node, rectangle, owner) { page.button(T(node, "name"), "", rectangle, true, () => {}); } : function () {};
    page.drawButton = function (node, rectangle) { if (tabs.includes(T(node, "name"))) own.drawButton.call(this, node, rectangle); };
    try { page.render(); } catch { /* as above */ }
    await send(`settings-page${i}`, page.canvas);
    if (i === 2) {
      for (let step = 0; step < 5; step++) page.keyScroll.wheel(1, 30, true);
      page.render();
      await send("settings-page-low", page.canvas);
      about.settings.low = page.keyScroll.contentOffset;
    }
  }
  for (const name of [...live, "drawButton"]) page[name] = own[name];
  about.settings.places = places;
  // The sample picture as it is with 加速模糊效果.
  page.tab = tabs[0];
  const sharpDraft = page.draft, panel = page.drawPanel;
  let blurAt;
  page.draft = { ...sharpDraft, boostBlur: true };
  page.drawPanel = function (node, rectangle) { if (T(node, "name") === "imgBoostBlurOn") blurAt = [rectangle.x, rectangle.y, rectangle.width, rectangle.height]; panel.call(this, node, rectangle); };
  page.render();
  await painted("settings-blur", about.settings.blur = blurAt, context => context.drawImage(page.canvas, 0, 0, 1600, 900));
  page.draft = sharpDraft; page.drawPanel = panel;
  // Buttons in their three states, with their words.
  const look = async (tab, id, node) => {
    page.tab = tab;
    page.render();
    const place = shown()[id];
    if (!place) throw Error(`no control ${id}: ${Object.keys(shown())}`);
    for (const [state, [hovered, pressed]] of [["", []], ["-over", [id]], ["-down", [id, id]]].map(([name, pair]) => [name, pair])) {
      page.hovered = hovered; page.pressed = pressed;
      page.render();
      await painted(`settings-${node ?? id}${state}`, place, context => context.drawImage(page.canvas, 0, 0, 1600, 900));
    }
    page.hovered = page.pressed = undefined;
  };
  for (const id of ["ok", "cancel", "defaultGraphic", "defaultSound"]) await look(tabs[0], id);
  await look(tabs[0], "bgmVolume--1", "less");
  await look(tabs[0], "bgmVolume-1", "more");
  await look(tabs[0], [...page.controls.keys()].find(id => id.startsWith("close-")), "close");
  await look(tabs[1], "openResources");
  for (const [i, tab] of tabs.entries()) await look(tabs[i ? 0 : 1], tab, `tab${i}`);
  await look(tabs[2], "defaultKeyMap");
  const at = (name, frame, width, height) => painted(`settings-${name}`, [0, 0, width, height], context => dependencies.paintFrame(context, frame, assets.images.get(frame.texture).image, { x: 0, y: 0, width, height }));
  for (const i of [0, 1]) await at(`check${i}`, assets.frames.get("DefaultCheckButton")[i], 20, 20);
  await at("edit", assets.frames.get("DefaultEdit")[0], 60, 26);
  for (const i of [1, 2]) await at(`row${i}`, assets.frames.get("SelectBtn")[i], 60, 21);
  await at("track", assets.frames.get("NewHorizonScrollArea")[0], 182, 14);
  for (const i of [2, 3]) await at(`thumb${i}`, assets.frames.get("NewHorizonScrollButton")[i], 8, 20);
  await send("settings-gauge", assets.images.get("setting_gaugeBar").image);
  await at("bar", assets.keymapScrollbar.areaFrame, 12, 40);
  for (const i of [2, 3]) await at(`bar-thumb${i}`, assets.keymapScrollbar.buttonFrames[i], 12, 40);
  about.settings.minimum = assets.keymapScrollbar.minButtonHeight;
  for (const [name, image] of assets.images) if (/^(btn_radio|kick)_/.test(name)) await send(`settings-image-${name}`, image.image);
  about.settings.images = [...assets.images.keys()];
  // The message about a key that is refused.
  for (const kind of ["invalidKey", "alreadyUsedKey"]) {
    page.keyError = undefined; page.tab = tabs[2]; page.showKeyError(kind);
    page.context.clearRect(0, 0, 1600, 900);
    page.drawNode(assets.keyMessageBox, { x: 0, y: 0, width: 1600, height: 900 });
    await send(`settings-refused-${kind}`, page.canvas);
    about.settings.refused = shown().okButton;
  }
  page.keyError = undefined;
  about.settings.words = Object.fromEntries(["invalidKey", "alreadyUsedKey", "defaultBgm", "windowed", "fullscreen"].map(key => [key, assets.strings.get(key)]));
  about.settings.keys = actions.map(({ index, defaultKeyCode }) => ({ index, code: defaultKeyCode, pad: pads[index], title: page.keyActionLabel(index) }));
  about.settings.names = Array.from({ length: 256 }, (_, code) => keyAllowed(code) || keyName(code) ? { code, name: keyName(code), allowed: keyAllowed(code) } : null).filter(Boolean);
  about.settings.scan = Object.fromEntries(["KeyA", "KeyB", "KeyC", "KeyD", "KeyE", "KeyF", "KeyG", "KeyH", "KeyI", "KeyJ", "KeyK", "KeyL", "KeyM", "KeyN", "KeyO", "KeyP", "KeyQ", "KeyR", "KeyS", "KeyT", "KeyU", "KeyV", "KeyW", "KeyX", "KeyY", "KeyZ",
    ...Array.from({ length: 10 }, (_, i) => `Digit${i}`), ...Array.from({ length: 10 }, (_, i) => `Numpad${i}`), "NumpadAdd", "NumpadSubtract", "NumpadMultiply", "NumpadDivide", "NumpadDecimal", "NumpadEnter", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
    "ShiftLeft", "ShiftRight", "ControlLeft", "ControlRight", "AltLeft", "AltRight", "Space", "Enter", "Escape", "Tab", "Backspace", "CapsLock", "Minus", "Equal", "BracketLeft", "BracketRight", "Semicolon", "Quote", "Backquote", "Backslash", "Comma", "Period", "Slash",
    "Insert", "Delete", "Home", "End", "PageUp", "PageDown", ...Array.from({ length: 12 }, (_, i) => `F${i + 1}`)].map(code => [code, scanCode(code)]));
  about.settings.pads = Array.from({ length: 40 }, (_, i) => padName(i));
  about.settings.speeds = Object.fromEntries(versions.map(version => [version, speedChoices(version).map(choice => ({ speed: choice.speed, name: dependencies.channelText(choice, value => page.text(value)), available: choice.available }))]));
  about.settings.defaults = defaults;
  about.settings.hint = page.speedChannelHint();
}

/** All pictures of the ready page and what its rows for goals look like. */
async function ready(library) {
  const files = library.files.filter(file => /^stage_\/timeAttackReady\/[^/]+$/.test(file.canonicalPath ?? file.virtualPath)).map(file => (file.canonicalPath ?? file.virtualPath).split("/").at(-1));
  about.ready = { files: [...new Set(files)] };
  for (const name of about.ready.files.filter(name => /\.png$/.test(name) && !/@(kr|tw|us|zz)|^timeAttack_enemy/.test(name))) await send(`ready/${name.slice(0, -4)}`, await picture(library, `stage_/timeAttackReady/${name}`));
  const common = library.files.map(file => file.canonicalPath ?? file.virtualPath).filter(path => /^stage_\/common\/btn_singleItem2_\d@cn\.png$/.test(path));
  for (const path of new Set(common)) await send(`ready/${path.split("/").at(-1).slice(0, -4)}`, await picture(library, path));
  for (const name of ["trainingMissionTemplate", "window"]) { const file = library.canonicalCandidates(`stage_/timeAttackReady/${about.ready.files.find(file => file.includes(name) && file.endsWith(".bml"))}`)[0]; if (file) about.ready[name] = s2(await file.bytes()); }
}

/** 单人游戏 and its 计时赛 page over nothing, the buttons apart from it in their three states; also as large as they are, for windows no larger than the stage. */
async function menus(library) { for (const scale of [1, SCALE]) await menusAt(library, scale, scale === 1 ? "1/" : ""); }

async function menusAt(library, scale, folder) {
  Object.defineProperty(window, "devicePixelRatio", { value: scale, configurable: true });
  const root = Object.assign(document.createElement("div"), { style: "position:absolute;left:0;top:0;width:1600px;height:900px" });
  document.body.append(root);
  const assets = await loadMainMenuAssets(library), nothing = () => {};
  Object.assign(assets, { banners: [], lobbyBanners: [], backdrop: { image: sheet(1, 1), width: 1, height: 1 } });
  const view = new MainMenuView(root, assets, { keepFont: true, onAIRanking: nothing, onFormula: nothing, onCustomGame: nothing, onCategory: nothing, onTimeAttack: nothing, onPractice: nothing, onRanking: nothing, onCompetitive: nothing, onDuel: nothing });
  view.context.fillRect = nothing;  // the ground under the backdrop
  if (gameLocale() !== "zh-CN") {
    // These newer buttons don't have entries in the web client's translation table yet.
    const titles = gameLocale() === "ko" ? { aiRanking: "AI 랭킹", formula: "포뮬러" } : { aiRanking: "AI Ranking", formula: "Formula" };
    const draw = view.drawSingleModeButton.bind(view);
    view.drawSingleModeButton = (key, title, ...rest) => draw(key, titles[key] ?? title, ...rest);
    // The AI ranking button starts at x=260. The left title has only 116px free.
    const label = view.drawLabel.bind(view);
    view.drawLabel = (node, text, rect) => label(node, rect.x < 260 && text === "Single player" ? "Solo" : text, rect);
  }
  about.menus = {};
  view.drawOverviewBanner = rect => { about.menus.banner = [rect.x, rect.y, rect.width, rect.height]; };
  view.setPage("single");
  const seen = new Set();
  for (const [name, category] of [["single", undefined], ["timeattack", "cat_timeAttack"]]) {
    view.category = category;
    view.render();
    const plate = sheet(view.canvas.width, view.canvas.height), context = plate.getContext("2d"), rows = view.regions.map(({ key, label, rect }) => ({ key, label, rect }));
    context.drawImage(view.canvas, 0, 0);
    for (const row of rows) {
      const { x, y, width, height } = row.rect, picture = `${name}-${row.key.replace(/[^a-zA-Z0-9]/g, "-")}`, box = [Math.round(x), Math.round(y), Math.round(width), Math.round(height)];
      for (const [state, hovered, pressed] of [["", undefined, undefined], ["-over", row.key, undefined], ["-down", row.key, row.key]]) {
        view.hovered = hovered; view.pressed = pressed;
        view.render();
        const part = sheet(box[2] * scale, box[3] * scale);
        part.getContext("2d").drawImage(view.canvas, -box[0] * scale, -box[1] * scale);
        await send(`${folder}menu-${picture}${state}`, part);
      }
      Object.assign(row, { picture, at: box, rect: undefined });
      context.clearRect(...box.map(v => v * scale));
    }
    view.hovered = view.pressed = undefined;
    about.menus[name] = rows;
    await send(`${folder}menu-${name}`, plate);
  }
  view.dispose();
  root.remove();
}

/** The gifts of the practice goals:  ?gifts=<category>:<itemId>,… */
async function gifts(library) {
  const pictures = createItemPictures(library), names = await itemModelNames(library), signal = new AbortController().signal;
  const put = async (name, image) => painted(`gift/${name}`, [0, 0, 68, 68], context => { const scale = Math.min(68 / image.width, 68 / image.height), [w, h] = [image.width * scale, image.height * scale]; context.drawImage(image, (68 - w) / 2, (68 - h) / 2, w, h); });
  await put("rp", await picture(library, "stage_/common/RP.png"));
  await put("lucci", await picture(library, "stage_/mqShop/common_icon_lucci.png"));
  for (const item of new URLSearchParams(location.search).get("gifts").split(",")) {
    const [category, id] = item.split(":").map(Number);
    if (!SHOP_PREVIEW_CATEGORIES.has(category) || !names.has(item)) continue;
    try { const canvas = await pictures.picture(category, id, names.get(item), signal); if (canvas) await put(`${category}-${id}`, canvas); } catch (error) { console.warn(item, String(error)); }
  }
}

try {
  const locale = new URLSearchParams(location.search).get("locale");
  if (locale) setGameLocale(locale);
  const { library } = await loadGame();
  const wanted = new URLSearchParams(location.search).get("parts")?.split(",");
  for (const [name, part] of Object.entries({ ready, menus, season, picker, settings, gifts })) {
    if (wanted && !wanted.includes(name)) continue;
    try { await part(library); } catch (error) { (about.failed ??= []).push(`${name}: ${error?.stack ?? error}`); }
  }
  await fetch("/out/about", { method: "POST", body: JSON.stringify(about) });
} catch (error) { await fetch("/out/error", { method: "POST", body: String(error?.stack ?? error) }); }
