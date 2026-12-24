import test from "node:test";
import assert from "node:assert/strict";
import type { BmlHooks, Node, Original } from "../season/original";
import { drawQueue, type TierView } from "./tier-windows";
import { tierGrade, tiers } from "./tier-rules";

test("the matching template uses one label per slot before, during and after placement", () => {
  const node: Node = { name: "Panel", attributes: [], children: [] };
  function queue(games: number, peak: number) {
    const score = { games, peak, mp: 1500, finishes: games, wins: 0, streak: 0, delta: 0, rank: 0, claimed: false };
    const data: TierView = {
      board: { now: 0, id: 82, open: true, eligible: false, total: 0, score, rows: [] },
      prizes: { rewards: {}, prizes: {} },
    };
    let hooks: BmlHooks = {};
    const u = {
      draw(key: string, source: BmlHooks) {
        assert.equal(key, "queue");
        hooks = source;
      },
    } as unknown as Original;
    drawQueue(u, data, "tierSpeed", 1, 3, () => {}, false);
    return (key: string) => hooks.visible!(node, key);
  }
  const fresh = queue(0, 0);
  assert.equal(fresh("currTierNoGameCountImageBar"), true);
  assert.equal(fresh("currTierNoGameCountImageText"), true);
  assert.equal(fresh("currPTCount"), false);
  assert.equal(fresh("placementTestText"), false);
  for (let games = 1; games < tiers.formula.PT.count; ++games) {
    const placing = queue(games, 0);
    assert.equal(placing("currTierNoGameCountImageBar"), false);
    assert.equal(placing("currTierNoGameCountImageText"), false);
    assert.equal(placing("currPTCount"), true);
    assert.equal(placing("placementTestText"), true);
  }
  const ranked = queue(tiers.formula.PT.count, 1500);
  assert.equal(ranked("currPTCount"), false);
  assert.equal(ranked("placementTestText"), false);
  assert.equal(ranked("currTierNoGameCountImageBar"), false);
  assert.equal(ranked("currTierNoGameCountImageText"), false);
  assert.equal(ranked("currTierImageText"), true);
  assert.equal(ranked("curMp_" + (5 - Math.ceil((tierGrade(1500) - 1) / 5))), true);
});
