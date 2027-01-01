// The AI page's glue between the game and the trained driver. vite.ai.config.ts adds calls to the game's
// time-attack code:
//   aiBeforePlacement(host)    where a race puts the kart on the start grid (src/timeattack/start-grid.ts),
//   aiBeforeInput(stage, now)  once per frame, right before the game reads that frame's keys (driving-loop.ts),
//   aiKeepsRecord(host)        where a finished race becomes the player's record (action-dispatch.ts),
//   aiReadyShown(controller)   after the ready screen has been rebuilt (ready-flow.ts).
// For a time-attack race on a map that has a driver file, this module
//   - starts the kart in the middle of the grid, where training starts it (the game moves the player one slot
//     aside when a ghost is shown),
//   - holds the page clock to steps of exactly 16 ms and lands one step exactly on the start instant,
//   - looks at the kart every `repeat` physics ticks and presses keys the way the touch buttons do,
//   - lets go when the race is over (or F8 is pressed), and says what it is doing in a corner of the page,
//   - keeps the race out of the player's records and ghosts: the AI drove it.
// The game's rules and physics code are not changed, and the kart is the game's own. Two things the game takes from
// the kart model, its collision box and the lengths of its transform clips, the training environment has as numbers
// (webclone/bench/kartenv.ts); the driver file carries them ("rules") and takeover requires matching values.
import { clock } from "./live-clock";
import { startWithAppearance } from "./live-appearance";
import { Policy, type PolicyFile } from "./live-policy";
import { Observer, buildLiveTrack } from "./live-observe";
import { Driver, type DriverKeys } from "./live-driver";
import { DrivingAction } from "./src/input/driving-input";
import { START_OBSTACLE_PHASE_MS } from "./src/timeattack/lifecycle";
import { parseTrajectory, TrajectoryDriver, trajectoryDifference, edgesBetween, standardConfiguration, actionOf, EDGE_KEY, type ReplayEdge, type Trajectory } from "./live-trajectory";

/** What the game takes from the kart model and the training environment has as numbers. */
interface Rules {
  shape: { rawHalfWidth: number; rawHalfLength: number; scaleX: number; scaleY: number; rawHeight: number };
  /** How long each clip of the transform animation lasts (ms), by animation state. */
  clipMs: Record<string, number>;
  visual?: { autoChargeLowSpeed: number; transformTime: number; isTransformAutoCharge: boolean };
}
interface DriverFile extends PolicyFile {
  driverVersion?: number;
  finishDriftGuard?: boolean;
  kart?: number;
  kartName?: string;
  /** The kart's numbers in the race the driver was timed in (live-ref.ts). */
  tuning?: Record<string, number | boolean>;
  /** The training environment's collision box and transform clip lengths in that race. */
  rules?: Rules;
  profileDigest?: string;
  /** The race settings the model was trained with. Missing values are the original solo 国服 standard race. */
  mode?: string;
  speedVersion?: string;
  speedTier?: string;
  speed?: number;
  booster?: number;
  /** The kart's garage build (改装) the model was trained with, as a kart-build.ts code; absent for the stock kart. */
  build?: string;
  buildLabel?: string;
}

// the order RlEnv's KartEnv presses keys in (webclone/bench/kartenv.ts KEY_ORDER)
const KEYS: [keyof DriverKeys, number][] = [
  ["up", DrivingAction.Forward], ["down", DrivingAction.Reverse],
  ["left", DrivingAction.SteerLeft], ["right", DrivingAction.SteerRight],
  ["drift", DrivingAction.Drift], ["boost", DrivingAction.UseItemOrBooster],
  ["exceed", DrivingAction.GaugeState],
];
const DRIVING = new Set(KEYS.map(([, action]) => action));
const COUNTDOWN = 1, RACING = 2;
const DEFAULT_REPEAT = 2;
const repeatOf = (file?: { repeat?: number }) => file?.repeat ?? DEFAULT_REPEAT;

// ---- 录制示范: the player drives, the page writes the race down as a 指法 file ----
/** The driving actions a 指法 file may carry (FINGERING_STANDARD.md): the seven keys, 6 reorder items, 11 reset. */
const RECORDED = new Set<number>([...DRIVING, DrivingAction.ReorderItems, DrivingAction.Reset]);
/** What stands where a driver file would while the player's own race is recorded. */
interface DemoFile { mode: "record"; track: string; kart: number; laps: number; tickMs: number; repeat: number; name: string; kartName: string }
/** The player at the wheel: nothing is pressed for them, only the ticks are counted. */
class DemoDriver {
  ticks = 0;
  action = 0;
  beforeTick(): undefined { this.ticks++; return undefined; }
  afterTick(_v: unknown): void {}
}

/**
 * The key events the game is about to take from the player's keyboard and touch buttons for the coming physics
 * tick, in the order it will dispatch them: what GameplayInputQueue.drain() makes of its pending records, worked
 * out on copies so nothing is taken from the queue. `first`: the keys already held when the race starts come first,
 * as presses, because a recording starts from nothing pressed.
 */
export function playerEdges(input: any, first = false): ReplayEdge[] {
  const keyboard = new Set<number>(input.keyboardActions ?? []), touch = new Set<number>(input.touchActions ?? []);
  const edges: ReplayEdge[] = [];
  if (first) for (const [, action] of KEYS) if (keyboard.has(action) || touch.has(action)) edges.push({ action, down: true });
  for (const record of (input.records ?? []) as any[]) {
    if ("code" in record) {
      for (const action of input.resolveActions(record.code, input.keyMap) as number[]) {
        if (record.down) keyboard.add(action); else keyboard.delete(action);
        if (!touch.has(action)) edges.push({ action, down: !!record.down });
      }
    } else {
      if (touch.has(record.action) === !!record.down) continue;
      if (record.down) touch.add(record.action); else touch.delete(record.action);
      if (!keyboard.has(record.action)) edges.push({ action: record.action, down: !!record.down });
    }
  }
  return edges.filter(edge => RECORDED.has(edge.action));
}

interface Race {
  host: any; lifecycle: any; startAtMs: number; file: DriverFile | Trajectory | DemoFile; driver: Driver | TrajectoryDriver | DemoDriver;
  replay?: Trajectory;
  /** 录制示范: the player drives this race and it is written down; nothing is pressed and no key is taken away. */
  demo?: boolean;
  environment: { tuning: Record<string, number | boolean>; rules: Rules };
  firstDifference?: string;
  v: any;
  /** 双喷: whether the kart armed its dual booster by itself in this race (the export says so), and how to put the player's setting back. */
  dualBoostAuto: boolean; restoreDualBoost?: () => void;
  /** The page time of the last frame the driver acted in. */
  nowMs?: number;
  /*======
   * 中文：录制示范上一次入拍的页时间；小于一拍的浏览器抖动帧不单独记一拍。
   * EN: Page time of the last recorded demo tick; browser stutter frames shorter than one tick are not written as ticks.
   *======*/
  captureMs?: number;
  held: Record<string, boolean>;
  /** beforeTick() was called for a physics tick whose result has not been looked at yet. */
  pending: boolean;
  /** The kart after every physics tick (live-ref.ts writes the same columns), and before the first one. */
  trace: number[][]; start: number[];
  tickKeys: Record<string, boolean>[];
  /** The key events really dispatched before every physics tick, in order (指法标准: ticks[].edges). */
  tickEdges: ReplayEdge[][]; pendingEdges: ReplayEdge[];
  /** Every change of the actual held-key set, with the physics tick it first applied to. */
  keyChanges: { tick: number; timeMs: number; keys: Record<string, boolean> }[];
  /** Individual key presses/releases across all keyChanges. */
  keyFlips: number;
  keySignature?: string;
  metadata: { trackId: string; trackName: string; kart: { itemId: number; name: string }; flyingPet: { equipped: boolean; itemId: number | null };
    laps: number; tickMs: number; repeat: number; mode?: string; speedVersion?: string; speedTier?: string; speed?: number; booster?: number };
  state: "countdown" | "driving" | "finished";
  /** Game frames without a call from the race (it was left, or is paused). */
  idle: number;
  notes: string[];
  warmupStarted?: boolean;
}

const drivers = new Map<string, DriverFile>();
// A driver chosen from the roster is pinned for its track/kart. Automatic
// takeover may fall back to another rhythm, but never silently replace a row
// the player explicitly pressed "进入并观看" on.
let pinnedDriver: DriverFile | undefined;
// One driver per map/kart/race/rhythm; every default keeps the old key so a page with only original drivers
// behaves exactly as before.
const SPEED_TAGS: [string, string, string][] = [
  ["国服", "无限", "cn-inf"], ["国服", "真无限", "cn-inf2"], ["国服", "S0", "cn-s0"],
  ["国服", "S1", "cn-s1"], ["国服", "S2", "cn-s2"], ["国服", "S3", "cn-s3"],
  ["国服复古", "新手", "cnretro-newbie"], ["国服复古", "初级", "cnretro-junior"],
  ["国服复古", "L3", "cnretro-l3"], ["国服复古", "L2", "cnretro-l2"],
  ["国服复古", "L1", "cnretro-l1"], ["国服复古", "Pro", "cnretro-pro"],
  ["韩服复古", "新手", "krretro-newbie"], ["韩服复古", "初级", "krretro-junior"],
  ["韩服复古", "L3", "krretro-l3"], ["韩服复古", "L2", "krretro-l2"],
  ["韩服复古", "L1", "krretro-l1"], ["韩服复古", "Pro", "krretro-pro"],
];
const raceOf = (file?: DriverFile) => ({
  mode: file?.mode ?? "个人", speedVersion: file?.speedVersion ?? "国服", speedTier: file?.speedTier ?? "标准",
});
const raceSuffix = (file?: DriverFile) => {
  const race = raceOf(file), parts: string[] = [];
  if (race.mode === "组队") parts.push("team");
  const tag = SPEED_TAGS.find(([version, tier]) => version === race.speedVersion && tier === race.speedTier)?.[2];
  if (tag) parts.push(tag);
  // A built kart is another kart: its drivers never share a key with the stock kart's.
  if (file?.build) parts.push(`kb${file.build}`);
  // 禁止 Link: a driver trained with the Link guard is another driver of the same map and kart.
  if (file?.noLink) parts.push("nolink");
  return parts.length ? "-" + parts.join("-") : "";
};
const driverKey = (track: string, kart: number, repeat?: number, file?: DriverFile) => {
  const base = kart ? `${track.toLowerCase()}-k${kart}` : track.toLowerCase();
  const rhythm = repeat ?? DEFAULT_REPEAT;
  return base + raceSuffix(file) + (rhythm !== DEFAULT_REPEAT ? `-rpt${rhythm}` : "");
};
const driverHz = (repeat?: number) => `${1000 / (16 * (repeat ?? DEFAULT_REPEAT))}`;
const driverRace = (file: DriverFile) => {
  const race = raceOf(file);
  return `${race.mode} · ${race.speedTier}` + (race.speedVersion === "国服" ? "" : ` · ${race.speedVersion}`)
    + (file.build ? ` · 改装 ${file.buildLabel ?? file.build}` : "") + (file.noLink ? " · 禁止 Link" : "");
};
const selectedKart = (host: any): number => host.session.selection?.vehicleItemId ?? 0;
const kartName = (file: DriverFile | Trajectory | DemoFile) => file.kartName ?? "练习用卡丁车 V1";
let loading = "正在读 AI 司机…";
type DriveMode = "manual" | "ai" | "replay" | "record";
/**
 * Whether the page was opened for AI driving: the training panel's "AI 驾驶" link adds ?ai to the address.
 * Only then are the 驾驶模式 panel and the AI driver list on the page, and only then may a driver or a recording
 * take the wheel. Opened plainly, the page is the game: nothing is drawn over it and the player drives.
 */
