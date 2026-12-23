import type { PixelMove, PixelRound } from "./api";
import { btn, named, offset, type Original, type Windows } from "./original";

export const PIXEL_DURATION=60_000;
export const names=["Fail","Bronze","Silver","Gold","Diamond"];
const delays=[380,530,675];
const points=[-100,100,200,300,600];

// Claw coordinates are relative to the first reachable position on the rail.
// Match server-go/internal/data/store/season_pixel.go including uint32 overflow.
export function conveyor(round:PixelRound,lane:number,at:number) {
  const speed=105+round.level*25+lane*18;
  const distance=Math.floor(at*speed/1000)+((round.seed>>>(lane*8))&255);
  return Array.from({length:6},(_,i)=>{
    const id=(Math.floor(distance/235)+i)*3+lane;
    const n=(Math.imul(round.seed^Math.imul(id+1,2246822519),1664525)+1013904223)>>>0;
    const x=i*235-distance%235;
    return {id,tier:(n>>>16)%5,x:lane===1?960-x:x};
  });
}
export function replayPixel(round:PixelRound,moves:PixelMove[]){
  const taken=new Set<number>();
  const catches:{id:number;tier:number;at:number}[]=[];
  let score=0,previous=-1200,position=4;
  if(!Number.isInteger(round.level)||round.level<1||round.level>3||moves.length>50)throw Error("无效难度或抓取数");
  for(const move of moves){
    if(!Number.isInteger(move.at)||!Number.isInteger(move.column)||move.at<0||move.at>=PIXEL_DURATION||
        move.column<0||move.column>8||move.at-previous<1200||
        move.at-Math.max(0,previous+1000)<Math.abs(position-move.column)*100)throw Error("无效抓取");
    previous=move.at;position=move.column;
    for(const [lane,delay] of delays.entries()){
      const at=move.at+delay;
      if(at>PIXEL_DURATION)break;
      const item=conveyor(round,lane,at).find(g=>Math.abs(g.x-move.column*120)<=48&&!taken.has(g.id));
      if(!item)continue;
      taken.add(item.id);catches.push({...item,at});
      score+=Math.trunc(points[item.tier]!*(round.level+1)/2);
      break;
    }
  }
  return {score:Math.max(0,score),taken,catches};
}

const path="stage_/blockCatch/";
export const pixelWindows:Windows={
  intro:"dialog/blockCatch/mq_dialog@zz",result:"dialog/blockCatchResult/mq_dialog@zz",
  stage:path+"stage_window@zz",crane:path+"crane",line:path+"line",score:path+"scoreBoard",
  ...Object.fromEntries(names.map(t=>["block"+t,path+"block"+t])),
};

