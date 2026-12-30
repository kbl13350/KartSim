import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import test from "node:test";
import { applyPhoneMark } from "../tools/phone-mark.mjs";

const read = file => readFileSync(new URL(file, import.meta.url), "utf8");
const library = read("../src/generated/library.js");

test("the phone sign is installed in the rank rows and the time gap notices, and the manifest knows it", () => {
  assert.equal(applyPhoneMark(library), library);
  assert.equal(library.split("phone-mark\n").length, 5);
  const row = JSON.parse(read("../src/generated/manifest.json")).files.find(row => row.file === "library.js");
  assert.equal(row.sha256, createHash("sha256").update(library).digest("hex"));
  assert.equal(row.bytes, Buffer.byteLength(library));
});

test("a changed release module is refused instead of losing the sign", () => {
  assert.throws(() => applyPhoneMark("// changed upstream module\n"), /Phone mark seam missing or ambiguous/);
  assert.match(read("../tools/generate-modules.mjs"), /contents = applyPhoneMark\(contents\);/);
});

// The release's own functions, cut out of the shipped module.
const cut = (from, to) => library.slice(library.indexOf(from), library.indexOf(to, library.indexOf(from)));

test("only the rank rows of phone players get the sign, before the name", () => {
  const rows = new Function("dn", "dt", "PJ", "HUD_MARK_STEP", "phoneMarkPanel", `${cut("function LJ(", "function PJ(")}\nreturn LJ;`)(
    () => [], () => [], () => ({ width: 60, height: 20 }), 15, (node, nameLeft, middle) => ({ node, nameLeft, middle }));
  const part = { tree: { node: "row" }, textures: new Map(), height: 30 };
  const board = { local: part, other: part, rowWidth: 220, nameRect: { left: 58, top: 0, right: 200, bottom: 30 } };
  const drawn = rows(board, [{ x: 0, y: 0, rank: 1, name: "Phone", phone: true }, { x: 0, y: 33, rank: 2, name: "Desk", phone: false }],
    { left: 0, top: 100 });
  assert.deepEqual(drawn.map(panel => panel.textureName ?? panel),
    ["rankName", { node: "row", nameLeft: 72, middle: 115 }, "rankName"]);
});

test("a time gap notice carries whether its racer is at a phone, not in anonymous races", () => {
  const Gap = new Function("PQ", "Y1", "FQ", `${cut("class DQ {", "const VQ =")}\nreturn DQ;`)(
    () => 1000, Math.fround, () => ({ text: "", red: false }));
  const racers = [{ playerId: "p", name: "Phone", phone: true, progress: { distance: 90 } },
    { playerId: "me", name: "Me", progress: { distance: 50 } }];
  const notice = anonymous => new Gap().update(7000, true, racers, "me", 10, anonymous)[0];
  assert.deepEqual([notice(false).name, notice(false).phone], ["Phone", true]);
  assert.equal("phone" in notice(true), false);
});
