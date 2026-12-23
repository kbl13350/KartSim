// node --import tsx tools/season/export-bonuses.mjs [--check]
import fs from "node:fs";
import { fileURLToPath } from "node:url";
import { loadResourceLibrary, parseNormalizedXml, uniqueBytes } from "../economy-export/resource-library.mjs";

const root = fileURLToPath(new URL("../../../", import.meta.url));
const { library, xml } = await loadResourceLibrary(root);
const source = "etc_/itemBonus@cn.xml";
const rows = parseNormalizedXml(xml.parseResourceXml, await uniqueBytes(library, source)).root.children;
const data = { source, character: {}, pet: {}, flyingPet: {} };
for (const row of rows) {
  if (!["character","pet","flyingPet"].includes(row.name)) continue;
  const a = Object.fromEntries(row.attributes.map(field=>[field.name,field.value]));
  const id = Number(a.id);
  if (!Number.isInteger(id) || !a.bonusType || Object.hasOwn(data[row.name],id)) throw Error(JSON.stringify(a));
  const output = data[row.name][id] = {};
  if (row.name === "character") {
    if (a.needBonusCard !== "false") throw Error("Unhandled card prerequisite");
    output.kind = a.bonusType;
    for (const key of ["mulRp1","mulLucci1","mulRpIndi","mulLucciIndi","mulRpTeam","mulLucciTeam","winTeamRpMul","winTeamLucciMul"]) {
      if (!a[key]) continue;
      const percent = Math.round(Number(a[key])*100)-100;
      if (!Number.isSafeInteger(percent) || percent < 0 || percent > 1000) throw Error(JSON.stringify(a));
      output[key] = percent;
    }
    if (a.rpBonus === "true") output.exp = [0, a.lucciBonus === "true" ? 800 : 500];
    if (a.lucciBonus === "true") output.lucci = [0,800];
    if (output.kind === "revaski") output.exp = [0,400];
  } else {
    for (const key of a.bonusType.split(/\s*,\s*/)) {
      const parts = /^(Rp|Lucci)Random(?:(\d+)To)?(\d+)$/.exec(key);
      if (!parts) throw Error("Unknown bonus "+key);
      output[parts[1] === "Rp" ? "exp":"lucci"] = [Number(parts[2]??0),Number(parts[3])];
    }
  }
}
const file = root + "server-go/internal/shared/rewards/bonuses.json";
const text = JSON.stringify(data,null,2)+"\n";
if (process.argv.includes("--check")) {
  if (fs.readFileSync(file,"utf8") !== text) throw Error("Stale "+file);
} else fs.writeFileSync(file,text);
for (const key of ["character","pet","flyingPet"]) console.log(key,Object.keys(data[key]).length);
