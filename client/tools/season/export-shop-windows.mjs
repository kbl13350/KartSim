// node --import tsx tools/season/export-shop-windows.mjs [--check]
// The shop synchronously constructs its tree before the previews finish
// loading. Generate those two constants from the same BML as the in-game UI.
import fs from "node:fs";
import { source } from "./source.mjs";

const { read } = await source();
const file = new URL("../../src/shop/shop-original-data.ts", import.meta.url);
const before = fs.readFileSync(file, "utf8");
const escape = (s) => s.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll('"', "&quot;").replaceAll(">", "&gt;");
function xml(node, indent="") {
  if (node.text.trim()) throw Error("Unexpected character content in "+node.name);
  const attrs = node.attributes.map(a => " "+a.name+'="'+escape(a.value)+'"').join("");
  const tag = indent+"<"+node.name+attrs;
  if (!node.children.length) return tag+"/>";
  return tag+">\n"+node.children.map(n => xml(n,indent+"  ")).join("\n")+"\n"+indent+"</"+node.name+">";
}
let after = before;
for (const [name,key] of Object.entries({
  STAGE_WINDOW_XML: "/stage_/mqShop/stage_window@cn.bml",
  BUY_DIALOG_XML: "/dialog2_/buyItem/mqBuyItem@cn.bml",
})) {
  const value = JSON.stringify(xml(await read(key)));
  const prefix = "export const "+name+" = ";
  if (!after.includes(prefix)) throw Error("Missing "+name);
  after = after.replace(new RegExp("^"+prefix+".*$","m"),()=>prefix+value+";");
}
if (process.argv.includes("--check")) {
  if (after!==before) throw Error("Shop layout differs from mounted CN windows");
} else fs.writeFileSync(file,after);
