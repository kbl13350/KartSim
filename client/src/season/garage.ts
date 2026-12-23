import { activeBrowserSession, accountProfileSync } from "../account/account-runtime";
import { tr } from "../i18n/locale";
import { clipToStage, formatSb, mapTree, withAttributes, type BmlLibrary } from "../ui/bml-kit";
import { confirmGame, showGameToast, trapPopupKeys } from "../ui/game-popups";
import { ensureFeatureResources } from "../ui/resource-panel";
import { SeasonApi, seasonError, type Action, type GarageChoice, type GaragePart } from "./api";
import { place } from "./edit";
import { Original, attr, btn, nodeName, offset, STAGE, type Node, type Rect } from "./original";

export interface Garage {
  options: { catalog: { karts: { itemId: number }[] } };
  selected: { itemId: number };
  page: number;
  selectPage(page: "parts" | "level" | "factory"): void;
  updateControls(): void;
}
type Entry = GaragePart & { updated: number; alert?: boolean };
type Inventory = { items: Entry[]; pieces: Record<number, number>; costs: Record<number, number[]> };
type Options = {
  root: HTMLElement;
  library: BmlLibrary;
  signal: AbortSignal;
  view: Garage;
  parts?: boolean;
  currentKart(): number | undefined;
  play(): void;
};
const gui = "gui_/windowTemplate";
const stage = "stage_/disassemble";
const change = "dialog/partsChangeDialog";
const quality = ["", "终极", "稀有", "高级", "普通"];
const exchangeRows = ["normal", "rare", "legend", "unique"];
const cardKey = (p: GaragePart) => p.category + ":" + p.itemId;
const pageSize = 16;

// The client instantiates one 170px template for each quality in each
// column. The BML's 120px frame is its header before the rows are added.
function exchangeLayout(u: Original) {
  return mapTree(u.root("change"), (n) => {
    const k = nodeName(n);
    // content/config disables X to V1 exchange in the CN client.
    if (k === "exchangePartsPiece_X") return withAttributes(n, { visible: "false" });
    if (k === "partsChangeDlgFrame") return withAttributes(n, { windowSize: "1050 800" });
    if (k === "partsChangeGrayBgFrame") return withAttributes(n, { windowSize: "1020 746" });
    const row = exchangeRows.findIndex((s) => k.startsWith(s + "Template_"));
    if (row >= 0) return withAttributes(n, { adjust: "0 " + row * 170 });
  });
}
export function partTexture(p: GaragePart): string | undefined {
  const c = p.category;
  if (c >= 63 && c <= 66) {
    const kind = ["Engine", "Handle", "Wheel", "Booster"][c - 63];
    return "parts" + kind + "_" + (p.engine - 6) + p.quality;
  }
  if (c === 68 || c === 76) return "partsCoating" + (c === 76 ? "12_" : "_") + p.itemId;
  if (c === 69 || c === 77) return "partsTailLamp" + (c === 77 ? "12_" : "_") + p.itemId;
  if (c === 67 && p.itemId <= 2) return "partsPiece_" + p.itemId;
}
function picture(u: Original, p: GaragePart, r: Rect) {
  const key = partTexture(p);
  if (key) u.c.drawFitted(u.c.texture(key), r, 1.4);
  else u.item(p, r);
}

