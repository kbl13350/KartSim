#!/bin/zsh
# Photographs the parts of the web client's shop and gift windows for tools/webui.py, each by itself and without words.
#   tools/webui/shop.sh <folder for the pictures> [goods|buying|give|box]…
# Needs the web client at PAGE and a browser profile (PROFILE, a name in .work; a new one gets a new account) that is logged in with batteries, 红羊车 迅 not owned and the free coupons of the day not taken;
# "goods" and "buying" buy and take nothing.
set -e
here=${0:a:h}; out=${1:a}; shift
export INJECT=$here/shop.js SCALE=2 LIMIT=${LIMIT:-260} OUT=$out PROFILE=${PROFILE:-web-shop-plates}
mkdir -p ${here:h:h}/.work && cd ${here:h:h}/.work
first=(wait:9 click:800,751 wait:1 click:800,751 wait:1 click:310,688 wait:0.5)     # the pop-ups of the start
shop=(click:852,867 wait:7)
take() { node $here/capture.mjs $first "$@"; }
words=0,0,1600,900,text
all="js:only('')"

states() { local name=$1 place=$2; print -l "plate:$name,$place" "look:$name,$place"; }                      # at rest, under the mouse, pressed
button() { print -l "js:only('$2','${4:-}',${5:-1})"; states $1 $3; }
off() { print -l "js:document.querySelector('$2').disabled=true;1" "plate:$1-off,$3" "js:document.querySelector('$2').disabled=false;1"; }

goods() {
  local live='.ks-shop-art,.ks-shop-mark,.ks-shop-mark-label,[data-name=price],[data-name=preprice],[data-name=discprice],[data-name=discount],[data-name=detailBtn],.ks-card-action,[data-name=selected]'
  local place=748,242,193,163 one="js:window.card=document.querySelector('.ks-shop-card');card.id='card';1"
  card() { print -l $one "js:only('#card','$live')" "plate:shop-card-$1,$place" "js:card.dataset.active='true';only('#card','$live,[data-name=priceType]')" "plate:shop-card-$1-over,$place" \
    "js:card.dataset.pressed='true';1" "plate:shop-card-$1-down,$place" "js:card.dataset.owned='forever';1" "plate:shop-card-$1-owned-over,$place" "js:card.dataset.active='false';delete card.dataset.pressed;only('#card','$live')" "plate:shop-card-$1-owned,$place" "js:card.dataset.owned='no';only('')"; }
  look_for() { print -l "js:document.querySelector('[data-name=searchEdit] input').select();1" "type:$1" wait:1.5; }
  take js:window.sheer=1 $shop \
    "js:only('[data-name=shopItems]','.ks-shop-card,.ks-shop-scroll-thumb,[data-name=searchBtn],.ks-shop-tab,.ks-shop-subtab')" plate:shop-items,728,166,628,580 \
    "js:only('[data-name=recommand]')" plate:shop-tab-on,730,170,71,30 "js:only('.ks-shop-subtab[aria-selected=true]')" plate:shop-sub-on,730,200,71,31 \
    ${(f)"$(button shop-tab '[data-name=kartBody]' 799,170,72,30 '' 0; button shop-sub '.ks-shop-subtab:not([aria-selected=true])' 798,200,72,31 '' 0
      button shop-free '[data-name=shopGCoinCharge]' 241,166,228,58; off shop-free '.ks-bml:not([hidden])[data-name=shopGCoinCharge]' 241,166,228,58
      button shop-coupon '[data-name=shopCoupon]' 473,166,228,58; button shop-reset '[data-name=reset]' 419,702,137,44
      button shop-gacha '[data-name=gachaOpenResult]' 1219,124,137,36; button shop-search '[data-name=searchBtn]' 1295,200,53,22; print -l $all; card coupon
      button shop-buy '#card [data-name=buy]' 754,370,90,30; off shop-buy '#card [data-name=buy]' 754,370,90,30
      button shop-gift '#card [data-name=giveGift]' 844,370,90,30; off shop-gift '#card [data-name=giveGift]' 844,370,90,30
      button shop-i '#card [data-name=detailBtn]' 914,252,17,17)"} \
    "js:card.querySelector('[data-name=selected]').hidden=false;only('#card [data-name=selected]')" plate:shop-check,905,274,36,34 "js:card.querySelector('[data-name=selected]').hidden=true;only('')" \
    click:922,260 wait:.6 "js:only('.ks-shop-tooltip','[data-name=stocks],[data-name=itemDesc],[data-name=itemEffect],.ks-shop-tip-owned,.ks-shop-art,.ks-shop-tooltip>.ks-text',1)" plate:shop-tip,493,242,252,222 $all click:922,260 \
    click:973,185 wait:.3 "js:only('.ks-shop-toast','.ks-shop-toast span')" plate:shop-toast,824,433,436,46 $all wait:2.5 \
    click:1321,211 wait:.6 "js:only('[data-name=searchEdit]')" plate:shop-field,1221,219,127,21 "js:only('[data-name=searchEdit],[data-name=searchEditTooltip]','',1)" wait:.3 plate:shop-hint,1150,184,127,35 $all \
    ${(f)"$(look_for '爆烈 C1'; card lucci; look_for 日影; card koin)"}
}

