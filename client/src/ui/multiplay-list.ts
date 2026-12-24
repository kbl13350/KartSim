import type { LobbyListRoom } from "./lobby-list-layout";

const aliases: Record<string, string> = {
  itemNewItemIndiNewbie: "itemIndiCombine",
  speedIndiNewbie: "speedIndiCombine",
  itemNewItemTeamNewbie: "itemTeamCombine",
  speedTeamNewbie: "speedTeamCombine",
};

export function lobbyChannelName(key: string): string {
  return Object.hasOwn(aliases, key) ? aliases[key]! : key;
}

export type Privacy = "open" | "locked" | "";
const channels = new Set<string>(["ordinary", "item", "rpSpeed", "rpItem", "flagTeam"]);

export function listFilters(channel: string, gameplay: string, privacy: Privacy): Record<string, string> {
  return { ...(channel && channels.has(gameplay) ? { channelName: channel } : {}), ...(privacy ? { privacy } : {}) };
}
export function visibleRooms(rooms: readonly LobbyListRoom[], channel: string, gameplay: string, privacy: Privacy) {
  const q = listFilters(channel, gameplay, privacy);
  // Keep the visible rows and F5 in sync, including with older game nodes.
  return rooms.flatMap((r, i) => {
    if (r.gameplay && r.gameplay !== gameplay) return [];
    if (q.channelName && r.channelName && q.channelName !== r.channelName) return [];
    return privacy && !!r.locked !== (privacy === "locked") ? [] : [i];
  });
}
