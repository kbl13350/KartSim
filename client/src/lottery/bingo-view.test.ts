import assert from "node:assert/strict";
import test from "node:test";
import type { AccountSession } from "../account/account-session";
import { tr } from "../i18n/locale";
import { imageVar } from "../shop/shop-assets";
import { attr, ShopLayout, type ShopNode } from "../shop/shop-original";
import { installShopTestDom, TestElement, TestEvent } from "../shop/shop-test-dom";
import { BingoView, nativeLineIndex, prepareBingoWindow, type BingoAssets } from "./bingo-view";
import type { BingoState } from "./bingo-api";
import { LotteryApi } from "./lottery-api";

const node = (name: string, attributes: Record<string, string> = {}, children: ShopNode[] = []): ShopNode =>
  ({ name, text: "", attributes: Object.entries(attributes).map(([name, value]) => ({ name, value })), children });
const named = (name: string, kind = "Container", children: ShopNode[] = []) =>
  node(kind, { name, leftTopWH: "0 0 90 90" }, children);

/** Small checked-in native-layout fixture: no private/ignored release files required. */
function assets(): BingoAssets {
  const window = node("Container", { windowSize: "fullscreen", visible: "false" }, [
    node("Container", { windowRect: "0 0 1054 834", align: "center" }, [
      node("ImageBoard", { image: "bg2@zz", leftTopTex: "0 0" }),
      node("ImageBoard", { image: "bg2@zz", leftTopTex: "0 0" }),
      named("warning", "ColorLabel"),
      named("BingoItemCont", "ItemWindow", [named("itemName", "Label")]),
      named("LotteryItemCont", "ItemWindow", [named("itemCount", "Label")]),
      named("lastNum", "ImageBoard"),
      named("numBoard", "Container", [
        ...Array.from({ length: 25 }, (_, i) => node("ImageBoard", { name: `pos${i}`, image: "White_1",
          leftTopTex: `${i % 5 * 95} ${Math.floor(i / 5) * 95}` })),
        node("Container", { name: "lines", leftTopWH: "-194 -125 100 100" },
          Array.from({ length: 12 }, (_, i) => node("Window", { name: `line${i}`, leftTopWH: "631 178 400 18",
            frame: "BlueGuage", visible: "false", rotateY: "180" }))),
      ]),
      ...Array.from({ length: 12 }, (_, i) => named(`lineReward${i}`, "Container", [
        named("item", "ItemWindow"), named("cover", "ImageBoard"), named("recved", "ImageBoard"),
      ])),
      ...["ok", "BtnUseLottery", "BtnMultiUseLottery", "BtnStopMultiUseLottery", "BtnChangeBingoGachaSet",
        "lotteryMileagePrize", "lotteryMileageInfo"].map(name => named(name, "ImageButton")),
      named("LotteryMileageReward", "ItemWindow"), named("lotteryMileageRewardName", "Label"),
      named("lotteryMileageCount", "Label"), named("progressText", "Label"), named("progressBar", "Panel"),
    ]),
  ]);
  const picker = node("Container", { windowSize: "fullscreen", visible: "false" }, [
    node("CaptionWindow", { leftTopWH: "0 0 725 485", align: "center", frame: "CaptionDialog" }, [
      named("bg", "Panel"), node("Window", { name: "line", frame: "Section", leftTopWH: "0 373 1164 1" }),
      named("myMileage", "Label"),
      node("GridSelectorDivLoad", { name: "itemSelector", windowSize: "720 600" }),
      node("Label", { leftTopWH: "0 370 610 62", align: "hcenter", text: "更换面板说明|所有面板共享积分" }),
    ]),
  ]);
  const card = node("BingoGachaSetSelectButton", { name: "bingoGachaSetSelectBtn", windowRect: "0 0 224 244",
    autoLoadImage: "bingo_slot_0" }, [named("lastRewardStockName", "Label"), named("needMileage", "Label"),
    named("itemPanel", "ItemWindow")]);
  const art = { properties: new Map<string, string>(), sizes: new Map([
    ["bg2@zz", { width: 1054, height: 834 }], ["White_1", { width: 90, height: 90 }],
  ]) };
  return { window: prepareBingoWindow(window, art.sizes), picker: prepareBingoWindow(picker, art.sizes),
    card: prepareBingoWindow(card, art.sizes), art };
}

