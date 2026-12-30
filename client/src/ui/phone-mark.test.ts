import assert from "node:assert/strict";
import test from "node:test";
import { lobbyRoomNodeState, type LobbyRoomStateDependencies, type LobbyRoomStateHost } from "../multiplayer/lobby-room-state";
import { finishRacePresenterFrame, type RacePresenterHudDependencies, type RacePresenterHudHost } from "../multiplayer/race-presenter-hud";
import { RaceChatOverlay } from "../multiplayer/race-chat-overlay";
import { isValidRoomSnapshot } from "../multiplayer/room-validation";
import { parseServerEvent } from "../multiplayer/server-events";
import { parseCityEvent, parseCityMember } from "../city/city-protocol";
import { MultiplayerResultView } from "./multiplayer-result-view";
import { drawMultiplayerWindowNode, type MultiplayerWindowDrawDependencies, type MultiplayerWindowDrawHost,
  type WindowNodeState } from "./multiplayer-window-draw";
import { besidePhoneMark, onPhone, paintNameMark, paintPhoneMark, phoneMarkPanel, phoneMarkSize,
  type MarkedNameStyle } from "./phone-mark";

/** Letters of 10 px, and where every sign was put. */
function canvas() {
  const marks: Array<[number, number]> = [];
  const fills: string[] = [];
  const context = { save() {}, restore() {}, scale() {}, beginPath() {}, rect() {}, clip() {}, fill() { fills.push(this.fillStyle); },
    fillStyle: "", roundRect() {}, translate(x: number, y: number) { marks.push([x, y]); },
    measureText: (text: string) => ({ width: Array.from(text).length * 10 }) };
  return { marks, fills, context: context as unknown as CanvasRenderingContext2D };
}
const seat = { x: 100, y: 21, width: 251, height: 16 };
const centred: MarkedNameStyle = { family: "F", size: 16, align: "center", verticalAlign: "center" };

test("only a member record with device mobile is a player at a phone", () => {
  assert.equal(onPhone({ device: "mobile" }), true);
  for (const other of [undefined, null, {}, { device: "tablet" }, { device: true }, { device: "Mobile" }])
    assert.equal(onPhone(other), false);
});

test("the sign is a white phone with a blue screen and a dark dot, a little higher than the letters", () => {
  const { context, fills } = canvas();
  paintPhoneMark(context, 0, 0);
  assert.deepEqual(fills, ["#0c1626", "#fff", "#37b6ff", "#0c1626"]);
  assert.deepEqual(phoneMarkSize(10), { width: 8, height: 12, step: 11 });
  assert.deepEqual(phoneMarkSize(16), { width: 12, height: 18, step: 15 });
  assert.deepEqual(phoneMarkSize(20), { width: 88 / 6, height: 22, step: 18 });
});

test("the sign stands before a name, which moves only as far as it must, or under one that fills its place", () => {
  const { context, marks } = canvas();
  // 40 px of letters in the middle of 251: they begin at 205.
  assert.deepEqual(paintNameMark(context, "ABCD", seat, centred), seat);
  // A left-aligned name begins at the edge of its place.
  paintNameMark(context, "ABCD", seat, { ...centred, align: "left" });
  // 230 px leave 10 px on both sides, and the sign needs 15.
  assert.deepEqual(paintNameMark(context, "A".repeat(23), seat, centred), { ...seat, x: 105 });
  // 250 px leave no room in front.
  paintNameMark(context, "A".repeat(25), seat, centred);
  assert.deepEqual(marks, [[190, 24], [90, 24], [100, 24], [103, 37]]);
});

test("the sign at the beginning of a line leaves the rest of it to the name", () => {
  const { context, marks } = canvas();
  assert.deepEqual(besidePhoneMark(context, seat, { ...centred, align: "left" }), { ...seat, x: 115, width: 236 });
  assert.deepEqual(marks, [[100, 24]]);
});

test("without a document there is no panel of the sign", () => {
  assert.equal(phoneMarkPanel({}, 100, 50), undefined);
});

const node = (name: string, more: Record<string, string> = {}) => ({ name: "Label", text: "", children: [],
  attributes: Object.entries({ name, ...more }).map(([key, value]) => ({ name: key, value })) });

function draw(state: WindowNodeState, align = "center") {
  const { context, marks } = canvas();
  const texts: Array<[string, number, number]> = [];
  drawMultiplayerWindowNode({ options: { state: () => state, root: undefined }, textures: new Map(), styles: new Map(),
    frames: new Map(), images: new Map(), buttons: [], hoverRegions: [], comboRects: new Map(), controls: new Map(),
    context, paintingOnly: true, text: (value: string) => value } as unknown as MultiplayerWindowDrawHost,
  node("part", { textAlign: align }), seat, new Set(), {
    attribute: (of: ReturnType<typeof node>, name: string) => of.attributes.find(one => one.name === name)?.value,
    rectangle: (_: unknown, parent: unknown) => parent, color: () => "white", fontFamily: "F",
    drawText: (_: unknown, text: string, rect: typeof seat) => { texts.push([text, rect.x, rect.width]); },
  } as unknown as MultiplayerWindowDrawDependencies);
  return { marks, texts };
}