export async function disassemble(o: Options) {
  const session = activeBrowserSession();
  const { root, library, view, signal } = o;
  if (!session || signal.aborted) return;
  const api = new SeasonApi(session);
  const popup = { root, library, signal, dim: true };
  async function inventory() {
    const response = (await session!.requestJson("/api/garage/disassemble")) as Inventory;
    response.items = response.items.filter(
      (x) => x.category !== 3 || (x.itemId !== o.currentKart() && x.itemId !== view.selected.itemId),
    );
    return response;
  }
  if ((await accountProfileSync()?.settled()) === false) {
    showGameToast("车辆设置未保存，请稍后再试。", 2600, popup);
    return;
  }
  const [initial] = await Promise.all([inventory(), ensureFeatureResources(root, "disassemble")]);
  if (signal.aborted) return;
  let data = initial,
    parts = !!o.parts,
    filter = new Set([1, 2, 3, 4]),
    page = 0,
    exchange = false,
    busy = false;
  let quantity: Entry | undefined,
    results: GaragePart[] = [];
  const selected = new Map<string, GarageChoice>();
  const input = document.createElement("input");
  input.inputMode = "numeric";
  input.maxLength = 10;
  input.setAttribute("aria-label", tr("分解数量"));
  input.hidden = true;
  const list = () => data.items.filter((x) => (x.category === 3) !== parts && filter.has(x.quality));
  const pages = () => Math.max(1, Math.ceil(list().length / pageSize));
  let resolve: () => void;
  const done = new Promise<void>((r) => {
    resolve = r;
  });
  let next: "parts" | "level" | "factory" | undefined;
  const finish = (to?: typeof next) => {
    if (!busy) {
      next = to;
      resolve();
    }
  };
  function switchTab(value: boolean) {
    if (value === parts || busy) return;
    parts = value;
    selected.clear();
    page = 0;
    results = [];
    u.render();
  }
  function turn(step: number) {
    if (busy || exchange || quantity) return;
    page = Math.min(pages() - 1, Math.max(0, page + step));
    u.render();
  }
  const select = (p: Entry, count: number) => {
    selected.set(cardKey(p), { category: p.category, itemId: p.itemId, updated: p.updated, count });
    quantity = undefined;
    u.render();
  };
  function toggle(p: Entry) {
    if (busy) return;
    if (selected.delete(cardKey(p))) {
      u.render();
      return;
    }
    if (selected.size >= pageSize) {
      u.toast(tr("最多选择16项"));
      return;
    }
    if (p.category !== 3 && p.count > 1) {
      quantity = p;
      input.value = "1";
      u.render();
      input.focus();
      input.select();
    } else select(p, 1);
  }
  function confirmQuantity() {
    if (!quantity) return;
    const value = Number(input.value);
    if (!Number.isSafeInteger(value) || value < 1 || value > quantity.count) {
      u.toast(u.string("main", "errorDisassembleCount"));
      return;
    }
    select(quantity, value);
  }
  function cancel() {
    if (busy) return;
    if (quantity) quantity = undefined;
    else if (exchange) exchange = false;
    else return finish();
    u.render();
  }
  async function commit(action: Action, checks: string[]) {
    if (busy || signal.aborted) return;
    busy = true;
    u.render();
    try {
      for (const check of checks)
        if (!(await confirmGame(action.scrap ? "分解" : "兑换部件碎片", check, "确定", "取消", popup)))
          return;
      if (signal.aborted) return;
      const result = await api.submit(action);
      results = result.components ?? [];
      selected.clear();
      exchange = false;
      if (action.scrap?.some((x) => x.category === 3)) {
        const gone = new Set(action.scrap.map((x) => x.itemId));
        view.options.catalog.karts = view.options.catalog.karts.filter((x) => !gone.has(x.itemId));
        view.page = 0;
        if (!signal.aborted) view.updateControls();
      }
      await session!.refresh();
      if (!action.scrap && results[0]) u.toast(formatSb(u.string("change", "resultMsg"), results[0].name));
    } catch (err) {
      if (!signal.aborted) u.toast(seasonError(err));
    } finally {
      try {
        if (!signal.aborted) data = await inventory();
      } catch {
        if (!signal.aborted) u.toast("读取物品失败，请重新打开分解界面。");
      }
      for (const [key, row] of selected)
        if (!data.items.some((x) => cardKey(x) === key && x.updated === row.updated)) selected.delete(key);
      page = Math.min(page, pages() - 1);
      busy = false;
      if (!signal.aborted) u.render();
    }
  }
  function scrap() {
    if (!selected.size) return;
    const entries = data.items.filter((x) => selected.has(cardKey(x)));
    const rows = [...selected.values()];
    const count = rows.reduce((a, b) => a + b.count, 0);
    const names = entries.map(
      (x) => x.name + (selected.get(cardKey(x))!.count > 1 ? " × " + selected.get(cardKey(x))!.count : ""),
    );
    const checks = [
      names.join("、") +
        "||" +
        formatSb(u.string("main", "disassembleFeeMsg" + (parts ? "1" : "0")), count, "0", "0"),
    ];
    if (entries.some((x) => x.alert)) checks.push(u.string("main", "disassembleLevelMsg"));
    void commit({ action: "disassemble", scrap: rows }, checks);
  }
  function exchangeOne(engine: number, grade: number) {
    const price = data.costs[engine]![grade - 1]!;
    if ((data.pieces[engine] ?? 0) < price) {
      u.toast(u.string("change", "changeFailMsg"));
      return;
    }
    const text = engine === 8 ? "V1" : "X";
    void commit({ action: "pieceExchange", index: engine, stock: grade, price }, [
      formatSb(u.string("change", "confirmPartsChange"), price, text, text, quality[grade]!),
    ]);
  }
  function grid(u: Original, rect: Rect, out: boolean, grid: Node) {
    const [dx, dy] = (attr(grid, "alignMargin") ?? "0 0").split(" ").map(Number);
    const columns = Number(attr(grid, "alignSize"));
    const rows = out ? results : list().slice(page * pageSize, page * pageSize + pageSize);
    rows.forEach((p, i) => {
      const id = (out ? "result" : "card") + (p.engine === 9 ? "12" : "");
      const root = u.root(id),
        size = u.c.layout(root, rect);
      const r = offset(
        rect,
        (i % columns) * (size.width + dx!),
        Math.floor(i / columns) * (size.height + dy!),
        size.width,
        size.height,
      );
      const key = cardKey(p),
        choice = selected.get(key);
      // GarageCard textures contain several fixed-size horizontal frames.
      const hover = !out && u.c.hovered === "pick" + key;
      const x = hover || (!out && choice) ? 0 : size.width;
      const card = withAttributes(root, { uvRect: [x, 0, x + size.width, size.height].join(" ") });
      u.draw(
        id,
        {
          visible: (n, k) => {
            if (k === "selected") return !!choice && !out;
            if (k === "leftCount") return p.count > 1;
            if (k === "effect") return out;
            if (k === "growthKartIcon" || k === "riderOn") return false;
          },
          image: (_, k) => {
            if (k === "uniqueLevel") return u.c.texture("disassemble_img_itemGrade" + p.quality + "@zz");
            if (k === "disassembleResultCard") return u.c.texture("unique" + p.quality + "_x");
          },
          label: (_, k) =>
            k === "itemNameLabel"
              ? p.name
              : k === "leftCount"
                ? (choice && !out ? choice.count + " / " : "") + p.count
                : undefined,
          after: (_, k, box) => {
            if (k === "shopItemContainer") picture(u, p, box);
          },
        },
        r,
        out
          ? mapTree(card, (child) =>
              nodeName(child) === "itemNameLabel" && !attr(child, "textColor")
                ? withAttributes(child, { textColor: "255 30 30 30" })
                : undefined,
            )
          : card,
        id + i,
      );
      u.tooltip(r, p.name + (p.count > 1 ? " × " + p.count : ""));
      if (!out) u.c.addButton("pick" + key, r, p.name, () => toggle(p as Entry), busy);
    });
  }
  function paint(u: Original) {
    input.hidden = !quantity;
    u.draw("main", {
      visible: (_, k) => (k === "backGround_1920" ? true : undefined),
      draw: (n, k, r) => {
        if (k === "itemSelector" || k === "resultItemList") {
          grid(u, r, k === "resultItemList", n);
          return true;
        }
      },
      image: (_, k) =>
        k.startsWith("select_")
          ? u.c.texture("check_" + (filter.has(Number(k.slice(-1))) ? 4 : 1))
          : undefined,
      label: (n, k) =>
        attr(n, "stringPos") && attr(n, "textAlign") === "vcenter"
          ? null
          : k === "pageInfo"
            ? page + 1 + "/" + pages()
            : k === "feeInfo"
              ? "0"
              : undefined,
      after: (n, k, r) => {
        const pos = attr(n, "stringPos"),
          key = /^#sb\((.+)\)$/.exec(attr(n, "text") ?? "")?.[1];
        if (pos && key && attr(n, "textAlign") === "vcenter") {
          const x = Number(pos.split(" ")[0]);
          u.c.drawLabel(
            withAttributes(n, { textAlign: "left;vcenter" }),
            u.string("main", key),
            offset(r, x, 0, r.width - x),
            u.c.state("main." + k, k === "partsComposite", k === "partsDisassemble"),
          );
        }
      },
      button: (_, k) => {
        if (k === "partsInstall") return btn("部件", () => finish("parts"), busy);
        if (k === "partsDisassemble") return btn("分解", () => {}, false, true);
        if (k === "kartLevelUp") return btn("升级", () => finish("level"), busy);
        if (k === "partsFactory") return btn("改装", () => finish("factory"), busy);
        if (k === "partsComposite") return btn("合成", () => {}, true);
        if (k === "kartView" || k === "partsView")
          return btn(
            k === "partsView" ? "部件列表" : "车辆列表",
            () => switchTab(k === "partsView"),
            busy,
            parts === (k === "partsView"),
          );
        if (k === "partsChange")
          return btn(
            "兑换部件碎片",
            () => {
              exchange = true;
              u.render();
            },
            busy,
          );
        if (k === "disassembleStart") return btn("开始分解", scrap, busy || !selected.size);
        if (k === "leftKartPage" || k === "rightKartPage") {
          const prev = k === "leftKartPage";
          return btn(
            prev ? "上一页" : "下一页",
            () => turn(prev ? -1 : 1),
            busy || (prev ? page === 0 : page + 1 === pages()),
          );
        }
        if (k.startsWith("select_")) {
          const q = Number(k.slice(-1));
          return btn(
            quality[q]!,
            () => {
              if (!filter.delete(q)) filter.add(q);
              page = 0;
              u.render();
            },
            busy,
          );
        }
      },
    });
    if (exchange) {
      u.modal();
      u.draw(
        "change",
        {
          label: (_, k) =>
            k.startsWith("partsPieceCount_") ? String(data.pieces[k.endsWith("_X") ? 7 : 8] ?? 0) : undefined,
          button: (_, k) => {
            const i = exchangeRows.findIndex((s) => k.startsWith(s + "ChangeButton_"));
            if (i >= 0) {
              const engine = k.endsWith("_X") ? 7 : 8,
                grade = 4 - i;
              return btn(
                u.string("change", "partsTitle" + (i + 1) + "_" + (engine === 8 ? "V1" : "X")),
                () => exchangeOne(engine, grade),
                busy,
              );
            }
          },
        },
        STAGE,
        layout,
      );
    }
    if (quantity) {
      const p = quantity;
      u.modal();
      u.draw("quantity", {
        label: (_, k) =>
          k === "partsPieceExchangeDlgFrame"
            ? "分解数量"
            : k === "partsPieceText"
              ? p.name + "|" + p.count
              : undefined,
        button: (_, k) => {
          if (k === "okButton") return btn("确定", confirmQuantity);
          if (k === "cancelButton") return btn("取消", cancel);
          if (k === "addCountBtn" || k === "subCountBtn")
            return btn(k === "addCountBtn" ? "+" : "-", () => {
              input.value = String(
                Math.max(1, Math.min(p.count, (Number(input.value) || 0) + (k === "addCountBtn" ? 1 : -1))),
              );
            });
        },
        after: (n, k, r) => {
          if (k === "acquirePartsPieceCount") place(u, n, r, input);
        },
      });
    }
  }
  const u = await Original.load({
    root,
    library,
    session,
    title: "分解",
    embedded: true,
    windows: {
      main: stage + "/stage_1600",
      card: gui + "/disassembleItemCard",
      card12: gui + "/disassembleItemCard12",
      result: gui + "/disassembleResultCard",
      result12: gui + "/disassembleResultCard12",
      change: change + "/partsChangeDialog@zz",
      quantity: [change + "/partsPieceExchangeDialog@zz", "partsChangeDialog_stringBag"],
    },
    folders: [stage, gui, change, "stage_/garageX", "stuff2_/parts"],
    cancel,
    paint,
    play: o.play,
    wheel: turn,
  });
  if (signal.aborted) {
    u.dispose();
    return;
  }
  const layout = exchangeLayout(u);
  u.c.element.append(input);
  clipToStage(u.c.element, [{ ...STAGE, height: 834 }]);
  const unlock = trapPopupKeys(u.c.element, {
    cancel,
    key: (e) => {
      if (e.key === "Enter" && quantity) {
        e.preventDefault();
        confirmQuantity();
      }
    },
  });
  const abort = () => resolve();
  signal.addEventListener("abort", abort, { once: true });
  try {
    u.render();
    u.c.focus();
    await done;
  } finally {
    signal.removeEventListener("abort", abort);
    unlock();
    u.dispose();
  }
  if (next && !signal.aborted) view.selectPage(next);
}
