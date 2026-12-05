// 赛事观看: merge any number of same-track KSV files in the existing race viewer.
let spectateFiles = [];

function spectateBytes(bytes) {
  return bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function spectateFileSize(file) {
  return spectateBytes(file.size);
}

function spectateBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("读取文件失败。"));
    reader.onload = () => {
      const text = String(reader.result || "");
      resolve(text.slice(text.indexOf(",") + 1));
    };
    reader.readAsDataURL(file);
  });
}

function renderSpectateFiles() {
  const list = $("#spectateFiles");
  if (!list) return;
  list.innerHTML = spectateFiles.length
    ? spectateFiles.map((file, index) => `<div class="spectateFileCard chosen" role="listitem">
        <span class="spectateSlot">${index + 1}</span>
        <div class="spectateFileText"><b>第 ${index + 1} 份 KSV（1–8 人）</b><span>${esc(file.name)} · ${spectateFileSize(file)}</span></div>
        <button type="button" class="small spectateFileRemove" data-spectate-remove="${index}" aria-label="移除第 ${index + 1} 份 KSV">移除</button>
      </div>`).join("")
    : `<div class="spectateFilesEmpty" role="listitem">把同地图 KSV 拖到这里，或点“添加 KSV”；单份直接观看，多份合并同场</div>`;
  const count = $("#spectateFileCount");
  if (count) {
    const total = spectateFiles.reduce((sum, file) => sum + file.size, 0);
    count.textContent = spectateFiles.length ? `已选择 ${spectateFiles.length} 份 · ${spectateBytes(total)}` : "尚未选择文件";
  }
  const clear = $("#spectateClearButton");
  if (clear) clear.disabled = Boolean(S.spectateBusy) || !spectateFiles.length;
}

function addSpectateFiles(files) {
  const chosen = [...files].filter(file => file);
  const valid = [];
  for (const file of chosen) {
    if (!/\.ksv$/i.test(file.name)) {
      note(false, "请选择 .ksv 录像文件。");
      continue;
    }
    if (file.size > 32 * 1024 * 1024) {
      note(false, `${file.name} 超过 32 MB，未加入。`);
      continue;
    }
    valid.push(file);
  }
  if (!valid.length) return;
  spectateFiles.push(...valid);
  S.spectateResult = null;
  S.spectateError = "";
  renderSpectatePage();
}

function renderSpectatePage() {
  renderSpectateFiles();
  const busy = Boolean(S.spectateBusy);
  const ready = spectateFiles.length >= 1;
  const merge = $("#spectateMergeButton");
  if (merge) {
    merge.disabled = busy || !ready;
    merge.textContent = busy ? "正在准备…" : spectateFiles.length > 1 ? "合并并观看" : "直接观看";
  }
  const add = $("#spectateAddButton");
  if (add) add.disabled = busy;
  const status = $("#spectateStatus");
  if (status && !busy) {
    status.textContent = S.spectateError || (!spectateFiles.length
      ? "选择一份或多份同地图 KSV；每份支持 1–8 位车手，合计最多 256 位。"
      : spectateFiles.length === 1
        ? "已选择 1 份 KSV，点“直接观看”。"
        : `已选择 ${spectateFiles.length} 份 KSV，点“合并并观看”。`);
  }
  const result = $("#spectateResult");
  if (!result) return;
  const merged = S.spectateResult;
  if (!merged) {
    result.hidden = true;
    result.innerHTML = "";
    return;
  }
  const replay = merged.replay || {};
  const summary = merged.summary || {};
  const ksv = merged.ksv || {};
  const inputs = summary.inputs || [];
  const participants = inputs.flatMap(input => Array.isArray(input.participants)
    ? input.participants : (input.playerName ? [{ name: input.playerName }] : []));
  const shownNames = participants.slice(0, 8).map(input => input.name).filter(Boolean);
  const names = `${shownNames.join(" vs ")}${participants.length > shownNames.length ? ` 等 ${participants.length} 位` : ""}`;
  const count = Number(summary.output?.players || replay.participants || participants.length) || 0;
  const groups = inputs.map(input => Number(input.playerCount || input.participants?.length) || 1);
  const single = groups.length === 1;
  const groupText = groups.length <= 8
    ? `${groups.join(" + ")} 位车手`
    : `${groups.slice(0, 8).join(" + ")} …（共 ${groups.length} 份）`;
  const finish = Number(replay.raceMs);
  result.hidden = false;
  result.innerHTML = `<div class="spectateResultText">
      <b>${esc(summary.displayName || replay.track?.name || summary.trackName || "KSV 合成赛事")} · ${count || "多"} 人同场</b>
      <span>${esc(names || `${count} 位车手`)} · ${groupText} · ${Number(replay.laps) || 0} 圈 · ${Number.isFinite(finish) ? `最好成绩 ${raceTime(finish / 1000)}` : "等待观看"}</span>
    </div>
    <div class="spectateResultActions">
      <button type="button" class="small" data-spectate-watch="${esc(replay.id || "")}">再次观看</button>
      ${ksv.download ? `<a class="small spectateDownload" href="${esc(ksv.download)}" download>${single ? "下载 KSV 副本" : "下载合并 KSV"}</a>` : ""}
    </div>`;
}

