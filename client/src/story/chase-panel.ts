import type { WebGLRenderer } from "three";
import { T, d5, dn, dt, lt, p2, s2 } from "../generated/formats.js";
import { U1, fn } from "../generated/library.js";
import { tr } from "../i18n/locale";
import { labelStyle } from "../ui/item-hud-assets";
import { HudTextRasterizer } from "../ui/item-hud-text";

/**
 * The scenario HUD's numeric panels, drawn with the same overlay renderer
 * as the race HUD (library.js fn, 1600×900). The default is tracingPanel,
 * the distance to the Tracing / Escape rival.
 */

interface Node { name: string; attributes: Array<{ name: string; value: string }>; children: Node[] }
interface ResourceFile { bytes(): Promise<Uint8Array> }
export interface ChasePanelLibrary { canonicalCandidates(path: string): ResourceFile[] }

/** stage.bml monocoque addResFolder, the CN overlay first (sn_거리@cn reads 距离 … 米). */
const TEXTURE_ROOTS = ["zeta_/cn/stage/common", "stage_/common", "stage_/common/icon",
  "stage_/speedIndiGame", "stage_/itemIndiGame", "stage_/snDriveGame"];

function named(root: Node, name: string): Node {
  const hits: Node[] = [];
  const stack = [root];
  while (stack.length) {
    const node = stack.pop()!;
    if (T(node, "name") === name) hits.push(node);
    stack.push(...node.children);
  }
  if (hits.length !== 1) throw new Error(`故事任务面板 ${name} 数量必须为 1，实际 ${hits.length}。`);
  return hits[0]!;
}

function textureNames(root: Node): string[] {
  const names = new Set<string>();
  const stack = [root];
  while (stack.length) {
    const node = stack.pop()!;
    const texture = T(node, "texture") as string | undefined;
    if (texture) names.add(texture);
    stack.push(...node.children);
  }
  return [...names].sort();
}

const panels = {
  chase: ["snDriveGame", "mq_window@zz", "tracingPanel", "tracingLeft"],
  speed: ["snCheckPoint", "mq_window@zz", "chSpeedPanel", "chSpeed"],
  passed: ["snCheckPoint", "mq_window@zz", "okSpeedPanel", "okSpeed"],
  bonus: ["snCheckPoint", "mq_window@zz", "timeCheckPanel", "timeCheckLeft"],
  ammo: ["speedIndiGame", "collisionMission", "mission", "count"],
  collisions: ["speedIndiGame", "collisionMission", "mission", "count"],
} as const;

/** The overlay renderer accepts Panel textures. Rasterize the delivery
 * objective once, with the Label's original outline, alignment and bounds. */
function collisionCaption(panel: Node, textures: Map<string, unknown>, limit: number, ammo = false): void {
  const label = named(panel, "missionText");
  const box = lt(label);
  const style = labelStyle(label, T);
  const image = new HudTextRasterizer().draw({ style, maxWidth: box.width,
    text: ammo ? "剩余导弹" : tr("撞击次数%s次以内").replace("%s", String(limit)) });
  if (!image) {
    panel.children = panel.children.filter(child => child !== label);
    return;
  }
  const left = box.left + Math.floor((box.width - image.width) / 2);
  textures.set("missionText", image);
  label.name = "Panel";
  label.attributes = [{ name: "texture", value: "missionText" }, { name: "leftTopTex", value: `${left} 0` },
    { name: "alphaBlend", value: "true" }, { name: "align", value: "vcenter" }];
}

export class ChasePanel {
  private text?: string;
  private readonly overlay = new fn(new Map());

  private constructor(private readonly tree: unknown, private readonly panel: Node,
    private readonly digits: Node, private readonly textures: Map<string, unknown>) {}

  static async load(library: ChasePanelLibrary, kind: keyof typeof panels = "chase",
    maxCollisions = 0): Promise<ChasePanel> {
    const [folder, file, name, digitName] = panels[kind];
    const window = s2(await (U1(library, [`stage_/${folder}`], file, ".bml") as
      ResourceFile).bytes()) as Node;
    // Only the panel's subtree: the fullscreen root does not lay out on its own.
    const panel = named(window, name);
    const digits = named(panel, digitName);
    const textures = new Map(await Promise.all(textureNames(panel).map(async name =>
      [name, await p2(await (U1(library, TEXTURE_ROOTS, name) as ResourceFile).bytes())] as const)));
    if (kind === "collisions" || kind === "ammo") collisionCaption(panel, textures, maxCollisions, kind==="ammo");
    return new ChasePanel(d5(panel, textures), panel, digits, textures);
  }

  /** Value to show, or undefined to hide the panel. */
  set(value: number | undefined): void {
    this.text = value === undefined ? undefined
      : String(Math.min(999, Math.max(0, Math.round(value))));
  }

  reset(): void {
    this.text = undefined;
    this.overlay.update([], 0);
  }

  render(renderer: WebGLRenderer, nowMs: number, width: number, height: number): void {
    const text = this.text;
    if (text === undefined) return;
    const commands = dt(dn(this.tree, width, height, {
      // The release panel ships visible="false"; the stage turns it on.
      visibility: (node: Node) => node === this.panel ? true : undefined,
      text: (node: Node) => node === this.digits ? text : undefined,
    }), this.textures, undefined);
    this.overlay.update(commands, Math.trunc(nowMs) >>> 0);
    this.overlay.render(renderer, width, height);
  }

  dispose(): void {
    this.reset();
    this.overlay.dispose();
  }
}
