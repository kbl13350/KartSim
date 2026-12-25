import { drawAtlasSlice } from "./atlas-slice";

type Rect = { x: number; y: number; width: number; height: number };

interface Frame {
  caption: Rect;
  left: Rect;
  right: Rect;
  bottom: Rect;
  client: Rect;
  captionLeftMargin: number;
  captionRightMargin: number;
  bottomLeftMargin: number;
  bottomRightMargin: number;
  clientType: string;
}

/** Shared painter for frame.bml windows, controls and button states. */
export function drawWindowFrame(
  context: CanvasRenderingContext2D, frame: Frame, image: CanvasImageSource, rect: Rect,
): void {
  if (rect.width <= 0 || rect.height <= 0) return;
  const { caption, left, right, bottom } = frame;
  const transform = context.getTransform?.();
  const widthScale = Math.min(1, rect.width / (left.width + right.width));
  const heightScale = Math.min(1, rect.height / (caption.height + bottom.height));
  const x1 = rect.x + left.width * widthScale;
  const x2 = rect.x + rect.width - right.width * widthScale;
  const y1 = rect.y + caption.height * heightScale;
  const y2 = rect.y + rect.height - bottom.height * heightScale;

  function edge(src: Rect, y: number, start: number, end: number) {
    if (src.width <= 0 || src.height <= 0) return;
    // GrayPanel uses 9 + 9 of 18 columns. ChatEditBox even specifies 6 + 6
    // for five columns. Reserve a column in the sprite for the stretched span.
    if (start + end >= src.width) {
      start = Math.round((src.width - 1) * start / (start + end));
      end = src.width - 1 - start;
    }
    const scale = Math.min(1, rect.width / (start + end));
    const span = { x: rect.x, y, width: rect.width, height: src.height * heightScale };
    const a = rect.x + start * scale;
    const b = rect.x + rect.width - end * scale;
    drawAtlasSlice(context, image, { ...src, x: src.x + start, width: src.width - start - end },
      { ...span, x: a, width: b - a }, transform);
    if (start) drawAtlasSlice(context, image, { ...src, width: start },
      { ...span, width: start * scale }, transform);
    if (end) drawAtlasSlice(context, image, { ...src, x: src.x + src.width - end, width: end },
      { ...span, x: b, width: end * scale }, transform);
  }

  edge(caption, rect.y, frame.captionLeftMargin, frame.captionRightMargin);
  drawAtlasSlice(context, image, left, { x: rect.x, y: y1, width: left.width * widthScale, height: y2 - y1 }, transform);
  drawAtlasSlice(context, image, right, { x: x2, y: y1, width: right.width * widthScale, height: y2 - y1 }, transform);
  edge(bottom, y2, frame.bottomLeftMargin, frame.bottomRightMargin);
  if (frame.clientType !== "none") {
    drawAtlasSlice(context, image, frame.client, { x: x1, y: y1, width: x2 - x1, height: y2 - y1 }, transform, false);
  }
}
