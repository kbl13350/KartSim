import { decodeBinaryXml } from "../codecs/binary-xml";
import { parseResourceXml } from "./xml-utf16-parser";

interface Entry {
  sourceName: string;
  containerId?: string;
  canonicalPath?: string;
  virtualPath: string;
  bytes(): Promise<Uint8Array>;
}

function archivePath(file: Entry): string {
  return (file.canonicalPath ?? file.virtualPath).replaceAll("\\", "/").toLowerCase();
}

function key(file: Entry): string {
  const path = archivePath(file);
  const costume = path.lastIndexOf("/costume/");
  return path.slice(1 + (costume >= 0 ? costume : path.lastIndexOf("/")));
}

const parents = new WeakMap<Entry, Promise<string | undefined>>();
function parent(file: Entry): Promise<string | undefined> {
  let loading = parents.get(file);
  if (!loading) {
    loading = file.bytes().then((bytes) => {
      const node = key(file).endsWith(".bml") ? decodeBinaryXml(bytes) : parseResourceXml(bytes).root;
      const name = node.attributes.find((a) => a.name === "addModelFolder")?.value.trim();
      return node.name === "Character" && name && /^[a-z0-9_-]+$/i.test(name)
        ? "character_" + name.toLowerCase() + ".rho"
        : undefined;
    });
    parents.set(file, loading);
    loading.catch(() => parents.delete(file));
  }
  return loading;
}

/**
 * Character skins can name a parent archive for missing facial expressions
 * and motion clips. Keep the selected character's own model, costume and
 * textures, including overrides of those clips. Common motions come last.
 */
export async function characterArchive<T extends Entry>(
  files: readonly T[],
  source: T,
): Promise<Map<string, T>> {
  if (!source.containerId) throw new Error("人物资源缺少容器身份。");
  // Several characters share the seasonal archive. Match its canonical folder
  // before stripping the path to a costume key, never its container alone.
  const folder = archivePath(source).replace(/[^/]+$/, "") + "costume/set/";
  const own = files.filter((file) => file.containerId === source.containerId ||
    (file.sourceName === "season_costumes.rho" && archivePath(file).startsWith(folder)));
  const result = new Map(own.map((file) => [key(file), file]));
  const parameter = result.get("parameter.bml") ?? result.get("parameter.xml");
  if (!parameter) return result;
  const archive = await parent(parameter);
  if (!archive) return result;
  for (const file of files) {
    if (file.sourceName.toLowerCase() !== archive) continue;
    const name = key(file);
    if (/^f\d+(?:_\d+)?\.(?:1s|png)$/.test(name) && !result.has(name)) result.set(name, file);
  }
  return result;
}
