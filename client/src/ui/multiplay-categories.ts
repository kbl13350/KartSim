import { STAGE, type Original } from "../season/original";
import { clipToStage } from "./bml-kit";
import { LOBBY_LAYOUT, LOBBY_TABS } from "./lobby-list-layout";
import { lobbyChannelName } from "./multiplay-list";

const special: Record<string, string> = {
  clubRace_speed: "俱乐部竞速赛",
  clubRace_item: "俱乐部道具赛",
  battle: "挑战赛",
  RotationMode: "轮换模式",
  speedTeamInfinit: "无限加速组队赛",
  speedIndiInfinit: "无限加速个人赛",
};
export function originalCategory(key: string) {
  const channel = lobbyChannelName(key);
  if (key === "flagTeam") return { channel, title: "组队夺旗赛", gameplay: "flagTeam" as const };
  const item = LOBBY_TABS.flatMap((t) => t.categories).find(
    (c) => c.channel === channel || (channel === "speedTeamInfinit" && c.id === "speedInfinit"),
  );
  return { channel, title: special[key] ?? item?.title ?? key, gameplay: item?.gameplay };
}
// The release leaves the separate 66px taskbar visible below both lobbies.
// Clip the actual hit surface as well as the artwork, at any display scale.
const lobbyStage = { ...STAGE, height: LOBBY_LAYOUT.visibleHeight };
export function showLobbyTaskbar(u: Original, enabled: boolean) {
  if (enabled) clipToStage(u.c.element, [lobbyStage]);
  else u.c.element.style.clipPath = "";
}
