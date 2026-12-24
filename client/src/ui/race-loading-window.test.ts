import assert from "node:assert/strict";
import test from "node:test";
import { paintLoadingWindow } from "./race-loading-window";
import type { Node } from "./bml-kit";

const make = (name: string, fields: Record<string, string>, children: Node[] = []): Node => ({
  name,
  attributes: Object.entries(fields).map(([name, value]) => ({ name, value })),
  children,
});

function render(progress?: string) {
  const calls: unknown[][] = [];
  const context = {
    canvas: { width: 1920, height: 1080 },
    save() {},
    restore() {},
    scale(...args: number[]) {
      calls.push(["scale", ...args]);
    },
    drawImage(_image: unknown, ...args: number[]) {
      calls.push(["image", ...args]);
    },
    measureText() {
      return { width: 9 };
    },
    strokeText() {},
    fillText(text: string, x: number, y: number) {
      calls.push(["glyph", text, x, y, this.fillStyle]);
    },
    fillStyle: "",
  };
  const label = {
    windowSize: "100 30",
    adjust: "30 0",
    align: "right;bottom",
    textAlign: "right",
    textRender: "outline16",
    textColor: "yellow",
    textColor2: "black",
  };
  paintLoadingWindow(
    context as unknown as CanvasRenderingContext2D,
    {
      root: make("ImageBoard", { windowRect: "fullscreen" }, [
        make("Panel", { texture: "logo", leftTopTex: "0 0" }),
        make("Label", { ...label, visible: "false", text: "#sb(unused)" }),
        make("Label", { ...label, visible: "true", text: "#sb(loadingIngStr)" }),
      ]),
      strings: new Map([
        ["loadingIngStr", "出发"],
        ["unused", "不显示"],
      ]),
      logo: { image: {} as CanvasImageSource, width: 134, height: 60 },
    },
    progress,
  );
  return calls;
}

test("比赛加载窗沿用客户端标志、文字颜色和右下锚点，隐藏提示不参与绘制", () => {
  const out = render();
  assert.deepEqual(out.slice(0, 2), [
    ["scale", 1.2, 1.2],
    ["image", 0, 0, 134, 60],
  ]);
  assert.equal(
    out
      .slice(2)
      .map((row) => row[1])
      .join(""),
    "出发",
  );
  assert.equal(out[2]![4], "yellow");
  assert.ok(Number(out[2]![2]) > 1500 && Number(out[2]![3]) > 870);
  assert.equal(
    render("6/8")
      .slice(2)
      .map((row) => row[1])
      .join(""),
    "6/8",
  );
});