const AI_PAGE = typeof location !== "undefined" && /(?:^\?|&)ai(?:=|&|$)/.test(location.search ?? "");
let driveMode: DriveMode = AI_PAGE ? "ai" : "manual";
let lastAutoMode: DriveMode = "ai";
let enabled = AI_PAGE;
let updateControls = () => {};
let readyController: any;
let launching: DriverFile | Trajectory | undefined;
let launchMessage = "";
let imported: Trajectory | undefined;
let race: Race | undefined;
/** What the last race came to (kept for the page corner and the self-test). */
let last: any;
let exportBusy = false, exportMessage = "";
let seenLifecycle: unknown, seenStartAtMs = 0;
/** The race the driver took last (it may have been left since). */
let touched: { lifecycle: unknown; startAtMs: number } | undefined;

const seconds = (ms: number) => `${(ms / 1000).toFixed(3)} 秒`;
const raceTime = (value: number) => {
  const ticks = Math.round(Math.max(0, value) * 100);
  return `${Math.floor(ticks / 6000)}:${String(Math.floor(ticks / 100) % 60).padStart(2, "0")}:${String(ticks % 100).padStart(2, "0")}`;
};

// ---- the AI's actual held keys (the driver uses actions, so labels use the game's default bindings) ----
let keysVisible = (() => {
  try { return localStorage.getItem("kart.live.showKeys") !== "0"; }
  catch { return true; }
})();
let keyBox: HTMLDivElement | undefined;
let keyStyle = "current";
const keyLights = new Map<keyof DriverKeys, HTMLSpanElement>();
function setKeyStyle(value: unknown): void {
  if (value !== "current" && value !== "compact" && value !== "minimal") return;
  keyStyle = value;
  if (keyBox) keyBox.dataset.style = keyStyle;
}
async function refreshKeyStyle(): Promise<void> {
  try {
    const response = await fetch("/ai/appearance", { cache: "no-store" });
    if (!response.ok) return;
    const data = await response.json();
    setKeyStyle(data?.settings?.keyStyle);
  } catch { /* Keep the current style when preferences cannot be read. */ }
}
function showKeys(keys?: Partial<DriverKeys>): void {
  if (typeof document === "undefined" || !AI_PAGE) return;
  if (!keysVisible) keys = undefined;
  if (!keyBox && !keys) return;
  if (!keyBox) {
    const style = document.createElement("style");
    style.textContent = `
      .ks-ai-keys{--key-size:clamp(28px,4.5vw,42px);position:fixed;right:max(12px,env(safe-area-inset-right));
        bottom:max(12px,env(safe-area-inset-bottom));z-index:2147483000;padding:9px;
        color:#fff;background:rgba(0,0,0,.38);font:12px/1.2 'Microsoft YaHei',sans-serif;
        pointer-events:none;user-select:none}
      .ks-ai-keys[hidden]{display:none}
      .ks-ai-keys-layout{display:flex;align-items:flex-end;gap:clamp(20px,4vw,52px);margin-top:6px}
      .ks-ai-keys-group{display:grid;grid-template-columns:repeat(2,var(--key-size));
        grid-template-rows:repeat(2,var(--key-size));gap:5px}
      .ks-ai-keys-arrows{grid-template-columns:repeat(3,var(--key-size))}
      .ks-ai-key{box-sizing:border-box;display:flex;align-items:center;justify-content:center;
        border:1px solid rgba(255,255,255,.65);background:rgba(35,40,48,.72);font-weight:bold}
      .ks-ai-key.is-held{color:#25200c;background:#ffda63;border-color:#fff3b5;box-shadow:0 0 8px #ffd75a80}
      .ks-ai-keys[data-style="compact"]{padding:5px;background:rgba(0,0,0,.48)}
      .ks-ai-keys[data-style="compact"] .ks-ai-keys-title{display:none}
      .ks-ai-keys[data-style="compact"] .ks-ai-keys-layout{gap:8px;margin-top:0}
      .ks-ai-keys[data-style="compact"] .ks-ai-keys-group{display:flex;gap:3px}
      .ks-ai-keys[data-style="compact"] .ks-ai-key{width:auto;min-width:26px;height:26px;padding:0 6px}
      .ks-ai-keys[data-style="minimal"]{padding:0;background:transparent}
      .ks-ai-keys[data-style="minimal"] .ks-ai-keys-title{display:none}
      .ks-ai-keys[data-style="minimal"] .ks-ai-keys-layout{gap:4px;margin-top:0}
      .ks-ai-keys[data-style="minimal"] .ks-ai-keys-group{display:flex;gap:2px}
      .ks-ai-keys[data-style="minimal"] .ks-ai-key{width:auto;min-width:22px;height:20px;padding:0 4px;
        border:0;border-radius:5px;background:rgba(10,15,24,.5);font-size:10px;opacity:.55}
      .ks-ai-keys[data-style="minimal"] .ks-ai-key.is-held{opacity:1;background:#ffda63;box-shadow:0 0 6px #ffd75a80}
    `;
    document.head.appendChild(style);
    keyBox = document.createElement("div");
    keyBox.className = "ks-ai-keys";
    keyBox.dataset.style = keyStyle;
    keyBox.setAttribute("role", "group");
    keyBox.setAttribute("aria-label", "AI 实时按键");
    const title = document.createElement("div");
    title.className = "ks-ai-keys-title";
    title.textContent = "AI 按键";
    const layoutBox = document.createElement("div");
    layoutBox.className = "ks-ai-keys-layout";
    const modifiers = document.createElement("div"), arrows = document.createElement("div");
    modifiers.className = "ks-ai-keys-group";
    arrows.className = "ks-ai-keys-group ks-ai-keys-arrows";
    const layout: [keyof DriverKeys, string, string, number, number][] = [
      ["drift", "Shift", "漂移", 1, 1], ["boost", "Ctrl", "加速器", 1, 2],
      ["exceed", "Space", "超越", 2, 2], ["up", "↑", "前进", 2, 1],
      ["left", "←", "左转", 1, 2], ["down", "↓", "刹车 / 后退", 2, 2], ["right", "→", "右转", 3, 2],
    ];
    for (const [name, label, action, column, row] of layout) {
      const light = document.createElement("span");
      light.className = "ks-ai-key";
      light.dataset.key = name;
      light.textContent = label;
      light.setAttribute("aria-label", `${label} ${action}`);
      light.style.gridColumn = String(column);
      light.style.gridRow = String(row);
      keyLights.set(name, light);
      (name === "drift" || name === "boost" || name === "exceed" ? modifiers : arrows).appendChild(light);
    }
    layoutBox.append(modifiers, arrows);
    keyBox.append(title, layoutBox);
    document.body.appendChild(keyBox);
  }
  keyBox.hidden = !keys;
  for (const [name, light] of keyLights) light.classList.toggle("is-held", !!keys?.[name]);
}