test("a window draws the sign for phone names and leaves all others as they are", () => {
  assert.deepEqual(draw({ text: "ABCD" }), { marks: [], texts: [["ABCD", 100, 251]] });
  assert.deepEqual(draw({ text: "ABCD", phone: "before" }), { marks: [[190, 24]], texts: [["ABCD", 100, 251]] });
  assert.deepEqual(draw({ text: "ABCD", phone: "beside" }, "left"),
    { marks: [[100, 24]], texts: [["ABCD", 115, 236]] });
});

test("a chat line of a phone player begins with the sign, and only its first row is shorter", () => {
  const letters = "0123456789".repeat(4);
  const { context, marks } = canvas();
  const tall = { ...seat, height: 240 };
  const rows: Array<[string, number]> = [];
  drawMultiplayerWindowNode({ options: { state: () => ({ lines: [{ text: letters, color: "white", phone: true },
    { text: letters, color: "white" }] }) }, textures: new Map(), styles: new Map(), frames: new Map(), context,
    paintingOnly: true, text: () => "" } as unknown as MultiplayerWindowDrawHost, node("chat"), tall, new Set(), {
    attribute: () => undefined, rectangle: () => tall, fontFamily: "F",
    drawText: (_: unknown, text: string, rect: typeof seat) => { rows.push([text, rect.x]); },
  } as unknown as MultiplayerWindowDrawDependencies);
  // 239 px hold 23 letters, 224 px 22.
  assert.deepEqual(rows.map(([text, x]) => [text.length, x]), [[22, 121], [18, 106], [23, 106], [17, 106]]);
  assert.equal(marks.length, 1);
});

test("the seats, the talk balloon and the chat of a room know who is at a phone", () => {
  const phone = { playerId: "p", name: "Phone", device: "mobile" }, desk = { playerId: "d", name: "Desk" };
  const host = { playerId: "d", emotions: [], connected: true, bubbles: new Map([["p", { text: "hi", until: 9 }], ["d", { text: "hi", until: 9 }]]),
    room: { hostId: "d", mode: "individual", phase: "open", members: [phone, desk],
      chat: [{ playerId: "gone", name: "Gone", text: "bye", device: "mobile" }, { playerId: "d", name: "Desk", text: "yo" }] },
  } as unknown as LobbyRoomStateHost;
  // The last of 50 seats, as in a 50人乱斗 room.
  const slots = Array.from({ length: 50 }, (_, slot) => ({ slot, open: true, member: slot === 49 ? phone : slot === 0 ? desk : undefined }));
  const deps = { nodeName: (n: unknown) => n as string, slots: () => slots, roadblockRunner: () => undefined, nowMs: () => 0,
    gameplayMode: () => "brawl", decodeChat: (text: string) => ({ text }), colors: { ownChat: "own", otherChat: "other" },
  } as unknown as LobbyRoomStateDependencies;
  const state = (name: string) => lobbyRoomNodeState(host, name, deps);
  assert.deepEqual(state("rider49/riderNameLabel"), { visible: true, text: "Phone", phone: "before" });
  assert.deepEqual(state("rider0/riderNameLabel"), { visible: true, text: "Desk" });
  assert.equal(state("rider49/talkBalloon/nametag").phone, "beside");
  assert.equal(state("rider0/talkBalloon/nametag").phone, undefined);
  // The line itself says it, also of somebody who has left.
  assert.deepEqual(state("chat").lines, [{ text: "Gone: bye", color: "other", phone: true }, { text: "Desk: yo", color: "own" }]);
});

