import { isDuo, specialMode } from "./rotation-rules";
import { tr } from "../i18n/locale";
import { activeBrowserSession } from "../account/account-runtime";
import { MenusApi } from "../menus/menus-api";
import { ImageCache, type BmlLibrary } from "../ui/bml-kit";
import { LobbyRoomEmblems } from "./lobby-room-emblems";
/** Creates the room view and binds its keyboard shortcuts and live resources. */

interface RoomChat { sequence: number }
interface RoomSnapshot { phase: string; chat?: RoomChat[] }
interface RoomEmotion { marker: string }

export interface ConstructedLobbyRoom {
  playerId: unknown;
  actions: unknown;
  library: unknown;
  room: RoomSnapshot;
  lastChatSequence: number;
  roleTeams: unknown[];
  emotions: RoomEmotion[];
  countdown: { dispose(): void; reset(): void };
  view: {
    element: { contains(target: unknown): boolean;
      addEventListener(type: string, listener: unknown, capture: boolean): void;
      hidden: boolean };
    comboOpen?: boolean;
    dispose(): void;
    focus(name: string): void;
    render(): void;
  };
  trackChangeNotice: { dispose(): void };
  /** The lobby status bar over the room, when the lobby offers one. */
  topBar?: { dispose(): void };
  previews: unknown;
  emblems?: LobbyRoomEmblems;
  visible: boolean;
  animation?: number;
  busy: boolean;
  connected: boolean;
  disposed: boolean;
  emotionWheelOpen: boolean;
  onEmotionKey: (event: RoomKeyboardEvent) => void;
  onRoomKey: (event: RoomKeyboardEvent) => void;
  installRoomKeyboard(): void;
  updateCountdown(room: RoomSnapshot): void;
  toggleEmotionWheel(): void;
  sendEmotion(emotion: RoomEmotion): void;
}

interface RoomKeyboardEvent {
  target?: { matches?(selector: string): boolean } | null;
  key?: string;
  code: string;
  altKey?: boolean;
  metaKey?: boolean;
  ctrlKey?: boolean;
  repeat?: boolean;
  isComposing?: boolean;
  preventDefault(): void;
  stopPropagation(): void;
}

/** The lobby's status bar factory, passed with the room actions (ready-multiplayer.ts). */
export type LobbyRoomTopBarMount = (host: HTMLElement) => { dispose(): void } | undefined;

export interface LobbyRoomConstructionDependencies {
  mode(room: RoomSnapshot): string;
  loadRoleTeams(library: unknown): Promise<unknown[]>;
  loadEmotions(library: unknown): Promise<RoomEmotion[]>;
  loadCountdown(library: unknown): Promise<ConstructedLobbyRoom["countdown"]>;
  loadDefinition(library: unknown, roadblock: boolean, brawl?: boolean, duo?: boolean, rotation?: boolean): Promise<unknown>;
  withEmotions(definition: unknown, emotions: RoomEmotion[]): unknown;
  loadView(options: Record<string, unknown>): Promise<ConstructedLobbyRoom["view"]>;
  /** Paints the lobby scene under the room window, as the original stage does. */
  drawBackdrop(context: CanvasRenderingContext2D,
    area: { x: number; y: number; width: number; height: number }): void;
  /** Mounts the lobby status bar into the room element (lobby-room-top-bar.ts). */
  attachTopBar(element: ConstructedLobbyRoom["view"]["element"],
    mount: LobbyRoomTopBarMount): { dispose(): void } | undefined;
  loadTrackChangeNotice(library: unknown, root: unknown, room: RoomSnapshot,
    playerId: unknown): Promise<ConstructedLobbyRoom["trackChangeNotice"]>;
  createPreviews(library: unknown, render: () => void,
    onError: (error: unknown) => void, emotions: RoomEmotion[],
    audioContext: unknown): unknown;
}

export function initializeLobbyRoom(host: ConstructedLobbyRoom,
  room: RoomSnapshot, playerId: unknown, actions: unknown,
  library: unknown): void {
  host.playerId = playerId;
  host.actions = actions;
  host.library = library;
  host.room = room;
  host.lastChatSequence = room.chat?.at(-1)?.sequence ?? 0;
}

/** The room template: the roadblock or 50人乱斗 variant by the room's mode (asked once). */
function loadRoomDefinition(library: unknown, mode: string,
  dependencies: LobbyRoomConstructionDependencies): Promise<unknown> {
  if (specialMode(mode)?.channel === "RotationMode")
    return dependencies.loadDefinition(library, false, false, isDuo(mode), true);
  return mode === "brawl" ? dependencies.loadDefinition(library, false, true)
    : dependencies.loadDefinition(library, mode === "roadblock");
}

