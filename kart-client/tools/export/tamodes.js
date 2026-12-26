// What the pages of 赛道对决, 排位计时赛 and the replays need, taken with the web client's own code: ?part=duels&list=a,b gives these
// recordings of the original as they are, ?part=portraits&list=1,2 the pictures of their drivers, ?part=gifts&list=24:1199 pictures of
// things as the web client draws them, ?part=formula the numbers and pictures of 极速方程, ?part=windows the original's windows.
import { loadGame } from "./load.js";
import { itemModelNames } from "@game/menus/item-icons.ts";
import { createItemPictures, SHOP_PREVIEW_CATEGORIES } from "@game/timeattack/shop-preview.ts";
import { writeTrees } from "./trees.js";
import { attribute, ImageCache, mapTree, node, nodeName, withAttributes } from "@game/ui/bml-kit.ts";
import { FORMULA_DIFFICULTIES, FORMULA_GROUPS, FORMULA_PIT_SURFACES, getFormulaNpcTuning } from "@game/formula/formula-data.ts";
import { FORMULA_TRACKS, formulaGhostSources } from "@game/timeattack/ready-formula.ts";

const post = (where, body) => fetch(`/out/${where}`, { method: "POST", body });
const READY = "stage_/timeAttackReady", RANKED = "stage_/rankingTimeAttackReady", CONTEST = "stage_/timeAttackCompetitiveReady", CONTEST2 = "dialog2_/timeAttackCompetitive", REPLAY = "stage_/replay";

async function duels(library, names) {
  const missing = [];
  for (const name of names) {
    const [file] = library.exactCanonicalCandidates(`zeta_/cn/content/timeAttack/ksv/${name}.ksv`);
    if (file) await post(`file/${name}.ksv`, await file.bytes()); else missing.push(name);
  }
  await post("duels", JSON.stringify({ missing }));
}

/** As loadPortrait of ui/ready-missions.ts looks for them: <id>_0 as it is, _1 beaten; some older ones have only their picture of the story. */
async function portraits(library, ids) {
  const story = { 1: "배찌", 3: "디지니", 4: "에띠", 5: "케피", 8: "우니" };
  for (const id of ids) {
    const found = [0, 1].map(pose => library.canonicalCandidates(`${READY}/npc/${id}_${pose}.png`)[0]);
    if (!found[0] && story[id]) found[0] = ["@cn", "@zz", ""].map(kind => library.canonicalCandidates(`stage_/scene/${story[id]}_05${kind}.png`)[0]).find(Boolean);
    for (const pose of [0, 1]) if (found[pose]) await post(`picture/${id}_${pose}`, await found[pose].bytes());
  }
}

/** The release's StateButton as the renderer's ImageButton, as ui/replay-console.ts turns it. */
const pressable = root => mapTree(root, entry => {
  if (entry.name !== "StateButton") return undefined;
  const [x, y] = (attribute(entry, "iconPos") ?? "0 0").split(/\s+/).map(Number), [left, top] = (attribute(entry, "adjust") ?? "0 0").split(/\s+/).map(Number);
  return { ...withAttributes(entry, { iconSet: undefined, iconAlign: undefined, iconPos: undefined, canDisable: undefined, adjust: `${left + x} ${top + y}`, autoLoadImage: attribute(entry, "iconSet").replace(/(@zz)?$/, "_$1") }), name: "ImageButton",
    children: entry.children.map(child => child.name === "Graduation" ? withAttributes(child, { leftTopWH: attribute(child, "leftTopWH").split(/\s+/).map((v, i) => i === 0 ? v - x : i === 1 ? v - y : v).join(" ") }) : child) };
});

/** Only the controls of these names. */
const only = names => root => {
  const found = [], search = one => { if (names.includes(nodeName(one))) found.push({ ...one, children: [] }); one.children.forEach(search); };
  search(root);
  return node("Container", { leftTopWH: "0 0 1600 900" }, found);
};

/** The pictures that ui of the 竞争排位赛 chooses by a grade (timeattack/competitive-windows.ts, badge). */
const GRADES = ["레전드", ...["마스터", "프로", "아마추어", "시니어", "주니어"].flatMap(name => [1, 2, 3, 4, 5].map(step => name + step)), "미참여"];
const BADGES = [...GRADES.flatMap(grade => [`s_경쟁전_등급_${grade}`, `경쟁전_등급_${grade}`, `경쟁전_팝_${grade}`, `경쟁전_등급텍스트M_${grade}@zz`, `경쟁전_등급텍스트L_${grade}@zz`]), "경쟁전_등급텍스트M_진행예정@zz"];

