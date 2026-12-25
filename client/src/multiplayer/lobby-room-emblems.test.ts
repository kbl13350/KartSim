import assert from "node:assert/strict";
import test from "node:test";
import { LobbyRoomEmblems } from "./lobby-room-emblems";
import { lobbyRiderSlots } from "./lobby-room-helpers";
import { lobbyRoomNodeState, type LobbyRoomStateDependencies, type LobbyRoomStateHost } from "./lobby-room-state";

const self = { playerId: "me", name: "自己", slot: 3 };
const other = { playerId: "peer", name: "对方", slot: 0 };
const images = { path: (src: string) => ({ image: { src } as HTMLImageElement, width: 20, height: 20 }) };
const settle = () => new Promise<void>(resolve => setImmediate(resolve));

test("room marks and emblems follow the displayed rider in individual and team rooms", async () => {
  const requests: string[] = [];
  const emblems = new LobbyRoomEmblems(async name => {
    requests.push(name);
    return name === self.name ? {
      club: { id: 1, name: "车队", mark: 35, frame: 0, level: 1, grade: 1 },
      mainEmblems: [8524, 8502],
    } : { mainEmblems: [0, 8504] };
  }, images, () => {});
  const room = { mode: "individual", phase: "open", capacity: 8, members: [other, self] };
  const host = { room, emblems, playerId: self.playerId, connected: true } as unknown as LobbyRoomStateHost;
  const deps = { nodeName: String, slots: lobbyRiderSlots } as unknown as LobbyRoomStateDependencies;
  function layers(seat: number) {
    return ["clubMark", "clubFrame", "emblem02", "emblem03"].map(part => {
      const state = lobbyRoomNodeState(host, `rider${seat}/${part}`, deps);
      if (!state.visible) return undefined;
      const size = part === "clubFrame" ? 24 : 20;
      let src: string | undefined;
      assert.equal(typeof state.paint, "function");
      if (typeof state.paint === "function") state.paint({
        drawImage(image: HTMLImageElement, ...rect: number[]) {
          assert.deepEqual(rect, [5, 7, size, size]);
          src = image.src;
        },
      }, { x: 5, y: 7, width: size, height: size });
      return src;
    });
  }
  const empty = [undefined, undefined, undefined, undefined];
  const mine = ["etc_/clubMark/clubMark_35_s.png", "etc_/clubMark/clubFrame/clubFrame_0_s.png",
    "etc_/emblem/8524_20.png", "etc_/emblem/8502_20.png"];
  const theirs = [undefined, undefined, undefined, "etc_/emblem/8504_20.png"];
  emblems.update(room.members);
  assert.deepEqual(layers(0), empty);
  await settle();
  assert.deepEqual(layers(0), mine);
  assert.deepEqual(layers(1), theirs);
  assert.deepEqual(layers(2), empty);
  room.mode = "team";
  emblems.update(room.members.map(member => ({ ...member })));
  assert.deepEqual(layers(0), theirs);
  assert.deepEqual(layers(3), mine);
  assert.deepEqual(requests, [other.name, self.name]);
  emblems.refresh(self, { mainEmblems: [0, 0] });
  assert.deepEqual(layers(3), empty);
});

test("departures, renames and opening a newer profile invalidate stale emblem requests", async () => {
  const pending: { signal: AbortSignal; finish(): void }[] = [];
  let changes = 0;
  const emblems = new LobbyRoomEmblems((_, signal) => new Promise(resolve => {
    pending.push({ signal, finish: () => resolve({ mainEmblems: [8502] }) });
  }), images, () => changes++);
  emblems.update([self, other]);
  emblems.update([other, self]);
  assert.equal(pending.length, 2);
  const renamed = { ...other, name: "新昵称" };
  emblems.update([renamed]);
  assert.ok(pending[0]!.signal.aborted && pending[1]!.signal.aborted);
  emblems.refresh(renamed, { mainEmblems: [8524] });
  assert.equal(pending[2]!.signal.aborted, true);
  for (const request of pending) request.finish();
  await settle();
  assert.equal(changes, 1);
  assert.equal(emblems.image(other, "emblem02"), undefined);
  assert.deepEqual(emblems.image(renamed, "emblem02"), { src: "etc_/emblem/8524_20.png" });
  emblems.update([]);
  assert.equal(emblems.image(renamed, "emblem02"), undefined);
});

test("background lookups are bounded and one failure leaves only that rider's slots empty", async () => {
  const members = Array.from({ length: 8 }, (_, i) => ({ playerId: String(i), name: "车手" + i }));
  let calls = 0;
  const emblems = new LobbyRoomEmblems(async name => {
    calls++;
    if (name === members[0]!.name) throw new Error("unavailable");
    return { mainEmblems: [8502, 0] };
  }, images, () => {});
  emblems.update(members);
  assert.equal(calls, 3);
  await settle();
  emblems.update(members);
  assert.equal(calls, 8);
  assert.equal(emblems.image(members[0]!, "emblem02"), undefined);
  assert.deepEqual(emblems.image(members[7]!, "emblem02"), { src: "etc_/emblem/8502_20.png" });
});
