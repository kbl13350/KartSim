// A kart's garage build (改装) as one short code, and the game's own way of turning it into kart parameters.
//
//   e1080h1080w1180b1080   parts: 引擎 / 方向盘 / 车轮 / 加速器. X and V1 karts take the part's value from the
//                          garage list (810..1080, V1 engine and wheel 910..1180); 迅 karts take the level 1..30
//   x3                     迅 only: 超负荷类型 1..10
//   paaa5                  1–9 代 强化: 速度 / 弯道 / 漂移 / 加速器 points, one base-11 digit each (a = 10)
//   s153575                迅 强化: three (skill 1..9, points 0..5) pairs, sorted by skill
//   c132393                改装魔方: three (function 1..9, level 1..3) pairs, sorted by function
//
// Segments appear in this order and every one is optional; the empty code is the kart as it leaves the shop.
// rl/kart_build.py reads the same grammar. Nothing here computes a parameter itself: the code is expanded into the
// record the game keeps in its garage save and handed to the game's `tuneSpec` (library `e6`), which also refuses
// whatever the garage would refuse (a locked slot, a part of another generation, a cube on a kart without one).
import { e6 as tuneSpec, Jl as xunPartValue, T20 as classicParts } from "./src/generated/library.js";

export const PART_SLOTS = ["engine", "handle", "wheel", "booster"] as const;
export type PartSlot = typeof PART_SLOTS[number];
export type PartFamily = "legacy" | "x" | "v1" | "xun";
export interface KartBuild {
  parts: Partial<Record<PartSlot, number>>;
  exceed?: number;
  /** 1–9 代: 速度, 弯道, 漂移, 加速器, each 0..10. */
  points?: [number, number, number, number];
  /** 迅: [skill 1..9, points 0..5] for the three slots. */
  skills?: [number, number][];
  /** 改装魔方: function * 100 + level, the ids of the game's own table. */
  cube?: [number, number, number];
}

const CODE = /^(?:e(\d{1,4}))?(?:h(\d{1,4}))?(?:w(\d{1,4}))?(?:b(\d{1,4}))?(?:x(\d{1,2}))?(?:p([0-9a]{4})|s((?:[1-9][0-5]){3}))?(?:c((?:[1-9][1-3]){3}))?$/;
/** Points a strengthening level gives to spend (the game's `c20` and level * (level + 1) / 2). */
const CLASSIC_BUDGET = [0, 2, 5, 10, 20, 35], XUN_BUDGET = [0, 1, 3, 6, 10, 15];

const pairs = (text: string): [number, number][] =>
  Array.from({ length: text.length / 2 }, (_, index) => [Number(text[index * 2]), Number(text[index * 2 + 1])]);

export function decodeKartBuild(code: string): KartBuild {
  const match = CODE.exec(code);
  if (!match || !code) throw new Error(`改装码无法识别：${code}`);
  const [, engine, handle, wheel, booster, exceed, points, skills, cube] = match;
  const build: KartBuild = { parts: {} };
  for (const [slot, value] of [["engine", engine], ["handle", handle], ["wheel", wheel], ["booster", booster]] as const)
    if (value !== undefined) build.parts[slot] = Number(value);
  if (exceed !== undefined) build.exceed = Number(exceed);
  if (points) build.points = [...points].map(digit => parseInt(digit, 11)) as KartBuild["points"];
  if (skills) build.skills = pairs(skills);
  if (cube) build.cube = pairs(cube).map(([group, level]) => group * 100 + level) as KartBuild["cube"];
  return build;
}

/** Which parts a kart takes (the game's `x20`): 1–9 代 use inventory parts, which this code does not carry. */
export function partFamily(spec: { defaultExceedType: number }, engineGrade: number | undefined): PartFamily | undefined {
  if (engineGrade !== undefined && Number.isInteger(engineGrade) && engineGrade >= 0 && engineGrade <= 6) return "legacy";
  if (engineGrade === 9 || (engineGrade === undefined && spec.defaultExceedType > 0)) return "xun";
  return engineGrade === 7 ? "x" : engineGrade === 8 ? "v1" : undefined;
}

/** Which strengthening a kart has (the game's `a20`): X and V1 karts have none. */
export function progressionKind(engineGrade: number | undefined): "classic" | "xun" | undefined {
  if (engineGrade === undefined || !Number.isInteger(engineGrade)) return undefined;
  return engineGrade >= 0 && engineGrade <= 6 ? "classic" : engineGrade === 9 ? "xun" : undefined;
}

const level = (budget: readonly number[], used: number): number => {
  const found = budget.findIndex(points => points >= used);
  if (found < 0) throw new Error(`强化点数超出上限：用了 ${used} 点，最多 ${budget.at(-1)} 点`);
  return found;
};

/** The record the game's garage save would hold for this build on this kart. */
export function garageRecord(build: KartBuild, spec: { defaultExceedType: number }, engineGrade: number | undefined) {
  const record: Record<string, unknown> = {};
  const family = partFamily(spec, engineGrade);
  for (const slot of PART_SLOTS) {
    const value = build.parts[slot];
    if (value === undefined) continue;
    if (family === "x" || family === "v1") {
      const part = classicParts(family, slot).find((entry: { value: number }) => entry.value === value);
      if (!part) throw new Error(`${slot} 部件数值 ${value} 不在这代车的部件目录里`);
      record[slot] = part;
    } else if (family === "xun") {
      if (value < 1 || value > 30) throw new Error(`迅部件等级必须在 1..30 内：${slot} ${value}`);
      record[slot] = { family, slot, itemId: value, value: xunPartValue(value), grade: 1 };
    } else throw new Error("这辆车不能在这里换部件（1–9 代的旧部件还没有接入）");
  }
  if (build.exceed !== undefined) record.exceedType = build.exceed;
  const kind = progressionKind(engineGrade);
  if (build.points) {
    if (kind !== "classic") throw new Error("这辆车没有 1–9 代的强化");
    record.progression = { kind, level: level(CLASSIC_BUDGET, build.points.reduce((sum, value) => sum + value, 0)),
      points: build.points };
  }
  if (build.skills) {
    if (kind !== "xun") throw new Error("只有迅车型有迅强化");
    record.progression = { kind, level: level(XUN_BUDGET, build.skills.reduce((sum, [, value]) => sum + value, 0)),
      skills: build.skills.map(([id, points]) => ({ id, points })) };
  }
  if (build.cube) record.factory = { active: true, abilities: build.cube };
  return record;
}

/** The catalog spec of a kart with its build applied, exactly where the game applies it: before the speed tier. */
export function applyKartBuild<T extends { defaultExceedType: number }>(spec: T, engineGrade: number | undefined,
  code: string | undefined, speed: number, itemId = -1): T {
  if (!code) return spec;
  if (itemId === 0) throw new Error("练习车不能改装");
  return tuneSpec(spec, engineGrade, garageRecord(decodeKartBuild(code), spec, engineGrade), speed) as T;
}
