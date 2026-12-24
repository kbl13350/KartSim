// Usage: node --import tsx tools/season/import.mjs <extracted client directory> [--check]
// Build independent overlays. The base mirror, TW tracks and the user's existing
// update archives stay byte-identical. No extractor or game install is needed at runtime.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { packRhoArchive } from "../../src/codecs/rho-writer.ts";
import { Rho5Reader } from "../../src/codecs/rho5.ts";
import { scanRhoArchiveIndex } from "../../src/codecs/rho-index-scan.ts";
import { SEASON_ARCHIVES } from "../../src/codecs/client-update.ts";
import { validateArchiveIndex } from "../../src/resources/archive-index.ts";
import { parseResourceManifest } from "../../src/resources/manifest.ts";
import { parseResourceXml } from "../../src/resources/xml-utf16-parser.ts";
import { encodeBml } from "../taiwan-import/archive-tools.mjs";
import { decodeIndexJson, diskSource, encodeIndexJson, sha256Hex } from "../city/register-container.mjs";
import { utf16Bytes, parseNormalizedXml } from "../economy-export/resource-library.mjs";

const root = fileURLToPath(new URL("../../../mirror/", import.meta.url));
const src = process.argv[2], check = process.argv.includes("--check");
if (!src || !fs.existsSync(path.join(src,"etc_/itemTable.kml"))) throw Error("Expected the extracted DataPack root");
const meta = path.join(root,"__p3553"), data = path.join(root,"p3553");
const indexFile = path.join(meta,"archive-index"), manifestFile = path.join(meta,"resources");
const index = decodeIndexJson(fs.readFileSync(indexFile)), manifest = JSON.parse(fs.readFileSync(manifestFile));
const original = index.rho5.find(a => a.name.toLowerCase()==="datapack4");
const pack = new Rho5Reader(original, original.parts.map(r => diskSource(path.join(data,r.name))));
const archives = new Map(SEASON_ARCHIVES.map(name => [name, new Map()]));
const [catalog,rooms,pets,style,costumes,home,intro] = SEASON_ARCHIVES;
const text = bytes => new TextDecoder("utf-16le",{fatal:true}).decode(bytes);
function add(name, target, bytes) {
  if (archives.get(name).has(target)) throw Error("Duplicate "+target);
  if (target.endsWith(".bml")) bytes = encodeBml(parseNormalizedXml(parseResourceXml,bytes).root);
  archives.get(name).set(target,bytes);
}
const load = key => fs.readFileSync(path.join(src,key));
// Retain discontinued definitions for owned boxes (including Bingo) and
// historical duels. A new definition always wins. Period checks still apply.
async function preserveHistory(key, bytes) {
  const old = text(await pack.read(key)), lottery = key.endsWith("/lottery.xml");
  const node = lottery ? "lottery" : "duelMission", attr = lottery ? "id" : "trackId";
  const end = lottery ? "</lotteryTable>" : "</duelMissionList>";
  const rows = xml => [...xml.matchAll(new RegExp(`<${node}\\s+${attr}=['"]([^'"]+)['"][^>]*>[\\s\\S]*?</${node}>`,"g"))];
  const incoming = text(bytes), ids = new Set(rows(incoming).map(m=>m[1]));
  const history = rows(old).filter(m=>!ids.has(m[1]));
  if(!ids.size || !history.length || !incoming.includes(end))throw Error("Unexpected XML layout: "+key);
  return utf16Bytes(incoming.replace(end, () => history.map(m=>m[0]).join("\n")+"\n"+end));
}
const tables = [
  "etc_/aiCampaign@cn.xml","etc_/itemTable.kml","etc_/itemTable@cn.xml","etc_/itemBonus@cn.xml",
  "etc_/career/newCareer@cn.xml","etc_/clubMark/clubMark@cn.xml","etc_/emblem/emblem@cn.xml",
  ...["shop/data/item.kml","shop/data/stock.kml","shop/data/stockCard.xml","shop/data/shopCat.xml",
    "shop/data/personalShop.xml","lottery/lottery.xml","lottery/limitedLottery.kml",
    "loginEvent/missionAttend/missionAttendConfig.xml","loginEvent/missionAttend/missionAttendQuest.xml",
    "event/event.xml","content/content.xml","content/lotteryMileage.xml","content/mix/mixTable.xml",
    "content/channel.xml","content/bokbulbok/bokbulbok.xml","content/boomhillExchange.xml",
    "content/timeAttack/timeAttackMission.xml","content/timeAttack/timeAttackCompetitive.xml",
    "content/timeAttack/timeAttackCompetitiveData.xml","content/timeAttack/timeAttackCompetitiveReward.xml",
    "content/kartPass/kartPassReward.xml","content/kartPass/kartPassPoint.xml","content/kartPass/kartPassShop.xml",
    "content/eventReward.xml","content/promiseEvent.xml","content/tcCashEvent.xml","content/itemDictionary.xml",
    "content/returnMission/returnMission@cn.xml","content/returnMission/returnMissionReward@cn.xml",
    "content/returnMission/returnMissionAddMissionReward@cn.xml"
  ].map(k=>"zeta_/cn/"+k)
];
for(const key of tables) {
  let bytes=load(key);
  if (key.endsWith("/timeAttackMission.xml") || key.endsWith("/lottery.xml")) bytes=await preserveHistory(key,bytes);
  if(key.endsWith("/tcCashEvent.xml")) {
    const previous = text(await pack.read(key)).match(/<tcCashEvent\s[\s\S]*?<\/tcCashEvent>/g);
    if (!previous?.length) throw Error("No historical spend events");
    bytes = utf16Bytes(text(bytes).replace("<tcCashEventList>", () => "<tcCashEventList>\n"+previous.join("\n")));
  }
  add(catalog,key,bytes);
}
for(const key of ["quest/QuestAutomation","quest/kartPassQuestAutomation","quest/kartPassQuestPreset",
  "TierMatching/TierMatching","TierMatching/TierMatchingRewardList"]) {
  add(catalog,"zeta_/cn/"+key+".bml",load("zeta/cn/"+key+".xml"));
}
// DataPack4 keeps these definitions as XML. Do not rename them to BML.
for (const table of [
  "promote/eventPopup", "promote/promote", "loading/loading", "loading/loading_stringBag",
  "loading/loading_window", "loading/loading_window800", "loading/loading_window1024", "loading/tip",
  ...["poko", "poko/original", "poko/worldcup", "stamp"].map(dir => `loginEvent/${dir}/loginEvent_stringBag`),
]) {
  const key = `zeta_/cn/${table}.xml`;
  add(home, key, load(key));
}
// Keep updated windows and time-stamped lobby artwork in the priority overlay.
// The base mirror contains previous seasons under the very same virtual paths.
for(const key of [
  "stage/mqShop/stage_window@cn","stage/mqShop/stage_stringBag",
  "stage/mainMenu/mq_window@cn","dialog2/selectTrackEx/config@cn","dialog2/buyItem/mqBuyItem@cn","dialog2/buyItem/buyItem_stringBag",
  "dialog2/giveGift/giveGift@zz","dialog2/giveGift/giveGift_stringBag",
]) add(catalog,key.replace("/", "_/")+".bml", load(key+".xml"));
for (const key of [
  "dialog/garageDialog/myGarageDialog@zz", "dialog/kartLevelUp/kartLevelUp@zz",
  "dialog/racingExpeditionDialog/stringBag", "dialog/racingExpeditionSelectCrewDialog/mq_dialog@zz",
  "dialog/racingExpeditionSelectCrewDialog/stringBag", "stage/kartune/stage_stringBag",
  "zeta/cn/ppl/ppl",
]) add(catalog, key.replace(/^(stage|zeta)\//, "$1_/") + ".bml", load(key + ".xml"));
for (const key of [
  "dialog/fishBasket/fish_fishSmall_38.png", "dialog/fishing/fish38.png", "dialog/fishingRank/fish_fishSmall_38.png",
  "stage/snItemAttackGame/pd_b_fence_N01.dds", "stage/snItemAttackGame/pd_ob_L02.dds",
  "stage/snItemAttackGame/target_panda.1s",
]) add(style, key.replace(/^stage\//, "stage_/"), load(key));
// These four templates live in dialog.rho, which would otherwise block
// startup on all dialogs in the game. Read them from the home overlay.
for (const name of ["favoriteChannelOption@zz","favoriteChannelSlot@zz","favoriteChannelButtonTemplate@zz","favoriteChannel_stringBag"]) {
  const key = "dialog/favoriteChannel/"+name;
  add(catalog,key+".bml",load(key+".xml"));
}
for(const name of ["img_currencyBG","common_icon_battery"]){
  add(catalog,"stage_/mqShop/"+name+".png",load("stage/mqShop/"+name+".png"));
}
for(const state of [1,2,3,4]){
  const charge = "mqShop/btn_chargeKoin_"+state+".png";
  add(catalog,"stage_/"+charge,load("stage/"+charge));
  for(const type of ["Kart", "Event"]){
    const key=`zeta_/cn/content/kartPass/kartPass_lobby_passBtn${type}_${state}.png`;
    add(catalog,key,load(key));
  }
  const key=`zeta/cn/stage/mainMenu/btn_bbbSpeedTeamInfinite_0${state}.png`;
  add(catalog,key.replace("zeta/", "zeta_/"),load(key));
}
for(const name of ["myRoom","myRoomLocale@cn"]) add(rooms,"myRoom/common/"+name+".bml",load("myRoom/common/"+name+".xml"));
add(pets,"flyingPet_/flyingwave/param@cn.bml",load("flyingPet/flyingwave/param@cn.xml"));
add(costumes,"character_/costumeSet.bml",load("character/costumeSet.xml"));
// Select new paths relative to the release index. Never mirror arbitrary files
// (logs, development projects, executables) from the supplied directory.
const mounted = new Set();
for (const p of index.rho5) for(const f of p.files) mounted.add(f.path.toLowerCase());
function walk(dir) {
  const files=[];
  for (const e of fs.readdirSync(path.join(src,dir),{withFileTypes:true})) {
    const name=dir+"/"+e.name;
    if(e.isDirectory()) files.push(...walk(name));
    else if(e.isFile()) files.push(name);
  }
  return files;
}
// Only the dated illustrated loading pages and promotions, the season's intro
// scene and its textures, and the track signs. Audio remains in its original packs.
for (const [archive, dir, pattern] of [
  [home, "zeta_/cn/loading", /\/2026판다_로딩페이지_\d+\.png$/],
  [home, "zeta_/cn/promote", /\/[^/]+\.png$/],
  [style, "zeta_/cn/loading", /\/2026판다_티징_\d+\.png$/],
  [intro, "zeta/cn/logo/intro", /\.(png|1s)$/i],
  [style, "zeta/cn/ppl/ingame/panda", /\.png$/i],
]) {
  for (const file of walk(dir)) {
    if (pattern.test(file)) add(archive, file.replace(/^zeta\//, "zeta_/"), load(file));
  }
}
const assets = [
  [catalog,"etc_/emblem",/\/(887[4-9]|888[0-4])_/],
  [catalog,"etc_/clubMark",/\/(?:clubMark_)?(?:51\d|52\d)(?:[_.])/],
  [catalog,"dialog2/newCareer/icon",/career_(?:02_134|02_234|03_234|03_130)/],
  [catalog,"stage/timeAttackReady/npc",/\/50[2-5]_/],
  [catalog,"zeta_/cn/content/timeAttack/ksv",/\/(panda_I01|panda_R02|tomb_I11|tomb_R06_rvs|tomb_R08)_2026/],
  [rooms,"myRoom",/^myRoom\/(panda_M0[23]|2026_panda_main)\//],
  [pets,"flyingPet",/^flyingPet\/(flying1111|flyingDroneBee)\//],
  [pets,"pet",/^pet\/(bbbot|sheep_Red|teti)\//],
  [pets,"sound",/^sound\/(pet|flyingPet)\/(bbbot|sheep_Red|teti|flying1111|flyingDroneBee)\//],
  [costumes,"character",/\/costume\/set\/(?:dao_mummy|dizni_mummy|bazzibaby_milkbear|elizabeth_christmas|Reto_christmas)\//],
];
for(const [name,dir,re] of assets)for(const file of walk(dir)) {
  if(!re.test(file)|| !/\.(?:xml|1s|png|dds|ogg|ksv|nif)$/i.test(file))continue;
  const target=file.replace(/^(character|pet|flyingPet|sound|stage|dialog2)\//,"$1_/").replace(/\.xml$/,".bml");
  if(!mounted.has(target.toLowerCase())) add(name,target,load(file));
}
// These folders contain old and new assets in the same directory. Compare
// against the original canonical mounts rather than replacing old originals.
const basePaths = new Map([["stuff","stuff.rho"],["effect","effect.rho"],["stuff2/slotBG","stuff2_slotBG.rho"]]);
for(const [dir,archive] of basePaths) {
  const existing=new Set(index.rho.find(r=>r.name===archive).files.map(f=>f.path.toLowerCase()));
  for(const file of walk(dir)){
    if(!/\.(?:1s|png|dds)$/i.test(file) || existing.has(file.slice(dir.length+1).toLowerCase()))continue;
    const target=file.replace(/^stuff2\//,"stuff2_/");
    if(!mounted.has(target.toLowerCase()))add(style,target,load(file));
  }
}
const outputs = new Map();
// Startup displays this before the archive loader and account session exist.
const early = path.join(root, "ui/loading/panda-1600.png");
const loading = load("zeta_/cn/loading/2026판다_로딩페이지_1600.png");
if (!fs.existsSync(early) || !fs.readFileSync(early).equals(loading)) outputs.set(early, loading);
for(const [name,files] of archives) {
  const list = [...files].sort(([a],[b])=>a<b?-1:a>b?1:0).map(([path,bytes])=>({path,bytes}));
  if(!list.length)throw Error("Empty archive "+name);
  const buf=await packRhoArchive(name,list), sha256=sha256Hex(buf);
  const blob=new Blob([buf]); Object.defineProperty(blob,"name",{value:name});
  const scan=await scanRhoArchiveIndex(blob);
  const idx=index.rho.findIndex(r=>r.name===name);
  if(idx<0)index.rho.push(scan);else index.rho[idx]=scan;
  const item=manifest.files.find(r=>r.name===name);
  const out=path.join(data,name);
  if(item?.sha256!==sha256 || !fs.existsSync(out) || sha256Hex(fs.readFileSync(out))!==sha256) {
    const row={name,size:buf.length,sha256,mtimeMs:Date.now()};
    if(item)Object.assign(item,row);else manifest.files.push(row);
    outputs.set(out,buf);
  }
  console.log(name,files.size,buf.length);
}
manifest.revision = sha256Hex(JSON.stringify(manifest.files.map(({name,size,sha256})=>({name,size,sha256})).sort((a,b)=>a.name.localeCompare(b.name))));
index.revision = manifest.revision;
validateArchiveIndex(index,parseResourceManifest(manifest,"p3553"));
for(const [file,buf] of [[indexFile,encodeIndexJson(index)],[manifestFile,Buffer.from(JSON.stringify(manifest,null,2)+"\n")]]) {
  if(!fs.readFileSync(file).equals(buf)) outputs.set(file,buf);
}
if(check && outputs.size)throw Error("Outdated season files: "+[...outputs.keys()].join(", "));
for(const [file,buf] of outputs)fs.writeFileSync(file,buf);
