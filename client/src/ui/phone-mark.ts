/**
 * The sign of a player at a phone, in front of the name (SERVER_PROTOCOL.md
 * `device`; not in the release): a white phone with a bright blue screen and
 * a home dot, in a thin dark edge so that it reads on any ground, a little
 * higher than the letters. Drawn by code, and the same shape as the native
 * client's (Online/PhoneMark.cs). Where there is free room before a name the
 * name stays, else it makes room for the sign.
 */
export interface MarkRect { x: number; y: number; width: number; height: number }
export interface MarkedNameStyle {
  family: string; size: number; stroke?: number;
  align: "left" | "center" | "right"; verticalAlign: "top" | "center" | "bottom";
}

/** The shape is drawn on a field of 8 × 12. */
const WIDTH = 8;
const HEIGHT = 12;
const EDGE = "#0c1626";
const SCREEN = "#37b6ff";
/** Between the sign and the name. */
const GAP = 3;
/** The names of the result pages go so far to the right, else the sign touches the place's figure. */
const ASIDE = 5;

/** Whether a member record (room, roster, city) says that the player is at a phone. */
export function onPhone(player: unknown): boolean {
  return (player as { device?: unknown } | undefined)?.device === "mobile";
}

/** A little higher than a name of this size, and at least 12 px. */
export function phoneMarkSize(fontSize: number): { width: number; height: number; step: number } {
  const height = Math.max(HEIGHT, Math.round(fontSize * 1.1));
  const width = height * WIDTH / HEIGHT;
  return { width, height, step: Math.ceil(width) + GAP };
}

export function paintPhoneMark(context: CanvasRenderingContext2D, x: number, y: number, height = HEIGHT): void {
  context.save();
  context.translate(x, y);
  context.scale(height / HEIGHT, height / HEIGHT);
  const box = (color: string, left: number, top: number, width: number, high: number, radius: number) => {
    context.fillStyle = color;
    context.beginPath();
    context.roundRect(left, top, width, high, radius);
    context.fill();
  };
  box(EDGE, 0, 0, WIDTH, HEIGHT, 2);
  box("#fff", 1, 1, 6, 10, 1);
  box(SCREEN, 2, 2, 4, 6, 0);
  box(EDGE, 3.25, 8.75, 1.5, 1.5, 0.75);
  context.restore();
}

/** Where the letters of a label stand (formats.js m9): their base line within the rectangle. */
function baseLine(rect: MarkRect, style: MarkedNameStyle): number {
  const stroke = style.stroke ?? 0;
  const free = Math.max(0, rect.height - Math.trunc(1.448 * style.size + stroke * 2));
  return Math.floor(rect.y + free * { top: 0, center: 0.5, bottom: 1 }[style.verticalAlign]) +
    Math.trunc(1.16 * style.size) + stroke;
}

/**
 * Draws the sign before a name and returns the place of the name: the same one
 * where the sign has room in front, moved to the right as far as a centred name
 * needs it, and a little when the name stands at the left. When such a name fills its place, the sign goes under its beginning.
 */
export function paintNameMark(context: CanvasRenderingContext2D, name: string, rect: MarkRect,
  style: MarkedNameStyle): MarkRect {
  const { height, step } = phoneMarkSize(style.size);
  const base = baseLine(rect, style);
  const top = Math.round(base - style.size * 0.38 - height / 2);
  if (style.align === "left") {
    paintPhoneMark(context, rect.x + ASIDE - step, top, height);
    return { ...rect, x: rect.x + ASIDE };
  }
  context.save();
  context.font = `${style.size}px "${style.family}"`;
  context.fontKerning = "none";
  const width = Array.from(name).reduce((sum, letter) =>
    sum + context.measureText(letter).width + (style.stroke ?? 0) * 2, 0);
  context.restore();
  const free = Math.floor((rect.width - width) * (style.align === "center" ? 0.5 : 1));
  const aside = style.align === "center" ? Math.max(0, Math.min(step - free, free)) : 0;
  const left = rect.x + free + aside - step;
  if (left >= rect.x) paintPhoneMark(context, left, top, height);
  else paintPhoneMark(context, rect.x + GAP, rect.y + rect.height, height);
  return aside ? { ...rect, x: rect.x + aside } : rect;
}

/** Draws the sign at the beginning of a line and returns the room that is left for the name. */
export function besidePhoneMark(context: CanvasRenderingContext2D, rect: MarkRect,
  style: MarkedNameStyle): MarkRect {
  const { height, step } = phoneMarkSize(style.size);
  paintPhoneMark(context, rect.x, Math.round(baseLine(rect, style) - style.size * 0.38 - height / 2), height);
  return { ...rect, x: rect.x + step, width: Math.max(0, rect.width - step) };
}

interface MarkPicture { width: number; height: number; pixels: Uint8Array }
let picture: MarkPicture | undefined;

/** How far the names of 16 px in the race's HUD go to the right for the sign. */
export const HUD_MARK_STEP = phoneMarkSize(16).step;

/** The sign as a panel of the race's HUD, before a name whose letters begin at `nameLeft`. */
export function phoneMarkPanel<Node>(node: Node, nameLeft: number, middle: number, alpha = 255) {
  const { width, height } = phoneMarkSize(16);
  if (!picture) {
    if (typeof document === "undefined") return undefined;
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext("2d");
    if (!context) return undefined;
    paintPhoneMark(context, 0, 0, height);
    picture = { width, height, pixels: new Uint8Array(context.getImageData(0, 0, width, height).data) };
  }
  const left = Math.round(nameLeft) - HUD_MARK_STEP;
  const top = Math.round(middle - height / 2);
  const rect = { left, top, right: left + width, bottom: top + height };
  return { kind: "panel" as const, node, textureName: "phoneMark", texture: picture,
    worldRect: rect, framebufferRect: rect, uv: { left: 0, top: 0, right: 1, bottom: 1 },
    ...(alpha < 255 ? { alpha: Math.max(0, Math.round(alpha)) } : {}) };
}
