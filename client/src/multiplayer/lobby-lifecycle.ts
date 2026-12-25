import { tr } from "../i18n/locale";
import { cheatKickMessage, cheatKickOf, type CheatKick } from "./cheat-kick";
import type { LobbyRoom } from "./lobby-actions";
import type { LobbyDialogView } from "./lobby-dialogs";
import { disposeNodeClients, dropNodeClients, enterRaceHost, measureForRoom, roomCameHome,
  type NodeAssignment, type RaceHostLobby } from "./race-host";

interface Disposable { dispose(): void }

export interface LobbyLifecycleHost {
  options: {
    status(message: string, error?: boolean): void;
    toggleAutoReady?: () => boolean | undefined;
    autoReadyEnabled?: () => boolean;
    /**
     * The game server connection was lost (kick: the anti-cheat closed it);
     * without it the page shows the message instead.
     */
    onDisconnected?: (kick?: CheatKick) => void;
  };
  client: {
    subscribe(listener: (event: unknown) => void): () => void;
    onClose(listener: () => void): () => void;
    dispose(): void;
  };
  state: { room?: LobbyRoom };
  lobby?: Disposable & { setEnabled(enabled: boolean): void; setInert(inert: boolean): void; show?(): void };
  roomView?: Disposable & {
    update(room: LobbyRoom, busy: boolean, connected: boolean): void;
    activateReadyShortcut(): void;
  };
  dialog?: LobbyDialogView;
  trackSelect?: Disposable;
  garage?: Disposable;
  loadingView?: Disposable;
  startMission?: Disposable;
  rpNotice?: Disposable;
  startCoordinator?: Disposable & { reset(): void };
  accountAbort: AbortController;
  refresh?: ReturnType<typeof setInterval>;
  leaveConfirmation?: { resolve(value: boolean): void };
  playerId: string;
  /** The anti-cheat kick announced before the connection closed. */
  cheatKick?: CheatKick;
  connected: boolean;
  busy: boolean;
  leaving: boolean;
  modalLoading: boolean;
  raceVisible: boolean;
  hasModal: boolean;
  disposed: boolean;
  autoReadyConsumed: boolean;
  generation: number;
  dialogGeneration: number;
  receive(event: unknown): void;
  render(): void;
  syncLoadingView(): void;
  cancelDialog(): void;
  quickJoin(): Promise<void>;
}

export function bindLobbyClient(host: LobbyLifecycleHost): void {
  const client = host.client;
  const nodes = host as unknown as RaceHostLobby;
  // With the global lobby, host.client is the node's while a room races
  // there (race-host.ts); this lobby connection stays open meanwhile.
  const current = () => (nodes.lobbyClient ?? host.client) === (client as unknown);
  client.subscribe(event => {
    const kick = cheatKickOf(event);
    if (kick && current()) host.cheatKick = kick;
    const typed = event as { type?: string; room?: { roomId?: string } };
    if (typed?.type === "race-host") {
      if (current()) void enterRaceHost(nodes, event as NodeAssignment);
      return;
    }
    if (typed?.type === "left" && current()) roomCameHome(nodes, (event as { roomId?: string }).roomId);
    host.receive(event);
    if (typed?.type === "room" && current()) roomCameHome(nodes, typed.room?.roomId);
    if (current() && !nodes.raceClient) measureForRoom(nodes, host.state.room?.roomId);
  });
  client.onClose(() => {
    if (host.disposed || !current() || !host.connected) return;
    host.connected = false;
    dropNodeClients(nodes);
    // Detach the room before disposing a visible race. Its normal return
    // would otherwise remount the room just before we destroy it.
    const previousRoom = host.state.room;
    host.state.room = undefined;
    host.startCoordinator?.reset();
    host.cancelDialog();
    // The server already took this player out of the room. The cached
    // snapshot (still racing or on the podium) could never be left without
    // a connection, so drop it and show the room list behind it.
    if (previousRoom) {
      ++host.generation;
      host.roomView?.dispose();
      host.roomView = undefined;
      host.lobby?.show?.();
    }
    host.render();
    const kick = host.cheatKick;
    if (host.options.onDisconnected) host.options.onDisconnected(kick);
    else if (kick) host.options.status(cheatKickMessage(kick), true);
    else host.options.status(tr("联机服务已断开。请返回单人游戏，再重新进入多人游戏。"), true);
  });
}

