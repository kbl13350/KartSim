import assert from "node:assert/strict";
import test from "node:test";

import {
  DEFAULT_QUICK_ENTRIES, MAX_QUICK_ENTRIES, QUICK_ENTRIES, defaultQuickEntries, loadQuickEntries, offeredQuickEntries,
  quickEntry, saveQuickEntries,
} from "./lobby-home-view";

function memoryStorage(initial?: string) {
  const values = new Map<string, string>();
  if (initial !== undefined) values.set("kartsim.lobbyQuickEntries", initial);
  return {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => { values.set(key, value); },
  };
}

test("大厅快速进入默认六项（AI 大赛在卡丁城上面，地图工坊保留默认位置），且每项都有去处", () => {
  assert.deepEqual(DEFAULT_QUICK_ENTRIES.map(id => quickEntry(id)?.title),
    ["AI 大赛", "卡丁城", "竞速个人赛", "无限加速个人赛", "计时挑战赛", "地图工坊"]);
  assert.equal(DEFAULT_QUICK_ENTRIES.length + 1, MAX_QUICK_ENTRIES, "room for the entry a local deployment adds");
  assert.equal(quickEntry("aiRanking")?.kind, "aiRanking");
  assert.deepEqual(offeredQuickEntries(false).slice(0, 2).map(entry => entry.id), ["aiRanking", "city"]);
  assert.equal(quickEntry("trackDuel")?.kind, "duel");
  for (const entry of QUICK_ENTRIES) {
    if (entry.kind === "multiplayer") assert.ok(entry.channel, entry.id);
  }
  assert.equal(quickEntry("speedIndiInfinit")?.channel, "speedIndiInfinit");
});

test("快速进入设置保存后读回，无效内容回到默认", () => {
  assert.deepEqual(loadQuickEntries(memoryStorage()), DEFAULT_QUICK_ENTRIES);
  assert.deepEqual(loadQuickEntries(memoryStorage("not json")), DEFAULT_QUICK_ENTRIES);
  assert.deepEqual(loadQuickEntries(memoryStorage("[\"missing\"]")), DEFAULT_QUICK_ENTRIES);
  const storage = memoryStorage();
  saveQuickEntries(["grip", "timeAttack"], storage);
  assert.deepEqual(loadQuickEntries(storage), ["grip", "timeAttack"]);
  const many = JSON.stringify([...QUICK_ENTRIES.map(entry => entry.id), "grip"]);
  assert.equal(loadQuickEntries(memoryStorage(many)).length, MAX_QUICK_ENTRIES);
});

test("AI 大赛加入之前保存过的快速进入，会在最上面补上一次；玩家自己保存后以保存的为准", () => {
  // A choice saved by a version that did not have AI 大赛 yet.
  const earlier = memoryStorage(JSON.stringify(["city", "grip"]));
  assert.deepEqual(loadQuickEntries(earlier), ["aiRanking", "city", "grip"]);
  assert.deepEqual(loadQuickEntries(earlier), ["aiRanking", "city", "grip"], "until the player saves a choice");
  // Five saved entries were the old maximum: with AI 大赛 they are six.
  const full = memoryStorage(JSON.stringify(["city", "speedIndi", "speedIndiInfinit", "timeAttack", "mapEditor"]));
  assert.deepEqual(loadQuickEntries(full), DEFAULT_QUICK_ENTRIES);
  // The player unticks it in 快速进入设置: it stays away.
  saveQuickEntries(["city", "grip"], earlier);
  assert.deepEqual(loadQuickEntries(earlier), ["city", "grip"]);
  saveQuickEntries(["grip", "aiRanking"], earlier);
  assert.deepEqual(loadQuickEntries(earlier), ["grip", "aiRanking"], "and where the player put it");
});

