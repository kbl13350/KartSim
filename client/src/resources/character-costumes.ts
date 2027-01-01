import { decodeBinaryXml, type BinaryXmlNode } from "../codecs/binary-xml";

export interface CostumeLibrary {
  files: readonly { sourceName: string; name: string; bytes(): Promise<Uint8Array> }[];
}

type Tables = [BinaryXmlNode, BinaryXmlNode];
export type UniformRiders = Map<string, Set<string>>;
const tables = new WeakMap<CostumeLibrary, Promise<Tables>>();
const riders = new WeakMap<CostumeLibrary, Promise<UniformRiders>>();

/** Both the game and the Unity exporter use the same two character descriptors. */
export function costumeTables(library: CostumeLibrary): Promise<Tables> {
  let pending = tables.get(library);
  if (!pending) {
    const read = async (name: string): Promise<BinaryXmlNode> => {
      const sources = library.files.filter(file => file.name === name &&
        (file.sourceName === "character_.rho" ||
          name === "costumeSet.bml" && file.sourceName === "season_costumes.rho"));
      if (sources.length !== 1) throw new Error(`${name} 资源数量无效：${sources.length}。`);
      const root = decodeBinaryXml(await sources[0]!.bytes());
      if (root.name !== "costume") throw new Error(`${name} 根节点不是 costume。`);
      return root;
    };
    pending = Promise.all([read("costume.bml"), read("costumeSet.bml")]);
    tables.set(library, pending);
    pending.catch(() => tables.delete(library));
  }
  return pending;
}

/** Internal names are case-sensitive, as in the costume model resolver. */
export function uniformRiders(library: CostumeLibrary): Promise<UniformRiders> {
  let pending = riders.get(library);
  if (!pending) {
    pending = costumeTables(library).then(descriptors => {
      const result: UniformRiders = new Map();
      for (const table of descriptors) for (const character of table.children) {
        for (const uniform of character.children) {
          let names = result.get(uniform.name);
          if (!names) result.set(uniform.name, names = new Set());
          names.add(character.name);
        }
      }
      return result;
    });
    riders.set(library, pending);
    pending.catch(() => riders.delete(library));
  }
  return pending;
}

interface Wardrobe extends CostumeLibrary {
  itemTableGarageDefinitions(): Promise<{ kind: string; itemId: number; internalId: string }[]>;
}

/**
 * Select the equipped uniform without changing the catalog entry or the saved
 * rider. A different character can have an entirely different skeleton.
 * A missing outfit or an incomplete set of motion/face assets must not keep
 * the underlying character out of a room or race.
 */
export async function dressCharacter<Item, Result>(
  library: unknown, character: Item, uniformId: number | undefined,
  load: (item: Item) => Promise<Result>,
): Promise<{ rider: Result; unavailable: boolean }> {
  if (!uniformId) return { rider: await load(character), unavailable: false };
  const wardrobe = library as Wardrobe;
  try {
    const clothing = (await wardrobe.itemTableGarageDefinitions()).find(row =>
      row.kind === "uniform" && row.itemId === uniformId);
    if (clothing && (await uniformRiders(wardrobe)).get(clothing.internalId)
      ?.has((character as { internalId: string }).internalId)) {
      const rider = await load({ ...character, uniform: clothing.internalId });
      return { rider, unavailable: false };
    }
  } catch (error) {
    console.warn(`服装 ${uniformId} 加载失败，保留角色原装`, error);
  }
  return { rider: await load(character), unavailable: true };
}

/**
 * Some complete outfits omit a few expressions used by the room gestures.
 * Use the outfit's own neutral face for those indices. Leave the normal
 * decoder in charge of split pairs, unsupported codecs and invalid files.
 */
export function fallbackFaceSources<Costume, Key, Source>(
  files: string[], costume: Costume, names: unknown,
  resolve: (files: string[], costume: Costume, names: unknown) => Map<Key, Source>,
): Map<Key, Source> {
  try { return resolve(files, costume, names); }
  catch (error) {
    const { faceFolder, kind } = costume as { faceFolder?: string; kind?: string };
    if (!kind?.startsWith("costume-") || !Array.isArray(names) || !names.every(Number.isInteger))
      throw error;
    const prefix = faceFolder ? faceFolder.toLowerCase() + "/" : "";
    const available = new Set(files.map(path => path.replaceAll("\\", "/").toLowerCase()));
    const absent = names.filter(id => {
      if (id === 0) return false;
      const stem = prefix + "f" + String(id).padStart(2, "0");
      return !["", "_0", "_1"].some(part =>
        [".png", ".tga", ".kng"].some(type => available.has(stem + part + type)));
    });
    if (!absent.length) throw error;
    const supported = names.filter(id => !absent.includes(id));
    const sources = resolve(files, costume, [0, ...supported]);
    const neutral = sources.get(0 as Key);
    if (!neutral) throw error;
    for (const id of absent) sources.set(id, neutral);
    return sources;
  }
}
