import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { attribute, decodeBinaryXml } from "../codecs/binary-xml";
import { loadMirrorLibrary } from "../item/item-test-fixtures";
import { RandomTrackSession } from "../ui/random-track-session";
import { timeAttackRandomTrackGroups, type TrackLibrary } from "./track-catalog";

test("p3553 speed cards match the game node and every CN popularity list", async () => {
  const library = await loadMirrorLibrary(["*"]) as unknown as TrackLibrary;
  const { Yc: cards } = await import("../generated/library.js");
  const groups = await timeAttackRandomTrackGroups(library);
  const tracks = await library.timeAttackTrackCatalog();
  const pools: Record<string, string[]> = JSON.parse(readFileSync(
    new URL("../../../server-go/internal/game/lobby/speed-random-tracks.json", import.meta.url), "utf8"));
  const source = library.files.find(file => file.name === "randomTrack@cn.bml")!;
  const sets = decodeBinaryXml(await source.bytes()).children.filter(node =>
    node.name === "RandomTrackSet" && attribute(node, "gameType") === "speed");
  const session = new RandomTrackSession(() => 0);
  const codes: number[] = [];
  for (const { code, groupId } of cards) {
    if (!groupId.startsWith("speed:")) continue;
    codes.push(code);
    const group = groups.find(group => group.id === groupId)!;
    assert.deepEqual(pools[code], group.trackIds, groupId);
    if (code >= 3 && code <= 7) {
      const set = sets.find(node => attribute(node, "randomType") === `hot${code - 2}`)!;
      const ids = set.children.map(node => attribute(node, "id"));
      assert.deepEqual(group.trackIds, ids, groupId);
      assert.deepEqual(group.displayTrackIds, ids, groupId);
      // Exercise mode filtering too. Six hot1 entries have item metadata.
      const draws = ids.map(() => session.pick(group, tracks).id);
      assert.deepEqual(draws.sort(), [...ids].sort(), groupId);
    }
  }
  assert.deepEqual(codes.sort((a, b) => a - b), [0, 3, 4, 5, 6, 7, 8, 30, 40]);
  assert.equal(Object.keys(pools).length, codes.length);
  assert.ok(!pools[0]!.includes("village_I11") && !pools[0]!.includes("village_R08"));
  assert.ok(pools[30]!.every(id => id.endsWith("_rvs")));
  assert.ok(pools[40]!.every(id => tracks.some(track => track.id === id && track.gameType === "speed")));
  assert.deepEqual(groups.find(group => group.id === "speed:new:0")?.displayTrackIds, pools[8]!.slice(0, 10));
});
