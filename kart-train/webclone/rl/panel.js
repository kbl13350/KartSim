const kartName = () => S.o ? ((S.o.karts || []).find(k => k.id === S.kart) || {}).name || `车型 ${S.kart}` : `车型 ${S.kart}`;
const COLORS = ["#4c9aff", "#ff9a2e", "#3fb950", "#d58cff", "#ffd84d", "#ff6f91", "#4fd6c8", "#aab4c0"];
const KIND = ["没有加速", "氮气", "小喷", "起步冲刺"];
const KIND_LINE = ["#e8eef5", "#ff9a2e", "#ffd84d", "#ff6fb1"], KIND_STRIP = ["#27313d", "#ff9a2e", "#ffd84d", "#ff6fb1"];

async function act(button, body, question) {
  if (question && !confirm(question)) return;
  const label = button.textContent;
  button.disabled = true;
  button.textContent = "处理中…";
  try {
    const result = await postJsonResult("/api/do", body);
    // A command that sends a job out first lists every file of the training package: left out, it buries the answer.
    const text = (result.text || result.error || "").split("\n").filter(line => !line.startsWith("RESULT packed ")).join("\n").trim();
    note(Boolean(result.ok), text || "没有返回内容");
  } catch (error) {
    note(false, "面板程序没有回应（那个黑窗口是不是被关了？）：" + error.message);
  }
  button.textContent = label;
  button.disabled = false;
  await refresh();
}

async function updateDriver() {
  if (S.driverSubmitting || (S.o?.driverUpdates || []).some(task => task.state === "running")) return;
  S.driverSubmitting = true;
  renderActiveJobs();
  try {
    const result = await postJsonResult("/api/do", { action: "driver-update-all" });
    if (result.ok && result.task) {
      // Keep the button busy until the first overview containing this task arrives.
      S.o.driverUpdates = [{ id: result.task, key: ["driver-update-all"], state: "running" }, ...(S.o.driverUpdates || [])];
    }
    note(Boolean(result.ok), result.text || result.error || "没有返回内容");
  } catch (error) {
    note(false, "更新请求没有收到回应，请等待面板刷新后重试：" + error.message);
  } finally {
    S.driverSubmitting = false;
    renderActiveJobs();
    await refresh();
  }
}

async function downloadModel(button) {
  const { job, which } = button.dataset, label = button.textContent;
  if (S.transferBusy) return;
  S.transferBusy = true;
  button.disabled = true;
  button.textContent = "正在导出…";
  try {
    const response = await fetch("/api/model-export?" + new URLSearchParams({ job, which }));
    if (!response.ok) {
      const result = await response.json().catch(() => ({}));
      throw new Error(result.error || `导出失败（${response.status}）`);
    }
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = response.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/)?.[1] || `${job}-${which}.pt`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    note(true, `已开始下载${which === "best" ? "最快模型" : "最后模型"}：${link.download}`);
  } catch (error) {
    note(false, "模型导出失败：" + error.message);
  } finally {
    S.transferBusy = false;
    button.textContent = label;
    button.disabled = false;
  }
}

/** The best model's race as the per-tick key file: the panel drives it once (a few seconds) and sends the JSON. */
async function downloadKeys(button) {
  const { job } = button.dataset, label = button.textContent;
  if (S.transferBusy) return;
  S.transferBusy = true;
  button.disabled = true;
  button.textContent = "正在生成指法…";
  try {
    const response = await fetch("/api/keys-export?" + new URLSearchParams({ job }));
    if (!response.ok) {
      const result = await response.json().catch(() => ({}));
      throw new Error(result.error || `导出失败（${response.status}）`);
    }
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = response.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/)?.[1] || `${job}-keys.json`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    note(true, `已开始下载最好模型的指法：${link.download}。可在“离线驾驶 → 指法重放”导入，或到“KSV 录像 → 指法”转成游戏录像。`);
  } catch (error) {
    note(false, "指法导出失败：" + error.message);
  } finally {
    S.transferBusy = false;
    button.textContent = label;
    button.disabled = false;
  }
}

const jobAtFrequency = job => (job.repeat ?? 2) === taskRepeatNow();
const jobAtRace = job => {
  const race = taskRaceNow();
  return (job.mode || "个人") === race.mode
    && (job.speedVersion || "国服") === race.speedVersion
    && (job.speedTier || "标准") === race.speedTier
    && (job.build || "") === (race.build || "");  // a built kart's jobs are not the stock kart's
};
const taskRaceLabel = () => {
  const race = taskRaceNow();
  return `${race.mode} · ` + (race.speedVersion === "国服"
    ? race.speedTier : `${race.speedVersion} · ${race.speedTier}`)
    + (race.build ? ` · 改装 ${buildShort(race.build)}` : "");
};
const jobAtSelection = job => jobAtFrequency(job) && jobAtRace(job);
const replayAtFrequency = replay => (replay.repeat ?? 2) === taskRepeatNow();
const currentBestOf = d => Math.min(...d.jobs.filter(job => jobAtSelection(job) && job.best != null && !job.oldRules).map(job => job.best),
  ...d.replays.filter(replay => replayAtFrequency(replay) && !replay.diagnostic && !replay.oldRules).map(replay => replay.seconds), d.verified?.seconds ?? Infinity);
const historicalBestOf = d => Math.min(...d.jobs.filter(job => jobAtSelection(job) && job.best != null).map(job => job.best),
  ...d.replays.filter(replay => replayAtFrequency(replay) && !replay.diagnostic).map(replay => replay.seconds), Infinity);
const mapJobsBest = d => Math.min(...(d?.allJobs || []).filter(jobAtSelection).map(job => job.best).filter(Number.isFinite), Infinity);
const bestOf = d => Math.min(Number.isFinite(d?.mapBest) ? d.mapBest : Infinity, mapJobsBest(d),
  currentBestOf(d) < Infinity ? currentBestOf(d) : historicalBestOf(d));
const freeSlots = machine => machine.available ?? (machine.job ? 0 : 1);
const panelMachines = o => (o?.machines || []).filter(m => !o?.localOnly || workerIsLocal(m));
const usable = machine => machine.approved && machine.online && freeSlots(machine) > 0;

function renderChecks() {
  const o = S.o || {machines: [], serviceStartup: {state: "idle"}, hub: false, live: false, join: "",
    panelPort: 8890, livePort: 8895, workerPort: 8892};
  const online = panelMachines(o).filter(m => m.approved && m.online);
  const env = S.environment || {state: "checking", items: []};
  const envBad = (env.items || []).filter(row => row.status === "bad").length;
  const envWarn = (env.items || []).filter(row => row.status === "warn").length;
  const envState = env.state === "checking" ? "检查中…" : envBad ? `${envBad} 项需要处理` : envWarn ? `${envWarn} 项需要留意` : "正常";
  const envClass = env.state === "checking" ? "warn" : envBad ? "bad" : envWarn ? "warn" : "ok";
  const envItems = env.state === "checking" ? `<div class="dim">正在后台检查，页面可以继续使用。</div>` : (env.items || []).map(row => `<div class="environmentRow ${row.status}"><span>${esc(row.name)}</span><span><span class="envState">${row.status === "ok" ? "好" : row.status === "warn" ? "警告" : "缺"}</span> · ${esc(row.detail)}</span>${row.fix ? `<button class="small environmentRepair" data-act="environment-repair">修复</button>` : ""}</div>`).join("") + (env.setup ? `<details><summary class="dim">setup 检查完整输出</summary><div class="environmentSetup">${esc(env.setup)}</div></details>` : "");
  const starting = o.serviceStartup?.state === "starting", stopping = o.serviceStartup?.state === "stopping", startError = o.serviceStartup?.state === "failed";
  const busy = starting || stopping;
  put("checks", `<details class="check environmentCheck ${envClass}"><summary><i></i><div><b>环境检查</b><span role="status">${envState}</span></div></summary><div class="environmentDetails">${envItems}</div></details>
    <div class="check ${busy ? "warn" : o.hub ? "ok" : "bad"}" title="${esc(o.serviceStartup?.text || "控制派活程序和本机 worker")}"><i></i><div><b>派活程序</b><span role="status">${stopping ? "正在保存并停止服务…" : starting ? "正在启动服务…" : startError ? esc(o.serviceStartup.text) : o.hub ? "运行中" : "已停止"}</span></div><button class="small ${o.hub ? "" : "primary"}" data-act="${o.hub ? "services-stop" : "services-start"}" ${busy ? "disabled" : ""}>${stopping ? "正在停止…" : starting ? "正在启动…" : o.hub ? "停止后台服务" : "启动后台服务"}</button></div>
    <div class="check ${startError ? "bad" : online.length ? "ok" : "warn"}" title="${esc(o.serviceStartup?.text || "")}"><i></i><div><b>本机 worker</b><span>${starting ? "正在接入…" : startError ? "自动接入失败（悬停查看）" : online.length ? "在线" : "未在线"}</span></div></div>`);
}

function renderLiveControl() {
  const live = Boolean(S.o?.live);
  const liveHelp = "启动本机游戏页面和 AI 司机服务。启动后“打开游戏”是原样的游戏；“AI 驾驶”是带驾驶模式面板的同一个游戏，可选择 AI 开、自己开或指法重放。";
  put("liveTop", `<div class="liveTopControls ${live ? "on" : "off"}">
    <span class="liveTopState" role="status" title="${liveHelp}"><i></i><b>游戏本体 / AI 司机</b><span>${live ? "已启动" : "未启动"}</span></span>
    ${live
      ? `<button type="button" class="liveTopButton" data-open="live" title="打开本机游戏，画面和正式游戏一样，由你自己开">打开游戏</button><button type="button" class="liveTopButton" data-open="live-ai" title="打开带“驾驶模式”面板和 AI 司机列表的游戏页面：看 AI 开车、指法重放、导出上一场指法">AI 驾驶</button><button type="button" class="liveTopButton" data-act="live-restart" title="重新打包并加载最新 AI 司机；游戏页会短暂断开">重启</button><button type="button" class="liveTopButton danger" data-act="live-stop" title="关闭游戏本体和 AI 司机服务">关闭</button>`
      : `<button type="button" class="liveTopButton primary" data-act="launch" data-what="live" title="${liveHelp}">启动</button>`}
  </div>`);
}

function driverUpdateControls() {
  if (!S.o) return "";
  const working = (S.o.driverUpdates || []).find(task => task.state === "running");
  const busy = S.driverSubmitting || Boolean(working);
  const pending = (S.o.driverInventory || []).filter(row => ["missing", "outdated", "failed", "waiting", "updating"].includes(row.state)).length;
  const hint = !S.o.canUpdateDrivers ? "重启训练面板程序后可使用此功能，训练不受影响。"
    : working?.title || "覆盖所有地图和车型，包含已结束的训练；失败保留原司机，完成后刷新游戏页面。";
  const progress = working?.total ? `${working.completed || 0}/${working.total}` : "";
  return `<div class="driverSummary"><span class="dim" role="status">${busy ? `正在准备 ${progress}` : S.o.canUpdateDrivers ? `待更新 ${pending} 个组合` : "司机状态待加载"}</span><button class="small" data-act="driver-update-all" ${busy || !S.o.canUpdateDrivers || !pending ? "disabled" : ""} title="${esc(hint)}">${busy ? "正在准备…" : "更新所有未更新司机"}</button></div>`;
}

function transferTab(tab, focus = false) {
  S.transferTab = tab === "keys" ? "keys" : "model";
  for (const key of ["model", "keys"]) {
    const selected = key === S.transferTab, button = $("#" + key + "Tab");
    button.setAttribute("aria-selected", String(selected)); button.tabIndex = selected ? 0 : -1;
    $("#" + key + "Panel").hidden = !selected;
    if (selected && focus) button.focus();
  }
}
function ksvJobs() {
  return (S.o?.jobs || []).filter(job => job.model)
    .sort((a, b) => (a.best ?? Infinity) - (b.best ?? Infinity) || a.name.localeCompare(b.name));
}
function openTransfer(job = null) {
  if (job) S.transferJob = job;
  transferTab("model"); renderKsvTools(); renderKsvFile();
  $("#transferDialog").showModal();
}
function renderKsvTools() {
  const jobs = ksvJobs();
  if (!jobs.some(job => job.name === S.transferJob)) S.transferJob = jobs[0]?.name || null;
  renderBestKsv(jobs.find(job => job.name === S.transferJob) || null, jobs);
}
function renderBestKsv(job, jobs = ksvJobs()) {
  const tasks = (S.o?.tasks || []).filter(task => task.key[0] === "ksv-best" && task.key[1] === job?.name);
  const task = tasks[0], busy = S.bestKsvSubmitting || (S.o?.tasks || []).some(task => task.key[0] === "ksv-best" && task.state === "running");
  const ready = task?.state === "done" && task.download;
  const select = jobs.length ? `<label class="field"><b>训练任务</b><select id="bestKsvJob">${jobs.map(row => `<option value="${esc(row.name)}" ${row.name === job?.name ? "selected" : ""}>${esc(row.name)} · ${esc(jobKartName(row))}${row.best != null ? ` · ${sec(row.best)} 秒` : ""}</option>`).join("")}</select></label>` : "";
  put("bestKsvExport", job
    ? `${select}<p>来源：${esc(job.name)} · ${esc(jobKartName(job))}${job.frequency ? ` · ${esc(job.frequency)}` : ""}${job.best != null ? ` · 训练最好 ${sec(job.best)} 秒` : ""}</p><div class="row"><button data-act="ksv-best" data-job="${esc(job.name)}" ${busy ? "disabled" : ""}>${busy ? "正在制作 KSV…" : "导出最佳模型 KSV"}</button>${ready ? `<a href="${esc(task.download)}" download>下载已生成的 KSV</a>` : ""}</div>${task ? `<p role="status">${esc(task.state === "running" ? "正在后台制作，完成后点下载；可以继续使用面板。" : task.text)}</p>` : ""}`
    : `<div class="transferEmpty">还没有带 best.pt 的训练任务。先完成一次训练，或到“新建任务”导入 PT。</div>`);
}
async function exportBestKsv(button) {
  if (S.bestKsvSubmitting) return;
  S.bestKsvSubmitting = true; button.disabled = true;
  try { await act(button, {action: "ksv-best", job: button.dataset.job}); }
  finally { S.bestKsvSubmitting = false; renderKsvTools(); }
}
function renderKsvFile() {
  const file = $("#importTrajectoryFile")?.files?.[0];
  const selected = Boolean(file) && !S.ksvBusy;
  if ($("#trajectoryFilename")) $("#trajectoryFilename").textContent = file ? `${file.name} · ${(file.size / 1024).toFixed(0)} KB` : "尚未选择文件";
  for (const id of ["downloadKsvButton", "installKsvButton"]) if ($("#" + id)) $("#" + id).disabled = !selected;
  renderFingering();
}

// 指法标准 (FINGERING_STANDARD.md): what the chosen file is, and the standard / slimmed file made from it.
function fingeringText(report) {
  if (!report) return "";
  if (report.error) return report.error;
  if (!report.fingering) return "这不是指法 JSON。";
  const version = report.physicsVersion === 1 ? "旧版物理 v1" : "物理 v2";
  const size = report.coreBytes ? `；精简版约 ${(report.coreBytes / 1024).toFixed(0)} KB` : "";
  const caveats = (report.caveats || []).map(note => ` 注意：${note}。`).join("");
  // Recorded with 自动双喷: the AI 榜 turns it off. The two download buttons write the booster-key taps into the file.
  if (report.dualBoostAuto && (report.standard || report.upgradable))
    return `这份指法是开着“自动双喷”跑出来的，游戏的 AI 榜会关掉自动双喷，直接上传会少掉这些双喷，走偏、撞墙。点“下载标准指法”或“下载精简版”，面板会先把双喷补成按键再给你文件（${version}，${report.ticks} 拍，${report.events} 个按键事件${size}）。${(report.caveats || []).slice(1).map(note => ` 注意：${note}。`).join("")}`;
  if (report.ranked) return `符合指法标准，可直接上传游戏的 AI 榜（${version}，${report.ticks} 拍，${report.events} 个按键事件${size}）。${caveats}`;
  if (report.standard) return `符合指法标准；AI 榜目前不收：${report.ranking.join("；")}。${caveats}`;
  return report.upgradable ? `这是指法标准之前导出的旧指法（${report.problems[0]}）。点“下载标准指法”补齐后即可上传 AI 榜。`
    : `不符合指法标准，也补不出缺的内容：${report.problems.join("；")}。`;
}
function renderFingering() {
  const report = S.fingering?.report, busy = Boolean(S.fingeringBusy);
  if ($("#fingeringStatus")) $("#fingeringStatus").textContent = S.fingering?.message ?? fingeringText(report);
  if ($("#fingeringStandardButton")) $("#fingeringStandardButton").disabled = busy || !report || !report.fingering || (report.standard && !report.dualBoostAuto) || !report.upgradable;
  if ($("#fingeringCoreButton")) $("#fingeringCoreButton").disabled = busy || !report || !report.fingering || !(report.standard || report.upgradable);
}
async function checkFingering() {
  const file = $("#importTrajectoryFile")?.files?.[0];
  S.fingering = file ? { file, report: null } : null; renderFingering();
  if (!file) return;
  let report;
  try {
    const response = await fetch("/api/fingering", { method: "POST", headers: { "Content-Type": "application/json", "X-Fingering-Mode": "check" }, body: file });
    report = await response.json();
  } catch (error) { report = { error: "没能检查这份指法：" + (error.message || error) }; }
  if (S.fingering?.file === file) { S.fingering.report = report; renderFingering(); }
}
async function downloadFingering(mode) {
  const chosen = S.fingering;
  if (!chosen || S.fingeringBusy) return;
  S.fingeringBusy = true; chosen.message = "正在生成…"; renderFingering();
  try {
    const response = await fetch("/api/fingering", { method: "POST", headers: { "Content-Type": "application/json", "X-Fingering-Mode": mode }, body: chosen.file });
    if (!response.ok) { const result = await response.json(); throw new Error(result.error || "没有生成"); }
    const blob = await response.blob(), encoded = response.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/)?.[1];
    const url = URL.createObjectURL(blob), link = document.createElement("a");
    link.href = url; link.download = encoded ? decodeURIComponent(encoded) : "fingering.json"; link.click(); URL.revokeObjectURL(url);
    const note = decodeURIComponent(response.headers.get("X-Fingering-Note") || "");
    chosen.message = `已下载 ${link.download}。${note}`;
  } catch (error) { chosen.message = error.message || String(error); }
  finally { S.fingeringBusy = false; renderFingering(); }
}

async function convertTrajectory(mode) {
  const file = $("#importTrajectoryFile").files[0];
  if (!file || S.ksvBusy) return;
  const status = $("#ksvConvertStatus"), buttons = [$("#downloadKsvButton"), $("#installKsvButton")];
  S.ksvBusy = true; renderKsvFile(); status.textContent = "正在重放指法并制作游戏录像…";
  try {
    if (!file.size || file.size > 32 * 1024 * 1024) throw new Error("指法文件为空或超过 32 MB。");
    const response = await fetch("/api/ksv-convert", { method: "POST", headers: { "Content-Type": "application/json", "X-KSV-Mode": mode }, body: file });
    if (!response.ok) { const result = await response.json(); throw new Error(result.error || "转换失败"); }
    const blob = await response.blob(), name = response.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/)?.[1] || "record.ksv";
    if (mode === "download") {
      const url = URL.createObjectURL(blob), link = document.createElement("a");
      link.href = url; link.download = name; link.click(); URL.revokeObjectURL(url);
      status.textContent = `已生成并下载 ${name}。`;
    } else status.textContent = `已安装为 ${name}，原记录已留底。`;
    const result = decodeURIComponent(response.headers.get("X-KSV-Result") || "");
    if (result) status.textContent += ` ${result}`;
  } catch (error) { status.textContent = error.message || String(error); }
  finally { S.ksvBusy = false; renderKsvFile(); }
}

const PAGE_VIEWS = ["new", "current", "history", "spectate", "demos", "dimensions"];
const isTaskSetupView = () => S.view === "new";
function setView(view, focus = false) {
  S.view = PAGE_VIEWS.includes(view) ? view : "new";
  if (document.body) document.body.dataset.view = S.view;
  localStorage.setItem("panel.view", S.view);
  for (const tab of document.querySelectorAll("[data-view][role=tab]")) {
    const selected = tab.dataset.view === S.view;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    if (selected && focus) tab.focus();
  }
  const modulePages = { new: "newTaskPage", current: "activeJobs", history: "globalTasks",
    spectate: "spectatePage", demos: "demosPage", dimensions: "dimensionsPage" };
  for (const [moduleView, id] of Object.entries(modulePages)) {
    const page = $("#" + id);
    if (page) page.hidden = S.view !== moduleView;
  }
  if (S.view === "history" || S.view === "current") {
    S.jobFilter = S.view === "history" ? "history" : "running";
    localStorage.setItem("panel.jobFilter", S.jobFilter);
    renderGlobalTasks();
    if (S.view === "current" && S.o) scheduleTaskCurves("activeJobs", S.o.activeJobs || []);
    if (S.d) { renderTaskFilters(); renderJobs(); if (S.d.game) drawProgress(); }
  }
  if (S.view === "dimensions") renderDimensionsPage();
  // 示范复盘 lives in panel-demos.js; a panel program from before it serves no such script.
  if (S.view === "demos" && typeof loadDemos === "function") void loadDemos();
  if (S.view === "spectate") {
    renderSpectatePage();
    void loadSpectateReplays();
    if (typeof loadKsvLibrary === "function") void loadKsvLibrary();
  }
  if (S.view === "new") refresh();
}

function renderDimensionsPage() {
  let index = 0;
  const groups = OBSERVATION_GROUPS.map(group => {
    const start = index;
    const rows = group.rows.map(([name, detail]) => `<tr><td class="obsIndex">${index++}</td><td>${esc(name)}</td><td>${esc(detail)}</td></tr>`).join("");
    return `<tbody><tr class="obsGroup"><th colspan="3">${esc(group.name)} · ${group.rows.length} 维（第 ${start}–${index - 1} 维）</th></tr>${rows}</tbody>`;
  }).join("");
  const stats = OBSERVATION_GROUPS.map(group => `<span><b>${group.rows.length}</b> ${esc(group.name)}</span>`).join("");
  put("dimensionsBody", `<div class="dimensionsIntro"><div><h2>当前观测维度</h2><p>模型输入固定为 ${OBSERVATION_DIM_COUNT} 维。顺序与训练端 <code>observe()</code> 一致；旧的 76 / 78 / 80 维布局已淘汰。</p></div><div class="dimensionsStats">${stats}</div></div>
    <div class="dimensionsTableWrap"><table class="dimensionsTable"><thead><tr><th>维度</th><th>名称</th><th>取值 / 含义</th></tr></thead>${groups}</table></div>`);
}

function speedHelpHTML() {
  const rows = SPEED_RANKING.map((row, index) =>
    `<tr${index < 2 ? ' class="speedTop"' : ""}><td class="num">${index + 1}</td><td>${esc(row.version)}</td><td>${esc(row.tier)}</td><td class="num speedRelative">${row.relative.toFixed(1)}%</td></tr>`).join("");
  return `<div class="speedHelpIntro"><b>按理论极速从快到慢</b><span>同一辆车、无加速状态估算；国服 · 标准 = 100%</span></div>
    <table class="speedHelpTable"><thead><tr><th>排名</th><th>版本</th><th>档位</th><th>相对标准</th></tr></thead><tbody>${rows}</tbody></table>
    <p class="speedHelpNote">百分比越高越快。韩服复古 · Pro 与国服复古 · Pro 几乎并列最快；国服 · 标准与无限的理论极速相同。</p>`;
}

function openSpeedHelp() {
  const body = $("#speedHelpBody");
  if (body) body.innerHTML = speedHelpHTML();
  const dialog = $("#speedHelpDialog");
  if (dialog && !dialog.open) dialog.showModal();
}

function closeSpeedHelp() {
  $("#speedHelpDialog")?.close();
}

