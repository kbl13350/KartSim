import { tr } from "../i18n/locale";
import { settingsResourceEntry } from "../ui/resource-panel";
import type { ReadyOptions } from "./ready-flow";
import { tellPlayer } from "../ui/game-popups";

interface GameOptions {
  mainMenuBgmPath: string;
  enableRoadSound?: boolean;
  [key: string]: unknown;
}

interface SettingsView {
  dispose(): void;
  setRoomSpeed(speed: number, version: string): void;
}

interface ReadyView {
  setSpeedChannel(channel: { version: string; settingSpeed: number }): void;
  activateTrainingShortcut(): void;
}

interface Lobby {
  hasModal: boolean;
  isInRoom: boolean;
  refreshAutoReady(): void;
  handleRoomShortcut(event: KeyboardEvent): boolean;
  quickJoinShortcut(): void;
}

export interface ReadySettingsController {
  host: {
    root: HTMLElement;
    hud: { showDebugText(message: string, level: string): void };
    shell: {
      modal?: string;
      openModal(name: string): boolean;
      closeModal(name: string): void;
    };
    toonStageBinding: { retain(environment: unknown): void };
    getLibrary(): unknown;
    getAudioContext(): { resume(): Promise<unknown> } | undefined;
    getInterfaceAudio(): { playClick(): void } | undefined;
    getBgm(): {
      prepareMultiplayer(library: unknown, path: string): Promise<unknown>;
      playMultiplayer(page: string): void;
    } | undefined;
    getGameOptions(): GameOptions;
    setGameOptions(options: GameOptions): void;
    saveGameOptions(): void;
    applyInputKeyMap(options: GameOptions): void;
    applyAudioOptions(options: GameOptions): void;
    getReadyOptions(): ReadyOptions;
    setReadyOptions(options: ReadyOptions): void;
    previewSettings(options: GameOptions): void;
    confirmSettings(options: GameOptions, speed: number, version: string): void;
    closeSettings(): void;
  };
  disposed: boolean;
  settingsOpening: boolean;
  multiplayer?: Lobby;
  activeSettings?: SettingsView;
  activeHome?: unknown;
  activeGarage?: unknown;
  activeTimeAttackReady?: ReadyView;
  activeWindowNotice?: { dispose(): void };
  readyToonEnvironment?: { dispose(): void };
  /** The shop (ready-shop.ts) covers the page, or is loading to. */
  activeShop?: unknown;
  shopOpening?: boolean;
  readyStageContext(): { library: unknown };
  readyModalBusy(): boolean;
  publishRaceSpeedChannel(): void;
  returnGarageToReady(): void;
  closeSettings(): void;
  showTrackSelectError(error: unknown): void;
}

export interface ReadySettingsDependencies {
  loadSettings(options: Record<string, unknown>): Promise<SettingsView>;
  speedLabel(options: ReadyOptions): number;
  chooseSpeed(version: string, speed: number): number;
  defaultSpeed: number;
  defaultVersion: string;
  persistGameOptions(options: GameOptions): void;
}

/** Open settings from Ready or the lobby with the proper speed lock. */
export async function openReadySettings(controller: ReadySettingsController,
  deps: ReadySettingsDependencies): Promise<void> {
  const lobby = controller.multiplayer;
  if (controller.settingsOpening || controller.activeSettings || controller.disposed ||
      lobby?.hasModal || (!lobby && (controller.readyModalBusy() ||
        !controller.activeTimeAttackReady))) return;
  const { library } = controller.readyStageContext();
  if (!lobby) controller.host.shell.openModal("settings");
  controller.settingsOpening = true;
  try {
    await controller.host.getAudioContext()?.resume();
    controller.host.getInterfaceAudio()?.playClick();
    const view = await deps.loadSettings({
      library,
      root: controller.host.root,
      initial: controller.host.getGameOptions(),
      initialSpeed: lobby
        ? deps.speedLabel(controller.host.getReadyOptions())
        : controller.host.getReadyOptions().settingSpeed ?? deps.defaultSpeed,
      initialVersion: controller.host.getReadyOptions().version ?? deps.defaultVersion,
      speedLocked: !!lobby,
      onPreview: (options: GameOptions) => controller.host.previewSettings(options),
      onConfirm: (options: GameOptions, speed: number, version: string) =>
        controller.host.confirmSettings(options, speed, version),
      onCancel: () => controller.host.closeSettings(),
      onActivate: () => controller.host.getInterfaceAudio()?.playClick(),
      // 变更设置 → 资源下载: the window stays reachable after its top-bar button hides.
      onResources: settingsResourceEntry(controller.host.root, {
        onActivate: () => controller.host.getInterfaceAudio()?.playClick(),
      }),
    });
    if (controller.disposed || lobby !== controller.multiplayer) {
      view.dispose();
      return;
    }
    if (lobby) view.setRoomSpeed(
      deps.speedLabel(controller.host.getReadyOptions()),
      controller.host.getReadyOptions().version ?? deps.defaultVersion);
    controller.activeSettings = view;
  } catch (error) {
    tellPlayer(controller.host.hud, tr("设置窗口：{error}", { error: String(error) }));
    if (controller.host.shell.modal === "settings")
      controller.host.shell.closeModal("settings");
  } finally {
    controller.settingsOpening = false;
  }
}

export function previewReadySettings(controller: ReadySettingsController,
  options: GameOptions): void {
  if (!controller.host.getAudioContext()) return;
  controller.host.applyAudioOptions({
    ...options,
    enableRoadSound: controller.host.getGameOptions().enableRoadSound,
  });
}

