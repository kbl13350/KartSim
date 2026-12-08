// Task selection: picker paging, map/kart dialogs and the new-task dialog.
// 物理引擎: a panel-wide choice kept by the panel program (rl/native_engine.py); every training dispatched from
// here runs on it. An older panel process has no /api/engine: the menu then stays on JS and cannot be changed.
const taskEngine = { value: "js", available: false, detail: "", loaded: false };
function renderTaskEngine() {
  const select = $("#taskEngineSelect");
  if (!select) return;
  const native = $("#taskEngineNative");
  if (native) native.disabled = !taskEngine.available && taskEngine.value !== "native";
  select.value = taskEngine.value;
  select.disabled = !taskEngine.loaded;
  select.title = "训练时模拟比赛用哪个物理引擎。两种引擎逐拍算出的结果相同，C++ 原生快几倍"
    + (taskEngine.detail ? `。${taskEngine.detail}` : "");
}
function applyTaskEngine(data) {
  Object.assign(taskEngine, { value: data.engine === "native" ? "native" : "js", available: !!data.available,
    detail: data.detail || "", loaded: true });
  renderTaskEngine();
}
async function loadTaskEngine() {
  try { applyTaskEngine(await get("/api/engine")); }
  catch { renderTaskEngine(); }
}
async function setTaskEngine(value) {
  try { applyTaskEngine(await postJson("/api/engine", { engine: value })); }
  catch (error) { taskEngine.detail = `没有保存：${error.message}`; renderTaskEngine(); }
  if (typeof refresh === "function") refresh();
}
const taskFrequencyNow = () => taskFrequency((S.taskDraft || TASK_DEFAULTS).freq).value;
const taskRepeatNow = () => taskRepeat(taskFrequencyNow());
const taskRaceNow = () => {
  const draft = S.taskDraft || TASK_DEFAULTS;
  const race = { mode: draft.mode || TASK_DEFAULTS.mode,
    speedVersion: SPEED_TIERS[draft.speedVersion] ? draft.speedVersion : TASK_DEFAULTS.speedVersion,
    speedTier: draft.speedTier || TASK_DEFAULTS.speedTier };
  // The selected kart's garage build rides along as a fourth setting; the stock kart sends exactly what it always did.
  const build = taskBuildNow();
  return build ? { ...race, build } : race;
};
function setTaskFrequency(value) {
  S.taskDraft = { ...defaultTaskDraft(S.track, S.kart), ...(S.taskDraft || {}), track: S.track, kart: S.kart,
    freq: taskFrequency(value).value };
  renderTaskPickers();
  syncTaskPrimary();
}
function setTaskRace(mode, speed) {
  const [version, tier] = String(speed || "").split(":");
  const nextVersion = SPEED_TIERS[version] ? version : TASK_DEFAULTS.speedVersion;
  const tiers = speedTierValues(nextVersion);
  S.taskDraft = { ...defaultTaskDraft(S.track, S.kart), ...(S.taskDraft || {}), track: S.track, kart: S.kart,
    mode: mode === "组队" ? "组队" : TASK_DEFAULTS.mode,
    speedVersion: nextVersion,
    speedTier: tiers.includes(tier) ? tier : tiers[0] };
  renderTaskPickers();
  syncTaskPrimary();
}
function renderTaskPickers() {
  if (!S.o) return;
  const track = S.o.maps.find(row => row.track === S.track), kart = S.o.karts.find(row => row.id === S.kart);
  $("#taskMapName").textContent = track ? trackDisplayName(track) : S.track;
  $("#taskMapTrack").textContent = track
    ? `${S.track} · ${track.kind || "赛道"}${track.laps ? ` · ${track.laps} 圈` : ""}`
    : S.track;
  const kartName = $("#taskKartName");
  kartName.textContent = kart?.name || `车型 ${S.kart}`;
  const kartLevel = kart ? kartRarityLevel(kart.rarity) : null;
  kartName.style.color = kartLevel === null ? "" : (KART_RARITY_TEXT[kartLevel] || "");
  const build = taskBuildNow();
  $("#taskKartId").innerHTML = (kart
    ? `<span class="kartPickId">#${S.kart}</span>${kartGenerationBadge(kart)}<span>${esc(kartTypeLabel(kart.type))}</span>`
    : `<span class="kartPickId">#${S.kart}</span>`)
    + (build ? `<span class="kartBuildChip" title="改装：${esc(buildLabel(build))}">改装 ${esc(buildShort(build))}</span>` : "");
  const draft = S.taskDraft || TASK_DEFAULTS;
  const version = SPEED_TIERS[draft.speedVersion] ? draft.speedVersion : TASK_DEFAULTS.speedVersion;
  const tiers = speedTierValues(version);
  const tier = speedTierEntry(version, tiers.includes(draft.speedTier) ? draft.speedTier : tiers[0]);
  const freq = taskFrequency(draft.freq || TASK_DEFAULTS.freq).value;
  const modeSelect = $("#taskModeSelect");
  if (modeSelect) {
    modeSelect.innerHTML = ["个人", "组队"].map(value =>
      `<option value="${value}"${value === (draft.mode || TASK_DEFAULTS.mode) ? " selected" : ""}>${value}${value === "组队" ? "（组队加速）" : ""}</option>`).join("");
    modeSelect.value = draft.mode || TASK_DEFAULTS.mode;
  }
  const speedSelect = $("#taskSpeedSelect");
  if (speedSelect) {
    speedSelect.innerHTML = Object.entries(SPEED_TIERS).map(([name, groups]) =>
      `<optgroup label="${esc(name)}">${groups.flatMap(group => group.tiers.map(([value, label]) =>
        `<option value="${esc(`${name}:${value}`)}"${name === version && value === (tier?.value || draft.speedTier) ? " selected" : ""}>${esc(group.label)} · ${esc(label)}</option>`)).join("")}</optgroup>`).join("");
    speedSelect.value = `${version}:${tier?.value || draft.speedTier}`;
  }
  const freqSelect = $("#taskFreqSelect");
  if (freqSelect) {
    const entry = taskFrequency(freq);
    const period = 16 * taskRepeat(freq);
    freqSelect.title = `每拍决策覆盖的物理时间；越低越省算力，但越难跑细；${freq === TASK_DEFAULTS.freq ? "默认" : "非默认"} · ${period}ms · repeat=${taskRepeat(freq)}`;
    freqSelect.innerHTML = TASK_FREQUENCIES.map(row =>
      `<option value="${row.value}"${row.value === entry.value ? ' id="taskFreqValue" selected' : ''}>${esc(taskFrequencyLabel(row))}</option>`).join("");
    freqSelect.value = entry.value;
  }
  renderTaskEngine();
  const mapPreview = $("#taskMapPreview"), kartPreview = $("#taskKartPreview");
  mapPreview.className = `taskSelectionPreview${track ? "" : " empty"}`;
  mapPreview.innerHTML = track
    ? `<img src="/img/${encodeURIComponent(S.track)}" alt="" loading="eager" draggable="false" onerror="this.style.display='none'">${/_rvs$/i.test(S.track) ? '<b class="previewReverse">反</b>' : ""}`
    : '<span class="previewGlyph">地</span><span class="previewHint">尚未选择</span>';
  kartPreview.className = `taskSelectionPreview kartPreview${kart ? "" : " empty"}`;
  kartPreview.innerHTML = kart
    ? `<img class="kartArt" src="/kart-img/${kart.id}.webp" alt="" loading="eager" draggable="false" onerror="this.hidden=true;this.nextElementSibling.hidden=false">${TASK_KART_PREVIEW.replace('<svg class="kartGlyph"', '<svg class="kartGlyph" hidden')}`
    : '<span class="previewGlyph">车</span><span class="previewHint">尚未选择</span>';
  renderMapPicker();
  renderKartPicker();
}
const PICKER_METRICS = { map: null, kart: null };
function pickerPageMetrics(kind, list, count) {
  const mobile = typeof window !== "undefined" && window.innerWidth <= 700;
  const mapImageHeight = Math.min(168, Math.max(112, (Number(window?.innerWidth) || 1200) * .12));
  const width = Math.max(0, Number(list?.clientWidth) || 0);
  const height = Math.max(0, Number(list?.clientHeight) || 0);
  const mapPad = mobile ? 8 : 12, mapGap = mobile ? 6 : 9, mapChrome = 43, mapMinImage = 112;
  const kartPad = mobile ? 8 : 12, kartGap = mobile ? 6 : 8, kartChrome = 54, kartMinArt = 74;
  const mapRows = height > 0 ? Math.max(1, Math.floor((height - mapPad * 2 + mapGap) / (mapMinImage + mapChrome + mapGap))) : 6;
  const fittedImage = height > 0
    ? Math.floor((height - mapPad * 2 - (mapRows - 1) * mapGap) / mapRows) - mapChrome
    : mapImageHeight;
  const kartRows = height > 0 ? Math.max(1, Math.floor((height - kartPad * 2 + kartGap) / (kartMinArt + kartChrome + kartGap))) : 5;
  const fittedArt = height > 0
    ? Math.floor((height - kartPad * 2 - (kartRows - 1) * kartGap) / kartRows) - kartChrome
    : kartMinArt;
  const layout = kind === "map"
    ? { gap: mapGap, pad: mapPad, rows: mapRows, imageHeight: Math.max(mapMinImage, Math.min(168, fittedImage)), cardHeight: 0 }
    : { gap: kartGap, pad: kartPad, rows: kartRows, imageHeight: Math.max(kartMinArt, Math.min(140, fittedArt)), cardHeight: 0 };
  layout.cardHeight = layout.imageHeight + (kind === "map" ? mapChrome : kartChrome);
  const columns = kind === "map"
    ? (mobile ? 2 : 4)
    : width > 0 ? Math.max(1, Math.floor((width - layout.pad * 2 + layout.gap) / (168 + layout.gap))) : 5;
  const rows = layout.rows || (height > 0 ? Math.max(1, Math.floor((height - layout.pad * 2 + layout.gap) / (layout.cardHeight + layout.gap))) : 6);
  const perPage = Math.max(1, columns * rows);
  const pages = Math.max(1, Math.ceil(count / perPage));
  const stateKey = `${kind}PickerPage`;
  S[stateKey] = Math.max(0, Math.min(pages - 1, Number(S[stateKey]) || 0));
  const metrics = { page: S[stateKey], pages, perPage, count, pageHeight: height || 1200, imageHeight: layout.imageHeight };
  PICKER_METRICS[kind] = metrics;
  return metrics;
}
function pickerPageLabel(metrics, unit) {
  return `第 ${metrics.page + 1} / ${metrics.pages} 页${unit ? ` · ${metrics.count} ${unit}` : ""}`;
}
function pickerPageMarkup(rows, metrics, card, empty) {
  const start = metrics.page * metrics.perPage;
  const cards = rows.slice(start, start + metrics.perPage).map(card).join("") || `<p class="dim pickerEmpty">${empty}</p>`;
  return `<div class="pickerPages" style="height:${metrics.pages * metrics.pageHeight}px"><div class="pickerPageGrid" style="top:${metrics.page * metrics.pageHeight}px">${cards}</div></div>`;
}
function syncPickerScroll(kind, list, metrics) {
  if (!list) return;
  const top = metrics.page * metrics.pageHeight;
  if (Math.abs((Number(list.scrollTop) || 0) - top) > .5) list.scrollTop = top;
}
function setPickerPage(kind, page) {
  const metrics = PICKER_METRICS[kind];
  if (!metrics) return;
  S[`${kind}PickerPage`] = Math.max(0, Math.min(metrics.pages - 1, page));
  if (kind === "map") renderMapPicker();
  else renderKartPicker();
}
function bindPickerPageNavigation(kind, selector) {
  const list = $(selector);
  if (!list?.addEventListener) return;
  list.addEventListener("wheel", event => {
    if (event.ctrlKey || !event.deltaY) return;
    event.preventDefault?.();
    setPickerPage(kind, (PICKER_METRICS[kind]?.page || 0) + (event.deltaY > 0 ? 1 : -1));
  }, { passive: false });
  list.addEventListener("keydown", event => {
    if (!["PageDown", "PageUp", "Home", "End"].includes(event.key)) return;
    const metrics = PICKER_METRICS[kind];
    if (!metrics) return;
    event.preventDefault?.();
    setPickerPage(kind, event.key === "Home" ? 0 : event.key === "End" ? metrics.pages - 1
      : metrics.page + (event.key === "PageDown" ? 1 : -1));
  });
  list.addEventListener("scroll", () => {
    const metrics = PICKER_METRICS[kind];
    if (!metrics) return;
    const page = Math.max(0, Math.min(metrics.pages - 1, Math.round((Number(list.scrollTop) || 0) / metrics.pageHeight)));
    if (page !== metrics.page) setPickerPage(kind, page);
  });
}
function renderKartPicker() {
  if (!S.o) return;
  const selected = S.kartPickerDraft ?? S.kart;
  const categories = ["全部车型", ...KART_GENERATION_ORDER, "其他"];
  if (!categories.includes(S.kartPickerCategory)) S.kartPickerCategory = "全部车型";
  put("kartPickerCategories", categories.map(category => {
    const badge = KART_CATEGORY_BADGES[category] || category.split(" ")[0].replace("代半", "+").replace("代", "");
    return `<button type="button" data-kart-category="${esc(category)}" aria-pressed="${category === S.kartPickerCategory}"><i>${esc(badge)}</i>${esc(category)}</button>`;
  }).join(""));
  const query = ($("#kartPickerSearch")?.value || "").trim().toLowerCase();
  const rows = S.o.karts.filter(row => (S.kartPickerCategory === "全部车型" || kartGeneration(row) === S.kartPickerCategory)
    && (!query || `${row.name || ""} ${row.id}`.toLowerCase().includes(query)));
  if ($("#kartPickerCount")) $("#kartPickerCount").textContent = `${rows.length} 辆`;
  const list = $("#kartPickerList"), metrics = pickerPageMetrics("kart", list, rows.length);
  list?.style?.setProperty?.("--kart-art-height", `${metrics.imageHeight}px`);
  put("kartPickerPage", pickerPageLabel(metrics));
  put("kartPickerList", pickerPageMarkup(rows, metrics, row => {
    const [bar, ink] = kartRarityStyle(row.rarity);
    return `<button type="button" class="kartPickButton${row.id === selected ? " on" : ""}" data-picker-kart="${row.id}" aria-pressed="${row.id === selected}" style="--kart-bar:${bar};--kart-ink:${ink}"><span class="kartPickName">${esc(row.name || `车型 ${row.id}`)}</span><span class="kartPickArt"><img src="/kart-img/${row.id}.webp" alt="" loading="lazy" draggable="false" onload="this.parentElement.classList.add('loaded')" onerror="this.style.visibility='hidden';this.parentElement.classList.add('loaded')">${row.id === selected ? '<span class="kartPickCheck" aria-hidden="true">✓</span>' : ""}</span><span class="kartPickMeta"><span class="kartPickIdentity"><span class="kartPickId">#${row.id}</span>${kartGenerationBadge(row)}</span><span class="kartPickType">${esc(kartTypeLabel(row.type))}</span></span></button>`;
  }, "没有符合的车型。"));
  syncPickerScroll("kart", list, metrics);
  renderKartBuild();
}
const TRACK_NAME_ALIASES = {
  xyy_i01: "喜羊羊 青青草原", xyy_r01: "喜羊羊 狼堡", xyy_r02: "喜羊羊 羊村",
  transformer_i01: "变形金刚 博派基地", transformer_r01: "变形金刚 惊破天逆袭", transformer_r02: "变形金刚 赛博坦星球之谜",
};
const TRACK_THEME_LABELS = {
  forest: "森林", desert: "沙漠", village: "城镇", ice: "冰河", tomb: "墓地", mine: "矿山", northeu: "太空",
  factory: "工厂", pirate: "海盗", fairy: "童话世界", moonhill: "月光之城", gold: "黄金文明", china: "龙行华夏",
  castle: "大城堡", nymph: "精灵", mechanic: "机械", wkc: "WKC", brodi: "未来工厂", park: "跑跑游乐场",
  beach: "滨海大道", steam: "1920", jurassic: "侏罗纪", world: "环游世界", nemo: "像素世界", sword: "刀剑",
  god: "神之国度", abyss: "深渊之都", camelot: "亚瑟传说", olympos: "奥林匹斯", mabi: "洛奇", maple: "冒险岛",
  fengshen: "封神传说", transformer: "变形金刚", xyy: "喜羊羊", korea: "韩国",
};
function trackName(row) {
  return (row.name || TRACK_NAME_ALIASES[row.track.toLowerCase().replace(/_rvs$/, "")] || row.track).trim();
}
function trackTheme(track) {
  const key = track.toLowerCase().replace(/_rvs$/, "");
  return /^tw_(?:facelift_)?([a-z]+)_/.exec(key)?.[1] || key.split("_")[0];
}
function mapCategory(row) {
  return TRACK_THEME_LABELS[trackTheme(row.track)] || trackName(row).split(/[\s·]+/)[0] || "其他";
}
function trackDisplayName(row) {
  const name = trackName(row);
  if (!/_rvs$/i.test(row.track)) return name;
  return `[反]${name.replace(/[\s·]*反向\s*$/, "").trim() || row.track.replace(/_rvs$/i, "")}`;
}
function mapSortRank(row) {
  if (!row.trainable) return 2;
  return /_rvs$/i.test(row.track) ? 1 : 0;
}
function mapReasons(row) {
  return [...new Set((row.why || "当前训练环境不支持").split("、").map(reason => reason.trim()).filter(Boolean))];
}
function renderMapPicker() {
  if (!S.o) return;
  S.mapPickerDraft ??= S.track;
  const all = [...S.o.maps].sort((a, b) => mapSortRank(a) - mapSortRank(b));
  const categories = ["全部赛道", ...new Set(all.map(mapCategory))];
  if (!categories.includes(S.mapPickerCategory)) S.mapPickerCategory = "全部赛道";
  put("mapPickerCategories", categories.map(category => `<button type="button" data-map-category="${esc(category)}" aria-pressed="${category === S.mapPickerCategory}"><i>${category === "全部赛道" ? "全" : esc(category.slice(0, 1))}</i>${esc(category)}</button>`).join(""));
  const query = $("#mapPickerSearch").value.trim().toLowerCase(), item = $("#mapPickerItem").checked !== false, speed = $("#mapPickerSpeed").checked !== false;
  const rows = all.filter(row => (S.mapPickerCategory === "全部赛道" || mapCategory(row) === S.mapPickerCategory)
    && (row.kind !== "道具" || item) && (row.kind !== "竞速" || speed)
    && (!query || `${trackName(row)} ${row.track}`.toLowerCase().includes(query)));
  const list = $("#mapPickerList"), metrics = pickerPageMetrics("map", list, rows.length);
  list?.style?.setProperty?.("--map-image-height", `${metrics.imageHeight}px`);
  put("mapPickerPage", pickerPageLabel(metrics, "条"));
  put("mapPickerList", pickerPageMarkup(rows, metrics, row => {
    const reasons = row.trainable ? [] : mapReasons(row);
    const notes = row.trainable ? [...new Set(row.notes || [])].filter(Boolean) : [];
    const title = reasons.length ? `不能训练：${reasons.join("、")}` : notes.length ? `新放行（实验）：${notes.join("、")}` : "";
    return `<button type="button" class="mapTile${row.trainable ? "" : " unavailable"}" data-picker-track="${esc(row.track)}" aria-pressed="${row.track === S.mapPickerDraft}"${row.trainable ? "" : ' aria-disabled="true" tabindex="-1"'}${title ? ` title="${esc(title)}"` : ""}><span class="mapTileImage"><img src="/img/${encodeURIComponent(row.track)}" alt="" loading="lazy" draggable="false" onload="this.parentElement.classList.add('loaded')" onerror="this.style.display='none';this.parentElement.classList.add('loaded')"><span class="mapTileKind">${esc(row.kind || "赛道")}${row.laps ? ` · ${row.laps} 圈` : ""}</span>${/_rvs$/i.test(row.track) ? '<i class="reverseMark" aria-label="反向地图"></i>' : ""}${row.track === S.mapPickerDraft ? `<span class="mapTileSelected" aria-hidden="true">✓</span>` : ""}${reasons.length ? `<span class="mapTileReasons${/_rvs$/i.test(row.track) ? " hasReverse" : ""}" aria-label="不可训练原因">${reasons.map(reason => `<span class="mapTileReason">${esc(reason)}</span>`).join("")}</span>` : ""}${notes.length ? `<span class="mapTileReasons${/_rvs$/i.test(row.track) ? " hasReverse" : ""}" aria-label="新放行提示">${notes.map(note => `<span class="mapTileReason admitted">${esc(note)}</span>`).join("")}</span>` : ""}</span><span class="mapTileCaption"><span class="mapTileCode">${esc(row.track)}</span><span class="mapTileName">${esc(trackDisplayName(row))}</span></span></button>`;
  }, "没有符合的赛道。"));
  syncPickerScroll("map", list, metrics);
}
function focusWithoutScroll(target) {
  if (!target?.focus) return;
  try { target.focus({ preventScroll: true }); }
  catch { target.focus(); }
}
function selectTaskContext(track, kart, rebuilt = false) {
  // A different build of the same kart is another kart to train: its own jobs, models and replays.
  const changed = track !== S.track || kart !== S.kart || rebuilt;
  S.taskDraft = { ...defaultTaskDraft(track, kart), ...S.taskDraft, track, kart };
  S.track = track; S.kart = kart;
  // The next visit opens on the same map and kart instead of falling back to the first one.
  localStorage.setItem("panel.track", track);
  localStorage.setItem("panel.kart", String(kart));
  if (changed) { S.d = null; S.course = null; S.custom = freshCustom(); }
  if (rebuilt) { S.borrow = null; S.fromFirst = false; }  // those pointed at models of the other build
  renderTaskPickers();
  if (isTaskSetupView()) refresh();
}
function returnToTaskSetup() {
  if (!S.pickerReturn) {
    S.pickerReturnScroll = 0;
    S.pickerReturnFocus = null;
    return;
  }
  const scrollTop = S.pickerReturnScroll;
  const focus = S.pickerReturnFocus;
  S.pickerReturn = false;
  S.pickerReturnScroll = 0;
  S.pickerReturnFocus = null;
  window.scrollTo({ top: scrollTop, behavior: "instant" });
  focusWithoutScroll(focus);
}
function closePicker() {
  $("#mapPickerDialog").close();
  $("#kartPickerDialog").close();
  S.mapPickerDraft = null;
  S.kartPickerDraft = null;
  S.kartBuildDrafts = null; S.kartBuildNote = "";  // 取消 keeps every kart's saved build as it was
  returnToTaskSetup();
}
function openPicker(id) {
  S.pickerReturn = isTaskSetupView();
  const taskSetup = $("#newTaskPage");
  S.pickerReturnScroll = S.pickerReturn ? (window.scrollY || 0) : 0;
  const active = document.activeElement;
  S.pickerReturnFocus = S.pickerReturn && taskSetup.contains(active) ? active : null;
  if (id === "#mapPickerDialog") { S.mapPickerDraft = S.track; S.mapPickerCategory = "全部赛道"; S.mapPickerPage = 0; $("#mapPickerSearch").value = ""; $("#mapPickerItem").checked = true; $("#mapPickerSpeed").checked = true; }
  if (id === "#kartPickerDialog") { S.kartPickerDraft = S.kart; S.kartPickerCategory = "全部车型"; S.kartPickerPage = 0; $("#kartPickerSearch").value = ""; S.kartBuildDrafts = null; S.kartBuildNote = ""; }
  $(id).showModal();
  renderTaskPickers();
}
function confirmMapPicker() {
  const draft = S.o?.maps.find(row => row.track === S.mapPickerDraft);
  if (draft?.trainable) selectTaskContext(S.mapPickerDraft, S.kart);
  $("#mapPickerDialog").close();
  S.mapPickerDraft = null;
  returnToTaskSetup();
}
function confirmKartPicker() {
  const draft = S.o?.karts.find(row => row.id === S.kartPickerDraft);
  if (draft) {
    // The build edited beside the grid belongs to the kart that is confirmed; other karts looked at keep theirs.
    const before = `${S.kart}:${taskBuildNow()}`;
    if (S.kartBuildDrafts?.[draft.id]) setKartBuild(draft.id, buildCode(S.kartBuildDrafts[draft.id]));
    selectTaskContext(S.track, draft.id, before !== `${draft.id}:${kartBuildOf(draft.id)}`);
  }
  $("#kartPickerDialog").close();
  S.kartPickerDraft = null;
  S.kartBuildDrafts = null; S.kartBuildNote = "";
  returnToTaskSetup();
}