// ---- the corner of the page ----
let box: HTMLDivElement | undefined;
let shown = "";
function sortedDrivers(): DriverFile[] {
  return [...drivers.values()].sort((a, b) => a.track.toLowerCase().localeCompare(b.track.toLowerCase())
    || repeatOf(a) - repeatOf(b) || a.seconds - b.seconds || (a.kart ?? 0) - (b.kart ?? 0));
}
function show(text: string, files?: DriverFile[]): void {
  if (typeof document === "undefined") return;
  if (text === shown) return;
  shown = text;
  if (!AI_PAGE) return;  // the game as it is: no AI driver list over it
  if (!box) {
    const style = document.createElement("style");
    style.textContent = `
      .ks-ai-driver-hint{position:fixed;left:12px;bottom:12px;z-index:2147483000;box-sizing:border-box;
        width:600px;max-width:calc(100vw - 24px);padding:12px 14px;font:12px/1.5 'Microsoft YaHei',sans-serif;
        color:#e8eef5;background:rgba(16,24,35,.95);border:1px solid #405169;border-radius:12px;box-shadow:0 6px 24px #0005;
        white-space:pre-wrap;overflow-wrap:anywhere}
      .ks-ai-list-head{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:8px;font-size:13px}
      .ks-ai-list-count,.ks-ai-list-foot{color:#b1c0d2;font-size:12px}
      .ks-ai-list-scroll{max-height:min(32vh,300px);overflow:auto;overscroll-behavior:contain;scrollbar-width:thin}
      .ks-ai-list{width:100%;border-collapse:collapse;table-layout:fixed;white-space:normal}
      .ks-ai-list th{position:sticky;top:0;background:#182332;color:#b1c0d2;font-weight:normal;text-align:left}
      .ks-ai-list th,.ks-ai-list td{padding:6px 8px;border-bottom:1px solid #ffffff0d;vertical-align:top}
      .ks-ai-list th:first-child{width:24%}.ks-ai-list th:nth-child(3){width:116px}
      .ks-ai-list th:nth-child(4){width:72px}.ks-ai-list th:nth-child(5){width:78px}
      .ks-ai-list th:last-child{width:98px}
      .ks-ai-list th:last-child,.ks-ai-list td:last-child{text-align:right}
      .ks-ai-list td:nth-child(3){color:#9fd0ff;white-space:nowrap}
      .ks-ai-list td:nth-child(4){color:#9fd0ff;white-space:nowrap}
      .ks-ai-list td:nth-child(5){color:#ffd77a;font-variant-numeric:tabular-nums;white-space:nowrap;text-align:right}
      .ks-ai-watch{font:inherit;white-space:nowrap;cursor:pointer;padding:4px 7px;border-radius:6px;
        border:1px solid #70b3ff;color:#e8f3ff;background:#315d8d}
      .ks-ai-watch:focus-visible{outline:2px solid #a6d1ff;outline-offset:2px}
      .ks-ai-watch:disabled{opacity:.5;cursor:wait}
      .ks-ai-launch-status{margin-top:8px;color:#ffd77a;white-space:normal}
      .ks-ai-list .ks-ai-map-start td{border-top:1px solid #405169}
      .ks-ai-list-foot{margin-top:8px;white-space:normal}
      .ks-ai-race-screen :is(.ks-language-picker,.ks-ai-driver-hint){display:none}
      @media(max-width:600px){.ks-ai-driver-hint{left:8px;bottom:8px;max-width:calc(100vw - 16px);padding:10px}
        .ks-ai-list th,.ks-ai-list td{padding:5px 4px}.ks-ai-list th:nth-child(3){width:92px}
        .ks-ai-list th:nth-child(4){width:62px}.ks-ai-list th:nth-child(5){width:68px}
        .ks-ai-list th:last-child{width:86px}.ks-ai-watch{padding:4px}}
    `;
    document.head.appendChild(style);
    box = document.createElement("div");
    box.className = "ks-ai-driver-hint";
    document.body.appendChild(box);
  }
  if (files) {
    const node = (tag: string, text = "", className = "") => {
      const element = document.createElement(tag); element.textContent = text; element.className = className; return element;
    };
    const header = node("div", "", "ks-ai-list-head");
    header.append(node("b", "可用 AI 司机"), node("span", `${new Set(files.map(file => file.track.toLowerCase())).size} 张地图 · ${files.length} 个模型`, "ks-ai-list-count"));
    const scroll = node("div", "", "ks-ai-list-scroll");
    scroll.tabIndex = 0; scroll.setAttribute("aria-label", "AI 司机列表，按地图分组，同图用时升序");
    const table = node("table", "", "ks-ai-list"), head = node("thead"), labels = node("tr"), body = node("tbody");
    for (const label of ["地图", "车型", "比赛", "频率", "用时 ↑", "观看"]) { const th = node("th", label); th.setAttribute("scope", "col"); labels.append(th); }
    head.append(labels);
    let previous = "";
    for (const file of files) {
      const track = file.track.toLowerCase(), row = node("tr", "", previous && previous !== track ? "ks-ai-map-start" : "");
      const rhythm = `${driverHz(file.repeat)} Hz${repeatOf(file) === DEFAULT_REPEAT ? " · 默认" : ""}`;
      row.append(node("td", file.name), node("td", kartName(file)), node("td", driverRace(file)),
        node("td", rhythm), node("td", raceTime(file.seconds)));
      const action = node("td"), button = node("button", launching === file ? "正在准备…" : "进入并观看", "ks-ai-watch") as HTMLButtonElement;
      button.type = "button"; button.disabled = Boolean(launching) || !readyController;
      button.dataset.aiWatch = driverKey(file.track, file.kart ?? 0, file.repeat, file);
      button.setAttribute("aria-label", `进入并观看 ${file.name} · ${kartName(file)}`);
      button.addEventListener("click", () => { void watchDriver(file); });
      action.append(button); row.append(action);
      body.append(row); previous = track;
    }
    table.append(head, body); scroll.append(table);
    const footer = node("div", `${last ? `上一场：${last.track} ${last.state}\n` : ""}${readyController ? "点击进入并观看，自动选图、选车并发车" : "登录并进入大厅后，即可一键观看"} · F8 切换手动`, "ks-ai-list-foot");
    const status = node("div", launchMessage, "ks-ai-launch-status"); status.hidden = !launchMessage;
    status.setAttribute("role", "status"); status.setAttribute("aria-live", "polite");
    box.replaceChildren(header, scroll, status, footer);
    return;
  }
  box.textContent = text;
}
function showIdle(): void {
  show(idleText(), enabled && driveMode === "ai" && !loading ? sortedDrivers() : undefined);
}
function idleText(): string {
  if (!enabled) return "自己开：由你控制车辆，正常保存个人成绩。F8 可切换 AI / 手动。";
  if (driveMode === "record") return `录制示范：下一场计时赛由你自己开，页面逐拍记下按键和车辆状态。\n` +
    `跑完后自动存进训练面板的“玩家示范”，成绩照常记入你的个人记录。${last ? `\n上一场：${last.state}` : ""}\n按 F8 停止录制。`;
  if (driveMode === "replay" && !imported) return "指法重放：先选择 JSON 文件，再点击“一键开始重放”。";
  if (driveMode === "replay" && imported) return `按键重放：${imported.name} · ${kartName(imported)} · #${imported.kart}\n` +
    `${imported.ticks.length} 拍 · ${imported.laps} 圈 · 飞宠 ${imported.flyingPet.equipped ? imported.flyingPet.itemId : "无"}` +
    ` · ${imported.problems.length ? "旧版指法（按按住状态重放）" : "标准指法"}${imported.warnings.length ? `\n注意：${imported.warnings.join("；")}` : ""}\n` +
    `${launchMessage || "点击“一键开始重放”，自动选择记录中的地图、车型和飞宠并发车。"}\n${last ? `上一场：${last.state}\n` : ""}按 F8 松手。`;
  if (loading) return `AI 司机：${loading}`;
  const list = sortedDrivers().map(file => `${file.name} · ${kartName(file)} · ${driverRace(file)} · ${driverHz(repeatOf(file))} Hz · ${raceTime(file.seconds)}`).join("\n");
  const before = last ? `上一场：${last.track} ${last.state}\n` : "";
  return `${before}可用 AI 司机（按地图分组，同图用时升序）\n${list}\n${launchMessage}\n按 F8 关掉 AI、自己开`;
}

/** Download the record the live server saved for the race that just finished. */
async function downloadLast(): Promise<void> {
  if (!last || exportBusy) return;
  exportBusy = true; exportMessage = "正在准备上一场指法…"; updateControls();
  try {
    let response: Response | undefined;
    for (let attempt = 0; attempt < 8; attempt++) {
      response = await fetch("/ai/race-export", { cache: "no-store" });
      if (response.ok) break;
      if (attempt < 7) await new Promise(resolve => setTimeout(resolve, 250));
    }
    if (!response?.ok) throw new Error(`服务器还没有保存这场指法（HTTP ${response?.status ?? "?"}）`);
    const blob = await response.blob();
    const name = response.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/)?.[1] || "kart-ai-trajectory.json";
    const url = URL.createObjectURL(blob), link = document.createElement("a");
    link.href = url; link.download = name;
    document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    exportMessage = `已开始下载：${name}`;
  } catch (error) {
    exportMessage = `导出失败：${error instanceof Error ? error.message : String(error)}`;
  } finally {
    exportBusy = false; updateControls();
  }
}

