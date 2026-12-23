import type { PixelMove, PixelRound } from "./api";
import { ImageCache } from "../ui/bml-kit";

export const PIXEL_DURATION = 45_000;
export const waveAt = (ms: number, level: number) => Math.floor(ms / (3100 - level * 500));
export function pixelGifts(seed: number, wave: number) {
  const n = (seed + Math.imul(wave, 2654435761)) >>> 0;
  return Array.from({ length: 4 }, (_, index) => {
    const value = (Math.imul(n ^ Math.imul(index + 1, 2246822519), 1664525) + 1013904223) >>> 0;
    return { id: wave * 4 + index, column: ((n % 9) + index * 2) % 9, tier: (value >>> 16) % 5 };
  });
}
export function replayPixel(round: PixelRound, moves: PixelMove[]) {
  const taken = new Set<number>();
  let score = 0,
    previous = -1000,
    position = 4;
  for (const move of moves) {
    if (
      !Number.isInteger(move.at) ||
      !Number.isInteger(move.column) ||
      move.at < 0 ||
      move.at >= PIXEL_DURATION ||
      move.column < 0 ||
      move.column > 8 ||
      move.at - previous < 950 ||
      move.at - Math.max(0, previous + 600) < Math.abs(position - move.column) * 100
    )
      throw Error("无效抓取");
    previous = move.at;
    position = move.column;
    const gift = pixelGifts(round.seed, waveAt(move.at + 400, round.level)).find(
      (g) => g.column === move.column && !taken.has(g.id),
    );
    if (!gift) continue;
    taken.add(gift.id);
    score += Math.trunc(([0, 80, 120, 180, 250][gift.tier]! * (round.level + 1)) / 2);
  }
  return { score, taken };
}