// ---- 车辆改装 (the garage build of a kart): parts, strengthening points and the cube, edited beside the kart grid ----
// A build is one short code with the grammar of rl/kart_build.py (e1080h1080w1180b1080 x3 paaa5 s153575 c132393);
// the empty code is the stock kart. It travels with the race settings as `build`, so a built kart gets its own
// models, drivers and replays. What a kart may change is `kart.build` from /api/static, exported from the game's
// own garage rules; the option tables are `builds` of the same response. A panel program from before builds
// sends neither, and every kart then simply shows as stock-only.
const BUILD_SLOTS = ["engine", "handle", "wheel", "booster"];
const BUILD_SLOT_NAMES = { engine: "引擎", handle: "方向盘", wheel: "车轮", booster: "加速器" };
const BUILD_CLASSIC_STATS = ["速度", "弯道", "漂移", "加速器"];
const BUILD_CLASSIC_BUDGET = 35, BUILD_XUN_BUDGET = 15;  // points of strengthening level 5
const BUILD_GRADE_NAMES = { 1: "终极", 2: "稀有", 3: "高级", 4: "普通" };
const BUILD_CUBE_NAMES = { 1: "最高速度", 2: "加速度", 3: "弯道加速度", 4: "组队加速器时间", 5: "个人加速器时间",
  6: "启动加速器时间", 7: "变形加速度", 8: "集气速度", 9: "漂移最佳化" };
