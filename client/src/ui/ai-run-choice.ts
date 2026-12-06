import { node, nodeName, type BmlLibrary, type Node, type NodeState, type WindowView } from "./bml-kit";
import { button, loadWindow } from "./resource-window";

/** 查看跑法: the run's 指法 replayed in the race itself. 对战: the run as the player's Ghost. */
export type AIRunChoice = "view" | "versus";

export interface AIRunChoiceOptions {
  library: BmlLibrary; root: HTMLElement;
  /** Whose run this is, in one line. */
  summary: string;
  /** 对战 needs a finished run with its recording. */
  versus: boolean;
  /** Called once: the choice, or nothing when the dialog is closed. */
  onChoose(choice?: AIRunChoice): void;
}

export function aiRunChoiceDefinition(): Node {
  const label = (name: string, y: number, bold = false) => node("Label", { name, windowSize: "424 24", adjust: `0 ${y}`,
    textRender: bold ? "bold14" : "bold12", textColor: "42 55 80", textAlign: "left|vcenter" });
  const choice = (name: string, y: number) => node("TextButton", { name, windowSize: "424 36", adjust: `0 ${y}`, textRender: "bold16" });
  return node("Panel", { windowRect: "fullscreen", color: "130 0 0 0", alphaBlend: "true" }, [
    node("CaptionWindow", { name: "aiChoiceDialog", windowRect: "0 0 480 312", frame: "CaptionDialog", caption: "AI 榜",
      captionPos: "0 1", align: "center", setCloseButton: "closeButton", textRender: "bold" }, [
      label("summary", 4, true),
      choice("view", 40), label("viewHint", 78),
      choice("versus", 118), label("versusHint", 156),
      node("TextButton", { name: "close", windowSize: "114 30", adjust: "310 204", textRender: "bold14" }),
    ]),
  ]);
}

/** The two things a run on the AI 榜 can be opened for. */
export class AIRunChoiceDialog {
  private view?: WindowView;
  private done = false;
  private constructor(private readonly options: AIRunChoiceOptions) {}

  static async open(options: AIRunChoiceOptions): Promise<AIRunChoiceDialog> {
    const dialog = new AIRunChoiceDialog(options);
    const view = await loadWindow(options.library, options.root, aiRunChoiceDefinition(), "AI 榜",
      () => dialog.finish(), entry => dialog.state(entry));
    if (dialog.done) view.dispose();
    else { dialog.view = view; view.show(); }
    return dialog;
  }

  dispose(): void { this.finish(); }

  private finish(choice?: AIRunChoice): void {
    if (this.done) return;
    this.done = true; this.view?.dispose(); this.view = undefined; this.options.onChoose(choice);
  }

  private state(entry: Node): NodeState {
    switch (nodeName(entry)) {
      case "summary": return { text: this.options.summary };
      case "view": return button("查看跑法", () => this.finish("view"));
      case "viewHint": return { text: "在比赛画面里重跑这份指法，同时显示 AI 按下的键。" };
      case "versus": return button("与 AI 对战", () => this.finish("versus"), !this.options.versus);
      case "versusHint": return { text: this.options.versus ? "AI 作为影子出现在赛道上，你用自己的车正常比赛。"
        : "这份指法没有完赛录像，不能对战。" };
      case "close": return button("取消", () => this.finish());
      case "closeButton": return { label: "关闭", action: () => this.finish() };
      default: return {};
    }
  }
}
