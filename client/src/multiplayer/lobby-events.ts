import { isPlayableGameplay } from "./gameplay-admission";
import { isTier } from "./tier-rules";
import { tr } from "../i18n/locale";
import { formatMultiplayerError } from "./errors";
import type { LobbyControllerHost, LobbyRoom } from "./lobby-actions";
import type { LobbyDialogView } from "./lobby-dialogs";
import { roomWaitReason, waitingInRoom } from "./room-state";

export interface LobbyEvent {
  type: string;
  requestId?: string;
  roomId?: string;
  room?: LobbyRoom;
  message?: unknown;
  [key: string]: unknown;
}

export interface LobbyEventHost extends LobbyControllerHost {
  state: LobbyControllerHost["state"] & {
    apply(event: LobbyEvent, playerId: string): boolean;
    appendChat(event: LobbyEvent): boolean;
  };
  client: LobbyControllerHost["client"] & { bindMotionScope(room?: LobbyRoom): void };
  options: LobbyControllerHost["options"] & {
    speed(speed: number, version: string): void;
    onPageAudio?(page: string): void;
  };
  lobby?: LobbyControllerHost["lobby"] & { show(): void };
  roomView?: { dispose(): void };
  startCoordinator?: { reset(): void; update(room: LobbyRoom): void };
  autoReadyRoom?: string;
  autoReadyConsumed: boolean;
  roomLoading: boolean;
  generation: number;
  dialog?: LobbyDialogView;
  leaveConfirmation?: { roomId: string };
  voteDialogId?: string;
  garage?: unknown;
  garageLoading: boolean;
  trackSelect?: unknown;
  modalLoading: boolean;
  changingModal?: { kind: string };
  cancelCountdownModals(): void;
  maybeAutoReady(): void;
  showRoom(): Promise<void>;
  syncKickVoteDialog(): void;
}

export interface RoomSpeed {
  speed: number;
  version: string;
}

/** Called after a validated server event reaches the lobby controller. */
export function receiveLobbyEvent(host: LobbyEventHost, event: LobbyEvent,
  roomSpeed: (room: LobbyRoom) => RoomSpeed): void {
  if (event.type === "chat") {
    if (!host.disposed && host.state.appendChat(event)) host.render();
    return;
  }

  const previous = host.state.room;
  if (host.disposed || !host.state.apply(event, host.playerId)) return;
  const current = host.state.room;
  host.client.bindMotionScope(current);

  if (!current) {
    host.autoReadyRoom = undefined;
    host.autoReadyConsumed = false;
    host.manualStartAfter = 0;
    host.startCoordinator?.reset();
    ++host.generation;
    host.roomLoading = false;
    host.cancelDialog();
    host.roomView?.dispose();
    host.roomView = undefined;
    host.lobby?.show();
    host.render();
    host.options.onPageAudio?.("lobby");
    if (isTier(previous?.gameplay)) {
      host.options.status(event.code ? formatMultiplayerError(new Error(String(event.code))) : "已返回等级赛。", !!event.code);
      host.gameplay = previous.gameplay === "tierItem" ? "item" : "ordinary";
      return;
    }
    const timedOut = event.type === "left" && event.code === "ROOM_IDLE_TIMEOUT";
    if (timedOut) {
      host.options.status(tr("房间连续 10 分钟只有你一人，已自动解散。"), true);
    } else {
      host.options.status(event.type === "left" && !event.requestId
        ? tr("你已被移出房间。") : tr("已返回多人大厅。"));
    }
    if (host.channelName) void host.list(host.channelName, host.page, timedOut);
    return;
  }

  const gameplay = current.gameplay ?? "ordinary";
  if (!isPlayableGameplay(gameplay)) throw new Error(tr("未知的房间玩法"));
  host.gameplay = gameplay;
  if (host.autoReadyRoom !== current.roomId) {
    host.autoReadyRoom = current.roomId;
    host.manualStartAfter = 0;
    host.autoReadyConsumed = current.hostId === host.playerId;
  }
  if (previous?.roomId === current.roomId && current.phase === "open" &&
      current.hostId === host.playerId &&
      (previous.trackId !== current.trackId ||
        previous.randomTrackCode !== current.randomTrackCode)) {
    host.manualStartAfter = performance.now() + 3_000;
  }
  const confirmingLeave = host.leaveConfirmation?.roomId === current.roomId &&
    current.race?.raceId === previous?.race?.raceId &&
    waitingInRoom(current, host.playerId, host.startPresentation);
  if (current.phase !== "open" && !confirmingLeave) host.cancelDialog(false);

  const waiting = roomWaitReason(current, host.playerId);
  if (waiting) {
    if (!previous || previous.race?.raceId !== current.race?.raceId ||
        roomWaitReason(previous, host.playerId) !== waiting) {
      host.startCoordinator?.reset();
      if (waiting === "late") {
        host.options.status(tr("房间正在比赛中，本局结束后即可准备。"));
      } else if (waiting === "dropped") {
        host.options.status(tr("你未能完成加载，已退出本局比赛；其他玩家继续比赛，本局结束后即可准备。"), true);
      } else {
        host.options.status(tr("已返回原房间，等待其他玩家结束结算；全部返回后可重新准备。"));
      }
    }
  } else {
    host.startCoordinator?.update(current);
    if (current.phase === "loading" && !host.startCoordinator) {
      host.options.status(tr("正在加载比赛，{value}/{value2} 人已就绪…", { value: String(current.race?.loadedIds.length ?? 0), value2: String(current.members.length) }));
    } else if (current.phase === "countdown") {
      host.options.status(tr("已加载玩家等待统一起跑；超时玩家已按掉线处理。"));
    } else if (current.phase === "open" && current.raceError &&
        previous?.raceError !== current.raceError) {
      host.options.status(formatMultiplayerError(new Error(current.raceError)), true);
    }
  }

  const speed = roomSpeed(current);
  host.options.speed(speed.speed, speed.version);
  if (host.roomSettingsRoomId &&
      (current.roomId !== host.roomSettingsRoomId || current.hostId !== host.playerId)) {
    host.cancelDialog();
  }
  if (!host.roomSettingsRoomId &&
      ((host.dialog && !host.leaveConfirmation && !host.voteDialogId && !host.dialog.keepForRoom?.(current)) ||
        (!host.dialog && !host.garage && !host.garageLoading && !host.trackSelect &&
          !host.modalLoading && !host.voteDialogId))) {
    host.cancelDialog();
  }
  if (host.leaveConfirmation && !confirmingLeave &&
      (current.roomId !== host.leaveConfirmation.roomId || current.phase !== "open")) {
    host.cancelDialog();
  }
  if ((host.trackSelect || host.changingModal?.kind === "track") &&
      current.hostId !== host.playerId) {
    host.cancelDialog();
  }
  host.render();
  host.cancelCountdownModals();
  host.maybeAutoReady();
  if (isTier(gameplay)) {
    if (current.phase === "open") host.options.status("已匹配 8 人，正在分配比赛服务器…");
    return;
  }
  if (!host.roomView && !host.roomLoading) void host.showRoom();
  host.syncKickVoteDialog();
}
