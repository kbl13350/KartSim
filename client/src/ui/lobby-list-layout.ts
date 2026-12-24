import { listFilters, visibleRooms, type Privacy } from "./multiplay-list";
import { specialMode, specialModes, type SpecialGameplay } from "../multiplayer/rotation-rules";
import { tierFromChannel } from "../multiplayer/tier-rules";
import { tr } from "../i18n/locale";
/**
 * Categories, filters and view state of the multiplayer room list page: three
 * tabs across the top (竞速赛, 道具赛, ETC), a category column on the left and
 * a filtered room table on the right. The server lists rooms per gameplay;
 * categories and filter boxes narrow that page by room mode and speed.
 */

import { rpModeForChannel } from "../multiplayer/season-rp";
import { isItemChannel } from "../multiplayer/lobby-item-mode";

export type LobbyGameplay = SpecialGameplay | "ordinary" | "grip" | "shadow" | "roadblock" | "lte" | "giant" | "rp" | "rpSpeed" | "rpItem" | "tierSpeed" | "tierItem" |
  "item" | "brawl" | "brave" | "deathmatch" | "city";

/** Room summary fields the list shows; the server sends these per room. */
export interface LobbyListRoom {
  roomId?: string;
  channelName?: string;
  name?: string;
  mode?: string;
  speed?: number;
  gameplay?: string;
  locked?: boolean;
  gaming?: boolean;
  count: number;
  capacity: number;
  trackId?: string;
  randomTrackCode?: number;
}

export type LobbyFilterKey = "indi" | "team" | "indiInfinit" | "teamInfinit";

export interface LobbyCategory {
  id: string;
  title: string;
  subtitle: string;
  gameplay: LobbyGameplay;
  /** Channel listed and offered first when creating a room. */
  channel: string;
  /** Channels whose rooms this category shows. */
  channels: readonly string[];
  /** Fixed room filter; custom categories use the filter boxes instead. */
  filter?: readonly LobbyFilterKey[];
  /** Shows the 个人赛/团体赛/无限 filter boxes. */
  custom?: boolean;
}

export interface LobbyTab {
  id: "speed" | "item" | "etc";
  title: string;
  /** Mode tile whose art decorates the tab when its own picture is missing. */
  art: string;
  /** Tab picture file under /ui/multiplayer/. */
  picture: string;
  categories: readonly LobbyCategory[];
  /** Tabs the Web build does not run yet open this notice instead. */
  unavailable?: string;
  /** Needs the P3553 resource version. */
  p3553Only?: boolean;
}

const ORDINARY = ["speedIndiCombine", "speedTeamCombine", "speedIndiInfinit", "speedTeamInfinit"];
const PAIR = ["speedIndiCombine", "speedTeamCombine"];

