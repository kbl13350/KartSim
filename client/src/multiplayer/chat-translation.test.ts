import assert from "node:assert/strict";
import test from "node:test";
import { RoomChatTranslations, roomTranslationLines } from "./chat-translation";
const tick = () => new Promise(resolve => setImmediate(resolve));
const line = (text: string, sequence = 1) => ({ sequence, text, context: [] });

test("room translation keeps originals while pending and deduplicates repeated snapshots", async () => {
  let resolve!: (text: string) => void;
  let calls = 0, renders = 0;
  const translations = new RoomChatTranslations(() => { calls++; return new Promise(done => { resolve = done; }); });
  translations.sync([line("hello")], "zh-CN", () => renders++);
  translations.sync([line("hello")], "zh-CN", () => renders++);
  assert.equal(calls, 1);
  assert.equal(translations.get(1, "hello", "zh-CN"), undefined);
  resolve("你好"); await tick();
  assert.equal(translations.get(1, "hello", "zh-CN"), "你好");
  assert.equal(renders, 1);
});

test("language changes and removed messages discard late translations", async () => {
  const pending: ((text: string) => void)[] = [];
  let renders = 0;
  const translations = new RoomChatTranslations(() => new Promise(done => pending.push(done)));
  translations.sync([line("hello")], "zh-CN", () => renders++);
  translations.sync([line("hello")], "ko", () => renders++);
  pending[0]!("你好"); await tick();
  assert.equal(renders, 0);
  assert.equal(translations.get(1, "hello", "zh-CN"), undefined);
  pending[1]!("안녕하세요"); await tick();
  assert.equal(renders, 1);
  assert.equal(translations.get(1, "hello", "ko"), "안녕하세요");
  translations.sync([], "ko", () => renders++);
  assert.equal(translations.get(1, "hello", "ko"), undefined);
});

test("translation failure retains original, has bounded retries, and same-language text needs no repaint", async () => {
  let now = 0, calls = 0, renders = 0;
  const translations = new RoomChatTranslations(async text => { if (++calls === 1) throw Error("offline"); return text; }, () => now);
  translations.sync([line("hi")], "en", () => renders++); await tick();
  assert.equal(translations.get(1, "hi", "en"), undefined);
  translations.sync([line("hi")], "en", () => renders++); await tick();
  assert.equal(calls, 1);
  now = 30001;
  translations.sync([line("hi")], "en", () => renders++); await tick();
  assert.equal(calls, 2);
  assert.equal(translations.get(1, "hi", "en"), "hi");
  assert.equal(renders, 0);
});

test("room presentation translates only others, preserves originals and ignores disposed rooms", async () => {
  const { syncRoomChatTranslations, translatedRoomChat } = await import("./chat-translation");
  const { lobbyRoomNodeState } = await import("./lobby-room-state");
  let renders = 0;
  const calls: string[] = [];
  const host = {
    playerId: "self", visible: true, connected: true, disposed: false, emotions: [],
    room: { id: "room1", hostId: "self", phase: "open", chat: [
      { sequence: 1, playerId: "self", name: "Me", text: "my words" },
      { sequence: 2, playerId: "other", name: "Other", text: "hello" },
      { sequence: 3, playerId: "other", name: "Other", text: "<emotion>" },
    ] }, view: { render() { renders++; } },
  };
  const parse = (text: string) => text === "<emotion>" ? "" : text;
  syncRoomChatTranslations(host, parse, async (text, target, context) => {
    calls.push(`${target}:${text}:${JSON.stringify(context)}`); return "你好";
  });
  await tick();
  assert.deepEqual(calls, [`zh-CN:hello:[{"speaker":2,"text":"my words"}]`]);
  assert.equal(translatedRoomChat(host, 2, "hello"), "你好");
  const state = lobbyRoomNodeState(host as any, "chat", {
    nodeName: (node: unknown) => node, decodeChat: (text: string) => ({ text: parse(text) }),
    colors: { ownChat: "own", otherChat: "other" }, gameplayMode: () => "speed",
  } as any);
  assert.deepEqual(state.lines, [
    { text: "Me: my words", color: "own" },
    { text: "Other: hello", color: "other" },
    { text: "[AI] 你好", color: "other" },
  ]);
  let finish!: (text: string) => void;
  host.room.id = "room2";
  syncRoomChatTranslations(host, parse, () => new Promise(resolve => { finish = resolve; }));
  host.disposed = true;
  finish("你好"); await tick();
  assert.equal(renders, 1);
});

test("room history limits concurrent requests and drains queued messages", async () => {
  const pending: (() => void)[] = [];
  let active = 0, peak = 0, count = 0;
  const translations = new RoomChatTranslations(text => {
    count++; peak = Math.max(peak, ++active);
    return new Promise(resolve => pending.push(() => { active--; resolve(text); }));
  });
  const texts = Array.from({ length: 12 }, (_, index) => `message ${index}`);
  translations.sync(texts.map(line), "en", () => {});
  assert.equal(count, 3);
  while (pending.length) { pending.shift()!(); await tick(); }
  assert.equal(count, 12);
  assert.equal(peak, 3);
  for (const [index, text] of texts.entries()) assert.equal(translations.get(index, text, "en"), text);
});

test("every line carries the same anonymous context for all recipients", () => {
  const said: [string, string][] = [["a", "换图吗"], ["b", "<emotion>"], ["b", "ㅇㅇ"], ["a", "x".repeat(121)], ["c", "ok"]];
  const chat = said.map(([playerId, text], index) => ({ sequence: index + 1, playerId, text }));
  const parse = (text: string) => text === "<emotion>" ? "" : text;
  const forA = roomTranslationLines(chat, "a", parse);
  assert.deepEqual(forA, [
    { sequence: 3, text: "ㅇㅇ", context: [{ speaker: 2, text: "换图吗" }] },
    { sequence: 5, text: "ok", context: [{ speaker: 2, text: "换图吗" }, { speaker: 3, text: "ㅇㅇ" }] },
  ]);
  const forB = roomTranslationLines(chat, "b", parse);
  assert.deepEqual(forB.at(-1), forA.at(-1));
  assert.deepEqual(forB.map(item => item.sequence), [1, 5]);
  // The author is speaker 1 in their own earlier lines, and only the last 8 are sent.
  const long = Array.from({ length: 12 }, (_, index) => ({ sequence: index, playerId: "a", text: `${index}` }));
  const { context } = roomTranslationLines(long, "b", parse).at(-1)!;
  assert.deepEqual(context.map(item => item.text), ["3", "4", "5", "6", "7", "8", "9", "10"]);
  assert.ok(context.every(item => item.speaker === 1));
});

test("the same words are translated again when they are said later", async () => {
  const translations = new RoomChatTranslations(async (_text, _target, context) => context.length ? "好，换吧" : "好");
  translations.sync([line("ok"), { sequence: 2, text: "ok", context: [{ speaker: 2, text: "换图？" }] }], "zh-CN", () => {});
  await tick();
  assert.equal(translations.get(1, "ok", "zh-CN"), "好");
  assert.equal(translations.get(2, "ok", "zh-CN"), "好，换吧");
});
