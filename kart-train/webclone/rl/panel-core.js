// Shared DOM, formatting and page state. Loaded before API helpers and views.
const $ = (selector, root = document) => root.querySelector(selector);
const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const sec = value => value == null ? "—" : value.toFixed(2);
// 完成 / 终止 / 强制终止 / 报错 use the same badge colours in cards, history and dialogs.
const jobStatusTone = status => status === "failed" ? "fail"
  : ["killed", "stopped", "stopping", "queued"].includes(status) ? "warn" : "run";
// Keep editable forms intact under the cursor; small live regions can opt into updates while focused.
function put(id, html, live = false) {
  const element = document.getElementById(id);
  if (!element || element._html === html) return;
  if (!live && element.contains(document.activeElement) && /INPUT|SELECT/.test(document.activeElement.tagName)) return;
  element._html = html;
  element.innerHTML = html;
}
// Round before splitting, so 59.999 becomes 1:00:00 rather than 0:59:100.
const raceTime = value => {
  if (value == null || !Number.isFinite(value)) return "—";
  const ticks = Math.round(Math.max(0, value) * 100);
  return `${Math.floor(ticks / 6000)}:${String(Math.floor(ticks / 100) % 60).padStart(2, "0")}:${String(ticks % 100).padStart(2, "0")}`;
};
// 自己配一个训练, as the form holds it. start: undefined until the map's jobs are known, "" from scratch, a job's name for
// its best model, 任务:last for its last network. values: the setting boxes as typed; an empty box is the standard value.
const freshCustom = () => ({ start: undefined, machine: null, hours: 1, tag: "", values: {}, switches: {}, pick: "--start-section", positionsOpen: false, ksvOn: false, ksvOpen: false, ksv: null });
const rememberedChoice = (key, choices, fallback) => { const value = localStorage.getItem(key); return choices.includes(value) ? value : fallback; };
const S = { o: null, staticCatalog: null, staticTrack: null, d: null, environment: null, track: localStorage.getItem("panel.track") || "village_R01", machine: null, hours: { start: 1, next: 2 }, replay: null, lap: 0, progressZoom: 1,
             jobFilter: ["all", "running", "history"].includes(localStorage.getItem("panel.jobFilter")) ? localStorage.getItem("panel.jobFilter") : "running",
            kart: Number(localStorage.getItem("panel.kart") || 0),  // 0 = practice kart V1
             borrow: null,  // null = no borrowing; 0 is the practice kart
             fromFirst: false,
             selection: 0, traceRequest: 0,
             flip: localStorage.getItem("panel.flip") === "1",
             ai: null, own: null, traceKey: "", cursor: null, notes: [], told: new Set(), jobStatus: null, colors: {},
             hidden: new Set(), view: localStorage.getItem("panel.view") || "new", pickerReturn: null, pickerReturnScroll: 0, pickerReturnFocus: null,
             // 新手 (one click, both steps in a row) is where a first visit lands; the choice is remembered.
             taskLevel: rememberedChoice("panel.level", ["novice", "simple", "advanced"], "novice"),
             novicePreset: localStorage.getItem("panel.novicePreset"),
             mapPickerDraft: null, kartPickerDraft: null, mapPickerCategory: "全部赛道", kartPickerCategory: "全部车型",
             mapPickerPage: 0, kartPickerPage: 0,
             // 车辆改装 (panel-task-setup.js): the saved build of every kart, and the drafts of an open kart picker.
             kartBuilds: null, kartBuildDrafts: null, kartBuildNote: "",
             custom: freshCustom(), listsRefreshing: false, driverSubmitting: false, course: null, lineage: null, transferTab: "model", transferJob: null, transferBusy: false,
             analysisJob: null, analysis: null, analysisRequest: 0, taskDetails: new Set(),
             replays: [], replaysLoaded: false, replaysLoading: false, replayError: "", replayOpen: null };