export const LOBBY_TABS: readonly LobbyTab[] = [
  { id: "speed", title: "竞速赛", art: "ordinaryRace", picture: "tab-speed.webp", categories: [
    { id: "speedIndi", title: "竞速个人赛", subtitle: "个人", gameplay: "ordinary",
      channel: "speedIndiCombine", channels: ["speedIndiCombine"], filter: ["indi"] },
    { id: "speedTeam", title: "竞速组队赛", subtitle: "团体", gameplay: "ordinary",
      channel: "speedTeamCombine", channels: ["speedTeamCombine"], filter: ["team"] },
    { id: "speedCustom", title: "竞速自订", subtitle: "一般/无限", gameplay: "ordinary",
      channel: "speedIndiCombine", channels: ORDINARY, custom: true },
    { id: "speedInfinit", title: "无限加速赛", subtitle: "个人赛/团体赛", gameplay: "ordinary",
      channel: "speedIndiInfinit", channels: ["speedIndiInfinit", "speedTeamInfinit"],
      filter: ["indiInfinit", "teamInfinit"] },
    { id: "tierSpeed", title: "个人竞速等级赛", subtitle: "8 人匹配 · 赛季排名", gameplay: "tierSpeed",
      channel: "tierMatching_speedIndi", channels: ["tierMatching_speedIndi"] },
    { id: "rpSpeed", title: "个人 RP 竞速", subtitle: "随机赛车和飞宠 · 13 张图", gameplay: "rpSpeed",
      channel: "bokbulbokSpeedIndi", channels:["bokbulbokSpeedIndi"],filter:["indi"] },
  ] },
  // The original 아이템카테고리 page: cn_아개_통합_0 / cn_아팀_통합_0 (mq_window@cn).
  { id: "item", title: "道具赛", art: "rpRace", picture: "tab-item.webp", p3553Only: true,
    categories: [
      { id: "itemIndi", title: "个人道具赛", subtitle: "个人", gameplay: "item",
        channel: "itemIndiCombine", channels: ["itemIndiCombine"], filter: ["indi"] },
      { id: "itemTeam", title: "组队道具赛", subtitle: "团体", gameplay: "item",
        channel: "itemTeamCombine", channels: ["itemTeamCombine"], filter: ["team"] },
      { id: "tierItem", title: "个人道具等级赛", subtitle: "8 人匹配 · 赛季排名", gameplay: "tierItem",
        channel: "tierMatching_itemNewItemIndi", channels: ["tierMatching_itemNewItemIndi"] },
      { id: "rpItem", title: "个人 RP 道具", subtitle: "随机赛车和装备 · 10 张图", gameplay:"rpItem",
        channel:"bokbulbokItemNewItemIndi",channels:["bokbulbokItemNewItemIndi"],filter:["indi"] },
    ] },
  { id: "etc", title: "ETC", art: "giantRace", picture: "tab-etc.webp", p3553Only: true, categories: [
    { id: "grip", title: "抓地模式", subtitle: "个人/团体", gameplay: "grip",
      channel: "speedIndiCombine", channels: PAIR },
    { id: "shadow", title: "幽灵模式", subtitle: "标准/无限", gameplay: "shadow",
      channel: "speedIndiCombine", channels: ORDINARY },
    { id: "brave", title: "勇者组队竞速赛", subtitle: "四人以上 · 两队相向竞速", gameplay: "brave",
      channel: "speedTeamCombine", channels: ["speedTeamCombine"], filter: ["team"] },
    { id: "deathmatch", title: "死斗模式", subtitle: "8人 · 红蓝4对4撞落计分", gameplay: "deathmatch",
      channel: "speedTeamCombine", channels: ["speedTeamCombine"], filter: ["team"] },
    { id: "roadblock", title: "挡人模式", subtitle: "五人以上", gameplay: "roadblock",
      channel: "speedIndiCombine", channels: ["speedIndiCombine"] },
    { id: "giant", title: "巨人模式", subtitle: "个人", gameplay: "giant",
      channel: "speedIndiCombine", channels: ["speedIndiCombine"] },
    { id: "rp", title: "RP竞速", subtitle: "个人/团体", gameplay: "rp",
      channel: "speedIndiCombine", channels: PAIR },
    // 50人乱斗 (server-go/BRAWL.md): open seats race as AI.
    { id: "brawl", title: "50人乱斗", subtitle: "个人/AI补位", gameplay: "brawl",
      channel: "speedIndiCombine", channels: ["speedIndiCombine"] },
    // 卡丁城 (design/open-world/PLAN.md): opens the open-world city, not a room list.
    { id: "city", title: "卡丁城", subtitle: "开放世界 · 自由驾驶", gameplay: "city",
      channel: "speedIndiCombine", channels: ["speedIndiCombine"] },
  ] },
];

// Keep the nine original ETC entries in place. Rotation games and flag teams
// use the same category rows and room list on the next page.
export const EVENT_CATEGORIES: readonly LobbyCategory[] = specialModes.map(mode => ({
  id: mode.gameplay, title: mode.name, gameplay: mode.gameplay,
  channel: mode.channel, channels: [mode.channel],
  subtitle: mode.channel === "flagTeam" ? "团体" :
    tr("轮换模式") + " · " + mode.days.map(day => tr(["周日", "周一", "周二", "周三", "周四", "周五", "周六"][day]!)).join(" / "),
}));

export const SIDEBAR_LINKS = {
  speed: [{ id: "clubRace_speed", title: "俱乐部竞速赛", subtitle: "俱乐部" }],
  item: [{ id: "clubRace_item", title: "俱乐部道具赛", subtitle: "俱乐部" }],
  etc: [{ id: "battle", title: "挑战赛", subtitle: "个人 / 团体" }],
};

export function lobbySidebar(tab: LobbyTab, page: number) {
  if (tab.id === "etc" && page === 0) return tab.categories;
  return [...(tab.id === "etc" ? EVENT_CATEGORIES : tab.categories), ...SIDEBAR_LINKS[tab.id]];
}

/** The room list opens on 竞速自订, which shows every ordinary room. */
export const DEFAULT_LOBBY_CATEGORY = "speedCustom";

export const LOBBY_FILTERS: ReadonlyArray<{ key: LobbyFilterKey; label: string }> = [
  { key: "indi", label: "个人赛" },
  { key: "team", label: "团体赛" },
  { key: "indiInfinit", label: "无限个人" },
  { key: "teamInfinit", label: "无限团体" },
];

