#!/bin/zsh
# Photographs what the web client shows before its lobby, for tools/webui_entry.py: the bars of its start, the pieces of its login windows and the page of a new driver.
#   tools/webui/entry.sh <folder for the pages written down>
# Needs the web client at PAGE and a browser profile (PROFILE, a name in .work) that has seen the film of the season; it registers a new account.
set -e
here=${0:a:h}; root=${here:h:h}; out=${1:a}
export RAW=1 LIMIT=${LIMIT:-400} OUT=$out PROFILE=${PROFILE:-web-entry}
mkdir -p $root/.work $root/.work/plates && cd $root/.work
python=${PYTHON:-python3}
fresh="js:for(const k of Object.keys(localStorage))if(!/intro/.test(k))localStorage.removeItem(k);setTimeout(()=>location.reload(),50);1"
await() { print -r -- "js:new Promise(r=>{const t=setInterval(()=>{if($1){clearInterval(t);setTimeout(()=>r(1),1000)}},50)})"; }
login=$(await "[...document.querySelectorAll('input')].filter(i=>i.type!=='file').length>=2&&document.querySelector('.startup-loading')")
driver=$(await "document.querySelector('.new-rider-dialog:not([hidden])')")
fill="js:(()=>{const r=()=>Math.random().toString(36).slice(2,10),p=r()+r(),v=['kc_'+r(),'新人'+r().slice(0,4),p,p];[...document.querySelectorAll('input')].filter(i=>i.type!=='file').forEach((i,k)=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(i,v[k]);i.dispatchEvent(new Event('input',{bubbles:true}))})})()"
# The empty bars with their edges, a pixel more on every side.
SCALE=2 KEEPART=1 node $here/capture.mjs wait:1 $fresh wait:2 $login \
  "js:document.head.append(Object.assign(document.createElement('style'),{textContent:'.startup-loading,.startup-loading::after{background:none!important}.ks-loading-fill,.ks-download-fill{display:none}canvas,.startup-loading~*{visibility:hidden!important}'}));for(const e of document.body.querySelectorAll('div'))if(getComputedStyle(e).backgroundColor==='rgba(0, 0, 0, 0.45)')e.style.background='none';1" \
  plate:entry-bar,438,750,724,14 plate:entry-bar-small,438,801,724,10
cells=()
for spot in f3-over:457,356 c4-over:436,465 c5-over:484,465 c7-over:532,465; do cells+=(move:${spot#*:} wait:.3 record:entry-${spot%:*}); done
node $here/capture.mjs wait:1 $fresh wait:2 $login record:entry-login click:883,553 wait:.6 $fill click:716,624 $driver wait:3 move:1100,3 wait:.3 record:entry-create \
  move:394,356 wait:.3 record:entry-f2-on-over $cells click:457,356 wait:.4 record:entry-f3-on-over move:394,356 wait:.3 record:entry-f2-over move:1100,3 wait:.3 record:entry-f3-on click:394,356 \
  click:484,465 wait:.3 record:entry-c5-on-over move:436,465 wait:.3 record:entry-c4-over2 move:1100,3 wait:.3 record:entry-c5-on click:532,465 wait:.3 record:entry-c7-on-over move:1100,3 wait:.3 record:entry-c7-on \
  "js:window.fetch=async()=>new Response('{\"error\":\"NICKNAME_TAKEN\"}',{status:409,headers:{'content-type':'application/json'}});1" click:801,730 wait:.4 click:801,730 wait:1 record:entry-refused
$python $root/tools/webui_entry.py $out $root/.work/plates
