import imported from './taiwan-vehicle-variants.json';
import type { GarageItemDefinition } from './timeattack-items';

export interface TaiwanVehicleVariant {
  itemId: number;
  cnItemId: number;
  title: string;
  internalId: string;
  textureKey: string;
  differingFields: string[];
  sourceItemAttributes: Record<string, string>;
}

export const taiwanVehicleVariants = imported.variants as unknown as TaiwanVehicleVariant[];
const byId = new Map(taiwanVehicleVariants.map(row => [row.itemId, row]));

export function taiwanVehicleVariant(itemId: number): TaiwanVehicleVariant | undefined {
  return byId.get(itemId);
}

/** Independent equipment identities reuse the matched CN model and paint. */
export function appendTaiwanVehicleVariants(definitions: GarageItemDefinition[]): GarageItemDefinition[] {
  const karts = new Map(definitions.filter(row => row.kind === 'kart').map(row => [row.itemId, row]));
  const additions = taiwanVehicleVariants.flatMap(row => {
    const original = karts.get(row.cnItemId);
    if (!original) return [];
    if (karts.has(row.itemId)) throw new Error(`台服版本车辆 ID ${row.itemId} 冲突。`);
    if (original.internalId.toLowerCase() !== row.internalId.toLowerCase() ||
        (original.textureKey ?? '1').toLowerCase() !== row.textureKey.toLowerCase())
      throw new Error(`台服版本车辆 ${row.itemId} 的国服模型或涂装已改变。`);
    return [{ ...original, itemId: row.itemId, title: row.title, identityClass: 'taiwan-variant' }];
  });
  return additions.length ? [...definitions, ...additions] : definitions;
}
