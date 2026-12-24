import type { BrowserAccountSession } from "../account/browser-session";
import { tr } from "../i18n/locale";
import {
  Original,
  STAGE,
  attr,
  btn,
  named,
  nodeName,
  offset,
  type Node,
  type Rect,
  type Windows,
} from "../season/original";
import { mapTree, withAttributes } from "../ui/bml-kit";
import type { BingoSet, BingoState } from "./bingo-api";
import type { LotteryItem } from "./lottery-api";
import { itemsLine } from "./lottery-model";
import type { LotteryShell } from "./lottery-shell";

export const boardFolder = "dialog/bingoGachaDialog";
export const setsFolder = "dialog/bingoGachaMultisetDialog";
const releaseDialogs = {
  start: "startDialog",
  reward: "rewardDialog",
  mileage: "mileagePrizeDialog",
  alert: "lotteryAlertDialog",
  choose: "bingoGachaSetSelect@cn",
  info: "bingoGachaSetShowAllRewars@cn",
  select: "bingoGachaSetSelectAskStart@cn",
  warning: "bingoGachaSetStartWarning@cn",
} as const;
export type BingoDialog =
  | { kind: "start" | "warning" }
  | { kind: "info" | "choose"; state: BingoState }
  | { kind: "select"; set: BingoSet }
  | { kind: "alert"; missing: string; next: string }
  | { kind: "reward" | "mileage"; items: LotteryItem[]; message: string };

type Answer = "ok" | "change" | number | undefined;

/** The native GridSelectorDivLoad is populated at runtime. Its item template,
 * margin and section determine the minimum width of a five-column dialog. */
export function bingoGrid(root: Node, card: Node, count: number) {
  const grid = named(root, "itemSelector");
  const [, , width, height] = attr(card, "windowRect")!.split(/\s+/).map(Number) as [
    number,
    number,
    number,
    number,
  ];
  const gap = Number(attr(grid, "alignMargin")!.split(" ")[0]);
  const columns = Math.min(Number(attr(grid, "alignSize")), count);
  const span = width * columns + gap * Math.max(0, columns - 1);
  const section = Number(attr(named(root, "line"), "leftTopWH")!.split(" ")[2]);
  // The caption frame has two 18px sides. Its Section is authored at full width.
  const client = Math.max(section, span + gap * 2);
  const resized = mapTree(root, (n) => {
    const key = nodeName(n);
    if (n.name !== "CaptionWindow" && key !== "bg" && key !== "line") return;
    const pos = attr(n, "leftTopWH")!.split(" ");
    pos[2] = String(n.name === "CaptionWindow" ? client + 36 : client);
    return withAttributes(n, { leftTopWH: pos.join(" ") });
  });
  return {
    root: resized,
    card: { ...card, name: "ImageButton" },
    place: (r: Rect, index: number): Rect =>
      offset(r, (r.width - span) / 2 + index * (width + gap), 0, width, height),
  };
}