type PixelOptions = {
  round: PixelRound;
  images: ImageCache;
  now: () => number;
  finish: (moves: PixelMove[]) => Promise<void>;
};
export function mountPixel(parent: HTMLElement, opts: PixelOptions) {
  const { round, images } = opts;
  const board = document.createElement("section");
  board.className = "ks-crane";
  const canvas = document.createElement("canvas");
  canvas.width = 960;
  canvas.height = 430;
  canvas.setAttribute("aria-label", "像素娃娃机，左右移动，向下抓取");
  const ctx = canvas.getContext("2d")!;
  const controls = document.createElement("div");
  controls.className = "ks-season-tools";
  const feedback = document.createElement("strong");
  const storageKey = "kart.pixel." + round.key;
  let moves: PixelMove[] = [];
  try {
    const saved = JSON.parse(sessionStorage.getItem(storageKey) ?? "[]");
    if (Array.isArray(saved) && saved.length <= 48) {
      replayPixel(round, saved);
      moves = saved;
    }
  } catch {
    /* Private browsing, or a stale local record. */
  }
  let frame = 0,
    column = moves.at(-1)?.column ?? 4,
    moveAt = -100,
    grabAt = moves.at(-1)?.at ?? -1000,
    closing = false,
    ended = false;
  const elapsed = () => Math.floor(opts.now() - round.start);
  const move = (direction: number) => {
    const ms = elapsed();
    if (ms < 0 || ms > PIXEL_DURATION || ms < grabAt + 700 || ms - moveAt < 100) return;
    if (direction) {
      column = Math.max(0, Math.min(8, column + direction));
      moveAt = ms;
    } else if (ms < PIXEL_DURATION && ms - grabAt >= 950 && ms >= Math.abs(4 - column) * 100) {
      const next = { at: ms, column };
      try {
        replayPixel(round, [...moves, next]);
      } catch {
        return;
      }
      grabAt = ms;
      moves.push(next);
      try {
        sessionStorage.setItem(storageKey, JSON.stringify(moves));
      } catch {
        /* Optional recovery. */
      }
    }
  };
  const key = (e: KeyboardEvent) => {
    if (e.type !== "keydown" || !["ArrowLeft", "ArrowRight", "ArrowDown", " "].includes(e.key)) return;
    e.preventDefault();
    move(e.key === "ArrowLeft" ? -1 : e.key === "ArrowRight" ? 1 : 0);
  };
  for (const [label, direction] of [
    ["← 左移", -1],
    ["↓ 抓取", 0],
    ["右移 →", 1],
  ] as const) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    b.onclick = () => move(direction);
    controls.append(b);
  }
  controls.append(feedback);
  board.append(canvas, controls);
  parent.append(board);
  const texture = (name: string, x: number, y: number, w: number, h: number) => {
    const tex = images.path("stage_/blockCatch/" + name + ".png");
    if (!tex) return false;
    ctx.drawImage(tex.image, x, y, w, h);
    return true;
  };
  const text = (value: string, x: number, y: number, size = 23, color = "#fff") => {
    ctx.font = "900 " + size + "px system-ui";
    ctx.fillStyle = color;
    ctx.textAlign = "center";
    ctx.fillText(value, x, y);
  };
  const finish = async () => {
    if (ended || closing) return;
    ended = true;
    feedback.textContent = "结算中…";
    try {
      await opts.finish(moves);
      try {
        sessionStorage.removeItem(storageKey);
      } catch {
        /* Optional recovery. */
      }
    } catch {
      if (closing) return;
      feedback.textContent = "提交失败，请重试";
      const b = document.createElement("button");
      b.textContent = "重新结算";
      b.onclick = () => {
        ended = false;
        b.remove();
        void finish();
      };
      controls.append(b);
    }
  };
  const paint = () => {
    if (closing) return;
    const ms = elapsed(),
      time = Math.max(0, ms);
    const wave = waveAt(time, round.level);
    const { score, taken } = replayPixel(
      round,
      moves.filter((m) => m.at + 400 <= ms),
    );
    ctx.fillStyle = "#153057";
    ctx.fillRect(0, 0, 960, 430);
    ctx.globalAlpha = 0.3;
    texture("블록캐치bg", 0, 0, 960, 430);
    ctx.globalAlpha = 1;
    for (let i = 0; i < 9; i++) {
      ctx.fillStyle = i === column ? "#48d7ff42" : "#061a3580";
      ctx.fillRect(22 + i * 102, 66, 100, 323);
      text(String(i + 1), 72 + i * 102, 380, 16, i === column ? "#b7ffff" : "#a3bce1");
    }
    text("倒计时  " + Math.ceil(Math.max(0, PIXEL_DURATION - time) / 1000) + " s", 125, 39, 24);
    text("得分  " + score, 820, 39, 26, "#ffe268");
    text(
      "换位  " + ((3100 - round.level * 500 - (time % (3100 - round.level * 500))) / 1000).toFixed(1) + " s",
      480,
      39,
      20,
    );
    for (const g of pixelGifts(round.seed, wave)) {
      if (taken.has(g.id)) continue;
      const x = 72 + g.column * 102;
      if (!texture(["꽝박스", "동박스", "은박스", "금박스", "다이아박스"][g.tier]!, x - 35, 271, 70, 70)) {
        ctx.fillStyle = ["#69748d", "#c57e53", "#bdd7fc", "#ffd543", "#67f7ec"][g.tier]!;
        ctx.fillRect(x - 32, 280, 64, 54);
        ctx.fillStyle = "#fff";
        ctx.fillRect(x - 5, 279, 10, 56);
      }
      text(
        "+" + Math.trunc(([0, 80, 120, 180, 250][g.tier]! * (round.level + 1)) / 2),
        x,
        257,
        19,
        "#fff6a2",
      );
    }
    const x = 72 + column * 102,
      delta = ms - grabAt;
    const y = 74 + (delta >= 0 && delta < 600 ? Math.min(delta / 400, (600 - delta) / 200) * 190 : 0);
    ctx.fillStyle = "#9cbfef";
    ctx.fillRect(x - 4, 54, 8, y - 42);
    if (!texture("daoCrane", x - 39, y, 78, 70)) {
      ctx.lineWidth = 8;
      ctx.strokeStyle = "#8defff";
      ctx.beginPath();
      ctx.arc(x, y + 32, 30, 2.4, 7);
      ctx.stroke();
    }
    if (ms < 0 || ms >= PIXEL_DURATION) {
      ctx.fillStyle = "#061528b0";
      ctx.fillRect(0, 0, 960, 430);
      text(ms < 0 ? String(Math.ceil(-ms / 1000)) : "得分  " + score, 480, 226, 60, "#ffe268");
    }
    feedback.textContent = ms < 0 ? "准备开始" : delta < 950 ? "抓取中" : "左右移动 · ↓ 或空格抓取";
    if (ms >= PIXEL_DURATION + 200) void finish();
    else frame = requestAnimationFrame(paint);
  };
  paint();
  return {
    key,
    dispose() {
      closing = true;
      cancelAnimationFrame(frame);
      board.remove();
    },
  };
}
