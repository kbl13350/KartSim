import assert from "node:assert/strict";
import test from "node:test";

import { MultiplayerLobbyController, type MultiplayerLobbyServices } from "./lobby-controller";
import { LobbyRoomController, type LobbyRoomControllerDependencies } from "./lobby-room-controller";
import { enterRaceHost, type RaceHostLobby } from "./race-host";
import { RaceStartCoordinator, type CoordinatedRoom, type RaceStartOptions } from "./race-start-coordinator";
import { RoomState } from "./room-state";

const settle = () => new Promise<void>(resolve => setImmediate(resolve));

// Exercise the actual room/loader/controller wiring with a deterministic frame clock.
function fixture() {
  let revision = 0;
  const snapshot = (phase: CoordinatedRoom["phase"], loadedIds: string[] = [],
    raceId = "first"): CoordinatedRoom => ({
    roomId: "room", revision: ++revision, phase, name: "Room", hostId: "other",
    mode: "individual", speed: 7, speedVersion: "国服", resourceVersion: "p3553",
    channelName: "speedIndiCombine",
    members: ["me", "other"].map((playerId, slot) => ({
      playerId, name: playerId, slot, team: null, ready: false,
    })),
    race: phase === "open" ? undefined : { raceId, loadedIds, channelName: "speedIndiCombine",
      roster: [{ playerId: "me" }, { playerId: "other" }] },
  });
  const frames = new Map<number, () => void>();
  let nextId = 0;
  const cancelFrame = (id: number) => frames.delete(id);
  const paints: string[] = [];
  const view = {
    render: () => paints.push("render"),
    repaint: () => paints.push("repaint"),
    show() { this.render(); }, hide() {}, focus() {},
    element: { removeEventListener() {} }, dispose() {},
  };
  const room = new LobbyRoomController(snapshot("open"), "me", {}, {}, {
    timing: { nowMs: () => 0, cancelFrame, requestFrame(callback: () => void) {
      frames.set(++nextId, callback);
      return nextId;
    } },
    lifecycle: { cancelFrame, previewMembers: (value: unknown) => value,
      keyboard: { removeEventListener() {} } },
  } as unknown as LobbyRoomControllerDependencies);
  Object.assign(room, { view, previews: { update() {}, dispose() {} } });
  room.show();
  const errors: string[] = [];
  const sent: unknown[] = [];
  const loads: { signal: AbortSignal; complete(): void; fail(): void }[] = [];
  let disposed = 0;
  let overlay = false;
  let close!: () => void;
  let confirmLeave: (() => void) | undefined;
  const state = new RoomState();
  const client = {
    bindMotionScope() {}, captureClock: () => ({}), raceConnection: () => ({}),
    subscribe() {}, onClose(callback: () => void) { close = callback; },
    request: async (message: { type: string }) => {
      sent.push(message.type);
      if (message.type === "leave") return { type: "left", roomId: "room" };
    },
  };
  const lobby = new MultiplayerLobbyController({
    library: {}, root: {}, status: (message, error) => { if (error) errors.push(message); },
    raceLoader: { prepare: (_room, _race, signal) => new Promise((resolve, reject) => {
      loads.push({ signal, complete: () => resolve({
        showWaiting() {}, scheduleStart() {}, dispose() { disposed++; },
      }), fail: () => reject(new Error("map unavailable")) });
    }) },
    ...{ speed() {} },
  }, {
    state: { createState: () => state, createClient: () => client,
      createAbortController: () => new AbortController() },
    race: { createCoordinator: (options: RaceStartOptions) => new RaceStartCoordinator(options, {
      gameplay: () => "ordinary", sameLte: Object.is, sameRoadblock: Object.is, sameRp: Object.is,
      toLocalStartTick: tick => tick,
    }) },
    receive: () => ({ speed: 7, version: "国服" }),
    confirm: (_options: unknown, _title: string, _text: string, accept: () => void) => {
      confirmLeave = accept;
      return { dispose() { confirmLeave = undefined; }, setBusy() {} };
    },
  } as unknown as MultiplayerLobbyServices);
  Object.assign(lobby, { connected: true, playerId: "me", roomView: room,
    loadingView: { show() { overlay = true; }, hide() { overlay = false; } } });
  lobby.bindClient();
  const receive = (value: CoordinatedRoom) => lobby.receive({ type: "room", room: value });
  const advance = () => {
    assert.equal(frames.size, 1, "one room animation frame scheduled");
    const [id, callback] = frames.entries().next().value!;
    frames.delete(id);
    callback();
  };
  paints.length = 0;
  return { snapshot, receive, advance, frames, paints, errors, sent, loads,
    overlay: () => overlay, disposed: () => disposed, lobby, state, client,
    confirmLeave: () => confirmLeave, disconnect: () => close() };
}

test("map load failure uncovers the room while others are loading and a later race loads normally", async t => {
  const f = fixture();
  t.mock.method(console, "error", () => {});
  f.receive(f.snapshot("loading"));
  assert.equal(f.overlay(), true);
  assert.equal(f.frames.size, 0);
  f.loads[0]!.fail();
  await settle();
  assert.deepEqual(f.sent, ["load-failed"]);
  assert.equal(f.overlay(), false);
  f.advance();
  f.receive(f.snapshot("loading", ["other"]));
  assert.equal(f.overlay(), false);
  f.advance();
  f.receive(f.snapshot("countdown", ["other"]));
  f.receive(f.snapshot("racing", ["other"]));
  assert.equal(f.loads.length, 1);
  f.receive(f.snapshot("open"));
  f.advance();
  f.receive(f.snapshot("loading", [], "next"));
  assert.equal(f.overlay(), true);
  assert.equal(f.frames.size, 0);
  f.loads[1]!.complete();
  await settle();
  assert.deepEqual(f.sent, ["load-failed", "loaded"]);
  assert.equal(f.overlay(), false);
  assert.equal(f.frames.size, 0);
});

