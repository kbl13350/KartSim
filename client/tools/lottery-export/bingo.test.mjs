import assert from "node:assert/strict";
import test from "node:test";
import { bingoRows, bingoStockIds } from "./bingo.mjs";

const node = (name, attributes = {}, children = []) => ({ name, children,
  attributes: Object.entries(attributes).map(([name, value]) => ({ name, value: String(value) })) });
const stock = id => ({ items: [{ category: 3, itemId: id, count: 1, days: 0 }] });
const probabilities = () => node("bingoGacha", {}, [
  node("duplicateProbs", {}, Array.from({ length: 25 }, (_, i) => node("prob", { val: 10000 - 100 * i }))),
  node("duplicateProbsNumberChange", { enable: true }, Array.from({ length: 25 }, () => node("prob", { val: 500 }))),
  // Expired single-board rewards must never become current BINGO2 prizes.
  node("bingoReward", {}, [node("stock", { id: 999 })]),
]);
const board = id => node("set", { id }, [node("reward", {}, [
  node("replaceReward", { stockId: 1 }), node("completeReward", {}, [node("stock", { id: id + 1 })]),
  node("lv1", {}, [node("reward", { id: 4, prob: 7 })]),
  node("lv2", {}, [node("reward", { id: 5, prob: 0 }), node("reward", { id: 6, prob: 1 })]),
])]);
function fixture() {
  const problems = [];
  return {
    set: node("bingoGachaSet", {}, [node("content", { eventId: 16, lotteryItemId: 1241 }),
      node("setRewardList", {}, [board(2), board(1)])]),
    probability: probabilities(),
    mileage: node("lotteryMileage", {}, [
      node("lottery", { type: "bingoSet", itemId: 1219 }, [node("prize", { setId: 1, points: 1 })]),
      node("lottery", { type: "lottery", itemId: 1241 }, [node("prize", { stockId: 999, points: 5 })]),
      node("lottery", { type: "bingoSet", itemId: 1241, eventItemId: 1242 },
        [node("prize", { setId: 2, points: 600 }), node("prize", { setId: 1, points: 900 })]),
    ]),
    context: { stocks: new Map([1, 2, 3, 4, 5, 6].map(id => [id, stock(id)])),
      items: new Map([1241, 1242].map(id => [`24:${id}`, { count: true }])),
      lotteries: [{ itemId: 1241 }, { itemId: 1242 }], problem: message => problems.push(message) },
    problems,
  };
}

test("BINGO2 joins the current event's boards, original weights and matching mileage only", () => {
  const f = fixture();
  const result = bingoRows(f.set, f.probability, f.mileage, f.context);
  assert.deepEqual(f.problems, []);
  assert.equal(result.eventId, 16);
  assert.equal(result.lotteryItemId, 1241);
  assert.equal(result.eventItemId, 1242);
  assert.equal(result.numberChangeEnabled, true);
  assert.equal(result.numberChangeItemId, undefined);
  assert.deepEqual(result.duplicateProbs, Array.from({ length: 25 }, (_, i) => 10000 - 100 * i));
  assert.deepEqual(result.numberChangeProbs, Array(25).fill(500));
  assert.deepEqual(result.sets.map(set => [set.id, set.completeStockIds, set.mileagePoints]),
    [[1, [2], 900], [2, [3], 600]]);
  assert.deepEqual(result.sets[0].level1, [{ stockId: 4, weight: 7 }]);
  assert.deepEqual(result.sets[0].level2, [{ stockId: 5, weight: 0 }, { stockId: 6, weight: 1 }]);
  assert.deepEqual(new Set(bingoStockIds(result)), new Set([1, 2, 3, 4, 5, 6]));
});

test("BINGO2 refuses absent reward stocks, duplicate thresholds and malformed probability tables", () => {
  const f = fixture();
  f.context.stocks.delete(6);
  f.probability.children[0].children.pop();
  f.probability.children[1].children[0].attributes[0].value = "10001";
  f.mileage.children[2].children.push(node("prize", { setId: 1, points: 900 }));
  bingoRows(f.set, f.probability, f.mileage, f.context);
  assert.ok(f.problems.some(message => message.includes("stock 6 is absent")));
  assert.ok(f.problems.some(message => message.includes("repeated set 1")));
  assert.ok(f.problems.some(message => message.includes("duplicateProbs: expected 25")));
  assert.ok(f.problems.some(message => message.includes("duplicateProbsNumberChange: expected 25")));
});

test("BINGO2 refuses a board with no corresponding mileage and invalid material", () => {
  const f = fixture();
  f.context.items.delete("24:1242");
  f.set.children[1].children.push(board(3));
  bingoRows(f.set, f.probability, f.mileage, f.context);
  assert.ok(f.problems.some(message => message.includes("event material 24:1242")));
  assert.ok(f.problems.some(message => message.includes("set 3: no mileage threshold")));
});