export interface LobbyListUiState {
  tab: LobbyTab["id"];
  category: string;
  categoryPage: number;
  privacy: Privacy;
  filters: Record<LobbyFilterKey, boolean>;
  /** The first list request was sent by the view. */
  requested: boolean;
  /** A list the view asked for has not arrived yet. */
  loading: boolean;
  loadingSince: number;
  /** Inside the synchronous part of a list request, which clears the old rows. */
  listing: boolean;
}

export function createLobbyListUiState(): LobbyListUiState {
  return { tab: "speed", category: DEFAULT_LOBBY_CATEGORY, categoryPage: 0, privacy: "", requested: false,
    loading: false, loadingSince: 0, listing: false,
    filters: { indi: true, team: true, indiInfinit: true, teamInfinit: true } };
}

/** Longest time rows read as loading; a failed request then shows the list as is. */
export const LOBBY_LOADING_MS = 6_000;

/**
 * Send a list request and mark rows loading until the next list arrives. The
 * request clears the old rows synchronously; that update is not the answer.
 */
export function requestLobbyList(state: LobbyListUiState, request: () => void,
  now = Date.now()): void {
  state.loading = true;
  state.loadingSince = now;
  state.listing = true;
  try { request(); } finally { state.listing = false; }
}

export function lobbyListLoading(state: LobbyListUiState, now = Date.now()): boolean {
  return state.loading && now - state.loadingSince < LOBBY_LOADING_MS;
}

export function lobbyCategory(id: string): { tab: LobbyTab; category: LobbyCategory } | undefined {
  const event = EVENT_CATEGORIES.find(entry => entry.id === id);
  if (event) return { tab: lobbyTab("etc")!, category: event };
  for (const tab of LOBBY_TABS) {
    const category = tab.categories.find(candidate => candidate.id === id);
    if (category) return { tab, category };
  }
  return undefined;
}

export function lobbyTab(id: string): LobbyTab | undefined {
  return LOBBY_TABS.find(tab => tab.id === id);
}

export function lobbyTabAvailable(tab: LobbyTab, version: string | undefined): boolean {
  return !tab.unavailable && tab.categories.length > 0 &&
    (!tab.p3553Only || version === undefined || version === "p3553");
}

/** The category a channel and gameplay open on: an exact channel match first. */
export function categoryForChannel(channel: string | undefined,
  gameplay: string = "ordinary"): LobbyCategory | undefined {
  // An item channel carries only item gameplay.
  const rp = rpModeForChannel(channel) ?? tierFromChannel(channel);
  if (rp) gameplay=rp;
  else if (isItemChannel(channel)) gameplay = "item";
  const event = EVENT_CATEGORIES.find(entry => entry.gameplay === gameplay);
  if (event) return event;
  const all = LOBBY_TABS.flatMap(tab => tab.categories)
    .filter(category => category.gameplay === gameplay);
  if (gameplay === "ordinary" && !channel) return lobbyCategory(DEFAULT_LOBBY_CATEGORY)?.category;
  // Exact single-channel categories first, then the narrower shared ones;
  // 竞速自订 lists every channel and only catches what is left.
  return all.find(category => !category.custom && channel !== undefined &&
    category.channels.length === 1 && category.channels[0] === channel) ??
    all.find(category => !category.custom && channel !== undefined &&
      category.channels.includes(channel)) ??
    all.find(category => channel !== undefined && category.channels.includes(channel)) ??
    all[0];
}

/**
 * Keep the chosen category while the listed channel and gameplay still belong
 * to it; otherwise follow the list to the category it was opened for.
 */
export function reconcileLobbyCategory(state: LobbyListUiState,
  channel: string | undefined, gameplay: string): void {
  if (!channel) return;
  const current = lobbyCategory(state.category);
  if (current && current.category.gameplay === gameplay &&
      current.category.channels.includes(channel)) {
    state.tab = current.tab.id;
    return;
  }
  const next = categoryForChannel(channel, gameplay);
  const found = next && lobbyCategory(next.id);
  if (!found) return;
  selectLobbyCategory(state, found.category.id);
}

export function selectLobbyCategory(state: LobbyListUiState, id: string): void {
  const found = lobbyCategory(id);
  if (!found) return;
  state.category = id;
  state.tab = found.tab.id;
  state.categoryPage = EVENT_CATEGORIES.includes(found.category) ? 1 : 0;
}

