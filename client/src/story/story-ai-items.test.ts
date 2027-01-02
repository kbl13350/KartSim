import assert from "node:assert/strict";
import test from "node:test";
import { Vector3 } from "three";
import { ItemIdx, type ItemCatalog } from "../item/item-catalog";
import { testItemCatalog } from "../item/item-race-test-support";
import { LicenseItemAuthority } from "../license/license-item-authority";
import { readStoryAi, StoryAiRace } from "./story-ai";
import { storyItemAssets, storyItemTurn } from "./story-ai-items";

function config(extra: Record<string, string> = {}) {
  const attrs = (row: Record<string, string>) => Object.entries(row).map(([name, value]) => ({ name, value }));
  const ai = readStoryAi({ name: "AiKart", attributes: attrs({ gameType: "item" }), children: [] }, {
    name: "LevelContent", attributes: attrs({ aiItemLevel: "1", ...extra }),
    children: [{ name: "AiKart", children: [], attributes: attrs({
      speed: "45", accel: "32", kartId: "888", characterId: "2",
    }) }],
  });
  assert.ok(ai);
  return ai;
}

function rolls(...values: number[]) {
  return () => {
    const next = values.shift();
    assert.notEqual(next, undefined, "unexpected draw");
    return next!;
  };
}

test("剧情的缺省道具为加速器，AI 自由道具开关只决定可抽的道具", () => {
  const free = config();
  assert.deepEqual(free.items, [ItemIdx.booster]);
  assert.equal(free.freeItems, true);
  assert.ok(storyItemAssets(free).includes(ItemIdx.cloud2));
  assert.equal(storyItemTurn(free, [0, -1], rolls(0, 0, 0, 0))?.item, ItemIdx.ufo);
  const limited = config({ isAiItemFree: "false" });
  assert.deepEqual(storyItemAssets(limited), [ItemIdx.booster]);
  assert.equal(storyItemTurn(limited, [0, -1], rolls(0, 0, 0, 0))?.item, ItemIdx.booster);
  const noChoice = config({ isAiItemFree: "false", item: "Magnet;Angel" });
  assert.equal(storyItemTurn(noChoice, [0, -1], rolls(0, 0, 0)), undefined);
});

test("0 级不用道具，1 级的 0–99 出手判定包含 40，4 级每次尝试", () => {
  const ai = config();
  assert.equal(storyItemTurn({ ...ai, level: 0 }, [0, -1], rolls()), undefined);
  assert.equal(storyItemTurn(ai, [0, -1], rolls(.41)), undefined);
  assert.equal(storyItemTurn(ai, [0, -1], rolls(.40, 0, .99, .99))?.item, ItemIdx.booster);
  assert.equal(storyItemTurn({ ...ai, level: 4 }, [0, -1], rolls(.99, 0, 0, .99))?.item, ItemIdx.booster);
});

test("玩家第一时加重飞碟权重，落后车只投前方道具，领先车只放后方陷阱", () => {
  const ai = config();
  function tickets(gap: number, count: number) {
    const result: number[] = [];
    for (let i = 0; i < count; i++) {
      const turn = storyItemTurn(ai, [0, gap], rolls(0, 0, 0, (i + .5) / count));
      if (turn) result.push(turn.item);
    }
    return result;
  }
  const expected = (weights: number[][]) => weights.flatMap(([id, count]) => Array(count!).fill(id));
  assert.deepEqual(tickets(-1, 68), expected([[ItemIdx.ufo, 11], [ItemIdx.devil, 4], [ItemIdx.waterFly, 7],
    [ItemIdx.rocket, 13], [ItemIdx.waterBomb, 11], [ItemIdx.shield, 7], [ItemIdx.booster, 15]]));
  // The first-place AI can't use its own 3 UFO tickets against itself.
  assert.deepEqual(tickets(1, 52), expected([[ItemIdx.cloud2, 10], [ItemIdx.devil, 4], [ItemIdx.banana, 8],
    [ItemIdx.shield, 7], [ItemIdx.mine, 5], [ItemIdx.booster, 15]]));
});