/** Launch through the game's Ready flow, with the exact catalog identity, not simulated clicks. */
async function watchDriver(file: DriverFile | Trajectory): Promise<void> {
  const replay = (file as any).mode === "replay" ? file as Trajectory : undefined;
  const model = replay ? undefined : file as DriverFile;
  if (launching || driveMode !== (replay ? "replay" : "ai") || !enabled || (replay && replay !== imported)) return;
  const previousDriver = pinnedDriver;
  const controller = readyController, host = controller?.host;
  const unavailable = () => !controller || controller.disposed || controller !== readyController || race ||
    host.shell.started || host.shell.current !== "Ready" || host.shell.isReadyStageOpening ||
    host.shell.modal || controller.readyModalBusy() || controller.multiplayer || controller.activeGarage || controller.activeHouse;
  if (unavailable()) {
    launchMessage = "请先回到大厅或计时赛准备界面，关闭其他窗口后再开始。"; updateControls(); showIdle(); return;
  }
  launching = file; launchMessage = `正在准备：${file.name} · ${kartName(file)}…`;
  updateControls(); showIdle();
  const previous = host.getSelection(), previousOptions = host.getReadyOptions();
  const previousProfile = replay ? host.getProfile() : undefined;
  const previousGroup = controller.activeRandomGroup;
  let changed = false;
  try {
    const library = host.getLibrary();
    const [tracks, garage] = await Promise.all([library.timeAttackTrackCatalog(), library.timeAttackGarageCatalog()]);
    if (unavailable()) throw new Error("游戏界面已变化，请回到大厅或计时赛准备界面重试。");
    const track = tracks.find((entry: any) => String(entry.id).toLowerCase() === file.track.toLowerCase());
    const kart = garage.karts.find((entry: any) => entry.itemId === (file.kart ?? 0) &&
      (file.kart ? true : entry.systemKey === "practiceKart"));
    if (!track) throw new Error(`找不到地图：${file.name}`);
    if (!kart) throw new Error(`找不到车型：${kartName(file)}`);
    if (!previous?.characterPath || !previous.characterItemId) throw new Error("角色尚未准备好，请登录后重试。");
    if (replay?.flyingPet.equipped && !garage.equipment.some((entry: any) =>
      entry.category === 52 && entry.itemId === replay.flyingPet.itemId))
      throw new Error(`找不到记录中的飞宠：${replay.flyingPet.itemId}`);
    const selection = { ...previous, mapPath: track.path, trackId: track.id,
      vehiclePath: kart.path, vehicleItemId: kart.itemId, vehicleSystemKey: kart.systemKey,
      story: undefined, ranked: undefined };
    const race = raceOf(model), speed = model?.speed ?? 7;
    // The Ready screen's `speed` is the legacy S7/S4 choice; the tier itself belongs in
    // `settingSpeed`. Writing a newer tier code into `speed` makes the old UI look for a
    // speed icon that does not exist and fail-close the whole Ready stage.
    const options = { ...previousOptions, speed: speed === 4 || speed === 6 ? 4 : 7, settingSpeed: speed,
      version: race.speedVersion, booster: model?.booster ?? (race.mode === "组队" ? 1 : 0), showGhost: false };
    controller.activeRandomGroup = undefined;
    controller.randomTrackSession.selectGroup(undefined);
    changed = true;
    if (replay) {
      const itemIds = { ...previousProfile.equipment.itemIds };
      if (replay.flyingPet.equipped) itemIds[52] = replay.flyingPet.itemId;
      else delete itemIds[52];
      host.setProfile({ ...previousProfile, equipment: { ...previousProfile.equipment, itemIds } });
    }
    // Pin before starting: the game can enter countdown before this await resolves.
    if (!replay) pinnedDriver = file as DriverFile;
    await controller.startRaceFromReady(selection, options);
    // The shared starter reports load errors itself and resolves; require a published race.
    if (!host.shell.started || host.shell.current === "Ready") throw new Error("比赛未能开始，请检查游戏提示后重试。");
    launchMessage = "";
  } catch (error) {
    if (!replay) pinnedDriver = previousDriver;
    if (changed && !host.shell.started && !controller.disposed) {
      host.setSelection(previous); host.setReadyOptions(previousOptions);
      if (replay) host.setProfile(previousProfile);
      controller.activeRandomGroup = previousGroup;
      controller.randomTrackSession.selectGroup(previousGroup?.id);
    }
    launchMessage = `进入失败：${error instanceof Error ? error.message : String(error)}`;
  } finally {
    launching = undefined; updateControls();
    if (!race) showIdle();
  }
}

/** Every Ready start uses the latest global appearance, regardless of driving mode. */
export async function aiStartRace(host: any, selection: any): Promise<void> {
  await startWithAppearance(host, selection);
}

/** A mode change never starts automation halfway through an existing race. */
function selectMode(mode: DriveMode): void {
  if (launching) return;
  if (mode === driveMode) { updateControls(); showIdle(); return; }
  if (race) leave(race.demo ? "已切换驾驶模式，示范录制已停止（这场没有跑完，不存入示范）" : "已切换驾驶模式，自动驾驶已松手；本场不计个人成绩");
  driveMode = mode;
  enabled = mode !== "manual";
  if (mode === "ai" || mode === "replay") lastAutoMode = mode;
  updateControls();
  showIdle();
}