async function loadSpectateReplays(force = false) {
  if (typeof loadReplays === "function") await loadReplays(force);
}

async function showSpectateResult(result, successText) {
  S.spectateResult = result;
  await loadSpectateReplays(true);
  renderSpectatePage();
  const item = S.replays.find(row => row.id === result.replay?.id && !row.error);
  if (item) openReplay(item.id);
  if (successText) note(true, successText);
}

async function mergeSpectate() {
  if (S.spectateBusy || spectateFiles.length < 1) return;
  if (spectateFiles.reduce((sum, file) => sum + file.size, 0) > 64 * 1024 * 1024) {
    S.spectateError = "KSV 文件合计不能超过 64 MB。";
    renderSpectatePage();
    return;
  }
  S.spectateBusy = true;
  S.spectateError = "";
  renderSpectatePage();
  const status = $("#spectateStatus");
  if (status) status.textContent = spectateFiles.length === 1
    ? "正在读取 KSV 并生成回放…"
    : `正在读取 ${spectateFiles.length} 份录像、统一倒计时并生成回放…`;
  try {
    const data = await Promise.all(spectateFiles.map(spectateBase64));
    const response = await fetch("/api/ksv-merge", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ files: spectateFiles.map((file, index) => ({ name: file.name, data: data[index] })) }),
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || !result.ok) throw new Error(result.error || `合并失败（${response.status}）`);
    const summary = result.summary || {};
    const count = Number(summary.output?.players || result.replay?.participants) || 0;
    await showSpectateResult(result, spectateFiles.length === 1
      ? `已载入 ${summary.displayName || summary.trackName || "KSV 赛事"}：${count || "多"} 位车手。`
      : `已合并 ${summary.displayName || summary.trackName || "KSV 赛事"}：${count || "多"} 位车手同场。合并 KSV 可下载。`);
  } catch (error) {
    S.spectateError = error.message || String(error);
    note(false, "KSV 合并失败：" + S.spectateError);
  } finally {
    S.spectateBusy = false;
    renderSpectatePage();
  }
}

// ---- KSV 文件库 ----
let ksvLibrary = null;
let ksvLibraryBusy = false;
let ksvLibraryError = "";
let ksvLibrarySelected = new Set();
let ksvLibrarySort = "map";

function ksvLibraryKart(id) {
  return (S.o?.karts || []).find(kart => kart.id === id)?.name || `车型 ${id}`;
}

function ksvLibraryTime(ms) {
  return Number.isFinite(Number(ms)) && Number(ms) > 0 ? raceTime(Number(ms) / 1000) : "无成绩";
}

