// Standalone converter's physics pass, bundled beside the local client's resource files.
import { readFileSync, writeFileSync } from "node:fs";
import { KartEnv } from "./kartenv";
import { encodeAction } from "./action-space";
import { parseTrajectory, physicsVersionOf, driveByEdges, standardProblems, EDGE_KEY, type ReplayEdge } from "./live-trajectory";

const [input, output, durationArg, lapsArg, sourceName, revision] = process.argv.slice(2);
const source = JSON.parse(readFileSync(input!, "utf8").replace(/^\uFEFF/, ""));
const c = source.configuration;
function requireThat(ok: unknown, message: string): asserts ok { if (!ok) throw new Error(message); }
requireThat(c && /^[A-Za-z0-9_-]+$/.test(c.track) && Number.isSafeInteger(c.kart) && c.kart >= 0, "缺少有效赛道或车型");
// The record's own tick length, 16 or 8 ms (FINGERING_STANDARD.md, 帧长): the events are driven and written at it, never re-timed.
const tickMs: number = c.physicsFrameMs;
requireThat((tickMs === 16 || tickMs === 8) && c.controlMs === tickMs, "只支持物理和操作周期相同、均为 16 ms 或 8 ms 的记录，不做时间取整");
requireThat(c.region === "国服" && c.speed === 7 && c.resourceVersion === "p3553" && c.personalNitro === true &&
  c.startSlot === 0 && c.flyingPet === null && Array.isArray(c.garageParts) && c.garageParts.length === 0,
  "当前转换仅支持国服、速度7、p3553、个人氮气、0号起步位、无飞宠、无改装；不替换未知配置");
requireThat(c.gameRevision === revision, "记录的游戏源码版本与本地不一致，不能生成可信的车辆状态");
requireThat(JSON.stringify(source.columns) === JSON.stringify(["milliseconds_since_GO", "DrivingAction", "down_1_or_up_0"]), "不支持的事件列定义");
const labels: Record<number,string> = {0:"left",1:"right",2:"forward",3:"brake/reverse",4:"drift",5:"nitro",8:"instant"};
requireThat(Object.entries(labels).every(([id,label]) => source.actionIds?.[id] === label), "按键编号定义不匹配");
const about = JSON.parse(readFileSync(`${c.track}-track.json`, "utf8"));
const laps = Number(lapsArg) || about.laps;
requireThat(laps === about.laps, "圈数与本地计时赛不一致");
requireThat(Array.isArray(source.edges) && source.edges.length > 0 && source.edges.length <= 200000, "按键事件为空或过多");
let previous = -1, edgeCount = 0, pulseCount = 0;
const groups = new Map<number, ReplayEdge[]>();
const sourceHeld = new Map<number, boolean>();
for (const event of source.edges) {
  requireThat(Array.isArray(event) && event.length === 3, "事件应为 [毫秒, DrivingAction, 0或1]");
  const [time, action, down] = event;
  requireThat(Number.isSafeInteger(time) && time >= 0 && time % tickMs === 0 && time >= previous &&
    Number.isInteger(action) && Object.hasOwn(EDGE_KEY, action) && (down === 0 || down === 1), `事件时间未对齐 ${tickMs} ms、未排序或包含未知按键`);
  requireThat((sourceHeld.get(action) ?? false) !== (down === 1), "记录含重复按下或重复松开事件，无法保证与网页输入队列一致");
  sourceHeld.set(action, down === 1);
  previous = time;
  const group = groups.get(time) ?? [];
  if (group.some(edge => edge.action === action)) pulseCount++;
  group.push({action,down:down === 1}); groups.set(time,group); edgeCount++;
}
const duration = Number(durationArg) || previous + tickMs;
requireThat(Number.isSafeInteger(duration) && duration >= previous && duration % tickMs === 0 && duration <= 3200000, "结束时间无效或早于最后一次按键");
const env = new KartEnv({physicsVersion:physicsVersionOf(source),track:`${c.track}-track.1s`,trackId:c.track,param:"practiceV1-param.xml",laps,tickMs,kartItemId:c.kart,speedGrade:c.speed});
requireThat(env.profile.internalId === c.assetName && env.profile.engineGrade === c.engineGrade, "车型资源或引擎等级不匹配");
const row = (action: number) => {
  const v = env.v, p = v.body.position, u = v.body.linearVelocity;
  return [p.x,p.y,p.z,u.x,u.y,u.z,v.state.boostGauge,v.state.nitro,v.runtime.physicsState,v.runtime.animationSlot,action];
};
env.reset();
const start = row(0);
const tuning = Object.fromEntries(Object.entries(env.v.tuning).filter(([,v]) => typeof v === "boolean" || typeof v === "number" && Number.isFinite(v)));
const environment = {tuning,rules:{shape:{...env.profile.box},clipMs:env.profile.clipMs,visual:{
  autoChargeLowSpeed:env.profile.visual.autoChargeLowSpeed,transformTime:env.profile.visual.transformTime,isTransformAutoCharge:env.profile.visual.isTransformAutoCharge}}};
