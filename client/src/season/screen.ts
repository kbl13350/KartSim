import { activeBrowserSession } from "../account/account-runtime";
import type { BrowserAccountSession } from "../account/browser-session";
import { MenusApi } from "../menus/menus-api";
import type { ReadyLotteryController } from "../timeattack/ready-lottery";
import { closeReadyHomeWhenCovered, type ReadyHomeController } from "../timeattack/ready-home";
import { wishDestination } from "./shortcuts";
import type { BmlLibrary } from "../ui/bml-kit";
import { confirmGame, showGameToast } from "../ui/game-popups";
import { ensureFeatureResources } from "../ui/resource-panel";
import { SeasonApi, seasonError } from "./api";
import { launchCampaign } from "./campaign";
import { Original } from "./original";
import { shopRider, type ReadyShopController } from "../timeattack/ready-shop";
import { exchangeWindow, mixWindow } from "./trade";
import { attendanceWindow, onlineWindow, jackpotWindow } from "./timed";
import { battleWindow } from "./battle-window";
import { passWindow } from "./pass";
import { returnWindow } from "./return";
import { pixelWindow } from "./pixel-window";
import { titles, type Section, type Host, type Page, type PageFactory } from "./window";

const pages: Partial<Record<Section, PageFactory>> = {
  battle: battleWindow,
  pass: passWindow,
  return: returnWindow,
  pixel: pixelWindow,
  exchange: exchangeWindow,
  mix: mixWindow,
  attendance: attendanceWindow,
  online: onlineWindow,
  jackpot: jackpotWindow,
};
export function isEvent(id: string): id is Section {
  return Object.hasOwn(titles, id);
}

export async function openSeason(host: ReadyLotteryController, initial: Section) {
  if (host.disposed || host.activeLottery || host.lotteryOpening) return;
  const session = activeBrowserSession();
  if (!session) {
    showGameToast("登录后可参加活动", 2600, {root:host.host.root});
    return;
  }
  const library = host.host.getLibrary() as BmlLibrary | undefined;
  if (!library) return;
  host.lotteryOpening = true;
  const home = host.activeHome;
  try {
    await ensureFeatureResources(host.host.root, initial === "battle" ? "battle" : "season");
    if (host.disposed || host.activeHome !== home || session !== activeBrowserSession()) return;
    host.activeLottery = mountSeason(
      host.host.root,
      library,
      session,
      initial,
      () => {
        host.activeLottery = undefined;
      },
      () => host.host.getInterfaceAudio?.()?.playClick(),
      host as unknown as ReadyHomeController,
    );
  } catch (error) {
    showGameToast(error instanceof Error ? error.message : "活动资源载入失败",2600,{root:host.host.root});
  } finally {
    host.lotteryOpening = false;
  }
}