function ksvLibraryPeople(names, limit = 6) {
  const values = (names || []).filter(Boolean);
  if (!values.length) return "未记录";
  return `${values.slice(0, limit).join("、")}${values.length > limit ? ` 等 ${values.length} 位` : ""}`;
}

function ksvLibraryRoster(entry, limit = 4) {
  const rows = (entry.participants || []).filter(player => player?.name);
  if (!rows.length) return "车手未记录";
  const shown = rows.slice(0, limit).map(player => `${player.name}（${ksvLibraryKart(player.kart)}）`);
  return `${shown.join("、")}${rows.length > limit ? ` 等 ${rows.length} 位` : ""}`;
}

function ksvLibraryKarts(ids, limit = 8) {
  const values = [...new Set(ids || [])];
  if (!values.length) return "未记录";
  return `${values.slice(0, limit).map(ksvLibraryKart).join("、")}${values.length > limit ? ` 等 ${values.length} 种` : ""}`;
}

function ksvLibrarySelectable(entry) {
  return Boolean(entry?.ok);
}

function ksvLibraryGroups() {
  const groups = [...(ksvLibrary?.groups || [])];
  const nameOrder = (a, b) => (a.trackLabel || a.track).localeCompare(b.trackLabel || b.track, "zh-CN")
    || a.track.localeCompare(b.track);
  const time = value => Number.isFinite(Number(value)) && Number(value) > 0 ? Number(value) : null;
  if (ksvLibrarySort === "files") {
    groups.sort((a, b) => b.count - a.count || nameOrder(a, b));
  } else if (ksvLibrarySort === "players") {
    groups.sort((a, b) => b.playerCount - a.playerCount || nameOrder(a, b));
  } else if (ksvLibrarySort === "fastest" || ksvLibrarySort === "slowest") {
    const direction = ksvLibrarySort === "fastest" ? 1 : -1;
    groups.sort((a, b) => {
      const left = time(a[`${ksvLibrarySort}Ms`]);
      const right = time(b[`${ksvLibrarySort}Ms`]);
      if (left === null && right === null) return nameOrder(a, b);
      if (left === null) return 1;
      if (right === null) return -1;
      return (left - right) * direction || nameOrder(a, b);
    });
  } else {
    groups.sort(nameOrder);
  }
  return groups;
}

function ksvLibrarySyncSelection() {
  if (ksvLibrary) {
    const valid = new Set(ksvLibrary.entries.filter(ksvLibrarySelectable).map(entry => entry.path));
    ksvLibrarySelected = new Set([...ksvLibrarySelected].filter(path => valid.has(path)));
  }
  const count = ksvLibrarySelected.size;
  const button = $("#ksvLibraryMergeSelected");
  if (button) {
    button.disabled = Boolean(S.spectateBusy || ksvLibraryBusy) || !count;
    button.textContent = `合并选中（${count}）`;
  }
  const all = $("#ksvLibrarySelectAll");
  if (all && ksvLibrary) {
    const valid = ksvLibrary.entries.filter(ksvLibrarySelectable);
    all.checked = valid.length > 0 && valid.every(entry => ksvLibrarySelected.has(entry.path));
    all.indeterminate = valid.some(entry => ksvLibrarySelected.has(entry.path)) && !all.checked;
  }
  const text = $("#ksvLibrarySelectionText");
  if (text) {
    text.textContent = count ? `已选择 ${count} 份；合并时会按 MD5 自动去掉内容完全相同的重复文件。`
      : "也可以直接点地图列表里的“合并本图全部”。";
  }
}

