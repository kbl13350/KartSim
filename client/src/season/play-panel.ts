import { Vector3, WebGLRenderer } from "three";
import { sX, y9 } from "../generated/formats.js";
import { fn, Iw, Rw, U1 } from "../generated/library.js";
import { attribute, withAttributes, type BmlLibrary, type Node, type Rect } from "../ui/bml-kit";
import type { OverlayCommand, OverlayPlayRuntime } from "../ui/derived-overlay-renderer";

interface Draw {
  draw: (renderer: WebGLRenderer, tick: number) => void;
  dispose: () => void;
}
// The HUD helper only handles a camera looking at the origin at zoom 1.
// Other stages specify their own look-at position and horizontal FOV.
export function panelCamera(
  binding: {
    defaultCameraPosition: number[];
    defaultSpotPosition: number[];
    fieldOfViewDegrees: number;
    nearPlane: number;
    farPlane: number;
  },
  width: number,
  height: number,
) {
  const eye = new Vector3().fromArray(binding.defaultCameraPosition);
  const forward = new Vector3().fromArray(binding.defaultSpotPosition).sub(eye).normalize();
  const right = forward
    .clone()
    .cross(new Vector3(0, 0, 1))
    .normalize();
  if (right.lengthSq() === 0) right.set(1, 0, 0);
  const up = right.clone().cross(forward);
  const view = [right, up, forward]
    .flatMap((v) => [v.x, v.y, v.z, -v.dot(eye)])
    .map((x) => Math.fround(x) + 0);
  const scale = 1 / Math.tan((binding.fieldOfViewDegrees * Math.PI) / 360);
  const z = binding.farPlane / (binding.farPlane - binding.nearPlane);
  const projection = [
    scale,
    0,
    0,
    0,
    0,
    (scale * width) / height,
    0,
    0,
    0,
    0,
    z,
    -z * binding.nearPlane,
    0,
    0,
    1,
    0,
  ].map(Math.fround);
  return { view, projection };
}
async function load(
  library: BmlLibrary,
  folder: string,
  source: Node,
  { width, height }: Rect,
): Promise<Draw> {
  const node = withAttributes(
    { ...source, children: [] },
    {
      name: attribute(source, "name") ?? "play",
      visible: "true",
      stop: "false",
      windowRect: `0 0 ${width} ${height}`,
      leftTopWH: undefined,
      windowSize: undefined,
      adjust: undefined,
      align: undefined,
      clearZBefore: "true",
    },
  );
  const [binding] = await sX(node, async (scene: string) => {
    const file = U1(library, [folder, "stage_/common"], scene, ".1s");
    return {
      scene: y9(await file.bytes()),
      canonicalPath: file.canonicalPath ?? file.virtualPath ?? folder + "/" + scene + ".1s",
    };
  });
  if (!binding) throw Error("缺少 Play1SPanel");
  const { view, projection } = panelCamera(binding, width, height);
  const commands: OverlayCommand[] = [
    {
      kind: "play-1s-panel",
      node,
      binding,
      view,
      projection,
      viewport: { x: 0, y: 0, width, height },
      steps: ["clear-depth", "draw-scene", ...(binding.clearZAfter ? ["clear-depth"] : [])],
    },
  ];
  const scene = await Rw(binding, library, { convertClientCoordinates: false });
  const runtime = new Iw(binding, scene, 0) as OverlayPlayRuntime;
  const overlay = new fn(new Map([[node, runtime]]));
  let previous = -1;
  return {
    draw(renderer, tick) {
      if (tick < previous)
        (runtime as typeof runtime & { play: (a: number, b: number, t: number) => void }).play(0, 0, 0);
      previous = tick;
      if (renderer.domElement.width !== width || renderer.domElement.height !== height)
        renderer.setSize(width, height, false);
      renderer.clear();
      overlay.update(commands, tick);
      overlay.render(renderer, width, height);
    },
    dispose: () => overlay.dispose(),
  };
}

// Each original stage owns one offscreen GL surface. Use the client's camera,
// track timing and model hierarchy for embedded Play1SPanels.
export class PlayPanels {
  private renderer?: WebGLRenderer;
  private closed = false;
  private scenes = new Map<Node, Draw | undefined>();
  private active = new Map<Node, number>();
  private next = new Map<Node, number>();
  constructor(
    private library: BmlLibrary,
    private redraw: () => void,
  ) {}
  begin() {
    this.active = this.next;
    this.next = new Map();
  }
  show(ctx: CanvasRenderingContext2D, folder: string, node: Node, rect: Rect) {
    if (this.closed || rect.width < 1 || rect.height < 1 || !attribute(node, "scene")) return;
    const tick = performance.now();
    const first = this.active.get(node) ?? this.next.get(node) ?? tick;
    this.next.set(node, first);
    if (!this.scenes.has(node)) {
      this.scenes.set(node, undefined);
      void load(this.library, folder, node, rect)
        .then((scene) => {
          if (this.closed) {
            scene.dispose();
            return;
          }
          this.scenes.set(node, scene);
          this.next.delete(node);
          this.redraw();
        })
        .catch((err) => console.warn("场景载入失败", attribute(node, "scene"), err));
      return;
    }
    const scene = this.scenes.get(node);
    if (!scene) return;
    try {
      const renderer = (this.renderer ??= new WebGLRenderer({ alpha: true, antialias: true }));
      scene.draw(renderer, Math.round(tick - first));
      ctx.drawImage(renderer.domElement, rect.x, rect.y, rect.width, rect.height);
      if (attribute(node, "loop") === "true" || tick - first < 6000) this.redraw();
    } catch (e) {
      this.scenes.set(node, undefined);
      scene.dispose();
      console.warn("场景绘制失败", attribute(node, "scene"), e);
    }
  }
  dispose() {
    this.closed = true;
    for (const scene of this.scenes.values()) scene?.dispose();
    this.scenes.clear();
    this.renderer?.dispose();
    this.renderer?.forceContextLoss();
  }
}
