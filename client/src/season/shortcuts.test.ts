import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import type { Catalog } from "./api";
import { wishDestination } from "./shortcuts";

const data = JSON.parse(
  readFileSync(new URL("../../../server-go/internal/data/season/events.json", import.meta.url), "utf8"),
) as Catalog;
const targets = new Map(
  data.tasks.filter((t) => t.group === "return").map((q) => [q.id, wishDestination(q)]),
);

test("all 55 return buttons are wired by the original mission codes, independent of label or language", () => {
  const expected = {
    speedIndiCombine: [1, 4, 8],
    itemIndiCombine: [2, 3, 5, 6, 7, 22, 23],
    speedIndiInfinit: [9],
    speedTeamInfinit: [10],
    speedTeamCombine: [11, 13, 15],
    itemTeamCombine: [12, 14, 16],
    flagTeam: [17, 18],
    battle: [24, 25, 26, 27, 28],
    competitive: [29, 30, 31, 32],
    ranked: [33, 34],
    practice: [41, 42],
    story: [35, 36, 37, 38, 39, 40],
    parts: [44, 45],
    level: [49],
    disassemble: [46],
    disassembleParts: [48],
    friends: [50, 51, 52],
    house: [53],
    club: [54, 55, 56, 57],
    license: [77, 78, 79],
  };
  const groups: Record<string, number[]> = {};
  for (const [id, d] of targets) {
    assert(d, String(id));
    const key = d.page === "multiplayer" ? d.channel : d.page === "garage" ? d.tab : d.page;
    (groups[key] ??= []).push(id);
    if (d.page === "multiplayer") {
      const wanted = key === "flagTeam" ? "flagTeam" : key.startsWith("item") ? "item" : "ordinary";
      assert.equal(d.gameplay, wanted);
    }
  }
  assert.equal(targets.size, 55);
  assert.deepEqual(groups, expected);
  assert.deepEqual(
    [38, 39, 40].map((id) => targets.get(id)),
    [54, 55, 57].map((chapter) => ({ page: "story", chapter })),
  );
  assert.deepEqual(
    [77, 78, 79].map((id) => targets.get(id)),
    [1, 2, 3].map((level) => ({ page: "license", level })),
  );
});
