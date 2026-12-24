import { activeBrowserSession } from "../account/account-runtime";
import { seasonError } from "../season/api";
import { Original } from "../season/original";
import { popupLayer, type PopupLayer, showGameMessage, trapPopupKeys } from "../ui/game-popups";
import type { BmlLibrary } from "../ui/bml-kit";
import { showLobbyTaskbar } from "../ui/multiplay-categories";
import { lobbyCategory, lobbyTab } from "../ui/lobby-list-layout";
import { formatMultiplayerError } from "./errors";
import {
  currentEquipmentField,
  requestWithOwnedEquipment,
  type LobbyControllerHost,
  type Gameplay,
} from "./lobby-actions";
import type { GarageView, GarageChoice, GarageViewOptions, LobbyGarageHost } from "./lobby-garage";
import {
  isTier,
  nextTierChange,
  tierSeason,
  tiers,
  type TierMode,
  type TierQueue,
} from "./tier-rules";
import {
  drawInfo,
  drawTierNavigation,
  drawQueue,
  drawPrizes,
  drawResult,
  RankList,
  TrackPool,
  tierFolders,
  tierWindows,
  type TierView,
  type TierRider,
} from "./tier-windows";
type MatchState = Extract<TierQueue, { waiting: true }>;
export type TierDestination =
  { category: string; channel: string; gameplay: Gameplay } | { practice: string; mode: TierMode } | { special: string };
