import { translateItemName } from "../i18n/item-names";
import { tr } from "../i18n/locale";
import data from "./rp.json";

export type RPMode = "rpSpeed" | "rpItem";
export const seasonRP = (mode: unknown): mode is RPMode => mode === "rpSpeed" || mode === "rpItem";
export function rpPool(mode: unknown) {
  return seasonRP(mode) ? data[mode] : undefined;
}
export function rpModeForChannel(channel: unknown): RPMode | undefined {
  if (channel === data.rpItem.channel) return "rpItem";
  if (channel === data.rpSpeed.channel) return "rpSpeed";
  return undefined;
}
export function rpModeLabel(mode: RPMode) {
  return tr(mode === "rpSpeed" ? "个人 RP 竞速" : "个人 RP 道具");
}
export type Draw = {
  kartId: number;
  flyingPetId: number;
  level?: number;
  lucky?: boolean;
  items?: Record<string, number>;
};
export type Draws = {
  ruleset: "web-rp-speed-v1" | "web-rp-v2";
  poolRevision: string;
  draws: Record<string, Draw>;
};
const object = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);
const id = (v: unknown, min: number): v is number =>
  typeof v === "number" && Number.isSafeInteger(v) && v >= min && v <= 65535;
function matches(draw: Record<string, unknown>, mode: RPMode) {
  const cfg = data[mode];
  const ids = draw.items;
  if (!object(ids) || ids["3"] !== draw.kartId || (ids["52"] ?? 0) !== draw.flyingPetId) return false;
  const set = cfg.sets.find((s) => s.lucky === draw.lucky && s.level === draw.level);
  return (
    !!set &&
    Object.keys(ids).length === set.slots.length &&
    set.slots.every((slot) =>
      cfg.pool.some(
        (e) => e.category === slot.category && e.id === ids[String(slot.category)] && e.grade === slot.grade,
      ),
    )
  );
}
export function validDraws(value: unknown, players: readonly string[], mode?: unknown): value is Draws {
  if (
    !object(value) ||
    !object(value.draws) ||
    !players.length ||
    new Set(players).size !== players.length ||
    Object.keys(value.draws).length !== players.length
  )
    return false;
  const rolls = value.draws;
  if (value.ruleset === "web-rp-speed-v1")
    return (
      (mode === undefined || mode === "rp") &&
      typeof value.poolRevision === "string" &&
      /^[a-f0-9]{64}$/.test(value.poolRevision) &&
      players.every((p) => {
        const d = rolls[p];
        return (
          object(d) &&
          id(d.kartId, 1) &&
          id(d.flyingPetId, 0) &&
          d.items === undefined &&
          d.level === undefined &&
          d.lucky === undefined
        );
      })
    );
  if (value.ruleset !== "web-rp-v2" || value.poolRevision !== data.version) return false;
  return (["rpSpeed", "rpItem"] as const).some(
    (k) =>
      (mode === undefined || mode === k) &&
      players.every((p) => {
        const d = rolls[p];
        return object(d) && matches(d, k);
      }),
  );
}
export function sameDraw(a: Draw, b: Draw) {
  return (
    a.kartId === b.kartId &&
    a.flyingPetId === b.flyingPetId &&
    a.lucky === b.lucky &&
    a.level === b.level &&
    Object.keys(a.items ?? {}).length === Object.keys(b.items ?? {}).length &&
    Object.entries(a.items ?? {}).every(([key, id]) => b.items?.[key] === id)
  );
}
export function rolledSlots(draw: Draw): Record<number, number> {
  const slots: Record<number, number> = { 3: draw.kartId, 52: draw.flyingPetId };
  if (draw.items) for (const key of [8, 9, 11, 21]) slots[key] = draw.items[key] ?? 0;
  return slots;
}
export function rpSummary(draw: Draw): string[] {
  const parts = Object.entries(draw.items ?? {}).flatMap(([key, id]) => {
    const item = data.rpItem.pool.find((e) => e.category === Number(key) && e.id === id);
    return item && ![3, 52].includes(+key) ? [translateItemName(item.title)] : [];
  });
  return parts;
}