function renderKsvLibrary() {
  const path = $("#ksvLibraryPath");
  if (path) path.textContent = ksvLibrary?.folder || "webclone/local/ksv-library/";
  const duplicates = ksvLibrary?.entries?.filter(entry => entry.duplicateOf).length || 0;
  const status = $("#ksvLibraryStatus");
  if (status) {
    status.classList.toggle("bad", Boolean(ksvLibraryError));
    if (ksvLibraryError) status.textContent = ksvLibraryError;
    else if (ksvLibraryBusy && !ksvLibrary) status.textContent = "正在扫描 KSV 文件库并读取录像信息…";
    else if (!ksvLibrary) status.textContent = "正在读取 KSV 文件库…";
    else {
      const stats = ksvLibrary.stats || {};
      status.textContent = `${stats.files || 0} 份 KSV · ${stats.maps || 0} 张地图 · ${stats.players || 0} 位车手`
        + (stats.errors ? ` · ${stats.errors} 份无法读取` : "")
        + (duplicates ? ` · ${duplicates} 份内容重复` : "")
        + "。文件名不影响识别；放进文件夹后点“重新扫描”。";
    }
  }
  const dedupe = $("#ksvLibraryDedupe");
  if (dedupe) {
    dedupe.disabled = Boolean(S.spectateBusy || ksvLibraryBusy) || !duplicates;
    dedupe.textContent = duplicates ? `清理重复（${duplicates}）` : "清理重复";
    dedupe.title = duplicates
      ? `按 MD5 保留每份内容的一份，删除其余 ${duplicates} 份重复 KSV`
      : "没有发现内容完全相同的 KSV";
  }
  const grid = $("#ksvMapGrid");
  if (grid) {
    const groups = ksvLibraryGroups();
    grid.innerHTML = groups.length ? groups.map(group => `
      <div class="ksvMapRow" role="listitem">
        <span class="ksvMapThumb">
          <b aria-hidden="true">地</b>
          <img src="/img/${encodeURIComponent(group.track)}" alt="" loading="lazy" draggable="false" onerror="this.remove()">
          ${/_rvs$/i.test(group.track) ? '<i class="reverseMark" aria-label="反向地图"></i>' : ""}
        </span>
        <div class="ksvMapMain">
          <div class="ksvMapTitle"><b>${esc(group.trackLabel || group.track)}</b><small>${esc(group.track)} · ${group.count} 份${group.uniqueCount !== group.count ? `（去重 ${group.uniqueCount}）` : ""} · ${group.playerCount} 位车手</small></div>
          <div class="ksvMapPeople"><span>车手：${esc(ksvLibraryPeople(group.players))}</span><span>车型：${esc(ksvLibraryKarts(group.karts))}</span></div>
          <div class="ksvMapTimes"><span>最快 <b>${ksvLibraryTime(group.fastestMs)}</b></span><span>最慢 <b>${ksvLibraryTime(group.slowestMs)}</b></span></div>
        </div>
        <button type="button" class="small" data-ksv-merge-track="${esc(group.track)}" ${S.spectateBusy || ksvLibraryBusy ? "disabled" : ""}>合并本图全部</button>
      </div>`).join("")
      : `<div class="ksvLibraryEmpty">还没有 KSV。把文件放进上面的文件夹，或点“批量导入”。</div>`;
  }
  const list = $("#ksvFileList");
  if (list) {
    const entries = ksvLibrary?.entries || [];
    list.innerHTML = entries.length ? entries.map(entry => {
      const karts = (entry.karts || []);
      const duplicate = Boolean(entry.duplicateOf);
      return `<div class="ksvFileRow${entry.ok ? "" : " bad"}" role="listitem">
        <input type="checkbox" data-ksv-select="${esc(entry.path)}" ${ksvLibrarySelected.has(entry.path) ? "checked" : ""} ${ksvLibrarySelectable(entry) ? "" : "disabled"} aria-label="选择 ${esc(entry.name)}">
        <div class="ksvFileName"><b title="${esc(entry.path)}">${esc(entry.name)}</b><small>${esc(entry.trackLabel || entry.track || "未知地图")} · ${spectateBytes(entry.size)}${entry.recordingMs ? ` · 录像 ${Math.round(entry.recordingMs / 1000)} 秒` : ""}</small></div>
        <div class="ksvFilePeople">${esc(ksvLibraryRoster(entry))}</div>
        <div class="ksvFileMeta">${esc(ksvLibraryKarts(karts))}</div>
        <div class="ksvFileBest ${entry.bestMs ? "" : "miss"}" title="KSV 内记录的最好成绩">${ksvLibraryTime(entry.bestMs)}</div>
        <div class="ksvFileActions">
          ${duplicate ? '<span class="ksvFileBadge warn">重复内容</span>' : entry.ok ? `<span class="ksvFileBadge">${entry.playerCount} 人</span>` : `<span class="ksvFileBadge warn" title="${esc(entry.error || "")}">无法读取</span>`}
          <button type="button" class="small ksvDelete" data-ksv-delete="${esc(entry.path)}" ${ksvLibraryBusy || S.spectateBusy ? "disabled" : ""}>删除</button>
        </div>
      </div>`;
    }).join("") : `<div class="ksvLibraryEmpty">文件库是空的。</div>`;
  }
  ksvLibrarySyncSelection();
}

