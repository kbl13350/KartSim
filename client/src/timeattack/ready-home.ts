import { tr } from "../i18n/locale";
import { openRankingWindow, type ReadyRankingController } from "./ready-ranking";
import { bindLoadingBadge, createResourceButton } from "../ui/resource-panel";
import { activeBrowserSession } from "../account/account-runtime";
import { logoutAccount } from "../app/account-startup";
import { openAccountPanel, type AccountPanelDocument, type AccountPanelHandle } from "../ui/account-panel";
import { HomeScreen } from "../ui/home-screen";
import { LobbyHomeView, type QuickEntry } from "../ui/lobby-home-view";
import { loadLobbyPromos } from "../ui/lobby-promos";
import { lobbyPromoArtLoader } from "../ui/lobby-promo-art";
import { followAccountTopBar, lobbyAccountInfo } from "../ui/lobby-top-bar";
import { loadLobbyTopBarArt, type TopBarArtLibrary } from "../ui/lobby-top-bar-assets";
import { MAIN_MENU_FONT_FAMILY, MainMenuView, loadMainMenuAssets, type MainMenuAssets, type ReplayTab,
  type MainMenuLibrary, type MainMenuPage } from "../ui/main-menu-view";
import { defaultMyRoomProfile, type LocalProfile } from "../ui/local-profile";
import { loadMyRoomCatalog } from "../ui/my-room-catalog";
import type { ReadyFlowController } from "./ready-flow";
import { currentRoomSubject, localRiderName, type ReadyHouseController,
  type ReadyHouseLibrary } from "./ready-house";
import { leaveStory, loadStoryMenu, openStoryChapter } from "./ready-story";
import { chooseReplayFile, exportReplayEntry, deleteLocalReplay, loadFeaturedMenu, loadOtherMenu, loadReplayMenu, openReplayEntry, pickReplayTrack,
  toggleReplaySetting, type ReadyReplayController } from "./ready-replays";
import { claimProEmblem, leaveLicense, openLicenseStep, refreshLicenseMenu, startLicenseQualify,
  takeLicenseLevel, type ReadyLicenseController } from "./ready-license";
import type { ReadyShopController } from "./ready-shop";
import { openReadyLottery, type ReadyLotteryController } from "./ready-lottery";
import { openShopUnlessRacing } from "./ready-shop-guard";
import { tellPlayer } from "../ui/game-popups";
import type { TrainingWindowHandle } from "../training/training-window";
import { AI_TRAINING_ROOM_URL } from "../ui/local-deployment";

/**
 * The lobby home and the release 单人游戏 page shown over Ready. Ready's own
 * window is the time attack page; it is uncovered only by 计时挑战赛,
 * 练习计时赛 or 竞争排位赛. Other destinations keep the menu up until they draw
 * themselves, so the time attack page never flashes between pages.
 */
export interface ReadyHomeController extends ReadyFlowController {
  activeHome?: HomeScreen;
  homeOpening?: boolean;
  /** Home opens once by itself when Ready first appears after startup. */
  homeShownAtStartup?: boolean;
  /** Home was asked for while Ready was being rebuilt. */
  homeRequested?: boolean;
  /** Page the next home view opens on. */
  homePage?: MainMenuPage;
  homeTaskbarRelease?: () => void;
  /** Stops the top bar following the account session. */
  homeAccountRelease?: () => void;
  accountPanel?: AccountPanelHandle;
  trainingWindow?: TrainingWindowHandle;
  trainingOpening?: boolean;
  contest?: { dispose(): void };
  afterContestGarage?: () => void;
  aiRankingWindow?: { dispose(): void };
  multiplayer?: unknown;
  /** The lobby's resources are being read before it is created (ready-multiplayer.ts). */
  multiplayerOpening?: boolean;
  activeHouse?: unknown;
  openMultiplayer(channel?: string, gameplay?: string): Promise<void>;
}

/** Before an account summary is read the top bar shows level 1. */
const LOBBY_LEVEL = 1;

/** The top bar fields of an account summary (ECONOMY.md 7.5); shared with the shop's top bar. */
export { lobbyAccountInfo };

/** Keep the top bar in step with the session: purchases, races and level ups. */
function followAccount(controller: ReadyHomeController, view: HomeScreen,
  library: TopBarArtLibrary): void {
  const session = activeBrowserSession();
  if (!session) return;
  controller.homeAccountRelease = followAccountTopBar(session, library, account => {
    if (controller.activeHome === view) view.lobby.setAccount(account);
  });
}

