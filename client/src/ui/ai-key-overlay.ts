import { DrivingAction, type DrivingInputEvent } from "../input/driving-input";

/**
 * 查看跑法: the keys an AI run presses, shown over the race while its 指法 drives the kart.
 * The overlay only reads the run (how many ticks have been executed, and the file's edges);
 * it takes no part in the race. Its owner calls update() once per race frame, so the keys
 * keep step with the picture however the browser paces its own animation callbacks.
 */
export interface AIKeySource { cursor: number; input: { tickMs?: number; ticks: DrivingInputEvent[][] } }

/** Which keys are down after the first `cursor` ticks of a 指法 file. */
export class AIKeyState {
  private readonly held = new Set<number>();
  /** The tick of each key's latest press: a tap is over within one tick and would never be seen. */
  private readonly pressedAt = new Map<number, number>();
  private applied = 0;
  /** `tickMs`: the file's tick length, 16 ms unless it says 8. */
  constructor(private readonly ticks: DrivingInputEvent[][], private readonly tickMs = 16) {}

  /** Bring the state to `cursor` executed ticks. A smaller cursor means the race was restarted. */
  advance(cursor: number): void {
    if (cursor < this.applied) { this.held.clear(); this.pressedAt.clear(); this.applied = 0; }
    const end = Math.min(cursor, this.ticks.length);
    for (; this.applied < end; this.applied++) {
      for (const edge of this.ticks[this.applied]!) {
        if (edge.down) { this.held.add(edge.action); this.pressedAt.set(edge.action, this.applied); }
        else this.held.delete(edge.action);
      }
    }
  }

  /** Down now, or pressed within the last `tapTicks` ticks (about 0.1 s: 6 ticks of 16 ms, 12 of 8 ms). */
  lit(action: number, tapTicks = Math.round(96 / this.tickMs)): boolean {
    if (this.held.has(action)) return true;
    const pressed = this.pressedAt.get(action);
    return pressed !== undefined && this.applied - pressed <= tapTicks;
  }

}

/** The actions a 指法 file may hold (FINGERING_STANDARD.md), with the default key of each. */
const KEYS = [
  { action: DrivingAction.Forward, key: "↑", name: "前进", area: "up" },
  { action: DrivingAction.SteerLeft, key: "←", name: "左转", area: "left" },
  { action: DrivingAction.Reverse, key: "↓", name: "刹车", area: "down" },
  { action: DrivingAction.SteerRight, key: "→", name: "右转", area: "right" },
  { action: DrivingAction.Drift, key: "Shift", name: "漂移", area: "drift" },
  { action: DrivingAction.UseItemOrBooster, key: "Ctrl", name: "氮气", area: "boost" },
  // Shown only when the file uses them.
  { action: DrivingAction.ReorderItems, key: "Alt", name: "切换", area: "extra", rare: true },
  { action: DrivingAction.GaugeState, key: "空格", name: "超越", area: "extra", rare: true },
  { action: DrivingAction.Reset, key: "R", name: "复位", area: "extra", rare: true },
] as const;

const STYLE = `
.ai-keys { position: absolute; left: 2.2%; bottom: 4%; z-index: 5; pointer-events: none; user-select: none;
  font-family: "KartSim Main Menu", "Microsoft YaHei", "PingFang SC", sans-serif; color: #fff; --u: 30px; }
.ai-keys-title { font-size: calc(var(--u) * 0.4); font-weight: bold; margin-bottom: calc(var(--u) * 0.18);
  text-shadow: 0 1px 2px #000, 0 0 4px #000; white-space: nowrap; }
.ai-keys-row { display: flex; align-items: flex-end; gap: calc(var(--u) * 0.5); }
.ai-keys-group { display: grid; gap: calc(var(--u) * 0.12); }
.ai-keys-arrows { grid-template-columns: repeat(3, var(--u)); grid-template-areas: ". up ." "left down right"; }
.ai-keys-actions { grid-auto-flow: column; grid-auto-columns: calc(var(--u) * 1.8); }
.ai-key { height: var(--u); box-sizing: border-box; border-radius: calc(var(--u) * 0.16);
  border: 1px solid rgba(255,255,255,.55); background: rgba(12,22,40,.55);
  display: flex; flex-direction: column; align-items: center; justify-content: center; line-height: 1.05;
  font-size: calc(var(--u) * 0.42); font-weight: bold; text-shadow: 0 1px 2px rgba(0,0,0,.8); }
.ai-key small { font-size: calc(var(--u) * 0.3); font-weight: normal; opacity: .9; }
.ai-key.on { background: #ffd23c; border-color: #fff6c8; color: #2a2300; text-shadow: none;
  box-shadow: 0 0 calc(var(--u) * 0.3) rgba(255,210,60,.9); }
`;

export class AIKeyOverlay {
  private readonly element: HTMLElement;
  private readonly state: AIKeyState;
  private readonly keys: Array<{ action: number; element: HTMLElement; on: boolean }> = [];
  private readonly resize?: ResizeObserver;

  private constructor(root: HTMLElement, private readonly source: AIKeySource, title: string) {
    this.state = new AIKeyState(source.input.ticks, source.input.tickMs);
    const used = new Set<number>();
    for (const tick of source.input.ticks) for (const edge of tick) used.add(edge.action);
    const document = root.ownerDocument;
    const make = (tag: string, className: string, text = "") => {
      const element = document.createElement(tag); element.className = className; element.textContent = text; return element;
    };
    this.element = make("div", "ai-keys");
    this.element.setAttribute("aria-hidden", "true");
    this.element.append(make("style", "", STYLE), make("div", "ai-keys-title", title));
    const row = make("div", "ai-keys-row");
    const actions = make("div", "ai-keys-group ai-keys-actions"), arrows = make("div", "ai-keys-group ai-keys-arrows");
    for (const key of KEYS) {
      if ("rare" in key && !used.has(key.action)) continue;
      const arrow = key.area === "up" || key.area === "left" || key.area === "down" || key.area === "right";
      const element = make("div", "ai-key", key.key);
      if (arrow) element.style.gridArea = key.area;
      else element.append(make("small", "", key.name));
      (arrow ? arrows : actions).append(element);
      this.keys.push({ action: key.action, element, on: false });
    }
    row.append(actions, arrows);
    this.element.append(row);
    root.append(this.element);
    // One key is 3% of the game picture's width, whatever the window around it is.
    const fit = () => this.element.style.setProperty("--u", `${Math.min(52, Math.max(20, root.clientWidth * 0.03))}px`);
    fit();
    if (typeof ResizeObserver !== "undefined") { this.resize = new ResizeObserver(fit); this.resize.observe(root); }
    this.update();
  }

  /** `title` names whose 指法 is being driven. */
  static open(root: HTMLElement, source: AIKeySource, title: string): AIKeyOverlay {
    return new AIKeyOverlay(root, source, title);
  }

  /** Show the keys as they are after the ticks the race has executed so far. */
  update(): void {
    this.state.advance(this.source.cursor);
    for (const key of this.keys) {
      const on = this.state.lit(key.action);
      if (on !== key.on) { key.on = on; key.element.classList.toggle("on", on); }
    }
  }

  dispose(): void { this.resize?.disconnect(); this.element.remove(); }
}
