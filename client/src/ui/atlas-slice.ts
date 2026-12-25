type Rect = { x: number; y: number; width: number; height: number };

// Atlas images are immutable. Cache only the source pixels, never a panel's
// destination size, position, scale or contents.
const crops = new WeakMap<CanvasImageSource, Map<string, HTMLCanvasElement>>();

function isolatedCrop(context: CanvasRenderingContext2D, image: CanvasImageSource, src: Rect) {
  const { x, y, width, height } = src;
  if (x === 0 && y === 0 && typeof image === "object" && "getContext" in image &&
    image.width === width && image.height === height) return image;
  if (![x, y, width, height].every(Number.isInteger)) return;
  const key = `${x},${y},${width},${height}`;
  let slices = crops.get(image);
  const cached = slices?.get(key);
  if (cached) return cached;

  const doc = context.canvas?.ownerDocument;
  if (!doc) return;
  const canvas = doc.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const buffer = canvas.getContext("2d");
  if (!buffer) return;
  buffer.imageSmoothingEnabled = false;
  buffer.drawImage(image, x, y, width, height, 0, 0, width, height);
  if (!slices) crops.set(image, slices = new Map());
  slices.set(key, canvas);
  return canvas;
}

/** Paint one static UI sprite. Adjacent slices must share device-pixel endpoints. */
export function drawAtlasSlice(
  context: CanvasRenderingContext2D, image: CanvasImageSource, src: Rect, dst: Rect,
  transform = context.getTransform?.(), smooth = context.imageSmoothingEnabled,
): void {
  let { x, y, width, height } = dst;
  if (src.width <= 0 || src.height <= 0 || width <= 0 || height <= 0) return;
  if (transform) {
    const { a, b, c, d, e, f } = transform;
    if (b === 0 && c === 0 && a > 0 && d > 0 &&
      Number.isFinite(a) && Number.isFinite(d) && Number.isFinite(e) && Number.isFinite(f)) {
      const left = Math.round(x * a + e);
      const top = Math.round(y * d + f);
      const w = Math.round((x + width) * a + e) - left;
      const h = Math.round((y + height) * d + f) - top;
      if (w <= 0 || h <= 0) return;
      x = (left - e) / a;
      y = (top - f) / d;
      width = w / a;
      height = h / d;
      if (w === src.width && h === src.height) smooth = false;
    }
  }

  // Canvas filtering can read past drawImage's source rectangle. Scaling an
  // isolated sprite keeps smooth corners without sampling the next sprite.
  if (smooth && (src.width > 1 || src.height > 1)) {
    const crop = isolatedCrop(context, image, src);
    if (crop) {
      context.drawImage(crop, x, y, width, height);
      return;
    }
  }
  const smoothing = context.imageSmoothingEnabled;
  if (smoothing) context.imageSmoothingEnabled = false;
  try {
    context.drawImage(image, src.x, src.y, src.width, src.height, x, y, width, height);
  } finally {
    if (smoothing) context.imageSmoothingEnabled = true;
  }
}

export function drawAtlasUv(
  context: CanvasRenderingContext2D, image: CanvasImageSource, uv: readonly number[], dst: Rect,
): void {
  const [left, top, right, bottom] = uv;
  drawAtlasSlice(context, image, {
    x: left!, y: top!, width: right! - left!, height: bottom! - top!,
  }, dst);
}
