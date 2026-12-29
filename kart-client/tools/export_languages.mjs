// node tools/export_languages.mjs [output.json] (Node 22.18+)
// Only labels travel to Unity. Never translate protocol keys, IDs or player input.
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { dirname, join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const project = resolve(import.meta.dirname, "..");
const client = resolve(process.env.KART_GAME_CLIENT || join(project, "../client"));
const root = pathToFileURL(join(client, "src/i18n/"));
const load = name => import(new URL(name + ".ts", root));

// Read the same TypeScript modules as the web client, including its spread
// order, regional variants and chapter imports. Only this exporter needs
// access to the private lookup of locale.ts.
const locale = new URL("locale.ts", root);
registerHooks({
  resolve(name, context, next) {
    if (name.startsWith(".") && !/\.\w+$/.test(name)) name += ".ts";
    if (name.endsWith(".json")) return { ...next(name, context), importAttributes: { type: "json" } };
    return next(name, context);
  },
  load(url, context, next) {
    if (url !== locale.href) return next(url, context);
    return { format: "module-typescript", shortCircuit: true,
      source: readFileSync(locale, "utf8") + "\nexport { translations };\n" };
  },
});

const rows = Object.create(null);
function add(source, en, ko) {
  if (![source, en, ko].every(s => typeof s === "string" && s.trim())) throw Error("Incomplete translation for " + source);
  // Convert the web placeholders to C# argument indices in source order,
  // preserving changes of word order in both translations.
  const slots = source.match(/\{\w+\}/g) ?? [];
  const keys = [...new Set(slots)];
  // A template needs an anchor and a delimiter between each pair of slots.
  if (slots.length !== keys.length || keys.length && (!/\p{Script=Han}/u.test(source) || source.includes("}{"))) return;
  const number = s => {
    const used = new Set(s.match(/\{\w+\}/g));
    if (used.size !== keys.length || keys.some(key => !used.has(key))) throw Error("Mismatched placeholders: " + source);
    return s.replace(/\{\w+\}/g, name => `{${keys.indexOf(name)}}`);
  };
  rows[number(source)] = [number(en), number(ko)];
}

function merge(catalog) {
  for (const [source, [en, ko, corrected]] of Object.entries(catalog)) {
    add(source, en, ko);
    if (corrected) add(corrected, en, ko);
  }
}

// Prioritize short interface copy over similarly named characters or items.
const catalog = name => load("catalogs/" + name);
const { storyDialogueLoaders } = await catalog("story-dialogue/index");
for (const chapter of Object.values(storyDialogueLoaders)) merge(await chapter());
merge((await catalog("story-speakers")).storySpeakers);
merge((await catalog("story-menu")).storyMenuTranslations);
merge((await catalog("city-ambient-dialogue")).cityAmbientDialogueTranslations);
merge((await catalog("city-dialogue")).cityDialogueTranslations);
merge((await catalog("city-content-names")).cityContentNames);
const { itemNameTranslations, itemChineseNameOverrides } = await catalog("item-names");
merge(itemNameTranslations);
for (const [source, corrected] of Object.entries(itemChineseNameOverrides)) add(corrected, ...itemNameTranslations[source]);
for (const [cn, en, ko] of Object.values((await catalog("race-item-names")).raceItemNames)) add(cn, en, ko);
for (const [cn, en, ko] of Object.values((await catalog("tracks")).trackNames)) {
  add(cn, en, ko);
  add("[反]" + cn, "[Reverse] " + en, "[역방향] " + ko);
}
// Imported courses use Traditional Chinese labels. Keep distinct variants
// (classic, night, regional, etc.) even when they share a base track ID.
merge(JSON.parse(readFileSync(join(import.meta.dirname, "language_tracks.json"), "utf8")));
const { trackDisplayTitle } = await load("../resources/track-names");
const { TAIWAN_TRACKS } = await load("../resources/taiwan-tracks");
for (const { id, title } of TAIWAN_TRACKS) {
  if (rows[title]) continue;
  const en = trackDisplayTitle(id, null, "en");
  if (en) {
    add(title, en, trackDisplayTitle(id, null, "ko"));
    continue;
  }
  const reverse = /^\[(反|R)\]/.test(title);
  const suffix = title.match(/ \(\w+\)$/)?.[0] ?? "";
  const base = title.replace(/^\[(反|R)\]/, "").replace(/ \(\w+\)$/, "");
  if (rows[base]) add(title, (reverse ? "[Reverse] " : "") + rows[base][0] + suffix,
    (reverse ? "[역방향] " : "") + rows[base][1] + suffix);
}
// Data-only supplements follow a deterministic override order. Keep the
// dedicated Unity UI labels last so they still fit the actual controls.
const extras = join(import.meta.dirname, "locale");
if (existsSync(extras)) {
  for (const file of readdirSync(extras).filter(name => name.endsWith(".json")).sort()) {
    const supplement = JSON.parse(readFileSync(join(extras, file), "utf8"));
    for (const [source, pair] of Object.entries(supplement)) {
      if (!Array.isArray(pair) || pair.length !== 2) throw Error(`Invalid language row in ${file}: ${source}`);
      add(source, pair[0], pair[1]);
    }
  }
}
merge((await load("locale")).translations);
// Broad web action patterns also match unrelated notifications and would
// swallow part of their text, e.g. the action in 已装备 {0}.
delete rows["已{0} {1}"];
delete rows["正在{0} {1}…"];
const uiLabels = new Set();
for (const file of ["languages.json", "languages_messages.json"]) {
  const ui = JSON.parse(readFileSync(join(import.meta.dirname, file), "utf8"));
  merge(ui);
  for (const key of Object.keys(ui)) uiLabels.add(key);
}

// These exact variants are built from catalog labels in the Unity UI. A
// generic prefix/suffix template must not swallow the translated label.
function alias(key, pair) {
  if (!rows[key]) add(key, ...pair);
}
function sub(key, text) {
  alias(key.replace("{0}", text), rows[key].map((v, n) => v.replace("{0}", rows[text][n])));
}

for (const prefix of ["个人", "组队"]) {
  for (const mode of ["抓地", "幽灵", "挡人", "巨人", "RP", "RP竞速", "RP道具", "道具", "乱斗", "勇者", "死斗"]) {
    const key = prefix + mode;
    alias(key, rows[prefix].map((v, n) => v + " " + (rows[mode]?.[n] ?? mode)));
    alias(key + "无限", rows[key].map((v, n) => v + " " + rows["无限"][n]));
  }
}
// DesktopLobby trims '赛' from the current mode and removes spaces from notes.
for (const mode of ["个人竞速等级赛", "个人道具等级赛", "勇者组队竞速赛", "组队地板赛", "组队夺旗赛",
  "个人夺旗赛", "个人加速赛", "双人模式 竞速赛", "双人模式 道具赛", "组队竞速赛"]) {
  if (rows[mode]) alias(mode.slice(0, -1), rows[mode]);
}
for (const [a, b] of ["五日", "四日", "二六", "三日", "一六"]) {
  const key = "轮换模式 · 周" + a + " / 周" + b;
  alias(key, rows["轮换模式"].map((v, n) => v + " · " + rows["周" + a][n] + " / " + rows["周" + b][n]));
  alias(key.replace(" · ", "·"), rows[key]);
  sub("{0}·开放中", key.replace(" · ", "·"));
}
for (const key of ["8 人匹配 · 赛季排名", "随机赛车和飞宠 · 13 张图", "随机赛车和装备 · 10 张图",
  "四人以上 · 两队相向竞速", "8人 · 红蓝4对4撞落计分", "开放世界 · 自由驾驶"]) {
  alias(key.replace(" · ", "·"), rows[key]);
}
for (const team of ["红队", "蓝队", "绿队", "黄队"]) {
  sub("{0}胜利！", team);
  sub("{0} 胜", team);
}
for (const tier of ["青铜", "黄铜", "白银", "黄金", "铂金", "钻石", "大师"]) {
  for (let step = 1; step <= 5; step++) {
    const pair = rows[tier].map(v => v + " " + step);
    alias(tier + step, pair);
    alias(tier + " " + step, pair);
  }
}
for (const pass of ["普通通行证", "豪华通行证", "特殊通行证"]) {
  for (const pattern of ["兑换{0}", "{0}奖励", "{0}兑换券 ×1", "{0}已激活！|请领取奖励！", "{0}已激活！\n请领取奖励！"]) {
    sub(pattern, pass);
  }
}

// Mobile controls use a line break or a single line for the same prompt.
// Restrict aliases to short UI messages, not item descriptions and dialogue.
for (const key of uiLabels) {
  if (!rows[key] || !key.includes("|")) continue;
  for (const joiner of ["\n", ""]) {
    const alternate = key.replaceAll("|", joiner);
    if (alternate.trim()) alias(alternate, rows[key].map(v => v.replaceAll("|", joiner || " ")));
  }
}
// Some legacy labels are formatted before reaching Text. Keep the original
// for callers that translate before formatting, plus a whole-label template
// for already substituted values. Respect numbered and reordered arguments.
function formatted(message) {
  let index = 0;
  return message.replace(/%(?:(\d+)![ds]!|[ds])/g, (_, number) => "{" + (number ? Number(number) - 1 : index++) + "}");
}
for (const [key, pair] of Object.entries(rows)) {
  if (key.includes("{") || !key.includes("%")) continue;
  const source = formatted(key);
  if (source === key || !/\p{Script=Han}/u.test(source)) continue;
  const translations = pair.map(formatted);
  const args = value => (value.match(/\{\d+\}/g) ?? []).sort().join(",");
  if (translations.some(value => args(value) !== args(source))) continue;
  alias(source, translations);
  // LotteryWords.Fill and SeasonBook.Plain strip these tags.
  if (source.includes("[color:")) {
    const plain = value => value.replace(/\[\/?color[^\]]*\]/g, "");
    if (plain(source).trim()) alias(plain(source), translations.map(plain));
  }
}

// The language picker always lists each language by its own name.
for (const label of ["中文", "English", "한국어"]) delete rows[label];

const output = resolve(process.argv[2] || join(project, "Game/languages.json"));
mkdirSync(dirname(output), { recursive: true });
writeFileSync(output, JSON.stringify(rows));
console.log(`${Object.keys(rows).length} English/Korean labels written to ${output}`);
