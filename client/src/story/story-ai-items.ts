import { ItemIdx } from "../item/item-catalog";
import type { StoryAi } from "./story-ai";

// Both SnAiKartStage variants use the same ordered weights. The mission's
// item list always controls player cubes. isAiItemFree only frees the AI
// from that list. Magnet and Angel are not in the AI's draw.
const choices: readonly (readonly [number, number])[] = [
  [ItemIdx.cloud2, 10], [ItemIdx.ufo, 3], [ItemIdx.devil, 4], [ItemIdx.waterFly, 7],
  [ItemIdx.rocket, 13], [ItemIdx.banana, 8], [ItemIdx.waterBomb, 11], [ItemIdx.shield, 7],
  [ItemIdx.mine, 5], [ItemIdx.booster, 15],
];

type ItemRules = Pick<StoryAi, "items" | "level" | "freeItems">;

export function storyItemAssets(ai: StoryAi): number[] {
  return !ai.battle && ai.level > 0 && ai.freeItems !== false
    ? [...new Set([...ai.items, ...choices.map(([item]) => item)])] : ai.items;
}

function draw(weights: number[], random: () => number): number {
  const total = weights.reduce((sum, weight) => sum + weight, 0);
  if (!total) return -1;
  let roll = Math.floor(random() * total);
  return weights.findIndex(weight => (roll -= weight) < 0);
}

/** A single stage-wide roll. Slot 0 is the player, the rest are AI in grid order. */
export function storyItemTurn(ai: ItemRules, leads: readonly number[], random: () => number) {
  const count = leads.length - 1;
  const { level } = ai;
  if (count < 1 || level === 0 || Math.floor(random() * 100) > 20 * (level + 1)) return;
  const order = leads.map((_, i) => i).sort((a, b) => leads[b]! - leads[a]!);
  const playerRank = order.indexOf(0);
  const actor = 1 + draw(leads.slice(1).map((_, i) => {
    const gap = Math.abs(order.indexOf(i + 1) - playerRank);
    return gap === 1 ? 7 * level : 8 - gap;
  }), random);

  let rival = 0;
  if (Math.floor(random() * 100) >= 40 + 10 * level && count > 1) {
    rival = 1 + Math.floor(random() * count);
    if (rival === actor) rival = rival % count + 1;
  }
  const rank = order.indexOf(actor);
  const inFront = rank < order.indexOf(rival);
  const index = draw(choices.map(([item, weight]) => {
    if (ai.freeItems === false && !ai.items.includes(item)) return 0;
    switch (item) {
      case ItemIdx.rocket: case ItemIdx.waterBomb: case ItemIdx.waterFly:
        return inFront ? 0 : weight;
      case ItemIdx.banana: case ItemIdx.mine: case ItemIdx.cloud2:
        return inFront ? weight : 0;
      case ItemIdx.ufo:
        return !rival && !playerRank ? weight + 4 * (level + 1) : weight;
      default: return weight;
    }
  }), random);
  if (index < 0) return;
  const item = choices[index]![0];
  // The rocket is explicitly targeted. Fly and UFO have their own rank rules.
  if (item === ItemIdx.waterFly) rival = order[rank - 1]!;
  if (item === ItemIdx.ufo) {
    if (!rank) return;
    rival = order[0]!;
  }
  return { actor, rival, item };
}