test("按名次差选择出手者，导弹可命中另一台 AI，水苍蝇与飞碟按道具规则选人", () => {
  const ai = config({ isAiItemFree: "false", aiItemLevel: "2", item: "Rocket" });
  const leads = [0, -1, -3, -2];
  // Slot 1 is adjacent to the player. Its weight is 14, the others are 5 and 6.
  assert.equal(storyItemTurn(ai, leads, rolls(0, 13.5/25, .59, 0))?.actor, 1);
  assert.deepEqual(storyItemTurn(ai, leads, rolls(0, 14.5/25, .60, .4, 0)), { actor: 2, rival: 3, item: ItemIdx.rocket });
  assert.equal(storyItemTurn(ai, leads, rolls(0, 0, .6, .8)), undefined); // no forward rocket to a trailing rival
  assert.equal(storyItemTurn({ ...ai, items: [ItemIdx.waterFly] }, leads, rolls(0, .6, 0, 0))?.rival, 3);
  assert.equal(storyItemTurn({ ...ai, items: [ItemIdx.ufo] }, leads, rolls(0, .6, .6, .1, 0))?.rival, 0);
});

test("全场每超过 3 秒只判一次，失败也计时，重试清空计时且玩家可以照常吃箱", async () => {
  const ai = config({ isAiItemFree: "false", item: "Booster" });
  const make = (lane: number) => new StoryAiRace(ai, [new Vector3(), new Vector3(0, 0, 2000)], 1, lane);
  const group = make(0);
  group.racers = [group, make(1), make(2)];
  for (const r of group.racers) Object.assign(r, { finishIndex: 1, distances: [0, 2000] });
  group.reset();
  const catalog = testItemCatalog() as ItemCatalog;
  const uses: string[] = [];
  let now = 0;
  const authority = new LicenseItemAuthority({
    playerId: "me", capacity: 1, startSlots: [], now: () => now, position: () => new Vector3(),
    catalog, targets: group.racers.map(r => r.target), draw: () => group.draw(),
  });
  authority.subscribeItem(event => { if (event.action === "used") uses.push(event.playerId); });
  const tick = (time: number) => group.update(time, now = time, new Vector3(), 500, catalog, authority);
  group.chance = rolls(.99, 0, 0, 0, .99);
  tick(0); tick(3000); tick(3001); tick(6001);
  assert.equal(group.sample(now).status, 0);
  tick(6002);
  assert.equal(group.sample(now).status, 1);
  assert.deepEqual(authority.currentSlots, [-1]);
  await authority.sendItem("cube", { cubeId: 0 });
  assert.deepEqual(authority.currentSlots, [ItemIdx.booster]);
  assert.deepEqual(uses, ["story-rival"]);
  tick(9002);
  assert.equal(group.sample(now).status, 0);
  group.reset();
  group.chance = rolls(0, 0, 0, .99);
  tick(3001);
  assert.equal(group.sample(now).status, 1);
});

test("AI 攻击按飞行时间命中，盾牌、磁铁和云雾不击停自己或对手，陷阱只结算对手", () => {
  const origin = new Vector3();
  const targets = ["a", "b"].map(id => ({ id, pose: { position: origin }, alive: true }));
  const hits: Array<[string, number]> = [];
  const authority = new LicenseItemAuthority({
    playerId: "me", capacity: 1, startSlots: [], now: () => 0, position: () => origin,
    catalog: testItemCatalog(), targets, resolveHit: (t, item) => {
      hits.push([t.id, item]);
      return { result: "hit" };
    },
  });
  authority.attack(ItemIdx.rocket, "a", 400, { targets: ["b"] });
  authority.attack(ItemIdx.shield, "a", 0, { targets: ["a"] });
  authority.attack(ItemIdx.magnet, "a", 0, { targets: ["b"] });
  authority.attack(ItemIdx.cloud2, "a", 0, { targets: [], point: origin });
  authority.attack(ItemIdx.mine, "a", 0, { targets: [], point: origin });
  authority.update(399);
  assert.deepEqual(hits, []);
  authority.update(400);
  assert.deepEqual(hits, [["b", ItemIdx.rocket]]);
  authority.update(1000);
  assert.deepEqual(hits, [["b", ItemIdx.rocket], ["b", ItemIdx.mine]]);
});
