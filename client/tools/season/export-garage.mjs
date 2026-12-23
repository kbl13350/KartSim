// node --import tsx tools/season/export-garage.mjs [--check]
import { source, fields as a, rows, write } from "./source.mjs";
const { read, items } = await source();
const [base, cn, old, recent, cfg] = await Promise.all([
  read("/etc_/itemTable.kml"),
  read("/etc_/itemTable@cn.xml"),
  read("parts/partsConst.xml"),
  read("engine/partsConst.xml"),
  read("content/config.xml"),
]);
const pick = (x, k) => rows(x, k)[0];
const table = new Map();
for (const node of [...base.children, ...cn.children]) {
  const data = a(node),
    key = node.name + ":" + data.id;
  if (data.id) table.set(key, { ...table.get(key), ...data });
}
const deny = [],
  tiers = ["unique", "legend", "rare", "normal"];
for (const [k, v] of table) if (k.startsWith("kart:") && v.disassemble === "false") deny.push(+v.id);
const yields = {},
  costs = {},
  ranges = {},
  parts = {},
  quality = {};
for (const x of [old, recent])
  for (const n of pick(x, "decompositionParts").children) {
    const v = a(n);
    yields[v.engineGrade + ":" + v.itemCatId] = tiers.map((t) => +v[t]);
  }
for (const n of pick(old, "pieceExchange").children) {
  const v = a(n);
  costs[v.engineGrade] = tiers.map((t) => +v[t]);
}
const slots = ["TransAccelFactor", "SteerConstraint", "DriftEscapeForce", "NormalBoosterTime"];
for (const x of pick(old, "gradeSection").children)
  for (const section of x.children) {
    const slot = slots.indexOf(a(section).param);
    if (slot < 0) throw Error("unknown part");
    ranges[a(x).engineGrade + ":" + (63 + slot)] = tiers.map((k) => {
      const { min, max, unit } = a(pick(section, k));
      return [+min, +max, +unit];
    });
  }
for (const [k, item] of items) {
  const [cat, id] = k.split(":").map(Number);
  if (!((cat >= 63 && cat <= 69) || (cat >= 72 && cat <= 78))) continue;
  parts[k] = item.name;
  if (cat >= 72 && cat <= 75) {
    const name = ["partsEngine", "partsHandle", "partsWheel", "partsBooster"][cat - 72];
    const level = +(table.get(name + "12:" + id)?.uniqueLevel ?? 0);
    if (!level || level > 4) throw Error(k);
    quality[k] = level;
  }
}
const alerts = Object.fromEntries(
  cfg.children
    .filter((n) => a(n).name === "disassembleAlert")
    .flatMap((n) => n.children.map((c) => [a(c).engineGrade, +a(c).uniqueLevel])),
);
if (!deny.length || Object.keys(quality).length !== 120 || !alerts[8]) throw Error("missing garage tables");
write("garage", { deny: deny.sort((a, b) => a - b), yields, costs, ranges, parts, quality, alerts });