test("AI 训练室只在本地部署时提供，排在 AI 大赛下面、卡丁城上面", () => {
  assert.deepEqual([quickEntry("aiTraining")?.kind, quickEntry("aiTraining")?.localOnly], ["aiTraining", true]);
  // Online: neither on the list nor among the choices of 快速进入设置.
  assert.ok(!offeredQuickEntries(false).some(entry => entry.localOnly));
  assert.deepEqual(defaultQuickEntries(false), DEFAULT_QUICK_ENTRIES);
  assert.deepEqual(loadQuickEntries(memoryStorage(JSON.stringify(["aiTraining", "city"])), false), ["aiRanking", "city"],
    "an id this page does not offer is dropped");
  // A local deployment: seven entries by default.
  assert.deepEqual(defaultQuickEntries(true).map(id => quickEntry(id)?.title),
    ["AI 大赛", "AI 训练室", "卡丁城", "竞速个人赛", "无限加速个人赛", "计时挑战赛", "地图工坊"]);
  assert.equal(defaultQuickEntries(true).length, MAX_QUICK_ENTRIES);
  assert.deepEqual(loadQuickEntries(memoryStorage(), true), defaultQuickEntries(true));
  // A choice saved locally when only AI 大赛 had been added gets AI 训练室 once, in its place.
  const local = memoryStorage(JSON.stringify(["aiRanking", "city", "grip"]));
  local.setItem("kartsim.lobbyQuickEntriesSeen", JSON.stringify(["aiRanking"]));
  assert.deepEqual(loadQuickEntries(local, true), ["aiRanking", "aiTraining", "city", "grip"]);
  saveQuickEntries(["aiRanking", "city"], local, true);
  assert.deepEqual(loadQuickEntries(local, true), ["aiRanking", "city"], "unticked in 快速进入设置, it stays away");
});

test("the top bar shows the account and updates level, glove, experience and wallet", async () => {
  const { installFakeDom } = await import("./fake-dom");
  const dom = installFakeDom();
  try {
    const { LobbyHomeView } = await import("./lobby-home-view");
    let accounts = 0;
    const root = dom.document.createElement("div");
    const view = new LobbyHomeView(root as unknown as HTMLElement, {
      riderName: "车手甲", level: 3, banners: [],
      wallet: { coupon: 5, lucci: 10_000, koin: 20 },
      experience: { exp: 250, levelExp: 148, nextLevelExp: 300 },
      onAccount: () => { accounts++; },
      onEntry: () => {},
    });
    const element = view.element as unknown as import("./fake-dom").FakeElement;
    const text = (selector: string) => element.querySelector(selector)?.text();
    assert.equal(text(".ks-lobby-level"), "Lv.3");
    assert.equal(text(".ks-lobby-name"), "车手甲");
    assert.equal(text(".ks-lobby-exp"), "102 / 152");
    assert.equal(element.querySelector(".ks-lobby-exp")!.children[0]!.style.width, "67.1%");
    assert.deepEqual(element.querySelectorAll(".ks-lobby-coin").map(coin => coin.getAttribute("aria-label")),
      ["点券 5", "金币 10,000", "K币 20"]);

    view.setAccount({ riderName: "新名字", level: 5,
      wallet: { coupon: 100, lucci: 9_000, koin: 0 },
      experience: { exp: 600, levelExp: 600, nextLevelExp: null },
      glove: { image: "data:image/png;base64,AA", name: "绿色手套5" } });
    assert.equal(text(".ks-lobby-level"), "Lv.5");
    assert.equal(text(".ks-lobby-name"), "新名字");
    assert.equal(text(".ks-lobby-exp"), "600 (MAX)");
    assert.deepEqual(element.querySelectorAll(".ks-lobby-coin").map(coin => coin.getAttribute("aria-label")),
      ["点券 100", "金币 9,000", "K币 0"]);
    const glove = element.querySelector(".ks-lobby-icon")!;
    assert.equal(glove.title, "绿色手套5");
    assert.equal(glove.children[0]!.src, "data:image/png;base64,AA");

    assert.equal(element.querySelectorAll(".ks-lobby-plus").length, 0, "充值 is not offered");
    element.querySelector("button.ks-lobby-player")!.click();
    assert.equal(accounts, 1);
    view.dispose();

    // Without an account there is no account button either.
    const plain = new LobbyHomeView(root as unknown as HTMLElement,
      { riderName: "车手", banners: [], onEntry: () => {} });
    const plainElement = plain.element as unknown as import("./fake-dom").FakeElement;
    assert.equal(plainElement.querySelector("button.ks-lobby-player"), null);
    assert.equal(plainElement.querySelector(".ks-lobby-plus"), null);
    assert.equal(plainElement.querySelector(".ks-lobby-exp")!.hidden, true);
    plain.dispose();
  } finally {
    dom.restore();
  }
});