export function mountTier(
  root: HTMLElement,
  host: LobbyControllerHost,
  initial: TierMode,
  closed: (next?: TierDestination) => void,
  reason?: string,
) {
  const session = activeBrowserSession();
  if (!session) throw Error("登录后可参加等级赛");
  const opts = host.options as typeof host.options &
    LobbyGarageHost["options"] & { library: BmlLibrary; onActivate?(): void };
  const { library } = opts;
  const lobby = host.lobby as { show?(): void; hide?(): void } | undefined;
  let mode = initial,
    season = tierSeason(mode, session.serverNow());
  let state: TierView | undefined;
  let page: "home" | "rank" | "rewards" | "result" = "home";
  let disposed = false,
    busy = false,
    waiting: MatchState | undefined;
  let boundaryTimer: ReturnType<typeof setTimeout> | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined,
    serverNow = session.serverNow(),
    recovering = false,
    epoch = 0;
  let ui: Original | undefined, rank: RankList | undefined, pool: TrackPool | undefined;
  let overlay: { dispose(): void } | undefined, layer: PopupLayer | undefined;
  let unlock: (() => void) | undefined;
  function draw() {
    if (!ui || disposed) return;
    const blocked = busy || !!waiting || recovering || page !== "home" || !!overlay || !!pool;
    showLobbyTaskbar(ui, !blocked);
    if (host.busy !== blocked) {
      host.busy = blocked;
      host.render();
    }
    ui.queue();
  }
  function closeOverlay() {
    const old = overlay;
    overlay = undefined;
    old?.dispose();
    layer?.dispose();
    layer = undefined;
    if (!disposed) {
      ui?.c.focus();
      draw();
    }
  }
  function dispose(next?: TierDestination) {
    if (disposed) return;
    disposed = true;
    unlock?.();
    clearTimeout(boundaryTimer);
    clearTimeout(timer);
    closeOverlay();
    rank?.close();
    ui?.dispose();
    ui = undefined;
    if (!host.disposed) {
      if (!host.state.room) lobby?.show?.();
      host.busy = false;
      host.render();
    }
    closed(next);
  }
  function current() {
    if (disposed) return false;
    if (host.disposed || host.state.room || !host.connected || session !== activeBrowserSession()) {
      dispose();
      return false;
    }
    return true;
  }
  function message(text: string, err = false) {
    if (disposed) return;
    if (!ui) host.options.status(text, err);
    else if (err || (!waiting && text)) ui.toast(text);
  }
  function back() {
    if (overlay) {
      closeOverlay();
      return;
    }
    if (busy) return;
    if (waiting || recovering) {
      void cancel();
      return;
    }
    if (page !== "home") {
      page = "home";
      rank?.close();
      rank = undefined;
      draw();
      return;
    }
    if (pool) {
      pool = undefined;
      draw();
      return;
    }
    dispose();
  }
  function change(m: TierMode) {
    if (busy || waiting) return;
    mode = m;
    pool = undefined;
    rank?.clear();
    season = tierSeason(mode, serverNow);
    void read();
  }
  function choose(key: string) {
    if (key.startsWith("special:")) return dispose({ special: key.slice(8) });
    const tab = key.startsWith("tab:") ? lobbyTab(key.slice(4)) : undefined;
    if (tab?.id === (mode === "tierSpeed" ? "speed" : "item")) return;
    const entry = tab?.categories[0] ?? lobbyCategory(key.slice(4))?.category;
    if (!entry || entry.gameplay === "city") return;
    if (isTier(entry.gameplay)) {
      if (mode !== entry.gameplay) change(entry.gameplay);
      return;
    }
    dispose({ category: entry.id, channel: entry.channel, gameplay: entry.gameplay });
  }
  async function garage() {
    if (busy || waiting || overlay || !opts.garage) return;
    busy = true;
    draw();
    const h = host as unknown as {
      cityGarageView(o: GarageViewOptions): Promise<GarageView>;
      normalizeCityEquipment(profile: GarageViewOptions["profile"], c: GarageChoice): unknown;
    };
    try {
      const config = await opts.garage.options();
      if (!current()) return;
      layer = popupLayer(root, { zIndex: 9901 });
      const view = await h.cityGarageView({
        ...config,
        root: layer.element,
        onCancel: closeOverlay,
        onConfirm: (choice) => {
          if (overlay !== view) return;
          opts.garage!.apply({ ...choice, equipment: h.normalizeCityEquipment(config.profile, choice) });
          closeOverlay();
        },
      });
      if (!current() || !layer) {
        view.dispose();
        return;
      }
      overlay = view;
      view.show();
    } catch (e) {
      closeOverlay();
      message(formatMultiplayerError(e), true);
    } finally {
      busy = false;
      draw();
    }
  }
  async function detail(r: TierRider, kart = false) {
    if (busy || !ui || overlay) return;
    busy = true;
    draw();
    try {
      if (kart) {
        const lib = library as unknown as {
          timeAttackGarageCatalog(): Promise<{
            karts: { itemId: number; title: string; description?: string }[];
          }>;
        };
        const item = (await lib.timeAttackGarageCatalog()).karts.find((i) => i.itemId === r.kart);
        if (current())
          await showGameMessage(
            "赛车信息",
            r.name + " · " + (item?.title ?? "-") + (item?.description ? "|" + item.description : ""),
            { root, library },
          );
        return;
      }
      const [{ RiderCardView }, { MenusApi }] = await Promise.all([
        import("../menus/rider-card"),
        import("../menus/menus-api"),
      ]);
      const card = await new MenusApi(session!).rider(r.name);
      if (!current()) return;
      layer = popupLayer(root, { zIndex: 9901 });
      const view = await RiderCardView.open({
        card,
        root: layer.element,
        library,
        onClose: closeOverlay,
        onActivate: opts.onActivate,
      });
      if (current() && layer) overlay = view;
      else view.dispose();
    } catch (e) {
      closeOverlay();
      message(seasonError(e), true);
    } finally {
      busy = false;
      draw();
    }
  }
  function paint(u: Original) {
    if (disposed) return;
    const matching = !!waiting || recovering;
    drawTierNavigation(u, mode, choose, busy || matching || page !== "home" || !!overlay);
    if (state && matching) {
      drawQueue(u, state, mode, waiting?.count ?? 0, Math.floor((waiting?.elapsedMs ?? 0) / 1000),
        cancel, busy, recovering);
      return;
    }
    if (!state) return;
    // Leave the old season visible until the new board has arrived.
    const data = state;
    const visibleSeason = tiers.seasons.find((s) => s.id === data.board.id)!;
    drawInfo(
      u,
      data,
      visibleSeason,
      {
        join,
        garage,
        claim,
        previous() {
          const list = tiers.seasons.filter((s) => s.mode === mode && s.from <= serverNow);
          if (list.length < 2) return;
          season = list[(list.indexOf(season) + 1) % list.length]!;
          void read();
        },
        rank() {
          page = "rank";
          rank = new RankList(u);
          draw();
        },
        practice() {
          const i = tiers.classes.findIndex((n) => data.board.score.mp >= n);
          pool = pool
            ? undefined
            : new TrackPool(mode, i < 0 ? 0 : 5 - i, (id) => dispose({ practice: id, mode }));
          draw();
        },
        help() {
          page = "rewards";
          draw();
        },
      },
      busy,
      pool,
    );
    if (page === "rank") rank?.draw(data, visibleSeason, change, detail, busy);
    if (page === "rewards") drawPrizes(u, data, visibleSeason);
    if (page === "result") drawResult(u, data, visibleSeason, back);
  }
  // The board is authoritative. Refresh at a schedule boundary even when
  // the rider leaves this page open overnight. Never interrupt matchmaking.
  function scheduleBoundary() {
    clearTimeout(boundaryTimer);
    const next = nextTierChange(season, serverNow);
    if (next === undefined || disposed) return;
    function refresh() {
      if (!current()) return;
      if (waiting || recovering || busy || overlay || layer) {
        boundaryTimer = setTimeout(refresh, 1000);
        return;
      }
      void read(season.period.until === next);
    }
    boundaryTimer = setTimeout(refresh, next - serverNow + 100);
  }
  async function read(sync = false, notice = "") {
    const seq = ++epoch;
    busy = true;
    draw();
    try {
      const x = (await session!.requestJson("/api/tier?season=" + season.id)) as TierView;
      if (!current() || seq !== epoch) return;
      if (x?.board?.id !== season.id || !x.prizes?.prizes?.[season.id] || !Array.isArray(x.board.rows))
        throw Error("invalid tier");
      serverNow = x.board.now;
      if (sync && tierSeason(mode, serverNow).id !== season.id) {
        season = tierSeason(mode, serverNow);
        return void read(false, notice);
      }
      state = x;
      scheduleBoundary();
      if (reason) message(formatMultiplayerError(Error(reason)), true);
      else if (notice) message(notice);
      else if (x.board.eligible) message("赛季奖励可领取，领取后请到奖励箱查看。");
      reason = undefined;
    } catch (e) {
      if (current() && seq === epoch) {
        if (state) {
          season = tiers.seasons.find((s) => s.id === state!.board.id)!;
          mode = season.mode as TierMode;
        }
        message(seasonError(e), true);
      }
    } finally {
      if (seq === epoch) {
        busy = false;
        draw();
      }
    }
  }
  async function claim() {
    if (busy || waiting || !state?.board.eligible) return;
    busy = true;
    draw();
    try {
      await session!.requestJson("/api/tier/claim", {
        method: "POST",
        body: JSON.stringify({ season: season.id }),
      });
      if (current()) {
        page = "result";
        await read();
      }
    } catch (e) {
      message(seasonError(e), true);
    } finally {
      busy = false;
      draw();
    }
  }
  function poll() {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      if (!current() || (!waiting && !recovering) || busy) return;
      const serial = epoch;

      try {
        const response = await host.client.request({ type: "tier-status" });
        if (current() && serial === epoch) accept(response);
      } catch {
        if (current() && serial === epoch) {
          message("正在恢复匹配状态…", true);
          poll();
        }
      }
    }, 1000);
  }
  function accept(reply: unknown) {
    if (!current()) return;
    const q = reply as TierQueue | { type: "room" };
    if (q.type === "room") {
      host.receive(reply);
      return;
    }
    if (q.type !== "tier-queue") throw Error("TIER_LOBBY_REQUIRED");
    recovering = false;
    if (q.waiting) {
      waiting = q;
      poll();
    } else {
      waiting = undefined;
      message(q.code ? formatMultiplayerError(Error(q.code)) : "已取消匹配。", !!q.code);
    }
    draw();
  }
  async function join() {
    if (busy || waiting || !current() || !state?.board.open) return;
    ++epoch;
    busy = true;
    draw();

    try {
      accept(
        await requestWithOwnedEquipment(host, {
          type: "tier-join",
          season: season.id,
          ...currentEquipmentField(host.options),
        }),
      );
    } catch (e) {
      if (current()) {
        message(formatMultiplayerError(e), true);
        if (e instanceof Error && !/^[A-Z_]+$/.test(e.message)) {
          try {
            accept(await host.client.request({ type: "tier-cancel" }));
          } catch {
            recovering = true;
            message("连接中断，正在核对排队状态。", true);
            poll();
          }
        }
      }
    } finally {
      busy = false;
      draw();
    }
  }
  async function cancel() {
    if (!current() || (!waiting && !recovering) || busy) return;
    clearTimeout(timer);
    ++epoch;
    busy = true;
    draw();
    try {
      accept(await host.client.request({ type: "tier-cancel" }));
    } catch (e) {
      if (current()) {
        message(formatMultiplayerError(e), true);
        poll();
      }
    } finally {
      busy = false;
      draw();
    }
  }
  host.busy = true;
  host.render();
  void Original.load({
    root,
    library,
    session,
    embedded: true,
    title: "个人等级赛",
    windows: tierWindows,
    folders: tierFolders,
    play: opts.onActivate,
    cancel: back,
    paint,
    wheel: (step) => {
      if (!busy && !overlay) {
        if (page === "rank") rank?.step(step);
        else if (page === "home") pool?.scroll(step);
        draw();
      }
    },
    key: (e) => {
      if (e.key === "F5") {
        e.preventDefault();
        if (waiting || recovering || busy || overlay || pool || page !== "home") return;
        if (state?.board.eligible) void claim();
        else if (state?.board.open) void join();
        else void read();
      }
    },
  })
    .then((u) => {
      if (!current()) {
        u.dispose();
        return;
      }
      ui = u;
      lobby?.hide?.();
      unlock = trapPopupKeys(u.c.element, { cancel: back, key: u.options.key });
      u.c.focus();
      u.render();
      void read(true);
    })
    .catch((e) => {
      if (!disposed) {
        host.options.status(e instanceof Error ? e.message : "等级赛加载失败", true);
        dispose();
      }
    });
  return { dispose };
}
