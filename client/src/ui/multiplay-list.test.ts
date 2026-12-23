import test from "node:test";
import assert from "node:assert/strict";
import { listFilters, visibleRooms } from "./multiplay-list";
import { originalCategory } from "./multiplay-categories";
import { quickStartRoom } from "./lobby-list-layout";

const individual = "speedIndiCombine",
  team = "speedTeamCombine";
const rooms = [team, individual, individual, individual, individual].map((channelName, i) => ({
  roomId: String(i),
  gameplay: "ordinary",
  channelName,
  locked: i === 1,
  gaming: i === 2,
  count: i === 3 ? 8 : 2,
  capacity: 8,
}));
test("Original room list filters are applied before paging and again before F5", () => {
  assert.deepEqual(listFilters(team, "ordinary", "open"), { channelName: team, privacy: "open" });
  assert.deepEqual(listFilters("itemIndiCombine", "item", "locked"), {
    channelName: "itemIndiCombine",
    privacy: "locked",
  });
  assert.deepEqual(listFilters(team, "brave", ""), {});
  assert.deepEqual(listFilters("speedIndiInfinit", "shadow", "locked"), { privacy: "locked" });
  assert.deepEqual(visibleRooms(rooms, individual, "ordinary", "locked"), [1]);
  assert.deepEqual(visibleRooms(rooms, team, "ordinary", ""), [0]);
  const visible = visibleRooms(rooms, individual, "ordinary", "open");
  assert.deepEqual(visible, [2, 3, 4]);
  assert.equal(quickStartRoom(rooms, visible), 4);
  assert.deepEqual(visibleRooms(rooms, individual, "rpSpeed", ""), []);
});
test("Original category buttons retain infinite teams, RP and tier routes", () => {
  assert.equal(originalCategory("speedTeamInfinit").channel, "speedTeamInfinit");
  assert.equal(originalCategory("speedTeamInfinit").gameplay, "ordinary");
  assert.equal(originalCategory("itemNewItemTeamNewbie").gameplay, "item");
  assert.equal(originalCategory("bokbulbokSpeedIndi").gameplay, "rpSpeed");
  assert.equal(originalCategory("tierMatching_itemNewItemIndi").gameplay, "tierItem");
});