test("商店在大厅上打开：快速进入与宣传板让开，顶栏留下，关闭后还原", async () => {
  const { installFakeDom } = await import("./fake-dom");
  const dom = installFakeDom();
  try {
    const { LobbyHomeView } = await import("./lobby-home-view");
    const root = dom.document.createElement("div");
    const view = new LobbyHomeView(root as unknown as HTMLElement,
      { riderName: "车手", banners: [], onEntry: () => {} });
    const element = view.element as unknown as import("./fake-dom").FakeElement;
    const restore = view.enterShop();
    assert.equal(element.classList.contains("ks-lobby-shop"), true);
    // The status bar is the lobby's own and stays.
    assert.ok(element.querySelector(".ks-lobby-top"));
    assert.equal(view.topBar.element as unknown, element.querySelector(".ks-lobby-top"));
    const second = view.enterShop();
    restore();
    restore();
    assert.equal(element.classList.contains("ks-lobby-shop"), true, "another shop visit is still open");
    second();
    assert.equal(element.classList.contains("ks-lobby-shop"), false);
    view.dispose();
    assert.doesNotThrow(() => view.enterShop()());
  } finally {
    dom.restore();
  }
});

test("同一个顶栏可挂在商店里：跟随账号刷新等级、名字与余额，释放后不再更新", async () => {
  const { installFakeDom } = await import("./fake-dom");
  const dom = installFakeDom();
  try {
    const { mountLobbyTopBar } = await import("./lobby-top-bar");
    let summary = {
      account: { username: "u", nickname: "车手甲", admin: false, createdAt: 0 },
      progress: { level: 3, exp: 250, levelExp: 148, nextLevelExp: 300, glove: "", gloveName: "", maxLevel: 127 },
      wallet: { coupon: 5, lucci: 10_000, koin: 20 },
      stats: { races: 0, wins: 0, podiums: 0, points: 0 }, onboarded: true,
    };
    const listeners = new Set<() => void>();
    const session = { summary: () => summary, subscribe: (listener: () => void) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    } };
    const host = dom.document.createElement("div");
    const mounted = mountLobbyTopBar(host as unknown as HTMLElement, { session, fontFamily: "KartSim Main Menu" });
    const bar = host.querySelector(".ks-lobby-top")!;
    const text = (selector: string) => bar.querySelector(selector)?.text();
    assert.equal(text(".ks-lobby-level"), "Lv.3");
    assert.equal(text(".ks-lobby-name"), "车手甲");
    assert.deepEqual(bar.querySelectorAll(".ks-lobby-coin").map(coin => coin.getAttribute("aria-label")),
      ["点券 5", "金币 10,000", "K币 20"]);
    assert.equal(host.style.getPropertyValue("--ks-lobby-font"), "\"KartSim Main Menu\"");
    assert.equal(bar.querySelector("button.ks-lobby-player"), null, "no account panel inside the shop");
    assert.equal(bar.querySelectorAll(".ks-lobby-plus").length, 0, "充值 is not offered in the shop either");
    summary = { ...summary, progress: { ...summary.progress, level: 4 }, wallet: { coupon: 100, lucci: 9_000, koin: 0 } };
    for (const listener of listeners) listener();
    assert.equal(text(".ks-lobby-level"), "Lv.4");
    assert.deepEqual(bar.querySelectorAll(".ks-lobby-coin").map(coin => coin.getAttribute("aria-label")),
      ["点券 100", "金币 9,000", "K币 0"]);
    mounted.dispose();
    assert.equal(listeners.size, 0);
    assert.equal(host.querySelector(".ks-lobby-top"), null);
  } finally {
    dom.restore();
  }
});

