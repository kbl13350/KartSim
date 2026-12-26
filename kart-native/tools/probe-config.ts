// @ts-nocheck
// What the web's resources say about the correction of collisions at low frame rates (vehicle.js f40, d40).
import { openLibrary } from "./head-track";
const library = await openLibrary(process.argv[2]);
const text = async list => { const bytes = await list[0].bytes(); const { x1 } = await import("@head/generated/library.js") as any; return { count: list.length, bytes, x1 }; };
const say = node => `${node.name}(${(node.attributes ?? node.attrs ?? []).map?.(a => `${a.name}=${a.value}`).join(" ") ?? JSON.stringify(node.attributes ?? node.attrs)})`;
for (const [kind, name] of [["exactCanonicalCandidates", "zeta_/cn/content/config.xml"], ["canonicalCandidates", "zeta_/cn/content/channel.xml"]]) {
  const list = library[kind](name); console.log(name, list.length); if (!list.length) continue;
  const bytes = Buffer.from(await list[0].bytes()); console.log(bytes.length, bytes.subarray(0, 60).toString("hex"));
  const { writeFileSync } = await import("node:fs"); writeFileSync(`${process.argv[3]}/${name.split("/").pop()}.bin`, bytes);
}
process.exit(0);