/** The account panel from the rider in the top bar. */
function openHomeAccountPanel(controller: ReadyHomeController): void {
  const session = activeBrowserSession();
  if (!session || controller.accountPanel) return;
  const host = controller.host;
  controller.accountPanel = openAccountPanel({
    document: host.root.ownerDocument as unknown as AccountPanelDocument,
    session,
    logoutBlocked: () => controller.multiplayer
      ? tr("正在多人游戏中，请先离开房间和比赛再退出登录。") : undefined,
    onLogout: () => logoutAccount(host.root),
    onClose: () => { controller.accountPanel = undefined; },
    onActivate: () => host.getInterfaceAudio()?.playClick(),
  });
}
/** Longest wait for a destination page before home steps aside anyway. */
const COVER_TIMEOUT_MS = 15_000;
/** A click that started nothing within this time leaves home in place. */
const NAVIGATION_GRACE_MS = 400;

const assetCache = new WeakMap<object, Promise<MainMenuAssets>>();

function homeLibrary(controller: ReadyHomeController): MainMenuLibrary | undefined {
  const library = controller.host.getLibrary() as Partial<MainMenuLibrary> | undefined;
  // The release stage resources are looked up by canonical path; without that
  // lookup there is no home to draw and Ready stays as it is.
  return typeof library?.canonicalCandidates === "function"
    ? library as MainMenuLibrary : undefined;
}

function homeAssets(library: MainMenuLibrary): Promise<MainMenuAssets> {
  let pending = assetCache.get(library);
  if (!pending) {
    pending = loadMainMenuAssets(library);
    pending.catch(() => assetCache.delete(library));
    assetCache.set(library, pending);
  }
  return pending;
}

/** Start loading home art early so home can cover Ready the moment it shows. */
export function preloadReadyHome(controller: ReadyHomeController): void {
  const library = homeLibrary(controller);
  if (library) homeAssets(library).catch(() => undefined);
}

function lobbyVisible(controller: ReadyHomeController): boolean {
  const lobby = controller.host.root.querySelector<HTMLElement>(
    'div[data-ui-page="multiplayer-lobby"]');
  return !!lobby && !lobby.hidden;
}

/** Another page now draws over the stage, so home may go. */
function homeCovered(controller: ReadyHomeController): boolean {
  const shell = controller.host.shell as { current?: string };
  // Pages that are drawn: the room and garage views exist only once shown.
  if (controller.activeHouse || controller.activeGarage) return true;
  return !!controller.multiplayer && (lobbyVisible(controller) ||
    (shell.current !== "Ready" && shell.current !== "MultiplayerLobby"));
}

function navigationPending(controller: ReadyHomeController): boolean {
  const shell = controller.host.shell as { modal?: unknown; isReadyStageOpening?: boolean };
  return !!controller.multiplayer || !!shell.modal || !!shell.isReadyStageOpening ||
    controller.readyModalBusy();
}