export async function loadLobbyRoom<T extends ConstructedLobbyRoom>(
  create: (room: RoomSnapshot, playerId: unknown, actions: unknown,
    library: unknown) => T,
  library: unknown, root: unknown, room: RoomSnapshot, playerId: unknown,
  actions: { onActivate?: unknown; onHover?: unknown;
    onError?(error: unknown): void; topBar?: LobbyRoomTopBarMount },
  audioContext: unknown,
  dependencies: LobbyRoomConstructionDependencies): Promise<T> {
  const host = create(room, playerId, actions, library);
  if (dependencies.mode(room) === "roadblock") {
    host.roleTeams = await dependencies.loadRoleTeams(library);
  }
  host.emotions = await dependencies.loadEmotions(library);
  host.countdown = await dependencies.loadCountdown(library);

  try {
    const mode = dependencies.mode(room);
    host.view = await dependencies.loadView({
      library, root, preserveDisplayPixels: true, smoothImages: true,
      definition: dependencies.withEmotions(await loadRoomDefinition(library, mode, dependencies),
        host.emotions),
      roots: ["stage_/mqReady", "stage_/common", "stage_/gameReady",
        "gui_/windowTemplate", ...(specialMode(mode)?.channel === "RotationMode" ? ["stage_/mqReady/rotationMode"] : [])],
      label: tr("多人游戏房间"),
      backdrop: dependencies.drawBackdrop,
      state: (node: unknown) => (host as T & { state(node: unknown): unknown }).state(node),
      onActivate: actions.onActivate, onHover: actions.onHover,
    });
    // The compact 50-seat grid has no emblem panels.
    const session = activeBrowserSession();
    if (session && mode !== "brawl") {
      const api = new MenusApi(session);
      const changed = () => {
        if (host.visible && host.connected && !host.disposed && host.animation === undefined)
          host.view.render();
      };
      host.emblems = new LobbyRoomEmblems((name, signal) => api.rider(name, signal),
        new ImageCache(library as BmlLibrary, changed), changed);
    }
  } catch (error) {
    host.countdown.dispose();
    throw error;
  }

  // The original keeps the lobby's status bar above the ready room.
  if (actions.topBar) {
    host.topBar = dependencies.attachTopBar(host.view.element, actions.topBar);
  }

  try {
    host.trackChangeNotice = await dependencies.loadTrackChangeNotice(
      library, root, room, playerId);
  } catch (error) {
    host.topBar?.dispose();
    host.view.dispose();
    host.countdown.dispose();
    throw error;
  }

  host.previews = dependencies.createPreviews(library, () => host.view.render(),
    error => actions.onError?.(error), host.emotions, audioContext);
  host.view.element.addEventListener("keydown", host.onEmotionKey, true);
  host.installRoomKeyboard();
  host.updateCountdown(room);
  return host;
}

const editableSelector = "input, textarea, [contenteditable], [contenteditable] *, .ks-emotion-panel button, .ks-emotion-panel button *, .ks-emotion-toggle, .ks-emotion-toggle *";

/** Room-local Backquote and digit keys control the original emotion wheel. */
export function handleLobbyEmotionKey(host: ConstructedLobbyRoom,
  event: RoomKeyboardEvent): void {
  if (!host.view?.element.contains(event.target) || !host.connected ||
    host.busy || host.room.phase !== "open" || event.altKey || event.metaKey ||
    event.repeat) return;
  const editing = event.target?.matches?.(editableSelector) ?? false;
  if (!event.ctrlKey && !editing && event.code === "Backquote") {
    event.preventDefault();
    event.stopPropagation();
    host.toggleEmotionWheel();
    return;
  }
  if (!event.ctrlKey && host.emotionWheelOpen && event.code === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    host.toggleEmotionWheel();
    return;
  }
  if (!event.ctrlKey && (editing || !host.emotionWheelOpen)) return;
  const digit = Number(event.code.slice(5));
  if (!event.code.startsWith("Digit") || digit < 1 || digit > 9) return;
  event.preventDefault();
  event.stopPropagation();
  if (digit === 9) {
    host.toggleEmotionWheel();
    return;
  }
  const emotion = host.emotions[digit - 1];
  if (emotion) host.sendEmotion(emotion);
}

/** Enter focuses room chat only while the room can accept commands. */
export function handleLobbyRoomKey(host: ConstructedLobbyRoom,
  event: RoomKeyboardEvent, documentBody: unknown): void {
  if (event.key !== "Enter" || event.isComposing || host.disposed ||
    host.view?.element.hidden ||
    (!host.view?.element.contains(event.target) && event.target !== documentBody) ||
    !host.connected || host.busy || host.room.phase !== "open" ||
    host.view.comboOpen || event.target?.matches?.(editableSelector)) return;
  event.preventDefault();
  event.stopPropagation();
  host.view.focus("채팅");
}