// Use the exact ordered edge batch rather than collapsing same-tick pulses to held booleans.
const drive = driveByEdges(env), held: any = drive.held;
let activeEdges: ReplayEdge[] = [];
const ticks: any[] = [];
let consumed = 0;
for (let time = 0; time <= duration; time += tickMs) {
  activeEdges = groups.get(time) ?? []; consumed += activeEdges.length;
  drive.edges = activeEdges;
  const result = env.step(held);
  const action = encodeAction([held.left && held.right ? 3 : held.left ? 1 : held.right ? 2 : 0,
    held.up ? 1 : held.down ? 2 : 0, +held.drift, +held.boost, +held.exceed]);
  ticks.push({tick:ticks.length,timeMs:time,action,keys:{...held},edges:activeEdges,state:row(action)});
  if (result.done) break;
}
requireThat(consumed === edgeCount, "本地比赛在全部事件播放前结束，拒绝输出被截断的按键记录");
const measuredMs = env.raceMs ? env.raceMs - tickMs : 0;
const notes = ["车辆状态由本地物理环境按原始有序事件生成，并非来源文件实测轨迹"];
if (measuredMs !== duration) notes.push(`来源结束时间 ${duration} ms，本地完赛 ${measuredMs || "未完赛"} ms`);
const converted = {format:"kart-ai-live-trajectory-v1",physicsVersion:env.physicsVersion,source:"converted-key-edges",exportedAt:new Date().toISOString(),
  conversion:{inputFile:sourceName,sourceConfiguration:c,sourceDurationMs:duration,edgeCount,pulseCount,consumedEdges:consumed,
    stateProvenance:"local-physics-simulation",measuredRaceMs:measuredMs,finished:env.done === "finished"},
  environment,race:{trackId:c.track,trackName:about.name,kart:{itemId:c.kart,name:`车型 ${c.kart}`},flyingPet:{equipped:false,itemId:null},
    laps,raceMs:measuredMs || duration,ticks:ticks.length,state:env.done || "recording-ended",notes},
  timing:{tickMs,tickHz:1000/tickMs,repeat:1,decisionMs:tickMs,decisionHz:1000/tickMs,actionGranularity:"per-physics-tick"},start,ticks};
parseTrajectory(converted);
const problems = standardProblems(converted); // the output is a 指法标准 file (FINGERING_STANDARD.md), ready for the game's AI 榜
requireThat(!problems.length, `转换结果不符合指法标准：${problems.join("；")}`);
writeFileSync(output!, JSON.stringify(converted));
console.log(JSON.stringify({output,ticks:ticks.length,edgeCount,pulseCount,consumedEdges:consumed,finished:env.done === "finished",sourceDurationMs:duration,measuredRaceMs:measuredMs,notes}));
