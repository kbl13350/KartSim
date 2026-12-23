import type { ChannelName, Gameplay } from "../multiplayer/room-validation";
import type { Task } from "./api";
import type { GarageDestination } from "../timeattack/ready-garage";

type Destination =
  | { page: "multiplayer"; channel: ChannelName; gameplay: Gameplay }
  | { page: "garage"; tab: GarageDestination }
  | { page: "story"; chapter?: number }
  | { page: "license"; level?: number }
  | { page: "battle" | "house" | "friends" | "club" | "competitive" | "ranked" | "practice" };

// The return event uses its own gameType IDs. In particular 7 and 8
// denote infinite boost here, not the two flag modes in a race packet.
export function wishDestination(
  q: Pick<Task, "kind" | "game" | "target" | "shortcut">,
): Destination | undefined {
  switch (q.shortcut) {
    case 2:
      if (q.game === 16) return { page: "competitive" };
      if (q.game === 15) return { page: "ranked" };
      if (q.game === 17) return { page: "practice" };
      break;
    case 3:
      return { page: "story", chapter: q.kind === 16 ? q.target : undefined };
    case 4:
      return { page: "license", level: q.target };
    case 5:
      return { page: q.kind === 18 ? "house" : "friends" };
    case 6:
      return { page: "garage", tab: "parts" };
    case 7:
      return { page: "garage", tab: "level" };
    case 8:
      return { page: "garage", tab: q.kind === 27 ? "disassembleParts" : "disassemble" };
    case 9:
      return { page: "club" };
    case 10:
      return {
        page: "multiplayer",
        channel: q.game === 4 ? "itemTeamCombine" : "itemIndiCombine",
        gameplay: "item",
      };
    case 11: {
      const channel =
        q.game === 7
          ? "speedIndiInfinit"
          : q.game === 8
            ? "speedTeamInfinit"
            : q.game === 3
              ? "speedTeamCombine"
              : "speedIndiCombine";
      return { page: "multiplayer", channel, gameplay: "ordinary" };
    }
    case 12:
      if (q.game === 13) return { page: "battle" };
      if (q.game === 14) return { page: "multiplayer", channel: "flagTeam", gameplay: "flagTeam" };
      break;
  }
}
