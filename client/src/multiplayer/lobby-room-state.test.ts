import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { lobbyRoomNodeState, type LobbyRoomStateDependencies,
  type LobbyRoomStateHost } from "./lobby-room-state";

const release = readFileSync(new URL("../../../recovered/formatted/index.js", import.meta.url), "utf8");
const start = release.indexOf("class py {");
const end = release.indexOf("\nclass gy {", start);
assert.ok(start >= 0 && end > start);
const originalClass = release.slice(start, end);

type Variant = "host" | "guest" | "team" | "roadblock" | "lte" |
  "countdown" | "hovered" | "busy" | "disconnected" | "loading";

function normalize(value: unknown): unknown {
  if (typeof value === "function") return "[function]";
  if (Array.isArray(value)) return value.map(normalize);
  if (value && typeof value === "object") return Object.fromEntries(
    Object.entries(value).map(([key, child]) => [key, normalize(child)]));
  return value;
}

function observe(rewritten: boolean, name: string, variant: Variant) {
  const events: unknown[][] = [];
  const hostId = variant === "guest" ? "other" : "local";
  const roomMode = variant === "team" ? "team" : "individual";
  const gameplay = variant === "roadblock" ? "roadblock" :
    variant === "lte" ? "lte" : "ordinary";
  const phase = variant === "loading" ? "loading" : "open";
  const local = { playerId: "local", name: "我", ready: variant === "guest",
    changing: false, team: 1 };
  const other = { playerId: "other", name: "对手", ready: true,
    changing: false, team: 2 };
  const room = {
    name: "测试房", speed: 4, mode: roomMode, phase, hostId,
    capacity: 8, members: [local, other], locked: true,
    autoStartAt: variant === "countdown" ? 2000 : undefined,
    kickVote: undefined,
    channelName: "fast",
    chat: [
      { playerId: "local", name: "我", text: "你好" },
      { playerId: "other", name: "对手", text: "#hidden" },
    ],
    race: { roadblock: { noRunnerManualReset: true, limitMs: 120000 } },
  };
  const slots = Array.from({ length: 8 }, (_, slot) => ({ slot, open: slot !== 2,
    member: slot === 0 ? local : slot === 1 ? other : undefined }));
  const dependencies: LobbyRoomStateDependencies = {
    nodeName: node => (node as { name: string }).name,
    slots: () => slots,
    roadblockRunner: () => variant === "roadblock" ? "other" : undefined,
    gameplayMode: () => gameplay,
    decodeChat: text => ({ text: text.startsWith("#") ? "" : text }),
    wrapBubble: text => text.split("|"),
    drawBubbleLine: (_canvas, line, rect, options) => {
      events.push(["bubble", line, rect, options]);
    },
    nowMs: () => 1000,
    roadblockDefaults: { noRunnerManualReset: true, limitMs: 90000 },
    rpChannelNames: { fast: "快速通道" },
    colors: { redTeam: "red", blueTeam: "blue", ownChat: "own",
      otherChat: "other" },
  };
  const legacyDeps = {
    T: dependencies.nodeName,
    FT: dependencies.slots,
    TF: dependencies.roadblockRunner,
    G2: dependencies.gameplayMode,
    Ng: dependencies.decodeChat,
    kl0: dependencies.wrapBubble,
    m9: dependencies.drawBubbleLine,
    tt: dependencies.roadblockDefaults,
    lw: dependencies.rpChannelNames,
    Rl0: dependencies.colors.redTeam,
    Bl0: dependencies.colors.blueTeam,
    _l0: dependencies.colors.ownChat,
    Gl0: dependencies.colors.otherChat,
    performance: { now: dependencies.nowMs },
  };
  const Legacy = new Function(...Object.keys(legacyDeps),
    `${originalClass}\nreturn py;`)(...Object.values(legacyDeps)) as
    new () => LobbyRoomStateHost & { state(node: unknown): Record<string, unknown> };
  const host = Object.create(Legacy.prototype) as InstanceType<typeof Legacy>;
  const emotion = { marker: ":)" };
  Object.assign(host, {
    room, playerId: "local", busy: variant === "busy",
    connected: variant !== "disconnected", chatSending: false,
    chatDraft: "draft", emotionWheelOpen: true, emotions: [emotion],
    bubbles: new Map([["other", { sequence: 1, text: "hello|world", until: 1500 }]]),
    previews: { paint(id: string, _canvas: unknown, rect: unknown, now: number) {
      events.push(["preview", id, rect, now]);
    } },
    countdown: { paint(_canvas: unknown, rect: unknown, elapsed: number) {
      events.push(["countdown", rect, elapsed]);
    } },
    view: { hoveredRegionId: variant === "hovered" ? "rider1" : undefined },
    trackImage: { id: "track" }, trackReverseStamp: { id: "reverse" },
    trackIcon: { id: "icon" }, trackDifficulty: 4, trackTitle: "赛道甲",
    actions: {
      slot(slot: number, closed: boolean) { events.push(["slot", slot, closed]); },
      kick(member: typeof local) { events.push(["kick", member.playerId]); },
      transfer(member: typeof local) { events.push(["transfer", member.playerId]); },
      leave() { events.push(["leave"]); },
      ready(ready: boolean) { events.push(["ready", ready]); },
      onStartActivate() { events.push(["activate"]); },
      settings() { events.push(["settings"]); },
      start() { events.push(["start"]); },
      canStart() { return variant !== "busy"; },
      team() { events.push(["team"]); },
      garage() { events.push(["garage"]); },
      track() { events.push(["track"]); },
    },
  });
  host.toggleEmotionWheel = () => { events.push(["toggle-emotion"]); };
  host.closeEmotionWheel = () => { events.push(["close-emotion"]); };
  host.sendEmotion = value => { events.push(["send-emotion", value.marker]); };
  host.sendChat = () => { events.push(["send-chat"]); };
  host.countdownState = () => ({ active: variant === "countdown",
    elapsed: 6500, remaining: 3, cancelLocked: variant === "countdown" });

  const node = { name };
  const state = rewritten ? lobbyRoomNodeState(host, node, dependencies) : host.state(node);
  const normalized = normalize(state);
  const canvas = { drawImage(image: { id: string }, ...args: number[]) {
    events.push(["image", image.id, ...args]);
  } };
  const rect = { x: 10, y: 20, width: 50, height: 60 };
  if (typeof state.onActivate === "function") state.onActivate();
  if (typeof state.action === "function") state.action();
  if (typeof state.paint === "function") state.paint(canvas, rect);
  const input = state.input as {
    change?(value: string): void; submit?(): void;
  } | undefined;
  input?.change?.("changed");
  input?.submit?.();
  return { normalized, events, chatDraft: host.chatDraft };
}