/** The home screen covers Ready, whose default track is the single-player one. */
export function syncHomeMusic(controller: {
  activeHome?: unknown; activeHouse?: unknown; activeGarage?: unknown;
  multiplayer?: unknown; disposed: boolean;
  host: {
    getGameOptions?(): { mainMenuBgmPath?: string };
    getLibrary(): unknown;
    getBgm(): {
      playReady?(): void;
      prepareMultiplayer?(library: unknown, path: string): Promise<unknown>;
      playMultiplayer?(page: string): void;
    } | undefined;
    hud: { showDebugText(message: string, level: string): void };
  };
}, reset = false): void {
  const { host, activeHome: home } = controller;
  if (!home || controller.multiplayer || controller.activeHouse || controller.activeGarage) return;
  const path = host.getGameOptions?.().mainMenuBgmPath;
  if (!path) {
    if (reset) host.getBgm()?.playReady?.();
    return;
  }
  const library = host.getLibrary();
  const bgm = host.getBgm();
  if (!library || !bgm?.prepareMultiplayer) return;
  void bgm.prepareMultiplayer(library, path).then(() => {
    if (!controller.disposed && controller.activeHome === home && !controller.activeGarage &&
        !controller.multiplayer && !controller.activeHouse && host.getGameOptions?.().mainMenuBgmPath === path)
      bgm.playMultiplayer?.("lobby");
  }).catch(error => host.hud.showDebugText(`主页面音乐：${String(error)}`, "error"));
}

/** Commit settings and refresh lobby music or the Ready speed channel. */
export function confirmReadySettings(controller: ReadySettingsController,
  options: GameOptions, speed: number, version: string,
  deps: ReadySettingsDependencies): void {
  const host = controller.host;
  if (controller.multiplayer) {
    const bgmChanged = host.getGameOptions().mainMenuBgmPath !== options.mainMenuBgmPath;
    host.setGameOptions({ ...options });
    host.applyInputKeyMap(options);
    host.saveGameOptions();
    host.closeSettings();
    controller.multiplayer.refreshAutoReady();
    if (bgmChanged) {
      const library = host.getLibrary();
      const bgm = host.getBgm();
      const lobby = controller.multiplayer;
      if (library && bgm && lobby) void bgm.prepareMultiplayer(
        library, options.mainMenuBgmPath).then(() => {
        if (controller.multiplayer === lobby && !lobby.isInRoom)
          bgm.playMultiplayer("lobby");
      }).catch(error =>
        host.hud.showDebugText(`主页面音乐：${String(error)}`, "error"));
    }
    return;
  }
  const musicChanged = controller.activeHome && host.getGameOptions().mainMenuBgmPath !== options.mainMenuBgmPath;
  const settingSpeed = deps.chooseSpeed(version, speed);
  host.setGameOptions({ ...options });
  host.applyInputKeyMap(options);
  host.saveGameOptions();
  const previous = host.getReadyOptions();
  const next = { ...previous, version, settingSpeed };
  const speedChanged = deps.speedLabel(next) !== deps.speedLabel(previous);
  host.setReadyOptions(next);
  host.closeSettings();
  if (speedChanged) controller.publishRaceSpeedChannel();
  if (musicChanged) syncHomeMusic(controller, true);
}

export function publishReadyRaceSpeed(controller: ReadySettingsController,
  deps: ReadySettingsDependencies): void {
  if (controller.activeGarage) {
    controller.returnGarageToReady();
    return;
  }
  const options = controller.host.getReadyOptions();
  controller.activeTimeAttackReady?.setSpeedChannel({
    version: options.version ?? deps.defaultVersion,
    settingSpeed: options.settingSpeed ?? deps.defaultSpeed,
  });
}

export function saveReadyGameOptions(controller: ReadySettingsController,
  persist: ReadySettingsDependencies["persistGameOptions"]): void {
  try {
    persist(controller.host.getGameOptions());
  } catch (error) {
    tellPlayer(controller.host.hud, tr("本次游戏设置未保存：{error}", { error: String(error) }));
  }
}

export function closeReadySettings(controller: ReadySettingsController): void {
  const host = controller.host;
  if (host.getAudioContext()) host.applyAudioOptions(host.getGameOptions());
  controller.activeSettings?.dispose();
  controller.activeSettings = undefined;
  if (host.shell.modal === "settings") host.shell.closeModal("settings");
}

export function showReadyTrackSelectError(controller: ReadySettingsController,
  error: unknown): void {
  controller.host.hud.showDebugText(
    `SelectTrackEx fail-closed：${error instanceof Error ? error.message : String(error)}`,
    "error");
}

export function handleReadyShortcut(controller: ReadySettingsController,
  event: KeyboardEvent): boolean {
  // Nothing behind the shop answers keys: no race start, ready toggle or
  // option toggle (the shop stops its keys itself; this covers its loading).
  if (controller.activeShop || controller.shopOpening) {
    if (event.code === "F5") event.preventDefault();
    return true;
  }
  if (controller.multiplayer?.handleRoomShortcut(event)) return true;
  if (event.code !== "F5" || !controller.activeTimeAttackReady) return false;
  event.preventDefault();
  if (controller.multiplayer) {
    if (!controller.activeSettings && !controller.settingsOpening)
      controller.multiplayer.quickJoinShortcut();
  } else if (!controller.readyModalBusy()) {
    controller.activeTimeAttackReady.activateTrainingShortcut();
  }
  return true;
}

/** Release the shared toon scene after Ready or garage leaves the stage. */
export function releaseReadyToonEnvironment(controller: ReadySettingsController): void {
  controller.activeWindowNotice?.dispose();
  controller.activeWindowNotice = undefined;
  const environment = controller.readyToonEnvironment;
  if (!environment) return;
  controller.host.toonStageBinding.retain(environment);
  environment.dispose();
  controller.readyToonEnvironment = undefined;
}
