import { node, nodeName, type BmlLibrary, type Node, type NodeState, type WindowView } from "./bml-kit";
import { button, loadWindow } from "./resource-window";
import { translateItemName } from "../i18n/item-names";
import { searchAIKarts, type AIKart } from "../timeattack/ai-run-selection";

const PAGE_SIZE = 12;
function definition(): Node {
  const control = (name: string, x: number, y: number, width: number, kind = "TextButton") =>
    node(kind, { name, windowSize: `${width} 32`, adjust: `${x} ${y}`, textRender: "bold14",
      textColor: "42 55 80", textAlign: "left|vcenter" });
  return node("Panel", { windowRect: "fullscreen", color: "130 0 0 0", alphaBlend: "true" }, [
    node("CaptionWindow", { windowRect: "0 0 800 620", frame: "CaptionDialog", caption: "选择车辆",
      captionPos: "0 1", align: "center", setCloseButton: "closeButton", textRender: "bold" }, [
      control("hint", 0, 4, 744, "Label"), control("search", 0, 44, 744, "Edit"),
      ...Array.from({ length: PAGE_SIZE }, (_, i) => control(`kart${i}`, i % 2 * 376, 88 + Math.floor(i / 2) * 54, 368)),
      control("selected", 0, 420, 744, "Label"),
      control("prev", 0, 462, 100), control("page", 110, 462, 150, "Label"), control("next", 270, 462, 100),
      control("cancel", 480, 510, 120), control("confirm", 616, 510, 128),
    ]),
  ]);
}

/** A dedicated stock-only selector; no garage tuning controls or profile writes. */
export class AIKartPicker {
  private view?: WindowView;
  private query = "";
  private page = 0;
  private selected?: AIKart;
  private closed = false;
  private constructor(private readonly karts: AIKart[], selectedId: number | undefined,
    private readonly done: (kart?: AIKart) => void) {
    this.selected = this.filtered().find(kart => kart.itemId === selectedId);
    if (this.selected) this.page = Math.floor(this.filtered().indexOf(this.selected) / PAGE_SIZE);
  }
  static async open(library: BmlLibrary, root: HTMLElement, karts: AIKart[], selectedId: number | undefined,
    done: (kart?: AIKart) => void): Promise<AIKartPicker> {
    const picker = new AIKartPicker(karts, selectedId, done);
    picker.view = await loadWindow(library, root, definition(), "AI 榜选择车辆", () => picker.dispose(), entry => picker.state(entry));
    picker.view.show(); return picker;
  }
  dispose(): void { this.finish(); }
  private finish(kart?: AIKart): void {
    if (this.closed) return;
    this.closed = true; this.view?.dispose(); this.done(kart);
  }
  private filtered(): AIKart[] { return searchAIKarts(this.karts, this.query); }
  private state(entry: Node): NodeState {
    const name = nodeName(entry), rows = this.filtered(), match = /^kart(\d+)$/.exec(name);
    if (match) {
      const kart = rows[this.page * PAGE_SIZE + Number(match[1])];
      return kart ? button(`${kart === this.selected ? "● " : ""}${translateItemName(kart.title)}`, () => {
        this.selected = kart; this.view?.render();
      }) : { visible: false };
    }
    switch (name) {
      case "hint": return { text: "所有车辆使用原厂参数，禁止改装；纸箱车不可选。" };
      case "search": return { label: "搜索车辆名称或编号", input: { maxLength: 80, value: this.query, change: (value: string) => {
        this.query = value; this.page = 0; this.view?.render();
      } } };
      case "selected": return { text: this.selected ? `已选：${translateItemName(this.selected.title)}（原厂）` : "请选择一辆原厂车辆。" };
      case "prev": return button("上一页", () => { this.page--; this.view?.render(); }, this.page <= 0);
      case "next": return button("下一页", () => { this.page++; this.view?.render(); }, (this.page + 1) * PAGE_SIZE >= rows.length);
      case "page": return { text: `${this.page + 1}/${Math.max(1,Math.ceil(rows.length / PAGE_SIZE))} · ${rows.length} 辆` };
      case "confirm": return button("确认车辆", () => this.finish(this.selected), !this.selected);
      case "cancel": return button("取消", () => this.dispose());
      case "closeButton": return { label: "取消", action: () => this.dispose() };
      default: return {};
    }
  }
}