test("timeout cancels a pending race and keeps the room animating independently of server updates", async () => {
  const f = fixture();
  f.receive(f.snapshot("loading"));
  f.receive(f.snapshot("countdown", ["other"]));
  assert.equal(f.loads[0]!.signal.aborted, true);
  assert.equal(f.overlay(), false);
  f.paints.length = 0;
  f.advance();
  f.advance();
  assert.deepEqual(f.paints, ["repaint", "repaint"]);
  f.loads[0]!.complete();
  await settle();
  assert.equal(f.disposed(), 1);
  assert.deepEqual(f.sent, []);
  for (const phase of ["racing", "racing", "finished"] as const) {
    f.receive(f.snapshot(phase, ["other"]));
    f.advance();
  }
  assert.equal(f.errors.length, 1);
  f.lobby.receive({ type: "left", roomId: "room" });
  assert.equal(f.frames.size, 0);
});

test("single-player timeout returns to the same lobby page and explains the closure once", t => {
  const f = fixture();
  const room = f.snapshot("open");
  room.hostId = "me";
  room.members = room.members.filter(member => member.playerId === "me");
  Object.assign(f.lobby, { channelName: room.channelName, page: 2 });
  const list = t.mock.method(f.lobby, "list", async () => {});
  f.receive(room);
  const timeout = { type: "left", roomId: room.roomId, code: "ROOM_IDLE_TIMEOUT" };
  f.lobby.receive({ ...timeout, roomId: "old" });
  assert.equal(f.state.room, room);
  f.lobby.receive(timeout);
  f.lobby.receive(timeout);
  assert.equal(f.state.room, undefined);
  assert.equal(f.frames.size, 0);
  assert.deepEqual(f.errors, ["房间连续 10 分钟只有你一人，已自动解散。"]);
  assert.deepEqual(list.mock.calls.map(call => call.arguments), [[room.channelName, 2, true]]);
});

test("a late joiner waits in the room without a loading screen or race preparation", () => {
  const f = fixture();
  const late = f.snapshot("loading");
  late.race!.roster = [{ playerId: "other" }];
  f.receive(late);
  assert.equal(f.overlay(), false);
  assert.equal(f.loads.length, 0);
  f.advance();
});

test("a cancelled start returns from the waiting scene without repainting the hidden room", async () => {
  const f = fixture();
  f.receive(f.snapshot("loading"));
  f.loads[0]!.complete();
  await settle();
  f.paints.length = 0;
  f.receive(f.snapshot("loading", ["me"]));
  assert.deepEqual(f.paints, []);
  f.receive({ ...f.snapshot("open"), raceError: "MEMBER_LEFT" });
  assert.equal(f.disposed(), 1);
  assert.equal(f.overlay(), false);
  assert.deepEqual(f.paints, ["render"]);
  f.advance();
  f.receive({ ...f.snapshot("open"), raceError: "MEMBER_LEFT" });
  assert.equal(f.errors.length, 1);
});

test("losing either connection disposes the race without showing the departing room", async () => {
  for (const source of ["lobby", "node"]) {
    const f = fixture();
    let disconnect = f.disconnect;
    f.receive(f.snapshot("open"));
    if (source === "node") {
      const node = { ...f.client, dispose() {},
        connect: async () => ({ type: "welcome", playerId: "me" }),
        onClose(callback: () => void) { disconnect = callback; } };
      Object.assign(f.lobby, { lobbyClient: f.client, nodeDependencies: {
        createClient: () => node, pageUrl: () => "https://local.test/",
        endpoint: () => "https://local.test/healthz",
      } });
      await enterRaceHost(f.lobby as unknown as RaceHostLobby, {
        roomId: "room", nodeId: "n", name: "local", origin: null, ticket: "ticket",
      });
    }
    f.receive(f.snapshot("loading"));
    f.loads[0]!.complete();
    await settle();
    f.paints.length = 0;
    disconnect();
    assert.equal(f.state.room, undefined, source);
    assert.equal(f.disposed(), 1, source);
    assert.deepEqual(f.paints, [], source);
    assert.equal(f.frames.size, 0, source);
  }
});

test("only waiting players can confirm a return to the lobby during a race", async () => {
  const f = fixture();
  f.receive(f.snapshot("loading"));
  assert.equal(await f.lobby.leaveRoom("lobby"), false);
  f.receive(f.snapshot("countdown", ["other"]));
  const leaving = f.lobby.leaveRoom("lobby");
  await settle();
  f.receive(f.snapshot("racing", ["other"]));
  const confirm = f.confirmLeave();
  assert.ok(confirm);
  confirm();
  assert.equal(await leaving, true);
  assert.deepEqual(f.sent, ["leave"]);
  assert.equal(f.state.room, undefined);
});

test("a new race invalidates a waiting player's leave confirmation", async () => {
  const f = fixture();
  f.receive(f.snapshot("racing", ["other"]));
  const leaving = f.lobby.leaveRoom("lobby");
  await settle();
  assert.ok(f.confirmLeave());
  f.receive(f.snapshot("loading", [], "next"));
  assert.equal(await leaving, false);
  assert.equal(f.confirmLeave(), undefined);
  assert.deepEqual(f.sent, []);
  assert.equal(f.overlay(), true);
});
