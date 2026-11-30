import test from "node:test";
import assert from "node:assert/strict";
import { BrowserAccountSession } from "../account/browser-session";
import { setCurrentAccountSession } from "../account/account-session";
import { exportReplayEntry } from "./ready-replays";
import { decodeReplayFile, replayFilename } from "./replay-file";
import { encodeRunReplay } from "./ranked-race";
import { ReplayConsole } from "../ui/replay-console";
import { openImportedReplay } from "./ready-replays";
import type { ReplayMenuEntry } from "../ui/main-menu-view";

const entry: ReplayMenuEntry = { key: "ranked:player", source: "ranked", trackId: "village_r01", trackTitle: "高速公路",
  riderName: "其他玩家", kartName: "车", elapsedMs: 1000, title: "录像", dateText: "—", settings: "标准速度",
  deletable: false, speed: 7, booster: 0, accountId: "player-id" };
const equipment = { character: 1, kart: 1, plate: 0, goggle: 0, balloon: 0, headBand: 0,
  handGearL: 0, plateText: "", playerName: "AI 模拟训练", startSlot: 0 };
function fixture() {
  const stamps = Array.from({ length: 81 }, (_, i) => ({ time: i, x: i, y: 0, z: -28000,
    w: 10000, qx: 0, qy: 0, qz: 0, status: 0 }));
  return encodeRunReplay({ record: { stamps } }, equipment, "village_R01", 1000, 7);
}
function controller() {
  return { disposed: false, replayBusy: false, host: {
    getLibrary: () => ({ timeAttackTrackCatalog: async () => [{ id: "village_R01", path: "track" }],
      timeAttackGarageCatalog: async () => ({ karts: [{ itemId: 1, path: "kart" }], characters: [{ itemId: 1, path: "rider" }] }) }),
    replayLibrary: { store: { get: async () => ({ participants: [{ equipment: { playerName: "原始车手" } }] }) },
      exportKsv: async () => ({ bytes: fixture() }) },
  } };
}

test("我的、其他玩家、联赛回放导出准确原文件，远端仍使用当前登录会话", async () => {
  const calls: Array<{ url: string; auth: string | null }> = [];
  const bytes = fixture();
  const session = new BrowserAccountSession({ backendOrigin: "https://example.test", token: "test-only", fetch: async (url, init) => {
    calls.push({ url: String(url), auth: new Headers(init?.headers).get("authorization") });
    return new Response(Uint8Array.from(bytes));
  } });
  setCurrentAccountSession(session);
  try {
    for (const source of ["local", "ranked", "featured"] as const) {
      const c = controller(); const downloads: Array<{ bytes: Uint8Array; name: string }> = [];
      await exportReplayEntry(c as never, { ...entry, source, featuredId: 12 }, (bytes, name) => downloads.push({ bytes, name }));
      assert.equal(downloads.length, 1); assert.deepEqual(downloads[0]!.bytes, bytes);
      assert.match(downloads[0]!.name, /^village_R01_.*1000ms\.ksv$/);
      assert.equal(c.replayBusy, false);
    }
    assert.equal(calls.length, 2); assert.equal(calls[0]!.auth, "Bearer test-only");
    assert.match(calls[0]!.url, /timeattack\/replay\?trackId=village_R01.*accountId=player-id/);
    assert.match(calls[1]!.url, /featured\/replay\?id=12/);
  } finally { setCurrentAccountSession(undefined); }
});

test("未登录或下载失败不输出空文件；忙碌和销毁不会重复下载", async () => {
  setCurrentAccountSession(undefined);
  let downloads = 0; const c = controller(); const download = () => { downloads++; };
  await assert.rejects(exportReplayEntry(c as never, entry, download), /登录/);
  assert.equal(c.replayBusy, false);
  c.replayBusy = true; await exportReplayEntry(c as never, entry, download);
  c.replayBusy = false; c.disposed = true; await exportReplayEntry(c as never, entry, download);
  assert.equal(downloads, 0);
});

test("导入 KSV 进入现有观看器，保留个人记录，不写入排行榜", async t => {
  const c = controller() as any;
  let started: any;
  Object.assign(c.host, { root: {}, getSelection: () => ({ trackId: "ice_R01" }), getReadyOptions: () => ({ speed: 7 }),
    setSelection() {}, setReadyOptions() {}, getInterfaceAudio() {}, shell: { current: "Ready" } });
  c.startRaceFromReady = async (selection: any) => { started = selection; c.host.shell.current = "Race"; };
  t.mock.method(ReplayConsole, "open", async () => ({ dispose() {} }) as never);
  await openImportedReplay(c, fixture());
  assert.equal(started.trackId, "village_R01"); assert.equal(started.story.ghosts[0].equipment.playerName, "AI 模拟训练");
  assert.equal(started.story.observe.clock.durationMs, 8000); assert.equal(c.replayBusy, false);
});

test("文件名排除路径和控制字符，损坏文件与解压上限被拒绝", () => {
  assert.equal(replayFilename("../village", "玩家/名字\n", 1234), "_village_玩家_名字__1234ms.ksv");
  assert.equal(decodeReplayFile(fixture()).recording.players[0]!.playerName, "AI 模拟训练");
  assert.throws(() => decodeReplayFile(new Uint8Array(12)));
  const huge = new Uint8Array(12); new DataView(huge.buffer).setUint32(0, 40 * 1024 * 1024, true);
  assert.throws(() => decodeReplayFile(huge), /32 MB/);
});
