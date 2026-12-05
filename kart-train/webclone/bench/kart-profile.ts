import { readFileSync } from "node:fs";

export interface KartProfile {
  itemId: number; internalId: string; systemKey?: string; engineGrade: number;
  modelPath: string; parameterPath: string; body: Record<string, string>;
  visual: { autoChargeLowSpeed: number; driftGaugeReset: boolean; wheelPosition: number;
    transformTime: number; isTransformAutoCharge: boolean };
  box: { rawHalfWidth: number; rawHalfLength: number; scaleX: number; scaleY: number; rawHeight: number };
  clipMs: Record<number, number>;
}
let loaded: { version: number; profiles: Record<string, KartProfile>; errors: Record<string, string> } | undefined;

/** Missing or ambiguous model data is an error; another kart's configuration is never substituted. */
export function kartProfile(itemId: number): KartProfile {
  loaded ??= JSON.parse(readFileSync(new URL("./kart-profiles.json", import.meta.url), "utf8"));
  if (loaded!.version !== 1) throw new Error("车辆资源配置版本不正确，请重新打包训练环境");
  const profile = loaded!.profiles[itemId];
  if (!profile) throw new Error(`车型 ${itemId} 缺少可核对的车辆资源配置：${loaded!.errors[itemId] ?? "车型不在游戏身份目录中"}`);
  if (profile.itemId !== itemId || !Number.isInteger(profile.engineGrade)) throw new Error(`车型 ${itemId} 的身份配置无效`);
  return profile;
}