export function mountSeason(
  root: HTMLElement,
  library: BmlLibrary,
  session: BrowserAccountSession,
  initial: Section,
  onClose: () => void,
  play: () => void,
  controller?: ReadyHomeController,
) {
  const api = new SeasonApi(session),
    abort = new AbortController(),
    { signal } = abort;
  let section = initial,
    ui: Original | undefined,
    page: Page | undefined,
    menu: { dispose(): void } | undefined;
  let epoch = 0,
    loaded = 0,
    lastUpdate = 0;
  const h: Host = {
    root,
    library,
    session,
    signal,
    play,
    busy: false,
    rider: controller ? shopRider(controller as unknown as ReadyShopController) : undefined,
    view: undefined!,
    now: () => h.view.account.now + performance.now() - loaded,
    balance: (g) => h.view.account.holdings[g.category + ":" + g.itemId] ?? 0,
    render: () => ui?.render(),
    toast: (message) => {
      if (!signal.aborted) showGameToast(message, 3200, { root, library });
    },
    confirm: (message) =>
      confirmGame(titles[section], message, "确定", "取消", { library, root, signal, dim: true }),
    go: (key) => {
      if (!h.busy) void open(key);
    },
    close,
    refresh,
    async submit(input, question, silent) {
      if (signal.aborted || h.busy) return;
      h.busy = true;
      h.render();
      try {
        if ((question && !(await h.confirm(question))) || signal.aborted) return;
        const receipt = await api.submit(input);
        if (signal.aborted) return;
        void session.refresh().catch(() => undefined);
        if (!silent) h.toast(receipt.message + (receipt.stocks?.length ? "，奖励已发往奖励箱" : ""));
        try {
          await refresh();
        } catch {
          h.toast("操作已完成，重新打开窗口可查看最新数据。");
        }
        return receipt;
      } catch (e) {
        h.toast(seasonError(e));
        return;
      } finally {
        h.busy = false;
        h.render();
      }
    },
    garage() {
      const selection = controller?.host.getSelection();
      if (selection && controller) {
        close();
        controller.openGarage(selection, controller.host.getReadyOptions());
      }
    },
    shortcut(q) {
      if (h.busy) return;
      const destination = wishDestination(q);
      if (!destination) return;
      if (destination.page === "battle") return h.go("battle");
      if (!controller) return;
      const home = controller.activeHome;
      const navigate = async () => {
        close();
        switch (destination.page) {
          case "competitive":
          case "practice":
          case "ranked":
          case "license":
          case "story": {
            if (!home) return;
            controller.homePage = "single";
            home.setPage("single");
            if (destination.page === "story") {
              home.selectCategory("cat_scenario");
              if (destination.chapter) home.single.focusStoryChapter(destination.chapter);
              return;
            }
            if (destination.page === "license") {
              home.selectCategory("cat_riderSchool");
              if (destination.level) home.single.selectLicense(destination.level);
              return;
            }
            home.selectCategory("cat_timeAttack");
            const options = home.single.options;
            if (destination.page === "competitive") options.onCompetitive?.();
            if (destination.page === "ranked") options.onRanking?.();
            if (destination.page === "practice") (options.onPractice ?? options.onTimeAttack)();
            return;
          }
          case "friends": {
            const { toggleMessengerWindow } = await import("../ui/messenger-window");
            if (!controller.disposed) toggleMessengerWindow({ library, root, onActivate: play });
            return;
          }
          case "club": {
            const club = await import("../timeattack/ready-club");
            if (!controller.disposed)
              await club.openReadyClub(controller as unknown as import("../timeattack/ready-club").ReadyClubController);
            return;
          }
          case "house": {
            const house = await import("../timeattack/ready-house");
            if (!controller.disposed)
              await house.openReadyHouse(controller as unknown as import("../timeattack/ready-house").ReadyHouseController);
            break;
          }
          case "garage": {
            const gear = controller.host.getSelection();
            if (!gear) return;
            await controller.openGarageX(gear, controller.host.getReadyOptions(), destination.tab);
            break;
          }
          case "multiplayer":
            await controller.openMultiplayer(destination.channel, destination.gameplay);
            break;
        }
        if (home && controller.activeHome === home) closeReadyHomeWhenCovered(controller);
      };
      void navigate().catch(() => home?.showNotice("任务目标页面载入失败，请重试。"));
    },
    battle(plan) {
      if (h.busy || !controller) return;
      h.busy = true;
      h.render();
      void launchCampaign(controller, api, h.view.catalog.campaign, plan, signal, close)
        .catch((e) => h.toast(e instanceof Error && /[一-龥]/.test(e.message) ? e.message : seasonError(e)))
        .finally(() => {
          h.busy = false;
          h.render();
        });
    },
  };
  let reads = 0;
  async function refresh() {
    const serial = ++reads;
    const next = await api.read();
    if (signal.aborted || serial !== reads) return;
    h.view = next;
    loaded = performance.now();
    h.render();
  }
  async function pulse() {
    lastUpdate = performance.now();
    await session.requestJson("/api/season/pulse", { method: "POST" }).catch(() => undefined);
    if (!signal.aborted) await refresh();
  }
  function clear() {
    page?.dispose?.();
    page = undefined;
    ui?.dispose();
    ui = undefined;
    menu?.dispose();
    menu = undefined;
  }
  function close() {
    if (signal.aborted) return;
    abort.abort();
    ++epoch;
    clearInterval(timer);
    clear();
    onClose();
  }
  async function open(key: Section) {
    if (signal.aborted) return;
    const serial = ++epoch;
    const current = () => !signal.aborted && epoch === serial;
    clear();
    section = key;
    try {
      if (key === "season" || key === "box") {
        const Screen =
          key === "season"
            ? (await import("../menus/quest-screen")).QuestScreen
            : (await import("../menus/reward-box-screen")).RewardBoxScreen;
        if (!current()) return;
        const instance = await Screen.open({
          library,
          root,
          session,
          api: new MenusApi(session),
          onClose: close,
          onActivate: play,
          onPass: () => h.go("pass"),
          now: () => session.serverNow(),
          onChanged: () => void session.refresh().catch(() => undefined),
        });
        if (current()) menu = instance;
        else instance.dispose();
        return;
      }
      const factory = pages[key];
      if (!factory) throw Error(titles[key] + "资源载入失败");
      if (!h.view || key === "online" || key === "jackpot") await pulse();
      if (!current()) return;
      const tab = factory(h);
      const window = await Original.load({
        library,
        root,
        session,
        title: titles[key],
        windows: tab.windows,
        folders: tab.folders,
        play,
        paint: (u) => tab.paint(u),
        key: (event) => tab.key?.(event),
        wheel: (step, point) => tab.wheel?.(step, point),
        cancel: () => {
          if (!h.busy) (tab.leave ?? close)();
        },
      });
      if (!current()) {
        window.dispose();
        tab.dispose?.();
        return;
      }
      page = tab;
      ui = window;
      page.ready?.();
      ui.render();
    } catch (err) {
      if (!current()) return;
      console.warn("活动载入失败", err);
      h.toast(err instanceof Error && /[一-龥]/.test(err.message) ? err.message : seasonError(err));
      close();
    }
  }
  const timer = setInterval(() => {
    if (!page || h.busy) return;
    page.tick?.();
    if ((section === "online" || section === "jackpot") && performance.now() - lastUpdate > 30000)
      void pulse().catch((e) => h.toast(seasonError(e)));
  }, 1000);
  void open(initial);
  return { close, open };
}
