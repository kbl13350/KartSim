#!/bin/zsh
# Photographs the windows of the home page (快速进入设置, 账号信息, 资源下载) into .work/plates for tools/webui_home.py: twice the size, but every pixel of their frames as four equal ones, so that they are drawn in whole pixels at 1600x900.
# Needs the web client at SITE and a browser profile (PROFILE, a name in .work) that has seen the film of the season and has downloaded 比赛通用 there. The message boxes (home-ask, home-note) keep their photographs and get buttons from here.
set -e
here=${0:a:h}; root=${here:h:h}; plates=$root/.work/plates
export SCALE=2 LIMIT=${LIMIT:-200} OUT=$plates PROFILE=${PROFILE:-web-windows}
mkdir -p $plates && cd $root/.work
start=(wait:9 click:800,751 wait:1.2 click:800,751 wait:1.2 click:305,688 wait:.6 click:294,678 wait:.5
  'js:(()=>{const P=CanvasRenderingContext2D.prototype,draw=P.drawImage,flag=Object.getOwnPropertyDescriptor(P,"imageSmoothingEnabled");P.drawImage=function(...a){const from=a.length>5?a[3]:a[0].width,to=a.length>5?a[7]:a[3]??from,on=flag.get.call(this);if(Math.abs(to*this.getTransform().a/from)>=1.9)flag.set.call(this,false);try{return draw.apply(this,a)}finally{flag.set.call(this,on)}}})()')
quick=(click:119,290 wait:2 move:800,20 wait:.4)
node $here/capture.mjs $start $quick plate:home-quickset,560,170,480,562 plate:home-quickset-off,560,170,480,562 look:home-quick-ok,664,668,132,40 look:home-quick-default,804,668,132,40 key:Escape wait:.6 \
  click:85,20 wait:2 move:800,20 wait:.4 plate:home-account,530,221,540,460 move:870,637 wait:.4 plate:home-account-idle,530,221,540,460 look:home-acc-name,882,532,132,30 look:home-acc-close,664,617,132,40 look:home-acc-out,804,617,132,40
# From here on without words.
node $here/capture.mjs $start 'js:(()=>{for(const n of["fillText","strokeText"])CanvasRenderingContext2D.prototype[n]=()=>{}})()' $quick plate:mute-quickset,560,170,480,562 look:mute-ok,664,668,132,40 look:mute-no,804,668,132,40 key:Escape wait:.6 \
  click:1540,20 wait:3 move:800,60 wait:.4 plate:home-fetch-done,410,130,780,640 look:home-fetch-all,974,653,96,28 look:home-fetch-ok,753,725,94,32 look:home-fetch-x,1153,138,30,30 \
  click:590,308 wait:1.5 move:800,60 wait:.4 plate:home-fetch-part,410,130,780,640 look:home-fetch-do,848,386,110,28 look:home-fetch-page,1005,616,70,24 \
  click:590,240 wait:1.5 click:1025,400 wait:1.5 move:800,60 wait:.4 plate:home-fetch-ask,570,340,460,220 look:home-fetch-yes,694,496,100,30
${PYTHON:-python3} - $plates <<'P'
import pathlib, shutil, sys
from PIL import Image
plates = pathlib.Path(sys.argv[1])
with Image.open(plates / "mute-quickset.png") as page: main, second = (page.convert("RGB").crop((x, 996, x + 264, 1078)) for x in (208, 488))
for name, spots in {"ask": ((main, 194, 322), (second, 478, 322)), "note": ((main, 336, 370),)}.items():
    with Image.open(plates / f"home-{name}.png") as window:
        for button, x, y in spots:
            window.paste("white", (x, y, x + 264, y + 83))
            window.paste(button, (x, y))
        window.save(plates / f"home-{name}.png")
for state in ("over", "down"):
    for name, button in {"ask-yes": "ok", "note-ok": "ok", "ask-no": "no"}.items(): shutil.copy(plates / f"mute-{button}-{state}.png", plates / f"home-{name}-{state}.png")
for file in plates.glob("mute-*.png"): file.unlink()
P
