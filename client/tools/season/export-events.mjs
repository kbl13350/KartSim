// Run with node --import tsx tools/season/export-events.mjs [--check].
import {source,fields as a,rows,numbers,period,write} from "./source.mjs";
import {campaignRules} from "./campaign.mjs";
const {read,stock,stocks,items,library,formats}=await source();
const offers=[],tasks=[],rewards={};
const grant=value=>numbers(value).map(id=>{rewards[id]??=stock(id);return id});
const cost=(category,itemId,count)=>({category,itemId,count,name:items.get(category+":"+itemId)?.name??""});
const exchanges=await read("content/boomhillExchange.xml");
for(const tab of exchanges.children)for(const season of tab.children)for(const [index,node] of season.children.entries()){
  const f=a(node), coin=+a(tab).koinItemId;
  offers.push({id:"exchange."+coin+"."+a(season).id+"."+f.stockId,group:"exchange",label:a(tab).tabTitle,
    ...period(a(season).openPeriod),order:index,reset:f.resetCycle||"none",limit:+f.exchangeCount||0,
    costs:[cost(56,coin,+f.needKoinCount)],stocks:grant(f.stockId)});
}
for(const node of (await read("content/mix/mixTable.xml")).children){
  const f=a(node);
  if(!node.children.some(c=>a(c).itemCatId==="34" && [875,895,897,898].includes(+a(c).itemId)))continue;
  offers.push({id:"mix."+f.id,group:"mix",label:f.mixName,order:+f.order||0,...period(f.period),
    reset:"none",limit:+f.mixLimitCount||0,stocks:grant(f.resultStockId),
    costs:node.children.map(c=>cost(+a(c).itemCatId,+a(c).itemId,+a(c).itemCount))});
}
for(const row of (await read("quest/QuestAutomation.bml")).children){
  const f=a(row);
  if(f.isClubQuest==="true")continue; // already handled by the existing club quest
  tasks.push({id:+f.id,group:"event",name:f.title,desc:f.mission,...period(f.questDateTime),pre:+f.preClearQuestId||0,
    reset:f.resetCycle,kind:+f.type,goal:+f.achievementValue*(f.type==="3"?100:1),rule:f.restriction||"",
    target:+f.targetItemId||+f.chapterId||+f.clearCampaignId||0,criterion:+f.targetEventId||+f.clearCampaignLevel||0,
    stocks:grant(f.prizeStockId),emblem:+f.prizeEmblemId||0});
}
tasks.sort((x,y)=>x.id-y.id);
const returnTable=await read("content/returnMission/returnMission@cn.xml");
const returnRewards=await read("content/returnMission/returnMissionReward@cn.xml");
const returnMilestones=await read("content/returnMission/returnMissionAddMissionReward@cn.xml");
const back={cost:cost(+a(returnTable).itemCatId,+a(returnTable).itemId,1),
  stages:returnMilestones.children.map(row=>({level:+a(row).missionCount,stocks:grant(a(row).rewardStockId)})),
  id:+a(returnTable).seasonId,offline:+a(returnTable).lastLogoutDays,days:+a(returnTable).maxAttendDays,...period(a(returnRewards).period)};
