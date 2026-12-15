// Export the same identities, localized BodyParam, model bounds and animation clips as the game.
// train.prepare bundles this next to the client; no browser, WebGL or per-kart overrides are used.
import { closeSync, openSync, readFileSync, readSync, writeFileSync } from "node:fs";
import { inflateSync } from "node:zlib";
import { fileURLToPath } from "node:url";
import path from "node:path";

(globalThis as any).document ??= { createElement: () => ({ relList: { supports: () => true } }) };
const { Sw, el, v90, xa } = await import("./src/generated/library.js") as any;
const { t3, J5, yw, L6 } = await import("./src/generated/formats.js") as any;
const { cv } = await import("./src/generated/vehicle.js") as any;
const { ModelBinaryCursor } = await import("./src/resources/model-binary-cursor");
const { ModelObjectReader } = await import("./src/resources/model-object-reader");
const { createModelRecordDecoders } = await import("./src/resources/model-record-decoders");
const { bundledVehicleSpecCatalog } = await import("./src/physics/bundled");

const mirror = fileURLToPath(new URL("../../site/", import.meta.url));
const index = JSON.parse(inflateSync(readFileSync(path.join(mirror, "__p3553/archive-index"))).toString("utf8"),
  (_key, value) => value?.$u8 ? Uint8Array.from(Buffer.from(value.$u8, "base64")) : value);
const manifest = JSON.parse(readFileSync(path.join(mirror, "__p3553/resources"), "utf8"));
function source(name: string, size: number) {
  const read = (start: number, end: number) => {
    const bytes = new Uint8Array(end - start), fd = openSync(path.join(mirror, "p3553", name), "r");
    try {
      for (let cursor = 0; cursor < bytes.length;) {
        const count = readSync(fd, bytes, cursor, bytes.length - cursor, start + cursor);
        if (!count) throw new Error(`${name}: incomplete read`);
        cursor += count;
      }
    } finally { closeSync(fd); }
    return bytes.buffer;
  };
  return { name, size, arrayBuffer: async () => read(0, size),
    slice: (start = 0, end = size) => ({ arrayBuffer: async () => read(start, end) }) };
}
const library = await Sw.load(manifest.files.map((file: any) => source(file.name, file.size)), undefined, index);
if (library.errors.length) throw new Error(library.errors.join("\n"));
const definitions = (await library.itemTableGarageDefinitions()).filter((item: any) =>
  item.kind === "kart" && (item.itemId > 0 || item.systemKey === "practiceKart"));
const catalog = bundledVehicleSpecCatalog();
const profiles: Record<string, any> = {}, errors: Record<string, string> = {};
const identities = new Set<string>();
const clipCache = new Map<string, number>();
const modelBounds = new Map<string, any>();
async function clipLength(asset: any): Promise<number> {
  const cached = clipCache.get(asset.virtualPath);
  if (cached !== undefined) return cached;
  const cursor = new ModelBinaryCursor(await asset.bytes());
  const sequence: any = new ModelObjectReader(createModelRecordDecoders(L6)).readObject(cursor).value;
  if (sequence.className !== "KartSequence" || cursor.remaining) throw new Error(`${asset.virtualPath}: invalid KartSequence`);
  let maximum = 0;
  for (const channel of sequence.channels) {
    const prs = channel.prs.value;
    for (const [key, offset] of [["position", 0], ["rotation", 2], ["scale", 4]] as const)
      if (prs[key]) maximum = Math.max(maximum, prs.firstLastCache[offset + 1]);
    const visibility = channel.visibility.value.visibility.value;
    if (visibility.kind === "fixed" && visibility.records.length > 1) {
      const last = visibility.records.at(-1);
      maximum = Math.max(maximum, new DataView(last.buffer, last.byteOffset, last.byteLength).getUint32(0, true));
    }
  }
  clipCache.set(asset.virtualPath, maximum);
  return maximum;
}
for (const item of definitions) {
  const id = String(item.itemId);
  try {
    if (identities.has(id)) { delete profiles[id]; throw new Error(`ambiguous kart identity ${id}`); }
    identities.add(id);
    const modelPath = `kart_/${item.internalId}/model.1s`;
    const resources = await t3(library, modelPath, item.systemKey);
    const spec = catalog.createVehicleParameters(item, 7, resources.parameter.value);
    const model = resources.find(["model.1s"]);
    if (!model) throw new Error(`${modelPath}: model missing`);
    let bounds = modelBounds.get(model.virtualPath);
    if (!bounds) { bounds = J5(xa(await model.bytes())).rootBounds; modelBounds.set(model.virtualPath, bounds); }
    const visual = cv(resources.parameter.value);
    const clipMs: Record<string, number> = {};
    const animations = yw(resources, library);
    for (let state = 0; state < animations.length; state++)
      if (animations[state]) clipMs[state] = await clipLength(animations[state]);
    profiles[id] = { itemId: item.itemId, internalId: item.internalId, systemKey: item.systemKey,
      engineGrade: item.engineGrade, modelPath, parameterPath: resources.parameter.entry.virtualPath,
      body: Object.fromEntries(resources.parameter.value.body.attributes.map((attr: any) => [attr.name, attr.value])),
      visual: { autoChargeLowSpeed: visual.autoChargeLowSpeed, driftGaugeReset: visual.driftGaugeReset,
        wheelPosition: visual.wheelPosition, transformTime: visual.transformTime, isTransformAutoCharge: visual.isTransformAutoCharge },
      box: v90(el(bounds, spec.spec.footprintExtent0, spec.spec.footprintExtent1), { scaleX: 1, scaleY: 1, height: 1 }),
      clipMs };
    if (Object.keys(profiles).length % 100 === 0) console.log(`Loaded ${Object.keys(profiles).length} kart profiles…`);
  } catch (error) { errors[id] = error instanceof Error ? error.message : String(error); }
}
const output = process.argv[2] ?? "kart-profiles.json";
writeFileSync(output, JSON.stringify({ version: 1, revision: manifest.revision, profiles, errors }));
console.log(`RESULT kart profiles: ${Object.keys(profiles).length} loaded; ${Object.keys(errors).length} unavailable (explicit errors, no practice-kart fallback)`);
if (!profiles["0"] || !Object.keys(profiles).length) process.exitCode = 1;
