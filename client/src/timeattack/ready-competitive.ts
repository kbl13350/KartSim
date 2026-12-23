import { accountProfileSync, activeBrowserSession } from "../account/account-runtime";
import { newRequestId } from "../account/rewards";
import { confirmGame, showGameToast } from "../ui/game-popups";
import { formatSb, type BmlLibrary } from "../ui/bml-kit";
import { ensureFeatureResources } from "../ui/resource-panel";
import { Original } from "../season/original";
import { ContestApi, contestError } from "./competitive-api";
import { ContestWindows, contestFolders, contestWindows } from "./competitive-windows";
import { openReadyHome, type ReadyHomeController } from "./ready-home";
import type { RankedRaceRequest } from "./ranked-race";

const title = "竞争排位赛";
export async function openCompetitive(controller: ReadyHomeController, selected = 0) {
  const host = controller.host,
    root = host.root,
    library = host.getLibrary() as unknown as BmlLibrary | undefined;
  const session = activeBrowserSession(),
    home = controller.activeHome;
  if (!session) return showGameToast("请登录后参加竞争排位赛", 2500, { root });
  if (!library || controller.disposed || controller.contest || controller.multiplayer) return;
  const api = new ContestApi(session);
  const abort = new AbortController();
  let page: ContestWindows | undefined;
  let timer: number | undefined;
  const close = () => {
    if (abort.signal.aborted) return;
    abort.abort();
    window.clearInterval(timer);
    page?.dispose();
    if (controller.contest?.dispose === close) controller.contest = undefined;
  };
  controller.contest = { dispose: close };
  const active = () =>
    !controller.disposed &&
    !abort.signal.aborted &&
    controller.activeHome === home &&
    session === activeBrowserSession();
  const garage = () => {
    const gear = host.getSelection();
    if (!page || page.busy || !gear || !active()) return;
    const index = page.week.slots.findIndex((t) => t.track === page!.track);
    close();
    controller.afterContestGarage = () => {
      if (!controller.disposed && controller.activeHome === home) void openCompetitive(controller, index);
    };
    void Promise.resolve(controller.openGarage(gear, host.getReadyOptions())).finally(() => {
      if (!controller.activeGarage) controller.afterContestGarage = undefined;
    });
  };
  async function start() {
    if (!page || page.busy || !active()) return;
    const p = page,
      original = host.getSelection(),
      b = p.board,
      t = p.cards.get(p.track);
    if (!p.board.open) return p.ui.toast(p.closed());
    if (!p.validKart || !original?.vehicleItemId) return p.ui.toast("请在我的道具中选择符合引擎要求的赛车。");
    if (!t) return;
    const user = session!,
      previousOptions = host.getReadyOptions();
    const index = p.week.slots.findIndex((s) => s.track === p.track);
    const sync = accountProfileSync();
    const requestId = newRequestId();
    p.loading = true;
    p.ui.render();
    try {
      const label = p.ticket ? "chargeConfirm2" : "chargeConfirm1";
      const agreed = await confirmGame(
        title,
        formatSb(p.ui.string("ready", label), p.price),
        "确定",
        "取消",
        { library, root, signal: abort.signal, dim: true },
      );
      if (!agreed || !active()) return;
      if (sync && !(await sync.settled())) return p.ui.toast("装备保存失败，请打开我的道具后重试。");
      const ghost = p.recordOn ? await api.ghost(b.season, b.week, p.track) : undefined;
      if (!active()) return;
      if (host.getSelection()?.vehicleItemId !== original.vehicleItemId)
        return p.ui.toast("装备已更换，请重新确认。");
      await api.enter(requestId, b.season, b.week, p.track, original.vehicleItemId, p.ticket);
      if (!active()) return;
      const pageName = home?.page ?? "single";
      let returned = false;
      const ranked: RankedRaceRequest = {
        competitive: true,
        ghost,
        requestId,
        speed: p.catalog.speed,
        booster: 0,
        restore() {
          host.setSelection(original);
          host.setReadyOptions(previousOptions);
          controller.homeRequested = true;
          controller.homePage = pageName;
        },
        onReturn(outcome, settlement) {
          if (returned || controller.disposed) return;
          returned = true;
          void (async () => {
            await openReadyHome(controller, pageName);
            for (let i = 0; controller.homeOpening && !controller.activeHome && i < 120; i++)
              await new Promise(requestAnimationFrame);
            if (controller.disposed || user !== activeBrowserSession()) return;
            await openCompetitive(controller, index);
            if (ranked.timedOut)
              showGameToast("竞争排位赛需在10分钟内完成，超过指定时间比赛自动结束。", 3500, { root });
            else if (outcome.finished && !settlement?.contest)
              showGameToast("未收到排位成绩，请查看本周纪录。", 3500, { root });
          })();
        },
      };
      close();
      host.getInterfaceAudio?.()?.playStart();
      await controller.startRaceFromReady(
        { ...original, trackId: p.track, mapPath: t.track.path, ranked },
        {
          ...previousOptions,
          speed: ranked.speed,
          settingSpeed: ranked.speed,
          booster: 0,
          version: "国服",
          showGhost: !!ghost,
        },
      );
      if (!controller.disposed && !returned && host.shell.current === "Ready") {
        ranked.restore();
        await openCompetitive(controller, index);
        showGameToast("比赛未能开始，入场费用已扣除。", 3000, { root });
      }
    } catch (e) {
      if (!active()) return;
      p.ui.toast(contestError(e));
      const v = await api.view().catch(() => undefined);
      if (v && active()) {
        if (v.board.week !== b.week || v.board.season !== b.season) {
          close();
          void openCompetitive(controller);
          return;
        }
        p.view = v;
      }
    } finally {
      p.loading = false;
      if (active()) p.ui.render();
    }
  }
  try {
    const [view] = await Promise.all([api.view(), ensureFeatureResources(root, "competitive")]);
    if (!active()) return close();
    const v = (page = new ContestWindows(controller, api, view, selected, () => void start(), garage, close));
    const ui = await Original.load({
      root,
      library,
      session,
      title,
      windows: contestWindows,
      folders: contestFolders,
      play: () => host.getInterfaceAudio?.()?.playClick(),
      cancel: () => v.cancel(),
      wheel: (step) => v.wheel(step),
      key: (e) => v.key(e),
      paint: (u) => v.paint(u),
    });
    if (!active()) {
      ui.dispose();
      return close();
    }
    v.ui = ui;
    await v.load();
    if (!active()) return close();
    ui.render();
    let refreshing = false;
    timer = window.setInterval(async () => {
      if (!active()) return close();
      if (v.busy || refreshing) return;
      refreshing = true;
      const before = v.view;
      try {
        const next = await api.view(0, before.board.period);
        if (!active() || v.busy || v.view !== before) return;
        if (next.board.week !== before.board.week || next.board.season !== before.board.season) {
          close();
          void openCompetitive(controller);
          return;
        }
        v.view = next;
        ui.queue();
      } catch {
      } finally {
        refreshing = false;
      }
    }, 30000);
  } catch (e) {
    if (active()) {
      console.warn("竞争排位赛载入失败", e);
      showGameToast("竞争排位赛载入失败，请稍后再试。", 3000, { root });
    }
    close();
  }
}