test("room controls, member slots, chat and track state match the release", () => {
  const names = [
    "roomEmotionToggle", "roomEmotionWheel", "roomEmotion/0", "roomEmotion/9",
    // Occupied seats and their info buttons now open rider profiles (lobby-rider-card.test.ts).
    "rider2", "rider3",
    "rider0/riderNameLabel", "rider0/bossTag_me", "rider0/ready",
    "rider1/roadBlockBackground/red", "rider1/roadBlockBackground/blueHover",
    "rider1/roadBlockCover/red", "rider1/teamBackground2Hover",
    "rider1/teamCover2", "rider1/talkBalloon", "rider1/talkBalloon/nametag",
    "rider1/preview", "rider1/kick", "rider1/runnerHandicap",
    "rider2/closed", "rider2/closedHover", "rider3/btn_singleEmptySlot1_1",
    "rider3/btn_singleEmptySlot1_1Hover", "rider3/singleCover",
    "roomName", "gameSpeed", "gameType", "changeRoomInfoNotPassword",
    "changeRoomInfoPassword", "sessionStateStr", "chat", "채팅",
    "트랙카드", "trackTheme", "roomTrackDifficulty",
    "roomTrackDifficulty/chars", "roadBlockTime", "out_trackName",
    "goBackButton", "readyButtonCont", "teamReadyButtonCont", "ready",
    "cancel", "cancel_count", "changeRoomInfo", "start", "start_count",
    "autoCount", "teamChange", "카트", "트랙", "unknown",
  ];
  const variants: Variant[] = ["host", "guest", "team", "roadblock", "lte",
    "countdown", "hovered", "busy", "disconnected", "loading"];
  for (const variant of variants) {
    for (const name of names) {
      // Web addition: the status line names the phase of a room whose race is
      // on (the release says 等待中 there); see the test below.
      if (name === "sessionStateStr" && variant === "loading") continue;
      assert.deepEqual(observe(true, name, variant), observe(false, name, variant),
        `${variant}:${name}`);
    }
  }
});

test("the status line tells a player who joined during a race that it is on", () => {
  const states = (phase: string, overrides: Partial<LobbyRoomStateHost> = {}) => {
    const host = {
      room: { name: "房", speed: 7, mode: "individual", phase, hostId: "other", capacity: 8,
        members: [{ playerId: "other", name: "对手", ready: true, slot: 0 },
          { playerId: "local", name: "我", ready: false, slot: 1 }],
        channelName: "speedIndiCombine", gameplay: "ordinary" },
      playerId: "local", busy: false, connected: true, countdownLocked: false,
      countdownState: () => ({ active: false, elapsed: 0, remaining: 0, cancelLocked: false }),
      actions: { ready() {}, leave() {} }, ...overrides,
    } as unknown as LobbyRoomStateHost;
    const dependencies = {
      nodeName: (node: unknown) => (node as { name: string }).name,
      slots: () => [], roadblockRunner: () => undefined, gameplayMode: () => "ordinary",
      decodeChat: (value: string) => ({ text: value }), wrapBubble: (value: string) => [value],
      drawBubbleLine: () => {}, nowMs: () => 0,
      roadblockDefaults: { noRunnerManualReset: true, limitMs: 180000 },
      rpChannelNames: {},
      colors: { redTeam: "red", blueTeam: "blue", ownChat: "own", otherChat: "other" },
    } as unknown as LobbyRoomStateDependencies;
    const state = (name: string) => lobbyRoomNodeState(host, { name }, dependencies);
    return { status: state("sessionStateStr").text, ready: state("ready").disabled,
      leave: state("goBackButton").disabled };
  };
  assert.deepEqual(states("open"), { status: "等待中", ready: false, leave: false });
  for (const phase of ["loading", "countdown", "racing"]) {
    assert.deepEqual(states(phase), { status: "比赛进行中，请稍候", ready: true, leave: false }, phase);
  }
  assert.deepEqual(states("finished"), { status: "比赛结算中，请稍候", ready: true, leave: false });
  // Being busy or disconnected still comes first.
  assert.equal(states("racing", { busy: true }).status, "正在处理…");
  assert.equal(states("racing", { connected: false }).status, "连接已断开");
});