async function loadKsvLibrary(force = false) {
  if (ksvLibraryBusy) return;
  ksvLibraryBusy = true;
  ksvLibraryError = "";
  renderKsvLibrary();
  try {
    const response = await fetch(`/api/ksv-library${force ? "?force=1" : ""}`);
    const result = await response.json().catch(() => ({}));
    if (!response.ok || !result.ok) throw new Error(result.error || `读取 KSV 文件库失败（${response.status}）`);
    ksvLibrary = result;
  } catch (error) {
    ksvLibraryError = error.message || String(error);
  } finally {
    ksvLibraryBusy = false;
    renderKsvLibrary();
  }
}

async function uploadKsvLibrary(files) {
  const chosen = [...files].filter(file => file && /\.ksv$/i.test(file.name));
  if (!chosen.length) {
    note(false, "请选择 .ksv 录像文件。");
    return;
  }
  const tooLarge = chosen.find(file => file.size > 32 * 1024 * 1024);
  if (tooLarge) {
    note(false, `${tooLarge.name} 超过 32 MB，未导入。`);
    return;
  }
  if (chosen.reduce((sum, file) => sum + file.size, 0) > 96 * 1024 * 1024) {
    note(false, "一次导入的 KSV 合计不能超过 96 MB。");
    return;
  }
  ksvLibraryBusy = true;
  ksvLibraryError = "";
  renderKsvLibrary();
  const status = $("#ksvLibraryStatus");
  if (status) status.textContent = `正在导入 ${chosen.length} 份 KSV…`;
  try {
    const payload = [];
    for (let index = 0; index < chosen.length; index += 1) {
      if (status) status.textContent = `正在读取 ${index + 1}/${chosen.length}：${chosen[index].name}`;
      payload.push({ name: chosen[index].name, data: await spectateBase64(chosen[index]) });
    }
    const response = await fetch("/api/ksv-library-upload", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ files: payload }),
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || !result.ok) throw new Error(result.error || `导入失败（${response.status}）`);
    note(true, `KSV 导入完成：新增 ${result.added || 0} 份，跳过重复 ${result.duplicates || 0} 份。`);
    ksvLibraryBusy = false;
    await loadKsvLibrary(true);
  } catch (error) {
    ksvLibraryError = error.message || String(error);
    note(false, "KSV 导入失败：" + ksvLibraryError);
  } finally {
    ksvLibraryBusy = false;
    renderKsvLibrary();
  }
}

async function dedupeKsvLibrary() {
  if (ksvLibraryBusy || S.spectateBusy) return;
  const duplicates = ksvLibrary?.entries?.filter(entry => entry.duplicateOf).length || 0;
  if (!duplicates) return;
  if (!confirm(`按 MD5 检查到 ${duplicates} 份重复 KSV。将保留每组内容的一份，删除其余 ${duplicates} 份文件，确认继续？`)) return;
  ksvLibraryBusy = true;
  ksvLibraryError = "";
  renderKsvLibrary();
  try {
    const response = await fetch("/api/ksv-library-dedupe", { method: "POST" });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || !result.ok) throw new Error(result.error || `清理重复失败（${response.status}）`);
    for (const path of result.removedPaths || []) ksvLibrarySelected.delete(path);
    note(true, `已按 MD5 清理 ${result.removed || 0} 份重复 KSV。`);
    ksvLibraryBusy = false;
    await loadKsvLibrary(true);
  } catch (error) {
    ksvLibraryError = error.message || String(error);
    note(false, "清理重复 KSV 失败：" + ksvLibraryError);
  } finally {
    ksvLibraryBusy = false;
    renderKsvLibrary();
  }
}

