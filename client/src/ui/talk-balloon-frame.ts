type Rect = { x: number; y: number; width: number; height: number };

// Only the background is cached. One atlas has a few fixed sizes for 1–3 lines.
const backgrounds = new WeakMap<HTMLCanvasElement, Map<string, HTMLCanvasElement>>();

/**
 * YellowTalkBalloon touches another sprite along the bottom of frame01.
 * Assemble its slices at design resolution so smoothing the final balloon
 * cannot sample the neighbouring white row or the coloured side columns.
 */
export function drawYellowTalkBalloon<F>(
  context: CanvasRenderingContext2D, frame: F, atlas: HTMLCanvasElement, rect: Rect,
  paintFrame: (context: CanvasRenderingContext2D, frame: F, image: HTMLCanvasElement, rect: Rect) => void,
): void {
  const width = Math.round(rect.width);
  const height = Math.round(rect.height);
  const key = `${width}x${height}`;
  let sizes = backgrounds.get(atlas);
  if (!sizes) backgrounds.set(atlas, sizes = new Map());
  let background = sizes.get(key);
  if (!background) {
    background = atlas.ownerDocument.createElement("canvas");
    background.width = width;
    background.height = height;
    const buffer = background.getContext("2d");
    if (!buffer) throw new Error("无法创建聊天气泡画布");
    buffer.imageSmoothingEnabled = false;
    paintFrame(buffer, frame, atlas, { x: 0, y: 0, width, height });
    sizes.set(key, background);
  }
  context.drawImage(background, rect.x, rect.y, rect.width, rect.height);
}
