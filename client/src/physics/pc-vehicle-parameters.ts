import sourceJson from './data/pc-tw-launcher.json?raw';
import { KART_FIELDS, PART_LOCK_FIELDS, type KartField } from './fields';
import type { SpeedVersion, VehicleSpec, VehicleSpecResult } from './catalog';
import { taiwanVehicleVariant } from '../resources/taiwan-vehicle-variants';

export interface PcVehicleRecord {
  webId: number;
  nativeIds: number[];
  model: string;
  texture: string;
  values: number[];
}
export interface PcVehicleData {
  schemaVersion: number;
  provenance: { label: string; launcherSha256: string; scope: string };
  fields: KartField[];
  records: PcVehicleRecord[];
  speedProfiles: Record<string, { additions: Partial<Record<KartField, number>>;
    partOffsets: Record<string, number> }>;
  special: { infiniteGauge: number; infiniteBoosterTime: number };
  conflicts: Array<{ webId: number; nativeIds: number[]; reason: string }>;
}

// Symbols survive the existing tuning/pet object spreads but are not written
// into replay or server JSON. Only identified vehicles carry the PC profile.
const pcProfile = Symbol('localPcVehicle');
const finalizedSpeed = Symbol('localPcFinalizedSpeed');
type PcSpec = VehicleSpec & { [pcProfile]?: true; [finalizedSpeed]?: number };
let data: PcVehicleData | undefined;
let records: Map<number, PcVehicleRecord> | undefined;

export function pcVehicleData(): PcVehicleData {
  if (data) return data;
  const parsed = JSON.parse(sourceJson) as PcVehicleData;
  if (parsed.schemaVersion !== 1 || parsed.fields.length !== 70 ||
      new Set(parsed.fields).size !== 70 || parsed.fields.some(f => !KART_FIELDS.includes(f)))
    throw new Error('本地 PC 车辆参数字段不完整。');
  const indexed = new Map<number, PcVehicleRecord>();
  for (const record of parsed.records) {
    if (!Number.isInteger(record.webId) || record.webId <= 0 || indexed.has(record.webId) ||
        record.values.length !== parsed.fields.length || record.values.some(v => !Number.isFinite(v)))
      throw new Error(`本地 PC 车辆记录无效：${record.webId}。`);
    indexed.set(record.webId, record);
  }
  records = indexed;
  data = parsed;
  return data;
}

export function hasPcVehicleParameters(spec: object): boolean {
  return (spec as PcSpec)[pcProfile] === true;
}

/** Only explicitly selected TW variants receive the audited launcher table. */
export function restorePcVehicleParameters(result: VehicleSpecResult, itemId: number,
  speed: number, version: SpeedVersion): VehicleSpecResult {
  const variant = taiwanVehicleVariant(itemId);
  if (!variant) return result;
  const source = pcVehicleData();
  if (version !== '国服' || !source.speedProfiles[String(speed)]) return result;
  const record = records!.get(variant.cnItemId);
  if (!record) throw new Error(`台服版本车辆 ${itemId} 缺少已核实的 PC 参数。`);
  const spec: PcSpec = { ...result.spec, partsLocks: [...result.spec.partsLocks], [pcProfile]: true };
  for (let i = 0; i < source.fields.length; i++) {
    const key = source.fields[i]!;
    const lock = PART_LOCK_FIELDS.indexOf(key as typeof PART_LOCK_FIELDS[number]);
    if (lock >= 0) spec.partsLocks[lock] = record.values[i]!;
    else (spec as unknown as Record<string, number>)[key] = record.values[i]!;
  }
  // Direct mode-4 lookup has historically exposed the one-unit gauge. Keep
  // that API convention; finalization enforces the native rule for 4 and 6.
  if (speed === 4) spec.driftMaxGauge = source.special.infiniteGauge;
  spec.vehicleFunctionWallCollisionGaugeValue = spec.wallCollGaugeMaxVelLoss;
  return { spec, source: `${source.provenance.label}:${record.nativeIds.join(',')}` };
}

/** Native SpeedTypeData deltas, applied once after parts/upgrade modifiers. */
export function finalizePcVehicleSpeed(spec: VehicleSpec, version: SpeedVersion,
  speed: number): VehicleSpec | undefined {
  const marked = spec as PcSpec;
  if (!hasPcVehicleParameters(marked)) return undefined;
  const source = pcVehicleData();
  const profile = source.speedProfiles[String(speed)];
  if (version !== '国服' || !profile) throw new Error('本地 PC 参数不支持该速度版本。');
  if (marked[finalizedSpeed] !== undefined) {
    if (marked[finalizedSpeed] !== speed) throw new Error('已装配的 PC 车辆不能重复切换速度级别。');
    return spec;
  }
  const result: PcSpec = { ...spec, [finalizedSpeed]: speed };
  for (const [key, delta] of Object.entries(profile.additions)) {
    if (!delta) continue;
    const values = result as unknown as Record<string, number>;
    values[key] = Math.fround(values[key]! + delta);
  }
  if (speed === 4 || speed === 6) result.driftMaxGauge = source.special.infiniteGauge;
  if (speed === 6) {
    result.normalBoosterTime = source.special.infiniteBoosterTime;
    result.teamBoosterTime = source.special.infiniteBoosterTime;
  }
  return result;
}

/** PC PrStartTimeAttack adds flying-pet start forces to its transmitted base. */
export function pcFlyingPetStartForces<T extends { startForwardAccelItem: number;
  startForwardAccelSpeed: number }>(spec: T,
  pet: { startForwardAccelItem: number; startForwardAccelSpeed: number }): T | undefined {
  if (!hasPcVehicleParameters(spec)) return undefined;
  return { ...spec,
    startForwardAccelItem: Math.fround(spec.startForwardAccelItem + pet.startForwardAccelItem),
    startForwardAccelSpeed: Math.fround(spec.startForwardAccelSpeed + pet.startForwardAccelSpeed) };
}
