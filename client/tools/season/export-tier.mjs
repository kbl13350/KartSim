// node --import tsx tools/season/export-tier.mjs [--check]
import fs from "node:fs";
import { formatDocument } from "../economy-export/canonical.mjs";
import { source, fields as a, rows, root, period, write } from "./source.mjs";
import { itemTrackCatalog } from "../../src/resources/track-catalog.ts";
import { findTrackChoice } from "../../src/resources/track-duplicates.ts";

const { library, read, stock } = await source();
const table = await read("TierMatching/TierMatching.bml");
const data = await read("TierMatching/TierMatchingData.bml");
const reward = await read("TierMatching/TierMatchingRewardList.bml");
const groups = await read("/track_/common/randomTrack@cn.bml");
const channels = rows(rows(await read("content/channel.xml"), "Multiplay")[0], "Channel");
const itemMap = JSON.parse(
  fs.readFileSync(root + "server-go/internal/game/itemmode/itemmode.json", "utf8"),
).tracks;
const pick = (parent, name) => rows(parent, name)[0];
const find = (tag, id) => rows(reward, tag).find((n) => a(n).rewardId === id);
const rewards = {};
const grant = (id) => {
  if (!+id) throw Error("empty reward");
  rewards[id] ??= stock(id);
  return +id;
};
const games = {};
const prizes = {};
const seasons = rows(table, "TierMatching")
  .filter((n) => +a(n).seasonId >= 80)
  .map((node) => {
    const info = a(node),
      channel = info.channelCat;
    const id = +info.seasonId,
      speed = info.gameType === "SpeedIndi";
    const mode = speed ? "tierSpeed" : "tierItem";
    const c = a(channels.find((n) => a(n).name === channel));
    const fromTo = period(info.openDateTime),
      window = period(c.openPeriod);
    if (
      +c.createSpeed !== 7 ||
      +c.gameType !== (speed ? 1 : 2) ||
      info.openTime !== "10:00~23:59" ||
      +info.startUserCount !== 8 ||
      window.from > fromTo.from ||
      window.until < fromTo.until
    )
      throw Error("Tier channel mismatch " + id);
    games[mode] = { channel, name: info.name, levels: [] };
    const levels = find("RewardList", info.rewardId).children.map((n) => ({
      grade: +a(n).grade,
      stock: grant(a(n).stockId),
      reach: grant(a(n).achieveStockId),
    }));
    const ranks = find("RankRewardList", info.rankRewardId).children.map((n) => ({
      rank: +a(n).rank,
      stock: grant(a(n).stockId),
    }));
    prizes[id] = { levels, ranks };
    return {
      id,
      previous: +info.prevSeasonId,
      mode,
      ...fromTo,
      dailyHour: 10,
      reward: period(info.rewardDateTime),
      period: period(info.seasonDateTime),
    };
  });
for (const [mode, rule] of Object.entries(games)) {
  const item = mode === "tierItem";
  const catalog = item ? await itemTrackCatalog(library) : await library.timeAttackTrackCatalog();
  const missing = new Set();
  for (const n of groups.children) {
    const f = a(n);
    if (f.randomType !== "tierMatching" || f.gameType !== (item ? "item" : "speed")) continue;
    const tracks = rows(n, "track").map((t) => a(t).id);
    for (const id of tracks)
      if (!findTrackChoice(catalog, id) || (item && !itemMap.some((t) => t.id === id && t.cubes > 0)))
        missing.add(id);
    rule.levels[+f.level - 1] = tracks;
  }
  console.log(
    mode,
    rule.levels.map((s) => s.length),
    new Set(rule.levels.flat()).size,
  );
  if (missing.size) throw Error("Missing tier tracks: " + [...missing]);
}
const match = pick(data, "MatchInfoList");
const calc = pick(data, "MPCalcInfo"),
  indi = pick(data, "MPCalcInfoIndi");
const numeric = (n) => Object.fromEntries(Object.entries(a(n)).map(([k, v]) => [k, +v]));
const formula = Object.fromEntries([...calc.children, ...indi.children].map((n) => [n.name, numeric(n)]));
// Keep fractional outcomes as integer half-points in the canonical format.
formula.S = Object.fromEntries(Object.entries(formula.S).map(([key, v]) => [key, v * 2]));
formula.S.scale = 2;
const settings = {
  seasons,
  games,
  groups: match.children.map(numeric),
  tick: +a(match).matchLevelTick,
  grades: pick(data, "TierList").children.map(numeric),
  classes: pick(data, "TierMatchingGrade").children.map((n) => +a(n).minValue),
  obstacle: numeric({
    attributes: pick(table, "AbuseObstacle").attributes.filter((x) => x.name !== "enable"),
  }),
  excludedKarts: rows(table, "mpLimitKart").map((n) => +a(n).id),
  formula,
};
const { text } = formatDocument(settings);
for (const file of ["server-go/internal/shared/competition/tier.json", "client/src/multiplayer/tier.json"]) {
  if (process.argv.includes("--check")) {
    if (fs.readFileSync(root + file, "utf8") !== text) throw Error(file + " out of date");
  } else fs.writeFileSync(root + file, text);
}
write("tier", { prizes, rewards });
