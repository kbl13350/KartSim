import { isTier } from "./tier-rules";
import { tr } from "../i18n/locale";
import { formatMultiplayerError } from "./errors";
import type { Gameplay, LobbyControllerHost, LobbyRoom } from "./lobby-actions";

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
  dialog?: unknown;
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

const gameplaySet = new Set<Gameplay>([
  "ordinary", "grip", "shadow", "roadblock", "lte", "giant", "rp", "rpSpeed", "rpItem", "tierSpeed", "tierItem", "item", "brawl", "brave", "deathmatch",
]);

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
    host.options.status(event.type === "left" && !event.requestId
      ? tr("你已被移出房间。") : tr("已返回多人大厅。"));
    if (host.channelName) void host.list(host.channelName, host.page);
    return;
  }

  const gameplay = current.gameplay ?? "ordinary";
  if (!gameplaySet.has(gameplay)) throw new Error(tr("未知的房间玩法"));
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
  if (current.phase !== "open") host.cancelDialog(false);

  const roster = current.race?.roster as Array<{ playerId: string }> | undefined;
  const lateJoiner = Array.isArray(roster) &&
    !roster.some(member => member.playerId === host.playerId);
  // Not in the release: past loading, a racer who has not loaded was dropped
  // by the server (load failure or timeout) while the others race on.
  const droppedOut = !lateJoiner && Array.isArray(roster) && current.phase !== "loading" &&
    !current.race?.loadedIds.includes(host.playerId);
  if (lateJoiner) {
    // Joined after the start: not in this race's frozen roster, so wait in the room.
    host.startCoordinator?.reset();
    host.options.status(tr("房间正在比赛中，本局结束后即可准备。"));
  } else if (droppedOut) {
    host.startCoordinator?.reset();
    host.options.status(tr("你未能完成加载，已退出本局比赛；其他玩家继续比赛，本局结束后即可准备。"), true);
  } else if (current.race?.returnedIds?.includes(host.playerId)) {
    host.startCoordinator?.reset();
    host.options.status(tr("已返回原房间，等待其他玩家结束结算；全部返回后可重新准备。"));
  } else {
    host.startCoordinator?.update(current);
  }
  if (lateJoiner || droppedOut) {
    // Status set above; the phase messages below are for racers.
  } else if (current.phase === "loading" && !host.startCoordinator) {
    host.options.status(tr("正在加载比赛，{value}/{value2} 人已就绪…", { value: String(current.race?.loadedIds.length ?? 0), value2: String(current.members.length) }));
  } else if (current.phase === "countdown") {
    host.options.status(tr("已加载玩家等待统一起跑；超时玩家已按掉线处理。"));
  } else if (current.phase === "open" && current.raceError) {
    host.options.status(formatMultiplayerError(new Error(current.raceError)), true);
  }

  const speed = roomSpeed(current);
  host.options.speed(speed.speed, speed.version);
  if (host.roomSettingsRoomId &&
      (current.roomId !== host.roomSettingsRoomId || current.hostId !== host.playerId)) {
    host.cancelDialog();
  }
  if (!host.roomSettingsRoomId &&
      ((host.dialog && !host.leaveConfirmation && !host.voteDialogId) ||
        (!host.dialog && !host.garage && !host.garageLoading && !host.trackSelect &&
          !host.modalLoading && !host.voteDialogId))) {
    host.cancelDialog();
  }
  if (host.leaveConfirmation &&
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