function syncTaskPrimary() {
  const start = $("#taskStartButton"), next = $("#taskNextButton"), custom = $("#taskCustomButton");
  if (!start || !next || !custom) return;
  const d = S.d, simple = S.taskLevel === "simple", advanced = S.taskLevel === "advanced";
  const machine = advanced ? S.custom.machine : S.machine;
  const ready = Boolean(d && machine);
  const ownModel = Boolean(d && d.jobs.some(job => jobAtSelection(job) && job.model && job.best != null));
  const continueReady = ready && Boolean(d.latestFirst || ownModel || S.borrow !== null);
  for (const [button, visible] of [[start, simple], [next, simple], [custom, advanced]]) {
    button.hidden = !visible;
    button.disabled = !visible || !ready;
  }
  next.disabled = !simple || !continueReady;
  next.title = continueReady ? "从当前车型的第一步成绩继续练" : "先完成这辆车在这张图的第一步训练，或选择一辆已完赛的车借它的走线";
  start.textContent = !d ? "第一步 · 读取中…" : !machine ? "第一步 · 等待 worker" : "第一步 · 从零开始";
  next.textContent = !d ? "第二步 · 读取中…" : !machine ? "第二步 · 等待 worker"
    : d.latestFirst || ownModel ? "第二步 · 接着练"
    : S.borrow !== null ? "第二步 · 借走线接着练"
    : "第二步 · 先练第一步";
  custom.textContent = !d ? "进阶 · 读取中…" : !machine ? "进阶 · 等待 worker" : "开始进阶训练";
  const context = $("#taskPrimaryContext");
  if (!context) return;
  if (!d) {
    context.innerHTML = "<b>正在读取训练状态</b><span>稍等片刻</span>";
    return;
  }
  const track = S.o?.maps.find(row => row.track === S.track);
  const label = track ? trackDisplayName(track) : S.track;
  const rhythm = ` · ${esc(taskRaceLabel())}` + (taskFrequencyNow() === TASK_DEFAULTS.freq ? "" : ` · ${esc(taskFrequencyNow())} Hz`);
  const setup = simple ? `第一步 ${esc(S.hours.start)} 小时 · 第二步 ${esc(S.hours.next)} 小时${rhythm}` : `进阶设置 · ${esc(S.custom.hours)} 小时${rhythm}`;
  context.innerHTML = `<b>${esc(label)} · ${esc(kartName())}</b><span>${setup}${machine ? ` · ${esc(machine)}` : ""}</span>`;
}
function renderTaskHint() {
  if (!S.d || !isTaskSetupView() || S.taskLevel !== "simple") { put("hint", ""); return; }
  const [now, next] = hintOf();
  put("hint", `<div class="num">→</div><div><b>${esc(now)}</b><span class="dim">${esc(next)}</span></div>`);
}
const TASK_LEVEL_NOTES = {
  novice: "新手模式：只要选图、选车、点开始，两段训练自动连着练完。",
  simple: "简单模式：常用两步训练，默认随机种子，右下角直接开始。",
  advanced: "进阶模式：展开完整参数，可自定义起点与训练设置。",
};
const noviceAvailable = () => typeof renderNovice === "function";  // a panel program older than this page lacks the script
// `remember` only for a level the user picked: falling back to 简单 on an old panel program must not stick.
function setTaskLevel(level, remember = false) {
  S.taskLevel = level === "advanced" ? "advanced" : level === "novice" && noviceAvailable() ? "novice" : "simple";
  if (remember) localStorage.setItem("panel.level", S.taskLevel);
  if (document.body) document.body.dataset.taskLevel = S.taskLevel;
  for (const button of document.querySelectorAll("button[data-task-level]")) {
    const selected = button.dataset.taskLevel === S.taskLevel;
    button.setAttribute("aria-pressed", String(selected));
    button.classList.toggle("on", selected);
  }
  const simple = S.taskLevel === "simple", novice = S.taskLevel === "novice";
  if ($("#hint")) $("#hint").hidden = !simple;
  if ($("#train")) $("#train").hidden = !simple;
  if ($("#customHome")) $("#customHome").hidden = S.taskLevel !== "advanced";
  if ($("#taskLevelNote")) $("#taskLevelNote").textContent = TASK_LEVEL_NOTES[S.taskLevel];
  if ($("#newTaskLead")) $("#newTaskLead").textContent = novice
    ? "三步就能开练：选赛道 → 选车 → 点“开始训练”，剩下的电脑自己完成。"
    : "选好地图和车型后，直接在这里开始训练。";
  // 新手 always trains with the default race and rhythm: its page shows no menu that could say otherwise.
  // (The kart's 改装 is part of choosing the kart, so it stays.)
  const taskRace = taskRaceNow();
  if (novice && S.taskDraft && (taskFrequencyNow() !== TASK_DEFAULTS.freq
      || [taskRace.mode, taskRace.speedVersion, taskRace.speedTier].join("|") !== [TASK_DEFAULTS.mode, TASK_DEFAULTS.speedVersion, TASK_DEFAULTS.speedTier].join("|"))) {
    S.taskDraft = defaultTaskDraft(S.track, S.kart);
    renderTaskPickers();
    refreshTrainingLists();
  }
  renderTaskHint();
  syncTaskPrimary();
  if (noviceAvailable()) renderNovice();
}
function openAppearance() { $("#appearanceDialog").showModal(); }
function closeAppearance() { $("#appearanceDialog").close(); }
function openDiagnostics() { $("#diagnosticsDialog").showModal(); }
function closeDiagnostics() { $("#diagnosticsDialog").close(); }
function renderHeroLoading(message = "正在加载赛道与成绩…", busy = true) {
  const hero = $("#hero");
  if (!hero) return;
  hero.hidden = false;
  hero.className = busy ? "hero loading" : "hero";
  hero.ariaBusy = String(busy);
  hero.innerHTML = `<div class="trackTitle"><span class="heroSkeleton thumb" aria-hidden="true"></span><div><div class="heroLoadingText" role="status">${esc(message)}</div><span class="heroSkeleton subtitle" aria-hidden="true"></span></div></div>
    <div class="tiles" aria-hidden="true">${["你的记录", "对比 AI", "AI 最好成绩"].map((label, index) => `<div class="tile${index === 0 ? " headline" : ""}"><span>${label}</span><span class="heroSkeleton score"></span><em>赛道成绩</em></div>`).join("")}</div>`;
  hero._html = hero.innerHTML;
}

function renderHero() {
  const d = S.d, best = bestOf(d), own = d.game.own;
  const old = currentBestOf(d) === Infinity && best < Infinity;
  // 差值以"你的记录"为基准：AI 比你快显示负数(绿)，比你慢显示正数(红)，一眼看出你该快/慢多少。
  const delta = best < Infinity && own != null ? best - own : null;
  const deltaText = delta == null ? "—" : `${delta > 0 ? "+" : ""}${delta.toFixed(2)}`;
  const deltaCls = delta == null ? "" : delta > 0 ? "slower" : "faster";
  const deltaNote = delta == null ? "两边都有成绩后显示" : delta < 0 ? "秒 · AI 比你快，你还能再快这么多" : "秒 · AI 比你慢";
  $("#hero").hidden = false;
  $("#hero").classList.remove("loading");
  $("#hero").ariaBusy = "false";
  put("hero", `<div class="trackTitle"><span class="heroThumb"><img src="/img/${encodeURIComponent(d.track)}" alt="" onerror="this.style.display='none'">${/_rvs$/i.test(d.track) ? '<i class="reverseMark" aria-label="反向地图"></i>' : ""}</span><div><h2>${esc(d.name)}</h2><span class="dim">${esc(d.track)} · ${d.laps} 圈 · ${esc(d.kind)}图 · ${esc(kartName())}</span></div></div>
    <div class="tiles">
      <div class="tile headline" title="${own == null ? "没有记录" : sec(own) + " 秒"}"><span>你的记录 <small>本赛道</small></span><b class="own">${raceTime(own)}</b><em>${own == null ? "游戏里还没有这张图的录像" : "游戏原纪录 · 分:秒:百分秒"}</em></div>
      <div class="tile"><span>对比 AI</span><b class="${deltaCls}">${deltaText}</b><em>${deltaNote}</em></div>
      <div class="tile" title="${best < Infinity ? sec(best) + " 秒" : "没有成绩"}"><span>AI 最好成绩 <small>全车型</small></span><b>${raceTime(best)}</b><em>${best < Infinity ? "本地图所有车型中的最快成绩 · 分:秒:百分秒" : "这张图还没有 AI 成绩"}</em></div>
    </div>`);
}

function hintOf() {
  const o = S.o, d = S.d, active = d.jobs.filter(job => jobAtSelection(job) && job.active), replays = d.replays.filter(replayAtFrequency), newest = replays.length ? replays[0].seconds : null;
  // This hint is about the selected kart only. mapBest/allJobs cover every kart on the map and must not make a
  // different kart look trained.
  const best = Math.min(currentBestOf(d), historicalBestOf(d));
  if (!o.hub) return ["派活程序没有开，本机 worker 收不到活。", "点右上角“派活程序”旁边的“启动”。"];
  if (!panelMachines(o).some(m => m.approved && m.online)) return ["本机 worker 没在线。", "点“派活程序”旁边的“启动后台服务”，稍等它自动接入。"];
  if (active.length) {
    const job = active[0];
    return [`正在训练：${active.length} 个任务 · ${job.name}（已练 ${job.hours.toFixed(2)} / ${job.planned} 小时${job.best != null ? `，最好 ${raceTime(job.best)}` : "，还没跑完过整场"}）。`,
            job.stage === 1 ? "等它跑完，再点“接着练（第二步）”。刚开始几分钟没有成绩是正常的。" : "随时可以点“导出回放”看它现在怎么跑；跑完后想更快，再点一次“接着练（第二步）”。"];
  }
  const free = panelMachines(o).some(usable);
  if (d.verified && d.jobs.some(job => jobAtSelection(job) && job.oldRules)
      && !d.jobs.some(job => jobAtSelection(job) && !job.oldRules && job.best != null))
    return [`旧模型按当前车辆配置复跑为 ${sec(d.verified.seconds)} 秒，现场计时为 ${sec(d.verified.pageSeconds)} 秒。`, "下方“旧规则”成绩保留作历史记录；接着练会使用当前车辆配置重新记成绩。"];
  if (best === Infinity) return ["这辆车在这张图还没有成绩。", free ? "可以从零开始，或借一辆已完赛的车的模型接着练。" : "本机训练位都在忙：等有空位，或者先停掉一个别的任务。"];
  if (d.latestFirst && !d.jobs.some(job => jobAtSelection(job) && job.stage === 2)) return [`第一步练完了，最好 ${sec(best)} 秒。`, "点“接着练（第二步）”（大约 2 小时），成绩主要靠这一步。"];
  if (newest == null || newest > best + 0.05) return [`训练里最好 ${sec(best)} 秒，${newest == null ? "还没有导出过回放" : `已导出的回放是 ${sec(newest)} 秒`}。`, "点下面“跑法对比”里的“导出回放”，就能看它的跑法。"];
  return [`这张图目前最好 ${sec(best)} 秒，回放已经导出。`, "想更快：再点一次“接着练（第二步）”，或者在“自己配一个训练”里换起点、改设置试试。想看 AI 现场开这张图：点右上角“游戏本体 / AI 司机 → 打开游戏”，再选择“AI 开”。"];
}

function workerIsLocal(machine) {
  const address = String(machine?.address || "").trim();
  return Boolean(machine?.localWorker || machine?.local || ["127.0.0.1", "localhost", "::1", "[::1]"].includes(address));
}
function workerAddress(machine) {
  const address = String(machine?.address || "").trim();
  return workerIsLocal(machine) ? "本机" : address;
}

function workerMonitorUrl(machine) {
  const address = workerIsLocal(machine) ? "127.0.0.1" : String(machine?.address || "").trim();
  if (!address || address === "?" || /[\s/@?#\\]/.test(address)) return null;
  try {
    const port = Number(S.o?.workerPort) || 8892;
    const url = new URL(`http://${address.includes(":") && !address.startsWith("[") ? `[${address}]` : address}:${port}/`);
    return url.port === String(port) && !url.username && !url.password ? url.href : null;
  } catch { return null; }
}

function renderTrain() {
  const o = S.o, d = S.d, hasModel = d.jobs.some(job => jobAtSelection(job) && job.model && job.best != null);
  const machines = panelMachines(o);
  if (!machines.some(m => m.name === S.machine && usable(m))) S.machine = (machines.find(usable) || {}).name || null;
  const kartLabel = id => (S.o.karts || []).find(k => k.id === id)?.name || `车型 ${id}`;
  const machineCard = m => {
    const available = usable(m), slots = Math.max(1, m.slots || 1), running = m.running ?? (m.job ? 1 : 0);
    const ready = m.approved && m.online;
    const status = !m.approved ? "待接入" : !m.online ? "离线" : !running ? "空闲" : freeSlots(m) > 0 ? "有空位" : "已满";
    const jobs = m.jobs || (m.job ? [{ name: m.job, kart: m.jobKart }] : []);
    const environmentBusy = m.environmentPending || m.environmentState === "preparing";
    return `<div class="machine ${available ? "" : "off"} ${ready || !m.approved ? "" : "unavailable"} ${m.name === S.machine ? "pick" : ""}" data-worker="${esc(m.name)}" ${m.online ? "" : 'inert aria-disabled="true" title="worker 已离线，暂时无法操作"'} ${available ? `data-machine="${esc(m.name)}" role="button" tabindex="0" aria-pressed="${m.name === S.machine}" aria-label="选择本机 worker ${esc(m.name)}"` : ""}>${m.name === S.machine ? '<span class="machinePick" aria-label="已选">已选</span>' : ""}
      <div class="machineHead"><b><span class="machineName">${esc(m.name)}</span>${workerIsLocal(m) ? '<small class="machineLocal">本机</small>' : ""}${m.runtime?.device === "cuda" ? '<small class="machineGpu" title="已通过 CUDA 实测">&#9889; GPU</small>' : m.runtime?.device === "cpu" ? '<small class="machineCpu" title="已通过 CPU 实测">&#128034; CPU</small>' : ""}</b><span class="state ${ready && freeSlots(m) > 0 ? "run" : ""}">${status}</span></div>
      <span>位置：<strong>${esc(workerAddress(m) || "未知")}</strong> · ${m.cpus ?? "?"} 线程</span>
      ${m.runtime?.device ? `<span title="${esc(m.runtime.python || '')}">训练设备：<strong>${esc(m.runtime.device === 'cuda' ? m.runtime.gpu || 'NVIDIA GPU' : 'CPU')}</strong> · Torch ${esc(m.runtime.torch || '')}</span>` : ""}
      <div class="machineActions"><div><span>自动负载平衡</span><span class="dim">${esc(m.loadBalance || (m.adaptive ? "单任务使用整机预算，多任务共享" : "重启 worker 后启用动态调节"))}</span></div>
        <button class="small monitorOpen" data-open="worker-monitor" data-name="${esc(m.name)}" ${!m.online ? 'disabled title="电脑已离线"' : workerMonitorUrl(m) ? `title="${esc(workerMonitorUrl(m))}"` : 'disabled title="尚未获取到电脑 IP"'}>打开监控页面</button></div>
      ${ready ? `<div class="machineSlots" role="img" aria-label="${slots} 个训练位，${running} 个占用，${freeSlots(m)} 个空闲">${Array.from({ length: slots }, (_, index) => `<i class="machineSlot ${index < running ? "busy" : ""}" title="${index < running ? "训练中" : "空闲训练位"}"></i>`).join("")}</div>
        <div class="machineSummary"><span><strong>${running}/${slots}</strong> 训练中</span><span class="free">${freeSlots(m)} 空位</span>${m.queued ? `<span>${m.queued} 排队</span>` : ""}</div>` : ""}
      ${jobs.length ? `<details data-machine-details="${esc(m.name)}"><summary>查看 ${jobs.length} 个任务</summary>${jobs.map(j => `<span class="machineJob" title="${esc(j.name)} · ${esc(kartLabel(j.kart))}">${j.status === "queued" ? "排队 · " : "● "}${esc(j.name)}</span>`).join("")}</details>` : ""}
      ${m.resourceWait ? `<span class="dim">${esc(m.resourceWait)}</span>` : ""}
      ${m.approved ? `<button class="small" data-act="worker-environment" data-name="${esc(m.name)}" ${!m.online || !m.environmentManage || environmentBusy ? "disabled" : ""} title="${m.environmentManage ? '自动选择 CUDA 或 CPU 环境；如有训练，将等待结束后执行' : '更新项目并重启后台服务后，可从这里准备环境'}">${m.environmentPending ? "等待安装" : m.environmentState === "preparing" ? "正在准备环境…" : m.environmentState === "failed" ? "重试安装环境" : "安装/检查训练环境"}</button>${!m.environmentManage ? '<span class="dim">worker 版本较旧，更新项目后重启后台服务</span>' : ""}` : ""}</div>`;
  };
  const canContinue = hasModel || S.borrow !== null || d.latestFirst;
  const expanded = [...document.querySelectorAll("#train details[open]")].map(el => el.dataset.machineDetails);
  const machineCards = machines.map(machineCard).join("") || `<p class="dim">本机 worker 未在线，请启动后台服务。</p>`;
  const statusNote = d.jobs.some(job => jobAtSelection(job) && job.active && job.stage === 1) ? "现在第一步正在练，等它跑完再点第二步。" : hasModel ? "这辆车在这张图已有模型，推荐接着练。" : "这辆车在这张图还没有可用模型：可以从零开始，也可以借别的车的跑法。";
  const rhythm = `比赛设置 ${esc(taskRaceLabel())}；操作频率 ${esc(taskFrequencyNow())} Hz（${16 * taskRepeatNow()}ms · repeat=${taskRepeatNow()}）。`;
  const destination = `${S.machine ? `训练将在本机 worker（${esc(S.machine)}）上运行。` : "本机 worker 未在线，右下角按钮暂时点不了。"}　${rhythm}${canContinue ? "" : "　第二步要等第一步练出成绩，或先借一辆有成绩的车。"}`;
  put("train", `<div class="trainColumns">
    <div class="trainLeft"><div class="trainColHead"><h2>本机训练</h2><span class="dim">worker 状态</span></div>
      <div class="machines" id="trainMachines">${machineCards}</div>
      <p id="trainStatusNote">${statusNote}</p>
      <p class="dim" id="trainDestination">${destination}</p></div>
    <div class="steps"><div class="step stack"><div class="head"><b>第一步：从零开始学</b><br><span>教它跑完全程、学会漂移攒氮气，练出来的成绩还比较粗。已经有模型再点会另开一次从零训练，一般不需要。</span></div>
      <div class="controls"><label class="hours"><input type="number" data-hours="start" min="0.1" max="24" step="0.5" value="${S.hours.start}"> 小时</label><span class="taskControlHint">用右下角按钮开始</span></div></div>
    <div class="step stack"><div class="head"><b>第二步：接着练（成绩主要靠这一步）</b><br><span>默认从本车在这张图最快的模型接着练。也可以显式借别的车的走线当起点——借的只是跑法，成绩要用本车物理重新跑才算数，对方数据一个字节不动。</span></div>
      <div class="controls"><label>借鉴谁：<select id="borrowSelect" data-borrow>
         <option value="" ${S.borrow === null && !S.fromFirst ? "selected" : ""}>不借鉴（用本车自己的最快模型）</option>
         ${d.latestFirst ? `<option value="__latest_first__" ${S.fromFirst ? "selected" : ""}>本车最近一次第一步（${sec(d.latestFirst.seconds)} 秒）</option>` : ""}
         ${(d.borrowable || []).map(k => `<option value="${k.id}" ${k.id === S.borrow ? "selected" : ""}>${esc(k.name)}（${sec(k.seconds)} 秒）</option>`).join("")}
      </select></label>
      <button class="small" data-act="borrow-refresh" aria-label="刷新借鉴列表" ${S.listsRefreshing ? "disabled" : ""}>${S.listsRefreshing ? "刷新中…" : "刷新"}</button>
      <label class="hours"><input type="number" data-hours="next" min="0.1" max="24" step="0.5" value="${S.hours.next}"> 小时</label>
      <span class="taskControlHint">${canContinue ? "用右下角按钮接着练" : "先有成绩或选择借鉴后才能接着练"}</span></div></div></div></div>`);
  // The hours/borrowing fields may keep the form focused for minutes. Machine state and dispatch availability
  // still follow each overview, without replacing those fields or losing what the user is typing.
  put("trainMachines", machineCards);
  put("trainStatusNote", statusNote);
  put("trainDestination", destination);
  $("#train").classList.remove("taskLoading");
  for (const details of document.querySelectorAll("#train details[data-machine-details]")) details.open = expanded.includes(details.dataset.machineDetails);
  syncTaskPrimary();
}

// ---- 自己配一个训练 ----
// [value, label] of every model of this map and kart a run can start from, the fastest job first.
function customStarts() {
  return [...S.d.jobs].filter(job => jobAtSelection(job))
    .sort((a, b) => (a.best ?? 1e9) - (b.best ?? 1e9)).flatMap(job => [
    job.model && job.imported ? [job.name, `导入 · ${job.imported.filename}（文件名用时，未复测）`] :
    job.model && job.best != null ? [job.name, `${job.name} · 最好那场 ${sec(job.best)} 秒${job.noLink ? " · 禁止 Link" : ""}`] : null,
    job.last ? [job.name + ":last", job.imported ? `导入 · ${job.imported.filename}（最后模型，未复测）` : `${job.name} · 最后的网络${job.noLink ? " · 禁止 Link" : ""}`] : null]).filter(Boolean);
}

// 禁止 Link belongs to the model: picking one that was trained with it switches it on for the new run (it can be
// switched off again by hand; a panel program from before the switch has none to set).
function customFollowNoLink() {
  const value = String(S.custom.start || ""), name = (value.startsWith(CROSS) ? value.slice(CROSS.length) : value).split(":")[0];
  const from = value.startsWith(CROSS) ? (S.d.crossStarts || []).find(entry => entry.job === name) : S.d.jobs.find(job => job.name === name);
  if (from?.noLink && S.d.switches.some(item => item.name === "--no-link")) S.custom.switches["--no-link"] = true;
}

// 跨赛道起步: [value, label] of the models of OTHER tracks a run here can start from. The value carries CROSS so the
// form tells them from this map's own models; a panel program from before this feature sends no list.
const CROSS = "cross:";
function crossStarts() {
  return (S.d?.crossStarts || []).map(entry => [CROSS + entry.job, [entry.mapName, entry.kartName + (entry.sameKart ? "（本车）" : ""),
    entry.buildLabel ? `改装 ${entry.buildLabel}` : null,
    entry.imported ? "导入的模型（未复测）" : `在那张图 ${sec(entry.seconds)} 秒`, entry.oldRules ? "旧规则" : null,
    entry.noLink ? "禁止 Link" : null].filter(Boolean).join(" · ")]);
}
const customCross = () => String(S.custom.start || "").startsWith(CROSS);

async function importModel(file) {
  if (!file) return;
  const button = $("#importModelButton");
  if (button) { button.disabled = true; button.textContent = "正在导入…"; }
  try {
    if (!file.size || file.size > 64 * 1024 * 1024) throw new Error("PT 文件为空或超过 64 MB。");
    const response = await fetch("/api/model-import", { method: "POST", headers: {
      "Content-Type": "application/octet-stream", "X-Model-Filename": encodeURIComponent(file.name) }, body: file });
    const result = await response.json();
    if (!response.ok || !result.ok) throw new Error(result.error || result.text || "导入失败");
    const dialog = $("#transferDialog");
    if (dialog?.open) dialog.close();
    setTaskLevel("advanced");
    selectContext(result.track, result.kart);
    setKartBuild(result.kart, result.build || "");  // a model of a built kart continues on that build
    setTaskRace(result.mode, `${result.speedVersion}:${result.speedTier}`);
    await refresh();
    if (S.track === result.track && S.kart === result.kart) {
      S.custom.start = result.start; renderCustom();
      $("#custom")?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
    note(true, result.text);
  } catch (error) { note(false, error.message); }
  finally {
    if (button) { button.disabled = false; button.textContent = "导入模型 · PT"; }
    $("#importModelFile").value = "";
  }
}
// KSV 路线学习: the reference comes from a file of the KSV library (by its path there) or from a file picked here.
async function setKsvReference(source) {
  const c = S.custom, name = source.library ? source.library.split("/").pop() : source.file?.name;
  if (!name) return;
  c.ksv = { uploading: true, name };
  renderCustom();
  try {
    if (source.file && (!source.file.size || source.file.size > 32 * 1024 * 1024)) throw new Error("KSV 文件为空或超过 32 MB。");
    const response = await fetch("/api/ksv-reference", source.library
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ library: source.library, track: S.track }) }
      : { method: "POST", headers: { "Content-Type": "application/octet-stream", "X-Track": encodeURIComponent(S.track),
          "X-KSV-Filename": encodeURIComponent(source.file.name) }, body: source.file });
    const result = await response.json();
    if (!response.ok || !result.ok) throw new Error(result.error || "KSV 读取失败");
    c.ksv = { id: result.id, name: result.name, player: result.player, time: result.time, starts: result.starts, library: source.library || null };
    if (!result.starts && Number(c.values["--ksv-start"] || 0) > 0) c.values["--ksv-start"] = "0";
    note(true, `KSV 已读取：${ksvReferenceLabel(c.ksv)}。`);
  } catch (error) {
    c.ksv = { error: error.message, name };
    note(false, error.message);
  } finally {
    if ($("#ksvFile")) $("#ksvFile").value = "";
    renderCustom();
  }
}
const ksvReferenceLabel = ksv => [ksv.name, ksv.player, `${Number(ksv.time || 0).toFixed(3)} 秒`,
  ksv.starts == null ? null : ksv.starts ? `${ksv.starts} 个起步点` : "没有可用的起步点"].filter(Boolean).join(" · ");
