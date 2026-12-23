import { specialModes } from "./rotation-rules";
import type { Gameplay } from "./lobby-actions";

/** Gameplay modes that the local multiplayer client can create and load. */
const playableModes = new Set<Gameplay>([
  ...specialModes.map(m => m.gameplay),
  "ordinary", "grip", "shadow", "roadblock", "lte", "giant", "rp", "rpSpeed", "rpItem", "tierSpeed", "tierItem", "item", "brawl", "brave", "deathmatch",
]);

export function isPlayableGameplay(value: unknown): value is Gameplay {
  return typeof value === "string" && playableModes.has(value as Gameplay);
}