test("快速进入可以选个人道具赛和组队道具赛", () => {
  assert.deepEqual(quickEntry("itemIndi"), { id: "itemIndi", title: "个人道具赛",
    kind: "multiplayer", channel: "itemIndiCombine", gameplay: "item" });
  assert.deepEqual(quickEntry("itemTeam"), { id: "itemTeam", title: "组队道具赛",
    kind: "multiplayer", channel: "itemTeamCombine", gameplay: "item" });
  const storage = memoryStorage();
  saveQuickEntries(["itemTeam", "speedIndi"], storage);
  assert.deepEqual(loadQuickEntries(storage), ["itemTeam", "speedIndi"]);
});

test("保存过快速进入时保持原顺序，否则带入上个菜单中的两个常用频道", () => {
  const storage = memoryStorage();
  storage.setItem("kartsim.favoriteChannel", JSON.stringify(["itemNewItemTeamNewbie", "speedTeamCombine"]));
  const mapped = loadQuickEntries(storage, false);
  assert.deepEqual(mapped.slice(0, 2), ["itemTeam", "speedTeam"]);
  assert.equal(mapped.length, MAX_QUICK_ENTRIES);
  storage.setItem("kartsim.favoriteChannel", JSON.stringify(["tierMatching_speedIndi", "bokbulbokItemNewItemIndi"]));
  assert.deepEqual(loadQuickEntries(storage, false).slice(0, 2), ["tierSpeed", "rpItem"]);
  storage.setItem("kartsim.favoriteChannel", JSON.stringify(["speedIndiNewbie", "itemNewItemIndiNewbie"]));
  assert.deepEqual(loadQuickEntries(storage, false).slice(0, 2), ["speedIndi", "itemIndi"]);
  saveQuickEntries(["rpSpeed", "tierItem", "competitive"], storage, false);
  assert.deepEqual(loadQuickEntries(storage, false), ["rpSpeed", "tierItem", "competitive"]);
});

test("大厅活动按原来的三列翻页，按钮仍打开自己的活动", async () => {
  const { installFakeDom } = await import("./fake-dom");
  const dom = installFakeDom();
  try {
    const { LobbyHomeView } = await import("./lobby-home-view");
    const selected: string[] = [];
    const ids = ["treasureHunt", "gacha", "bingo", "attendance", "online", "duel", "exchange", "promise"];
    const view = new LobbyHomeView(dom.document.body as unknown as HTMLElement, {
      riderName: "车手", banners: [], onEntry() {}, onEvent: id => selected.push(id),
      events: ids.map(id => ({ id, label: id, states: [] })),
    });
    const root = view.element as unknown as import("./fake-dom").FakeElement;
    const panel = root.querySelector(".ks-lobby-events")!;
    const active = () => panel.querySelectorAll(".ks-lobby-event").filter(node => !node.hidden);
    const [prev, next] = panel.querySelector("h2")!.querySelectorAll("button");
    assert.deepEqual(active().map(node => node.dataset.event), ids.slice(0, 3));
    next!.click();
    assert.deepEqual(active().map(node => node.dataset.event), ids.slice(3, 6));
    active()[0]!.click();
    next!.click();
    assert.deepEqual(active().map(node => node.dataset.event), ["exchange"]);
    next!.click();
    active()[2]!.click();
    prev!.click();
    active()[0]!.click();
    assert.deepEqual(selected, ["attendance", "bingo", "exchange"]);
    view.dispose();
  } finally {
    dom.restore();
  }
});