// The KSV library's recordings of this map with one driver, fastest first; read once per map.
async function loadKsvChoices() {
  if (S.ksvChoices?.track === S.track) return;
  const track = S.track;
  S.ksvChoices = { track, loading: true, rows: [] };
  let rows = [];
  try {
    const response = await fetch(`/api/ksv-reference-choices?track=${encodeURIComponent(track)}`);
    const result = await response.json();
    if (response.ok && result.ok) rows = result.choices;
  } catch { /* the list stays empty; a file can still be picked from the computer */ }
  if (S.ksvChoices?.track !== track) return;
  S.ksvChoices = { track, loading: false, rows };
  if (S.track === track && S.d && S.custom.ksvOn && isTaskSetupView()) renderCustom();
}
function setKsvLearning(on) {
  const c = S.custom;
  c.ksvOn = on;
  if (on) {
    // What a first try should use: half of the mid-track practice on the reference's line, a light pull to its line.
    for (const [flag, value] of [["--ksv-start", "0.5"], ["--ksv-route-reward", "0.3"]])
      if (c.values[flag] == null || c.values[flag] === "") c.values[flag] = value;
    loadKsvChoices();
  }
}
const customMachines = () => panelMachines(S.o).filter(m => m.approved && m.online);
// The value the standard steps give a setting: only the gauge reward depends on where the run starts.
// A run that starts from another track's model still has this map to learn: it gets the first step's standard.
const customStandard = knob => knob.name === "--gauge-reward" ? (S.custom.start && !customCross() ? 0 : S.d.gauge) : knob.standard;
const customValue = knob => { const text = S.custom.values[knob.name]; return text == null || text === "" ? null : Number(text); };
const customChanged = knob => customValue(knob) != null
  && (knob.name === "--seed" || customValue(knob) !== customStandard(knob));
// What the form changes, in words.
function customChanges() {
  return [...S.d.knobs.filter(knob => customChanged(knob) && (!KSV_FLAGS.includes(knob.name) || S.custom.ksvOn)).map(knob => knob.name === "--seed"
            ? `${knob.label}：${customValue(knob)}` : POSITION_FLAGS.includes(knob.name)
              ? `${knob.label}：${positionLabel(customValue(knob))}` : `${knob.label} ${customStandard(knob)} → ${customValue(knob)}`),
          ...S.d.switches.filter(item => S.custom.switches[item.name]).map(item => item.label),
          ...(S.custom.ksvOn && S.custom.ksv?.id ? [`KSV 参考 ${S.custom.ksv.name}`] : [])];
}
function customDiff() {
  const rows = customChanges();
  return rows.length ? `和标准做法的差别（${rows.length} 处）：<b>${rows.map(esc).join("；")}</b>`
    : `现在和标准做法完全一样：${customCross() ? "等于“第一步”，只是网络不从零开始，而是继承另一张图的模型" : S.custom.start ? "等于“接着练（第二步）”，只是起点由你选" : "等于“第一步”"}。`;
}
// Typing in a box updates the summary line and the 已改 marks only: the form is never redrawn under the cursor.
function customNote() {
  const line = $("#customDiff");
  if (!line) return;
  line.innerHTML = customDiff();
  for (const box of document.querySelectorAll("#custom [data-knob]"))
    box.closest(".field").classList.toggle("changed", customChanged(S.d.knobs.find(knob => knob.name === box.dataset.knob)));
  updatePositionMap();
}

const POSITION_FLAGS = ["--start-section", "--local-section-start", "--local-section-end"];
const POSITION_LABELS = ["中途练习起点", "加罚范围起点", "加罚范围终点"];
// The settings of KSV 路线学习, shown in its own block; they only count while it is switched on.
const KSV_FLAGS = ["--ksv-start", "--ksv-route-reward", "--ksv-time-reward"];
const positionValue = flag => { const text = S.custom.values[flag]; return text == null || text === "" ? -1 : Number(text); };
const courseData = () => S.course?.track === S.track ? S.course.data : null;
function positionLabel(id) {
  if (id === -1) return "未指定";
  const course = courseData(), section = course?.sections.find(row => row.id === id);
  if (!section) return `位置 ${id}（待核对）`;
  return `${section.distance == null ? "岔路" : `本圈约 ${Math.min(99, Math.round(section.distance / Math.max(course.lapLength, 1) * 100))}% 处`} · 编号 ${id}`;
}
function positionProblem() {
  const [start, low, high] = POSITION_FLAGS.map(positionValue), course = courseData();
  const penalty = Number(S.custom.values["--local-wall-penalty"] || 0);
  if (course) {
    for (const id of [start, low, high]) if (id !== -1 && !course.sections.some(s => s.id === id)) return "选中的赛道位置不存在，请重新选择。";
    if (start !== -1 && !course.sections.find(s => s.id === start)?.start) return "这个位置不能安全地中途起步，请换一个位置。";
  } else if ([start, low, high].some(id => id !== -1) || penalty > 0) return "请先等赛道位置图读取完成，再核对选择的位置。";
  if (low !== -1 && high !== -1 && low > high) return "范围起始编号大于结束编号，请重新选择范围。";
  if (penalty > 0 && (low === -1 || high === -1)) return "请选齐加罚范围的起点和终点。";
  return "";
}
async function loadCourse(force = false) {
  if (!force && S.course?.track === S.track) return;
  const request = S.course = { track: S.track, data: null, error: "" };
  try { request.data = await get(`/api/sections?track=${encodeURIComponent(request.track)}`); }
  catch (error) { request.error = "赛道位置图没有读出来。请重试；若一直失败，关闭面板窗口后重新打开。"; }
  if (S.course === request && S.d) renderPositions();
}
function renderPositions() {
  const host = $("#customPositions");
  if (!host) return;
  if (host.contains(document.activeElement) && /INPUT|SELECT/.test(document.activeElement.tagName)) return;
  const course = courseData(), error = S.course?.error;
  const ready = Boolean(course);
  const controls = POSITION_FLAGS.map((flag, i) => {
    const value = positionValue(flag), rows = (course?.sections || []).filter(s => i !== 0 || s.start);
    const missing = value !== -1 && !rows.some(s => s.id === value);
    return `<div class="field ${S.custom.pick === flag ? "picking" : ""}" data-position-field="${flag}">
      <div class="pickHead"><b>${POSITION_LABELS[i]}</b><button class="small" data-pick-position="${flag}" aria-pressed="${S.custom.pick === flag}" ${ready ? "" : "disabled"}>在图上选</button></div>
      <select data-knob="${flag}" aria-label="${POSITION_LABELS[i]}" ${ready ? "" : "disabled"}>
        <option value="-1" ${value === -1 ? "selected" : ""}>${i === 0 ? "随机选择（标准）" : "未选择"}</option>
        ${missing ? `<option value="${value}" selected>${esc(positionLabel(value))} · 请重新选择</option>` : ""}
        ${rows.map(s => `<option value="${s.id}" ${value === s.id ? "selected" : ""}>${esc(positionLabel(s.id))}</option>`).join("")}</select>
      <span>${i === 0 ? "蓝色标记是实际发车位置；灰色路段中有些位置不适合发车。" : i === 1 ? "先选起点，再选终点，橙色道路是实际加罚范围。" : "点击图上两处后按编号取范围，包含两端；可能含岔路，以高亮为准。"}</span></div>`;
  }).join("");
  const penalty = S.d.knobs.find(k => k.name === "--local-wall-penalty");
  host.innerHTML = `<h3>在赛道图上选练习位置（可选）</h3><p>“段”是游戏划分的一块道路，和第几个弯没有一一对应关系。直接点图选位置，无需记编号。正式计时赛始终从正式起点发车。</p>
    <div class="positionLayout"><div><div class="positionMap" id="positionMap">${ready ? positionSvg(course) : `<p style="padding:32px 16px">${esc(error || "正在读取赛道位置图…")}</p>`}
      <div class="positionLegend"><span><i style="background:#3fb950"></i>正式起点 / 行驶方向</span><span><i style="background:#4c9aff"></i>练习起点</span><span><i style="background:#ff9a2e"></i>加罚范围</span></div></div>
      <p id="positionStatus" role="status" aria-live="polite"></p>
      ${error ? '<button class="small" data-act="positions-retry">重新读取位置图</button>' : ""}
      <div class="row"><button class="small" data-act="positions-clear">恢复随机起步 / 清除范围</button><button class="small" data-act="positions-flip">左右翻转位置图</button></div></div>
      <div class="positionControls">${controls}<label class="field"><b>${esc(penalty.label)}</b><input type="number" data-knob="${penalty.name}" min="${penalty.low}" max="${penalty.high}" step="any" value="${esc(S.custom.values[penalty.name] ?? "")}" placeholder="不启用（0）"><span>${esc(penalty.help)}</span></label></div></div>
    <p id="positionSummary" role="status" aria-live="polite"></p>`;
  customNote();
}
function positionSvg(course) {
  const all = course.sections.flatMap(s => s.points), W = 760, H = 410, pad = 45;
  const xs = all.map(p => p[0]), zs = all.map(p => p[1]);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minZ = Math.min(...zs), maxZ = Math.max(...zs);
  const scale = Math.min((W - pad * 2) / Math.max(maxX - minX, 1), (H - pad * 2) / Math.max(maxZ - minZ, 1));
  const px = x => W / 2 + (S.flip ? (minX + maxX) / 2 - x : x - (minX + maxX) / 2) * scale;
  const py = z => H / 2 - (z - (minZ + maxZ) / 2) * scale;
  const paths = course.sections.map(s => {
    const d = s.points.map((p, i) => `${i ? "L" : "M"}${px(p[0]).toFixed(1)},${py(p[1]).toFixed(1)}`).join(" ");
    return `<path class="segment" data-road="${s.id}" d="${d}"/>`;
  }).join("");
  const hits = course.sections.map(s => {
    const d = s.points.map((p, i) => `${i ? "L" : "M"}${px(p[0]).toFixed(1)},${py(p[1]).toFixed(1)}`).join(" ");
    const label = `${positionLabel(s.id)}${s.start ? "，可设为练习起点" : "，不可设为练习起点"}`;
    return `<g class="segmentChoice" data-position-id="${s.id}" role="button" tabindex="0" aria-label="${esc(label)}"><title>${esc(label)}</title><path class="segmentHit" d="${d}"/></g>`;
  }).join("");
  const markers = course.sections.filter(s => s.start).map(s => `<circle data-start-marker="${s.id}" cx="${px(s.start[0])}" cy="${py(s.start[1])}" r="7" fill="#4c9aff" stroke="#e8eef5" stroke-width="2" style="display:none;pointer-events:none"/>`).join("");
  const [x, z] = course.official.point, [dx, dz] = course.official.forward;
  const ox = px(x), oy = py(z), angle = Math.atan2(-dz, S.flip ? -dx : dx) * 180 / Math.PI;
  return `<svg viewBox="0 0 ${W} ${H}" aria-label="${esc(S.d.name)}赛道位置图" role="group">${paths}${hits}${markers}
    <g pointer-events="none"><circle cx="${ox}" cy="${oy}" r="7" fill="#3fb950" stroke="#0b1119" stroke-width="2"/>
      <path d="M12,-5 L25,0 L12,5 Z" fill="#3fb950" transform="translate(${ox},${oy}) rotate(${angle})"/>
      <text x="${ox}" y="${oy - 15}" fill="#7de59a" font-size="14" text-anchor="middle" stroke="#0b1119" stroke-width="4" paint-order="stroke">正式起点</text></g></svg>`;
}
function updatePositionMap() {
  const course = courseData(), [start, low, high] = POSITION_FLAGS.map(positionValue);
  for (const path of document.querySelectorAll("#positionMap [data-road]")) {
    const id = Number(path.dataset.road);
    path.classList.toggle("penalty", low >= 0 && high >= low && id >= low && id <= high);
    path.classList.toggle("pinned", id === start);
  }
  for (const marker of document.querySelectorAll("#positionMap [data-start-marker]")) marker.style.display = Number(marker.dataset.startMarker) === start ? "" : "none";
  const status = $("#positionStatus");
  if (status) status.textContent = `正在选择：${POSITION_LABELS[POSITION_FLAGS.indexOf(S.custom.pick)]}。${S.custom.pick === POSITION_FLAGS[0] ? "点击道路设置发车位置。" : "点击道路设置范围边界。"}`;
  const summary = $("#positionSummary");
  if (!summary) return;
  const penalty = Number(S.custom.values["--local-wall-penalty"] || 0);
  const count = course?.sections.filter(s => low >= 0 && high >= low && s.id >= low && s.id <= high).length || 0;
  const problem = positionProblem();
  summary.textContent = problem || `中途练习：${start === -1 ? "随机起步" : positionLabel(start)}。${penalty > 0 ? `橙色范围共 ${count} 个分区，每拍碰墙额外扣 ${penalty} 米进度。` : count ? `已选 ${count} 个分区；额外扣分为 0，尚未启用加罚。` : "局部加罚未启用。"}${start !== -1 && Number(S.custom.values["--official"] || 0.25) === 1 ? " 正式起点比例为 1，中途练习起点不会使用。" : ""}`;
  summary.classList.toggle("warnText", Boolean(problem) || (count > 0 && penalty === 0));
}
function choosePosition(id) {
  const section = courseData()?.sections.find(s => s.id === id);
  if (!section) return;
  const flag = S.custom.pick;
  if (flag === "--start-section" && !section.start) return note(false, "这个位置不能安全地中途起步，请选择相邻位置。");
  S.custom.values[flag] = String(id);
  if (flag === "--local-section-start") {
    S.custom.values["--local-section-end"] = String(id);
    S.custom.pick = "--local-section-end";
  } else if (flag === "--local-section-end") {
    const low = positionValue("--local-section-start");
    if (low === -1) S.custom.values["--local-section-start"] = String(id);
    else if (id < low) {
      S.custom.values["--local-section-start"] = String(id);
      S.custom.values["--local-section-end"] = String(low);
    }
  }
  renderPositions(); customNote();
}

function renderCustom() {
  const d = S.d, c = S.custom, starts = customStarts(), cross = crossStarts(), machines = customMachines();
  if (d.outdated) return put("custom", `<h2>自己配一个训练</h2><p class="warnText" style="margin-top:8px">面板程序还是更新之前开的那个：把面板的黑窗口关掉，再双击 start.bat 打开，这一块和任务表里的新按钮才能用。训练不受影响。</p>`);
  // Another track's model is never picked for you: without a model of this map the form starts from scratch.
  if (c.start === undefined || (c.start && ![...starts, ...cross].some(([value]) => value === c.start))) c.start = starts.length ? starts[0][0] : "";
  if (!machines.some(m => m.name === c.machine)) c.machine = (machines.find(m => freeSlots(m) > 0) || machines[0] || {}).name || null;
  const machineOptions = machines.map(m => `<option value="${esc(m.name)}" ${m.name === c.machine ? "selected" : ""}>${esc(workerAddress(m) || "本机")} · ${esc(m.name)} · ${freeSlots(m) > 0 ? `有 ${freeSlots(m)} 个空位` : "位置已满，新任务排队"}</option>`).join("") || `<option value="">本机 worker 未在线</option>`;
  const box = knob => `<label class="field ${customChanged(knob) ? "changed" : ""}"><b>${esc(knob.label)}</b>
      <input type="number" step="any" min="${knob.low}" max="${knob.high}" data-knob="${esc(knob.name)}" value="${esc(c.values[knob.name] ?? "")}" placeholder="${knob.name === "--seed" ? "自动随机" : `标准 ${customStandard(knob)}`}">
      <span>${esc(knob.help)}</span></label>`;
  // A panel program from before this block has no KSV settings: the block is then left out.
  const ksvKnobs = KSV_FLAGS.map(flag => d.knobs.find(k => k.name === flag)).filter(Boolean);
  const ksvRows = S.ksvChoices?.track === S.track ? S.ksvChoices.rows : [];
  const ksvStatus = c.ksv?.uploading ? "正在读取 KSV…" : c.ksv?.error ? c.ksv.error
    : c.ksv?.id ? `已读取：${ksvReferenceLabel(c.ksv)}${c.ksv.starts === 0 ? "。这份录像几乎全程在漂移，走线起步用不了，只能用路线奖励" : ""}`
    : S.ksvChoices?.loading ? "正在读取 KSV 文件库…"
    : ksvRows.length ? "从 KSV 文件库里选一份这张图的录像，或者从电脑里选一个文件。"
    : "KSV 文件库里还没有这张图的单人录像：从电脑里选一个文件，或先到“赛事观看 → KSV 文件库”导入。";
  const ksvBlock = !ksvKnobs.length ? "" : `<details class="positionPicker ksvLearning" ${c.ksvOn || c.ksvOpen ? "open" : ""}><summary>KSV 路线学习（让 AI 跟一份录像学走线，默认关）</summary>
      <label class="switch"><input type="checkbox" id="ksvOn" ${c.ksvOn ? "checked" : ""}><span><b>跟一份 KSV 学走线</b>选一份这张图的 KSV（比如高手的录像）。练习局会有一部分直接从它的走线上起步：位置、方向、车速都取自它当时的状态，AI 从那里往下开；还可以按离它走线的远近加减分。计时评测不变，仍从正式起点跑整场。建议从已经能完赛的模型接着练。</span></label>
      ${c.ksvOn ? `<div class="fields"><div class="field"><label for="ksvPick"><b>参考 KSV（必须是当前地图）</b></label>
          <select id="ksvPick" ${c.ksv?.uploading ? "disabled" : ""}><option value="">${c.ksv?.id && !c.ksv.library ? `已选：${esc(c.ksv.name)}` : "请选择…"}</option>
            ${ksvRows.map(row => `<option value="${esc(row.path)}" ${c.ksv?.library === row.path ? "selected" : ""}>${esc([row.name, row.player, row.seconds != null ? `${Number(row.seconds).toFixed(3)} 秒` : null, row.kartName].filter(Boolean).join(" · "))}</option>`).join("")}
            <option value="__file__">从电脑里选一个 KSV 文件…</option></select>
          <input type="file" id="ksvFile" accept=".ksv" hidden>
          <span class="${c.ksv?.error ? "warnText" : ""}" id="ksvStatus">${esc(ksvStatus)}</span></div></div>
        <div class="fields">${ksvKnobs.map(box).join("")}</div>
        <p>参考车和训练车不是同一辆也可以，学的是走线；车差得越远，越适合把路线奖励调小。这是实验功能：先派一个开着它的任务和一个没开的对照，比两边的“近 ${d.recent} 场中位数”。</p>` : ""}
    </details>`;
  put("custom", `<div class="row between"><h2>自己配一个训练</h2></div>
    <p class="dim">${d.finishVersion === 1 ? "新建任务默认启用终点信息，可从旧模型接着练。已有任务续训保留原观测；是否实际启用、过线库存及末段用时可在下方任务表查看。" : "面板服务尚未同步终点用气展示，请关闭面板黑窗口并重新打开 start.bat；现有训练不受影响。"}</p>
    <p class="dim">上面两个按钮是固定做法。这里从哪起步、练多久、奖励怎么给都由你定：除随机种子外，空着的格子就是标准值；种子留空时每次派单自动随机，填整数可复现。用的还是同一个训练程序。想知道某一项有没有用，就只改这一项派一个，再派一个什么都不改的当对照，比两个任务的“近 ${d.recent} 场中位数”。只比“最好”容易被运气骗：同一个任务里，各场计时赛的成绩能差好几秒。</p>
    <div class="fields">
      <div class="field"><div class="fieldHead"><label for="customStart"><b>从哪个模型接着练</b></label><button class="small" data-act="custom-refresh" aria-label="刷新模型列表" ${S.listsRefreshing ? "disabled" : ""}>${S.listsRefreshing ? "刷新中…" : "刷新"}</button></div><select id="customStart"><option value="" ${c.start === "" ? "selected" : ""}>从零开始（和第一步一样）</option>
        ${starts.map(([value, label]) => `<option value="${esc(value)}" ${value === c.start ? "selected" : ""}>${esc(label)}</option>`).join("")}
        ${cross.length ? `<optgroup label="其他赛道的模型（跨赛道起步）">${cross.map(([value, label]) => `<option value="${esc(value)}" ${value === c.start ? "selected" : ""}>${esc(label)}</option>`).join("")}</optgroup>` : ""}</select>
        <span>默认从最好那场的模型继续；也可选择导入的 PT 或最后模型。${cross.length ? "选“其他赛道的模型”是跨赛道起步：继承它已经会的漂移、集气和加速，这张图的走线和成绩重新练，空着的设置按第一步的标准给。有没有用要看对照：再派一个“从零开始”的，比两个任务在任务表里的“首次完赛”、完赛的场次和最好成绩。" : ""}</span></div>
      <div class="field"><div class="fieldHead"><label for="customMachine"><b>本机训练位置</b></label><button class="small" data-act="custom-refresh" aria-label="刷新本机 worker 状态" ${S.listsRefreshing ? "disabled" : ""}>${S.listsRefreshing ? "刷新中…" : "刷新"}</button></div><select id="customMachine">${machineOptions}</select>
        <span>本机位置在忙也能派：任务排队，前一个结束后自动开始。</span></div>
      <label class="field"><b>练多久（小时）</b><input type="number" id="customHours" min="0.05" max="24" step="0.5" value="${esc(isFinite(c.hours) ? c.hours : "")}">
        <span>0.05 到 24。</span></label>
      <label class="field"><b>备注（可不填）</b><input id="customTag" maxlength="16" value="${esc(c.tag)}" placeholder="比如 wsp2">
        <span>会写进任务名，方便以后认出来。只能用字母和数字，字母开头。</span></label>
    </div>
    <div class="fields">${d.knobs.filter(k => !POSITION_FLAGS.includes(k.name) && k.name !== "--local-wall-penalty" && !KSV_FLAGS.includes(k.name)).map(box).join("")}</div>
    <details class="positionPicker" ${c.positionsOpen ? "open" : ""}><summary>高级设置：赛道起点与局部加罚</summary><div id="customPositions"></div></details>
    ${ksvBlock}
    ${d.switches.map(item => `<label class="switch"><input type="checkbox" data-switch="${esc(item.name)}" ${c.switches[item.name] ? "checked" : ""}><span><b>${esc(item.label)}</b>${esc(item.help)}</span></label>`).join("")}
    <p id="customDiff">${customDiff()}</p>
    <div class="row"><button data-act="custom-reset">全部恢复标准</button><span class="taskControlHint">用右下角按钮开始进阶训练</span></div>`);
  put("customMachine", machineOptions, true);  // update options in place, including when this select has focus
  renderPositions(); loadCourse();
  syncTaskPrimary();
}

async function refreshTrainingLists() {
  if (S.listsRefreshing) return;
  S.listsRefreshing = true;
  renderTrain(); renderCustom();
  try { await refresh(); }
  finally {
    S.listsRefreshing = false;
    if (isTaskSetupView() && S.d) { renderTrain(); renderCustom(); }
  }
}

function customSubmit(button, track, name) {
  const d = S.d, c = S.custom, settings = {}, problems = [];
  for (const knob of d.knobs) {
    if (!c.ksvOn && KSV_FLAGS.includes(knob.name)) continue;
    const value = customValue(knob);
    if (value == null) continue;
    if (!isFinite(value) || value < knob.low || value > knob.high || (knob.integer && !Number.isInteger(value)))
      problems.push(`${knob.label}要填 ${knob.low} 到 ${knob.high} 之间的${knob.integer ? "整数" : "数"}`);
    else if (knob.name === "--seed" || value !== customStandard(knob)) settings[knob.name] = value;
  }
  if (!(c.hours >= 0.05 && c.hours <= 24)) problems.push("练多久要填 0.05 到 24 之间的小时数");
  if (c.tag && !/^[A-Za-z][A-Za-z0-9]{0,15}$/.test(c.tag)) problems.push("备注只能用字母和数字，字母开头，最多 16 个字符");
  if (positionProblem()) problems.push(positionProblem());
  if (c.ksvOn) {
    if (!c.ksv?.id) problems.push("KSV 路线学习开着：先选一份参考 KSV，并等它读取完成");
    else if (KSV_FLAGS.reduce((sum, flag) => sum + Number(c.values[flag] || 0), 0) <= 0)
      problems.push("KSV 走线起步、路线奖励和速度奖励至少要有一项大于 0");
    else if (c.ksv.starts === 0 && Number(c.values["--ksv-start"] || 0) > 0)
      problems.push("这份 KSV 没有可用的起步点，把“KSV 走线起步”改成 0 或换一份 KSV");
  }
  if (problems.length) return note(false, problems.join("；") + "。");
  const machine = panelMachines(S.o).find(m => m.name === c.machine), rows = customChanges();
  const crossTrack = customCross();
  const start = c.start ? (crossTrack ? "跨赛道起步 · " : "") + ([...customStarts(), ...crossStarts()].find(([value]) => value === c.start) || [c.start, c.start])[1] : "从零开始";
  act(button, { action: "custom", track, machine: c.machine, hours: c.hours, kart: S.kart,
                start: crossTrack ? c.start.slice(CROSS.length) : c.start || null, crossTrack, settings,
                repeat: taskRepeatNow(), ...taskRaceNow(),
                ksvReference: c.ksvOn ? (c.ksv?.id || null) : null,
                switches: d.switches.filter(item => c.switches[item.name]).map(item => item.name), tag: c.tag, queue: Boolean(machine && freeSlots(machine) === 0) },
    `在本机开始一个自己配的训练？\n《${name}》 · ${kartName()} · ${taskRaceLabel()} · ${c.hours} 小时 · ${taskFrequencyNow()} Hz\n起点：${start}\n`
      + (rows.length ? `和标准做法的差别：${rows.join("；")}` : "设置和标准做法一样")
      + (c.ksvOn && c.ksv?.id ? `\nKSV 参考：${ksvReferenceLabel(c.ksv)}` : "")
      + (machine && freeSlots(machine) === 0 ? "\n本机训练位置已占满，这个任务排队等空位后自动开始。" : ""));
}