for(const row of returnTable.children){
  const f=a(row), reward=returnRewards.children.find(x=>a(x).id===f.id);
  tasks.push({id:+f.id,group:"return",name:"回归任务",desc:f.missionDesc.replace(/%d\//g,""),...period(a(returnRewards).period),
    reset:f.missionType==="3"?"daily":"none",kind:+f.missionType,goal:+f.clearValue*(f.missionType==="3"?100:1),
    shortcut:+f.shortcut,retry:f.isRetryable==="1",difficulty:+f.difficulty,game:+f.gameType||0,target:+f.missionValue||+f.partsCatId||0,grade:+f.engineGrade||0,stocks:grant(a(reward).rewardStockId)});
}
const info=(await read("quest/kartPassQuestAutomation.bml")).children[0];
const presets=(await read("quest/kartPassQuestPreset.bml")).children;
const passRewards=(await read("content/kartPass/kartPassReward.xml")).children[0];
const passPoints=await read("content/kartPass/kartPassPoint.xml");
const pass={id:+a(info).seasonId,name:a(passRewards).title,...period(a(info).seasonPeriod),tracks:[],days:[]};
for(const node of info.children){
  const points=numbers(a(info).stepPoint);
  const daily=numbers(a(node).presetList).map((id,index)=>{
    const f=a(presets.find(x=>+a(x).id===id));
    return {id,kind:+f.type,goal:+f.achievementValue,points:points[index],desc:f.mission};
  });
  pass.days.push(daily);
}
for(const track of passRewards.children){
  const f=a(track), table=passPoints.children.find(n=>a(n).type===f.pointType);
  const stages=track.children.map(n=>({level:+a(n).index,points:+a(table.children.find(x=>a(x).index===a(n).index)).point,stocks:grant(a(n).stockId)}));
  // The season shop has cardId 0. The regular single passes in stock.kml
  // supply the purchase price. Do not treat historical discounts as current.
  const activation=({premium:23273,special:23275})[f.passType];
  if(activation && stocks.get(activation).items[0].itemId!==+f.itemId)throw Error("Unexpected pass item");
  pass.tracks.push({kind:f.passType,item:+f.itemId||0,price:stocks.get(activation)?.price??0,stages});
}
const attendance=(await read("loginEvent/missionAttend/missionAttendConfig.xml")).children[0];
const missions=await read("loginEvent/missionAttend/missionAttendQuest.xml");
const attend={id:+a(attendance).id,...period(a(attendance).openPeriod),
  goals:missions.children.reverse().map(n=>+a(n.children[0]).achievementCount*100),
  stages:attendance.children.map(n=>({level:+a(n).attendCount,stocks:grant(a(n).normalRewardStockId),upgrade:grant(a(n).upgradeRewardStockId)}))};
const content=await read("content/content.xml");
const event=name=>content.children.find(n=>a(n).name===name&&a(n).enable==="true");
function timed(n){
  const f=a(n);
  const [start,end]=f.openTime.split("~").map(t=>numbers(t.replace(":",","))).map(([h,m])=>h*60+m);
  return {id:+f.id,...period(f.openPeriod),start,end};
}
const online=event("playTimeEvent").children.map(n=>({...timed(n),title:a(n.children[0]).title,minutes:+a(n).achievementMinute,stocks:grant(a(n.children[0].children[0]).rewardStockId)}));
const jackpotNode=event("jackPotEvent").children[0], top=a(rows(jackpotNode,"jackpotReward")[0]);
const jackpot={...timed(jackpotNode),winners:numbers(top.rank).length,stocks:grant(top.rewardStockId),all:grant(a(rows(jackpotNode,"allUserReward")[0]).rewardStockId)};
const block=a(event("blockCatch"));
const pixel={...period(block.value),cost:cost(34,+block.useItemId,1),
  stages:[1000,3000,5000,6000].map((points,i)=>({points,stocks:grant(String(13469-2*i))}))};
const campaign=await campaignRules(read,library,formats);
const promiseTable=await read("content/promiseEvent.xml");
// Initial five-day certificate referenced by the original promiseInfo2 notice.
const promiseWelcome=grant("30002");
const promises=promiseTable.children.map(n=>({...period(a(n).period),target:a(n).target,
  choices:n.children.map(row=>({days:+a(row).openDays,stages:row.children.map(r=>({level:+a(r).days,stocks:grant(a(r).stockId),upgrade:grant(a(r).specialStockId)}))}))}));
if(offers.length!==59||tasks.length!==81||pass.days.length!==21||attend.goals.length!==13)throw Error("Season catalog changed, review");
write("events",{offers,tasks,back,pass,attend,online,jackpot,pixel,campaign,promises,promiseWelcome,rewards});
