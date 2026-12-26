# web_show.sh <track> <steps…>: the web client's time attack on this track, from GO on with capture.mjs's steps; to compare with
# -dev-tour-put of Online/DevTrackShow.cs. web_show.js puts the kart and writes what goes on into the corner of the pictures:
#   sh web_show.sh ice_R01 'js:__put("warp",0)' down:ArrowUp film:warp,7 up:ArrowUp        (also "event", "trap"; metres before it, m/s)
# Pictures in $OUT (./web_show/<track>); the browser's profile, with an account made for the tests, in the current folder.
HERE=$(cd "$(dirname "$0")" && pwd); T=$1; shift
B='js:(async()=>{for(let i=0;i<400&&!document.querySelector(".multiplayer-loading-board");i++)await new Promise(r=>setTimeout(r,20))})()'
E='js:(async()=>{for(let i=0;i<900&&document.querySelector(".multiplayer-loading-board");i++)await new Promise(r=>setTimeout(r,100))})()'
G='js:(async()=>{for(let i=0;i<900&&!(globalThis.__race?.session.lifecycle.phase===2);i++)await new Promise(r=>setTimeout(r,100));return "racing"})()'
# CARD=750,250 for the second of the tracks found. Past the season's pop-ups, 单人游戏, 计时赛, 选择赛道, the track, 开始.
PAGE=$HERE/web_show.js PROFILE=${PROFILE:-web-show} OUT=${OUT:-web_show/$T} LIMIT=${LIMIT:-270} node "$HERE/../../tools/webui/capture.mjs" \
 wait:13 click:800,751 wait:1.5 click:800,751 wait:1 click:305,689 wait:1 click:644,866 wait:2 click:820,330 wait:1.5 click:264,276 wait:14 \
 click:1324,786 wait:3 click:1350,111 wait:.3 type:$T key:Enter wait:1.2 click:${CARD:-458,250} wait:.4 click:721,819 wait:5 click:1324,642 "$B" "$E" "$G" "$@"