// Fill the form from a job of the table. like: its own start and settings, so that changing one box gives a run that
// differs from it in that one thing; otherwise: continue from its model with the settings it changed.
function customCopy(name, like, ksv = false) {
  const job = allDetailJobs().find(row => row.name === name), c = S.custom;
  if (!job) return;
  const crossKart = job.kart !== S.kart;
  // A cross-kart "continue" can use the standard second-step borrow path when
  // that kart has a completed first-step model. This keeps the operation in
  // the training form instead of trying to feed another kart's model to the
  // custom-start selector.
  if (crossKart && !like && (S.d.borrowable || []).some(kart => kart.id === job.kart)) {
    S.borrow = job.kart;
    S.fromFirst = false;
    renderTrain();
    $("#train").scrollIntoView({ behavior: "smooth", block: "start" });
    note(true, `已切换到“接着练”，借用 ${jobKartName(job)} 的走线作为起点；成绩会用 ${kartName()} 的物理重新训练。`);
    return;
  }
  let missing = false;
  if (crossKart) { c.start = ""; missing = true; }
  else if (!like) c.start = job.model ? job.name : job.last ? job.name + ":last" : "";
  else if (!job.init) c.start = "";
  else {
    const value = job.start ? (job.start[1] === "last" ? job.start[0] + ":last" : job.start[0]) : null;
    // A 跨赛道起步 run started from another map's model: the same model is offered again only while it is still
    // that map's fastest of its kart.
    const crossValue = job.borrowTrack && job.start ? CROSS + job.start[0] : null;
    if (crossValue && crossStarts().some(([known]) => known === crossValue)) c.start = crossValue;
    else if (value && customStarts().some(([known]) => known === value)) c.start = value;
    else missing = true;
  }
  c.values = Object.fromEntries(Object.entries(job.settings).map(([flag, value]) => [flag, String(value)]));
  c.switches = Object.fromEntries(job.switches.filter(flag => S.d.switches.some(item => item.name === flag)).map(flag => [flag, true]));
  c.ksv = job.ksvReference ? { ...job.ksvReference, library: null } : null;
  setKsvLearning(Boolean(job.ksvReference) || ksv);
  S.taskDraft = { ...defaultTaskDraft(S.track, S.kart), ...(S.taskDraft || {}), track: S.track, kart: S.kart,
    freq: taskFrequencyFromRepeat(job.repeat ?? 2), mode: job.mode || TASK_DEFAULTS.mode,
    speedVersion: job.speedVersion || TASK_DEFAULTS.speedVersion, speedTier: job.speedTier || TASK_DEFAULTS.speedTier };
  renderTaskPickers();
  if ($("#custom").contains(document.activeElement)) document.activeElement.blur();
  renderCustom();
  $("#custom").scrollIntoView({ behavior: "smooth", block: "start" });
  if (ksv && !job.ksvReference) {
    $(".ksvLearning")?.scrollIntoView({ behavior: "smooth", block: "center" });
    return note(!missing, missing ? "已打开“KSV 路线学习”，但这个任务的模型现在用不了，起点请自己选；再选一份参考 KSV。"
      : `已填好：从 ${name} 接着练，并打开了“KSV 路线学习”。选一份参考 KSV，再点右下角的按钮开始。`);
  }
  note(!missing, missing ? (crossKart
    ? `已把 ${jobKartName(job)} 的训练设置复制到 ${kartName()}。跨车型不能直接复用模型，当前从零开始；如果要借用走线，请用“接着练”里的借车选项。`
    : `${name} 改过的设置已照抄，但它的起点（${job.init}）不是这张图这辆车现在还留着模型的任务，起点请自己选。`)
    : like ? `已把 ${name} 的起点和它改过的设置填进“自己配一个训练”。改一项再派出去，就是只差这一项的对照。`
    : `已填好：从 ${name} 接着练，它改过的设置也一起带上了。可以再改，然后点“派出去”。`);
}

// “放进游戏对战” is no longer on the page. What is left is one line, and only on a map whose recording in the game
// is still an AI replay put there earlier: without it there would be no button to get the player's own record back.
function renderGame() {
  const g = S.d.game, section = $("#game");
  section.hidden = g.holds !== "ai";
  if (section.hidden) return;
  put("game", `<div class="row"><span>游戏里这张图现在放着的还是以前放进去的 <b>AI ${sec(g.ai)} 秒</b>${g.own != null ? `，你自己的记录（${sec(g.own)} 秒）有留底` : g.backups ? "，你自己的记录有留底" : "，没有找到你自己记录的留底"}。</span>
    <button data-act="restore" ${g.backups ? "" : "disabled"}>换回我自己的记录</button></div>`);
}

function paceOf(job) {
  const p = job.pace;
  if (!job.active || !p) return "";
  const finished = job.races.filter(race => race[1] === "finished");
  const race = job.best ?? (finished.length ? finished[finished.length - 1][2] : null);
  const wait = p.nextRace < 60 ? "不到 1 分钟" : `约 ${Math.round(p.nextRace / 60)} 分钟`;
  const age = p.updated == null ? "" : Math.max(0, Math.round(Date.now() / 1000 - p.updated));
  const stale = age > 90;
  return `<span class="pace ${stale ? "warnText" : ""}">本任务合计模拟速度：实时的 ${p.speedup} 倍${race ? `<br>按 ${sec(race)} 秒一局折算，约 ${Math.round(60 * p.speedup / race)} 局/分钟的驾驶量` : ""}<br>累计等效驾驶 ${p.driven} 小时，下一场计时赛${wait}后${age !== "" ? `<br>${stale ? "进度文件已超过" : "进度更新"} ${age} 秒` : ""}</span>`;
}

const matchesJobFilter = job => S.jobFilter === "all" || (S.jobFilter === "running" ? job.active : !job.active);
const jobStart = job => Number.isFinite(job.started) && job.started > 0 ? job.started : 0;
const allDetailJobs = () => S.d?.allJobs || S.d?.jobs || [];
const jobKartName = job => (S.o?.karts || []).find(kart => kart.id === job.kart)?.name || `车型 ${job.kart}`;
const visibleJobs = () => [...allDetailJobs()].filter(matchesJobFilter).sort((a, b) => {
  const group = Number(b.active) - Number(a.active);
  if (group) return group;
  // Historical jobs follow their real start time, regardless of score or last log update.
  return !a.active ? jobStart(b) - jobStart(a) : (a.best ?? Infinity) - (b.best ?? Infinity);
});
const startedLabel = job => jobStart(job) ? new Date(job.started * 1000).toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false }) : "未记录";
function filterButtons() {
  return `<span>任务显示</span><div class="segmented" role="group" aria-label="任务状态筛选">${[["all", "全部"], ["running", "训练中"], ["history", "历史"]].map(([key, label]) => `<button class="${S.jobFilter === key ? "on" : ""}" data-job-filter="${key}" aria-pressed="${S.jobFilter === key}">${label}</button>`).join("")}</div>`;
}
function renderTaskFilters() { put("taskFilters", filterButtons()); }

function raceResultCard(kind, seconds, row, collisions, outcome, delta = "", hours = null) {
  const finished = outcome === "finished" && Number.isFinite(seconds);
  const gauge = Number.isFinite(row?.end_gauge) ? row.end_gauge * 100 : null;
  const split = Number.isFinite(row?.final_500_s) ? row.final_500_s : null;
  const crashes = Number.isInteger(collisions) && collisions >= 0 ? collisions : null;
  const nitro = Number.isInteger(row?.end_nitro) && row.end_nitro >= 0 ? row.end_nitro : null;
  const crashTone = crashes == null ? "" : crashes === 0 ? "clean" : crashes <= 3 ? "warn" : "bad";
  const gaugeTone = gauge == null ? "" : gauge >= 50 ? "good" : gauge >= 20 ? "warn" : "bad";
  return `<div class="raceMini ${kind}">
    <div class="raceMiniHead"><span class="raceMiniKind">${kind === "best" ? "最佳" : "最近"}${Number.isFinite(hours) ? `<small class="raceMiniAt" title="这次评测时已训练 ${Number(hours).toFixed(2)} 小时">${Number(hours).toFixed(2)}h</small>` : ""}</span><b class="raceMiniTime ${finished ? "" : outcome ? "miss" : ""}">${finished ? raceTime(seconds) : outcome ? "未完赛" : "—"}</b>${delta ? `<div class="raceMiniDeltas">${delta}</div>` : ""}</div>
    <div class="raceMiniMetrics">
      <span class="raceMetric crash ${crashTone}" title="连续碰墙的决策合并为一次"><span class="raceMetricHead">碰撞</span><b>${crashes == null ? "—" : `${crashes} 次`}</b></span>
      <span class="raceMetric gauge ${gaugeTone}" title="${outcome === "finished" ? "冲线时" : "结束时"}剩余油量；旧日志可能没有记录"><span class="raceMetricHead">油量</span><b>${gauge == null ? "—" : `${gauge.toFixed(1)}%`}${gauge == null ? "" : `<i class="miniGauge"><em style="width:${Math.min(100, Math.max(0, gauge))}%"></em></i>`}</b></span>
      <span class="raceMetric split" title="最后 500 米用时"><span class="raceMetricHead">末500m</span><b>${split == null ? "—" : `${split.toFixed(3)} 秒`}</b></span>
      <span class="raceMetric nitro" title="过线时剩余的加速库存"><span class="raceMetricHead">库存</span><b>${nitro == null ? "—" : `${nitro} 个`}</b></span>
    </div>
  </div>`;
}
function countdownText(ms) {
  if (!Number.isFinite(ms) || ms <= 0) return "0:00";
  const total = Math.ceil(ms / 1000), hours = Math.floor(total / 3600);
  const minutes = Math.floor(total % 3600 / 60), seconds = total % 60;
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`
    : `${minutes}:${String(seconds).padStart(2, "0")}`;
}
function tickCountdowns() {
  const now = Date.now();
  for (const element of document.querySelectorAll("[data-countdown]")) {
    const until = Number(element.dataset.countdown);
    if (!Number.isFinite(until) || until <= 0) continue;
    element.textContent = countdownText(until - now);
    element.classList.toggle("due", until - now <= 0);
  }
}
function deltaChip(seconds, base, label, prefix = "") {
  if (!Number.isFinite(seconds) || !Number.isFinite(base) || base <= 0) return "";
  const percent = seconds / base * 100, sign = seconds > 0 ? "+" : "";
  const kind = Math.abs(seconds) < 0.005 ? "flat" : seconds < 0 ? "faster" : "slower";
  const arrow = kind === "flat" ? "＝" : seconds < 0 ? "▼" : "▲";
  return `<span class="delta ${kind}" title="${esc(label)}">${prefix ? `<span class="deltaLabel">${esc(prefix)}</span>` : ""}${arrow} ${sign}${sec(seconds)} 秒 · ${sign}${percent.toFixed(2)}%</span>`;
}
function medianValue(values) {
  const sorted = values.filter(Number.isFinite).sort((a, b) => a - b);
  if (!sorted.length) return null;
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}
function averageValue(values) {
  const numbers = values.filter(Number.isFinite);
  return numbers.length ? numbers.reduce((sum, value) => sum + value, 0) / numbers.length : null;
}
function rollingSeries(races, window = 10) {
  const sorted = races.map(race => [Number(race[0]), Number(race[2])])
    .filter(race => Number.isFinite(race[0]) && Number.isFinite(race[1]))
    .sort((a, b) => a[0] - b[0]);
  const median = [], average = [];
  for (let index = 0; index < sorted.length; index++) {
    const values = sorted.slice(Math.max(0, index - window + 1), index + 1).map(race => race[1]);
    median.push([sorted[index][0], medianValue(values)]);
    average.push([sorted[index][0], averageValue(values)]);
  }
  return { median, average };
}
function curveLegendHTML(scope, color) {
  return `<div class="curveLegend" aria-label="成绩曲线图例"><span><i class="best" style="background:${color}"></i>历史最佳</span><span><i class="median"></i>${scope}中位</span><span><i class="average"></i>${scope}平均</span></div>`;
}
function runOriginText(job) {
  if (job.parent) return `从上一代的${job.parent.which === "last" ? "最后" : "最好"}模型继续训练`;
  if (job.start) return `从「${job.start[0]}」的${job.start[1] === "last" ? "最后" : "最好"}模型起步`;
  if (job.imported) return `导入模型：${job.imported.filename || job.imported.which || "已导入"}`;
  if (job.init) return `从模型文件 ${job.init} 起步`;
  return "从零开始";
}
function runParentText(job) {
  const parent = job.parent;
  if (!parent) return "";
  const bits = [`「${parent.name}」${parent.status ? `（${parent.status}）` : ""}`,
    parent.best == null ? "暂无成绩" : `当时最好 ${raceTime(parent.best)}`];
  if (Number.isFinite(parent.hours)) bits.push(`已练 ${Number(parent.hours).toFixed(2)}${Number.isFinite(parent.planned) ? ` / ${Number(parent.planned).toFixed(2)}` : ""} 小时`);
  return bits.join(" · ");
}
function jobRaceSettings(job) {
  const legacy = typeof job.speed === "string" ? job.speed.split("·").map(part => part.trim()) : [];
  const hasMode = ["个人", "组队"].includes(legacy[0]);
  const offset = hasMode ? 1 : 0;
  const mode = job.mode || (hasMode ? legacy[0] : TASK_DEFAULTS.mode);
  const version = job.speedVersion || legacy[offset] || TASK_DEFAULTS.speedVersion;
  const tier = job.speedTier || legacy[offset + 1] || TASK_DEFAULTS.speedTier;
  const frequency = job.frequency || `${taskFrequencyFromRepeat(job.repeat ?? 2)} Hz`;
  return { mode, speed: `${version} · ${tier}`, frequency };
}
function evolutionButton(job) {
  return job?.evolution
    ? `<button class="small" data-act="evolution-merge" data-job="${esc(job.name)}" title="看这条训练链破纪录的录像：最近 1 场，或最近 8 场同场出发（同车、同图、同模式、同速度档）">进化赛 ${Number(job.evolution)}</button>`
    : "";
}
function jobCardHTML(j, history = false) {
  const driverLabel = state => ({ current: "已更新", outdated: "待更新", missing: "未生成", failed: "更新失败", waiting: "排队中", updating: "正在更新", unavailable: "资源不可用", untrained: "暂无可用模型" }[state] || "待读取");
  const finished = history && j.active === false;
  const recentWindow = Number(S.o?.recentWindow) || 10;
  const hours = Number(j.hours) || 0, planned = Number(j.planned) || 0;
  const percent = planned > 0 ? Math.min(100, Math.max(0, hours / planned * 100)) : 0;
  const p = j.pace, last = j.lastRace, lastFinished = last?.[1] === "finished";
  const paceRace = j.best ?? (lastFinished ? last[2] : null);
  const age = p?.updated == null ? null : Math.max(0, Math.round(Date.now() / 1000 - p.updated));
  const stale = age != null && age > 90;
  const recent = j.recent || {};
  const lastSeconds = lastFinished ? Number(last[2]) : null;
  const until = p && Number.isFinite(p.nextRace)
    ? ((Number.isFinite(p.updated) ? p.updated : Date.now() / 1000) + p.nextRace) * 1000 : null;
  const parentNote = runParentText(j);
  const parentDelta = j.best != null && Number.isFinite(j.parent?.best)
    ? deltaChip(j.best - j.parent.best, j.parent.best, "当前最好成绩相对上一代") : "";
  const recentTimes = (j.recentTimes || []).map(Number).filter(Number.isFinite);
  const curveMedian = medianValue(recentTimes);
  const lastDelta = lastSeconds != null && Number.isFinite(j.best)
    ? deltaChip(lastSeconds - j.best, j.best, "最近一场相对最佳成绩") : "";
  const recentScope = Math.min(recentWindow, Math.max(1, recentTimes.length));
  const stabilityGap = curveMedian != null && Number.isFinite(j.best) && recentTimes.length >= 3
    ? deltaChip(curveMedian - j.best, j.best, `近 ${recentScope} 场完赛成绩中位相对历史最佳`,
      `近 ${recentScope} 场中位比最佳`) : "";
  const fastest = recentTimes.length ? Math.min(...recentTimes) : null;
  const curveRaces = (j.races?.length ? j.races : recentTimes.map((seconds, index) =>
    [(index + 1) / Math.max(1, recentTimes.length), "finished", seconds]))
    .map(race => [Number(race[0]), race[1], Number(race[2])])
    .filter(race => Number.isFinite(race[0]));
  const curveFinished = curveRaces.filter(race => race[1] === "finished" && Number.isFinite(race[2]));
  const curveUnfinished = curveRaces.length - curveFinished.length;
  const curveBest = curveFinished.length ? Math.min(...curveFinished.map(race => race[2])) : j.best;
  const curveAverage = averageValue(recentTimes);
  const curveHours = Math.max(Number(j.hours) || 0, ...curveRaces.map(race => race[0]), 0);
  const curveColor = S.colors[j.name] || "#7db1ff";
  const reverse = /_rvs$/i.test(j.map);
  const mapUrl = `/img/${encodeURIComponent(j.map)}`;
  const kartUrl = `/kart-img/${encodeURIComponent(j.kart)}.webp`;
  const compactHours = value => Number.isInteger(value) ? String(value) : value.toFixed(2);
  const trainingHours = planned > 0 ? `${compactHours(hours)}/${compactHours(planned)}h` : `${compactHours(hours)}h`;
  const paramsText = j.extras?.length ? j.extras.join(" · ") : "标准训练参数";
  const seedText = j.seed == null ? "默认 1" : String(j.seed);
  const freshness = age == null ? "未写入" : stale ? "延迟" : "";
  const countdownTitle = `下一场计时赛${age == null ? "；进度文件尚未写入" : `；进度更新于 ${age} 秒前${stale ? "，数据已延迟" : ""}`}`;
  const driverClass = j.driver?.state === "current" ? "good" : j.driver?.state === "failed" ? "bad" : "";
  const race = jobRaceSettings(j);
  const meta = history
    ? `<span>开始 <b>${startedLabel(j)}</b></span><span>训练 <b>${trainingHours}</b></span>`
    : `<span><b>${esc(j.machine || "本机")}</b></span><span>第${Number.isFinite(j.stage) ? j.stage : "?"}步</span><span>训练 ${trainingHours}</span><span class="runPlanProgress" role="progressbar" aria-label="计划进度" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(percent)}" title="计划进度 ${Math.round(percent)}% · ${hours.toFixed(2)} / ${planned ? planned.toFixed(2) : "?"} 小时${planned ? ` · 剩余 ${Math.max(0, planned - hours).toFixed(2)} 小时` : ""}"><span>计划进度</span><i aria-hidden="true"><em style="width:${percent}%"></em></i><b>${Math.round(percent)}%</b></span>`;
  const metrics = history
    ? `<div class="runMetrics historyMetrics">
        <div class="runMetric"><span>开始</span><b>${startedLabel(j)}</b></div>
        <div class="runMetric"><span>训练时长</span><b>${trainingHours}</b></div>
        <div class="runMetric"><span>完赛场次</span><b>${Number(recent.finished) || 0}/${Number(recent.races) || 0}</b></div>
        <div class="runMetric"><span>随机种子</span><b>${esc(seedText)}</b></div>
      </div>`
    : `<div class="runMetrics">
        <div class="runMetric" title="实时加速倍率"><span>模拟速度</span><b>${p ? `${p.speedup}×` : "—"}</b></div>
        <div class="runMetric" title="累计等效驾驶时间"><span>累计驾驶</span><b>${p ? `${p.driven} h` : "—"}</b></div>
        <div class="runMetric" title="每分钟模拟圈数"><span>模拟圈数</span><b>${p && paceRace ? `${Math.round(60 * p.speedup / paceRace)} 局/分` : "—"}</b></div>
        <div class="runMetric countdownMetric" title="${countdownTitle}"><span>下一场${freshness ? `<em class="runMetricNote warnText">${freshness}</em>` : ""}</span><b class="runCountdown ${until && until - Date.now() <= 0 ? "due" : ""}" data-countdown="${until ? Math.round(until) : ""}">${until ? countdownText(until - Date.now()) : "—"}</b></div>
      </div>`;
  return `<article class="runCard">
    <div class="runCardHead">
      <div class="runArt">
        <span class="runPick runMapPick" title="地图：${esc(j.mapName || j.map)}"><span class="runPickImage"><b class="runArtGlyph" aria-hidden="true">地</b><img src="${mapUrl}" alt="" loading="lazy" draggable="false" onerror="this.style.display='none'">${reverse ? '<i class="reverseMark" aria-label="反向地图"></i>' : ""}</span><span class="runPickName">${esc(j.mapName || j.map)}</span></span>
        <span class="runPick runKartPick" title="车型：${esc(j.kartName || `车型 ${j.kart}`)}"><span class="runPickImage"><b class="runArtGlyph" aria-hidden="true">车</b><img src="${kartUrl}" alt="" loading="lazy" draggable="false" onerror="this.style.display='none'"></span><span class="runPickName">${esc(j.kartName || `车型 ${j.kart}`)}</span></span>
      </div>
      <div class="runTitleBlock">
        <div class="runNameRow"><span class="runCardName" title="${esc(j.name)}">${esc(j.name)}</span><span class="state ${jobStatusTone(j.status)}"${j.error ? ` title="${esc(j.error)}"` : ""}>${esc(j.statusText || (finished ? "完成" : "训练中"))}</span></div>
        <div class="runRaceSettings" aria-label="比赛设置"><span class="runSetting mode"><span>模式</span><b>${esc(race.mode)}</b></span><span class="runSetting speed"><span>速度</span><b>${esc(race.speed)}</b></span><span class="runSetting"><span>频率</span><b>${esc(race.frequency)}</b></span></div>
        <div class="runCardMeta">${meta}</div>
      </div>
      <div class="runActions">${j.model ? `<button class="small" data-act="export-model" data-job="${esc(j.name)}" data-which="best" title="下载这个任务的最好模型 PT">导出最好 PT</button>` : ""}${j.last ? `<button class="small" data-act="export-model" data-job="${esc(j.name)}" data-which="last" title="下载这个任务的最后模型 PT">导出最后 PT</button>` : ""}${j.model ? `<button class="small" data-act="export-keys" data-job="${esc(j.name)}" title="用最好模型在本机跑一场（几秒），下载逐拍按键和车辆状态的指法 JSON">导出指法</button>` : ""}<button class="small" data-act="analysis-job" data-job="${esc(j.name)}">成绩分析</button><button class="small" data-act="lineage" data-job="${esc(j.name)}">继承链</button>${!history && j.active ? `<button class="small danger" data-act="stop" data-job="${esc(j.name)}" aria-label="停止任务 ${esc(j.name)}">停止</button>` : ""}</div>
    </div>
    <div class="runMain">
      <section class="runPerformance" aria-label="成绩表现">
        <div class="runSectionHead"><span class="runSectionTitle">成绩</span></div>
        <div class="runRaceGrid">
          ${raceResultCard("best", j.best, j.resources?.best, j.collisions?.best, j.best == null ? null : "finished", parentDelta)}
          ${raceResultCard("last", lastFinished ? last[2] : null, j.resources?.last, j.collisions?.last, last?.[1] || null, lastDelta, last?.[0])}
        </div>
      </section>
      <section class="runStatusPanel" aria-label="训练状态">
        <div class="runTrendBox">
          <div class="runTrendTop"><span class="runTrendTitle">成绩曲线 <b class="runTrendValue">${raceTime(curveBest)}</b></span>${stabilityGap}</div>
          <div class="runTrendChart">${curveFinished.length ? `<canvas data-task-curve="${esc(j.name)}" role="img" aria-label="${esc(j.name)} 训练成绩曲线，最好 ${raceTime(curveBest)}"></canvas>` : '<div class="runTrendEmpty">还没有完赛成绩</div>'}</div>
          ${curveFinished.length ? curveLegendHTML(`近 ${recentScope} 场`, curveColor) : ""}
          <div class="runTrendFoot">${fastest == null ? "<span>暂无完赛成绩</span>" : `<span>完赛 <b>${Number(recent.finished) || 0}/${Number(recent.races) || 0}</b></span><span>中位 <b>${raceTime(curveMedian)}</b></span><span>平均 <b>${raceTime(curveAverage)}</b></span><span>最快 <b>${raceTime(fastest)}</b></span>`}</div>
        </div>
      </section>
    </div>
    ${metrics}
    <details class="runDetails" data-job-details="${esc(j.name)}" ${S.taskDetails.has(j.name) ? "open" : ""}>
      <summary>任务详情</summary>
      <div class="runDetailsBody">
        <div class="runDetail"><span>开始</span><b>${startedLabel(j)}</b></div>
        ${history ? "" : `<div class="runDetail"><span>司机</span><b class="${driverClass}" title="${esc(j.driver?.reason || "")}">${driverLabel(j.driver?.state)}</b></div>`}
        <div class="runDetail"><span>种子</span><b>${esc(seedText)}</b></div>
        <div class="runDetail wide"><span>起点</span><b>${esc(runOriginText(j))}</b></div>
        ${parentNote ? `<div class="runDetail wide"><span>上一代</span><b>${esc(parentNote)}</b></div>` : ""}
        <div class="runDetail wide"><span>训练参数</span><b>${esc(paramsText)}</b></div>
        <div class="runDetail wide"><span>终点信息</span><b>${esc(finishModeLabel(j.finishMode))}</b></div>
      </div>
    </details>
  </article>`;
}