async function mergeKsvLibrary(payload, label) {
  if (S.spectateBusy || ksvLibraryBusy) return;
  S.spectateBusy = true;
  ksvLibraryError = "";
  renderKsvLibrary();
  renderSpectatePage();
  try {
    const response = await fetch("/api/ksv-library-merge", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || !result.ok) throw new Error(result.error || `合并失败（${response.status}）`);
    const summary = result.summary || {};
    const count = Number(summary.output?.players || result.replay?.participants) || 0;
    await showSpectateResult(result, `已合并 ${label}：${count || "多"} 位车手同场。合并 KSV 可下载。`);
  } catch (error) {
    ksvLibraryError = error.message || String(error);
    note(false, "KSV 文件库合并失败：" + ksvLibraryError);
  } finally {
    S.spectateBusy = false;
    renderKsvLibrary();
    renderSpectatePage();
  }
}

async function deleteKsvLibrary(entry) {
  if (!entry || ksvLibraryBusy || S.spectateBusy) return;
  if (!confirm(`从 KSV 文件库删除「${entry.name}」？这会删除文件夹里的原文件。`)) return;
  ksvLibraryBusy = true;
  ksvLibraryError = "";
  try {
    const response = await fetch("/api/ksv-library-delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: entry.path }),
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || !result.ok) throw new Error(result.error || `删除失败（${response.status}）`);
    ksvLibrarySelected.delete(entry.path);
    note(true, `已从 KSV 文件库删除 ${entry.name}。`);
    ksvLibraryBusy = false;
    await loadKsvLibrary(true);
  } catch (error) {
    ksvLibraryError = error.message || String(error);
    note(false, "删除 KSV 失败：" + ksvLibraryError);
  } finally {
    ksvLibraryBusy = false;
    renderKsvLibrary();
  }
}

$("#spectateAddButton")?.addEventListener("click", () => $("#spectateFilesInput")?.click());
$("#spectateFilesInput")?.addEventListener("change", event => {
  const input = event.currentTarget;
  addSpectateFiles(input.files || []);
  input.value = "";
});
$("#spectateClearButton")?.addEventListener("click", () => {
  if (S.spectateBusy) return;
  spectateFiles = [];
  S.spectateResult = null;
  S.spectateError = "";
  renderSpectatePage();
});
$("#spectateFiles")?.addEventListener("click", event => {
  const button = event.target.closest("[data-spectate-remove]");
  if (!button || S.spectateBusy) return;
  const index = Number(button.dataset.spectateRemove);
  if (!Number.isInteger(index) || index < 0 || index >= spectateFiles.length) return;
  spectateFiles.splice(index, 1);
  S.spectateResult = null;
  S.spectateError = "";
  renderSpectatePage();
});
const spectateDrop = $("#spectateFiles");
spectateDrop?.addEventListener("dragover", event => {
  event.preventDefault();
  spectateDrop.classList.add("dragging");
});
spectateDrop?.addEventListener("dragleave", () => spectateDrop.classList.remove("dragging"));
spectateDrop?.addEventListener("drop", event => {
  event.preventDefault();
  spectateDrop.classList.remove("dragging");
  addSpectateFiles(event.dataTransfer?.files || []);
});

$("#spectateMergeButton")?.addEventListener("click", () => void mergeSpectate());
$("#spectateRefresh")?.addEventListener("click", () => void loadSpectateReplays(true));
$("#spectateResult")?.addEventListener("click", event => {
  const button = event.target.closest("[data-spectate-watch]");
  if (!button) return;
  const id = button.dataset.spectateWatch;
  if (id) openReplay(id);
});