function state(): BingoState {
  const reward = { category: 3, itemId: 1609, name: "最终奖励车辆", count: 1, days: 0 };
  return {
    activity: { open: true, enabled: true }, eventId: 16, setId: 1, points: 2,
    sets: Array.from({ length: 5 }, (_, i) => ({ id: i + 1, mileagePoints: 900, rewards: [reward] })),
    board: {
      round: 1, cells: Array.from({ length: 25 }, (_, index) => ({ index, number: index + 26, marked: false })),
      lines: Array.from({ length: 12 }, (_, index) => ({ index,
        cells: index < 5 ? Array.from({ length: 5 }, (_, i) => index * 5 + i)
          : index < 10 ? Array.from({ length: 5 }, (_, i) => i * 5 + index - 5)
          : index === 10 ? [0, 6, 12, 18, 24] : [4, 8, 12, 16, 20],
        stockId: index + 1, rewards: [{ ...reward, itemId: 1610 + index }], complete: false, rewarded: false })),
      completedLines: [], rewardedLines: [], lastNumber: null, complete: false,
    },
    canSelect: true, canClaimMileage: false,
    materials: {
      regular: { category: 24, itemId: 1241, name: "普通宝石", owned: 20 },
      event: { category: 24, itemId: 1242, name: "活动宝石", owned: 2 },
      key: { category: 24, itemId: 862, name: "幸运轮胎", owned: 20 },
    },
    packs: [{ stockId: 1, name: "宝石礼包", currency: "coupon", price: 10, items: [reward] }],
    daily: { available: true, claimed: false, items: [reward] }, serverTime: 1_800_000_000_000,
  };
}
function result(bingo: BingoState) {
  return { bingo, draws: [], prizes: [], wallet: { coupon: 10, lucci: 20, koin: 30 }, holdings: {}, counters: {} };
}
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

function setup() {
  const dom = installShopTestDom(), listeners = new Set<() => void>();
  const requests: Array<{ path: string; body?: Record<string, unknown> }> = [];
  const notices: string[] = [], confirmations: string[] = [];
  const current = state();
  let handle = async (path: string, _body?: Record<string, unknown>): Promise<unknown> =>
    path.endsWith("/bingo") ? current : result(current);
  let refreshes = 0, closed = 0;
  const api = new LotteryApi({ async requestJson(path, init) {
    const body = init?.body ? JSON.parse(String(init.body)) as Record<string, unknown> : undefined;
    requests.push({ path, ...(body ? { body } : {}) });
    return handle(path, body);
  } });
  const session = { summary: () => ({}), refresh: async () => { refreshes++; },
    subscribe(listener: () => void) { listeners.add(listener); return () => listeners.delete(listener); },
  } as unknown as AccountSession;
  const view = new BingoView({ root: dom.document.body as unknown as HTMLElement, library: {}, session, api,
    onClose: () => { closed++; } }, assets());
  view.shell.mount();
  view.shell.showNotice = message => { notices.push(message); };
  view.shell.confirm = async (_title, message) => { confirmations.push(message); return true; };
  // The production shell uses closest for hover/click sounds; this DOM shim intentionally has no CSS traversal.
  const closest = Object.getOwnPropertyDescriptor(TestElement.prototype, "closest");
  Object.defineProperty(TestElement.prototype, "closest", { configurable: true, value(this: TestElement) {
    for (let parent: TestElement | null = this; parent; parent = parent.parentElement)
      if (parent.tagName === "BUTTON" && !parent.disabled) return parent;
    return null;
  } });
  return { dom, view, current, requests, notices, confirmations, listeners,
    refreshes: () => refreshes, closed: () => closed,
    handle(fn: typeof handle) { handle = fn; },
    el(name: string) { return view.shell.stage.querySelector(`[data-name="${name}"]`)! as unknown as TestElement; },
    close() {
      view.dispose();
      if (closest) Object.defineProperty(TestElement.prototype, "closest", closest);
      else Reflect.deleteProperty(TestElement.prototype, "closest");
      dom.restore();
    },
  };
}

test("original fullscreen/texture BML normalizes without mutating its source", () => {
  const source = node("Container", { windowSize: "fullscreen", visible: "false" }, [
    node("ImageBoard", { image: "bg2@zz", leftTopTex: "0 0" }),
    node("ImageBoard", { image: "bg2@zz", leftTopTex: "0 0" }),
  ]);
  const ready = prepareBingoWindow(source, new Map([["bg2@zz", { width: 1054, height: 834 }]]));
  assert.equal(attr(source, "windowSize"), "fullscreen");
  assert.equal(source.children.length, 2);
  assert.equal(attr(ready, "visible"), undefined);
  assert.equal(ready.children.length, 1);
  assert.deepEqual(new ShopLayout(ready, { x: 0, y: 0, width: 1920, height: 1080 }).rect(ready),
    { x: 0, y: 0, width: 1920, height: 1080 });
  assert.equal(attr(ready.children[0]!, "leftTopWH"), "0 0 1054 834");
});