function renderActiveJobs() {
  const running = [...(S.o?.activeJobs || [])].sort((a, b) =>
    (Number.isFinite(a.best) ? a.best : Infinity) - (Number.isFinite(b.best) ? b.best : Infinity)
    || a.name.localeCompare(b.name));
  $("#activeJobs").ariaBusy = "false";
  const cards = running.map(job => jobCardHTML(job, false)
    .replace('<div class="runActions">', `<div class="runActions">${evolutionButton(job)}`)).join("");
  put("activeJobs", `<div class="runningBox"><div class="runningHead"><div class="runningTitle"><h2>当前任务</h2><span class="runningSub">进行中 <span class="runningCount"><b>${running.length}</b> 个</span></span></div><div class="runningActions">${driverUpdateControls()}</div></div>
    ${running.length ? `<div class="runCards">${cards}</div>` : '<div class="runningEmpty" role="status"><b>没有进行中的任务</b><span>到“新建任务”页选好地图和车型，训练开始后会显示在这里。</span></div>'}</div>`);
  scheduleTaskCurves("activeJobs", running);
  tickCountdowns();
}

const historyHours = value => {
  const hours = Number(value) || 0;
  return `${Number.isInteger(hours) ? hours : hours.toFixed(2)} h`;
};

function historyRowHTML(job) {
  const mapName = job.mapName || job.map;
  const kart = job.kartName || jobKartName(job);
  const race = jobRaceSettings(job);
  const last = job.lastRace, lastSeconds = last?.[1] === "finished" ? Number(last[2]) : null;
  const seed = job.seed == null ? "默认 1" : String(job.seed);
  const statusTone = jobStatusTone(job.status);
  const menu = `<details class="jobMore historyMore" data-job-more="${esc(job.name)}"><summary aria-label="${esc(job.name)} 的操作">...</summary><div class="jobMenu historyMenu">
    <div class="historyMenuName" title="${esc(job.name)}">${esc(job.name)}</div>
    ${!job.active && (job.model || job.last) ? `<button class="small" data-act="continue-open" data-job="${esc(job.name)}" title="选这次的最好成绩或最后的状态当起点，沿用设置或让 AI 教练调整，再练一轮">下一轮训练…</button>` : ""}
    <button class="small" data-act="analysis-job" data-job="${esc(job.name)}">成绩分析</button>
    <button class="small" data-act="lineage" data-job="${esc(job.name)}">继承链</button>
    ${job.model ? `<button class="small" data-act="export-model" data-job="${esc(job.name)}" data-which="best">导出最好 PT</button>` : ""}
    ${job.last ? `<button class="small" data-act="export-model" data-job="${esc(job.name)}" data-which="last">导出最后 PT</button>` : ""}
    ${job.model ? `<button class="small" data-act="export-keys" data-job="${esc(job.name)}" title="用最好模型在本机跑一场（几秒），下载逐拍按键和车辆状态的指法 JSON">导出指法</button>` : ""}
    ${job.evolution ? `<button class="small" data-act="evolution-merge" data-job="${esc(job.name)}">进化赛 ${Number(job.evolution)}</button>` : ""}
  </div></details>`;
  return `<div class="historyRow" role="row" data-created="${jobStart(job)}" title="${esc(job.name)}">
    <div class="historyThumbCell" role="cell"><span class="historyThumb"><b aria-hidden="true">地</b><img src="/img/${encodeURIComponent(job.map)}" alt="" loading="lazy" draggable="false" onerror="this.style.display='none'"></span></div>
    <div class="historyNameCell" role="cell"><span class="historyName" title="${esc(mapName)}">${esc(mapName)}</span><span class="historySub" title="任务名：${esc(job.name)}">${esc(job.name)}</span></div>
    <div class="historyThumbCell" role="cell"><span class="historyThumb kart"><b aria-hidden="true">车</b><img src="/kart-img/${encodeURIComponent(job.kart)}.webp" alt="" loading="lazy" draggable="false" onerror="this.style.display='none'"></span></div>
    <div class="historyNameCell" role="cell"><span class="historyName" title="${esc(kart)}">${esc(kart)}</span><span class="historySub" title="操作频率 · 模式 · 速度${job.build ? ` · 改装：${esc(job.buildLabel || job.build)}` : ""}">${esc(race.frequency)} · ${esc(race.mode)} · ${esc(race.speed)}${job.build ? ` · 改装 ${esc(buildShort(job.build))}` : ""}</span></div>
    <div class="historyStatus" role="cell"><span class="state ${statusTone}"${job.error ? ` title="${esc(job.error)}"` : ""}>${esc(job.statusText || "完成")}</span></div>
    <div class="num historyTime" role="cell">${raceTime(job.best)}</div>
    <div class="num historyTime" role="cell">${last == null ? "—" : lastSeconds == null ? '<span class="dim">未完赛</span>' : raceTime(lastSeconds)}</div>
    <div class="num" role="cell">${historyHours(job.hours)}</div>
    <div class="num" role="cell">${esc(seed)}</div>
    <div class="num historyCreated" role="cell">${startedLabel(job)}</div>
    <div class="historyActionCell" role="cell">${menu}</div>
  </div>`;
}

function renderGlobalTasks() {
  const rows = [...(S.o?.jobs || [])];
  const filtered = S.jobFilter === "running" ? rows.filter(row => row.active) : S.jobFilter === "history" ? rows.filter(row => !row.active) : rows;
  const history = S.jobFilter === "history";
  if (history) filtered.sort((a, b) => jobStart(b) - jobStart(a) || String(a.name).localeCompare(String(b.name)));
  const openMenu = $("#globalTasksBody details.jobMore[open]")?.dataset.jobMore;
  const toolbar = history
    ? `<div class="jobsToolbar"><div class="viewFilters"><b>历史任务</b><span>${filtered.length} 个任务 · 按创建时间从新到旧</span></div></div>`
    : `<div class="jobsToolbar"><div class="viewFilters">${filterButtons()}<span>${filtered.length} 个任务</span></div></div>`;
  const body = history
    ? filtered.length
      ? `<div class="historyTableWrap"><div class="historyTable" role="table" aria-label="历史任务"><div class="historyHeader" role="row"><div role="columnheader"></div><div role="columnheader">地图</div><div role="columnheader"></div><div role="columnheader">车</div><div role="columnheader">状态</div><div class="num" role="columnheader">最佳完赛</div><div class="num" role="columnheader">最后完赛</div><div class="num" role="columnheader">执行</div><div class="num" role="columnheader">种子</div><div class="num" role="columnheader">创建时间</div><div role="columnheader" aria-label="操作"></div></div>${filtered.map(historyRowHTML).join("")}</div></div>`
      : `<div class="jobsEmpty">还没有历史任务。</div>`
    : filtered.length
      ? `<div class="runCards">${filtered.map(job => jobCardHTML(job, false)
          .replace('<div class="runActions">', `<div class="runActions">${evolutionButton(job)}`)).join("")}</div>`
      : `<div class="jobsEmpty">当前筛选下没有任务。</div>`;
  put("globalTasksBody", `${toolbar}${body}`);
  if (openMenu) for (const menu of document.querySelectorAll("#globalTasksBody details.jobMore")) {
    if (menu.dataset.jobMore === openMenu) { menu.open = true; positionJobMenu(menu); }
  }
  if (!history) scheduleTaskCurves("globalTasksBody", filtered);
}

function renderComputerPage() {
  if (!S.o) return;
  const rows = panelMachines(S.o);
  put("computerList", rows.length ? `<div class="machines">${rows.map(m => `<div class="machine ${m.online ? "" : "off"}"><div class="machineHead"><b>${esc(m.name)}</b><span class="state ${m.online && m.approved ? "run" : ""}">${m.approved ? (m.online ? "在线" : "离线") : "待接入"}</span></div><span>位置：<strong>${esc(workerAddress(m) || "本机")}</strong> · ${m.cpus ?? "?"} 线程</span><span>${m.running || 0}/${m.slots || 0} 个训练位使用中 · ${m.queued || 0} 个排队</span></div>`).join("")}</div>` : `<p class="dim">本机 worker 未在线。</p>`);
}

function partialProgressText(job) {
  const progress = job.progress;
  if (!progress?.last) return "训练还没有记录到一次计时评估。";
  const meters = value => Number.isFinite(Number(value)) ? `${Math.round(Number(value))} 米` : "距离未记录";
  const last = progress.last, farthest = progress.farthest;
  const stalled = Number(last.round) - Number(farthest.round);
  const stuck = Number.isFinite(stalled) && stalled > 0
    ? `；第 ${farthest.round} 轮之后已 ${stalled} 轮没有超过最远进度` : "";
  return `最近一次${last.outcome === "finished" ? `完赛 ${raceTime(Number(last.seconds))}` : `未完赛，跑到 ${meters(last.progress)}`}；最远一次跑到 ${meters(farthest.progress)}（第 ${farthest.round} 轮）${stuck}。`;
}

function partialReplayHTML(job, state, generating) {
  const last = job.lastReplay, farthest = job.farthestReplay;
  const notes = [];
  if (job.farthestFallback) {
    notes.push("这条旧任务没有单独的最远快照；最后一次恰好就是最远进度，因此两个入口会打开同一段回放。");
  } else if (!job.canFarthestReplay) {
    notes.push("这条旧任务没有保存最远快照；重新训练一次后会记录最远一次。");
  }
  if (job.canLastReplay && job.lastReplaySnapshot === false) {
    notes.push("这条旧任务没有保存评测快照，最后一次回放使用当前的 last.pt，可能与“最近”成绩不完全一致。");
  }
  const note = notes.join(" ");
  const text = state.status || `${partialProgressText(job)}${note}`;
  return `<section class="analysisReplay">
    <div><h3>未完赛回放</h3><p class="${state.statusTone === "bad" ? "warnText" : "dim"}" role="status">${esc(text)}</p></div>
    <div class="analysisReplayActions">
      <button type="button" class="${last ? "primary" : ""}" data-act="analysis-partial-replay" data-source="last" ${last?.stale ? 'data-force="1"' : ""} ${generating || !job.canLastReplay ? "disabled" : ""}>${generating ? "正在生成…" : last?.stale ? "生成最新一次回放" : last ? "观看最后一次回放" : "生成最后一次回放"}</button>
      <button type="button" class="${farthest ? "primary" : ""}" data-act="analysis-partial-replay" data-source="farthest" ${generating || !job.canFarthestReplay ? "disabled" : ""}>${generating ? "正在生成…" : farthest ? "观看最远一次回放" : "生成最远一次回放"}</button>
      ${farthest?.stale ? `<button type="button" data-act="analysis-partial-replay" data-source="farthest" data-force="1" ${generating ? "disabled" : ""}>重新生成最远一次</button>` : ""}
    </div>
  </section>`;
}

function renderAnalysisDialog() {
  const state = S.analysis;
  if (!state) return;
  const meta = $("#analysisMeta");
  if (state.error) {
    meta.textContent = "成绩读取失败";
    put("analysisBody", `<div class="analysisEmpty"><b>没有读到 ${esc(state.job)} 的成绩</b><span>${esc(state.error)}</span><button type="button" class="small" data-act="analysis-retry" data-job="${esc(state.job)}">重试</button></div>`);
    return;
  }
  const job = state.data;
  if (!job) {
    meta.textContent = `正在读取 ${state.job} 的成绩…`;
    put("analysisBody", '<p class="taskLoading" role="status">正在读取最好成绩和最近成绩…</p>');
    return;
  }
  const recentTimes = (job.recentTimes || []).map(Number).filter(Number.isFinite);
  const recent = job.recent || {};
  const median = Number.isFinite(recent.median) ? recent.median : null;
  const last = job.lastRace, lastFinished = last?.[1] === "finished";
  const best = job.bestRace?.[1] === "finished" ? Number(job.bestRace[2]) : null;
  const curveRaces = (job.races?.length ? job.races : job.recentRaces || [])
    .map(race => [Number(race[0]), race[1], Number(race[2])])
    .filter(race => Number.isFinite(race[0]));
  const curveFinished = curveRaces.filter(race => race[1] === "finished" && Number.isFinite(race[2]));
  const curveBest = curveFinished.length ? Math.min(...curveFinished.map(race => race[2])) : best;
  const curveMedian = medianValue(recentTimes);
  const curveAverage = averageValue(recentTimes);
  const curveUnfinished = curveRaces.length - curveFinished.length;
  const curveHours = Math.max(Number(job.hours) || 0, ...curveRaces.map(race => race[0]), 0);
  const curveWindow = Number(S.o?.recentWindow) || 10;
  const curveColor = S.colors[job.name] || "#7db1ff";
  const previous = recentTimes.length > 1 ? recentTimes[recentTimes.length - 2] : null;
  const lastSeconds = lastFinished ? Number(last[2]) : null;
  const lastDelta = lastSeconds != null && previous != null ? deltaChip(lastSeconds - previous, previous, "最近一场相对上一次完赛") : "";
  const generating = Boolean(state.generating);
  const replay = job.replay;
  const stale = Boolean(replay?.stale);
  const keyless = replayLacksKeys(replay);
  const replayNote = state.status || (replay
    ? stale
      ? `已有 ${raceTime(Number(replay.seconds))} 的回放，可直接观看；最好成绩已更新为 ${raceTime(best)}，需要时再重新生成。`
      : keyless ? "已有的回放是旧版本生成的，没有按键记录；点击后用同一个模型重新生成一次（十几秒），播放器里就能看到指法。"
      : "已生成过，直接使用历史缓存。"
    : job.canReplay ? "点击后只用这辆车的当前最好模型跑一场单车计时回放，没有对手、车车碰撞或尾流，完成后直接打开。"
      : "这个任务还没有可用最好模型或完赛成绩。");
  const raceRows = (job.recentRaces || []).slice(-Number(S.o?.recentWindow || 10)).map((race, index, all) => {
    const [at, outcome, seconds] = race, finished = outcome === "finished";
    const prior = index > 0 ? all[index - 1] : null;
    const diff = finished && prior?.[1] === "finished" ? deltaChip(Number(seconds) - Number(prior[2]), Number(prior[2]), "相对上一场") : "";
    return `<li><span class="analysisRaceIndex">${index + 1}</span><b class="${finished ? "" : "miss"}">${finished ? raceTime(Number(seconds)) : "未完赛"}</b><span>${Number.isFinite(Number(at)) ? `${Number(at).toFixed(2)} h` : "时间未记录"}</span>${diff || '<span class="dim">—</span>'}</li>`;
  }).reverse().join("");
  const reverse = /_rvs$/i.test(job.map);
  meta.textContent = `${job.mapName || job.map} · ${job.kartName || `车型 ${job.kart}`} · ${job.active ? "训练中" : job.statusText || "完成"}`;
  put("analysisBody", `
    <section class="analysisIdentity">
      <span class="runPick runMapPick" title="地图：${esc(job.mapName || job.map)}"><span class="runPickImage"><b class="runArtGlyph" aria-hidden="true">地</b><img src="/img/${encodeURIComponent(job.map)}" alt="" draggable="false">${reverse ? '<i class="reverseMark" aria-label="反向地图"></i>' : ""}</span><span class="runPickName">${esc(job.mapName || job.map)}</span></span>
      <div><h3>${esc(job.name)}</h3><p>${esc(job.mapName || job.map)} · ${esc(job.kartName || `车型 ${job.kart}`)} · ${esc(job.statusText || (job.active ? "训练中" : "完成"))}</p><p class="dim">训练 ${Number(job.hours || 0).toFixed(2)} 小时${Number(job.planned) ? ` / 计划 ${Number(job.planned).toFixed(2)} 小时` : ""} · 种子 ${job.seed == null ? "默认 1" : esc(job.seed)}</p>${job.error ? `<p class="dim" title="训练程序最后一行输出">退出原因：${esc(job.error)}</p>` : ""}</div>
    </section>
    <section class="analysisBlock"><div class="analysisBlockHead"><h3>最好成绩与最近成绩</h3><span class="dim">回放用当前最好模型单独跑一场</span></div>
      <div class="runRaceGrid analysisRaceGrid">
        ${raceResultCard("best", best, job.resources?.best, job.collisions?.best, job.bestRace?.[1] || null)}
        ${raceResultCard("last", lastSeconds, job.resources?.last, job.collisions?.last, last?.[1] || null, lastDelta, last?.[0])}
      </div>
    </section>
    <section class="analysisBlock"><div class="analysisBlockHead"><h3>成绩曲线</h3><span class="dim">训练全过程 · 越低越好</span></div>
      ${curveFinished.length ? `<div class="curveCard analysisCurveCard">
        <div class="curveHead"><div class="curveName"><i class="swatch" style="background:${curveColor}"></i><span title="${esc(job.name)}"><b>${esc(job.kartName || `车型 ${job.kart}`)}</b><small class="dim"> · #${job.kart}</small><br>${esc(job.name)}</span></div><div class="curveResult"><b class="curveScore" style="color:${curveColor}">${raceTime(curveBest)}</b><small class="curveGap record">${curveFinished.length} 场完赛</small></div></div>
        <div class="curveMeta">已练 ${Math.max(0, Math.round(curveHours * 60))} 分钟 · ${curveFinished.length} 场完赛${curveUnfinished ? ` · ${curveUnfinished} 次未完赛` : ""}</div>
        ${curveLegendHTML(`近 ${Math.min(curveWindow, Math.max(1, recentTimes.length))} 场`, curveColor)}
        <canvas id="analysisCurve" role="img" aria-label="${esc(job.name)} 训练全过程成绩曲线，最好 ${raceTime(curveBest)}"></canvas>
      </div>` : '<div class="curveEmpty">还没有完赛成绩；下方最近成绩会保留每次未完赛记录。</div>'}
      <div class="runTrendFoot">${recentTimes.length ? `<span>近 ${recentTimes.length} 场中位 <b>${raceTime(curveMedian)}</b></span><span>近 ${recentTimes.length} 场平均 <b>${raceTime(curveAverage)}</b></span><span>最近 <b>${raceTime(recentTimes[recentTimes.length - 1])}</b></span>` : "<span>还没有完赛成绩</span>"}</div>
    </section>
    <section class="analysisBlock"><div class="analysisBlockHead"><h3>最近成绩</h3><span class="dim">从新到旧</span></div>
      ${raceRows ? `<ol class="analysisRaces">${raceRows}</ol>` : '<p class="dim">这个任务还没有比赛记录。</p>'}
    </section>
    ${best == null ? partialReplayHTML(job, state, generating) : `<section class="analysisReplay">
      <div><h3>最好成绩回放</h3><p class="${state.statusTone === "bad" ? "warnText" : "dim"}" role="status">${esc(replayNote)}</p></div>
      <div class="analysisReplayActions">
        <button type="button" class="${replay ? "primary" : ""}" data-act="analysis-replay" data-job="${esc(job.name)}" ${generating || !job.canReplay && !replay ? "disabled" : ""}>${generating ? "正在生成比赛回放…" : keyless ? "补上按键并观看回放" : replay ? "观看已生成回放" : "生成并观看最好成绩回放"}</button>
        ${replay && stale ? `<button type="button" data-act="analysis-replay-refresh" data-job="${esc(job.name)}" ${generating ? "disabled" : ""}>按最新成绩重新生成</button>` : ""}
        ${!job.active && (job.model || job.last) ? `<button type="button" data-act="analysis-next" data-job="${esc(job.name)}" title="以这次训练的模型为起点再练一轮，可以让 AI 教练调整设置">下一轮训练…</button>` : ""}
      </div>
    </section>`}`);
  if (curveFinished.length) scheduleAnalysisCurve();
}

function scheduleAnalysisCurve() {
  const draw = () => {
    if (!S.analysis?.data || !$("#analysisDialog").open) return;
    const job = S.analysis.data, canvas = $("#analysisCurve");
    if (!canvas) return;
    const races = job.races?.length ? job.races : job.recentRaces || [];
    drawJobCurve(canvas, { ...job, races }, null, 1, true);
  };
  if (typeof requestAnimationFrame === "function") requestAnimationFrame(draw);
  else setTimeout(draw, 0);
}

function scheduleTaskCurves(rootId, jobs) {
  const draw = () => {
    const root = document.getElementById(rootId);
    if (!root?.querySelectorAll) return;
    const byName = new Map(jobs.map(job => [job.name, job]));
    for (const canvas of root.querySelectorAll("canvas[data-task-curve]")) {
      const job = byName.get(canvas.dataset.taskCurve);
      if (!job) continue;
      drawJobCurve(canvas, job, null, 1, true, 130);
    }
  };
  if (typeof requestAnimationFrame === "function") requestAnimationFrame(draw);
  else setTimeout(draw, 0);
}

// "进化赛": the newest record-breaking races of a training chain in one race. One race holds at most eight karts,
// like the game, so the choice is the newest one alone or the newest eight together.
const EVOLUTION_LIMIT = 8;
const evolutionTime = seconds => Number.isFinite(seconds) ? sec(seconds) + " 秒" : "成绩未知";
function renderEvolutionDialog() {
  const view = S.evolution;
  if (!view) return;
  const recent = view.recent || [], total = view.total ?? view.fallbackTotal ?? 0;
  const many = Math.min(EVOLUTION_LIMIT, total);
  put("evolutionMeta", esc(view.error ? view.error
    : view.loading ? `${view.job} · 正在读取录像…`
    : `${view.job} · 这条训练链共有 ${total} 场破纪录的录像`));
  const newest = recent[0], oldest = recent[many - 1];
  const one = `<button type="button" class="nextChoice" data-act="evolution-watch" data-count="1" ${total < 1 || view.busy ? "disabled" : ""}>
    <b>最近 1 场</b><small>${newest ? `只看最新的一场：${esc(evolutionTime(newest.seconds))}` : "只看最新的一场"}</small></button>`;
  const several = `<button type="button" class="nextChoice" data-act="evolution-watch" data-count="${many}" ${many < 2 || view.busy ? "disabled" : ""}>
    <b>最近 ${many < 2 ? EVOLUTION_LIMIT : many} 场同时看</b><small>${many < 2 ? "还只有 1 场录像，再刷新几次成绩后可用"
      : newest && oldest ? `同场出发：${esc(evolutionTime(oldest.seconds))} → ${esc(evolutionTime(newest.seconds))}`
      : "最新的几场同场出发，看它一次比一次快"}</small></button>`;
  put("evolutionChoices", one + several);
  $("#evolutionNote").textContent = view.busy ? "正在合成比赛，稍等几秒…"
    : total > EVOLUTION_LIMIT ? `每次刷新最好成绩都会留下一份录像。一场比赛最多放 ${EVOLUTION_LIMIT} 辆车，和游戏里一样，所以只取最新的 ${EVOLUTION_LIMIT} 场；同场的每辆车都按完整画面效果显示。`
    : `每次刷新最好成绩都会留下一份录像。一场比赛最多放 ${EVOLUTION_LIMIT} 辆车，和游戏里一样；同场的每辆车都按完整画面效果显示。`;
}
async function openEvolution(jobName) {
  if (!jobName) return;
  const row = (S.d?.jobs || []).find(job => job.name === jobName);
  S.evolution = { job: jobName, loading: true, fallbackTotal: Number(row?.evolution) || 0 };
  renderEvolutionDialog();
  const dialog = $("#evolutionDialog");
  if (!dialog.open) dialog.showModal();
  try {
    const response = await fetch("/api/evolution?" + new URLSearchParams({ job: jobName }));
    const result = await response.json().catch(() => ({}));
    if (!response.ok || !result.ok) throw new Error(result.error || `读取失败（${response.status}）`);
    if (S.evolution?.job === jobName) S.evolution = { job: jobName, total: result.total, recent: result.recent };
  } catch (error) {
    // The count on the button is enough to offer both choices; only the times are missing.
    if (S.evolution?.job === jobName) S.evolution = { job: jobName, total: S.evolution.fallbackTotal, recent: [] };
  }
  renderEvolutionDialog();
}
function closeEvolution() {
  S.evolution = null;
  if ($("#evolutionDialog").open) $("#evolutionDialog").close();
}
async function mergeEvolution(jobName, count = EVOLUTION_LIMIT) {
  if (!jobName) return;
  count = Math.max(1, Math.min(EVOLUTION_LIMIT, Number(count) || EVOLUTION_LIMIT));
  if (S.evolution) { S.evolution.busy = true; renderEvolutionDialog(); }
  note(true, count === 1 ? `正在准备 ${jobName} 最近 1 场的回放…` : `正在合成 ${jobName} 最近 ${count} 场的同场比赛…`);
  try {
    const response = await fetch("/api/evolution-merge", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ job: jobName, count }),
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || !result.ok) throw new Error(result.error || `合成失败（${response.status}）`);
    closeEvolution();
    await loadReplays(true);
    const item = S.replays.find(row => row.id === result.replay?.id && !row.error);
    if (item) openReplay(item.id);
    const shown = Number(result.summary?.output?.players || result.replay?.participants) || count;
    note(true, shown === 1 ? `已打开 ${jobName} 最近 1 场的回放。` : `已合成 ${jobName} 最近 ${shown} 场：${shown} 辆车同场出发。`);
  } catch (error) {
    if (S.evolution) { S.evolution.busy = false; renderEvolutionDialog(); }
    note(false, "训练记录没有合成成功：" + (error.message || String(error)));
  }
}

