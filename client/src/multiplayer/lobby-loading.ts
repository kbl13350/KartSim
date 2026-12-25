import { tr } from "../i18n/locale";
import { formatMultiplayerError } from "./errors";
import type { LobbyRoom } from "./lobby-actions";
import { brawlAiIds } from "./lobby-brawl-mode";
import { matchesRace, waitingInRoom, type LocalRaceStart } from "./room-state";

export interface RaceLoadingView {
  show(loadedCount: number, memberCount: number): void;
  hide(): void;
  dispose(): void;
}

export interface LobbyLoadingHost {
  state: { room?: LobbyRoom };
  options: {
    raceLoader?: unknown;
    library?: unknown;
    root?: unknown;
    status(message: string, error?: boolean): void;
  };
  playerId?: string;
  roomView?: { setStartPresentation?(presenting: boolean, waitingInRoom: boolean): void };
  loadingView?: RaceLoadingView;
  loadingViewPending?: Promise<void>;
  loadingViewFailed: boolean;
  startPresentation?: LocalRaceStart & { complete: boolean };
  disposed: boolean;
  connected: boolean;
  raceVisible: boolean;
  startMission?: unknown;
  rpNotice?: unknown;
  randomTeamNotice?: unknown;
  syncLoadingView(): void;
}

/** Load the multiplayer race overlay once and match it to the current race. */
export function syncRaceLoadingView(host: LobbyLoadingHost,
  load: (library: unknown, root: unknown) => Promise<RaceLoadingView>): void {
  const room = host.state.room;
  if (room && host.options.raceLoader && host.options.library && host.options.root &&
      !host.loadingView && !host.loadingViewPending && !host.loadingViewFailed && !host.disposed) {
    host.loadingViewPending = load(host.options.library, host.options.root)
      .then(view => {
        if (host.disposed) {
          view.dispose();
          return;
        }
        host.loadingView = view;
        host.syncLoadingView();
      })
      .catch(error => {
        host.loadingViewFailed = true;
        if (!host.disposed) host.options.status(tr("比赛加载画面资源失败：{value}", { value: String(formatMultiplayerError(error)) }), true);
      })
      .finally(() => {
        host.loadingViewPending = undefined;
      });
  }
  const start = host.startPresentation;
  const presentation = start && matchesRace(room, start) ? start : undefined;
  const waiting = !!room && waitingInRoom(room, host.playerId, presentation);
  const isPresenting = !!presentation && !presentation.complete && !waiting;
  host.roomView?.setStartPresentation?.(isPresenting, waiting);
  const overlay = host.loadingView;
  if (!overlay) return;
  const bannerReady = !(room?.race?.rp || room?.race?.roadblock || room?.race?.randomTeam) ||
    presentation?.complete;
  if (!host.disposed && host.connected && !host.raceVisible && !waiting && bannerReady &&
      !host.startMission && !host.rpNotice && !host.randomTeamNotice &&
      (room?.phase === "loading" || room?.phase === "countdown")) {
    // 50人乱斗 AI racers are loaded from the start; count the players.
    const ai = brawlAiIds(room.race);
    overlay.show(room.race?.loadedIds.filter(id => !ai.has(id)).length ?? 0, room.members.length);
  } else {
    overlay.hide();
  }
}
