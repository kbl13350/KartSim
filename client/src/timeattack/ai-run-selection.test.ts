import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { AI_RUN_RULES, aiKartAllowed, aiRunLaps, beatsAIRun, searchAIKarts, type AIKart } from "./ai-run-selection";
import { parseAIInput } from "./ai-input-file";
import { startAIVersus } from "./ai-versus";
import { encodeRunReplay } from "./ranked-race";
import type { ReadySelection } from "./ready-flow";
import type { ReadyHomeController } from "./ready-home";
import { decodeReplayFile } from "./replay-file";
import { ghostEquipmentFromKsv } from "./ghost-equipment";
import { storyRaceOf } from "../story/story-race";
import { filteredGarageItems, garageSubTabs, type GarageSelectionHost } from "../ui/garage-selection";

const kart = (itemId: number, internalId: string, title: string): AIKart => ({ itemId, internalId, title, path: `kart_/${internalId}` });
const practice = { ...kart(0, "practiceV1", "练习用卡丁车 V1"), systemKey: "practiceKart" };
const legacy = { ...kart(0, "practiceX", "练习用卡丁车 X"), systemKey: "legacyPracticeX" };

test("AI 大赛只允许练习用卡丁车 V1 使用 0 号", () => {
  const karts = [legacy, practice, { ...practice, systemKey: undefined }, { ...practice, systemKey: "legacyPractice" },
    { ...practice, internalId: "practice4" }, { ...practice, itemId: 1 }, { ...practice, title: "纸箱车" }];
  assert.deepEqual(searchAIKarts(karts, ""), [practice]);
  assert.deepEqual(searchAIKarts(karts, "练习 V1 0"), [practice]);
  const file = JSON.parse(readFileSync(new URL("../../../testdata/ai-runs/input.json", import.meta.url), "utf8"));
  file.conversion.sourceConfiguration.kart = file.race.kart.itemId = 0;
  assert.equal(parseAIInput(new TextEncoder().encode(JSON.stringify(file))).kartId, 0);
});

test("与 AI 对战从 0 号 KSV 恢复练习车 V1，保留玩家自己的车辆", async () => {
  const { recording } = decodeReplayFile(readFileSync(new URL("../../../testdata/ai-runs/finished.ksv", import.meta.url)));
  const ksv = encodeRunReplay({ record: recording.records[0]! }, { ...recording.players[0]!.equipment, kart: 0 },
    "village_R01", 32, 7);
  let race: ReadySelection | undefined;
  const controller = {
    host: { getLibrary: () => ({ timeAttackGarageCatalog: async () => ({ karts: [legacy, practice], characters: [] }) }),
      getSelection: () => ({ vehicleItemId: 1587 }), getReadyOptions: () => ({}), shell: { current: "Race" } },
    async startRaceFromReady(selection: ReadySelection) { race = selection; },
  } as unknown as ReadyHomeController;
  await startAIVersus(controller, { ksv, trackId: "village_R01", trackPath: "track", riderName: "AI",
    speed: 7, booster: 0, laps: 2, onReturn() {} });
  assert.equal(race?.vehicleItemId, 1587);
  const equipment = storyRaceOf(race)?.ghosts[0]?.equipment;
  assert.equal(equipment?.kart, 0);
  assert.equal(equipment?.systemKey, practice.systemKey);
  assert.equal(equipment?.kartPath, practice.path);
});

test("AI stock choices exclude cardboard identities, including hidden names, without excluding Thunder", () => {
  const thunder = kart(1228, "boxterX", "雷霆 X"), original = kart(1587, "jiying", "疾影迅");
  for (const blocked of [kart(321, "dummyBox", "dummyBox (321)"), kart(795, "dummyBox_facebook", "神秘车辆"),
    kart(886, "dummyBox_facebook2", "其他名字"), kart(123, "renamed", "纸箱车"), kart(124, "renamed", "紙箱 X"),
    kart(51167, "tw51167_dummyBox_facebookX", "紙箱 X(台服)"), { ...original, systemKey: "system" },
    kart(0, "invalid", "invalid"), kart(65536, "invalid", "invalid")])
    assert.equal(aiKartAllowed(blocked), false);
  assert.equal(aiKartAllowed(thunder), true);
  assert.equal(aiKartAllowed(original), true);
  const all = [thunder, original, kart(795, "dummyBox_facebook", "神秘车辆")];
  assert.deepEqual(searchAIKarts(all, ""), [thunder, original]);
  assert.deepEqual(searchAIKarts(all, "1587"), [original]);
  assert.deepEqual(searchAIKarts(all, "雷霆 X"), [thunder]);
});

test("full stock catalog includes unsigned Taiwan kart IDs and native search finds their IDs", () => {
  const taiwan = { ...kart(50119, "tw50119_pig1", "緞帶肥肥 R4(台服)"), kind: "kart" };
  assert.equal(aiKartAllowed(taiwan), true);
  assert.equal(aiKartAllowed(kart(65535, "resource", "resource")), true);
  const host = { options: { stockKartSelection: true }, category: "kart", searchQuery: "50119",
    categoryItems: () => [taiwan] } as unknown as GarageSelectionHost & { categoryItems(): typeof taiwan[] };
  assert.deepEqual(filteredGarageItems(host), [taiwan]);
  assert.deepEqual(garageSubTabs(host).map(tab => tab.value), ["whole", "itemKart", "speedkart"]);
  host.options.stockKartSelection = false;
  assert.deepEqual(filteredGarageItems(host), []);
  assert.equal(garageSubTabs(host).at(-1)?.value, "legacyMuseum");
});

test("Taiwan kart input and v12 replay resolve the same unsigned resource identity", () => {
  const input = readFileSync(new URL("../../../testdata/ai-runs/input.json", import.meta.url), "utf8").replaceAll("1587", "50119");
  assert.equal(parseAIInput(new TextEncoder().encode(input)).kartId, 50119);
  const { recording } = decodeReplayFile(readFileSync(new URL("../../../testdata/ai-runs/taiwan.ksv", import.meta.url)));
  assert.equal(recording.players[0]!.equipment.kart, 50119 - 65536, "legacy codec must retain signed Int16 semantics");
  assert.equal(ghostEquipmentFromKsv(recording.players[0]!.equipment).kart, 50119);
  assert.equal(ghostEquipmentFromKsv({ character: 1, kart: 1587 }).kart, 1587);
});

test("AI 榜固定为标准速度、个人赛，圈数用赛道原本的圈数", () => {
  assert.deepEqual(AI_RUN_RULES, { speed: 7, booster: 0 });
  for (const laps of [1, 2, 3, 9]) assert.equal(aiRunLaps(laps), laps);
  // A track whose resources give no usable count runs two laps, as the time attack itself does.
  for (const missing of [undefined, 0, 10, 2.5, Number.NaN]) assert.equal(aiRunLaps(missing), 2);
});

test("与 AI 对战：完赛且用时比 AI 少才算赢", () => {
  assert.equal(beatsAIRun(98_287, 98_288), true);
  assert.equal(beatsAIRun(98_288, 98_288), false, "the same time is not a win");
  assert.equal(beatsAIRun(98_289, 98_288), false);
  assert.equal(beatsAIRun(0, 98_288), false, "an unfinished race has no time");
  assert.equal(beatsAIRun(90_000, 0), false, "there is nothing to beat without a finished AI run");
});
