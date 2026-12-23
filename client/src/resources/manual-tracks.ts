import { trackDisplayTitle } from "./track-names";
import type { TrackMetadata } from "./track-catalog";
import { add, scale, type RouteFrame } from "../world/route";

// Manually selectable courses verified against their own model, card, start
// and finish gates. Keep the release tables intact for random races. A story
// step can still override the lap count when reusing a course.
const laps = new Map<string, number>();
function register(count: number, ids: string[]): void {
  for (const id of ids) laps.set(id, count);
}
register(1, [
  "abyss_S01", "beach_R05", "beach_S01", "camelot_S01", "camelot_S02",
  "camelot_S03", "camelot_S04", "camelot_S05", "camelot_S06", "camelot_S07",
  "china_D01", "china_I04_sn10", "china_I05_sn12", "china_R01_sn09", "china_R01_sn10",
  "china_R02_sn11", "china_S01", "china_S02", "desert_I02_sn06", "desert_R01_sn17",
  "desert_R02_sn15", "desert_S01", "factory_C03", "fengshen_S03", "fengshen_S05",
  "fengshen_S06", "forest_F01", "gold_I04_sn01", "gold_I04_sn02", "gold_I04_sn03",
  "gold_S01", "ice_C001", "ice_S01", "ice_S02", "jurassic_R02",
  "mabi_S02", "maple_S02", "maple_S03", "mechanic_K01", "mechanic_K02",
  "mechanic_K03", "mine_S02", "mine_S03", "mine_S04", "moonhill_I01_sn08",
  "moonhill_I03_sn07", "moonhill_R01_sn16", "moonhill_R06", "nemo_C02", "nemo_S02",
  "nemo_S03", "nymph_I01_sn13", "nymph_I02_sn14", "olympos_S01", "olympos_S04",
  "panda_S01", "pirate_I04_sn04", "pirate_R02_sn05", "tomb_F01", "tomb_S02",
  "tomb_S03", "transFormer_R02", "village_C005", "village_C106", "village_C107",
  "village_C108", "village_C110", "village_C114", "village_C115_jp", "village_C115",
  "village_C116", "village_L01_02", "village_L01_04", "village_L02_01", "village_L02_03",
  "village_L02_09", "village_L03_01", "village_L03_02", "village_L03_03_short", "village_L03_03",
  "village_L03_04", "village_L03_05", "village_L03_06", "village_L03_07", "village_L04_01",
  "village_L04_02", "village_L04_03", "village_L04_05", "village_L04_06", "village_L04_07",
  "village_S01", "wkc_L01", "world_C02",
]);
register(2, [
  "china_C01", "fengshen_S04", "fengshen_S07", "forest_S01", "forest_S02",
  "forest_S03", "ice_S03", "jurassic_S01", "mabi_S01", "maple_S01",
  "mine_S01", "olympos_S02", "olympos_S03", "panda_S02", "pirate_S01",
  "steam_S01", "tomb_S01", "tomb_S04", "transFormer_I01",
]);
register(3, [
  "castle_S01", "castle_S02", "gold_S02", "gold_S03", "mine_C04",
  "tomb_I02", "transFormer_R01", "village_C01", "village_I06",
]);

export const MANUAL_TRACKS = [...laps.keys()];

// Each exact model has static or moving item boxes. This saves a download
// and full decode of hundreds of models when opening the track picker.
export const MANUAL_ITEM_TRACKS = new Set([
  "desert_I09", "village_I02", "village_I12", "village_I13", "village_R10", "village_R02",
  "tomb_I05", "factory_I08", "pirate_I05", "china_I08", "china_R12", "china_R05", "nymph_I03",
  "nymph_R01", "beach_I02", "world_I04", "forest_I02_rvs", "forest_I03_rvs", "desert_I01_rvs",
  "desert_I02_rvs", "desert_I03_rvs", "desert_I04_rvs", "village_I02_rvs", "village_I03_rvs",
  "village_I13_rvs", "ice_I03_rvs", "mine_I01_rvs", "mine_I02_rvs", "factory_I01_rvs",
  "factory_I02_rvs", "factory_I03_rvs", "pirate_I02_rvs", "fairy_I03_rvs",
  "castle_S01", "castle_S02", "china_S01", "factory_C03", "fengshen_S03", "fengshen_S06",
  "forest_F01", "forest_S01", "forest_S03", "gold_S02", "gold_S03", "mine_S01", "mine_S03",
  "olympos_S02", "panda_S01", "tomb_F01", "tomb_I02", "tomb_S01", "tomb_S02", "transFormer_I01",
  "village_C110", "village_C116", "village_I06", "village_L01_02", "village_L04_02", "village_L04_05",
]);

export function practiceCourse(id: string): boolean {
  return laps.has(id) && /^(?:village_(?:L|C\d{3})|ice_C001|wkc_L01)/.test(id);
}

/** The full eight-slot grid must fit on the road before the first timing gate. */
export function manualGridStart(id: string, start: RouteFrame): RouteFrame {
  if (id === "forest_F01") {
    // Clear the flag stand above the original point, 8.38 m before the gate.
    // Center the asymmetric row of slots (-8 m through +6 m) on the gate.
    const { forward } = start;
    const right = { x: forward.z, y: 0, z: -forward.x };
    return { ...start, position: add(add(start.position, scale(forward, 8.25)), right) };
  }
  if (id === "ice_S01") {
    // At the original point slot 7 is over the lower road. Back up to the wide approach.
    return { ...start, position: add(start.position, scale(start.forward, -8)) };
  }
  return start;
}

export function manualTrackMetadata(id: string, original?: TrackMetadata): TrackMetadata | undefined {
  const count = laps.get(id);
  if (!count) return original;
  return {
    ...original, id, speedPool: false, blocked: false, choosable: true,
    gameType: original?.gameType === "item" || MANUAL_ITEM_TRACKS.has(id) ? "item" : "speed",
    theme: original?.theme ?? id.split("_")[0],
    cnTitle: trackDisplayTitle(id, original?.cnTitle, "zh-CN"),
    laps: original?.laps ?? count, difficulty: original?.difficulty ?? (practiceCourse(id) ? 1 : 2),
  };
}