export function roomFilterKey(room: LobbyListRoom): LobbyFilterKey {
  const team = room.mode === "team";
  if (room.speed === 4) return team ? "teamInfinit" : "indiInfinit";
  return team ? "team" : "indi";
}

/** Only single-channel categories narrow the server result before paging. */
export function lobbyListFilters(state: LobbyListUiState, channel: string, gameplay: string) {
  const selected = lobbyCategory(state.category)?.category;
  const category = selected?.gameplay === gameplay && selected.channels.includes(channel)
    ? selected : categoryForChannel(channel, gameplay);
  return listFilters(category?.channels.length === 1 ? channel : "", gameplay, state.privacy);
}

/** Indexes into `rooms` of the rows the current category and filters show. */
export function visibleLobbyRooms(state: LobbyListUiState,
  rooms: readonly LobbyListRoom[]): number[] {
  const category = lobbyCategory(state.category)?.category;
  const allowed = category?.custom
    ? new Set(LOBBY_FILTERS.filter(filter => state.filters[filter.key]).map(filter => filter.key))
    : category?.filter ? new Set(category.filter) : undefined;
  const channel = category?.channels.length === 1 ? category.channel : "";
  return visibleRooms(rooms, channel, category?.gameplay ?? "ordinary", state.privacy)
    .filter(index => !allowed || allowed.has(roomFilterKey(rooms[index]!)));
}

const GAMEPLAY_NAMES: Record<string, string> = {
  grip: "抓地", shadow: "幽灵", roadblock: "挡人", giant: "巨人", rp: "RP", tierSpeed: "个人竞速等级赛", tierItem: "个人道具等级赛", rpSpeed: "RP竞速", rpItem: "RP道具", lte: "LTE",
  item: "道具", brawl: "乱斗", brave: "勇者", deathmatch: "死斗",
};

/** 模式 column: 个人赛, 团体赛, 无限个人, 无限团体, or the special mode name. */
export function lobbyRoomModeLabel(room: LobbyListRoom): string {
  const original=specialMode(room.gameplay);
  if(original)return original.name;
  const team = room.mode === "team";
  const infinit = room.speed === 4;
  const special = room.gameplay && room.gameplay !== "ordinary"
    ? GAMEPLAY_NAMES[room.gameplay] : undefined;
  if (special) return tr(infinit ? "{team}{mode}无限" : "{team}{mode}",
    { team: tr(team ? "组队" : "个人"), mode: tr(special) });
  if (infinit) return tr(team ? "无限团体" : "无限个人");
  return tr(team ? "团体赛" : "个人赛");
}

export function lobbyRoomJoinable(room: LobbyListRoom): boolean {
  return room.count < room.capacity;
}

/** 快速开始 picks the first open, public, not-full room the page shows. */
export function quickStartRoom(rooms: readonly LobbyListRoom[],
  visible: readonly number[]): number | undefined {
  return visible.find(index => {
    const room = rooms[index]!;
    return !room.locked && !room.gaming && lobbyRoomJoinable(room);
  });
}

/** Theme name before the first space of a "城镇 高速公路" style track title. */
export function trackThemeName(title: string | undefined): string | undefined {
  const theme = title?.trim().split(/\s+/)[0];
  return theme && theme !== title?.trim() ? theme : undefined;
}

/** 1600x900 stage; the bottom 7.333% belongs to the shared taskbar. */
export const LOBBY_LAYOUT = {
  width: 1600,
  height: 900,
  visibleHeight: 834,
  tabs: { x: 40, y: 54, width: 1520, height: 78 },
  categories: { x: 0, y: 168, width: 380, itemHeight: 66, gap: 6 },
  title: { x: 422, y: 150, width: 1138, height: 48 },
  header: { x: 422, y: 204, width: 1122, height: 32 },
  rows: { x: 422, y: 242, width: 1122, height: 44, gap: 5, count: 10 },
  scrollbar: { x: 1550, y: 242, width: 7 },
  columns: { mode: 140, title: 460, track: 370 },
  create: { x: 422, y: 748, width: 96, height: 78 },
  quickStart: { x: 1250, y: 748, width: 310, height: 78 },
} as const;

export function lobbyRowRect(index: number): { x: number; y: number; width: number; height: number } {
  const rows = LOBBY_LAYOUT.rows;
  return { x: rows.x, y: rows.y + index * (rows.height + rows.gap),
    width: rows.width, height: rows.height };
}

export function lobbyRowsHeight(): number {
  const rows = LOBBY_LAYOUT.rows;
  return rows.count * rows.height + (rows.count - 1) * rows.gap;
}