function mountImport(): void {
  const style = document.createElement("style");
  style.textContent = `
    .ks-ai-import{position:fixed;right:12px;top:max(96px,calc(env(safe-area-inset-top) + 96px));z-index:2147483000;
      width:min(390px,calc(100vw - 24px));padding:12px;color:#e8eef5;background:rgba(16,24,35,.95);
      border:1px solid #405169;border-radius:12px;font:13px/1.5 'Microsoft YaHei',sans-serif;box-shadow:0 6px 24px #0005}
    .ks-drive-head{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:8px}
    .ks-ai-import button{font:inherit;cursor:pointer;border:1px solid #3c4b5e;border-radius:7px;padding:6px 10px;color:#d7e3f2;background:#202c3c}
    .ks-ai-import button:focus-visible{outline:2px solid #78b8ff;outline-offset:2px}
    .ks-ai-import button:disabled{opacity:.5;cursor:default}
    .ks-drive-files .ks-replay-start{margin-top:8px;background:#315d8d;border-color:#70b3ff;color:white}
    .ks-drive-modes{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:4px}
    .ks-drive-modes button{padding:7px 4px;white-space:nowrap}
    .ks-drive-modes button[aria-pressed=true]{background:#315d8d;border-color:#70b3ff;color:white}
    .ks-drive-result{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:10px;padding-top:9px;
      border-top:1px solid #2b3d54;color:#b1c0d2;font-size:12px}
    .ks-drive-result span{min-width:0;overflow-wrap:anywhere}
    .ks-drive-result[hidden]{display:none}
    .ks-drive-status{color:#b1c0d2;margin-top:9px;max-height:150px;overflow-y:auto;overflow-wrap:anywhere;font-size:12px;white-space:pre-wrap}
    .ks-drive-files{margin-top:10px}.ks-drive-files button{margin-right:6px}
    .ks-drive-key-setting{display:flex;align-items:center;gap:8px;margin-top:10px;color:#d7e3f2;cursor:pointer}
    .ks-drive-key-setting input{width:16px;height:16px;margin:0;accent-color:#70b3ff;cursor:pointer}
    .ks-drive-details[hidden],.ks-drive-files[hidden],.ks-drive-key-setting[hidden],.ks-ai-import button[hidden]{display:none}
    .ks-ai-race-screen .ks-ai-import{display:none}
    @media(max-width:600px){.ks-ai-import{top:76px;font-size:12px}}
  `;
  document.head.appendChild(style);
  const controls = document.createElement("div"); controls.className = "ks-ai-import";
  controls.setAttribute("aria-label", "驾驶模式");
  const heading = document.createElement("div"); heading.className = "ks-drive-head";
  const title = document.createElement("b"); title.textContent = "驾驶模式";
  const toggle = document.createElement("button"); toggle.type = "button";
  heading.append(title, toggle);
  const modes = document.createElement("div"); modes.className = "ks-drive-modes";
  modes.setAttribute("role", "group"); modes.setAttribute("aria-label", "选择驾驶方式");
  const buttons = new Map<DriveMode, HTMLButtonElement>();
  for (const [mode, label] of [["ai", "AI 开"], ["replay", "指法重放"], ["record", "录制示范"], ["manual", "自己开"]] as const) {
    const button = document.createElement("button"); button.type = "button"; button.textContent = label;
    button.dataset.driveMode = mode; button.addEventListener("click", () => { importError = ""; selectMode(mode); });
    modes.appendChild(button); buttons.set(mode, button);
  }
  const result = document.createElement("div"); result.className = "ks-drive-result";
  const resultText = document.createElement("span");
  const exportLast = document.createElement("button");
  exportLast.type = "button"; exportLast.textContent = "导出上一场指法 · JSON"; exportLast.dataset.exportLast = "";
  exportLast.addEventListener("click", () => { void downloadLast(); });
  result.append(resultText, exportLast);
  const details = document.createElement("div"); details.className = "ks-drive-details";
  const keySetting = document.createElement("label"); keySetting.className = "ks-drive-key-setting";
  const keyCheckbox = document.createElement("input"); keyCheckbox.type = "checkbox"; keyCheckbox.checked = keysVisible;
  keyCheckbox.dataset.showKeys = ""; keyCheckbox.setAttribute("role", "switch");
  const keyLabel = document.createElement("span"); keyLabel.textContent = "显示键位";
  keySetting.append(keyCheckbox, keyLabel);
  keyCheckbox.addEventListener("change", () => {
    keysVisible = keyCheckbox.checked;
    try { localStorage.setItem("kart.live.showKeys", keysVisible ? "1" : "0"); } catch { /* Session choice still applies. */ }
    showKeys(race?.held);
  });
  const files = document.createElement("div"); files.className = "ks-drive-files";
  const pick = document.createElement("button"), clear = document.createElement("button"), start = document.createElement("button"), status = document.createElement("div");
  const input = document.createElement("input");
  pick.type = clear.type = "button"; pick.textContent = "选择指法 JSON"; clear.textContent = "清除文件";
  start.type = "button"; start.className = "ks-replay-start"; start.dataset.replayStart = "";
  input.type = "file"; input.accept = ".json,application/json"; input.hidden = true;
  input.setAttribute("aria-label", "导入逐 tick 按键 JSON");
  status.className = "ks-drive-status"; status.setAttribute("role", "status");
  files.append(pick, clear, start); details.append(keySetting, files, status);
  let collapsed = false, importError = "";
  updateControls = () => {
    for (const [mode, button] of buttons) button.setAttribute("aria-pressed", String(mode === driveMode));
    for (const button of buttons.values()) button.disabled = Boolean(launching);
    details.hidden = collapsed; files.hidden = driveMode !== "replay";
    keySetting.hidden = driveMode === "manual"; keyCheckbox.checked = keysVisible;
    const finished = Boolean(last) && !race && !launching;
    result.hidden = !finished;
    if (finished) {
      const ms = Number(last.ms);
      resultText.textContent = exportMessage || `上一场：${Number.isFinite(ms) ? seconds(ms) : last.state}`;
      exportLast.disabled = exportBusy;
      exportLast.textContent = exportBusy ? "正在准备…" : "导出上一场指法 · JSON";
    }
    clear.hidden = !imported; pick.disabled = clear.disabled = Boolean(race || launching);
    start.hidden = !imported; start.disabled = !imported || Boolean(race || launching);
    start.textContent = launching ? "正在准备…" : "一键开始重放";
    toggle.textContent = collapsed ? "展开" : "收起";
    toggle.setAttribute("aria-expanded", String(!collapsed));
    status.textContent = importError || (driveMode === "manual" ? "方向键驾驶，Shift 漂移，Ctrl 氮气，Space 超越。个人成绩与回放正常保存。"
      : driveMode === "record" ? "你自己开，页面把每一拍的按键和车辆状态记下来。进入计时赛准备界面，选好地图和车，照常发车即可；跑到终点后自动存进训练面板的“玩家示范”，可以和 AI 逐弯对比。\n录制时页面按训练环境的节奏走（每拍 16 毫秒），并关掉“自动前进”和“氮气连喷”；成绩照常记入个人记录。按 F8 停止录制。"
      : driveMode === "ai" ? `${launchMessage || loading || `已准备 ${drivers.size} 个 AI 司机。点击左下角“进入并观看”，自动选图、选车并开始计时赛。`}\nAI 从下一场发车接管；按 F8 随时松手。本场由 AI 开过则不计个人成绩。`
      : imported ? `已载入：${imported.name} / ${imported.track} / k${imported.kart} / ${imported.laps} 圈 / 飞宠 ${imported.flyingPet.equipped ? imported.flyingPet.itemId : "无"}。\n${launchMessage || "点击“一键开始重放”，自动选图、选车并开始计时赛。"}${imported.environment ? "" : "旧记录无车辆参数，将检查起步状态和轨迹偏差。"}`
      : "选择本地逐 tick 指法 JSON，导入后可一键开始重放。未导入文件时不会自动驾驶。");
  };
  toggle.addEventListener("click", () => { collapsed = !collapsed; updateControls(); });
  start.addEventListener("click", () => { if (imported) { importError = ""; void watchDriver(imported); } });
  pick.addEventListener("click", () => { if (!race && !launching) input.click(); });
  input.addEventListener("change", async () => {
    const file = input.files?.[0];
    if (!file || race || launching) return;
    try {
      if (!/\.json$/i.test(file.name) || /[<>:"/\\|?*\x00-\x1f]/.test(file.name) || /[. ]$/.test(file.name) ||
          /^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(file.name)) throw new Error("文件名不合法，请选择有效的 .json 文件。");
      if (file.size > 32 * 1024 * 1024) throw new Error("JSON 不能超过 32 MB。");
      const recording = parseTrajectory(JSON.parse(await file.text()));
      if (race || launching) throw new Error("请先结束当前比赛或等待准备完成，再导入记录。");
      imported = recording; last = undefined; importError = ""; launchMessage = "";
      exportMessage = "";
      selectMode("replay");
    } catch (error) { importError = "导入失败：" + (error instanceof Error ? error.message : String(error)); updateControls(); }
    finally { input.value = ""; }
  });
  clear.addEventListener("click", () => {
    if (race || launching) return;
    imported = undefined; importError = ""; launchMessage = ""; updateControls(); showIdle();
  });
  controls.append(heading, modes, result, input, details); document.body.appendChild(controls); updateControls();
}

/** Restore the overlays only after Ready is shown, not when the driver lets go. */
export function aiReadyShown(controller?: any): void {
  if (typeof document === "undefined") return;
  if (controller) readyController = controller;
  void refreshKeyStyle();
  if (race) leave(race.demo ? "已返回准备界面，示范录制已停止（这场没有跑完，不存入示范）" : "已返回准备界面，AI 已松手（不计个人成绩）");
  showKeys();
  shown = "";
  showIdle();
  document.documentElement.classList.remove("ks-ai-race-screen");
  updateControls();
}

// ---- driver files ----
async function loadDrivers(): Promise<void> {
  try {
    const list: { id?: string; track: string }[] = await (await fetch("/ai/drivers", { cache: "no-store" })).json();
    for (const { id, track } of list) {
      const file: DriverFile = await (await fetch(`/ai/driver/${encodeURIComponent(id ?? track)}.json`, { cache: "no-store" })).json();
      file.repeat = repeatOf(file);
      new Policy(file);  // throws on a damaged file
      drivers.set(driverKey(file.track, file.kart ?? 0, file.repeat, file), file);
    }
    loading = drivers.size ? "" : "还没有做好的 AI 司机（先执行 python webclone\\live\\live.py driver 图）";
  } catch (error) {
    loading = `读 AI 司机失败：${error instanceof Error ? error.message : error}`;
  }
  updateControls();
  if (!race) showIdle();
}

// ---- one race ----
function row(v: any, action: number): number[] {
  const p = v.body.position, u = v.body.linearVelocity;
  return [p.x, p.y, p.z, u.x, u.y, u.z, v.state.boostGauge, v.state.nitro, v.runtime.physicsState, v.runtime.animationSlot, action];
}

// The page keeps these as 32-bit floats, training as doubles; the physics rounds them to 32 bits where it uses
// them (src/driving/wheel-probe.ts), so the same 32-bit number is the same kart.
const SINGLE = new Set(["wheelPosition"]);

function tuningDifferences(file: { tuning?: Record<string, number | boolean> }, v: any): string[] {
  const differing: string[] = [];
  for (const [name, value] of Object.entries(file.tuning ?? {})) {
    const here = v.tuning?.[name];
    const same = typeof value !== "number" ? here === value
      : typeof here === "number" && (SINGLE.has(name) ? Math.fround(here) === Math.fround(value)
        : Math.abs(here - value) <= 1e-9 * Math.max(1, Math.abs(value)));
    if (!same) differing.push(name);
  }
  return differing;
}

/** The kart of the last race the driver took, as the game has it (the self-test prints it). */
let kart: Rules | undefined;

/** The box the game sized from the kart model, and the lengths of the model's transform clips. */
function pageRules(host: any, v: any): Rules {
  const { rawHalfWidth, rawHalfLength, scaleX, scaleY, rawHeight } = v.collisionShape;
  const clipMs: Record<string, number> = {};
  ((host.kartView?.animation?.clips ?? []) as any[]).forEach((clip, state) => { if (clip) clipMs[state] = clip.maximum; });
  const { autoChargeLowSpeed, transformTime, isTransformAutoCharge } = host.kartView.visualConfig;
  return { shape: { rawHalfWidth, rawHalfLength, scaleX, scaleY, rawHeight }, clipMs,
    visual: { autoChargeLowSpeed, transformTime, isTransformAutoCharge } };
}

function ruleDifferences(trained: Rules, page: Rules): string[] {
  const differing: string[] = [];
  if (Object.entries(trained.shape).some(([name, value]) => (page.shape as any)[name] !== value)) differing.push("车身尺寸");
  if (Object.keys(trained.clipMs).length !== Object.keys(page.clipMs).length ||
      Object.entries(trained.clipMs).some(([state, ms]) => page.clipMs[state] !== ms)) differing.push("变形动画的时长");
  if (trained.visual && Object.entries(trained.visual).some(([name, value]) => (page.visual as any)?.[name] !== value))
    differing.push("变形触发配置");
  return differing;
}

function begin(host: any, lifecycle: any, file: DriverFile | Trajectory, nowMs: number): Race {
  const v = host.getPhysics(), track = host.getTrack();
  const notes: string[] = [];
  const replay = (file as any).mode === "replay" ? file as Trajectory : undefined;
  if (String(track.data.trackId).toLowerCase() !== file.track.toLowerCase() || selectedKart(host) !== (file.kart ?? 0))
    throw new Error(`按键记录需要赛道 ${file.track}、车型 #${file.kart ?? 0}，请返回准备界面选择后按 F8 打开`);
  if (replay) {
    const pet = Number(host.userProfile?.equipment?.itemIds?.[52] ?? 0);
    if (pet !== (replay.flyingPet.itemId ?? 0)) throw new Error(`飞宠不匹配：记录需要 ${replay.flyingPet.equipped ? replay.flyingPet.itemId : "无飞宠"}`);
    if (!replay.environment) notes.push("旧记录没有车辆参数，重放将监测轨迹偏差");
  }
  const model = replay ? undefined : file as DriverFile;
  if (model && model.driverVersion !== 8) throw new Error("AI 司机使用旧版训练环境，请在训练面板点“更新所有未更新司机”后刷新本页面");
  const differing = tuningDifferences(replay?.environment ?? model ?? {}, v);
  if (differing.length) throw new Error(replay
    ? `车辆参数和按键记录不一致（${differing.slice(0, 3).join("、")}），请使用录制时的车辆配置`
    : model?.build
      ? `车辆参数和 AI 基准不一致（${differing.slice(0, 3).join("、")}），AI 未接管：这个司机是带改装训练的（${model.buildLabel ?? model.build}），请先在车库把这辆车改成同样的改装`
      : `车辆参数和 AI 基准不一致（${differing.slice(0, 3).join("、")}），AI 未接管，请在训练面板点“更新所有未更新司机”后刷新本页面；如果这辆车在车库里改装过，请在训练面板选车时填上同样的改装再训练`);
  if (track.data.lapTarget !== file.laps) throw new Error(`圈数和${replay ? "按键记录" : "AI 基准"}不一致：网页 ${track.data.lapTarget} 圈、需要 ${file.laps} 圈`);
  kart = pageRules(host, v);
  if (model && (!model.rules?.visual || !model.tuning || !model.profileDigest)) throw new Error("AI 司机缺少实车资源配置，请在训练面板点“更新所有未更新司机”后刷新本页面");
  const rulesToCheck = replay?.environment?.rules ?? model?.rules;
  if (rulesToCheck) {
    const rules = ruleDifferences(rulesToCheck, kart);
    if (rules.length) throw new Error(replay
      ? `车辆资源和按键记录不一致（${rules.join("、")}），请使用录制时的游戏版本和车辆配置`
      : `车辆资源和 AI 基准不一致（${rules.join("、")}），AI 未接管，请在训练面板点“更新所有未更新司机”后刷新本页面`);
  }
  // Options of the touch layout that change what a key press does; the training environment has neither.
  if (host.autoForward?.enabled) { host.autoForward.setEnabled(false); notes.push("已关掉“自动前进”"); }
  if (host.nitroSeamless && host.nitroSeamless.mode !== "off") { host.nitroSeamless.setMode("off"); notes.push("已关掉“氮气连喷”"); }
  // 双喷: a recording is replayed under the rule it was driven with: the AI 榜's (only the file's own booster-key
  // taps arm the dual booster) or the automatic one. A driver keeps the player's setting, and the export names it.
  const playerDualBoost = !!v.dualBoostAuto;
  let restoreDualBoost: (() => void) | undefined;
  if (replay && replay.dualBoostAuto !== playerDualBoost && typeof v.setDualBoostAuto === "function") {
    v.setDualBoostAuto(replay.dualBoostAuto, selectedKart(host));
    restoreDualBoost = () => v.setDualBoostAuto(playerDualBoost, selectedKart(host));
    notes.push(replay.dualBoostAuto ? "这份指法依赖自动双喷，本场按开着自动双喷重放" : "这份指法按 AI 榜的规则记录，本场关闭自动双喷重放");
  }
  // Keys the player was holding are let go, so the driver starts from nothing pressed like in training.
  host.input.cancelGameplayInput();
  exportMessage = "";
  clock.hold(file.tickMs, () => { if (race && !race.host.paused && ++race.idle > 120) leave("比赛中断，AI 已松手"); }, nowMs);
  const driver = replay ? new TrajectoryDriver(replay) : new Driver(new Policy(model!),
    new Observer(track.surface, buildLiveTrack(track.data.sections, track.surface, track.data.trackId, track.data.firstSection),
      model!.obsDim, file.laps, model!.finishDriftGuard === true));
  return { host, lifecycle, startAtMs: lifecycle.startAtMs, file, driver, replay,
    environment: { tuning: { ...v.tuning }, rules: kart }, v, dualBoostAuto: !!v.dualBoostAuto, restoreDualBoost,
    held: {}, pending: false, trace: [], tickKeys: [], tickEdges: [], pendingEdges: [], keyChanges: [], keyFlips: 0, start: [], state: "countdown", idle: 0, notes,
    metadata: { trackId: String(track.data.trackId ?? ""), trackName: String(track.data.trackName ?? track.data.name ?? track.data.trackId ?? ""),
      kart: { itemId: selectedKart(host), name: file.kartName ?? kartName(file) },
      flyingPet: (() => { const id = Number(host.userProfile?.equipment?.itemIds?.[52] ?? 0); return { equipped: id > 0, itemId: id > 0 ? id : null }; })(),
      laps: track.data.lapTarget, tickMs: file.tickMs, repeat: repeatOf(file),
      mode: model?.mode ?? "个人", speedVersion: model?.speedVersion ?? "国服", speedTier: model?.speedTier ?? "标准",
      ...(model?.build ? { build: model.build } : {}),
      // 禁止 Link: the export says the keys were pressed under the Link guard (指法标准, race.noLink).
      ...(model?.noLink ? { noLink: true } : {}),
      speed: model?.speed ?? 7, booster: model?.booster ?? (model?.mode === "组队" ? 1 : 0) } };
}

/** 录制示范: the same start as a driver's race (the held clock, the middle start slot), with the player at the wheel. */
function beginDemo(host: any, lifecycle: any, nowMs: number): Race {
  const v = host.getPhysics(), track = host.getTrack();
  const notes: string[] = [];
  const trackId = String(track.data.trackId ?? ""), kartId = selectedKart(host);
  const options = host.getReadyOptions?.() ?? {};
  const speed = Number(options.settingSpeed ?? options.speed ?? 7), speedVersion = String(options.version ?? "国服");
  const booster = Number(options.booster ?? 0);
  const known = [...drivers.values()].find(file => (file.kart ?? 0) === kartId)?.kartName;
  const file: DemoFile = { mode: "record", track: trackId, kart: kartId, laps: track.data.lapTarget, tickMs: 16, repeat: 1,
    name: String(track.data.trackName ?? track.data.name ?? trackId), kartName: known ?? (kartId ? `车型 #${kartId}` : "练习用卡丁车 V1") };
  kart = pageRules(host, v);
  // Options of the touch layout that change what a key press does: a 指法 file cannot say they were on.
  if (host.autoForward?.enabled) { host.autoForward.setEnabled(false); notes.push("已关掉“自动前进”"); }
  if (host.nitroSeamless && host.nitroSeamless.mode !== "off") { host.nitroSeamless.setMode("off"); notes.push("已关掉“氮气连喷”"); }
  // Keys held from the menu are let go: every press from here on is seen and written down.
  host.input.cancelGameplayInput();
  /*======
   * 中文：录制严格按 16 ms 整拍推进：屏蔽带时间戳输入的 1 ms replayBefore 循环，
   *      否则一次按键会被拆到 15 ms + 1 ms 两拍，导出的指法无法在确定性 16 ms 重放中逐帧一致。
   * EN: Keep demo recording on strict 16 ms whole ticks: hide timed input so the game's 1 ms replayBefore
   *     loop cannot split one key press across 15 ms + 1 ms ticks, which would break deterministic 16 ms replay.
   *======*/
  Object.defineProperty(host.input, "hasTimedInput", { configurable: true, get: () => false });
  exportMessage = "";
  clock.hold(file.tickMs, () => { if (race && !race.host.paused && ++race.idle > 120) leave("比赛中断，示范录制已停止"); }, nowMs);
  return { host, lifecycle, startAtMs: lifecycle.startAtMs, file, driver: new DemoDriver(), demo: true,
    environment: { tuning: { ...v.tuning }, rules: kart }, v, dualBoostAuto: !!v.dualBoostAuto,
    held: {}, pending: false, trace: [], tickKeys: [], tickEdges: [], pendingEdges: [], keyChanges: [], keyFlips: 0, start: [], state: "countdown", idle: 0, notes,
    metadata: { trackId, trackName: file.name, kart: { itemId: kartId, name: file.kartName },
      flyingPet: (() => { const id = Number(host.userProfile?.equipment?.itemIds?.[52] ?? 0); return { equipped: id > 0, itemId: id > 0 ? id : null }; })(),
      laps: track.data.lapTarget, tickMs: file.tickMs, repeat: file.repeat,
      mode: booster ? "组队" : "个人", speedVersion, ...(speedVersion === "国服" && speed === 7 ? { speedTier: "标准" } : {}), speed, booster } };
}

/** 录制示范: writes down what the player's keys do to the coming tick. Nothing is pressed and nothing is taken away. */
function capture(current: Race, first: boolean): void {
  const input = current.host.input;
  /*======
   * 中文：文件从“无按键”起步，倒计时里一直按住的键在第 1 拍记为按下；起步喷完全由游戏原生的 GO±100 ms
   *      窗口内 forward-up 时机决定，钩子不清理也不补发，保留起步 timing 技巧要素。浏览器抖动时同一条
   *      待处理输入记录可能被多帧看到，只输出真正改变按住状态的边沿，否则重放会把同一次按下派发两次而偏离。
   * EN: A file starts from nothing pressed, so a key held through the countdown is written as a press on tick 0;
   *     the start boost is left entirely to the game's native GO±100 ms forward-up window, with no clearing or
   *     granting by the hook, so the start-timing skill is preserved. Browser stutter can expose the same pending
   *     input record on several frames: emit only edges that actually change a key's held state, otherwise replay
   *     dispatches the same press twice and diverges.
   *======*/
  const edges = playerEdges(input, first).filter(edge => {
    const key = EDGE_KEY[edge.action];
    if (!key) return true;
    if (!!current.held[key] === !!edge.down) return false;
    current.held[key] = !!edge.down;
    return true;
  });
  current.pendingEdges = edges;
  recordKeyChange(current);
  showKeys(current.held);
  current.driver.action = actionOf(Object.fromEntries(KEYS.map(([name]) => [name, !!current.held[name]])) as unknown as DriverKeys);
}

function recordKeyChange(current: Race): void {
  let flips = 0;
  KEYS.forEach(([name], index) => {
    if ((current.keySignature?.[index] ?? "0") !== (current.held[name] ? "1" : "0")) flips++;
  });
  const signature = KEYS.map(([name]) => current.held[name] ? "1" : "0").join("");
  if (signature === current.keySignature) return;
  current.keySignature = signature;
  current.keyFlips += flips;
  const tick = Math.max(0, current.driver.ticks - 1);
  current.keyChanges.push({ tick, timeMs: tick * current.file.tickMs, keys: { ...current.held } });
}

function press(current: Race, keys: DriverKeys | undefined, edges?: ReplayEdge[]): void {
  const input = current.host.input;
  if (!input.isEnabled) return;
  if (edges) {
    for (const edge of edges) {
      input.setTouchAction(edge.action, edge.down);
      // A standard file may also carry the game's other driving actions (6 reorder items, 11 reset): they are
      // dispatched like any key, and are not among the seven held keys the page shows.
      const key = EDGE_KEY[edge.action];
      if (key) current.held[key] = edge.down;
    }
    current.pendingEdges = edges.map(edge => ({ action: edge.action, down: edge.down }));
    recordKeyChange(current);
    showKeys(current.held);
    return;
  }
  // Held keys become key events here, in the KEYS order: the events the export records for this tick.
  current.pendingEdges = keys ? edgesBetween(current.held, keys) : [];
  for (const [name, action] of KEYS) {
    const want = !!keys?.[name];
    if (want !== !!current.held[name]) { input.setTouchAction(action, want); current.held[name] = want; }
  }
  if (keys) recordKeyChange(current);
  showKeys(current.held);
}

/** The player's own driving keys do not reach the kart while the driver has it (other keys do). */
function dropPlayerKeys(input: any): void {
  const records: any[] = input.records;
  if (!records.some(record => "code" in record)) return;
  for (let i = records.length - 1; i >= 0; i--) {
    const record = records[i];
    if (!("code" in record)) continue;
    const actions: number[] = input.resolveActions(record.code, input.keyMap);
    if (actions.some(action => DRIVING.has(action))) { records.splice(i, 1); input.keyboardRecordCount = Math.max(0, input.keyboardRecordCount - 1); }
  }
}

function leave(why: string, ms = 0): void {
  const current = race;
  if (!current) return;
  race = undefined;
  /*======
   * 中文：录制结束后还原输入队列的 hasTimedInput getter，不影响后续自己开/ replay 的计时输入。
   * EN: Restore the input queue's hasTimedInput getter when leaving a recorded demo, so later manual/replay races keep timed input.
   *======*/
  if (current.demo && current.host.input) delete current.host.input.hasTimedInput;
  current.host.drivingInput.mode = "player";
  // A driver's keys are let go; the player's own keys are theirs and stay as they are.
  if (!current.demo) try { press(current, undefined); } catch { /* the race is gone */ }
  try { current.restoreDualBoost?.(); } catch { /* the race is gone */ }
  showKeys();
  clock.release();
  const repeat = repeatOf(current.file);
  const timing = { tickMs: current.file.tickMs, tickHz: 1000 / current.file.tickMs, repeat,
    decisionMs: current.file.tickMs * repeat, decisionHz: 1000 / (current.file.tickMs * repeat),
    actionGranularity: "per-physics-tick",
    decisions: current.driver instanceof Driver ? current.driver.decisions : undefined,
    keyChanges: current.keyChanges.length, keyFlips: current.keyFlips };
  if (current.replay) {
    const summary = `按键重放 ${current.trace.length}/${current.replay.ticks.length} 拍`;
    why += `；${summary}；${current.firstDifference ?? (current.replay.start ? "已播放部分未检测到轨迹偏差" : "这份指法只有按键事件，没有可核对的车辆状态")}`;
  }
  // A 指法标准 file (FINGERING_STANDARD.md): the race it was driven in and every tick's ordered key events are
  // the core; held keys, the trainer's action id and the kart's state are diagnostic extensions.
  const raced = current.metadata, built = (raced as { build?: string }).build;
  // 录制示范: race.drivenBy says the player drove; the live server keeps a finished one in the panel's 玩家示范.
  last = { format: "kart-ai-live-trajectory-v1", source: "web-live", exportedAt: new Date().toISOString(),
    conversion: { sourceConfiguration: standardConfiguration({ trackId: raced.trackId, kart: raced.kart.itemId,
      region: raced.speedVersion, speed: raced.speed, booster: raced.booster, startSlot: 0 }) },
    environment: current.environment, playback: current.replay ? { firstDifference: current.firstDifference ?? null, expectedTicks: current.replay.ticks.length } : undefined,
    // dualBoostAuto true: the kart armed its dual boosters by itself and the file has no key presses for them. The
    // game's AI 榜 turns that off; the panel writes the taps into such a file before it hands it out (指法标准, 双喷).
    race: { ...current.metadata, ...(current.demo ? { drivenBy: "player" } : {}), dualBoostAuto: current.dualBoostAuto, state: why, raceMs: ms, ticks: current.trace.length,
      // The garage build (改装) travels as race.build; the game's AI 榜 drives stock karts only.
      notes: built ? [...current.notes, `用改装后的车辆跑出（改装码 ${built}）：游戏的 AI 榜只用原厂车，上榜后走线和成绩会不同`] : current.notes }, timing,
    keyChanges: current.keyChanges,
    keys: { order: KEYS.map(([name]) => name), labels: { up: "前进", down: "刹车/后退", left: "左转", right: "右转", drift: "漂移", boost: "加速器", exceed: "超越" } },
    ticks: current.trace.map((state, tick) => ({ tick, timeMs: tick * timing.tickMs, action: state[10], keys: current.tickKeys[tick] ?? {}, state,
      edges: current.tickEdges[tick] ?? [] })),
    track: current.file.name, state: why, ms, tickCount: current.trace.length, trace: current.trace, start: current.start, notes: current.notes };
  if (current.trace.length) void fetch("/ai/race-export", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(last) })
    .then(async response => {
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      console.info(`AI trajectory export saved (${current.trace.length} ticks)`);
      if (!current.demo) return;
      // The server says whether the demonstration went into the panel's library (a finished race) and under which name.
      const saved = await response.json().catch(() => undefined);
      if (saved?.demo) { exportMessage = `示范已存入训练面板：${saved.demo}`; updateControls(); }
    })
    .catch(error => console.warn("AI trajectory export failed:", error));
  updateControls();
  showIdle();
}

