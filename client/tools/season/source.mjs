import fs from "node:fs";
import {fileURLToPath} from "node:url";
import {loadResourceLibrary,parseNormalizedXml,uniqueBytes} from "../economy-export/resource-library.mjs";
import {parseStocks,parseShopItems} from "../economy-export/shop-data.mjs";
import {formatDocument} from "../economy-export/canonical.mjs";
export const root=fileURLToPath(new URL("../../../",import.meta.url));
export const fields=node=>Object.fromEntries(node.attributes.map(a=>[a.name,a.value]));
export const rows=(node,name)=>node.children.filter(child=>child.name===name);
export const numbers=value=>(value??"").split(",").map(s=>s.trim()).filter(Boolean).map(Number);
export const period=(value="*~*")=>{
  const [begin,end]=value.split("~").map(s=>s.trim());
  const ms=s=>s==="*"?0:Date.parse(s.replace(/-(\d)(?=-|T)/g,"-0$1")+"+08:00");
  const from=ms(begin),until=end==="*"?0:ms(end)+1000;
  if(!Number.isFinite(from+until)||until&&from>=until) throw Error("Invalid event period "+value);
  return {from,until};
};
export function write(name,data){
  const path=root+"server-go/internal/data/season/"+name+".json";
  const text=formatDocument(data).text;
  if(process.argv.includes("--check")){
    if(fs.readFileSync(path,"utf8")!==text) throw Error("Out of date "+name);
  }else fs.writeFileSync(path,text);
  console.log(name,text.length);
}
export async function source(){
  const {library,xml,formats}=await loadResourceLibrary(root);
  async function read(name){
    const key=name.startsWith("/")?name.slice(1):"zeta_/cn/"+name;
    const bytes=await uniqueBytes(library,key);
    return key.endsWith(".bml")?formats.s2(bytes):parseNormalizedXml(xml.parseResourceXml,bytes).root;
  }
  const stocks=parseStocks(await read("shop/data/stock.kml"));
  const items=parseShopItems(await read("shop/data/item.kml"));
  function stock(id){
    const row=stocks.get(Number(id));
    if(!row?.items.length||row.items.some(x=>!x.count)) throw Error("Missing grant "+id);
    return {stockId:row.stockId,name:row.name,items:row.items.map(x=>({...x,name:items.get(x.category+":"+x.itemId)?.name||row.name}))};
  }
  return {read,stock,stocks,items,library,formats};
}