async function openAnalysis(jobName) {
  const dialog = $("#analysisDialog");
  const request = ++S.analysisRequest;
  S.analysisJob = jobName;
  S.analysis = { job: jobName, data: null, error: "" };
  renderAnalysisDialog();
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
  try {
    const data = await get(`/api/job?name=${encodeURIComponent(jobName)}`);
    if (request !== S.analysisRequest || !dialog.open) return;
    S.analysis = { job: jobName, data, error: "" };
    renderAnalysisDialog();
  } catch (error) {
    if (request !== S.analysisRequest || !dialog.open) return;
    S.analysis = { job: jobName, data: null, error: error.message || String(error) };
    renderAnalysisDialog();
  }
}

function closeAnalysis() {
  const dialog = $("#analysisDialog");
  if (!dialog?.open) return;
  S.analysisRequest++;
  S.analysis = null;
  S.analysisJob = null;
  dialog.close();
}

async function showAnalysisReplay(replay) {
  if (!replay?.id) {
    note(false, "回放已经生成，但没有拿到可播放的文件。请稍后重新打开成绩分析。");
    return;
  }
  closeAnalysis();
  await loadReplays(true);
  const item = S.replays.find(row => row.id === replay.id && !row.error);
  if (item) openReplay(item.id);
  else note(false, "比赛回放已生成，但回放列表暂时没有读到它。请点“全部回放”刷新后再试。");
}

async function watchAnalysisReplay(state, taskId) {
  const started = Date.now();
  let failures = 0;
  while (S.analysis === state && state.taskId === taskId) {
    if (Date.now() - started > 15 * 60 * 1000) throw new Error("回放生成超过 15 分钟，请稍后重试。");
    await new Promise(resolve => setTimeout(resolve, 1200));
    if (S.analysis !== state || state.taskId !== taskId) return;
    let task;
    try {
      task = await get(`/api/task?id=${encodeURIComponent(taskId)}`);
      failures = 0;
    } catch (error) {
      if (++failures < 5) continue;
      throw new Error("暂时读不到回放生成进度，请稍后重试。");
    }
    if (task.state === "running") {
      state.status = task.text || task.title || "正在生成单车计时回放…";
      renderAnalysisDialog();
      continue;
    }
    if (task.state === "done" && task.replay) {
      await showAnalysisReplay(task.replay);
      return;
    }
    throw new Error(task.text || "比赛回放没有生成成功。");
  }
}

// A current replay made before keys were recorded: the panel rebuilds it once instead of reopening it.
function replayLacksKeys(replay) {
  return Boolean(replay) && !replay.stale && replay.keys === false;
}

async function startAnalysisReplay(force = false) {
  const state = S.analysis;
  if (!state?.data || state.generating) return;
  if (state.data.replay && !force && !replayLacksKeys(state.data.replay)) {
    await showAnalysisReplay(state.data.replay);
    return;
  }
  state.generating = true;
  state.status = "正在提交回放生成任务…";
  state.statusTone = "";
  renderAnalysisDialog();
  try {
    const result = await postJsonResult("/api/do", { action: "job-replay", job: state.job, force });
    if (S.analysis !== state) return;
    if (!result.ok) throw new Error(result.text || result.error || "回放生成没有开始。");
    if (result.replay) {
      await showAnalysisReplay(result.replay);
      return;
    }
    if (!result.task) throw new Error("回放生成没有返回任务编号。");
    state.taskId = result.task;
    state.status = result.text || "已开始生成单车计时回放…";
    renderAnalysisDialog();
    await watchAnalysisReplay(state, result.task);
  } catch (error) {
    if (S.analysis !== state) return;
    state.generating = false;
    state.taskId = null;
    state.status = error.message || String(error);
    state.statusTone = "bad";
    renderAnalysisDialog();
  }
}

async function startPartialReplay(source, force = false) {
  const state = S.analysis;
  if (!state?.data || state.generating || !["last", "farthest"].includes(source)) return;
  const existing = source === "last" ? state.data.lastReplay : state.data.farthestReplay;
  if (existing && !force && !replayLacksKeys(existing)) {
    await showAnalysisReplay(existing);
    return;
  }
  state.generating = true;
  state.status = source === "last" ? "正在提交最后一次回放生成任务…" : "正在提交最远一次回放生成任务…";
  state.statusTone = "";
  renderAnalysisDialog();
  try {
    const result = await postJsonResult("/api/do", { action: "job-replay", job: state.job, source, force });
    if (S.analysis !== state) return;
    if (!result.ok) throw new Error(result.text || result.error || "回放生成没有开始。");
    if (result.replay) {
      await showAnalysisReplay(result.replay);
      return;
    }
    if (!result.task) throw new Error("回放生成没有返回任务编号。");
    state.taskId = result.task;
    state.status = result.text || "已开始生成未完赛回放…";
    renderAnalysisDialog();
    await watchAnalysisReplay(state, result.task);
  } catch (error) {
    if (S.analysis !== state) return;
    state.generating = false;
    state.taskId = null;
    state.status = error.message || String(error);
    state.statusTone = "bad";
    renderAnalysisDialog();
  }
}

function collisionLabel(count) {
  const known = Number.isInteger(count) && count >= 0;
  return `<small class="collisionCount${known && count === 0 ? " clean" : ""}" title="${known ? "连续碰墙的决策合并为一次；至少一个决策未碰墙后再碰，计新的一次。默认每个决策 32 毫秒。" : "这场计时赛的旧日志没有记录碰撞次数，不代表零碰撞。"}">${known ? `碰撞 ${count} 次` : "碰撞未记录"}</small>`;
}

