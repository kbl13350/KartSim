import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { ItemIdx } from "../item/item-catalog";
import { testItemCatalog } from "../item/item-race-test-support";
import { LicenseItemAuthority } from "../license/license-item-authority";
import { createStoryAiRace } from "../story/story-ai";
import type { StoryLibrary } from "../story/story-resources";
import { campaignGrid } from "./campaign";
import type { Campaign } from "./api";

const rules: Campaign = JSON.parse(
  await readFile(new URL("../../../server-go/internal/data/season/events.json", import.meta.url), "utf8"),
).campaign;

test("圣诞挑战赛按战斗等级与难度选车，驯鹿穿不同队服，玩家和队友取最早完赛者", async () => {
  const setup = { key: "test", track: "ice_I04", difficulty: 1, team: 6, level: 0, start: rules.from };
  assert.throws(() => campaignGrid(rules, { ...setup, start: rules.until }));
  const normal = campaignGrid(rules, setup);
  const hard = campaignGrid(rules, { ...setup, difficulty: 2 });
  assert.ok(hard.speed > normal.speed);
  assert.equal(normal.speed, 31);
  assert.equal(normal.battle?.specials.length, 5);
  const ai = await createStoryAiRace(
    { canonicalCandidates: () => [] } as unknown as StoryLibrary,
    normal,
    setup.track,
    3,
  );
  assert.equal(ai.racers.length, 7);
  assert.deepEqual(
    ai.racers.slice(1, 4).map((r) => r.ghost.equipment.riderUniform),
    [61, 62, 63],
  );
  assert.deepEqual(
    ai.racers.map((r) => r.config.battle?.team),
    [2, 2, 2, 2, 1, 1, 1],
  );
  assert.ok(ai.won(60000));
  Object.assign(ai.racers[2]!, { finishMs: 50000, lead: 10 });
  Object.assign(ai.racers[4]!, { lead: 3 });
  assert.equal(ai.aheadTarget()?.id, ai.racers[2]!.target.id);
  assert.equal(ai.won(60000), false);
  Object.assign(ai.racers[4]!, { finishMs: 49000 });
  assert.ok(ai.won(60000));
  assert.deepEqual(ai.finishTimes(60000), [0, 0, 50000, 0, 49000, 0, 0]);
  ai.reset();
  assert.deepEqual(ai.finishTimes(60000), Array(7).fill(0));
});

test("team volleys respect teams, attack delay and the original attacker", async () => {
  const hit: string[] = [],
    users: string[] = [];
  const targets = ["ally", "enemy", "enemy2"].map((id) => ({
    id,
    alive: true,
    pose: { position: { x: 1, y: 2, z: 3 } },
  }));
  const authority = new LicenseItemAuthority({
    playerId: "p",
    catalog: testItemCatalog(),
    capacity: 1,
    startSlots: [ItemIdx.rocket],
    now: () => 100,
    targets,
    position: () => ({ x: 0, y: 0, z: 0 }),
    team: (id) => (id.startsWith("enemy") ? 2 : 1),
    onTargetHit: (target) => hit.push(target.id),
  });
  authority.subscribeItem((event) => {
    if (event.action === "hit") users.push(event.userId!);
  });
  authority.start();
  authority.attack(ItemIdx.waterFly, "enemy", 200, { targets: ["ally", "enemy2", "p"] });
  authority.update(299);
  assert.deepEqual(hit, []);
  authority.update(300);
  await Promise.resolve();
  assert.deepEqual(hit, ["ally"]);
  assert.deepEqual(users, ["enemy"]);
  await authority.sendItem("use", { itemId: ItemIdx.rocket, targetId: "ally" });
  authority.update(6000);
  assert.deepEqual(hit, ["ally"]);
});
