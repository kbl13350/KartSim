import assert from "node:assert/strict";
import test from "node:test";
import type { RoomInvite } from "../messenger/messenger-api";
import { acceptRoomInvite, roomInviteText, type InviteHost } from "./ready-room-invites";

const invite: RoomInvite = {
  from: "bob", nickname: "Bob", roomId: "race-1", roomName: "一起跑", gameplay: "ordinary",
  locked: false, expiresAt: 60_000,
};

function setup() {
  const events: unknown[] = [];
  const shell = { current: "Ready" };
  const multiplayer = {
    canAcceptInvite: true, currentRoomId: undefined,
    async join(room: RoomInvite, from: string) { events.push(["join", room.roomId, from]); },
  };
  const controller = {
    host: { shell, hud: { showDebugText: (text: string) => events.push(text) } },
    disposed: false, readyModalBusy: () => false,
    async openMultiplayer() {
      events.push("connect");
      shell.current = "MultiplayerLobby";
      controller.multiplayer = multiplayer;
    },
  } as unknown as InviteHost;
  return { controller, events, shell, multiplayer };
}

test("从首页接受会先连接大厅，已有大厅连接时直接进房", async () => {
  const { controller, events } = setup();
  await acceptRoomInvite(controller, invite, () => true);
  assert.deepEqual(events, ["connect", ["join", invite.roomId, invite.from]]);
  events.length = 0;
  await acceptRoomInvite(controller, invite, () => true);
  assert.deepEqual(events, [["join", invite.roomId, invite.from]]);
});

test("比赛、其他房间、已有弹窗以及失效邀请都不会触发进房", async () => {
  const { controller, events, shell, multiplayer } = setup();
  await acceptRoomInvite(controller, invite, () => false);
  shell.current = "Racing";
  await acceptRoomInvite(controller, invite, () => true);
  shell.current = "MultiplayerLobby";
  controller.multiplayer = { ...multiplayer, canAcceptInvite: false, currentRoomId: "another" };
  await acceptRoomInvite(controller, invite, () => true);
  controller.multiplayer = multiplayer;
  controller.activeMenu = {};
  await acceptRoomInvite(controller, invite, () => true);
  assert.deepEqual(events, []);
});

test("连接期间退出登录或页面销毁时不再进房", async () => {
  const { controller, events } = setup();
  const open = controller.openMultiplayer;
  controller.openMultiplayer = async () => { await open(); controller.disposed = true; };
  await acceptRoomInvite(controller, invite, () => true);
  assert.deepEqual(events, ["connect"]);
});

test("加密房邀请显示房名，房名中的格式字符不会被当作换行或颜色标签", () => {
  assert.equal(roomInviteText(invite), "Bob 邀请你加入房间|「一起跑」");
  const locked = roomInviteText({ ...invite, locked: true, roomName: "一起|跑[color:1]" });
  assert.equal(locked, "Bob 邀请你加入加密房间|「一起｜跑［color:1]」");
});