function raceMatches(file: DriverFile, options?: any): boolean {
  if (!options) return true;
  const speed = Number(options.settingSpeed ?? options.speed ?? 7);
  const version = String(options.version ?? "国服");
  const booster = Number(options.booster ?? 0);
  const fileBooster = Number(file.booster ?? ((file.mode ?? "个人") === "组队" ? 1 : 0));
  return Number(file.speed ?? 7) === speed && (file.speedVersion ?? "国服") === version && fileBooster === booster;
}

function driverFor(trackId: string, kartId: number, options?: any, v?: any): DriverFile | undefined {
  const matches = (file: DriverFile) => file.track.toLowerCase() === trackId.toLowerCase()
    && (file.kart ?? 0) === kartId && raceMatches(file, options);
  if (pinnedDriver && matches(pinnedDriver)) return pinnedDriver;
  const preferred = (repeat: number) => {
    const file = drivers.get(driverKey(trackId, kartId, repeat));
    return file && raceMatches(file, options) ? file : undefined;
  };
  // One kart can have a driver per garage build. The stock driver keeps its old precedence while the page's
  // kart is the kart it was timed on; otherwise the driver trained on the kart as the garage has it now wins.
  const fits = (file: DriverFile) => !v || !file.tuning || !tuningDifferences(file, v).length;
  const stock = preferred(2) || preferred(4);
  if (stock && fits(stock)) return stock;
  // 禁止 Link drivers are their own family: without a pinned choice an ordinary driver goes first when there is one.
  const found = [...drivers.values()].filter(matches).sort((a, b) => Number(!!a.noLink) - Number(!!b.noLink));
  return found.find(fits) || stock || found[0];
}

