import { activeBrowserSession } from "../account/account-runtime";
import { specialMode, specialOpen } from "../multiplayer/rotation-rules";
import { tr } from "../i18n/locale";
import { isItemChannel } from "../multiplayer/lobby-item-mode";
import { DEATHMATCH_LABEL, DEATHMATCH_RULES_HINT } from "../multiplayer/lobby-deathmatch-mode";
import type { LobbyRoomSummary } from "./lobby-list-draw";
import {
  createLobbyListUiState, lobbyCategory, lobbyTab, lobbyTabAvailable, requestLobbyList,
  selectLobbyCategory, type LobbyFilterKey, type LobbyListUiState,
} from "./lobby-list-layout";

export interface LobbyListActionHost {
  hits: Array<{ name: string }>;
  rooms: LobbyRoomSummary[];
  channelName?: string;
  page: number;
  gameplay: string;
  enabled?: boolean;
  lobbyUi?: LobbyListUiState;
  render?(): void;
  options: {
    version?: string;
    onActivate?(): void;
    onMode(channel: string, page: number, gameplay: string): void;
    onCreate?(): void;
    onQuickJoin?(): void;
    /** 卡丁城: the city card opens the open-world city instead of a room list. */
    onCity?(): void;
    onRotationInfo?(gameplay: string): void;
    tierSpecial?(action: string): void;
    onJoin?(room: LobbyRoomSummary): void;
    onUnavailable?(title: string, message: string): void;
  };
}

/** Dispatch one activated lobby control by its hit name. */
export function activateLobbyListEntry(
  host: LobbyListActionHost,
  name: string,
  modeForButton: (name: string) => { gameplay: string } | undefined,
  isChannel: (name: string) => boolean,
): void {
  if (!host.hits.some(hit => hit.name === name)) return;
  host.options.onActivate?.();
  const state = host.lobbyUi ??= createLobbyListUiState();

  if (name === "categories:next" || name === "categories:previous") {
    state.categoryPage = name === "categories:next" ? 1 : 0;
    host.render?.();
    return;
  }
  if (name.startsWith("special:")) {
    host.options.tierSpecial?.(name.slice(8));
    return;
  }
  if (name === "rotationInfo") {
    host.options.onRotationInfo?.(state.category);
    return;
  }
  if (name.startsWith("privacy:")) {
    const privacy = name.slice(8);
    if (privacy !== "" && privacy !== "locked" && privacy !== "open") return;
    if (state.privacy === privacy) return;
    state.privacy = privacy;
    if (host.channelName) requestLobbyList(state, () => host.options.onMode(host.channelName!, 0, host.gameplay));
    host.render?.();
    return;
  }

  if (name === "deathmatchInfo" && state.category === "deathmatch") {
    host.options.onUnavailable?.(tr(DEATHMATCH_LABEL), tr(DEATHMATCH_RULES_HINT));
    return;
  }

  if (name.startsWith("tab:")) {
    const tab = lobbyTab(name.slice(4));
    if (!tab) return;
    if (!lobbyTabAvailable(tab, host.options.version)) {
      host.options.onUnavailable?.(tab.title, tab.unavailable ??
        tr("{0}需要 P3553 资源版本。", { "0": tab.title }));
      return;
    }
    if (tab.id === state.tab) return;
    const category = tab.categories[0]!;
    selectLobbyCategory(state, category.id);
    host.render?.();
    if (host.enabled !== false) requestLobbyList(state, () =>
      host.options.onMode(category.channel, 0, category.gameplay));
    return;
  }
  if (name.startsWith("cat:")) {
    const found = lobbyCategory(name.slice(4));
    if (!found) return;
    if (found.category.gameplay === "tierSpeed" || found.category.gameplay === "tierItem") {
      host.options.onMode(found.category.channel, 0, found.category.gameplay);
      return;
    }
    if (found.category.gameplay === "city") { host.options.onCity?.(); return; }
    const special = specialMode(found.category.gameplay);
    if (special && !specialOpen(special, activeBrowserSession()?.serverNow() ?? Date.now())) {
      host.options.onRotationInfo?.(special.gameplay);
      return;
    }
    const previous = state.category;
    selectLobbyCategory(state, found.category.id);
    host.render?.();
    // A narrower server filter must start at page zero.
    const sameList = previous === found.category.id && found.category.gameplay === host.gameplay &&
      host.channelName !== undefined && found.category.channels.includes(host.channelName);
    requestLobbyList(state, () =>
      host.options.onMode(sameList ? host.channelName! : found.category.channel,
        sameList ? host.page : 0, found.category.gameplay));
    return;
  }
  if (name.startsWith("filter:")) {
    const key = name.slice(7) as LobbyFilterKey;
    if (key in state.filters) {
      state.filters[key] = !state.filters[key];
      host.render?.();
    }
    return;
  }

  if (name === "cityRoam") { host.options.onCity?.(); return; }
  const choice = modeForButton(name);
  if (choice) {
    // Mode cards are speed-channel games; from an item list they start on the speed pair.
    const listed = isItemChannel(host.channelName)
      ? host.channelName === "itemTeamCombine" ? "speedTeamCombine" : "speedIndiCombine"
      : host.channelName;
    const channel = choice.gameplay === "roadblock" || choice.gameplay === "giant"
      ? "speedIndiCombine"
      : choice.gameplay !== "grip" || listed === "speedTeamCombine"
        ? (listed ?? "speedIndiCombine")
        : "speedIndiCombine";
    host.options.onMode(channel, 0, choice.gameplay);
    return;
  }
  if (name === "createRoom") { host.options.onCreate?.(); return; }
  if (name === "quickJoin") { host.options.onQuickJoin?.(); return; }

  const roomMatch = /^room(\d)$/.exec(name);
  if (roomMatch) {
    const room = host.rooms[Number(roomMatch[1])];
    if (room) host.options.onJoin?.(room);
    return;
  }

  const channel = isChannel(name) ? name : host.channelName;
  if (channel) {
    requestLobbyList(state, () => host.options.onMode(channel,
      name === "roomLeft" ? host.page - 1 :
        name === "roomRight" ? host.page + 1 : 0,
      host.gameplay));
  }
}