buying() {
  local box=.ks-shop-dialog
  take js:window.sheer=1 $shop move:844,330 wait:.6 click:799,384 wait:1.5 \
    "js:only('$box','.ks-shop-preview,.ks-shop-art-icon,.ks-shop-art-kind,[data-name=itemName] .ks-text,[data-name=cmbStock],[data-name=cashPanel] .ks-text,[data-name=lblAskBuy],[data-name=freeBatteryGuide],.ks-shop-dialog-message,[data-name=okButton],[data-name=cancelButton],[data-name=closeButton]',1)" plate:shop-box,580,254,440,391 \
    ${(f)"$(button shop-ok "$box [data-name=okButton]" 682,583,112,37 .ks-text; off shop-ok "$box [data-name=okButton]" 682,583,112,37
      button shop-cancel "$box [data-name=cancelButton]" 807,583,112,37; off shop-cancel "$box [data-name=cancelButton]" 807,583,112,37
      button shop-close "$box [data-name=closeButton]" 987,262,24,24; off shop-close "$box [data-name=closeButton]" 987,262,24,24
      print -l "js:document.querySelectorAll('$box [data-name=cmbStock], $box [data-name=cmbStock] *').forEach(one=>one.style.color='transparent');1"
      button shop-combo "$box [data-name=cmbStock]" 804,392,192,24; off shop-combo "$box [data-name=cmbStock]" 804,392,192,24)"} \
    $all click:900,404 wait:.5 "js:only('.ks-shop-combo-list','.ks-shop-combo-option')" plate:shop-list,804,414,192,50 "js:only('.ks-shop-combo-option[aria-selected=true]')" plate:shop-list-on,809,419,182,20 $all
}

give() {
  local bare="hide:$words;590,146,760,298,all" away=(move:20,20 wait:.5 "js:upper()")
  take js:window.madeUp=1 js:window.sheer=1 $shop move:844,330 wait:.6 click:889,384 wait:4 \
    $bare $away plate:shop-give,540,92,520,716 ${(f)"$(states shop-give-ok 734,745,132,42; states shop-give-no 592,745,132,42; states shop-give-close 1026,102,26,26
      states shop-pick 806,258,228,26; states shop-friend 566,527,468,26)"} \
    $all hide: click:900,271 wait:.6 $bare move:901,317 wait:.4 "js:upper()" plate:shop-row-over,812,312,216,22 plate:shop-row,812,290,216,22 plate:shop-list-give,806,284,228,56 $all hide: key:Escape wait:.4 \
    click:700,510 wait:.3 "type:送礼的人" click:800,766 wait:1 "hide:$words;590,252,760,404,all" $away plate:shop-sure,540,190,520,520 \
    $all js:window.hold=1 "js:push('确定')" wait:.8 move:21,21 wait:.5 "js:upper()" plate:shop-give-ok-off,663,639,132,42 plate:shop-give-no-off,805,639,132,42 plate:shop-give-close-off,1026,208,26,26
}

box() {
  local x y gifts= log= away=(move:20,20 wait:.5 "js:upper()") open=("js:soon('礼物盒')" wait:5)
  for x in 323 807; do
    for y in 326 418 510 602; do gifts+=";$x,$y,$((x + 82)),$((y + 76)),all"; done
    for y in 326 408 490 572 654; do log+=";$x,$y,$((x + 82)),$((y + 66)),all"; done
  done
  take "js:window.madeUp='empty'" js:window.sheer=1 $open hide:$words $away plate:shop-gifts,300,157,1000,588 ${(f)"$(states shop-gifts-close 1268,163,26,26)"} \
    plate:shop-page-prev-off,447,700,294,24 plate:shop-page-next-off,857,700,294,24 plate:shop-gifts-tab-on,318,286,483,30 ${(f)"$(states shop-gifts-tab 801,286,483,30)"} \
    $all hide: js:window.madeUp=1 click:1281,176 wait:1 $open hide:$words$gifts $away plate:shop-gift-card,318,321,478,86 \
    ${(f)"$(states shop-page-next 857,700,294,24; states shop-take 1192,356,78,46; states shop-bin 760,330,26,26)"} \
    $all hide: "js:push('下一页',1)" click:1003,712 wait:1.5 hide:$words$gifts $away ${(f)"$(states shop-page-prev 447,700,294,24)"} \
    $all hide: click:1040,301 wait:.8 hide:$words$log $away plate:shop-log-card,318,321,478,76 ${(f)"$(states shop-unlog 767,328,22,24)"} \
    $all hide: click:560,301 wait:.8 click:773,343 wait:2 hide:$words $away plate:shop-ask,572,319,456,262 \
    $all hide:$words$gifts move:22,20 "js:upper(2)" plate:shop-take-off,1192,356,78,46 plate:shop-bin-off,1244,330,26,26 plate:shop-gifts-tabs-off,318,286,966,30 \
    $all hide: click:871,543 wait:1 hide:$words click:747,379 wait:.8 \
    "js:[...document.querySelectorAll('body *')].filter(one=>getComputedStyle(one).zIndex==='10001').at(-1).id='banner';only('#banner','',1)" plate:shop-banner,476,116,648,70 \
    $all hide: click:1040,301 wait:.8 js:window.hold=1 click:1262,340 wait:.8 hide:$words move:22,21 wait:.5 "js:upper()" plate:shop-unlog-off,767,328,22,24
}

for part in ${@:-goods buying give box}; do $part; done
