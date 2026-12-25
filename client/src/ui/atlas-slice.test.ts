import assert from "node:assert/strict";
import test from "node:test";
import { drawAtlasSlice, drawAtlasUv } from "./atlas-slice";
import { drawWindowFrame } from "./window-frame";

const image = {} as HTMLCanvasElement;
const rect = { x: 2.1, y: 3.4, width: 115, height: 39 };

test("a scaled atlas slice is isolated once, then filtered without its neighbours", () => {
  const copies: unknown[][] = [];
  const draws: unknown[][] = [];
  const buffer = { imageSmoothingEnabled: true, drawImage: (...args: unknown[]) => copies.push(args) };
  const context = {
    canvas: { ownerDocument: { createElement: () => ({ getContext: () => buffer }) } },
    imageSmoothingEnabled: true, drawImage: (...args: unknown[]) => draws.push(args),
  } as unknown as CanvasRenderingContext2D;
  drawAtlasUv(context, image, [161, 8, 170, 9], rect);
  drawAtlasUv(context, image, [161, 8, 170, 9], { ...rect, height: 256 });
  drawAtlasUv(context, image, [170, 8, 179, 9], rect);
  assert.deepEqual(copies, [
    [image, 161, 8, 9, 1, 0, 0, 9, 1], [image, 170, 8, 9, 1, 0, 0, 9, 1],
  ]);
  assert.equal(buffer.imageSmoothingEnabled, false);
  assert.equal(context.imageSmoothingEnabled, true);
  assert.equal(draws[0]![0], draws[1]![0]);
  assert.notEqual(draws[0]![0], image);
  assert.notEqual(draws[0]![0], draws[2]![0]);
  assert.deepEqual(draws[1]!.slice(1), [rect.x, rect.y, rect.width, 256]);
});

test("fallback sampling restores smoothing even if drawImage fails", () => {
  const context = {
    imageSmoothingEnabled: true,
    drawImage() {
      assert.equal(context.imageSmoothingEnabled, false);
      throw new Error("unavailable atlas");
    },
  } as unknown as CanvasRenderingContext2D;
  assert.throws(() => drawAtlasSlice(context, image, rect, rect), /unavailable atlas/);
  assert.equal(context.imageSmoothingEnabled, true);
});

test("ordinary, zero-width and overfull frame middles stay inside their UV and tile each pixel once", () => {
  for (const [width, margin, middle] of [[20, 6, 8], [18, 9, 1], [5, 6, 1], [1, 1, 1]] as const) {
    const edge = { x: 161, y: 11, width, height: 8 };
    const side = { x: 0, y: 0, width: 9, height: 1 };
    const frame = {
      caption: edge, bottom: edge, left: side, right: side, client: side, clientType: "fill",
      captionLeftMargin: margin, captionRightMargin: margin, bottomLeftMargin: margin, bottomRightMargin: margin,
    };
    for (const scale of [0.625, 1, 1.25, 1.92, 2.76]) {
      for (const dst of [rect, { ...rect, width: 11, height: 6 }]) {
        const transform = { a: scale, b: 0, c: 0, d: scale, e: 0.31, f: 0.45 };
        const xPixel = (x: number) => Math.round(x * scale + transform.e);
        const yPixel = (y: number) => Math.round(y * scale + transform.f);
        const left = xPixel(dst.x), top = yPixel(dst.y);
        const w = xPixel(dst.x + dst.width) - left;
        const h = yPixel(dst.y + dst.height) - top;
        const pixels = new Uint8Array(w * h);
        const spans: number[] = [];
        const context = {
          getTransform: () => transform,
          imageSmoothingEnabled: false,
          drawImage(_: unknown, sx: number, sy: number, sw: number, sh: number,
            dx: number, dy: number, dw: number, dh: number) {
            assert.ok(sw > 0 && sh > 0 && dw > 0 && dh > 0);
            if (sy === edge.y) {
              assert.ok(sx >= edge.x && sx + sw <= edge.x + width);
              spans.push(sw);
            }
            const x1 = xPixel(dx) - left, x2 = xPixel(dx + dw) - left;
            const y1 = yPixel(dy) - top, y2 = yPixel(dy + dh) - top;
            assert.ok(x1 >= 0 && x2 <= w && y1 >= 0 && y2 <= h);
            assert.ok(Math.abs(dx * scale + transform.e - xPixel(dx)) < 1e-8);
            assert.ok(Math.abs(dy * scale + transform.f - yPixel(dy)) < 1e-8);
            for (let y = y1; y < y2; ++y)
              for (let x = x1; x < x2; ++x) pixels[y * w + x]!++;
          },
        } as unknown as CanvasRenderingContext2D;
        drawWindowFrame(context, frame, image, dst);
        if (dst === rect) assert.equal(spans[0], middle);
        assert.ok(pixels.every(count => count === 1), `width ${width} margin ${margin} at ${scale}x`);
      }
    }
  }
});
