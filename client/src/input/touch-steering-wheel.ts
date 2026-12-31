import { tr } from "../i18n/locale";
import { DrivingAction } from "./driving-input";

const STORAGE_KEY = "kartsim.touch-steering";
const LIMIT = 135;
type Direction = typeof DrivingAction.SteerLeft | typeof DrivingAction.SteerRight | undefined;
type Point = { x: number; y: number };

export function savedWheelMode(): boolean {
  try { return localStorage.getItem(STORAGE_KEY) === "wheel"; }
  catch { return false; }
}

/** Signed arc between two finger positions relative to the hub. Positive is clockwise. */
export function wheelDelta(from: Point, to: Point): number {
  return Math.atan2(from.x * to.y - from.y * to.x, from.x * to.x + from.y * to.y) * 180 / Math.PI;
}

/** The game accepts digital steering. Separate thresholds avoid chatter near centre. */
export function wheelDirection(angle: number, previous: Direction): Direction {
  if (angle >= 9 || (previous === DrivingAction.SteerRight && angle >= 4)) return DrivingAction.SteerRight;
  if (angle <= -9 || (previous === DrivingAction.SteerLeft && angle <= -4)) return DrivingAction.SteerLeft;
  return undefined;
}

export class TouchSteeringWheel {
  readonly button = document.createElement("button");
  private readonly rotor = document.createElement("span");
  private active?: { pointer: number; centre: Point; radius: number; startX: number; previous?: Point };
  private angle = 0;
  private direction: Direction;
  enabled = savedWheelMode();
  error = "";

  constructor(signal: AbortSignal, private readonly canDrive: () => boolean,
    private readonly steer: (direction: Direction, timestamp?: number) => void) {
    const button = this.button;
    button.type = "button";
    button.className = "touch-wheel";
    button.dataset.actionName = tr("方向盘");
    button.setAttribute("aria-label", tr("方向盘"));
    button.setAttribute("role", "slider");
    button.setAttribute("aria-valuemin", String(-LIMIT));
    button.setAttribute("aria-valuemax", String(LIMIT));
    button.setAttribute("aria-valuenow", "0");
    // Use the same positioning variables as the other editable touch controls.
    button.style.cssText = "position:fixed;right:calc(max(12px,env(safe-area-inset-right)) + 2 * var(--touch-key-size) + 2 * var(--touch-key-gap));" +
      "bottom:var(--touch-bottom);width:var(--touch-key-width,clamp(96px,34vmin,144px));" +
      "height:var(--touch-key-height,clamp(96px,34vmin,144px));background:#09203763;touch-action:none;pointer-events:auto";
    this.rotor.style.cssText = "width:100%;height:100%;pointer-events:none;display:grid;place-items:center";
    this.rotor.innerHTML = `<svg viewBox="0 0 120 120" style="width:100%;height:100%" aria-hidden="true">
      <circle cx="60" cy="60" r="50" fill="none" stroke="#071d36" stroke-width="16"/>
      <circle cx="60" cy="60" r="50" fill="none" stroke="currentColor" stroke-opacity=".84" stroke-width="9"/>
      <path d="M11 49L48 56H72L109 49M60 64V110" fill="none" stroke="#09243e" stroke-width="15"/>
      <path d="M11 49L48 56H72L109 49M60 64V110" fill="none" stroke="currentColor" stroke-width="7"/>
      <circle cx="60" cy="60" r="19" fill="#113657" stroke="#cfebff" stroke-width="3"/>
      <path d="M51 65L60 54L69 65" fill="none" stroke="#74deff" stroke-width="5" stroke-linejoin="round"/>
      <path d="M53 10H67" stroke="#ffcd48" stroke-width="12" stroke-linecap="round"/>
    </svg>`;
    button.append(this.rotor);
    const events = { signal };
    button.addEventListener("pointerdown", e => {
      if (!this.canDrive() || this.active || e.button !== 0) return;
      e.preventDefault();
      const r = button.getBoundingClientRect();
      const centre = { x: r.left + r.width / 2, y: r.top + r.height / 2 };
      const radius = Math.min(r.width, r.height) / 2;
      const down = { x: e.clientX - centre.x, y: e.clientY - centre.y };
      this.active = { pointer: e.pointerId, centre, radius, startX: e.clientX,
        previous: Math.hypot(down.x, down.y) > radius * .3 ? down : undefined };
      button.setPointerCapture(e.pointerId);
      this.rotor.style.transition = "none";
      button.style.color = "#86edff";
    }, events);
    button.addEventListener("pointermove", e => {
      const drag = this.active;
      if (!drag || e.pointerId !== drag.pointer) return;
      if (!drag.previous) {
        // A drag starting on the hub uses horizontal displacement instead of a singular angle.
        this.rotate((e.clientX - drag.startX) * 90 / drag.radius, e.timeStamp);
        return;
      }
      const point = { x: e.clientX - drag.centre.x, y: e.clientY - drag.centre.y };
      if (Math.hypot(point.x, point.y) < drag.radius * .16) return;
      this.rotate(this.angle + wheelDelta(drag.previous, point), e.timeStamp);
      drag.previous = point;
    }, events);
    const finish = (e: PointerEvent) => { if (this.active?.pointer === e.pointerId) this.reset(e.timeStamp); };
    button.addEventListener("pointerup", finish, events);
    button.addEventListener("pointercancel", finish, events);
    button.addEventListener("lostpointercapture", finish, events);
    const onArrow = (event: KeyboardEvent) => {
      if (this.active || !this.canDrive() || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
      event.preventDefault();
      event.stopPropagation();
      const turn = event.key === "ArrowLeft" ? -90 : 90;
      if (event.type === "keydown") this.rotate(turn, event.timeStamp);
      else if (this.angle === turn) this.reset(event.timeStamp);
    };
    button.addEventListener("keydown", onArrow, events);
    button.addEventListener("keyup", onArrow, events);
    button.addEventListener("blur", () => { if (!this.active) this.reset(); }, events);
  }

  toggle(): void {
    this.reset();
    this.enabled = !this.enabled;
    this.error = "";
    try { localStorage.setItem(STORAGE_KEY, this.enabled ? "wheel" : "buttons"); }
    catch { this.error = tr("转向设置未保存，仅本次有效。"); }
  }

  reset(timestamp?: number): void {
    if (!this.active && this.angle === 0) return;
    const pointer = this.active?.pointer;
    this.active = undefined;
    if (pointer !== undefined && this.button.hasPointerCapture(pointer)) this.button.releasePointerCapture(pointer);
    this.rotor.style.transition = "transform 120ms ease-out";
    this.button.style.color = "";
    this.rotate(0, timestamp);
  }

  private rotate(angle: number, timestamp?: number): void {
    this.angle = Math.max(-LIMIT, Math.min(LIMIT, angle));
    this.rotor.style.transform = `rotate(${this.angle}deg)`;
    this.button.setAttribute("aria-valuenow", String(Math.round(this.angle)));
    const direction = wheelDirection(this.angle, this.direction);
    if (direction !== this.direction) {
      this.direction = direction;
      this.steer(direction, timestamp);
    }
  }
}