const BUILD_SKILL_NAMES = { 1: "普通行驶加速度", 2: "弯道加速", 3: "最高速度", 4: "加速时间", 5: "组队加速时间",
  6: "启动加速时间", 7: "变形加速度", 8: "漂移最佳化", 9: "集气速度" };
const BUILD_CODE = /^(?:e(\d{1,4}))?(?:h(\d{1,4}))?(?:w(\d{1,4}))?(?:b(\d{1,4}))?(?:x(\d{1,2}))?(?:p([0-9a]{4})|s((?:[1-9][0-5]){3}))?(?:c((?:[1-9][1-3]){3}))?$/;
const buildTables = () => S.staticCatalog?.builds || {};
const buildPairs = text => Array.from({ length: text.length / 2 }, (_, index) => [Number(text[index * 2]), Number(text[index * 2 + 1])]);

// The editor's state: every slot present, 0 meaning "as the kart leaves the shop".
function buildBlank() {
  return { parts: { engine: 0, handle: 0, wheel: 0, booster: 0 }, exceed: 0, points: [0, 0, 0, 0],
    skills: [[1, 0], [4, 0], [7, 0]], cube: [[0, 3], [0, 3], [0, 3]] };
}
function buildParse(code) {
  const match = BUILD_CODE.exec(String(code || ""));
  if (!match || !code) return null;
  const [, engine, handle, wheel, booster, exceed, points, skills, cube] = match, state = buildBlank();
  for (const [slot, value] of [["engine", engine], ["handle", handle], ["wheel", wheel], ["booster", booster]])
    if (value !== undefined) state.parts[slot] = Number(value);
  if (exceed !== undefined) state.exceed = Number(exceed);
  if (points) state.points = [...points].map(digit => parseInt(digit, 11));
  if (skills) state.skills = buildPairs(skills);
  if (cube) state.cube = buildPairs(cube);
  return state;
}
// The canonical code of an editor state: nothing that changes nothing, pairs in a fixed order.
function buildCode(state) {
  if (!state) return "";
  let text = BUILD_SLOTS.map(slot => state.parts[slot] > 0 ? `${slot[0]}${state.parts[slot]}` : "").join("");
  if (state.exceed > 0) text += `x${state.exceed}`;
  if (state.points.some(Boolean)) text += "p" + state.points.map(value => "0123456789a"[value]).join("");
  const used = state.skills.filter(([, points]) => points > 0).sort((a, b) => a[0] - b[0]);
  if (used.length) {
    // A slot without points changes nothing: it is written as the lowest skill not otherwise chosen.
    const spare = [1, 2, 3, 4, 5, 6, 7, 8, 9].filter(skill => !used.some(([id]) => id === skill));
    const all = [...used, ...spare.slice(0, 3 - used.length).map(skill => [skill, 0])].sort((a, b) => a[0] - b[0]);
    text += "s" + all.map(([skill, points]) => `${skill}${points}`).join("");
  }
  // The cube works only with all three functions set.
  if (state.cube.every(([group]) => group > 0))
    text += "c" + [...state.cube].sort((a, b) => a[0] - b[0]).map(([group, level]) => `${group}${level}`).join("");
  return text;
}
const buildPartValues = (family, slot) => (buildTables().parts?.[family]?.[slot] || []);
// The canonical code when this kart's garage allows the build, "" otherwise (the server checks again).
function buildCheck(code, able) {
  const state = buildParse(code);
  if (!state || !able) return "";
  const distinct = rows => new Set(rows.map(([id]) => id)).size === rows.length;
  for (const [index, slot] of BUILD_SLOTS.entries()) {
    const value = state.parts[slot];
    if (!value) continue;
    if (!able.parts || able.locks?.[index]) return "";
    if (able.parts === "xun" ? value > 30 : !buildPartValues(able.parts, slot).some(([listed]) => listed === value)) return "";
  }
  if (state.exceed && (able.parts !== "xun" || state.exceed > 10)) return "";
  const points = state.points.reduce((sum, value) => sum + value, 0);
  if (points && (able.progression !== "classic" || points > BUILD_CLASSIC_BUDGET || state.points.some(value => value > 10))) return "";
  const skilled = state.skills.reduce((sum, [, value]) => sum + value, 0);
  if (skilled && (able.progression !== "xun" || !distinct(state.skills))) return "";
  const cube = state.cube.filter(([group]) => group > 0);
  if (cube.length && (!able.cube || cube.length !== 3 || !distinct(cube))) return "";
  return buildCode(state);
}
const buildCubeName = group => buildTables().cube?.find(row => row.function === group)?.label || BUILD_CUBE_NAMES[group] || `功能 ${group}`;
const buildSkillName = id => buildTables().skills?.find(row => row.id === id)?.label || BUILD_SKILL_NAMES[id] || `技能 ${id}`;
// 引擎 1080 · 强化 10/10/10/5 · 魔方 最高速度3 加速度3 漂移最佳化3
function buildLabel(code) {
  const state = buildParse(code);
  if (!state) return "原装";
  const text = BUILD_SLOTS.filter(slot => state.parts[slot]).map(slot => `${BUILD_SLOT_NAMES[slot]} ${state.parts[slot]}`);
  if (state.exceed) text.push(`超负荷 ${state.exceed}`);
  if (state.points.some(Boolean)) text.push(`强化 ${state.points.join("/")}`);
  if (state.skills.some(([, points]) => points)) text.push("强化 " + state.skills.filter(([, points]) => points)
    .map(([skill, points]) => `${buildSkillName(skill)}${points}`).join(" "));
  if (state.cube.every(([group]) => group)) text.push("魔方 " + state.cube.map(([group, level]) => `${buildCubeName(group)}${level}`).join(" "));
  return text.join(" · ") || "原装";
}
// 部件×4 强化35 魔方
function buildShort(code) {
  const state = buildParse(code);
  if (!state) return "原装";
  const parts = BUILD_SLOTS.filter(slot => state.parts[slot]).length, text = [];
  const used = state.points.reduce((sum, value) => sum + value, 0) + state.skills.reduce((sum, [, value]) => sum + value, 0);
  if (parts) text.push(`部件×${parts}`);
  if (state.exceed) text.push(`超负荷${state.exceed}`);
  if (used) text.push(`强化${used}`);
  if (state.cube.every(([group]) => group)) text.push("魔方");
  return text.join(" ") || "原装";
}