/** A control of that name with all that is in it, on a place of its own. */
const alone = (name, place) => root => { const found = search(root, name); return node("Container", { leftTopWH: "0 0 1600 900" }, [withAttributes(found, place)]); };
const search = (root, name) => nodeName(root) === name ? root : root.children.map(child => search(child, name)).find(Boolean);

async function gifts(library, items) {
  const pictures = createItemPictures(library), names = await itemModelNames(library), signal = new AbortController().signal;
  for (const item of items) {
    const [category, id] = item.split(":").map(Number), canvas = SHOP_PREVIEW_CATEGORIES.has(category) && names.has(item) && await pictures.picture(category, id, names.get(item), signal);
    if (canvas) await post(`picture/t-gift-${category}-${id}`, await new Promise(done => canvas.toBlob(done)));
  }
}

/** Per round its track, drivers and pit lane, and for every difficulty the drivers' numbers at each rank of the player, as native/formula.h takes them. */
async function formula(library) {
  const rounds = FORMULA_TRACKS.map((track, index) => {
    const round = index + 1, group = round === 3 ? 2 : 1, { riders } = FORMULA_GROUPS.find(one => one.id === group), ranks = Array.from({ length: 20 }, (_, rank) => rank + 1);
    return { track, pits: (FORMULA_PIT_SURFACES.find(one => one.trackId === track)?.triangles ?? []).flatMap(({ a, b, c }) => [a, b, c].flatMap(p => [p.x, p.y, p.z])),
      drivers: formulaGhostSources(group).map(({ equipment: e, hideCharacter }) => ({ name: e.playerName, kart: e.kart, paint: e.kartPaint, character: hideCharacter ? -1 : e.character, dye: e.characterColor })),
      levels: FORMULA_DIFFICULTIES.map(({ key }) => ({ tunings: ranks.flatMap(rank => riders.flatMap(rider => { const t = getFormulaNpcTuning(group, rider.id, key, rank, round); return [t.speed, t.accel, ...t.boostIntervalSeconds]; })) })) };
  });
  const images = new ImageCache(library, () => {}), pictures = { tutorial1: ["gui_/windowTemplate", "F1Tuto01@zz"], tutorial2: ["gui_/windowTemplate", "F1Tuto02@zz"], round1: ["stage_/f1GameFinal", "1st@zz"], round2: ["stage_/f1GameFinal", "2nd@zz"], round3: ["stage_/f1GameFinal", "final@zz"],
    gauge: ["stage_/f1Game", "nine_n2o_team"], gaugeBar: ["stage_/f1Game", "nine_n2o_team_bar"], gaugeFull: ["stage_/f1Game", "nine_n2o_team_full"] }, missing = [];
  for (const [name, [folder, file]] of Object.entries(pictures)) {
    const find = () => images.named([folder, "stage_/speedTeamGame", "stage_/common"], file);
    for (let i = 0; i < 100 && !find(); i++) await new Promise(done => setTimeout(done, 30));
    if (find()) await post(`picture/${name}`, await new Promise(done => find().image.toBlob(done))); else missing.push(name);
  }
  await post("formula", JSON.stringify({ rounds, missing }));
}