export function pixelGame(round:PixelRound,now:()=>number,render:()=>void,
  finish:(moves:PixelMove[])=>Promise<void>,exit:()=>void){
  let moves:PixelMove[]=[];
  const storage="kart.pixel.belts."+round.key;
  try {
    const saved=JSON.parse(sessionStorage.getItem(storage)??"[]");
    if(Array.isArray(saved)){replayPixel(round,saved);moves=saved}
  }catch{/* No local recovery in private browsing. */}
  let frame=0,closing=false,submitting=false,nextRetry=0;
  let column=moves.at(-1)?.column??4,grabAt=moves.at(-1)?.at??-1200,moveAt=-100;
  let result=replayPixel(round,moves);
  const elapsed=()=>Math.floor(now()-round.start);
  function move(direction:number){
    const ms=elapsed();
    if(ms<0||ms>=PIXEL_DURATION||ms<grabAt+1000||ms-moveAt<100)return;
    if(direction){
      column=Math.max(0,Math.min(8,column+direction));moveAt=ms;
    }else if(ms-grabAt>=1200){
      const next={at:ms,column};
      try{result=replayPixel(round,[...moves,next])}catch{return}
      grabAt=ms;moves.push(next);
      try{sessionStorage.setItem(storage,JSON.stringify(moves))}catch{/* Optional. */}
    }
  }
  const key=(e:KeyboardEvent)=>{
    if(!["ArrowLeft","ArrowRight","ArrowDown"," "].includes(e.key))return;
    e.preventDefault();move(e.key==="ArrowLeft"?-1:e.key==="ArrowRight"?1:0);
  };
  async function send(){
    submitting=true;
    try{
      await finish(moves);
      try{sessionStorage.removeItem(storage)}catch{/* Optional. */}
    }catch{
      nextRetry=elapsed()+4000;submitting=false;
    }
  }
  function loop(){
    if(closing)return;
    render();
    if(!submitting&&elapsed()>=Math.max(nextRetry,PIXEL_DURATION+200))void send();
    if(!closing)frame=requestAnimationFrame(loop);
  }
  frame=requestAnimationFrame(loop);
  function paint(u:Original){
    const ms=elapsed(),time=Math.min(PIXEL_DURATION,Math.max(0,ms));
    const fever=time>=PIXEL_DURATION-10000;
    const caught=result.catches.filter(g=>g.at<=time);
    const last=caught.at(-1),delta=time-grabAt;
    const score=Math.max(0,caught.reduce((s,c)=>s+Math.trunc(points[c.tier]!*(round.level+1)/2),0));
    const pickup=last&&last.at>grabAt&&last.at<=time?last:undefined;
    const contact=pickup?pickup.at-grabAt:675;
    const drop=delta<0||delta>=1000?0:delta<=contact?delta:Math.round(contact*(1000-delta)/(1000-contact));
    const stage=u.c.layout(named(u.root("stage"),"inner"),{x:0,y:0,width:1600,height:900});
    u.draw("stage",{
      visible:(_n,k)=>k.startsWith("manager_")?k==="manager_0"+(delta<1000&&pickup?pickup.tier?2:3:1):undefined,
      image:(_n,k)=>{
        if(k.startsWith("manager_"))return u.c.texture(k.replace("manager","공장장"));
        if(k==="bg"&&fever)return u.c.texture("블록캐치bg_fever");
        if(k==="bg2")return u.c.texture("선물기계"+(fever?"_fever":""));
      },
      after:(_n,k,r)=>{
        const lane=/^line(\d)Pos$/.exec(k);
        if(!lane)return;
        const index=Number(lane[1]);
        const rail={...r,x:stage.x+192};
        u.clip(rail,()=>{
          const x=Math.floor(time*(105+round.level*25+index*18)/1000)%rail.width;
          const start=index===1?x-rail.width:-x;
          for(const dx of [start,start+rail.width])u.image("rail",offset(rail,dx,0));
        });
        u.clip(offset(rail,0,-88,rail.width,96),()=>{
          for(const g of conveyor(round,index,time)){
            if(caught.some(c=>c.id===g.id))continue;
            const id="block"+names[g.tier];
            const block=u.root(id);
            const size=u.c.layout(block,rail);
            const rect=offset(rail,60+g.x-size.width/2,-size.height+4,size.width,size.height);
            for(const part of block.children)u.draw(id,{},rect,part);
          }
        });
      },
      button:(_n,k)=>k==="goBackButton"?btn("退出",exit):undefined,
    });
    const crane=offset(stage,168+column*120,50+drop,148,159);
    u.image("크레인줄",offset(crane,109,-crane.y,7,crane.y+2),"crane");
    const pose=pickup&&delta<1000?"catch"+names[pickup.tier]:"basic";
    u.draw("crane",{visible:(_n,k)=>k===pose?true:undefined},crane,named(u.root("crane"),pose));
    u.draw("score",{
      label:(_n,k)=>{
        if(k==="secTimer")return String(Math.ceil((PIXEL_DURATION-time)/1000)).padStart(2,"0");
        if(k==="curScore")return String(score).padStart(4,"0");
        if(k.startsWith("catched"))return String(caught.filter(g=>"catched"+names[g.tier]===k).length).padStart(2,"0");
      },
      draw:(n,k,r)=>{
        if(k!=="secTimer"||!fever)return;
        const timer={...n,attributes:n.attributes.map(a=>a.name==="texture"?{...a,value:"남은시간_02"}:a)};
        u.digits(timer,String(Math.ceil((PIXEL_DURATION-time)/1000)).padStart(2,"0"),r);
        return true;
      },
    },stage);
    if(ms<0||time>=50000&&time<51500)u.image(ms<0?"게임시작@zz":"피버타임@zz",offset(stage,444,306,512,128),"stage");
    for(const [i,label] of ["左移","抓取","右移"].entries())
      u.c.addButton("claw"+i,offset(stage,1400*i/3,90,1400/3,810),label,()=>move(i-1));
  }
  return {key,paint,dispose(){closing=true;cancelAnimationFrame(frame)}};
}
