// The sign of players at a phone (src/ui/phone-mark.ts) in the two parts of
// the race's HUD that are still the release's own code: the rank rows and the
// time gap notices. Works in public checkouts without the generator's input:
// node tools/phone-mark.mjs
import { createHash } from "node:crypto";
import { readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const importLine = 'import { besidePhoneMark, HUD_MARK_STEP, phoneMarkPanel } from "../ui/phone-mark.ts";';
const patches = [
  // A rank row: the sign after the place, and then the name.
  ['        const f = a.x + n.nameRect.left + (s.rank > 9 ? 4 : 0), // brawl(lobby)\n',
    '        const f = a.x + n.nameRect.left + (s.rank > 9 ? 4 : 0) + (s.phone ? HUD_MARK_STEP - 3 : 0), // brawl(lobby), phone-mark\n'],
  [`          uv: { left: 0, top: 0, right: 1, bottom: 1 },
        });
      }
    }),
    r
  );
}

function PJ(`, `          uv: { left: 0, top: 0, right: 1, bottom: 1 },
        });
        const mark = s.phone && phoneMarkPanel(o.tree.node, f + 2, v + d.height / 2); // phone-mark
        mark && r.push(mark);
      }
    }),
    r
  );
}

function PJ(`],
  ['          name: a ? "kartsim" : o ? "KartSim" : p.name,\n',
    '          name: a ? "kartsim" : o ? "KartSim" : p.name,\n          ...(!a && !o && p.phone ? { phone: !0 } : {}), // phone-mark\n'],
  ['            return { text: "", paint: (v, w) => NQ(v, w, f.name) };',
    `            return { text: "", paint: (v, w) => NQ(v, f.phone // phone-mark
              ? besidePhoneMark(v, w, { family: VQ, size: 16, align: "left", verticalAlign: "center" }) : w, f.name) };`],
];

export function applyPhoneMark(contents) {
  for (const [before, after] of patches) {
    if (contents.includes(after)) continue;
    if (contents.split(before).length !== 2)
      throw new Error(`Phone mark seam missing or ambiguous in library.js: ${before.trim().slice(0, 80)}`);
    contents = contents.replace(before, () => after);
  }
  return contents.includes(importLine) ? contents : `${importLine}\n${contents}`;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const folder = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src/generated");
  const target = path.join(folder, "library.js"), manifestPath = path.join(folder, "manifest.json");
  const before = await readFile(target, "utf8"), after = applyPhoneMark(before);
  if (after !== before) await writeFile(target, after);
  const manifest = JSON.parse(await readFile(manifestPath, "utf8"));
  const row = manifest.files.find(row => row.file === "library.js");
  row.bytes = Buffer.byteLength(after);
  row.sha256 = createHash("sha256").update(after).digest("hex");
  await writeFile(manifestPath, `${JSON.stringify(manifest, null, 2)}\n`);
  console.log("The phone sign is installed in library.js.");
}