async function windows(library) {
  const states = name => [1, 2, 3, 4].map(state => name.replace(/(@zz)?$/, `_${state}$1`));
  const contest = [CONTEST, CONTEST2, "stage_/common"], window = (key, bag) => ({ key, bag, folders: contest });
  const data = await writeTrees(library, {
    ready: { key: READY + "/mq_window@zz", bag: "stage_stringBag", folders: ["stage_/common"], more: ["timeAttack_main_slotVsBG1", "timeAttack_main_slotVsBG2", "timeAttack_main_slotVsBG3", "timeAttack_main_iconLevel0", "timeAttack_main_iconLevel1",
      ...[4, 7].map(mode => `timeAttack_main_iconMode${mode}`), ...[0, 1].map(mode => `timeAttack_main_iconBooster${mode}`), ...[1, 2].map(mode => `timeAttack_main_iconGhost${mode}`)] },
    duelRow: { key: READY + "/duelMissionTemplate", bag: "stage_stringBag", folders: ["stage_/common"] },
    ranking: { key: RANKED + "/mq_window@zz", bag: "stage_stringBag", folders: [READY, "stage_/common"] },
    replayMenu: { key: "stage_/mainMenu/mq_window@zz", bag: "stage_stringBag", folders: ["stage_/common", "zeta_/cn/stage/mainMenu", "zeta_/cn_stage/mainMenu", "zeta_cn_stage_/mainMenu", "dialog2_/timeAttackCompetitive"], change: only(["replay_my", "replay_league", "replay_other", "cat_timeAttack", "cat_replay", "prev", "next"]) },
    replayCard: { key: "stage_/mainMenu/replayCard", bag: "stage_stringBag", folders: ["stage_/common"], more: [1, 2, 3, 4].flatMap(state => [`replay_list_0${state}`, `btn_replayDelete_${state}`]) },
    replay: { key: REPLAY + "/mq_window@zz", bag: "stage_stringBag", folders: ["stage_/common", "stage_/common/icon", "gui_/monocoque"], change: pressable, more: ["카메라시야", "progressBar", "progressBar_bg", "progressBar_handle_normal", "progressBar_handle_press", ...states("displayOn@zz"), ...states("displayOff@zz"),
      ...["활성", "비활성"].flatMap(kind => [1, 2].map(state => `선수고정_${kind}_${state}@zz`))] },
    replayFacts: { key: REPLAY + "/screenui", bag: "stage_stringBag", folders: ["stage_/speedIndiGame", "stage_/common", "stage_/common/icon"] },
    replaySpeed: { key: REPLAY + "/tachometer", bag: "stage_stringBag", folders: ["stage_/speedIndiGame", "stage_/common", "stage_/common/icon"], change: root => withAttributes(root, { windowSize: undefined, anchor: undefined, align: undefined, leftTopWH: "1312 648 288 51" }) },
    replayRow: { key: "stage_/speedIndiGame/ranklist_spot_observer", bag: "stage_stringBag", folders: ["stage_/common", REPLAY], more: ["rank_slot_observer2", "내순위표시_2"] },
    contest: { ...window(CONTEST + "/mq_window@zz"), more: [...BADGES, "trackSelect_btn_level_0", "trackSelect_img_levelBG", ...["current", "future", "past"].map(week => `contest_img_weekRankBG_${week}`), ...[1, 2, 3].map(place => `medal_${place}`), ...states("contest_btn_riderReport")] },
    contestResult: { key: "stage_/timeAttack/mq_window@zz", bag: "stage_stringBag", folders: ["stage_/common"], change: alone("competitiveResultPanel", {}), more: [1, 2, 3, 4, 5].map(grade => `resultGrade_${grade}`) }, contestTrack: window(CONTEST + "/trackCard"), contestWeek: window(CONTEST + "/weekCard"),
    contestRanks: window(CONTEST2 + "/competitiveRank@zz"), contestRankRow: window(CONTEST2 + "/rankCard"), contestRewards: window(CONTEST2 + "/competitiveRewardInfo@zz"), contestRewardRow: window(CONTEST2 + "/rewardCard"),
    contestMy: window(CONTEST2 + "/competitiveMyRankInfo"), contestHistory: window(CONTEST2 + "/competitivePastRecordInfo"), contestPastRow: window(CONTEST2 + "/preRankCard"), contestInfo: window(CONTEST2 + "/competitiveSeasonInfo"),
    contestDetail: window(CONTEST2 + "/competitiveWeekInfo"), contestDetailWeek: window(CONTEST2 + "/weekCard", "competitiveMyRankInfo_stringBag"), contestDetailTrack: window(CONTEST2 + "/trackCard@cn", "competitiveWeekInfo_stringBag"), contestAward: window(CONTEST2 + "/competitiveRankReward"),
  }, "t-", ["BigCaptionDialog", "CaptionDialog", "TextButton", "DefaultStaticButton", "DefaultFocusedButton", "GreenBorderLinePanel", "DefaultTooltip"]);
  data.base = Object.fromEntries(Object.entries(data.base).filter(([key]) => /^speedS\d|^(indi|team)Game$/.test(key)));
  await post("windows", JSON.stringify(data));
}

try {
  const query = new URLSearchParams(location.search), { library } = await loadGame(), part = query.get("part"), list = query.get("list")?.split(",");
  if (part === "duels") await duels(library, list); else if (part === "portraits") await portraits(library, list); else if (part === "gifts") await gifts(library, list); else if (part === "formula") await formula(library); else await windows(library);
  await post("done", "");
} catch (error) { await post("error", String(error?.stack ?? error)); }
