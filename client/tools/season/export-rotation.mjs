// node --import tsx tools/season/export-rotation.mjs [--check]
import fs from "node:fs";
import { source, fields as a, rows, root, period, write } from "./source.mjs";
import { formatDocument } from "../economy-export/canonical.mjs";
import { timeAttackTrackCatalogAll } from "../../src/resources/track-catalog.ts";

const { library, formats, read, stock } = await source();
const cfg = await read("content/rotationMode/rotationMode.xml");
const names = await read("/etc_/baseStringBag.xml");
const channels = rows(rows(await read("content/channel.xml"), "Multiplay")[0], "Channel");
const weekdays = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];
const types = {
  "8:0": ["flagIndi", "flagIndi", "깃발뺏기개인전", "깃발개인전", "flagIndi"],
  "7:0": ["flagTeam", "flagTeam", "깃발뺏기팀전", "깃발팀전", "flagTeam"],
  "68:0": ["speedDuo", "speedDuo", "듀오모드스피드전", "듀오모드스피드전", "speedDuo"],
  "67:0": ["itemDuo", "itemDuo", "듀오모드아이템전", "듀오모드아이템전", "itemDuo"],
  "51:6": ["miniGround", "ItemMiniTeam_Bottom", "아이템미니_바닥팀전", "item_바닥팀@cn", "itemMini_bottom_team"],
  "50:7": ["miniBoost", "ItemMiniIndi_Boost", "아이템미니_가속개인전", "item_가속개인@cn", "itemMini_boost_indi"],
};
const rewards = {};
function mode(info, missions) {
  const { id, gameType, gameSubType, openDayOfWeek } = info;
  const [gameplay, key, button, guide, desc] = types[gameType+":"+(gameSubType??0)];
  const name = rows(rows(names,"k").find(n=>a(n).n===key),"m").map(a).find(n=>n.c==="cn").v;
  const channel = openDayOfWeek ? "RotationMode" : "flagTeam";
  const settings = a(channels.find(n=>a(n).name===channel));
  const days = openDayOfWeek ? openDayOfWeek.split(";").map(s=>weekdays.indexOf(s)) : [];
  if (days.includes(-1) || settings.createSpeed !== "7") throw Error("unexpected mode "+name);
  const tasks = missions.map(n=>{
    const {missionType,rank,rewardLimitCount,rewardStockId,rewardRp,rewardLucci}=a(n);
    const prize=+rewardStockId?stock(+rewardStockId):null;
    if(prize) rewards[rewardStockId]=prize;
    return {type:+missionType,limit:+rewardLimitCount,rank:+(rank??0),stock:+rewardStockId,rp:+rewardRp,lucci:+rewardLucci,...(prize?{item:prize.items[0]}:{})};
  });
  return {id:+id,gameplay,key,gameType:+gameType,subtype:+(gameSubType??0),name,button,guide,desc,channel,
    team:[7,51,67,68].includes(+gameType),item:+gameType!==68,...period(settings.openPeriod),days,tasks};
}
const modes = rows(cfg,"modeInfo").map(n=>mode(a(n),n.children));
modes.push(mode({id:"2",gameType:"7"},[]));
// Use the same collision mesh as the race. Several .1s markers sit below
// ground, and sp transforms include a scale and sometimes face away from flag0.
await import("../../src/physics/node-raw-test-hook.mjs");
const { Tr: Importer } = await import("../../src/generated/library.js");
const { if0: MapLoader } = await import("../../src/generated/timeattack.js");
const { _L: Track } = await import("../../src/generated/world.js");
const loader = new MapLoader({
  generationValue:()=>1, isGenerationCurrent:()=>true, importer:new Importer(),
  userProfile:{equipment:{itemIds:{70:0}}}, requireAsset:name=>library.get(name),
  getLibrary:()=>library, toonStageBinding:new formats.ha()
});
const arenas=[];
for(const choice of await timeAttackTrackCatalogAll(library)){
  if (!/^[a-z]+_F01$/.test(choice.id)) continue;
  const model = formats.y9(await library.get(choice.path).bytes());
  const objects=model.root.trackObjects.filter(x=>x.kind==="ToDummy");
  const at=name=>{
    const found=objects.filter(x=>x.name===name);
    if(found.length!==1)throw Error(choice.id+" / "+name);
    return found[0].transform;
  };
  const point=([x,y,z])=>({x,y:z,z:-y});
  const map = await loader.loadMultiplayerMap(choice.path, choice.id, "item");
  const world = new Track(map.data,map.scene,map.renderScene,map.skydome);
  const floor = key=>{
    const p=point(at(key).position);
    const ground=world.rayQuery({...p,y:p.y+2},{x:0,y:-6,z:0},false)?.point;
    if(!ground || Math.abs(p.y-ground.y)>2)throw Error("Off ground "+choice.id+" "+key);
    return {...p,y:ground.y};
  };
  const center=floor("flag0");
  const spawn=key=>{
    const position=floor(key);
    const {x,z}=point(at(key).basis[1]);
    const length=Math.hypot(x,z);
    if (length<0.01) throw Error("Invalid spawn heading");
    const sign=(center.x-position.x)*x+(center.z-position.z)*z<0?-1:1;
    return {position, forward:{x:sign*x/length,y:0,z:sign*z/length}};
  };
  const starts=(base,count)=>Array.from({length:count},(_,i)=>spawn("sp"+base+i));
  const cubes=model.root.trackObjects.filter(t=>t.kind==="ToItemCube").length;
  if(cubes<1)throw Error("Missing item boxes on "+choice.id);
  arenas.push({id:choice.id,cubes,center,
    goals:[1,2].map(i=>floor("portal"+i)),
    neutral:objects.filter(x=>x.name==="flag00").map(x=>point(x.transform.position)),
    single:starts(0,8),team:[...starts(1,4),...starts(2,4)]});
  map.renderScene?.dispose();
  map.skydome?.dispose();
  map.environment.dispose();
}
const flag=rows(await read("/item/teamFlag/item.bml"),"state").map(a);
const timing=name=>+flag.find(x=>x.name===name).life;
const tables={};
for(const table of ["duo2","duoChanger2","flag"]){
  const src="/item/slot/itemProb_"+table+"@zz.bml";
  tables[table]={source:src.slice(1),items:rows(await read(src),"item").map(n=>{
    const {idx,name,toprank,highrank,midrank,lowrank}=a(n);
    return {idx:+idx,name,top:+(toprank??highrank),high:+highrank,mid:+midrank,low:+lowrank};
  })};
}
const output=(key,data)=>{
 if(process.argv.includes("--check")){
   if(fs.readFileSync(root+key,"utf8")!==data)throw Error("out of date "+key);
 }else fs.writeFileSync(root+key,data);
};
const team = await read("teamSystem/team.xml");
const defs = rows(rows(team,"TeamDecoDefs")[0],"TeamDecoDef").map(a);
const duo = rows(rows(team,"TeamDefs")[0],"TeamDef").find(n=>a(n).maxTeam==="4");
const duoColors = rows(rows(duo,"DecoTable")[0],"item").map(n=>{
  const {alias,dyeId,teamColorId} = defs.find(d=>d.alias===a(n).alias);
  return {alias,dyeId:+dyeId,teamColorId:+teamColorId};
});
const duoPoints = rows(rows(duo,"RankPointTable")[0],"item").map(n=>+a(n).point);
if(duoColors.length !== 4 || duoPoints.length !== 9)throw Error("Unexpected team table");
const text=formatDocument({modes,duoPoints,duoColors,tracks:arenas.map(a=>a.id),drop:timing("Drop"),reset:timing("Reset")}).text;
for(const path of ["server-go/internal/shared/competition/rotation.json","client/src/multiplayer/rotation.json"])output(path,text);
output("server-go/internal/game/lobby/flag-arenas.json",JSON.stringify(arenas,null,2)+"\n");
output("server-go/internal/game/itemmode/rotation-tables.json",formatDocument({tables}).text);
write("rotation",{rewards});