test("the rank rows and the time gap of a race know who is at a phone", () => {
  let board: { rows: unknown[] } | undefined, gaps: unknown[] = [];
  const nothing = () => undefined;
  const host = { playerId: "d", race: { roster: [{ playerId: "p", name: "Phone", device: "mobile" }, { playerId: "d", name: "Desk" }] },
    views: new Map([["p", {}], ["d", {}]]), rankRoster: { progress: () => ({}), out: () => false }, action2d: { setFinishDeadline: nothing },
    gaugePreserve: { update: nothing }, runtime: { finishSnapshot: () => [], resultSnapshot: nothing, latencyMs: nothing, localDraftHudActive: nothing,
      remotes: { rankDisconnected: () => false, hasDeparted: () => false, raceProgress: nothing },
      local: { lifecycle: {}, track: {}, raceProgress: nothing, physics: { body: {}, consumeTeamGaugeFullAnimation: nothing,
        consumeTimeAttackTachometerGaugePreserve: nothing, consumeTimeAttackTachometerNormalBooster: nothing } } },
    hud: { markerTints: () => [], timeGapEnabled: true, update: (_: unknown, _now: number, _poses: unknown, shown: typeof board) => { board = shown; },
      updateTimeGap: (_: unknown, _now: number, racers: unknown[]) => { gaps = racers; } } };
  finishRacePresenterFrame(host as unknown as RacePresenterHudHost, 0, [], { rankByProgress: () => ({ rows: [{ participantId: "p" }, { participantId: "d" }] }),
    updateTachometer: nothing, prepareScene: nothing } as unknown as RacePresenterHudDependencies);
  assert.deepEqual(board!.rows, [{ participantId: "p", phone: true, out: false, disconnected: false },
    { participantId: "d", out: false, disconnected: false }]);
  assert.deepEqual(gaps, [{ playerId: "p", name: "Phone", phone: true, progress: undefined },
    { playerId: "d", name: "Desk", progress: undefined }]);
});

test("the page of results marks the row of a phone player", () => {
  const view = Object.assign(Object.create(MultiplayerResultView.prototype), {
    results: [{ playerId: "p" }, { playerId: "d" }] });
  const race = { roster: [{ playerId: "p", name: "Phone", device: "mobile" }, { playerId: "d", name: "Desk" }] };
  const row = (name: string) => view.nodeState(name, race, "d", { attribute: (of: string) => of });
  assert.deepEqual(row("row0/id"), { text: "Phone", phone: "before" });
  assert.deepEqual(row("row1/id"), { text: "Desk" });
});

test("rooms accept members with and without a device and refuse what is no text", () => {
  for (const device of [undefined, "mobile", "tablet", "", 1, true, null]) {
    const room = { roomId: "r", revision: 1, name: "Room", mode: "individual", capacity: 8,
      speedVersion: "国服", channelName: "speedIndiCombine", speed: 7, gameplay: "ordinary",
      resourceVersion: "p3553", hostId: "p", phase: "open", trackId: "village_R01",
      members: [{ playerId: "p", name: "Player", slot: 0, ready: false, team: null, device }] };
    assert.equal(isValidRoomSnapshot(room), device === undefined || device === "mobile" || device === "tablet", String(device));
  }
});

test("a line of the race chat has the sign before the name, in the city after the channel", () => {
  const { context, marks } = canvas();
  const written: Array<[string, number, number]> = [];
  Object.assign(context, { clearRect() {}, strokeText() {}, fillText: (...text: [string, number, number]) => written.push(text) });
  const said = (sequence: number, more: object) => [sequence, { until: 9, message: { sequence, playerId: "p", name: "P", text: "hi", ...more } }] as const;
  const overlay = Object.assign(Object.create(RaceChatOverlay.prototype), { element: {}, log: {}, input: { hidden: true },
    canvas: { width: 520, height: 156, getContext: () => context }, emotions: [],
    connection: { playerId: "me", chatChannels: [{ id: "city", label: "全城" }] },
    dependencies: { nowMs: () => 0, setTimer: () => 1, parseChat: (text: string) => ({ text }) },
    messages: new Map([said(1, { device: "mobile" }), said(2, { device: "mobile", channel: "city" }), said(3, { channel: "city" })]) });
  overlay.renderMessages();
  assert.deepEqual(written, [["P : hi", 27, 62, 481], ["[全城] ", 12, 81, 496], ["P : hi", 77, 81, 431], ["[全城] P : hi", 12, 100, 496]]);
  assert.deepEqual(marks, [[12, 61], [62, 80]]);
  assert.equal(overlay.log.textContent, "P : hi\n[全城] P : hi\n[全城] P : hi");
});

test("lines of a chat may carry a device", () => {
  for (const [device, right] of [[undefined, true], ["mobile", true], ["", false], [1, false]] as const) {
    const event = { type: "chat", roomId: "r", message: { sequence: 1, playerId: "p", name: "P", text: "hi", device } };
    assert.equal(parseServerEvent(event, {} as Parameters<typeof parseServerEvent>[1]) !== undefined, right, String(device));
  }
  const line = { type: "city-chat", instanceId: "city-1", id: 2, playerId: "p", name: "P", text: "hi", channel: "city", sequence: 4 };
  assert.equal((parseCityEvent({ ...line, device: "mobile" }) as { device?: string }).device, "mobile");
  assert.equal("device" in parseCityEvent(line)!, false);
});

test("a member of the city keeps its device", () => {
  const member = { id: 1, playerId: "p", name: "Phone", equipment: {}, state: "driving" };
  assert.equal(parseCityMember({ ...member, device: "mobile" }).device, "mobile");
  assert.equal("device" in parseCityMember(member), false);
});