test("道具赛 rooms name their game in the room header", () => {
  for (const [mode, text] of [["individual", "个人道具赛"], ["team", "组队道具赛"]] as const) {
    const host = {
      room: { name: "道具房", speed: 7, mode, phase: "open", hostId: "local",
        capacity: 8, members: [], channelName: mode === "team" ? "itemTeamCombine"
          : "itemIndiCombine", gameplay: "item" },
      playerId: "local", busy: false, connected: true, countdownLocked: false,
      countdownState: () => ({ active: false, elapsed: 0, remaining: 0, cancelLocked: false }),
      actions: { track() {} },
    } as unknown as LobbyRoomStateHost;
    const dependencies = {
      nodeName: (node: unknown) => (node as { name: string }).name,
      slots: () => [], roadblockRunner: () => undefined, gameplayMode: () => "item",
      decodeChat: (value: string) => ({ text: value }), wrapBubble: (value: string) => [value],
      drawBubbleLine: () => {}, nowMs: () => 0,
      roadblockDefaults: { noRunnerManualReset: true, limitMs: 180000 },
      rpChannelNames: {},
      colors: { redTeam: "red", blueTeam: "blue", ownChat: "own", otherChat: "other" },
    } as unknown as LobbyRoomStateDependencies;
    assert.equal(lobbyRoomNodeState(host, { name: "gameType" }, dependencies).text, text);
    assert.equal(lobbyRoomNodeState(host, { name: "gameSpeed" }, dependencies).text, "标准速度");
    const track = lobbyRoomNodeState(host, { name: "트랙" }, dependencies);
    assert.deepEqual([track.disabled, track.label], [false, "选择赛道"]);
  }
});

test("the 隊伍隨機分配 switch shows in team rooms and only the host can flip it", () => {
  const observe = (mode: string, hostId: string, randomTeam: boolean | undefined, hovered = false,
    busy = false) => {
    const events: unknown[] = [];
    const host = {
      room: { name: "组队房", speed: 7, mode, phase: "open", hostId, capacity: 8, members: [],
        channelName: "speedTeamCombine", randomTeam },
      playerId: "local", busy, connected: true, countdownLocked: false,
      view: { hoveredRegionId: hovered ? "randomTeam" : undefined },
      countdownState: () => ({ active: false, elapsed: 0, remaining: 0, cancelLocked: false }),
      actions: { randomTeam: (enabled: boolean) => { events.push(["random-team", enabled]); } },
    } as unknown as LobbyRoomStateHost;
    const dependencies = {
      nodeName: (node: unknown) => (node as { name: string }).name,
      slots: () => [], roadblockRunner: () => undefined, gameplayMode: () => "ordinary",
      decodeChat: (value: string) => ({ text: value }), wrapBubble: (value: string) => [value],
      drawBubbleLine: () => {}, nowMs: () => 0,
      roadblockDefaults: { noRunnerManualReset: true, limitMs: 180000 },
      rpChannelNames: {},
      colors: { redTeam: "red", blueTeam: "blue", ownChat: "own", otherChat: "other" },
    } as unknown as LobbyRoomStateDependencies;
    const state = lobbyRoomNodeState(host, { name: "randomTeam" }, dependencies);
    (state.action as (() => void) | undefined)?.();
    return { state, events };
  };
  const hostOff = observe("team", "local", undefined);
  assert.deepEqual([hostOff.state.visible, hostOff.state.disabled, hostOff.state.checked, hostOff.state.label,
    hostOff.state.hoverRegion, typeof hostOff.state.paint], [true, false, false, "队伍随机分配 OFF", "randomTeam", "function"]);
  assert.deepEqual(hostOff.events, [["random-team", true]]);
  const hostOn = observe("team", "local", true, true);
  assert.deepEqual([hostOn.state.checked, hostOn.state.label, hostOn.events], [true, "队伍随机分配 ON", [["random-team", false]]]);
  const guest = observe("team", "other", true);
  assert.deepEqual([guest.state.visible, guest.state.disabled, guest.state.checked, guest.state.action,
    guest.state.hoverRegion], [true, true, true, undefined, undefined]);
  assert.deepEqual(guest.events, []);
  const solo = observe("individual", "local", undefined);
  assert.equal(solo.state.visible, false);
  const busy = observe("team", "local", true, false, true);
  assert.deepEqual([busy.state.disabled, busy.state.action, busy.events], [true, undefined, []]);
});