/** Keep home up until the destination page is drawn, then remove it. */
export function closeReadyHomeWhenCovered(controller: ReadyHomeController): void {
  const view = controller.activeHome;
  if (!view) return;
  let started = performance.now();
  const tick = (): void => {
    if (controller.activeHome !== view || controller.disposed) return;
    // A first visit downloads the lobby's resources before it exists; the
    // wait for the page to draw starts once they are in.
    if (controller.multiplayerOpening) started = performance.now();
    const elapsed = performance.now() - started;
    if (homeCovered(controller) || elapsed > COVER_TIMEOUT_MS) {
      closeReadyHome(controller);
      return;
    }
    // Nothing opened (a guarded or failed click): stay on home.
    if (elapsed > NAVIGATION_GRACE_MS && !navigationPending(controller)) return;
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

export async function openReadyHome(controller: ReadyHomeController,
  page: MainMenuPage = controller.homePage ?? "home"): Promise<void> {
  controller.homePage = page;
  if (controller.activeHome) {
    // The request is met; a stale flag would reopen home over Ready later.
    controller.homeRequested = false;
    controller.activeHome.setPage(page);
    return;
  }
  if (controller.disposed || controller.homeOpening || controller.activeHouse) return;
  const library = homeLibrary(controller);
  if (!library) return;
  const host = controller.host;
  controller.homeOpening = true;
  // 大厅宣传 (server-go ADMIN.md 10): read while the home art loads.
  const promos = loadLobbyPromos(activeBrowserSession(), lobbyPromoArtLoader(library));
  try {
    const assets = await homeAssets(library);
    if (controller.disposed || controller.activeHome || controller.activeHouse) return;
    const riderName = () => activeBrowserSession()?.summary()?.account.nickname ?? localRiderName();
    // 回放 (TIMEATTACK.md 4): 我的回放 (this browser's Ghost records), 联赛回放
    // (admin-published) and 其他回放 (the ranked top 10), all played through the OB viewer.
    const replays = controller as ReadyReplayController;
    const refreshReplays = (tab: ReplayTab = view.single.currentReplayTab): void => {
      replays.replayTab = tab;
      view.setReplays(tab, undefined);
      const failed = (error: unknown) => view.showNotice(tr("回放读取失败：{error}", { error: error instanceof Error ? error.message : String(error) }));
      if (tab === "my") {
        void loadReplayMenu(controller, riderName()).then(entries => {
          if (controller.activeHome === view) view.setReplays("my", entries);
        }).catch(failed);
      } else if (tab === "league") {
        void loadFeaturedMenu().then(entries => {
          if (controller.activeHome === view) view.setReplays("league", entries);
        }).catch(failed);
      } else {
        void loadOtherMenu(replays).then(({ entries, header }) => {
          if (controller.activeHome !== view) return;
          view.setReplayHeader(header);
          view.setReplays("other", entries);
        }).catch(failed);
      }
    };
    const single = new MainMenuView(host.root, assets, {
      keepFont: true,
      onTimeAttack: () => closeReadyHome(controller),
      onPractice: () => closeReadyHome(controller),
      // 地图工坊: the maps every rider made in the map editor (server-go/MAPS.md).
      onCustomGame: () => { void import("./ready-custom-game").then(module => module.openReadyCustomGame(controller)); },
      onFormula: () => { void import("./ready-formula").then(module => module.openReadyFormula(controller)).catch(error =>
        controller.activeHome?.single.showNotice(tr("极速方程：{error}", { error: error instanceof Error ? error.message : String(error) }))); },
      // 排位计时赛 (TIMEATTACK.md): the ranking window over this page.
      onRanking: () => { void openRankingWindow(controller as ReadyRankingController); },
      onDuel: () => showDuel(controller),
      onCompetitive: () => { void import("./ready-competitive").then(m => m.openCompetitive(controller))
        .catch(error => controller.activeHome?.showNotice(String(error))); },
      onAIRanking: () => { void import("./ready-ai-ranking").then(module => module.openReadyAIRanking(controller))
        .catch(error => controller.activeHome?.single.showNotice(`AI 榜：${error instanceof Error ? error.message : String(error)}`)); },
      onChannel: channel => {
        void controller.openMultiplayer(channel);
        closeReadyHomeWhenCovered(controller);
      },
      onHover: () => host.getInterfaceAudio()?.playHover(),
      onActivate: () => host.getInterfaceAudio()?.playClick(),
      onCategory: category => {
        if (category !== "cat_trainingCenter") {
          controller.trainingWindow?.dispose();
          controller.trainingWindow = undefined;
        }
        const license = controller as ReadyLicenseController;
        if (category !== "cat_riderSchool") leaveLicense(license);
        // The standing may have changed since the page was read.
        if (category === "cat_riderSchool") void refreshLicenseMenu(license);
        if (category === "cat_replay") refreshReplays();
        if (category !== "cat_scenario") return;
        // Progress may have changed since the list was read.
        void loadStoryMenu(controller).then(chapters => {
          if (controller.activeHome === view) view.setStoryChapters(chapters);
        }).catch(error => view.showNotice(
          tr("故事模式读取失败：{error}", { error: error instanceof Error ? error.message : String(error) })));
      },
      onStoryChapter: name => { void openStoryChapter(controller, name); },
      onReplay: entry => {
        void openReplayEntry(replays, entry).catch(error =>
          controller.activeHome?.single.showNotice(tr("回放：{error}", { error: error instanceof Error ? error.message : String(error) })));
      },
      onReplayExport: entry => exportReplayEntry(replays, entry),
      onReplayImport: () => chooseReplayFile(replays),
      onReplayDelete: entry => {
        void deleteLocalReplay(replays, entry).then(deleted => {
          if (deleted && controller.activeHome === view) refreshReplays("my");
        }).catch(error => view.showNotice(tr("删除回放：{error}", { error: error instanceof Error ? error.message : String(error) })));
      },
      onReplayTab: tab => refreshReplays(tab),
      onReplayPickTrack: () => {
        void pickReplayTrack(replays).then(chosen => {
          if (chosen && controller.activeHome === view) refreshReplays("other");
        });
      },
      onReplaySetting: kind => {
        void toggleReplaySetting(replays, kind).then(() => {
          if (controller.activeHome === view) refreshReplays("other");
        });
      },
      onLicenseStep: step => { void openLicenseStep(controller as ReadyLicenseController, step); },
      onLicenseTake: level => { void takeLicenseLevel(controller as ReadyLicenseController, level); },
      onLicenseQualify: track => { void startLicenseQualify(controller as ReadyLicenseController, track); },
      onLicenseEmblem: () => { void claimProEmblem(controller as ReadyLicenseController); },
      onTrainingLesson: (lesson, catalog) => {
        if (controller.trainingWindow || controller.trainingOpening) return;
        controller.trainingOpening = true;
        void import("../training/training-window").then(module => module.openTrainingLesson({
          library, root: host.root, lesson, catalog,
          onActivate: () => host.getInterfaceAudio()?.playClick(),
          onClose: () => { controller.trainingWindow = undefined; },
          onStart: () => {
            controller.trainingWindow = undefined;
            void import("./ready-training").then(module => module.openTrainingPractice(controller, lesson))
              .then(started => { if (started) closeReadyHome(controller); })
              .catch(error => controller.activeHome?.showNotice(error instanceof Error ? error.message : String(error)));
          },
        })).then(window => {
          if (controller.disposed || controller.activeHome !== view ||
              view.single.singleCategory !== "cat_trainingCenter") window.dispose();
          else controller.trainingWindow = window;
        }).catch(error => {
          if (controller.activeHome === view) view.showNotice(tr("驾驶技巧读取失败：{error}", {
            error: error instanceof Error ? error.message : String(error),
          }));
        }).finally(() => { controller.trainingOpening = false; });
      },
    });
    let lobby: LobbyHomeView;
    const account = activeBrowserSession();
    const summary = account?.summary();
    try {
      lobby = new LobbyHomeView(host.root, {
        riderName: summary?.account.nickname ?? localRiderName(),
        ...(summary ? lobbyAccountInfo(summary) : {}),
        ...(account ? {
          // The rider opens the account panel.
          onAccount: () => openHomeAccountPanel(controller),
        } : {}),
        banners: assets.lobbyBanners ?? assets.banners,
        backdrop: assets.backdrop,
        boardArt: ["/ui/multiplayer/ordinary-race.png", "/ui/multiplayer/giant-mode.png"],
        season: { library, session: account, bannerNames: assets.bannerNames,
          scheduled: assets.bannerNames?.length ? assets.banners : [] },
        onCompetitive: () => view.single.options.onCompetitive?.(),
        fontFamily: MAIN_MENU_FONT_FAMILY,
        ...(assets.events?.length ? {
          // The same event handlers are used by the release menu and taskbar.
          events: assets.events,
          onEvent: (id: string) => {
            const host = controller as unknown as ReadyLotteryController;
            if (!account) return view.showNotice("登录后可参加活动");
            if (id === "duel") return showDuel(controller);
            if (id === "treasureHunt" || id === "gacha" || id === "bingo") {
              void openReadyLottery(host, id);
              return;
            }
            void import("../season/screen").then(({ openSeason, isEvent }) => {
              if (isEvent(id)) return openSeason(host, id);
            }).catch(() => host.activeHome?.showNotice("活动窗口载入失败，请重试"));
          },
        } : {}),
        onEntry: entry => openQuickEntry(controller, entry),
        onHover: () => host.getInterfaceAudio()?.playHover(),
        onActivate: () => host.getInterfaceAudio()?.playClick(),
        // 资源下载: the resource groups, passive and active downloads.
        topBarExtra: createResourceButton(host.root, {
          onActivate: () => host.getInterfaceAudio()?.playClick(),
        }),
      });
      bindLoadingBadge(host.root);
    } catch (error) {
      single.dispose();
      throw error;
    }
    const view = new HomeScreen(lobby, single, controller.homePage ?? "home");
    controller.activeHome = view;
    // Usually read already, so the admin-set pictures replace the built-in ones before the first frame.
    void promos.then(settings => {
      if (settings && controller.activeHome === view) view.lobby.setPromos(settings);
    });
    void attachLobbyScene(controller, view);
    // Release level glove and currency icons; the drawn ones stay if they are missing.
    void loadLobbyTopBarArt(library as unknown as TopBarArtLibrary,
      summary?.progress.level ?? LOBBY_LEVEL)
      .then(art => { if (controller.activeHome === view) view.lobby.setTopBarArt(art); })
      .catch(() => undefined);
    followAccount(controller, view, library as unknown as TopBarArtLibrary);
    controller.homeRequested = false;
    controller.activeTimeAttackReady?.freeze();
    const taskbar = controller.activeTaskbar as { element?: HTMLElement } | undefined;
    const element = taskbar?.element;
    if (element) {
      const onNavigation = (event: MouseEvent): void => {
        const button = event.target instanceof Element ? event.target.closest("button") : null;
        if (!button || !element.contains(button) || button.disabled) return;
        switch (button.dataset.taskbarButton) {
          case "gotoHome":
          case "singleplay":
            // Both are pages of this view; story windows belong to 单人游戏.
            event.stopImmediatePropagation();
            leaveStory(controller);
            leaveLicense(controller as ReadyLicenseController);
            controller.homePage = button.dataset.taskbarButton === "gotoHome" ? "home" : "single";
            view.setPage(controller.homePage);
            host.getInterfaceAudio()?.playClick();
            return;
          // Settings, the shop and 好友聊天系统 are dialogs over the menu.
          case "설정":
          case "상점":
          case "club":
          case "messengerButton":
          // The taskbar menus (奖励箱, 迷你提示窗, 任务, 聊天, 查找车手) too.
          case "goRewardBox":
          case "noticer":
          case "startButton":
          case "goKartPass":
          case "questDialog":
          case "toggle_gchat":
          case "findRiderButton": return;
          default:
            view.captureBackdrop();
            closeReadyHomeWhenCovered(controller);
        }
      };
      element.addEventListener("click", onNavigation, true);
      controller.homeTaskbarRelease = () =>
        element.removeEventListener("click", onNavigation, true);
    }
  } catch (error) {
    tellPlayer(host.hud,
      tr("主菜单：{error}", { error: error instanceof Error ? error.message : String(error) }));
  } finally {
    controller.homeOpening = false;
  }
}

/** 快速进入: a multiplayer room list, the time attack page under home, the AI 榜, or 地图工坊 / AI 训练室 in a tab of its own. */
function showDuel(controller:ReadyHomeController) {
  void import("../ui/ready-missions").then(({activateReadyMissionButton})=>{
    const view=controller.activeTimeAttackReady as unknown as import("../ui/ready-missions").MissionReadyView|undefined;
    if(!view?.missions?.templates){controller.activeHome?.showNotice("请先登录并等待赛道对决资源载入");return}
    closeReadyHome(controller);
    activateReadyMissionButton(view,"duelBtn");
  });
}

function openQuickEntry(controller: ReadyHomeController, entry: QuickEntry): void {
  if (entry.kind === "duel") return showDuel(controller);
  if (entry.kind === "competitive") return controller.activeHome?.single.options.onCompetitive?.();
  if (entry.kind === "aiTraining") {
    // AI 训练室: the training panel of kart-train/ on this computer (the entry exists in a local deployment only).
    window.open(AI_TRAINING_ROOM_URL, "kartsim-ai-training");
    return;
  }
  if (entry.kind === "aiRanking") {
    // AI 大赛 is the AI 榜 of 单人游戏: its window opens over that page, as from the page's own button.
    void openReadyHome(controller, "single")
      .then(() => import("./ready-ai-ranking")).then(module => module.openReadyAIRanking(controller))
      .catch(error => controller.activeHome?.single.showNotice(`AI 榜：${error instanceof Error ? error.message : String(error)}`));
    return;
  }
  if (entry.kind === "editor") {
    window.open("/editor.html", "kartsim-mapeditor");
    return;
  }
  if (entry.kind === "timeAttack") {
    closeReadyHome(controller);
    return;
  }
  if (entry.kind !== "multiplayer" || !entry.channel) return;
  void controller.openMultiplayer(entry.channel, entry.gameplay ?? "ordinary");
  closeReadyHomeWhenCovered(controller);
}

/** The rider's My Room scene with the rider and kart Ready shows; home keeps its still backdrop on failure. */
async function attachLobbyScene(controller: ReadyHomeController, view: HomeScreen): Promise<void> {
  const library = controller.host.getLibrary() as Partial<ReadyHouseLibrary> | undefined;
  if (typeof library?.timeAttackGarageCatalog !== "function" || !Array.isArray(library.files))
    return;
  try {
    const [environments, catalog] = await Promise.all([
      loadMyRoomCatalog(library as ReadyHouseLibrary),
      library.timeAttackGarageCatalog(),
    ]);
    if (controller.activeHome !== view || controller.disposed) return;
    // The rider's own room, as My Room opens it.
    const profile = controller.host.getProfile() as Partial<LocalProfile> | undefined;
    const environment = environments.find(room =>
      room.id === (profile?.myRoom?.environmentId ?? defaultMyRoomProfile().environmentId)) ?? environments.find(room => room.isDefault);
    if (!environment) return;
    view.lobby.attachScene(library as ReadyHouseLibrary, environment,
      currentRoomSubject(controller as unknown as ReadyHouseController, catalog));
  } catch (error) {
    controller.host.hud.showDebugText(
      `大厅场景：${error instanceof Error ? error.message : String(error)}`, "error");
  }
}

async function refreshHomeScene(controller: ReadyHomeController, view: HomeScreen): Promise<void> {
  const library = controller.host.getLibrary() as Partial<ReadyHouseLibrary> | undefined;
  if (typeof library?.timeAttackGarageCatalog !== "function") return;
  try {
    const catalog = await library.timeAttackGarageCatalog();
    if (controller.activeHome !== view || controller.disposed) return;
    view.lobby.updateSceneSubject(
      currentRoomSubject(controller as unknown as ReadyHouseController, catalog));
  } catch {
    // The scene keeps the rider it already shows.
  }
}

export function closeReadyHome(controller: ReadyHomeController): void {
  controller.contest?.dispose();
  controller.afterContestGarage=undefined;
  controller.aiRankingWindow?.dispose();
  controller.aiRankingWindow = undefined;
  const view = controller.activeHome;
  if (!view) return;
  controller.trainingWindow?.dispose();
  controller.trainingWindow = undefined;
  controller.homeTaskbarRelease?.();
  controller.homeTaskbarRelease = undefined;
  controller.homeAccountRelease?.();
  controller.homeAccountRelease = undefined;
  controller.accountPanel?.close();
  controller.activeHome = undefined;
  leaveStory(controller);
  leaveLicense(controller as ReadyLicenseController);
  view.dispose();
  const shell = controller.host.shell as { current?: string; modal?: unknown };
  if (!controller.disposed && shell.current === "Ready" && !shell.modal &&
      !controller.multiplayer && !controller.activeHouse && !controller.activeGarage)
    controller.activeTimeAttackReady?.unfreeze();
}

/**
 * 首页 or 单人游戏 from the taskbar: cover the current page with home first, then leave
 * it, so Ready is rebuilt underneath without being seen.
 */
export async function goReadyHome(controller: ReadyHomeController,
  leave: () => Promise<void> | void, page: MainMenuPage = "home"): Promise<void> {
  controller.homeRequested = true;
  await openReadyHome(controller, page);
  await leave();
  if (controller.multiplayer && controller.activeHome) {
    // The lobby refused to leave (for example mid-race); show it again.
    closeReadyHome(controller);
  }
}

/** Called after Ready (re)builds its window: open home at startup, keep it covering. */
export function syncReadyHome(controller: ReadyHomeController): void {
  if (controller.activeHome) {
    controller.activeTimeAttackReady?.freeze();
    // Ready was rebuilt under home (onboarding, an expired rental): show the new rider.
    void refreshHomeScene(controller, controller.activeHome);
    return;
  }
  if (controller.homeShownAtStartup && !controller.homeRequested) return;
  controller.homeShownAtStartup = true;
  void openReadyHome(controller);
}
