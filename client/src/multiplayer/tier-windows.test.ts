import test from "node:test";
import assert from "node:assert/strict";
import { tierPlacement, drawTierNavigation, drawQueue, type TierView } from "./tier-windows";
import { tierGrade, tierLabel, tiers } from "./tier-rules";
import { LOBBY_LAYOUT } from "../ui/lobby-list-layout";
import type { Original, Rect } from "../season/original";

test("lobby and matching show one placement result until the score has a grade", () => {
  const count = tiers.formula.PT.count;
  for (let games = 0; games < count; games++) {
    assert.deepEqual(tierPlacement({ games, peak: 0, mp: 1500 }), {
      grade: 0, title: games ? "定级中" : "尚未定级", value: `${games} / ${count}`,
    });
  }
  const grade = tierGrade(1500);
  assert.deepEqual(tierPlacement({ games: count, peak: 2700, mp: 1500 }),
    { grade, title: tierLabel(grade), value: "1500 MP" });
});

test("matching keeps the original three tabs, category and F5 slot, with only cancel active", () => {
  const score = { games: 0, peak: 0, mp: 1500, finishes: 0, wins: 0, streak: 0, delta: 0, rank: 0, claimed: false };
  const data: TierView = {
    board: { now: 0, id: 82, open: true, eligible: false, total: 0, score, rows: [] },
    prizes: { rewards: {}, prizes: {} },
  };
  const buttons: Array<{ key: string; rect: Rect; disabled: boolean; go(): void }> = [];
  const labels: string[] = [];
  const ctx = new Proxy({
    createLinearGradient: () => ({ addColorStop() {} }),
    measureText: (label: string) => ({ width: label.length * 12 }),
    fillText: (label: string) => labels.push(label),
  }, { get: (target, key) => Reflect.get(target, key) ?? (() => {}) });
  const u = {
    ctx, options: {},
    c: {
      texture: () => undefined,
      addButton(key: string, rect: Rect, _label: string, go: () => void, disabled: boolean) {
        buttons.push({ key, rect, go, disabled });
      },
    },
  } as unknown as Original;
  let cancelled = 0;
  drawTierNavigation(u, "tierSpeed", () => assert.fail("navigation active during queue"), true);
  drawQueue(u, data, "tierSpeed", 3, 71, () => { cancelled++; }, false);
  assert.deepEqual(buttons.slice(0, 3).map(button => button.key), ["tab:speed", "tab:item", "tab:etc"]);
  const pos = LOBBY_LAYOUT.categories;
  assert.equal(buttons.find(b => b.key === "cat:tierSpeed")?.rect.y, pos.y + 4 * (pos.itemHeight + pos.gap));
  assert.deepEqual(buttons.filter(button => !button.disabled).map(b => b.key), ["cancel"]);
  const cancel = buttons.find(button => button.key === "cancel")!;
  assert.deepEqual(cancel.rect, LOBBY_LAYOUT.quickStart);
  assert.ok(labels.includes("3 / 8"));
  assert.ok(labels.includes("01:11"));
  cancel.go();
  assert.equal(cancelled, 1);
});