test("server lines light the correct native row, column and diagonal reward boxes", () => {
  const app = setup();
  try {
    assert.deepEqual(Array.from({ length: 12 }, (_, i) => nativeLineIndex(i)), [0, 1, 2, 3, 4, 6, 7, 8, 9, 10, 11, 5]);
    for (let index = 0; index < 12; index++) {
      const snapshot = state();
      snapshot.board.lines[index]!.complete = snapshot.board.lines[index]!.rewarded = true;
      snapshot.board.cells[24]!.marked = true;
      app.view.render(snapshot);
      for (let native = 0; native < 12; native++) {
        assert.equal(app.el(`line${native}`).hidden, native !== nativeLineIndex(index));
        const box = app.el(`lineReward${native}`);
        assert.equal(box.querySelector<TestElement>('[data-name="recved"]')!.hidden, native !== nativeLineIndex(index));
        assert.equal(box.querySelector<TestElement>('[data-name="cover"]')!.hidden, native === nativeLineIndex(index));
      }
      assert.equal(app.el("pos24").style.getPropertyValue("--i0"), `var(${imageVar("Red_50")})`);
    }
    app.dom.window.innerWidth = 1200;
    app.dom.window.dispatchEvent(new TestEvent("resize"));
    assert.equal(app.el("lines").style.left, "0px");
    assert.equal(app.el("line5").style.transform, "rotate(135deg)");
    assert.equal(app.el("line6").style.transform, "rotate(90deg)");
    assert.equal(app.el("line11").style.transform, "rotate(45deg)");
  } finally { app.close(); }
});

test("initial requests disable actual native buttons; loading enables only allowed actions", async () => {
  const app = setup(), pending = deferred<unknown>();
  app.handle(() => pending.promise);
  try {
    const loading = app.view.load();
    for (const name of ["bingoDaily", "bingoPacks", "BtnUseLottery", "bingoRetry"]) {
      assert.equal(app.el(name).tagName, "BUTTON");
      assert.equal(app.el(name).disabled, true);
    }
    pending.resolve(app.current);
    await loading;
    assert.equal(app.el("bingoDaily").disabled, false);
    assert.equal(app.el("bingoDaily").querySelectorAll(":scope > .ks-text").length, 1);
    assert.equal(app.el("lotteryMileagePrize").disabled, true);
    assert.equal(app.el("bingoRetry").hidden, true);
    assert.match(app.el("warning").textContent, /幸运轮胎 20/);
  } finally { app.close(); }
});

test("ten draws require bounded consumption confirmation, use event gems first and cannot overlap", async () => {
  const app = setup(), pending = deferred<unknown>();
  try {
    app.view.render(app.current);
    app.view.shell.confirm = async () => false;
    await app.view.draw(10);
    assert.equal(app.requests.length, 0);
    app.view.shell.confirm = async (_title, message) => { app.confirmations.push(message); return true; };
    app.handle(() => pending.promise);
    const draw = app.view.draw(10);
    await Promise.resolve();
    await app.view.draw(1);
    assert.equal(app.requests.length, 1);
    assert.equal(app.requests[0]!.body!.count, 10);
    assert.equal(app.requests[0]!.body!.itemId, 1242);
    assert.match(app.confirmations[0]!, /最多抽取 2 次/);
    assert.match(app.confirmations[0]!, /活动宝石.*幸运轮胎/);
    assert.equal(app.el("BtnUseLottery").disabled, true);
    const after = state();
    after.materials.event.owned = 0;
    after.points = 2; // Event gems do not add mileage; only the server decides this.
    pending.resolve(result(after));
    await draw;
    assert.equal(app.requests.length, 1, "one batch does not automatically consume regular gems");
    app.handle(async () => result(after));
    await app.view.draw(1);
    assert.equal(app.requests[1]!.body!.itemId, 1241);
    assert.equal(app.requests[1]!.body!.count, 1);
  } finally { app.close(); }
});

test("board and mileage claims use distinct server modes and render only returned resets", async () => {
  const app = setup();
  try {
    const complete = state();
    complete.board.complete = true;
    complete.canClaimMileage = true;
    complete.points = 900;
    app.view.render(complete);
    assert.equal(app.el("BtnUseLottery").disabled, true);
    assert.equal(app.el("lotteryMileagePrize").disabled, false);
    const reset = state(); reset.points = 900; reset.canClaimMileage = true;
    app.handle(async () => result(reset));
    await app.view.claim();
    assert.equal(app.requests[0]!.body!.mode, "board");
    assert.match(app.el("progressText").textContent, /900\/900/);
    const zero = state(); zero.points = 0;
    app.handle(async () => result(zero));
    await app.view.claim();
    assert.equal(app.requests[1]!.body!.mode, "mileage");
    assert.match(app.el("progressText").textContent, /0\/900/);
    assert.equal(app.el("BtnUseLottery").disabled, false);
  } finally { app.close(); }
});

