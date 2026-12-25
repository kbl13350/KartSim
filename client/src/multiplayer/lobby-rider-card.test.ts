import assert from "node:assert/strict";
import test from "node:test";
import { clearAccountSession, installAccountSession } from "../account/account-runtime";
import { BrowserAccountSession } from "../account/browser-session";
import { RiderCardView, type RiderCardOptions } from "../menus/rider-card";
import { MultiplayerLobbyController, type MultiplayerLobbyServices } from "./lobby-controller";
import { lobbyRiderSlots } from "./lobby-room-helpers";
import { lobbyRoomNodeState, type LobbyRoomStateDependencies, type LobbyRoomStateHost } from "./lobby-room-state";
import type { LoadRoomView, RoomViewCallbacks } from "./lobby-room-view";
import { RoomState } from "./room-state";

const self = { playerId: "me", name: "自己", ready: false, slot: 3, team: null };
const other = { playerId: "peer", name: "对方车手", ready: true, slot: 0, team: null };
const room = { roomId: "room", revision: 1, phase: "open" as const, name: "房间", hostId: "peer",
  speed: 7, mode: "individual", capacity: 8, closedSlots: [2], members: [other, self] };

test("seats and info buttons use the displayed member, independently of host commands", () => {
  const events: string[] = [];
  const host = {
    playerId: self.playerId, room: { ...room }, connected: true, busy: false,
    actions: {
      info: (player: typeof self) => events.push("info " + player.playerId),
      transfer: (player: typeof self) => events.push("transfer " + player.playerId),
      kick: (player: typeof self) => events.push("kick " + player.playerId),
    },
  } as unknown as LobbyRoomStateHost;
  const deps = { nodeName: String, slots: lobbyRiderSlots, roadblockRunner: () => undefined,
    gameplayMode: () => "ordinary" } as unknown as LobbyRoomStateDependencies;
  const state = (name: string) => lobbyRoomNodeState(host, name, deps);
  const click = (name: string) => {
    const button = state(name);
    assert.notEqual(button.visible, false);
    assert.equal(button.disabled, false);
    (button.action as () => void)();
  };
  for (const hostId of ["peer", "me"]) {
    host.room.hostId = hostId;
    assert.equal(state("rider0").hoverRegion, "rider0");
    click("rider0/info");
    click("rider1");
    click("rider1/info");
    assert.deepEqual(events.splice(0), ["info me", "info peer", "info peer"]);
    assert.equal(state("rider0/transfer").visible, false);
    assert.equal(state("rider1/transfer").visible, hostId === "me");
    assert.equal(state("rider1/kick").visible, hostId === "me");
    for (const seat of ["rider2", "rider3"]) {
      assert.equal(state(seat).action, undefined);
      assert.equal(state(seat + "/info").visible, false);
    }
  }
  click("rider1/transfer");
  click("rider1/kick");
  assert.deepEqual(events, ["transfer peer", "kick peer"]);
  for (const changes of [{ busy: true }, { connected: false }, { room: { ...room, phase: "loading" } }]) {
    Object.assign(host, { room, busy: false, connected: true }, changes);
    assert.equal(state("rider1").action, undefined);
    assert.equal(state("rider1/info").disabled, true);
  }
});

test("room profiles share the rider and friend APIs and close on departure or race start", async t => {
  const calls: string[] = [];
  const errors: string[] = [];
  const opened: RiderCardOptions[] = [];
  const session = new BrowserAccountSession({ token: "test", backendOrigin: "http://localhost",
    fetch: async () => { throw new Error("unexpected fetch"); } });
  installAccountSession(session);
  t.after(clearAccountSession);
  const settle = () => new Promise<void>(resolve => setImmediate(resolve));
  t.mock.method(session, "requestJson", async (path: string, init: RequestInit) => {
    calls.push(`${init.method} ${decodeURIComponent(path)}`);
    if (path === "/api/messenger/friends/request") {
      assert.deepEqual(JSON.parse(String(init.body)), { nickname: other.name });
      return { request: { accountId: "peer", nickname: other.name, state: "pending" } };
    }
    const nickname = decodeURIComponent(path.split("/").at(-1)!);
    return { nickname, self: nickname === self.name, progress: { level: 8 } };
  });
  t.mock.method(RiderCardView, "open", async (options: RiderCardOptions) => { opened.push(options); });
  const state = new RoomState();
  state.room = room;
  let callbacks!: RoomViewCallbacks;
  const loadRoom: LoadRoomView = async (_library, _root, _room, _id, actions) => {
    callbacks = actions;
    return { show() {}, dispose() {}, update() {} };
  };
  const lobby = new MultiplayerLobbyController({ library: {}, root: {},
    status(message, error) { if (error) errors.push(message); }, ...{ speed() {} },
  }, {
    state: { createState: () => state, createClient: () => ({ bindMotionScope() {} }),
      createAbortController: () => new AbortController() },
    loadRoom, receive: () => ({ speed: 7, version: "国服" }),
  } as unknown as MultiplayerLobbyServices);
  Object.assign(lobby, { connected: true, playerId: self.playerId });
  await lobby.showRoom();
  callbacks.info(other);
  callbacks.info(other);
  await settle();
  assert.equal(opened.length, 1);
  assert.equal(opened[0]!.card.nickname, other.name);
  lobby.receive({ type: "room", room: { ...room, revision: 2, members: [other, { ...self, ready: true }] } });
  assert.equal(opened[0]!.signal?.aborted, false);
  await opened[0]!.requestFriend!(other.name);
  assert.deepEqual(calls, ["GET /api/riders/对方车手", "POST /api/messenger/friends/request"]);
  lobby.receive({ type: "room", room: { ...room, revision: 3, hostId: "me", members: [self] } });
  assert.equal(opened[0]!.signal?.aborted, true);
  callbacks.info(self);
  await settle();
  assert.equal(opened[1]!.requestFriend, undefined);
  opened[1]!.onClose();
  assert.equal(lobby.hasModal, false);
  callbacks.info(self);
  lobby.receive({ type: "room", room: { ...room, revision: 4, phase: "loading" } });
  await settle();
  assert.equal(opened.length, 2);
  assert.equal(lobby.hasModal, false);
  assert.deepEqual(errors, []);
});
