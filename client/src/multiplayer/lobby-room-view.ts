import { tr } from "../i18n/locale";
import { formatMultiplayerError } from "./errors";
import type { LobbyRoom } from "./lobby-actions";
import type { LobbyDialogHost } from "./lobby-dialogs";
import { showRoomRiderCard } from "./lobby-rider-card";
import type { LobbyRoomEmblems } from "./lobby-room-emblems";

export interface RoomView {
  emblems?: Pick<LobbyRoomEmblems, "refresh">;
  show(): void;
  dispose(): void;
}

export interface RoomViewPlayer { playerId: string; name: string }

export interface RoomViewCallbacks {
  leave(): void;
  ready(ready: boolean): void;
  start?: () => void;
  canStart(): boolean;
  onCountdownLocked(): void;
  settings(): void;
  captureClock(): unknown;
  team(): void;
  rotationInfo?(): void;
  track(): void;
  garage?: () => void;
  chat(text: string): Promise<boolean>;
  onError(error: unknown): void;
  info(player: RoomViewPlayer): void;
  kick(player: RoomViewPlayer): void;
  slot(slot: number, closed: boolean): void;
  transfer(player: RoomViewPlayer): void;
  /** 隊伍隨機分配 (team rooms, host): deal the teams at random when the race starts. */
  randomTeam(enabled: boolean): void;
}

export interface RoomViewHost extends Pick<LobbyDialogHost, "openDialog" | "cancelDialog"> {
  options: {
    library: unknown;
    root: unknown;
    raceLoader?: unknown;
    garage?: unknown;
    audioContext?(): unknown;
    onPageAudio?(page: string): void;
    onActivate?(): void;
    status(message: string, error?: boolean): void;
    [key: string]: unknown;
  };
  state: { room?: LobbyRoom };
  client: { captureClock(): unknown; dispose(): void };
  lobby?: { hide(): void };
  roomView?: RoomView;
  playerId: string;
  generation: number;
  manualStartAfter: number;
  roomLoading: boolean;
  disposed: boolean;
  raceVisible: boolean;
  leaveRoom(reason: string): Promise<boolean>;
  mutate(message: Record<string, unknown>): Promise<boolean>;
  cancelCountdownModals(): void;
  changeRoomInfo(): Promise<void>;
  team(): Promise<void>;
  rotationInfo?(): Promise<void>;
  chooseTrack(): Promise<void>;
  chooseGarage(): Promise<void>;
  sendChat(text: string): Promise<boolean>;
  confirm(title: string, message: string, action: () => void): Promise<void>;
  render(): void;
  maybeAutoReady(): void;
}

export type LoadRoomView = (library: unknown, root: unknown, room: LobbyRoom,
  playerId: string, callbacks: RoomViewCallbacks & Record<string, unknown>,
  audioContext: unknown) => Promise<RoomView>;

/** Load the current room UI and bind commands to its current room revision. */
export async function showLobbyRoom(host: RoomViewHost, load: LoadRoomView): Promise<void> {
  const room = host.state.room;
  if (!room) return;
  const generation = ++host.generation;
  host.roomLoading = true;
  try {
    const view = await load(host.options.library, host.options.root, room,
      host.playerId, {
        ...host.options,
        leave: () => { void host.leaveRoom("lobby"); },
        ready: ready => {
          const current = host.state.room;
          if (current) void host.mutate({ type: "ready", roomId: current.roomId,
            revision: current.revision, ready });
        },
        start: host.options.raceLoader ? () => {
          const current = host.state.room;
          if (current && performance.now() > host.manualStartAfter) {
            void host.mutate({ type: "start", roomId: current.roomId,
              revision: current.revision });
          }
        } : undefined,
        canStart: () => performance.now() > host.manualStartAfter,
        onCountdownLocked: () => host.cancelCountdownModals(),
        settings: () => { void host.changeRoomInfo(); },
        captureClock: () => host.client.captureClock(),
        team: () => { void host.team(); },
        rotationInfo: () => { void host.rotationInfo?.(); },
        track: () => { void host.chooseTrack(); },
        garage: host.options.garage ? () => { void host.chooseGarage(); } : undefined,
        chat: text => host.sendChat(text),
        onError: error => host.options.status(formatMultiplayerError(error), true),
        info: player => { void showRoomRiderCard(host, player); },
        kick: player => {
          void host.confirm(tr("发起移出投票"), tr("对 {value} 发起移出投票？", { value: String(player.name) }), () => {
            const current = host.state.room;
            if (current) void host.mutate({ type: "kick", roomId: current.roomId,
              revision: current.revision, playerId: player.playerId });
          });
        },
        slot: (slot, closed) => {
          const current = host.state.room;
          if (current) void host.mutate({ type: "slot", roomId: current.roomId,
            revision: current.revision, slot, closed });
        },
        transfer: player => {
          void host.confirm(tr("移交房主"), tr("将房主移交给 {value}？", { value: String(player.name) }), () => {
            const current = host.state.room;
            if (current) void host.mutate({ type: "transfer-host", roomId: current.roomId,
              revision: current.revision, playerId: player.playerId });
          });
        },
        randomTeam: enabled => {
          const current = host.state.room;
          if (current) void host.mutate({ type: "random-team", roomId: current.roomId,
            revision: current.revision, enabled });
        },
      }, host.options.audioContext?.());
    if (host.disposed || generation !== host.generation ||
        host.state.room?.roomId !== room.roomId) {
      view.dispose();
      return;
    }
    host.roomView = view;
    if (!host.raceVisible) view.show();
    host.lobby?.hide();
    host.render();
    host.maybeAutoReady();
    if (!host.raceVisible) host.options.onPageAudio?.("room");
    host.options.status(host.options.raceLoader
      ? tr("已进入房间。支持个人和组队竞速，可使用本地车库改装。")
      : tr("已进入房间。可选车、选图、聊天、准备和管理成员；比赛尚未接入。"));
  } catch (error) {
    if (!host.disposed && generation === host.generation) {
      host.options.status(tr("房间界面加载失败：{value}。已断开房间，请返回单人游戏重试。", { value: String(formatMultiplayerError(error)) }), true);
      host.client.dispose();
    }
  } finally {
    if (generation === host.generation) host.roomLoading = false;
  }
}