export function disposeLobby(host: LobbyLifecycleHost): void {
  if (host.disposed) return;
  host.disposed = true;
  host.accountAbort.abort();
  host.startCoordinator?.dispose();
  ++host.generation;
  clearInterval(host.refresh);
  host.startMission?.dispose();
  host.startMission = undefined;
  host.rpNotice?.dispose();
  host.rpNotice = undefined;
  ++host.dialogGeneration;
  host.leaveConfirmation?.resolve(false);
  host.leaveConfirmation = undefined;
  disposeNodeClients(host as unknown as RaceHostLobby);
  host.dialog?.dispose();
  host.trackSelect?.dispose();
  host.garage?.dispose();
  host.roomView?.dispose();
  host.lobby?.dispose();
  host.loadingView?.dispose();
  host.loadingView = undefined;
}

export function renderLobby(host: LobbyLifecycleHost): void {
  host.syncLoadingView();
  host.lobby?.setEnabled(host.connected && !host.busy && !host.leaving && !host.state.room);
  host.lobby?.setInert(!!host.dialog || host.modalLoading || host.busy || host.leaving);
  if (host.state.room) {
    host.roomView?.update(host.state.room,
      host.busy || host.leaving || !!host.dialog || !!host.trackSelect ||
        !!host.garage || host.modalLoading,
      host.connected);
  }
  host.dialog?.setBusy?.(host.busy || (!host.connected && !host.leaveConfirmation));
}

export function lobbyNetworkDiagnostics(host: {
  client: { networkDiagnostics(): unknown };
}): unknown {
  return host.client.networkDiagnostics();
}

export function refreshLobbyAutoReady(host: LobbyLifecycleHost): void {
  host.render();
}

export function maybeAutoReadyInRoom(host: LobbyLifecycleHost): void {
  const room = host.state.room;
  if (!room || !host.roomView || !host.options.autoReadyEnabled?.() ||
      !host.connected || host.disposed || host.raceVisible || room.phase !== "open" ||
      room.hostId === host.playerId || host.autoReadyConsumed) return;
  const member = room.members.find(candidate => candidate.playerId === host.playerId);
  if (member) {
    host.autoReadyConsumed = true;
    if (!member.ready && !host.hasModal) host.roomView.activateReadyShortcut();
  }
}

export function quickJoinShortcut(host: LobbyLifecycleHost): void {
  if (!host.disposed && host.connected && !host.state.room && !host.busy &&
      !host.dialog && !host.trackSelect && !host.modalLoading) void host.quickJoin();
}

export interface RoomShortcutEvent {
  code: string;
  repeat?: boolean;
  altKey?: boolean;
  ctrlKey?: boolean;
  metaKey?: boolean;
  isComposing?: boolean;
  target?: { matches?(selector: string): boolean } | null;
  preventDefault(): void;
  stopPropagation(): void;
}

export function handleRoomShortcut(host: LobbyLifecycleHost,
  event: RoomShortcutEvent): boolean {
  const room = host.state.room;
  if (!room || !host.roomView || host.raceVisible || host.disposed ||
      !host.connected || host.hasModal || host.busy || room.phase !== "open" ||
      (event.code !== "F5" && event.code !== "KeyP") || event.repeat ||
      event.altKey || event.ctrlKey || event.metaKey || event.isComposing ||
      event.target?.matches?.("input, textarea, [contenteditable], [contenteditable] *")) {
    return false;
  }
  event.preventDefault();
  event.stopPropagation();
  if (event.code === "KeyP") {
    const enabled = host.options.toggleAutoReady?.();
    if (enabled !== undefined) {
      host.options.status(tr(enabled ? "自动准备已开启。" : "自动准备已关闭。"));
      host.render();
    }
    return true;
  }
  host.roomView.activateReadyShortcut();
  return true;
}