// ---- what the page remembers: one build per kart, kept across visits like the selected map and kart ----
function kartBuilds() {
  if (!S.kartBuilds) {
    try { S.kartBuilds = JSON.parse(localStorage.getItem("panel.kartBuilds") || "{}") || {}; }
    catch { S.kartBuilds = {}; }
  }
  return S.kartBuilds;
}
const kartBuildAble = id => (S.o?.karts || S.staticCatalog?.karts || []).find(row => row.id === id)?.build || null;
const kartBuildOf = id => id ? buildCheck(kartBuilds()[id], kartBuildAble(id)) : "";
// The build of the selected kart: the fourth race setting of every request ("" for the stock kart).
const taskBuildNow = () => kartBuildOf(S.kart);
function setKartBuild(id, code) {
  const builds = kartBuilds(), next = buildCheck(code, kartBuildAble(id));
  if (next) builds[id] = next;
  else delete builds[id];
  localStorage.setItem("panel.kartBuilds", JSON.stringify(builds));
}

// ---- the editor beside the kart grid ----
// One draft per kart looked at while the picker is open; 确认 keeps the draft of the chosen kart, 取消 drops them all.
function kartBuildDraft(id) {
  S.kartBuildDrafts ||= {};
  return S.kartBuildDrafts[id] ||= buildParse(kartBuildOf(id)) || buildBlank();
}
const buildOption = (value, label, selected, disabled = false) =>
  `<option value="${esc(value)}"${String(value) === String(selected) ? " selected" : ""}${disabled ? " disabled" : ""}>${esc(label)}</option>`;