function lineageValue(value, key) {
  if (value == null) return "未指定";
  if (typeof value === "boolean") return value ? "开启" : "关闭";
  if (["start_section", "local_section_start", "local_section_end"].includes(key) && value === -1) return key === "start_section" ? "随机起步" : "未指定";
  if (["torch_threads", "inference_threads"].includes(key) && value === 0) return "自动（0）";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

function lineageHTML(data) {
  const end = data.end, endText = end.kind === "scratch" ? "起点：从零开始。" : end.kind === "cycle"
    ? `记录中的来源出现循环，已停止追溯：${end.model}` : `追溯到历史模型文件：${end.model}。没有可关联的任务记录，更早的来源与参数未记录。`;
  return `<p class="lineageIntro">${esc(data.job)} · 共 ${data.nodes.length} 个可关联任务。下方比较每代与其父任务的参数；父任务的参数不会自动继承，只有模型权重作为起点。未留存的项显示“未记录”，不补用当前默认值。同名任务若多次续训，展示现存配置，无法还原未存档的早期配置。</p>
    <ol class="lineageList">${data.nodes.map((node, index) => {
      const changes = node.parameters.filter(p => p.changed), compared = node.parameters.some(p => p.known && p.parentKnown);
      const newlyRecorded = node.parameters.filter(p => p.known && !p.parentKnown);
      const source = node.configSource === "config" ? "训练机保存的运行配置" : "派发参数（部分记录）";
      const origin = node.parent ? `继承自 ${node.parent.name} · ${node.parent.which === "last" ? "最后的网络" : "最好模型"}` : node.init ? `起点模型文件：${node.init}` : "从零开始";
      const time = node.started || node.submitted;
      return `<li class="lineageNode${index === 0 ? " selected" : ""}"><div class="row between"><h3>${index === 0 ? "当前任务" : `上 ${index} 代`} · ${esc(node.name)}</h3><span class="state">${esc(node.status || "状态未记录")}</span></div>
        <p class="lineageMeta">${esc(node.machine || "电脑未记录")}${time ? ` · ${esc(new Date(time * 1000).toLocaleString("zh-CN", {hour12:false}))}` : ""}${node.best == null ? "" : ` · 此任务最好 ${raceTime(node.best)}`} · ${source}</p>
        <p class="lineageOrigin">${esc(origin)}</p>${node.warning ? `<p class="lineageMeta warnText">${esc(node.warning)}</p>` : ""}
        ${index + 1 < data.nodes.length ? `<div class="lineageChanges">与父任务相比${changes.length ? `改了 ${changes.length} 项：<ul>${changes.map(p => `<li>${esc(p.label)}：${esc(lineageValue(p.parentValue, p.key))} → ${esc(lineageValue(p.value, p.key))}</li>`).join("")}</ul>` : compared ? "：双方都有记录的参数相同。" : "：缺少共同的参数记录，无法比较。"}<span class="dim"> 仅比较双方都留存的项。</span>${newlyRecorded.length ? `<p class="lineageMeta">本代有记录、父代未记录：${newlyRecorded.map(p => `${esc(p.label)} ${esc(lineageValue(p.value, p.key))}`).join("；")}。无法确认这些项是否发生变化。</p>` : ""}</div>` : ""}
        <details${index === 0 ? " open" : ""}><summary>当时参数 · ${source}（已记录 ${node.parameters.filter(p => p.known).length} 项）</summary><dl class="lineageParams">${node.parameters.map(p => `<div class="${p.changed ? "changed" : !p.known ? "unknown" : ""}"><dt>${esc(p.label)}</dt><dd>${p.known ? esc(lineageValue(p.value, p.key)) : "未记录"}</dd></div>`).join("")}</dl>
          <details><summary>查看完整原始记录</summary><pre class="lineageRaw">${esc(JSON.stringify(node.config, null, 2))}</pre></details></details></li>`;
    }).join("")}</ol><p class="lineageEnd">${esc(endText)}</p>`;
}

async function openLineage(job) {
  const dialog = $("#lineageDialog"), request = S.lineage = {job};
  for (const menu of document.querySelectorAll(".jobMore[open]")) menu.open = false;
  put("lineageBody", `<p class="dim">正在读取 ${esc(job)} 的继承关系与当时参数…</p>`);
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
  try {
    const data = await get(`/api/lineage?job=${encodeURIComponent(job)}`);
    if (S.lineage !== request || !dialog.open) return;
    put("lineageBody", lineageHTML(data));
  } catch (error) {
    if (S.lineage !== request || !dialog.open) return;
    put("lineageBody", `<p class="warnText">继承记录没有读出来，请关闭后重试。若刚更新过页面，请重新打开训练面板程序。</p>`);
  }
}

// 接着练: keep every setting of a finished job and only ask how long this run should last.
function hoursText(value) {
  const hours = Math.max(0.05, Math.min(24, Number(value) || 0.05));
  const minutes = Math.round(hours * 60), whole = Math.floor(minutes / 60), rest = minutes % 60;
  const label = Number.isInteger(hours) ? `${hours} 小时` : `${Number(hours.toFixed(2))} 小时`;
  return rest ? `${label}（${whole ? `${whole} 小时 ` : ""}${rest} 分钟）` : label;
}

const knownJob = name => (S.o?.jobs || []).find(row => row.name === name) || allDetailJobs().find(row => row.name === name);
// The dialog itself (下一轮训练: which model, whose settings, how long) lives in panel-coach.js.

function finishModeLabel(mode) {
  if (mode?.source === "planned") return mode.enabled ? "计划启用终点信息 · 待确认" : "计划使用旧观测 · 待确认";
  return mode?.enabled === true ? "终点信息已启用" : mode?.enabled === false ? "旧观测 · 无终点信息" : "终点信息未记录";
}

function resourceSummary(row) {
  const known = Number.isInteger(row?.end_nitro) && row.end_nitro >= 0;
  const label = row?.outcome === "finished" ? "过线库存" : "结束库存";
  return `<small class="finishInfo">${known ? `${label} ${row.end_nitro} 个` : "库存未记录"}${Number.isFinite(row?.end_gauge) ? ` · 气槽 ${(row.end_gauge * 100).toFixed(1)}%` : ""}</small>`
    + (row?.outcome === "finished" && Number.isFinite(row.final_500_s) ? `<small class="finishInfo">末 500 米约 ${row.final_500_s.toFixed(3)} 秒</small>` : "");
}

function resourceDetails(resources) {
  const metre = value => Number.isFinite(value) ? `距终点约 ${value.toFixed(1)} 米` : "未记录或未发生";
  return `<div class="finishDetails"><b>用气评估</b>${[["最好一场", resources?.best], ["最近一场", resources?.last]].map(([label, row]) =>
    `<p>${label}${row && row.outcome !== "finished" ? "（未完赛）" : ""}${resourceSummary(row)}<small class="finishInfo">最后集气：${metre(row?.last_charge_remaining_m)}<br>最后用气：${metre(row?.last_use_remaining_m)}</small></p>`).join("")}
    <small class="finishInfo">距离是赛道路段估计，事件精度为一个动作周期；未记录不代表零。零库存仅用于诊断，仍以整场用时判断进步。</small></div>`;
}

function renderJobs() {
  const jobs = visibleJobs();
  // Derive colors from the full set, so filtering and refreshed scores never change a job's color.
  S.colors = Object.fromEntries([...allDetailJobs()].sort((a, b) => a.name.localeCompare(b.name)).map((job, index) => [job.name, COLORS[index % COLORS.length]]));
  const openMenu = $("#jobs details[open]")?.dataset.jobMore;
  const openHistoryCurves = new Set([...document.querySelectorAll("#jobs [data-history-curve][open]")].map(details => details.dataset.historyCurve));
  put("jobs", `<div class="jobsToolbar"><div class="viewFilters">${filterButtons()}<span>${jobs.length} 个任务 · ${jobs.filter(j => !S.hidden.has(j.name) && j.best != null).length} 条成绩曲线${S.jobFilter === "history" ? " · 按开始时间从新到旧" : ""}</span></div>
    <div class="row"><button class="chip" data-hide-all="0">显示曲线</button><button class="chip" data-hide-all="1">隐藏曲线</button></div></div>` + (jobs.length ? `
    <div class="tableWrap"><table class="jobTable"><thead><tr><th>车型</th><th>任务 / 电脑</th><th>起点 / 训练参数</th><th>状态</th><th>已练 / 计划</th><th>最好成绩</th><th title="最近 ${S.d.recent} 场已完赛成绩的中位数">近 ${S.d.recent} 场中位数</th><th>最近一场</th><th style="text-align:right">操作</th></tr></thead><tbody>${jobs.map(job => {
    const last = job.races[job.races.length - 1], hasBest = job.model && job.best != null, recent = job.recent;
    const from = job.imported ? `导入模型：${job.imported.filename}` : job.start ? `从 ${job.start[0]} ${job.start[1] === "last" ? "最后的网络" : "最好那场"}起步` : job.init ? `从 ${job.init} 起步` : "从零开始";
    const tags = [from, ...(job.extras || []), finishModeLabel(job.finishMode)];
    const color = S.colors[job.name];
    const swatch = job.best != null ? `<button class="swatch ${S.hidden.has(job.name) ? "off" : ""}" style="background:${color}" data-hide="${esc(job.name)}" aria-label="${S.hidden.has(job.name) ? "显示" : "隐藏"} ${esc(job.name)} 的曲线" aria-pressed="${!S.hidden.has(job.name)}" title="显示 / 隐藏成绩曲线"></button>` : `<i class="swatch" style="background:#39424e"></i>`;
    const exporting = S.o.tasks.some(task => task.state === "running" && ["replay", "probe"].includes(task.key[0]) && task.key[1] === S.d.track && task.key[2] === job.kart);
    const more = S.d.outdated ? "" : `<details class="jobMore" data-job-more="${esc(job.name)}"><summary aria-label="${esc(job.name)} 的更多操作">更多 ⋯</summary><div class="jobMenu">
      ${!job.active && (job.model || job.last) ? `<button class="small" data-act="continue-open" data-job="${esc(job.name)}" title="选这次的最好成绩或最后的状态当起点，沿用设置或让 AI 教练调整，再练一轮">下一轮训练…</button>` : ""}
      <button class="small" data-act="lineage" data-job="${esc(job.name)}">查看继承链与参数</button>
      <button class="small" data-act="custom-like" data-job="${esc(job.name)}">照抄训练设置</button>
      ${(job.model || job.last) && S.d.knobs.some(knob => knob.name === "--ksv-start") ? `<button class="small" data-act="custom-ksv" data-job="${esc(job.name)}" title="从这个任务的模型接着练，并让 AI 跟一份 KSV 录像学走线">跟 KSV 学走线…</button>` : ""}
      ${hasBest ? `<button class="small" data-act="replay-job" data-job="${esc(job.name)}" data-kart="${job.kart}" data-which="best" ${exporting ? "disabled" : ""}>回放 · 最好模型</button>` : ""}
      ${job.last ? `<button class="small" data-act="replay-job" data-job="${esc(job.name)}" data-kart="${job.kart}" data-which="last" ${exporting ? "disabled" : ""}>回放 · 最后模型</button>` : ""}
      ${resourceDetails(job.resources)}<div class="tags">${tags.map(esc).join("<br>")}${paceOf(job)}</div></div></details>`;
    const historyCurve = !job.active && job.best != null ? `<tr class="jobCurveDetails"><td colspan="9"><details data-history-curve="${esc(job.name)}" ${openHistoryCurves.has(job.name) ? "open" : ""}><summary>查看这项任务的成绩曲线</summary><div class="jobCurveInline"><div class="curveCard"><div class="curveHead"><div class="curveName"><i class="swatch" style="background:${color}"></i><span title="${esc(job.name)}"><b>${esc(jobKartName(job))}</b><small class="dim"> · #${job.kart}</small><br>${esc(job.name)}</span></div><div class="curveResult"><b class="curveScore" style="color:${color}">${raceTime(job.best)}</b></div></div><div class="curveMeta">展开后绘制这项历史任务的成绩曲线</div><canvas data-curve-job="${esc(job.name)}" role="img" aria-label="${esc(job.name)} 训练成绩曲线，最好 ${raceTime(job.best)}"></canvas></div></div></details></td></tr>` : "";
    return `<tr><td><b>${esc(jobKartName(job))}</b><small class="dim">#${job.kart}</small></td><td class="jobIdentity"><div>${swatch}<span>${esc(job.name)}</span></div><small>${esc(job.machine || "未分配")} · 第 ${job.stage} 步</small>${!job.active ? `<small>开始 ${startedLabel(job)}</small>` : ""}</td>
      <td class="jobParameters"><span class="jobOrigin">${esc(from)}</span><div class="jobParameterTags"><span class="seedBadge" title="${job.seed == null ? "任务参数没有记录 --seed，训练程序使用默认值 1" : "训练随机种子"}">${job.seed == null ? "默认 1" : `种子 ${job.seed}`}</span>${job.extras?.length ? job.extras.map(extra => `<span class="paramChip">${esc(extra)}</span>`).join("") : `<span class="paramDefault">标准参数</span>`}<span class="paramChip" title="以训练配置或启动日志为准；旧任务续训保留原观测，新建任务默认启用终点信息。">${esc(finishModeLabel(job.finishMode))}</span></div></td>
      <td><span class="state ${jobStatusTone(job.status)}"${job.error ? ` title="${esc(job.error)}"` : ""}>${esc(job.statusText)}</span>${job.active && job.pace ? `<span class="pace" title="完整模拟进度在“更多”里">${job.pace.speedup}× 模拟速度</span>` : ""}</td>
      <td class="num">${job.hours.toFixed(2)} <span class="dim">/ ${job.planned} h</span><span class="bar" role="img" aria-label="训练计划完成 ${Math.round(Math.min(job.hours / (job.planned || 1) * 100, 100))}%"><i style="width:${Math.max(0, Math.min(job.hours / (job.planned || 1) * 100, 100))}%"></i></span>${job.firstFinish != null ? `<small class="dim" title="第一场跑完整场的计时赛出现在训练的第几小时（计时赛每隔若干轮才有一场，所以是第一次检查通过的时刻）。跨赛道起步的任务和从零开始的任务比这个数。">首次完赛 ${Number(job.firstFinish).toFixed(2)} h</small>` : ""}</td>
      <td class="num jobScore" title="${job.best == null ? "没有成绩" : sec(job.best) + " 秒"}">${raceTime(job.best)}${job.best == null ? "" : collisionLabel(job.collisions?.best) + resourceSummary(job.resources?.best)}${job.oldRules ? "<small>旧规则</small>" : ""}</td>
      <td class="num">${raceTime(recent.median)}${recent.finished < recent.races ? `<small>${recent.races} 场完赛 ${recent.finished}</small>` : ""}${job.resources?.recent?.recorded ? `<small class="finishInfo" title="只统计近 ${S.d.recent} 场评估中有库存记录的完赛场次；缺失记录不计为零。">零库存 ${job.resources.recent.zero} / ${job.resources.recent.recorded} 场</small>` : ""}</td>
      <td class="num">${!last ? "—" : (last[1] === "finished" ? raceTime(last[2]) : `<span class="dim">未完赛</span>`) + collisionLabel(job.collisions?.last) + resourceSummary(job.resources?.last)}</td>
      <td><div class="jobActions">${!S.d.outdated && job.model ? `<button class="small" data-act="export-model" data-job="${esc(job.name)}" data-which="best" title="下载这个任务的最好模型 PT">导出最好 PT</button>` : ""}${!S.d.outdated && job.last ? `<button class="small" data-act="export-model" data-job="${esc(job.name)}" data-which="last" title="下载这个任务的最后模型 PT">导出最后 PT</button>` : ""}${!S.d.outdated && job.model ? `<button class="small" data-act="export-keys" data-job="${esc(job.name)}" title="用最好模型在本机跑一场（几秒），下载逐拍按键和车辆状态的指法 JSON">导出指法</button>` : ""}${more}${job.active ? `<button class="small danger" data-act="stop" data-job="${esc(job.name)}" data-kart="${job.kart}">停止</button>` : ""}</div></td></tr>${historyCurve}`;
  }).join("")}</tbody></table></div>${jobs.some(job => job.oldRules) ? `<p class="dim" style="margin-top:10px;font-size:12px">“旧规则”成绩来自旧训练规则，请与新规则成绩分开比较。</p>` : ""}`
    : `<div class="jobsEmpty">${allDetailJobs().length ? S.jobFilter === "running" ? "当前赛道没有正在训练的任务，切换“全部”或“历史”查看已有成绩。" : "当前筛选下没有任务。" : "这张图还没有训练任务。"}</div>`));
  if (openMenu) for (const menu of document.querySelectorAll("#jobs details")) if (menu.dataset.jobMore === openMenu) { menu.open = true; positionJobMenu(menu); }
}

function positionJobMenu(details) {
  const menu = $(".jobMenu", details), rect = $("summary", details).getBoundingClientRect();
  menu.style.left = Math.max(12, Math.min(rect.right - 220, window.innerWidth - 232)) + "px";
  const height = menu.getBoundingClientRect().height;
  const below = rect.bottom + 6;
  menu.style.top = Math.max(12, below + height <= window.innerHeight - 12 ? below : rect.top - height - 6) + "px";
}

function renderCompareHead() {
  const d = S.d;
  const replays = d.replays.filter(replayAtFrequency);
  if (!replays.some(replay => replay.file === S.replay)) S.replay = replays.length ? replays[0].file : null;
  const exporting = S.o.tasks.some(task => task.state === "running" && ["replay", "probe"].includes(task.key[0]) && task.key[1] === d.track && task.key[2] === S.kart);
  const probing = S.o.tasks.some(task => task.state === "running" && task.key[0] === "probe" && task.key[1] === d.track && task.key[2] === S.kart);
  const probe = d.probe || { eligible: false, replays: [] };
  const laps = S.ai && S.ai.laps.length ? S.ai.laps.length + 1 : 0;
  if (S.lap > laps) S.lap = 0;
  put("compareHead", `<div class="row between"><div><h2>跑法对比</h2><p class="dim">从正上方看赛道。鼠标移到图上，看同一时刻 AI 和你各自在哪、车速多少。</p></div>
    <div class="row">
      ${replays.length ? `<select id="replaySelect">${replays.map(replay => `<option value="${esc(replay.file)}" ${replay.file === S.replay ? "selected" : ""}>${replay.diagnostic ? "诊断回放" : "AI"} ${sec(replay.seconds)} 秒${replay.oldRules ? " · 旧配置" : ""}${replay.job ? " · " + esc(replay.job) : ""}</option>`).join("")}</select>` : ""}
      ${laps ? ["全程", ...Array.from({ length: laps }, (_, index) => `第 ${index + 1} 圈`)].map((label, index) => `<button class="chip ${S.lap === index ? "on" : ""}" data-lap="${index}">${label}</button>`).join("") : ""}
      <button class="chip" data-toggle="flip" title="如果图和游戏里的小地图左右反了，点这里">左右翻转</button>
      <button class="primary" data-act="replay" ${d.jobs.some(job => jobAtSelection(job) && job.model && job.best != null) && !exporting ? "" : "disabled"}>${exporting && !probing ? "正在导出（约一分钟）…" : "导出回放"}</button>
      <button data-act="probe" ${probe.eligible && !exporting ? "" : "disabled"}>${probing ? "正在生成诊断回放…" : "生成最远诊断回放"}</button>
      <button class="danger" data-act="probe-delete" ${probe.replays.length && !exporting ? "" : "disabled"}>删除诊断回放</button>
    </div></div>`);
}

function renderStats() {
  const ai = S.ai, own = S.own;
  if (!ai && !own) return put("stats", "");
  const drops = trace => trace.drops.length ? `${trace.drops.length} 处（${trace.drops.map(drop => drop.t.toFixed(1) + " 秒").join("、")}）` : "没有";
  const gaps = trace => trace.gaps.length ? `${trace.gaps.length} 段，最长 ${Math.max(...trace.gaps.map(gap => gap.seconds)).toFixed(1)} 秒` : "没有";
  const cell = (label, read) => `<div class="stat"><span>${label}</span><b>${ai ? "AI：" + read(ai) : "—"}</b>${own ? `<em>你：${read(own)}</em>` : ""}</div>`;
  put("stats", cell("全程有氮气的时间", trace => Math.round(trace.coverage * 100) + "%")
    + cell("起步后多久用上第一个氮气", trace => trace.firstNitro == null ? "没用过" : trace.firstNitro.toFixed(1) + " 秒")
    + cell("没有氮气的空档（超过 1 秒）", gaps) + cell("突然掉速（多半是撞墙）", drops));
}

// ---- drawing ----
function setup(canvas, height) {
  const ratio = window.devicePixelRatio || 1, width = canvas.clientWidth;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  canvas.style.height = height + "px";
  const ctx = canvas.getContext("2d");
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, width, height);
  ctx.font = "12px 'Segoe UI', 'Microsoft YaHei UI', sans-serif";
  return [ctx, width, height];
}

function empty(ctx, width, height, text) {
  ctx.fillStyle = "#8a97a8";
  ctx.textAlign = "center";
  ctx.fillText(text, width / 2, height / 2);
}

function niceStep(range, about) {
  const raw = range / about, power = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 2.5, 5, 10].map(m => m * power).find(step => step >= raw);
}

function drawProgress() {
  const holder = $("#progressCharts");
  if (!holder || !S.d) return;
  const runningJobs = visibleJobs().filter(job => job.active && job.best != null && !S.hidden.has(job.name));
  const own = S.d.game.own, fastest = bestOf(S.d);
  const cards = jobs => jobs.map((job, index) => {
    const delta = own == null ? "" : ` · ${job.best < own ? "领先你" : "落后你"} ${sec(Math.abs(job.best - own))} 秒`;
    const gap = Math.max(0, job.best - fastest);
    return `<div class="curveCard"><div class="curveHead"><div class="curveName"><i class="swatch" style="background:${S.colors[job.name]}"></i><span title="${esc(job.name)}"><b>${esc(jobKartName(job))}</b><small class="dim"> · #${job.kart}</small><br>${esc(job.name)}</span></div><div class="curveResult"><b class="curveScore" style="color:${S.colors[job.name]}">${raceTime(job.best)}</b><small class="curveGap ${gap < .0005 ? "record" : ""}" title="距本地图所有车型最快记录 ${raceTime(fastest)}（含全部历史任务和普通回放）">(+${gap.toFixed(3)}s)</small></div></div>
      <div class="curveMeta">已练 ${Math.round(job.hours * 60)} 分钟${delta}${job.oldRules ? " · 旧规则" : ""}</div>
      <canvas id="progress-running-${index}" data-curve-job="${esc(job.name)}" role="img" aria-label="${esc(job.name)} 训练成绩曲线，最好 ${raceTime(job.best)}"></canvas></div>`;
  });
  const runningMarkup = cards(runningJobs).join("");
  const anyCurves = visibleJobs().some(job => job.best != null);
  put("progressCharts", runningMarkup || `<div class="curveEmpty">${anyCurves ? "历史任务成绩曲线已收进任务列表，展开对应任务查看。" : "当前筛选下没有完赛成绩，首场完赛后将显示曲线。"}</div>`);
  if (runningJobs.length) runningJobs.forEach((job, index) => drawJobCurve($("#progress-running-" + index), job, own));
}

document.addEventListener("toggle", event => {
  const details = event.target;
  if (!details.matches("[data-history-curve]") || !details.open || !S.d) return;
  const job = allDetailJobs().find(item => item.name === details.dataset.historyCurve);
  const canvas = details.querySelector("canvas");
  if (job && canvas && !S.hidden.has(job.name)) drawJobCurve(canvas, job, S.d.game.own);
}, true);

function drawJobCurve(canvas, job, own, zoom = S.progressZoom, rolling = false, height = 150) {
  const [ctx, W, H] = setup(canvas, height);
  if (W < 100) return;
  const races = job.races.filter(race => race[1] === "finished" && Number.isFinite(race[2])).sort((a, b) => a[0] - b[0]);
  if (!races.length) return empty(ctx, W, H, "暂无单场成绩数据");
  const focus = races.slice(-40).map(r => r[2]).sort((a, b) => a - b);
  const q90 = focus[Math.floor((focus.length - 1) * .9)];
  const best = Math.min(job.best, ...races.map(r => r[2]));
  const rollingLines = rolling ? rollingSeries(races, Number(S.o?.recentWindow) || 10) : null;
  const rollingValues = rollingLines ? [...rollingLines.median, ...rollingLines.average].map(point => point[1]) : [];
  const padding = Math.max(.5, (q90 - best) * .16);
  // Separate scales keep a stalled or much slower task from flattening everyone else's improvements.
  const nearbyOwn = own != null && own <= q90 + Math.max(4, q90 - best) && own >= best - Math.max(4, q90 - best);
  const low = Math.min(best, ...rollingValues, nearbyOwn ? own : Infinity) - padding;
  const high = low + Math.max(2, (Math.max(q90, ...rollingValues,
                                             nearbyOwn ? own : -Infinity) + padding - low) / zoom);
  const hours = Math.max(job.hours, races[races.length - 1][0], .05);
  const L = 52, R = 12, T = 16, B = 26;
  const px = h => L + h / hours * (W - L - R), py = score => H - B - (score - low) / (high - low) * (H - T - B);
  const color = S.colors[job.name] || "#7db1ff";
  ctx.font = "10px 'Segoe UI', 'Microsoft YaHei UI', sans-serif";
  ctx.lineWidth = 1; ctx.textAlign = "right";
  const step = niceStep(high - low, 3);
  for (let score = Math.ceil(low / step) * step; score <= high; score += step) {
    ctx.strokeStyle = "#25303d"; ctx.beginPath(); ctx.moveTo(L, py(score)); ctx.lineTo(W - R, py(score)); ctx.stroke();
    ctx.fillStyle = "#8a97a8"; ctx.fillText(raceTime(score), L - 6, py(score) + 3);
  }
  ctx.fillStyle = "#718093"; ctx.textAlign = "left"; ctx.fillText("成绩 ↓", 0, 9);
  ctx.textAlign = "left"; ctx.fillText("0", L, H - 6);
  ctx.textAlign = "center"; ctx.fillText(`${Math.round(hours * 30)} 分`, px(hours / 2), H - 6);
  ctx.textAlign = "right"; ctx.fillText(`${Math.round(hours * 60)} 分钟`, px(hours), H - 6);
  ctx.save(); ctx.beginPath(); ctx.rect(L, T, W - L - R, H - T - B); ctx.clip();
  if (own != null && own >= low && own <= high) {
    ctx.strokeStyle = "#58b4ff"; ctx.setLineDash([4, 4]); ctx.beginPath(); ctx.moveTo(L, py(own)); ctx.lineTo(W - R, py(own)); ctx.stroke(); ctx.setLineDash([]);
  }
  ctx.setLineDash([]); ctx.lineWidth = 1;
  const cells = new Set();
  ctx.fillStyle = color; ctx.globalAlpha = .3;
  for (const race of races) {
    if (race[2] < low || race[2] > high) continue;
    const cell = `${Math.round(px(race[0]) / 4)},${Math.round(py(race[2]) / 4)}`;
    if (cells.has(cell)) continue;
    cells.add(cell); ctx.beginPath(); ctx.arc(px(race[0]), py(race[2]), 1.7, 0, Math.PI * 2); ctx.fill();
  }
  ctx.globalAlpha = 1;
  const drawRolling = (series, stroke, dash) => {
    if (!series.length) return;
    ctx.strokeStyle = stroke; ctx.lineWidth = 1.4; ctx.setLineDash(dash);
    ctx.beginPath();
    series.forEach((point, index) => index ? ctx.lineTo(px(point[0]), py(point[1])) : ctx.moveTo(px(point[0]), py(point[1])));
    ctx.stroke();
    if (series.length === 1) { ctx.fillStyle = stroke; ctx.beginPath(); ctx.arc(px(series[0][0]), py(series[0][1]), 2.2, 0, Math.PI * 2); ctx.fill(); }
    ctx.setLineDash([]);
  };
  if (rollingLines) {
    drawRolling(rollingLines.median, "#9db0c7", [5, 4]);
    drawRolling(rollingLines.average, "#d6a85d", [2, 3]);
  }
  ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.beginPath();
  let record = Infinity;
  races.forEach((race, index) => {
    if (index) ctx.lineTo(px(race[0]), py(record));
    record = Math.min(record, race[2]);
    index ? ctx.lineTo(px(race[0]), py(record)) : ctx.moveTo(px(race[0]), py(record));
  });
  ctx.lineTo(px(hours), py(record)); ctx.stroke();
  ctx.beginPath(); ctx.arc(px(hours) - 2, py(record), 3, 0, Math.PI * 2); ctx.fill();
  ctx.restore();
  if (own != null && own >= low && own <= high) { ctx.fillStyle = "#58b4ff"; ctx.textAlign = "right"; ctx.fillText("你的记录", W - R, Math.max(T + 9, py(own) - 5)); }
  canvas._curve = { races, px, py, low, high };
  if (S.progressHover?.job === job.name) {
    const race = S.progressHover.race, x = px(race[0]), y = py(race[2]);
    const text = `${Math.round(race[0] * 60)} 分钟 · ${raceTime(race[2])}`;
    ctx.strokeStyle = "#8795a8"; ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.moveTo(x, T); ctx.lineTo(x, H - B); ctx.stroke(); ctx.setLineDash([]);
    if (y >= T && y <= H - B) { ctx.fillStyle = color; ctx.beginPath(); ctx.arc(x, y, 4, 0, Math.PI * 2); ctx.fill(); }
    const width = ctx.measureText(text).width + 16, left = Math.max(L, Math.min(x - width / 2, W - R - width));
    ctx.fillStyle = "#26384c"; ctx.fillRect(left, 0, width, 18); ctx.fillStyle = "#eef5ff"; ctx.textAlign = "left"; ctx.fillText(text, left + 8, 12);
  }
}

function progressHover(event) {
  const canvas = event.target.closest("canvas");
  if (!canvas?._curve) { if (S.progressHover) { S.progressHover = null; drawProgress(); } return; }
  const x = event.clientX - canvas.getBoundingClientRect().left, data = canvas._curve;
  const race = data.races.reduce((nearest, race) => Math.abs(data.px(race[0]) - x) < Math.abs(data.px(nearest[0]) - x) ? race : nearest);
  S.progressHover = { job: canvas.dataset.curveJob, race };
  drawProgress();
}

function lapRange(trace) {
  if (!S.lap || !trace.laps.length) return [-Infinity, Infinity];
  const bounds = [-Infinity, ...trace.laps, Infinity];
  return [bounds[S.lap - 1], bounds[S.lap]];
}

function indexAt(trace, t) {
  let low = 0, high = trace.t.length - 1;
  while (low < high) { const middle = (low + high) >> 1; trace.t[middle] < t ? low = middle + 1 : high = middle; }
  return low;
}

function drawMap() {
  const [ctx, W, H] = setup($("#mapView"), 460), ai = S.ai, own = S.own, traces = [ai, own].filter(Boolean);
  S.project = null;
  if (!traces.length) return empty(ctx, W, H, S.d.replays.some(replayAtFrequency) || S.d.game.own != null ? "正在读取录像…" : "导出回放后，这里会画出 AI 的跑法");
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const trace of traces) for (let i = 0; i < trace.x.length; i++) {
    minX = Math.min(minX, trace.x[i]); maxX = Math.max(maxX, trace.x[i]); minY = Math.min(minY, trace.y[i]); maxY = Math.max(maxY, trace.y[i]);
  }
  const pad = 28, scale = Math.min((W - 2 * pad) / (maxX - minX || 1), (H - 2 * pad) / (maxY - minY || 1));
  const left = (W - (maxX - minX) * scale) / 2, bottom = (H - (maxY - minY) * scale) / 2;
  const px = x => left + (S.flip ? maxX - x : x - minX) * scale, py = y => H - bottom - (y - minY) * scale;
  S.project = { px, py };
  ctx.lineJoin = ctx.lineCap = "round";
  if (own) {
    const [from, to] = lapRange(own);
    ctx.strokeStyle = "#58b4ff"; ctx.lineWidth = 1.6; ctx.globalAlpha = .9; ctx.beginPath();
    let pen = false;
    for (let i = 0; i < own.t.length; i++) {
      if (own.t[i] < from || own.t[i] > to) { pen = false; continue; }
      pen ? ctx.lineTo(px(own.x[i]), py(own.y[i])) : ctx.moveTo(px(own.x[i]), py(own.y[i]));
      pen = true;
    }
    ctx.stroke(); ctx.globalAlpha = 1;
  }
  const labels = [];
  for (const trace of traces) {
    const [from, to] = lapRange(trace);
    if (trace === ai) {
      for (let i = 1; i < ai.t.length; i++) {
        if (ai.t[i] < from || ai.t[i - 1] > to) continue;
        ctx.strokeStyle = KIND_LINE[ai.kind[i]]; ctx.lineWidth = ai.kind[i] ? 3 : 2;
        ctx.beginPath(); ctx.moveTo(px(ai.x[i - 1]), py(ai.y[i - 1])); ctx.lineTo(px(ai.x[i]), py(ai.y[i])); ctx.stroke();
      }
    }
    for (const drop of trace.drops) {
      if (drop.t < from || drop.t > to) continue;
      ctx.strokeStyle = "#f85149"; ctx.lineWidth = 2; ctx.setLineDash(trace === ai ? [] : [4, 3]);
      ctx.beginPath(); ctx.arc(px(drop.x), py(drop.y), 11, 0, 7); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle = "#ff9c96"; ctx.textAlign = "left";
      const at = [px(drop.x) + 15, py(drop.y) + 4];
      while (labels.some(([x, y]) => Math.abs(x - at[0]) < 190 && Math.abs(y - at[1]) < 14)) at[1] += 15;
      labels.push(at);
      ctx.fillText(`${trace === ai ? "AI" : "你"} ${drop.t.toFixed(1)} 秒掉速 ${drop.from}→${drop.to}`, ...at);
    }
  }
  const first = traces[0], home = indexAt(first, 0);
  ctx.fillStyle = "#3fb950"; ctx.beginPath(); ctx.arc(px(first.x[home]), py(first.y[home]), 5, 0, 7); ctx.fill();
  ctx.textAlign = "left"; ctx.fillText("起点", px(first.x[home]) + 9, py(first.y[home]) - 7);
  if (S.cursor != null) for (const trace of traces) {
    if (S.cursor > trace.seconds) continue;
    const i = indexAt(trace, S.cursor);
    ctx.fillStyle = trace === ai ? "#ffffff" : "#58b4ff"; ctx.strokeStyle = "#0b0f14"; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(px(trace.x[i]), py(trace.y[i]), 6, 0, 7); ctx.fill(); ctx.stroke();
  }
}

function speedFrame(W) {
  const reference = S.ai || S.own, [from, to] = lapRange(reference);
  const start = Math.max(from, 0), end = Math.min(to, Math.max(...[S.ai, S.own].filter(Boolean).map(trace => trace.seconds)));
  const L = 50, R = 14;
  return { start, end, L, R, px: t => L + (t - start) / (end - start) * (W - L - R), time: x => start + (x - L) / (W - L - R) * (end - start) };
}

function drawSpeed() {
  const [ctx, W, H] = setup($("#speedView"), 220), traces = [S.ai, S.own].filter(Boolean);
  if (!traces.length) return;
  const { start, end, L, R, px } = speedFrame(W), T = 34, B = 26;
  const top = Math.ceil(Math.max(...traces.flatMap(trace => trace.v)) / 50) * 50 || 50, py = v => H - B - v / top * (H - T - B);
  ctx.strokeStyle = "#222c38"; ctx.fillStyle = "#8a97a8"; ctx.lineWidth = 1; ctx.textAlign = "right";
  for (let v = 0; v <= top; v += 50) { ctx.beginPath(); ctx.moveTo(L, py(v)); ctx.lineTo(W - R, py(v)); ctx.stroke(); ctx.fillText(v, L - 8, py(v) + 4); }
  ctx.save(); ctx.translate(12, T + (H - T - B) / 2); ctx.rotate(-Math.PI / 2); ctx.textAlign = "center"; ctx.fillText("车速 km/h", 0, 0); ctx.restore();
  ctx.textAlign = "center";
  const stepT = niceStep(end - start, 10);
  for (let t = Math.ceil(start / stepT) * stepT; t <= end; t += stepT) ctx.fillText(t + " 秒", px(t), H - 8);
  traces.forEach((trace, row) => {
    const y = 6 + row * 12;
    ctx.fillStyle = "#8a97a8"; ctx.textAlign = "right"; ctx.fillText(trace === S.ai ? "AI" : "你", L - 8, y + 8);
    for (let i = 1; i < trace.t.length; i++) {
      if (trace.t[i] < start || trace.t[i - 1] > end || trace.t[i - 1] < 0) continue;
      ctx.fillStyle = KIND_STRIP[trace.kind[i]];
      ctx.fillRect(px(trace.t[i - 1]), y, px(trace.t[i]) - px(trace.t[i - 1]) + .6, 8);
    }
  });
  ctx.save(); ctx.beginPath(); ctx.rect(L, 0, W - L - R, H); ctx.clip();
  for (const trace of [S.own, S.ai].filter(Boolean)) {
    ctx.strokeStyle = trace === S.ai ? "#e8eef5" : "#58b4ff"; ctx.lineWidth = trace === S.ai ? 1.8 : 1.4; ctx.beginPath();
    for (let i = 0; i < trace.t.length; i++) i ? ctx.lineTo(px(trace.t[i]), py(trace.v[i])) : ctx.moveTo(px(trace.t[i]), py(trace.v[i]));
    ctx.stroke();
    for (const drop of trace.drops) { ctx.fillStyle = "#f85149"; ctx.beginPath(); ctx.arc(px(drop.t), py(drop.to), 4, 0, 7); ctx.fill(); }
  }
  ctx.restore();
  if (S.cursor != null && S.cursor >= start && S.cursor <= end) {
    ctx.strokeStyle = "#8a97a8"; ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.moveTo(px(S.cursor), T - 4); ctx.lineTo(px(S.cursor), H - B); ctx.stroke(); ctx.setLineDash([]);
    const parts = [`${S.cursor.toFixed(1)} 秒`];
    for (const trace of traces) if (S.cursor <= trace.seconds) { const i = indexAt(trace, S.cursor); parts.push(`${trace === S.ai ? "AI" : "你"} ${trace.v[i]} km/h（${KIND[trace.kind[i]]}）`); }
    const text = parts.join("　"), width = ctx.measureText(text).width + 16, x = Math.min(Math.max(px(S.cursor) - width / 2, L), W - R - width);
    ctx.fillStyle = "#1f2a37"; ctx.fillRect(x, T + 2, width, 22); ctx.fillStyle = "#e8eef5"; ctx.textAlign = "left"; ctx.fillText(text, x + 8, T + 17);
  }
}

function drawCompare() { if ($("#mapView")) { drawMap(); drawSpeed(); } }

function hover(id, event) {
  const box = event.currentTarget.getBoundingClientRect(), x = event.clientX - box.left, y = event.clientY - box.top, reference = S.ai || S.own;
  if (!reference) return;
  if (id === "speedView") {
    const frame = speedFrame(box.width);
    S.cursor = Math.min(Math.max(frame.time(x), frame.start), frame.end);
  } else if (S.project) {
    const [from, to] = lapRange(reference);
    let nearest = null, distance = 30 * 30;
    for (let i = 0; i < reference.t.length; i++) {
      if (reference.t[i] < Math.max(from, 0) || reference.t[i] > to) continue;
      const dx = S.project.px(reference.x[i]) - x, dy = S.project.py(reference.y[i]) - y;
      if (dx * dx + dy * dy < distance) { distance = dx * dx + dy * dy; nearest = reference.t[i]; }
    }
    S.cursor = nearest;
  }
  cancelAnimationFrame(S.frame);
  S.frame = requestAnimationFrame(drawCompare);
}

// ---- data ----
async function loadTraces() {
  const d = S.d, key = JSON.stringify([d.track, S.kart, S.replay, d.game.file, d.game.own]);
  if (key === S.traceKey) return;
  S.traceKey = key;
  const request = ++S.traceRequest;
  S.ai = S.own = null;
  S.cursor = null;
  renderCompareHead(); renderStats(); drawCompare();
  const query = `track=${encodeURIComponent(d.track)}&kart=${S.kart}`;
  const [ai, own] = await Promise.all([
    S.replay ? get(`/api/trace?${query}&file=${encodeURIComponent(S.replay)}`).catch(() => null) : null,
    d.game.own != null ? get(`/api/trace?${query}&file=own`).catch(() => null) : null]);
  if (request !== S.traceRequest) return;
  S.ai = ai; S.own = own;
  renderCompareHead(); renderStats(); drawCompare();
}

function renderOverview() {
  renderChecks(); renderLiveControl(); renderKsvTools(); renderKsvFile();
  renderActiveJobs();
  renderGlobalTasks();
  if (isTaskSetupView()) {
    renderTaskPickers();
  }
  if (noviceAvailable()) renderNovice();  // plan progress needs the overview only, not the selected map's detail
  if (typeof renderCoachTool === "function") renderCoachTool();
}

let environmentRequest = 0;
async function refreshEnvironment() {
  const request = ++environmentRequest;
  try {
    const data = await get("/api/environment");
    if (request !== environmentRequest) return;
    S.environment = data;
    renderChecks();
    if (data.state === "checking") setTimeout(refreshEnvironment, 800);
  } catch (error) {
    if (request !== environmentRequest) return;
    S.environment = {state: "ready", items: [{name: "环境检查", status: "warn", detail: "暂时读不到检查结果，请稍后刷新。", fix: false}]};
    renderChecks();
  }
}

function renderAll() {
  renderOverview();
  if (!S.d || !isTaskSetupView()) return;
  renderTaskHint();
  renderTrain(); renderCustom(); renderKsvTools();
  syncTaskPrimary();
  if (noviceAvailable()) renderNovice();
}

function selectContext(track, kart) {
  if (track === S.track && kart === S.kart) return;
  S.selection++;
  S.track = track; S.kart = kart;
  localStorage.setItem("panel.track", track);
  localStorage.setItem("panel.kart", String(kart));
  S.d = null; S.progressZoom = 1; S.colors = {}; S.notes = []; S.borrow = null; S.fromFirst = false; S.replay = null; S.lap = 0; S.cursor = null; S.progressHover = null;
  S.traceKey = ""; S.traceRequest++; S.ai = S.own = null;
  S.custom = freshCustom(); S.hidden = new Set();  // another map or kart: its own jobs, and no setting carried over unseen
  if ($("#newTaskPage").contains(document.activeElement)) document.activeElement.blur();
  $("#train").classList.add("taskLoading");
  put("train", `<div class="taskLoading" role="status">正在读取 ${esc(S.o?.maps.find(m => m.track === track)?.name || track)} · ${esc(kartName())}…</div>`);
  put("custom", "");
  setView("new");
  refresh();
}

function maybeAlertWorkerUnavailable() {
  if (!S.o?.localOnly) {
    S.workerAlerted = false;
    return;
  }
  if (S.o?.serviceStartup?.state === "starting") {
    S.workerAlerted = false;
    return;
  }
  const online = panelMachines(S.o).some(machine => machine.approved && machine.online);
  if (online) {
    S.workerAlerted = false;
    return;
  }
  if (S.workerAlerted) return;
  S.workerAlerted = true;
  if (typeof alert === "function") {
    alert("本机 worker 当前不可用，训练任务无法派发。\n\n请打开“服务诊断”，启动后台服务或检查本机 worker。");
  }
}

let refreshRequest = 0, appliedRefresh = 0, appliedOverview = 0;
async function refresh() {
  const selection = S.selection, request = ++refreshRequest;
  const { track, kart } = S;
  const taskSetup = isTaskSetupView();
  const stale = () => selection !== S.selection || request < appliedRefresh;
  try {
    const raceQuery = new URLSearchParams({ mode: taskRaceNow().mode, speedVersion: taskRaceNow().speedVersion,
      speedTier: taskRaceNow().speedTier, ...(taskRaceNow().build ? { build: taskRaceNow().build } : {}) });
    let o = await get(taskSetup ? `/api/overview?kart=${kart}&${raceQuery}` : "/api/overview");
    if (stale() || request < appliedOverview) return;
    if (taskSetup && (!S.staticCatalog || S.staticCatalog.version !== o.staticVersion)) {
      const catalog = await get("/api/static");
      if (stale() || request < appliedOverview) return;
      if (catalog.version !== o.staticVersion) throw new Error("地图数据正在更新，请稍后刷新");
      S.staticCatalog = catalog;
    }
    if (taskSetup) {
      const dynamic = new Map((o.maps || []).map(row => [row.track.toLowerCase(), row]));
      const staticKeys = new Set(S.staticCatalog.maps.map(row => row.track.toLowerCase()));
      o = {...o, karts: S.staticCatalog.karts, maps: S.staticCatalog.maps.map(row => ({...row,
        ...(dynamic.get(row.track.toLowerCase()) || {best:null,bestOld:false,active:false,trainedAny:false,activeAny:false,ran:false,own:null})}))};
      for (const [key, row] of dynamic) {
        if (row.ran && !staticKeys.has(key)) o.maps.push(row);
      }
    } else {
      o = {...o, maps: [], karts: []};
    }
    if (stale() || request < appliedOverview) return;
    appliedOverview = request;
    S.o = o; S.overviewKart = kart;
    notifyJobChanges(o.jobs || []);
    renderOverview();
    maybeAlertWorkerUnavailable();
    if (!S.environment) {
      S.environment = {state: "checking", items: []};
      renderChecks();
      setTimeout(refreshEnvironment, 0);
    }
    if (S.d) { renderTrain(); renderCustom(); }
    const selectedTrack = taskSetup ? (o.maps.some(m => m.track === track && m.trainable) ? track : o.maps.find(m => m.trainable)?.track) : null;
    const d = selectedTrack ? await get(`/api/map?track=${encodeURIComponent(selectedTrack)}&kart=${kart}&repeat=${taskRepeatNow()}&${raceQuery}`) : null;
    if (stale()) return;
    appliedRefresh = request;
    if (selectedTrack && track !== selectedTrack) {
      S.track = selectedTrack;
      S.taskDraft = { ...defaultTaskDraft(selectedTrack, kart), ...S.taskDraft, track: selectedTrack, kart };
      localStorage.setItem("panel.track", selectedTrack);
    }
    if (d) {
      // The panel program may be older than this page: its window was not restarted after the page was updated.
      // It sends none of what 自己配一个训练 needs, and the page says so instead of breaking.
      d.outdated = !d.knobs;
      d.knobs ??= []; d.switches ??= []; d.gauge ??= 0; d.recent ??= 10;
      // A running panel may still advertise the old limit until its Python process restarts.
      for (const knob of d.knobs) if (knob.name === "--mini-boost-reward") {
        knob.high = Math.min(knob.high, 50);
        knob.help = "每次小喷刚触发记多少米进度。最多 50，0 是不启用";
      }
      for (const job of d.jobs) Object.assign(job, { recent: { median: null, finished: 0, races: 0 }, settings: {}, switches: [], init: "", start: null, last: false, ...job });
    }
    if (taskSetup) S.d = d;
    if (taskSetup && !d) { $("#train").classList.add("taskLoading"); put("train", '<div class="taskLoading" role="status">没有可训练的赛道。</div>'); }
    for (const task of [...o.tasks, ...(o.driverUpdates || [])]) if (task.state !== "running" && !S.told.has(task.id)) {
      S.told.add(task.id);
      if (Date.now() / 1000 - (task.ended || 0) < 60) {
        note(task.state === "done", task.text || task.title);
        if (taskSetup && task.state === "done" && task.key[0] === "replay" && task.key[1] === selectedTrack && task.key[2] === kart) {
          S.replay = null; S.traceKey = "";
        }
      }
    }
    $("#offline")?.remove();
    renderAll();
  } catch (error) {
    if (stale()) return;
    if (taskSetup && !S.d) { $("#train").classList.add("taskLoading"); put("train", '<div class="taskLoading" role="status">赛道读取失败，正在自动重试…</div>'); }
    if (!$("#offline")) {
      const banner = document.createElement("div");
      banner.id = "offline"; banner.className = "toast bad";
      banner.textContent = `面板数据读取失败：${error.message || error}。页面会自动重试；若持续出现，请检查 start 窗口中的错误信息。`;
      $("#toasts").append(banner);
    }
  }
}

document.addEventListener("click", event => {
  const viewTab = event.target.closest("[data-view][role=tab]");
  if (viewTab) { setView(viewTab.dataset.view); return; }
  const taskLevel = event.target.closest("button[data-task-level]");
  if (taskLevel) { setTaskLevel(taskLevel.dataset.taskLevel, true); return; }
  const presetChoice = event.target.closest("[data-novice-preset]");
  if (presetChoice) { setNovicePreset(presetChoice.dataset.novicePreset); return; }
  const mapCategory = event.target.closest("[data-map-category]");
  if (mapCategory) {
    S.mapPickerCategory = mapCategory.dataset.mapCategory;
    S.mapPickerPage = 0;
    renderMapPicker();
    return;
  }
  const kartCategory = event.target.closest("[data-kart-category]");
  if (kartCategory) {
    S.kartPickerCategory = kartCategory.dataset.kartCategory;
    S.kartPickerPage = 0;
    renderKartPicker();
    return;
  }
  const pickerTrack = event.target.closest("[data-picker-track]");
  if (pickerTrack) {
    if (pickerTrack.disabled || pickerTrack.getAttribute?.("aria-disabled") === "true") return;
    S.mapPickerDraft = pickerTrack.dataset.pickerTrack;
    renderMapPicker();
    return;
  }
  const pickerKart = event.target.closest("[data-picker-kart]");
  if (pickerKart) {
    S.kartPickerDraft = Number(pickerKart.dataset.pickerKart);
    renderKartPicker();
    return;
  }
  const workerCard = event.target.closest(".machine[data-worker]");
  if (workerCard && !panelMachines(S.o).find(machine => machine.name === workerCard.dataset.worker)?.online) return;
  if (!event.target.closest(".jobMore")) for (const menu of document.querySelectorAll(".jobMore[open]")) menu.open = false;
  if (event.target.closest(".machine details")) return;
  const target = event.target.closest("button, [data-machine], [data-position-id]");
  if (!target) return;
  const data = target.dataset;
  if (data.act) {
    event.stopPropagation();
    if (target.disabled || (target.closest("#detail") && !S.d)) return;
    const track = S.track, name = S.d ? S.d.name : track;
    const calls = {
      "services-stop": () => act(target, { action: "services-stop" }, "停止派活程序和本机 worker？本机训练会先保存并回传结果，排队任务保留。面板和离线驾驶继续运行。"),
      "services-start": () => act(target, { action: "services-start" }),
      launch: () => act(target, { action: "launch", what: data.what }),
      "live-stop": () => act(target, { action: "live-stop" }, "关闭游戏本体和 AI 司机服务？当前游戏页会停止响应，未保存的驾驶记录会中断。"),
      "live-restart": () => act(target, { action: "live-restart" }, "重启游戏本体和 AI 司机服务？当前游戏页会断开，服务会重新打包并加载最新 AI 司机。"),
      "driver-update-all": () => updateDriver(),
      "worker-environment": () => act(target, { action: "worker-environment", machine: data.name }),
      start: () => act(target, { action: "start", track, machine: S.machine, hours: S.hours.start, kart: S.kart,
                                 repeat: taskRepeatNow(), ...taskRaceNow() },
        (S.d && S.d.jobs.some(job => jobAtSelection(job) && job.model && job.best != null) ? `${name}（这辆车）已经有成绩了，再做第一步会从零重来，一般直接用第二步就行。\n确定还要` : "") + `在本机开始《${name}》用车 ${kartName()} 的第一步训练（${S.hours.start} 小时，${taskRaceLabel()}，${taskFrequencyNow()} Hz）？`),
       next: () => act(target, { action: "next", track, machine: S.machine, hours: S.hours.next, kart: S.kart,
                                  borrow: S.borrow, fromFirst: S.fromFirst ? S.d.latestFirst.name : null, repeat: taskRepeatNow(), ...taskRaceNow() },
        `在本机接着练《${name}》用车 ${kartName()}（第二步，${S.hours.next} 小时，${taskRaceLabel()}，${taskFrequencyNow()} Hz）？`
          + (S.fromFirst ? `\n使用本车最近一次第一步结果：${S.d.latestFirst.name}。` :
             S.borrow !== null ? `\n借 ${S.d.borrowable.find(k => k.id === S.borrow)?.name || `车型 ${S.borrow}`} 的走线当起点：只借跑法，成绩要用本车物理重新跑出来。` : "")),
      stop: () => act(target, { action: "stop", job: data.job }, `停掉 ${data.job}？已经练出的模型会保留。`),
      replay: () => act(target, { action: "replay", track, kart: S.kart, repeat: taskRepeatNow(), ...taskRaceNow() }),
      probe: () => act(target, { action: "probe", track, kart: S.kart, repeat: taskRepeatNow(), ...taskRaceNow() },
        `使用 ${kartName()} 在《${name}》最近一次第一步训练存档跑一场诊断赛？回放只用于观察最远进度，不计入最快成绩。`),
      "probe-delete": () => act(target, { action: "probe-delete", track, kart: S.kart, repeat: taskRepeatNow(), ...taskRaceNow() },
        `删除 ${kartName()} 在《${name}》的诊断回放？不会影响普通 AI 回放或训练存档。`),
      restore: () => act(target, { action: "restore", track }, `把游戏里的《${name}》换回你自己的记录？`),
      custom: () => customSubmit(target, track, name),
      "task-custom": () => customSubmit(target, track, name),
      "custom-refresh": () => refreshTrainingLists(),
      "borrow-refresh": () => refreshTrainingLists(),
      "custom-reset": () => { S.custom = { ...freshCustom(), machine: S.custom.machine }; renderCustom(); },
      "positions-retry": () => loadCourse(true),
      "positions-clear": () => {
        for (const flag of [...POSITION_FLAGS, "--local-wall-penalty"]) delete S.custom.values[flag];
        S.custom.pick = "--start-section"; renderPositions(); customNote();
      },
      "positions-flip": () => { S.flip = !S.flip; localStorage.setItem("panel.flip", S.flip ? "1" : "0"); renderPositions(); drawCompare(); },
      "continue-open": () => openContinue(data.job, data.mode),
      "continue-close": () => closeContinue(),
      "continue-confirm": () => submitContinue(target),
      "coach-open": () => openCoachSettings(),
      "coach-close": () => $("#coachDialog").close(),
      "coach-save": () => saveCoachSettings(target),
      "coach-test": () => saveCoachSettings(target, { test: true }),
      "coach-clear": () => confirm("从这台电脑上删掉这个 API Key？") && saveCoachSettings(target, { clearKey: true }),
      "coach-ask": () => nextAskCoach(data.force === "1"),
      "novice-coach-toggle": () => toggleNoviceCoach(),
      "custom-like": () => customCopy(data.job, true),
      "custom-ksv": () => customCopy(data.job, false, true),
      lineage: () => openLineage(data.job),
      "lineage-close": () => { S.lineage = null; $("#lineageDialog").close(); },
      "update-guide": () => openUpdateGuide(),
      "update-guide-close": () => $("#updateGuideDialog").close(),
      "diagnostics-open": () => openDiagnostics(),
      "diagnostics-close": () => closeDiagnostics(),
      "replays-refresh": () => loadReplays(true),
      "replay-open": () => openReplay(data.replay),
      "replay-delete": () => deleteReplay(data.replay),
      "replay-close": () => closeReplay(),
      "maps-open": () => openMaps(),
      "appearance-open": () => openAppearance(),
      "appearance-close": () => closeAppearance(),
      "replay-job": () => act(target, { action: "replay", track, kart: Number(data.kart), job: data.which === "last" ? data.job + ":last" : data.job }),
      "transfer-open": () => openTransfer(data.job || null),
      "transfer-close": () => $("#transferDialog").close(),
      "transfer-tab": () => transferTab(data.tab),
      diagnostics: () => { window.location.href = "/api/diagnostics"; },
      "environment-repair": () => fetch("/api/environment-repair", {method: "POST"}).then(() => note(true, "已打开修复窗口；完成后刷新环境检查。"), () => note(false, "修复窗口没能打开，请在项目目录运行 setup.bat。")),
      "export-model": () => downloadModel(target),
      "export-keys": () => downloadKeys(target),
      "import-model": () => $("#importModelFile").click(),
      "choose-trajectory": () => $("#importTrajectoryFile").click(),
      "convert-ksv": () => convertTrajectory(data.mode),
      "fingering-file": () => downloadFingering(data.mode),
      "ksv-best": () => exportBestKsv(target),
      "evolution-merge": () => openEvolution(data.job),
      "evolution-watch": () => mergeEvolution(S.evolution?.job, data.count),
      "evolution-close": () => closeEvolution(),
      "task-map-open": () => openPicker("#mapPickerDialog"),
      "task-kart-open": () => openPicker("#kartPickerDialog"),
      "picker-close": () => closePicker(),
      "map-picker-confirm": () => confirmMapPicker(),
      "kart-picker-confirm": () => confirmKartPicker(),
      "build-reset": () => resetKartBuild(),
      "build-parts-best": () => bestKartBuildParts(),
      "analysis-job": () => openAnalysis(data.job),
      "analysis-retry": () => openAnalysis(data.job),
      "analysis-replay": () => startAnalysisReplay(),
      "analysis-replay-refresh": () => startAnalysisReplay(true),
      "analysis-partial-replay": () => startPartialReplay(String(data.source || "last"), data.force === "1"),
      "analysis-close": () => closeAnalysis(),
      "analysis-next": () => { closeAnalysis(); openContinue(data.job, coachReady() ? "coach" : "same"); },
      "speed-help-open": () => openSpeedHelp(),
      "speed-help-close": () => closeSpeedHelp(),
      "novice-start": () => noviceStart(target),
      "novice-again": () => noviceStart(target, data.plan),
      "novice-stop": () => novicePlanAction(target, "autopilot-stop", data.plan),
      "novice-resume": () => novicePlanAction(target, "autopilot-resume", data.plan),
      "novice-dismiss": () => novicePlanAction(target, "autopilot-dismiss", data.plan),
      "novice-watch": () => noviceWatch(data.job),
    };
    calls[data.act]?.();
  } else if (data.nextFrom || data.nextMode) {
    nextChoose(data.nextFrom ? "from" : "mode", data.nextFrom || data.nextMode);
  } else if (data.coachProvider) {
    coachPickProvider(data.coachProvider);
  } else if (data.pickPosition) {
    S.custom.pick = data.pickPosition; renderPositions();
  } else if (data.positionId != null) {
    choosePosition(Number(data.positionId));
  } else if (data.track) {
    selectContext(data.track, S.kart); window.scrollTo({ top: 0, behavior: "smooth" });
  } else if (data.kart != null) {
    selectContext(S.track, Number(data.kart));
  } else if (data.machine) {
    S.machine = data.machine; renderTrain();
  } else if (data.hide) {
    S.hidden.has(data.hide) ? S.hidden.delete(data.hide) : S.hidden.add(data.hide);
    renderJobs(); drawProgress();
  } else if (data.hideAll != null) {
    for (const job of visibleJobs()) data.hideAll === "1" ? S.hidden.add(job.name) : S.hidden.delete(job.name);
    renderJobs(); drawProgress();
  } else if (data.jobFilter) {
    S.jobFilter = data.jobFilter;
    localStorage.setItem("panel.jobFilter", S.jobFilter);
    S.progressHover = null;
    renderTaskFilters(); renderActiveJobs(); renderGlobalTasks(); renderJobs(); drawProgress();
  } else if (data.lap != null) {
    S.lap = +data.lap; renderCompareHead(); drawCompare();
  } else if (data.progressZoom) {
    if (data.progressZoom === "reset") S.progressZoom = 1;
    else S.progressZoom = Math.min(8, Math.max(.5, S.progressZoom * (data.progressZoom === "in" ? 1.2 : 1 / 1.2)));
    drawProgress();
  } else if (data.toggle === "flip") {
    S.flip = !S.flip; localStorage.setItem("panel.flip", S.flip ? "1" : "0"); renderPositions(); drawCompare();
  } else if (data.open === "web") {
    window.open(`http://127.0.0.1:${S.o.webPort}/`, "_blank");
  } else if (data.open === "live") {
    // The game as it is. "live-ai" is the same page opened for AI driving (live-hook.ts AI_PAGE): the 驾驶模式
    // panel and the AI driver list are on it, and a driver or a recording may take the wheel.
    window.open(`http://127.0.0.1:${S.o.livePort}/`, "_blank");
  } else if (data.open === "live-ai") {
    window.open(`http://127.0.0.1:${S.o.livePort}/?ai`, "_blank");
  } else if (data.open === "worker-monitor") {
    const machine = panelMachines(S.o).find(machine => machine.name === data.name);
    if (target.disabled || !machine?.online) return;
    const url = workerMonitorUrl(machine);
    if (url) window.open(url, "_blank", "noopener,noreferrer");
  }
});
document.addEventListener("input", event => {
  if (event.target.id === "kartPickerSearch") { S.kartPickerPage = 0; renderKartPicker(); }
  else if (event.target.id === "mapPickerSearch") { S.mapPickerPage = 0; renderMapPicker(); }
  else if (event.target.dataset.hours) { S.hours[event.target.dataset.hours] = Math.min(Math.max(parseFloat(event.target.value) || 1, 0.1), 24); syncTaskPrimary(); }
  else if (event.target.dataset.knob) { S.custom.values[event.target.dataset.knob] = event.target.value; customNote(); }
  else if (event.target.id === "customHours") { S.custom.hours = parseFloat(event.target.value); syncTaskPrimary(); }
  else if (event.target.id === "customTag") S.custom.tag = event.target.value.trim();
  else if (event.target.id === "continueHours") $("#continueHoursOut").textContent = hoursText(event.target.value);
  else if (event.target.dataset.coachField && event.target.dataset.coachField !== "apiKey" && S.coachForm) S.coachForm[event.target.dataset.coachField] = event.target.value.trim();
});
document.addEventListener("keydown", event => {
  if (event.target.matches("[data-view][role=tab]") && ["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) {
    event.preventDefault();
    const index = PAGE_VIEWS.indexOf(S.view), next = event.key === "Home" ? 0 : event.key === "End" ? PAGE_VIEWS.length - 1 : (index + (event.key === "ArrowRight" ? 1 : PAGE_VIEWS.length - 1)) % PAGE_VIEWS.length;
    setView(PAGE_VIEWS[next], true); return;
  }
  if (event.target.matches('[role="tab"][data-tab]') && ["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) {
    event.preventDefault(); transferTab(event.key === "Home" ? "model" : event.key === "End" ? "keys" : S.transferTab === "model" ? "keys" : "model", true); return;
  }
  const position = event.target.closest("[data-position-id]");
  if (position && ["Enter", " "].includes(event.key)) { event.preventDefault(); choosePosition(Number(position.dataset.positionId)); }
  if (event.target.matches("[data-machine]") && ["Enter", " "].includes(event.key)) { event.preventDefault(); event.target.click(); }
  if (event.key === "Escape") for (const menu of document.querySelectorAll(".jobMore[open]")) menu.open = false;
});
document.addEventListener("change", event => {
  if (["mapPickerItem", "mapPickerSpeed"].includes(event.target.id)) { S.mapPickerPage = 0; renderMapPicker(); }
  else if (event.target.dataset?.build) { const field = event.target.dataset.build, value = event.target.value; event.target.blur(); changeKartBuild(field, value); }
  else if (event.target.id === "bestKsvJob") { S.transferJob = event.target.value; event.target.blur(); renderKsvTools(); }
  else if (event.target.id === "taskFreqSelect") { setTaskFrequency(event.target.value); event.target.blur(); refreshTrainingLists(); }
  else if (event.target.id === "taskEngineSelect") { const value = event.target.value; event.target.blur(); setTaskEngine(value); }
  else if (event.target.id === "taskModeSelect" || event.target.id === "taskSpeedSelect") {
    const race = taskRaceNow();
    const mode = event.target.id === "taskModeSelect" ? event.target.value : race.mode;
    const speed = event.target.id === "taskSpeedSelect" ? event.target.value : `${race.speedVersion}:${race.speedTier}`;
    setTaskRace(mode, speed);
    event.target.blur();
    refreshTrainingLists();
  }
  else if (event.target.id === "importModelFile") { importModel(event.target.files[0]); }
  else if (event.target.id === "ksvFile") { setKsvReference({ file: event.target.files[0] }); }
  else if (event.target.id === "ksvOn") { setKsvLearning(event.target.checked); event.target.blur(); renderCustom(); }
  else if (event.target.id === "ksvPick") {
    const value = event.target.value;
    event.target.blur();
    if (value === "__file__") { renderCustom(); $("#ksvFile")?.click(); }
    else if (value) setKsvReference({ library: value });
  }
  else if (event.target.id === "importTrajectoryFile") { renderKsvFile(); checkFingering(); }
  else if (event.target.id === "replaySelect") { S.replay = event.target.value; event.target.blur(); loadTraces(); }
  else if (event.target.id === "borrowSelect") {
    S.fromFirst = event.target.value === "__latest_first__";
    S.borrow = S.fromFirst || event.target.value === "" ? null : Number(event.target.value);
    event.target.blur(); renderTrain();
  } else if (event.target.id === "customStart" || event.target.id === "customMachine") {
    S.custom[event.target.id === "customStart" ? "start" : "machine"] = event.target.value;
    if (event.target.id === "customStart") customFollowNoLink();
    event.target.blur(); renderCustom();  // the standard gauge reward, shown in its empty box, follows the start
  } else if (event.target.dataset.knob) {
    S.custom.values[event.target.dataset.knob] = event.target.value;
    if (POSITION_FLAGS.includes(event.target.dataset.knob)) { event.target.blur(); renderPositions(); }
    customNote();
  } else if (event.target.dataset.switch) {
    S.custom.switches[event.target.dataset.switch] = event.target.checked; customNote();
  }
});
$("#evolutionDialog").addEventListener("close", () => { S.evolution = null; });
$("#mapPickerDialog").addEventListener("cancel", event => {
  event.preventDefault();
  closePicker();
});
$("#kartPickerDialog").addEventListener("cancel", event => {
  event.preventDefault();
  closePicker();
});
$("#analysisDialog").addEventListener("cancel", event => {
  event.preventDefault();
  closeAnalysis();
});
$("#speedHelpDialog").addEventListener("cancel", event => {
  event.preventDefault();
  closeSpeedHelp();
});
document.addEventListener("toggle", event => {
  if (event.target.matches(".ksvLearning")) {
    S.custom.ksvOpen = event.target.open;
    return;
  }
  if (event.target.matches(".positionPicker")) {
    S.custom.positionsOpen = event.target.open;
    return;
  }
  if (event.target.matches(".runDetails")) {
    const name = event.target.dataset.jobDetails;
    if (event.target.open) S.taskDetails.add(name);
    else S.taskDetails.delete(name);
    return;
  }
  if (!event.target.matches(".jobMore") || !event.target.open) return;
  for (const menu of document.querySelectorAll(".jobMore[open]")) if (menu !== event.target) menu.open = false;
  positionJobMenu(event.target);
}, true);
window.addEventListener("scroll", () => { for (const menu of document.querySelectorAll(".jobMore[open]")) menu.open = false; }, { passive: true });
window.addEventListener("resize", () => {
  for (const menu of document.querySelectorAll(".jobMore[open]")) menu.open = false;
  if (S.d) { drawProgress(); drawCompare(); }
  if ($("#mapPickerDialog")?.open) renderMapPicker();
  if ($("#kartPickerDialog")?.open) renderKartPicker();
});
// Browsers throttle timers in background tabs. Catch up as soon as the user returns to the panel.
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
window.addEventListener("focus", () => refresh());
if (typeof ResizeObserver !== "undefined") new ResizeObserver(entries => {
  document.documentElement.style.setProperty("--top-height", entries[0].target.offsetHeight + "px");
}).observe($(".top"));
bindPickerPageNavigation("map", "#mapPickerList");
bindPickerPageNavigation("kart", "#kartPickerList");
setView(S.view);
setTaskLevel(S.taskLevel);
if (noviceAvailable()) initNoviceHelp();
renderHeroLoading();
function startCountdownTicker() {
  tickCountdowns();
  setTimeout(startCountdownTicker, 1000);
}
startCountdownTicker();
loadTaskEngine();
refresh();
setInterval(refresh, 5000);