function beforeInput(stage: any, nowMs: number): void {
  const host = stage.host, lifecycle = host.session.lifecycle, phase: number = lifecycle.phase;
  if (typeof document !== "undefined" && (phase === COUNTDOWN || phase === RACING))
    document.documentElement.classList.add("ks-ai-race-screen");
  if (race && (race.lifecycle !== lifecycle || race.startAtMs !== lifecycle.startAtMs)) leave("换了一场比赛，AI 已松手");
  if (!race) {
    // A race is taken from its countdown only, once.
    if (phase !== COUNTDOWN || (seenLifecycle === lifecycle && seenStartAtMs === lifecycle.startAtMs)) return;
    seenLifecycle = lifecycle; seenStartAtMs = lifecycle.startAtMs;
    if (!enabled) return;
    const id = String(host.getTrack().data.trackId ?? "");
    const kartId = selectedKart(host);
    const file = driveMode === "record" ? undefined : driveMode === "replay" ? imported
      : driverFor(id, kartId, host.getReadyOptions?.(), host.getPhysics?.());
    if (driveMode === "replay" && !file) { showIdle(); return; }
    if (driveMode !== "record" && !file) {
      show(`AI 司机：${loading || `这张图（${id}）没有当前车型（${kartId || "练习用卡丁车 V1"}）的 AI 司机`}，这场你自己开`);
      return;
    }
    race = file ? begin(host, lifecycle, file, nowMs) : beginDemo(host, lifecycle, nowMs);
    // Drivers, replays and recorded demonstrations all use v1 drift rules.
    host.drivingInput.mode = "ai-v1";
    updateControls();
    showKeys(race.held);
    // A race the player drove themselves stays theirs: only a driver's or a replay's race is kept out of the records.
    if (!race.demo) touched = { lifecycle, startAtMs: lifecycle.startAtMs };
    if (typeof document !== "undefined") document.documentElement.classList.add("ks-ai-race-screen");
  }
  const current = race, v = host.getPhysics(), { driver, file } = current;
  current.idle = 0;
  if (!current.demo) dropPlayerKeys(host.input);
  else if (host.input?.records) {
    /*======
     * 中文：录制示范按整拍 16 ms 推进：去掉按键记录的 DOM 时间戳，避免游戏进入 1 ms 的 replayBefore 循环
     *      把一次按键拆到 15 ms + 1 ms 两拍里，导致导出的指法无法在确定性 16 ms 重放中逐帧一致。
     * EN: Strip DOM timestamps from pending records during demo recording so the game cannot enter the 1 ms
     *     replayBefore loop and split a press across 15 ms + 1 ms ticks, which would break deterministic replay.
     *======*/
    for (const record of host.input.records) if ("atMs" in record) delete (record as any).atMs;
  }
  const head = current.demo ? `录制示范：${file.name} · ${kartName(file)}`
    : current.replay ? `按键重放：${file.name} · ${kartName(file)}` : `AI 司机：${file.name} · ${kartName(file)}（基准成绩 ${seconds((file as DriverFile).seconds * 1000)}）`, notes = current.notes.length ? `\n注意：${current.notes.join("；")}` : "";
  if (phase === COUNTDOWN) {
    /*======
     * 中文：倒计时不干预起步喷：GO 前 ±100 ms 内提前点燃并按原生规则烧掉时长是游戏本身的行为，
     *      手动、重放、AI 与示范录制一视同仁，避免抹掉起步 timing 技巧。
     * EN: Leave the start boost untouched during countdown: igniting inside the GO±100 ms window and burning
     *     part of its duration is native game behavior for manual, replay, AI and demo recording alike, so the
     *     start-timing skill is not erased.
     *======*/
    current.nowMs = nowMs;
    // One step has to land exactly on the start instant: the 7 s countdown is not a whole number of steps.
    const rest = (lifecycle.startAtMs - nowMs) % file.tickMs;
    if (rest > 0) clock.stretchNext(rest);
    // Training settles the kart for 30 fixed ticks (the first with no elapsed time), then starts.
    // The page's 7 s countdown must not advance physics beyond that, or the suspension's residual
    // velocity differs by a few millionths and the policy eventually makes another decision.
    const warmupAt = lifecycle.startAtMs - (Math.round(START_OBSTACLE_PHASE_MS / file.tickMs) + 1) * file.tickMs;
    if (!current.warmupStarted) {
      v.synchronizeClock(nowMs);
      if (nowMs >= warmupAt) current.warmupStarted = true;
    }
    show(current.demo ? `${head}\n倒计时结束后由你开车，全程录制（按 F8 停止录制）${notes}` : `${head}\n倒计时结束后 AI 开车（按 F8 改成自己开）${notes}`);
    return;
  }
  // A frame in which the page clock stood still (the display refreshes faster than the steps): no physics step came
  // before it and none follows, so there is nothing to look at and nothing to press.
  if (phase === RACING && nowMs === current.nowMs) return;
  /*======
   * 中文：浏览器抖动产生的不足一拍的帧不单独记一拍：等到完整 16 ms 再入拍，避免录制出 1 ms 的幽灵拍。
   * EN: Do not record browser stutter frames shorter than one tick; wait for a full 16 ms step so no 1 ms ghost
   *     ticks are written into the exported trajectory.
   *======*/
  if (current.demo && current.captureMs !== undefined && nowMs - current.captureMs < file.tickMs) return;
  current.nowMs = nowMs;
  if (current.pending) {
    current.pending = false;
    driver.afterTick(v);
    current.trace.push(row(v, driver.action));
    current.tickKeys.push(Object.fromEntries(KEYS.map(([name]) => [name, !!current.held[name]])));
    current.tickEdges.push(current.pendingEdges); current.pendingEdges = [];
    // A file with key events only (the standard core) has no recorded kart state to compare this run with.
    const expected = current.replay?.ticks[current.trace.length - 1]?.state;
    if (expected && !current.firstDifference) {
      const i = current.trace.length - 1;
      const difference = trajectoryDifference(current.trace[i]!, expected);
      if (difference) { current.firstDifference = `第 ${i + 1} 拍开始偏离：${difference}`; current.notes.push(current.firstDifference); }
    }
  }
  if (phase !== RACING) {
    const ms: number = lifecycle.finishElapsedMs;
    // The page's race clock is at 0 on the tick of the start instant, training's at 16 ms: one tick less here.
    if (current.demo) {
      leave(lifecycle.finishAtMs ? `示范录制完成：${seconds(ms)}（成绩照常记入你的个人记录）` : "比赛结束，示范没有跑完（不存入示范）", lifecycle.finishAtMs ? ms : 0);
      return;
    }
    const expected = current.replay ? current.replay.raceMs : Math.round((file as DriverFile).seconds * 1000) - file.tickMs;
    const same = current.replay
      ? !current.replay.timed ? "" : ms === expected ? "，用时与原记录一致" : `，原记录用时 ${seconds(expected)}`
      : ms === expected ? "，和训练时一模一样，网页的表比训练端少记一拍"
      : `，和训练时不完全一样（照训练时的跑法应是 ${seconds(expected)}）`;
    leave(lifecycle.finishAtMs ? `${current.replay ? "按键重放" : "AI"}跑完：${seconds(ms)}${same}（不记入你的成绩）` : "比赛结束", ms);
    return;
  }
  if (host.shell.halted) return;
  const first = current.state === "countdown";
  if (first) {
    /*======
     * 中文：GO 前已点燃起步喷的录制（GO 快照 physicsState=1）在回放侧按记录还原剩余时长，
     *      而不是抹掉快照或改动车辆参数：整拍 16 ms 递减下，从 ticks[].state[8] 最后一个 1 的拍号 n
     *      反推剩余时长 rest = duration - (ceil(duration/tick) - 2 - n) * tick（即 GO 前提前烧掉的拍数）。
     *      还原后仍逐项严格核对 GO 快照与逐拍轨迹，不豁免任何校验；手动、AI 与示范录制不受影响。
     * EN: For a recording whose start boost was already lit before GO (GO snapshot physicsState=1), restore the
     *     remaining boost duration on the replay side instead of erasing the snapshot or changing vehicle tuning.
     *     With whole-tick 16 ms decrements, the last tick whose state[8] is 1 gives the burned whole ticks:
     *     rest = duration - (ceil(duration/tick) - 2 - n) * tick. The GO snapshot and every tick are still checked
     *     strictly afterwards; manual driving, AI and demo recording are untouched.
     *======*/
    if (current.replay?.start?.[8] === 1 && v.runtime.physicsState === 0) {
      const duration = v.tuning?.startBoosterTimeSpeed, tick = file.tickMs;
      if (typeof duration === "number" && duration > 0 && tick > 0) {
        let last = -1;
        for (let i = 0; i < current.replay.ticks.length; i++)
          if (current.replay.ticks[i].state?.[8] === 1) last = i;
        const burned = Math.ceil(duration / tick) - 2 - last;
        const rest = duration - burned * tick;
        if (last >= 0 && burned >= 0 && rest > 0 && rest <= duration) {
          v.runtime.physicsState = 1;
          v.runtime.stateRemainingMs = rest;
          if (v.state) v.state.boostTime = rest * 0.001;
        }
      }
    }
    current.state = "driving"; current.start = row(v, 0);
    if (current.replay?.start) {
      const difference = trajectoryDifference(current.start, current.replay.start);
      if (difference) { leave(`起步状态不匹配，已取消按键重放：${difference}`); return; }
    }
  }
  if (current.replay && driver.ticks >= current.replay.ticks.length) {
    leave("按键记录播放完毕，已松手（未到终点）"); return;
  }
  if (current.demo) {
    // The player's own keys reach the kart untouched; this only writes down what they do to the coming tick.
    // 双喷: the rule in force when the race starts is the one the file names (a setting changed in the countdown counts).
    if (first) current.dualBoostAuto = !!v.dualBoostAuto;
    driver.beforeTick(v, 0);
    capture(current, first);
    /*======
     * 中文：记录本拍的页时间，供下一帧判断是否已满 16 ms 再入拍。
     * EN: Remember this tick's page time so the next frame can check a full 16 ms has elapsed before recording again.
     *======*/
    current.captureMs = nowMs;
    current.pending = true;
    if (driver.ticks % 8 === 1) show(`${head}\n正在录制 · ${seconds((nowMs - lifecycle.startAtMs))}（按 F8 停止录制）${notes}`);
    return;
  }
  const forward = !!current.held.up;
  const route = host.getTrack().getRouteState(v);
  const keys = driver.beforeTick(v, route.section, route) as DriverKeys;
  // The game's start-boost window is one frame longer than the training environment's: the frame 112 ms after the
  // start still counts here. A driver that first presses forward on exactly that frame gets a boost only here.
  if (!current.replay && driver.ticks === 7 && keys.up !== forward && v.runtime.physicsState === 0)
    current.notes.push("起步喷火的时机落在网页和训练环境判定不同的那一帧，成绩可能和训练端不同");
  press(current, keys, driver instanceof TrajectoryDriver ? driver.edges : undefined);
  current.pending = true;
  if (driver.ticks % 8 === 1) show(`${head}\nAI 正在开车 · ${seconds((nowMs - lifecycle.startAtMs))}（按 F8 改成自己开）${notes}`);
}