const buildDelta = value => `${value > 0 ? "+" : ""}${Number(Number(value).toPrecision(6))}`;
function buildPartSelect(able, state, slot, index) {
  if (able.locks?.[index]) return `<select disabled title="这辆车的${BUILD_SLOT_NAMES[slot]}槽是锁定的"><option>已锁定</option></select>`;
  const chosen = state.parts[slot];
  if (able.parts === "xun") {
    const original = able.defaults?.[slot] || 1, values = buildTables().xunParts || [];
    const levels = Array.from({ length: 30 }, (_, at) => 30 - at).filter(level => level > 1 && level !== original);
    return `<select data-build="part:${slot}" aria-label="${BUILD_SLOT_NAMES[slot]}">${buildOption(0, `原装（等级 ${original}）`, chosen)}${levels.map(level =>
      buildOption(level, `等级 ${level}${values[level - 1] ? ` · 数值 ${values[level - 1]}` : ""}`, chosen)).join("")}</select>`;
  }
  const listed = buildPartValues(able.parts, slot);
  return `<select data-build="part:${slot}" aria-label="${BUILD_SLOT_NAMES[slot]}">${buildOption(0, "原装", chosen)}${[1, 2, 3, 4].map(grade => {
    const values = listed.filter(([, quality]) => quality === grade).map(([value]) => value).sort((a, b) => b - a);
    return values.length ? `<optgroup label="${BUILD_GRADE_NAMES[grade]}">${values.map(value => buildOption(value, value, chosen)).join("")}</optgroup>` : "";
  }).join("")}</select>`;
}
function kartBuildHTML(kart) {
  if (!kart) return '<p class="kartBuildEmpty">先在左边选一辆车。</p>';
  const able = kart.build, head = `<div class="kartBuildHead"><b>改装状态</b><span title="${esc(kart.name || "")}">${esc(kart.name || `车型 ${kart.id}`)}</span></div>`;
  if (!able) return `${head}<p class="kartBuildEmpty">${kart.id === 0 ? "练习车不能改装，只能按原装训练。" : "这辆车在车库里没有可改的项目，按原装训练。"}</p>`;
  const state = kartBuildDraft(kart.id), code = buildCode(state), sections = [];
  if (able.parts) {
    sections.push(`<section class="kartBuildSection"><h3>部件<small>${able.parts === "xun" ? "迅部件等级 2–30" : `${able.parts === "v1" ? "V1" : "X"} 部件，数值越高越好`}</small></h3>
      <div class="kartBuildGrid">${BUILD_SLOTS.map((slot, index) => `<label><span>${BUILD_SLOT_NAMES[slot]}</span>${buildPartSelect(able, state, slot, index)}</label>`).join("")}
      ${able.parts === "xun" ? `<label><span>超负荷类型</span><select data-build="exceed" aria-label="超负荷类型">${buildOption(0, `原装（类型 ${able.exceed || "?"}）`, state.exceed)}${Array.from({ length: 10 }, (_, at) => at + 1).filter(type => type !== able.exceed).map(type => buildOption(type, `类型 ${type}`, state.exceed)).join("")}</select></label>` : ""}</div>
      ${able.parts === "xun" ? "" : '<button type="button" class="small" data-act="build-parts-best" title="四个槽都换成这代车最高数值的部件（锁定的槽除外）">全部换最高</button>'}</section>`);
  }
  if (able.progression === "classic") {
    const used = state.points.reduce((sum, value) => sum + value, 0);
    sections.push(`<section class="kartBuildSection"><h3>强化<small>已用 ${used} / ${BUILD_CLASSIC_BUDGET} 点</small></h3>
      <div class="kartBuildGrid">${BUILD_CLASSIC_STATS.map((name, index) => `<label><span>${name}</span><select data-build="point:${index}" aria-label="强化 ${name}">${Array.from({ length: 11 }, (_, value) =>
        buildOption(value, `${value} 点`, state.points[index], value > state.points[index] && used - state.points[index] + value > BUILD_CLASSIC_BUDGET)).join("")}</select></label>`).join("")}</div></section>`);
  }
  if (able.progression === "xun") {
    const used = state.skills.reduce((sum, [, value]) => sum + value, 0), table = buildTables().skills || [];
    sections.push(`<section class="kartBuildSection"><h3>强化<small>已用 ${used} / ${BUILD_XUN_BUDGET} 点</small></h3>
      <div class="kartBuildRows">${state.skills.map(([skill, points], index) => {
        const values = table.find(row => row.id === skill)?.values || [];
        return `<div class="kartBuildRow"><select data-build="skill:${index}" aria-label="性能槽 ${index + 1}">${[1, 2, 3, 4, 5, 6, 7, 8, 9].map(id =>
          buildOption(id, buildSkillName(id), skill, id !== skill && state.skills.some(([other]) => other === id))).join("")}</select><select data-build="skillPoints:${index}" aria-label="性能槽 ${index + 1} 点数">${[0, 1, 2, 3, 4, 5].map(value =>
          buildOption(value, value && values[value] !== undefined ? `${value} 点（${buildDelta(values[value])}）` : `${value} 点`, points)).join("")}</select></div>`;
      }).join("")}</div></section>`);
  }
  if (able.cube) {
    const chosen = state.cube.filter(([group]) => group > 0).length, table = buildTables().cube || [];
    sections.push(`<section class="kartBuildSection"><h3>改装魔方<small class="${chosen === 3 ? "on" : chosen ? "warn" : ""}">${chosen === 3 ? "已生效" : chosen ? `还差 ${3 - chosen} 项，未生效` : "未装"}</small></h3>
      <div class="kartBuildRows">${state.cube.map(([group, level], index) => `<div class="kartBuildRow"><select data-build="cubeFn:${index}" aria-label="魔方功能 ${index + 1}">${buildOption(0, "不装", group)}${[1, 2, 3, 4, 5, 6, 7, 8, 9].map(id =>
        buildOption(id, buildCubeName(id), group, id !== group && state.cube.some(([other]) => other === id))).join("")}</select><select data-build="cubeLevel:${index}" aria-label="魔方功能 ${index + 1} 等级"${group ? "" : " disabled"}>${[1, 2, 3].map(value => {
          const delta = table.find(row => row.function === group && row.level === value)?.delta;
          return buildOption(value, delta === undefined ? `${value} 级` : `${value} 级（${buildDelta(delta)}）`, level);
        }).join("")}</select></div>`).join("")}</div><p class="kartBuildHint">三项都选才生效，功能不能重复。</p></section>`);
  }
  if (kart.grade != null && kart.grade <= 6)
    sections.push('<p class="kartBuildHint">1–9 代车的旧部件（引擎补丁等道具）还没有接入；车库里装了这类部件的车，训练出的 AI 在游戏里不会接管。</p>');
  return `${head}<div class="kartBuildSummary ${code ? "on" : ""}"><span>${code ? "已改装" : "原装"}</span><b title="${esc(buildLabel(code))}">${esc(code ? buildShort(code) : "没有任何改装")}</b>
    <button type="button" class="small" data-act="build-reset"${code || state.cube.some(([group]) => group) ? "" : " disabled"}>恢复原装</button></div>
    ${sections.join("")}
    <label class="kartBuildCode"><span>改装码</span><input type="text" data-build="code" value="${esc(code)}" placeholder="原装为空；可粘贴别处抄来的改装码" spellcheck="false" autocomplete="off" aria-label="改装码"></label>
    ${S.kartBuildNote ? `<p class="kartBuildHint warn" role="alert">${esc(S.kartBuildNote)}</p>` : ""}
    <p class="kartBuildHint">改装会改变车辆的物理参数：带改装练出的模型、司机和回放与原装车分开存放；AI 只接管车库里改成同样状态的车。点“确认”后生效。</p>`;
}
function renderKartBuild() {
  if (!S.o) return;
  const id = S.kartPickerDraft ?? S.kart;
  put("kartBuildPanel", kartBuildHTML((S.o.karts || []).find(row => row.id === id)));
}
// One menu of the editor changed: keep the state inside what the garage allows, then redraw.
function changeKartBuild(field, raw) {
  const id = S.kartPickerDraft ?? S.kart, kart = (S.o?.karts || []).find(row => row.id === id);
  if (!kart?.build) return;
  const state = kartBuildDraft(id), [name, key] = String(field).split(":"), value = Number(raw), index = Number(key);
  let note = "";
  if (name === "code") {
    const typed = String(raw || "").trim(), parsed = typed ? buildParse(buildCheck(typed, kart.build)) : buildBlank();
    if (parsed) S.kartBuildDrafts[id] = parsed;
    note = parsed ? "" : `这辆车用不了改装码 ${typed}：写法不对，或者含有这辆车的车库不允许的项目。`;
  } else if (name === "part" && BUILD_SLOTS.includes(key)) state.parts[key] = value;
  else if (name === "exceed") state.exceed = value;
  else if (name === "point") {
    const others = state.points.reduce((sum, points, at) => sum + (at === index ? 0 : points), 0);
    state.points[index] = Math.max(0, Math.min(10, value, BUILD_CLASSIC_BUDGET - others));
  } else if (name === "skill") {
    const other = state.skills.findIndex(([skill], at) => at !== index && skill === value);
    if (other >= 0) state.skills[other][0] = state.skills[index][0];  // picking a taken skill swaps the two slots
    state.skills[index][0] = value;
  } else if (name === "skillPoints") state.skills[index][1] = Math.max(0, Math.min(5, value));
  else if (name === "cubeFn") {
    const other = state.cube.findIndex(([group], at) => at !== index && value && group === value);
    if (other >= 0) state.cube[other][0] = state.cube[index][0];
    state.cube[index][0] = value;
  } else if (name === "cubeLevel") state.cube[index][1] = Math.max(1, Math.min(3, value));
  S.kartBuildNote = note;
  renderKartBuild();
}
function resetKartBuild() {
  const id = S.kartPickerDraft ?? S.kart;
  (S.kartBuildDrafts ||= {})[id] = buildBlank();
  S.kartBuildNote = "";
  renderKartBuild();
}
function bestKartBuildParts() {
  const id = S.kartPickerDraft ?? S.kart, able = kartBuildAble(id);
  if (!able?.parts || able.parts === "xun") return;
  const state = kartBuildDraft(id);
  BUILD_SLOTS.forEach((slot, index) => {
    const values = buildPartValues(able.parts, slot).map(([value]) => value);
    if (!able.locks?.[index] && values.length) state.parts[slot] = Math.max(...values);
  });
  renderKartBuild();
}
