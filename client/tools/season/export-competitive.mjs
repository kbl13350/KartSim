// node --import tsx tools/season/export-competitive.mjs [--check]
import { source, fields as a, rows, numbers, period, write } from "./source.mjs";
import { findTrackChoice } from "../../src/resources/track-duplicates.ts";

const { library, read, stock } = await source();
const file = (type) => read("content/timeAttack/timeAttackCompetitive" + type + ".xml");
const [table, data, reward, races] = await Promise.all([
  file(""),
  file("Data"),
  file("Reward"),
  library.timeAttackTrackCatalog(),
]);
const pick = (node, name) => rows(node, name)[0];
const rewards = {};
const grades = pick(data, "GradeList").children.map((n) => ({
  grade: +a(n).grade,
  rank: +(a(n).rank ?? 0),
  percent: +(a(n).percent ?? 0),
}));
const tracks = Object.fromEntries(
  pick(data, "TrackList").children.map((n) => {
    const bonuses = rows(n, "driveBonus").map((t) => {
      const { type, count, point } = a(t);
      if (type !== "crash" && type !== "boooster") throw Error("New competitive bonus " + type);
      return { type: type === "boooster" ? "booster" : type, count: +count, points: +point };
    });
    return [a(n).trackId, { time: +a(n).time, bonuses }];
  }),
);
const seasons = rows(table, "Competitive").map((n) => {
  const { chapterId, seasonId, openPeriod, joinBonus } = a(n);
  const prizes = rows(reward, "RewardListSet").find(
    (t) => a(t).chapterId === chapterId && a(t).seasonId === seasonId,
  );
  const award = (name) =>
    rows(prizes, "RewardList")
      .find((t) => a(t).name === name)
      .children.map((t) => {
        const { stockId, grade, emblemId } = a(t);
        const stocks = numbers(stockId);
        for (const id of stocks) rewards[id] ??= stock(id);
        return { grade: +grade, stocks, ...(emblemId ? { emblem: +emblemId } : {}) };
      });
  const [fee, ticket] = pick(n, "ChargeList").children.map(a);
  if (fee.type !== "lucci" || ticket.type !== "item") throw Error("New competitive fee type");
  const [category, itemId] = ticket.item.split("-").map(Number);
  const weeks = rows(pick(n, "SetList"), "Set").map((set) => {
    const id = +a(set).setId;
    const slots = rows(set, "slot").map((x) => {
      const { trackId, type, value } = a(x);
      if (!tracks[trackId] || !findTrackChoice(races, trackId)) throw Error("Invalid track " + trackId);
      if (type !== "engineOn") throw Error("Unknown restriction " + type);
      return { track: trackId, engine: +value };
    });
    return { id, slots, daily: +a(set).maxRace };
  });
  return {
    id: +chapterId * 100 + +seasonId,
    chapter: +chapterId,
    number: +seasonId,
    ...period(openPeriod),
    fee: +fee.count,
    ticket: { category, itemId, count: +ticket.count },
    bonus: +joinBonus,
    weeks,
    prizes: [award("season"), ...weeks.map((w) => award("week" + w.id))],
  };
});
write("competitive", {
  seasons,
  tracks,
  rewards,
  grades,
  speed: +a(table).gameSpeed,
  maxReports: +a(table).maxReportCount,
});
