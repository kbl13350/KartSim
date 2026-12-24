// node --import tsx tools/season/export-story.mjs [--check]
import fs from "node:fs";
import { fields, rows, source, write } from "./source.mjs";
import { StoryResources } from "../../src/story/story-resources.ts";
import { playableStoryMission } from "../../src/story/story-data.ts";
import { finalStorySteps } from "../../src/story/story-progress.ts";
import { decodeKsvFile } from "../../src/game/ghost/ksv-codec.ts";
import { ksvCompression } from "../../src/codecs/ksv-compression.ts";

import { routeTime } from "./route-time.mjs";
const { library, formats, read, stock } = await source();
const minimum = await routeTime(library, formats);
const story = new StoryResources(library);
const chapters = await story.loadChapters();
const emblems = new Map(
  rows(await read("/etc_/emblem/emblem@cn.xml"), "emblem").map((n) => {
    const v = fields(n);
    return [+v.id, v.name];
  }),
);
const result = [],
  rewards = {};
let previous = 0;
for (const chapter of chapters) {
  const steps = await story.loadSteps(chapter.name);
  const root = "scenario/" + chapter.name + "/";
  const stepRows = rows(await read(root + "scenarioSteps.bml"), "Step");
  const separate = library.canonicalCandidates("zeta_/cn/" + root + "scenarioReward.bml").length
    ? rows(await read(root + "scenarioReward.bml"), "Level")
    : [];
  if (separate.length && separate.length !== steps.length)
    throw Error("Mismatched step rewards " + chapter.name);
  const finals = finalStorySteps(steps);
  const required = [
    ...new Set(
      [chapter.preClearChapterId, chapter.regular ? previous : 0].filter(
        (id) => id && chapters.some((c) => c.id === id),
      ),
    ),
  ];
  if (chapter.regular) previous = chapter.id;
  const rowsOut = [];
  for (const [index, step] of steps.entries()) {
    const row = stepRows.find((n) => +fields(n).id === step.id);
    const inline = rows(row, "Level")[0];
    const r = { ...(inline ? fields(inline) : {}), ...(separate.length ? fields(separate[index]) : {}) };
    const stockID = +r.rewardStockId || 0,
      emblem = +r.rewardEmblemId || 0;
    if (stockID) rewards[stockID] ??= stock(stockID);
    if (emblem && !emblems.has(emblem)) throw Error("Missing emblem " + emblem);
    const out = {
      id: step.id,
      pre: step.preConditionIds,
      other: step.otherWayLockIds,
      final: finals.includes(step),
      minExp: +(r.restrictionMsg?.match(/[0-9]+/)?.[0] ?? 0),
      stock: stockID,
      emblem,
      lucci: +r.rewardLucci || 0,
      exp: +r.rewardRp || 0,
    };
    out.reward = [
      rewards[stockID]?.name,
      emblems.get(emblem),
      out.lucci ? "金币 " + out.lucci : "",
      out.exp ? "经验 " + out.exp : "",
    ]
      .filter(Boolean)
      .join("、");
    if (step.mode === "multi") {
      out.kind = { 1: "drive", 3: "finish", 15: "distance" }[step.type];
      out.goal = Number(r.achievementCount) * (step.type === 15 ? 1000 : 1);
      if (!out.kind || !(out.goal > 0))
        throw Error("Unknown multiplayer goal " + chapter.name + " " + step.id);
    } else {
      const mission = await story.loadMission(chapter.name, step);
      if (!playableStoryMission(mission)) throw Error("Unplayable " + chapter.name + " " + step.id);
      out.kind = mission.kind;
      out.laps = mission.laps;
      out.track = mission.track;
      out.limit = mission.timeLimitMs;
      const course = mission.course;
      if (course && "times" in course && out.limit > 0) out.limit += course.times.reduce((a, b) => a + b, 0);
      if (mission.rival && (mission.kind !== "KnockOut" || mission.knockout?.type === "rank")) {
        const file = await story.loadGhost(chapter.name, step, mission.rival.ksv);
        const ceilings = mission.track.toLowerCase() === "transformer_r02" ? [3000, 1500] : [1500, 3000];
        let elapsed;
        for (const ceiling of ceilings) {
          try {
            elapsed = decodeKsvFile(file, ceiling, ksvCompression).bestTimeMs;
            break;
          } catch {}
        }
        if (elapsed == null) throw Error("Missing time " + chapter.name + " " + step.id);
        if (elapsed > 0)
          out.rival = elapsed - (mission.chase?.startOffsetMs ?? mission.knockout?.startOffsetMs ?? 0);
      }
      const cap = Math.min(out.limit || Infinity, out.rival || Infinity);
      out.minimum = await minimum(out.track, out.kind === "Tracing" ? 0 : out.laps, cap);
    }
    rowsOut.push(out);
  }
  result.push({ id: chapter.id, name: chapter.name, required, steps: rowsOut });
}
const steps = result.flatMap((c) => c.steps);
console.log(
  "Chapters",
  result.length,
  "steps",
  steps.length,
  "rewards",
  steps.filter((s) => s.reward).length,
  "multiplayer",
  steps.filter((s) => s.goal).length,
);
write("story", { chapters: result, rewards });

// Keep offline previews and the server's first-clear ledger on the same table.
// Several chapters put the prizes in scenarioReward, outside scenarioSteps.
const panels = {};
for (const chapter of result) {
  for (const step of chapter.steps) {
    const item = rewards[step.stock]?.items[0];
    const { emblem, goal, reward } = step;
    if (!reward || [item, emblem, step.lucci, step.exp].filter(Boolean).length !== 1)
      throw Error("Invalid story panel " + chapter.name + "/" + step.id);
    panels[`${chapter.id}.${step.id}`] = {
      reward,
      ...(goal ? { goal } : {}),
      ...(item
        ? { category: item.category, itemId: item.itemId }
        : emblem
          ? { emblem }
          : { currency: step.exp ? "rp" : "lucci" }),
    };
  }
}
const file = new URL("../../src/story/story-panels.json", import.meta.url);
const data = "{\n" + Object.entries(panels).map(([k, v]) => `  "${k}": ${JSON.stringify(v)}`).join(",\n") + "\n}\n";
if (process.argv.includes("--check")) {
  if (fs.readFileSync(file, "utf8") !== data) throw Error("Out of date story panels");
} else fs.writeFileSync(file, data);
