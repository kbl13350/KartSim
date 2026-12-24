import { btn, named, offset, STAGE, type Original } from "../season/original";
import { clipToStage } from "./bml-kit";
import { LOBBY_TABS } from "./lobby-list-layout";
import { mainMenuBackdrop } from "./main-menu-view";
import { blurredLobbyBackdrop, lobbyHomeBackdrop } from "./lobby-home-backdrop";

export const categories = {
  아이템카테고리: "道具赛",
  스피드카테고리: "竞速赛",
  기타카테고리: "其他",
  초보카테고리: "新手",
};
export type Category = keyof typeof categories;
const aliases: Record<string, string> = {
  itemNewItemIndiNewbie: "itemIndiCombine",
  speedIndiNewbie: "speedIndiCombine",
  itemNewItemTeamNewbie: "itemTeamCombine",
  speedTeamNewbie: "speedTeamCombine",
};
const special: Record<string, string> = {
  clubRace_speed: "俱乐部竞速赛",
  clubRace_item: "俱乐部道具赛",
  battle: "挑战赛",
  flagTeam: "夺旗赛",
  RotationMode: "轮换模式",
  speedTeamInfinit: "无限加速组队赛",
  speedIndiInfinit: "无限加速个人赛",
};
export function originalCategory(key: string) {
  const channel = aliases[key] ?? key;
  if(key === "flagTeam")return {channel,title:"组队夺旗赛", gameplay:"flagTeam" as const};
  const item = LOBBY_TABS.flatMap((t) => t.categories).find(
    (c) => c.channel === channel || (channel === "speedTeamInfinit" && c.id === "speedInfinit"),
  );
  return { channel, title: special[key] ?? item?.title ?? key, gameplay: item?.gameplay };
}
// The release leaves the separate 66px taskbar visible below both lobbies.
// Clip the actual hit surface as well as the artwork, at any display scale.
const lobbyStage = { ...STAGE, height: 834 };
export function showLobbyTaskbar(u: Original, enabled: boolean) {
  if (enabled) clipToStage(u.c.element, [lobbyStage]);
  else u.c.element.style.clipPath = "";
}
export function drawCategories(
  u: Original,
  category: Category,
  title: string,
  selected: string,
  choose: (k: string) => void,
  tab: (k: Category) => void,
  close: () => void,
  disabled = false,
) {
  const src = lobbyHomeBackdrop() ?? mainMenuBackdrop();
  const bg = src && blurredLobbyBackdrop(src);
  if (bg) u.ctx.drawImage(bg, 0, 0, lobbyStage.width, lobbyStage.height);
  const menu = named(u.root("main"), "multiplay_pop");
  u.draw(
    "main",
    {
      visible: (n, k) => {
        if (k === "multiplay_pop") return true;
        if (k === "subCatButtonCon") return false;
        if (n.name === "TabPage" && k in categories) return k === category;
      },
      label: (_n, k) => (k === "rightTitleName" ? title : undefined),
      button: (n, k) => {
        if (n.name !== "ImageButton" || !k) return;
        if (k in categories) {
          const id = k as Category;
          return btn(categories[id], () => tab(id), disabled, category === k);
        }
        return btn(originalCategory(k).title, () => choose(k), disabled, selected === k);
      },
    },
    STAGE,
    menu,
  );
  const window = u.c.layout(menu, STAGE);
  u.draw("close", { button: () => btn("关闭", close, disabled) }, offset(window, 0, 0, 536, 48));
  return u.c.layout(named(u.root("main"), "rightMenu"), STAGE);
}