$("#ksvLibraryRefresh")?.addEventListener("click", () => void loadKsvLibrary(true));
$("#ksvLibraryDedupe")?.addEventListener("click", () => void dedupeKsvLibrary());
$("#ksvMapSort")?.addEventListener("change", event => {
  ksvLibrarySort = event.currentTarget.value;
  renderKsvLibrary();
});
$("#ksvLibraryOpen")?.addEventListener("click", async () => {
  try {
    const response = await fetch("/api/ksv-library-open", { method: "POST" });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || !result.ok) throw new Error(result.error || "打开文件夹失败。");
    note(true, `已打开 KSV 文件夹：${result.folder}`);
  } catch (error) {
    note(false, error.message || String(error));
  }
});
$("#ksvLibraryUpload")?.addEventListener("click", () => $("#ksvLibraryInput")?.click());
$("#ksvLibraryInput")?.addEventListener("change", event => {
  const input = event.currentTarget;
  void uploadKsvLibrary(input.files || []);
  input.value = "";
});
$("#ksvLibrarySelectAll")?.addEventListener("change", event => {
  if (!ksvLibrary) return;
  ksvLibrarySelected = event.currentTarget.checked
    ? new Set(ksvLibrary.entries.filter(ksvLibrarySelectable).map(entry => entry.path))
    : new Set();
  renderKsvLibrary();
});
$("#ksvLibraryClearSelect")?.addEventListener("click", () => {
  ksvLibrarySelected = new Set();
  renderKsvLibrary();
});
$("#ksvLibraryMergeSelected")?.addEventListener("click", () => {
  if (!ksvLibrary || !ksvLibrarySelected.size) return;
  const chosen = ksvLibrary.entries.filter(entry => ksvLibrarySelected.has(entry.path));
  const tracks = new Set(chosen.map(entry => entry.track));
  if (tracks.size !== 1) {
    note(false, "一次只能合并同一张地图的 KSV；请只选同一张图的文件。");
    return;
  }
  void mergeKsvLibrary({ paths: chosen.map(entry => entry.path) }, chosen[0].trackLabel || chosen[0].track);
});
$("#ksvLibrary")?.addEventListener("click", event => {
  const trackButton = event.target.closest("[data-ksv-merge-track]");
  if (trackButton && ksvLibrary) {
    const group = ksvLibrary.groups.find(row => row.track === trackButton.dataset.ksvMergeTrack);
    if (group) void mergeKsvLibrary({ track: group.track }, group.trackLabel || group.track);
    return;
  }
  const deleteButton = event.target.closest("[data-ksv-delete]");
  if (deleteButton && ksvLibrary) {
    const entry = ksvLibrary.entries.find(row => row.path === deleteButton.dataset.ksvDelete);
    if (entry) void deleteKsvLibrary(entry);
  }
});
$("#ksvLibrary")?.addEventListener("change", event => {
  const box = event.target.closest("[data-ksv-select]");
  if (!box) return;
  if (box.checked) ksvLibrarySelected.add(box.dataset.ksvSelect);
  else ksvLibrarySelected.delete(box.dataset.ksvSelect);
  ksvLibrarySyncSelection();
});
const ksvLibraryDrop = $("#ksvLibrary");
ksvLibraryDrop?.addEventListener("dragover", event => {
  event.preventDefault();
  ksvLibraryDrop.classList.add("dragging");
});
ksvLibraryDrop?.addEventListener("dragleave", () => ksvLibraryDrop.classList.remove("dragging"));
ksvLibraryDrop?.addEventListener("drop", event => {
  event.preventDefault();
  ksvLibraryDrop.classList.remove("dragging");
  void uploadKsvLibrary(event.dataTransfer?.files || []);
});

renderSpectatePage();
renderKsvLibrary();
if (S.view === "spectate") void loadKsvLibrary();