/** Called by the game where a race puts the kart on the start grid, before it works out the slot's place. */
export function aiBeforePlacement(host: any): void {
  try {
    if (enabled && (driveMode === "record" ? true : driveMode === "replay" ? !!imported && String(host.getTrack().data.trackId).toLowerCase() === imported.track.toLowerCase() && selectedKart(host) === imported.kart
      : [...drivers.values()].some(file => file.track.toLowerCase() === String(host.getTrack().data.trackId ?? "").toLowerCase()
        && (file.kart ?? 0) === selectedKart(host) && raceMatches(file, host.getReadyOptions?.())))) host.currentPlayerSlot = 0;
  } catch (error) { console.error("AI driver, start grid:", error); }
}

/** Asked by the game before it saves a finished race as the player's record: not one the driver took. */
export function aiKeepsRecord(host: any): boolean {
  const lifecycle = host.session?.lifecycle;
  return !(touched && lifecycle && touched.lifecycle === lifecycle && touched.startAtMs === lifecycle.startAtMs);
}

/** Called by the game once per time-attack frame, right before it reads that frame's keys. */
export function aiBeforeInput(stage: any, nowMs: number): void {
  try { beforeInput(stage, nowMs); }
  catch (error) {
    enabled = false; driveMode = "manual"; updateControls();
    const text = error instanceof Error ? error.stack ?? error.message : String(error);
    console.error("AI driver stopped:", error);
    leave(`AI 出错，已松手：${text.split("\n")[0]}`);
    show(`AI 司机：出错，已关闭（${text.split("\n")[0]}）`);
  }
}

let drivingLifecycle: object | undefined;
let drivingNowMs: number | undefined;

export function aiAllowsDrivingStep(stage: any, nowMs: number): boolean {
  const lifecycle = stage.host.session.lifecycle;
  if (!clock.held) {
    drivingLifecycle = undefined;
    drivingNowMs = undefined;
    return true;
  }
  if (lifecycle === drivingLifecycle && nowMs === drivingNowMs) return false;
  drivingLifecycle = lifecycle;
  drivingNowMs = nowMs;
  return true;
}

if (typeof window !== "undefined") {
  window.addEventListener("keydown", event => {
    if (!AI_PAGE || event.code !== "F8" || event.repeat) return;
    event.preventDefault();
    selectMode(enabled ? "manual" : lastAutoMode);
  }, true);
  // for the self-test (live.py selftest) and for looking around in the console
  (window as any).__aiLive = {
    clock,
    /** Opened for AI driving (?ai); otherwise this is the plain game and nothing here takes the wheel. */
    aiPage: AI_PAGE,
    get enabled() { return enabled; }, set enabled(value: boolean) { if (AI_PAGE) selectMode(value ? lastAutoMode : "manual"); },
    get mode() { return driveMode; },
    get loading() { return loading; },
    get drivers() { return [...drivers.keys()]; },
    get race() { return race && { state: race.state, ticks: race.driver.ticks, notes: race.notes,
      track: race.file.track, kart: race.file.kart ?? 0, name: race.file.name, repeat: repeatOf(race.file),
      decisions: race.driver instanceof Driver ? race.driver.decisions : undefined, keyChanges: race.keyChanges.length,
      keyFlips: race.keyFlips, decisionHz: 1000 / (race.file.tickMs * repeatOf(race.file)) }; },
    get last() { return last; },
    get text() { return shown; },
    get kart() { return kart; },
    get keyStyle() { return keyStyle; },
  };
  const initialize = () => {
    if (!AI_PAGE) { loading = ""; return; }
    mountImport(); void loadDrivers(); void refreshKeyStyle();
  };
  if (document.body) initialize(); else window.addEventListener("DOMContentLoaded", initialize);
}