test("native board picker shows all five cards and cannot change a locked board", async () => {
  const app = setup();
  try {
    app.view.render(app.current);
    app.el("BtnChangeBingoGachaSet").click();
    const choices = app.view.shell.stage.querySelectorAll(".ks-bingo-choice");
    assert.equal(choices.length, 5);
    assert.equal(app.el("choice1").getAttribute("aria-pressed"), "true");
    const frame = app.view.shell.stage.querySelector(".ks-bml-CaptionWindow")! as unknown as TestElement;
    const last = app.el("choice5");
    let right = Number.parseFloat(last.style.width!);
    for (let parent: TestElement | null = last; parent && parent !== frame; parent = parent.parentElement)
      right += Number.parseFloat(parent.style.left ?? "0");
    assert.ok(right <= Number.parseFloat(frame.style.width!) - 18 - 26, "last card keeps its inner right gutter");
    const rules = app.el("bingoPickerRules"), cancel = app.el("bingoPickerClose");
    assert.ok(Number.parseFloat(cancel.style.top!) >= Number.parseFloat(rules.style.top!) + Number.parseFloat(rules.style.height!) + 16);
    assert.ok(Number.parseFloat(cancel.style.top!) + Number.parseFloat(cancel.style.height!) <= Number.parseFloat(frame.style.height!) - 13 - 12);
    assert.ok(Math.abs(Number.parseFloat(frame.style.left!) + Number.parseFloat(frame.style.width!) / 2 - app.view.shell.screen.width / 2) <= 1,
      "expanded frame remains centered");
    app.el("bingoPickerClose").click();
    assert.equal(app.view.shell.stage.querySelector(".ks-bingo-popup"), null);
    const chosen = state(); chosen.setId = 5;
    app.handle(async () => result(chosen));
    await app.view.select(5);
    assert.equal(app.requests[0]!.body!.setId, 5);
    chosen.canSelect = false;
    app.view.render(chosen);
    assert.equal(app.el("BtnChangeBingoGachaSet").disabled, true);
    await app.view.select(2);
    assert.equal(app.requests.length, 1);
  } finally { app.close(); }
});

test("a timed-out mutation refreshes committed progress; failed refresh locks drawing until retry", async () => {
  const app = setup();
  try {
    app.view.render(app.current);
    const committed = state(); committed.materials.event.owned = 1; committed.board.lastNumber = 50;
    app.handle(async path => {
      if (path.endsWith("/draw")) throw new Error("timeout");
      return committed;
    });
    await app.view.draw(1);
    assert.deepEqual(app.requests.map(call => call.path), ["/api/lottery/bingo/draw", "/api/lottery/bingo"]);
    assert.match(app.el("lastNum").getAttribute("aria-label")!, /50/);
    assert.equal(app.el("itemCount").textContent, "1");
    app.handle(async () => { throw new Error("offline"); });
    await app.view.draw(1);
    assert.equal(app.el("BtnUseLottery").disabled, true);
    assert.equal(app.el("bingoRetry").hidden, false);
    const before = app.requests.length;
    await app.view.draw(1);
    assert.equal(app.requests.length, before);
    app.handle(async () => committed);
    await app.view.load();
    assert.equal(app.el("BtnUseLottery").disabled, false);
  } finally { app.close(); }
});

test("late responses after close neither render nor notify and all session/resize listeners leave", async () => {
  const app = setup(), pending = deferred<unknown>();
  try {
    app.view.render(app.current);
    app.handle(() => pending.promise);
    const draw = app.view.draw(1), prior = app.el("lastNum").getAttribute("aria-label");
    app.view.close();
    app.view.close();
    const late = state(); late.board.lastNumber = 50;
    pending.resolve(result(late));
    await draw;
    assert.equal(app.el("lastNum").getAttribute("aria-label"), prior);
    assert.equal(app.notices.length, 0);
    assert.equal(app.refreshes(), 0);
    assert.equal(app.listeners.size, 0);
    assert.equal(app.dom.window.listenerCount("resize"), 0);
    assert.equal(app.closed(), 1);
    assert.equal(app.view.shell.element.isConnected, false);
  } finally { app.close(); }
});

test("Bingo catalog is merged for English and Korean, including consumption and server errors", () => {
  const saved = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  try {
    for (const locale of ["en", "ko"]) {
      Object.defineProperty(globalThis, "localStorage", { configurable: true, value: { getItem: () => locale } });
      for (const text of ["BINGO活动", "10次抽取", "BINGO面板已完成，请领取奖励。", "积分已达标，请领取积分奖励。"])
        assert.notEqual(tr(text), text);
    }
  } finally {
    if (saved) Object.defineProperty(globalThis, "localStorage", saved);
    else Reflect.deleteProperty(globalThis, "localStorage");
  }
});