export class BingoDialogs {
  constructor(private shell: LotteryShell) {}
  show(spec: BingoDialog): Promise<Answer> {
    const multi = releaseDialogs[spec.kind].startsWith("bingoGachaSet");
    const folder = multi ? setsFolder : boardFolder;
    const bag = multi ? "bingoGachaSetSelect_stringBag" : "bingoGacha_stringBag";
    const windows: Windows = { main: [folder + "/" + releaseDialogs[spec.kind], bag] };
    if ("state" in spec) windows.card = [folder + "/bingoGachaSetSelectButton@cn", bag];
    return this.shell.popup<Answer>(async (context) => {
      if (context.signal.aborted) return;
      let resolve!: (value: Answer) => void;
      const pending = new Promise<Answer>((r) => {
        resolve = r;
      });
      const cancel = () => resolve(undefined);
      let grid: ReturnType<typeof bingoGrid> | undefined;
      const u = await Original.load({
        library: context.library,
        root: context.root,
        session: this.shell.options.session as BrowserAccountSession,
        title: tr(
          spec.kind === "choose" ? "选择BINGO面板" : spec.kind === "info" ? "BINGO规则" : "BINGO活动",
        ),
        windows,
        folders: [boardFolder, setsFolder],
        cancel,
        play: context.onActivate,
        key: (e) => {
          if (e.key === "Enter" && !e.repeat && spec.kind !== "choose") resolve("ok");
        },
        paint: (ui) => {
          const label = (set: BingoSet | undefined, name: string) => {
            if (!set) return;
            if (name === "lastRewardStockName") return itemsLine(set.rewards);
            if (name === "needMileage")
              return ui.string("main", "needMileage").replace("%d", String(set.mileagePoints));
          };
          const picture = (set: BingoSet, r: Rect) =>
            ui.item(set.rewards[0], offset(r, 16, 36, r.width - 32, r.height - 72), itemsLine(set.rewards));
          ui.draw(
            "main",
            {
              button: (_n, k) => {
                if (k === "ok" || k === "okButton") return btn("确定", () => resolve("ok"));
                if (k === "cancel" || k === "cancelButton") return btn("取消", cancel);
                if (k === "changeBingoSet") return btn("更换面板", () => resolve("change"));
              },
              image: (_n, k) =>
                /^led_\d+$/.test(k) ? ui.c.texture(lampTexture(Number(k.slice(4)))) : undefined,
              label: (_n, k) => {
                if ("state" in spec && k === "myMileage") return String(spec.state.points);
                if ("set" in spec) return label(spec.set, k);
                if ("items" in spec) {
                  if (k === "itemName") return itemsLine(spec.items);
                  if (k === "rewardText") return ui.string("main", spec.message);
                  if (k === "rewardStr1")
                    return ui.string("main", "mileagePrizeDlgMsg1").replace("%s", itemsLine(spec.items));
                }
                if (spec.kind === "alert") {
                  if (k === "alertStr1")
                    return ui.string("main", "mileageAlertDlgMsg1").replace("%s", spec.missing);
                  if (k === "alertStr2")
                    return ui.string("main", "mileageAlertDlgMsg2").replace("%s", spec.next);
                }
              },
              draw: (_n, k, r) => {
                if (k === "itemSelector" && grid && "state" in spec) {
                  const layout = grid;
                  spec.state.sets.forEach((set, index) => {
                    ui.draw(
                      "card",
                      {
                        button: (_n, key) =>
                          key === "bingoGachaSetSelectBtn" && spec.kind === "choose"
                            ? btn(
                                itemsLine(set.rewards),
                                () => resolve(set.id),
                                false,
                                spec.state.setId === set.id,
                              )
                            : undefined,
                        label: (_n, key) => label(set, key),
                        draw: (_n, key, box) => {
                          if (key === "itemPanel") {
                            picture(set, box);
                            return true;
                          }
                        },
                      },
                      layout.place(r, index),
                      layout.card,
                      "set" + set.id,
                    );
                  });
                  return true;
                }
                if (k === "itemPanel" && "set" in spec) {
                  picture(spec.set, r);
                  return true;
                }
                if ((k === "rewardItemPanel" || k === "item") && "items" in spec) {
                  ui.item(spec.items[0], r, itemsLine(spec.items));
                  return true;
                }
              },
            },
            STAGE,
            grid?.root,
          );
        },
      });
      let timer: number | undefined;
      try {
        if (context.signal.aborted) return;
        context.signal.addEventListener("abort", cancel, { once: true });
        if ("state" in spec) grid = bingoGrid(u.root("main"), u.root("card"), spec.state.sets.length);
        if (spec.kind === "start" || spec.kind === "reward") timer = window.setInterval(() => u.queue(), 165);
        u.render();
        return await pending;
      } finally {
        if (timer !== undefined) window.clearInterval(timer);
        context.signal.removeEventListener("abort", cancel);
        u.dispose();
      }
    }, undefined);
  }
}

export function lampTexture(index: number) {
  return "조명_0" + (1 + ((Math.floor(performance.now() / 165) + index) % 3));
}
