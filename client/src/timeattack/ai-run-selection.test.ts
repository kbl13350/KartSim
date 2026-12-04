import assert from "node:assert/strict";
import test from "node:test";
import { aiKartAllowed, searchAIKarts, type AIKart } from "./ai-run-selection";

const kart = (itemId: number, internalId: string, title: string): AIKart => ({ itemId, internalId, title, path: `kart_/${internalId}` });
test("AI stock choices exclude cardboard identities, including hidden names, without excluding Thunder", () => {
  const thunder = kart(1228, "boxterX", "雷霆 X"), original = kart(1587, "jiying", "疾影迅");
  for (const blocked of [kart(321, "dummyBox", "dummyBox (321)"), kart(795, "dummyBox_facebook", "神秘车辆"),
    kart(886, "dummyBox_facebook2", "其他名字"), kart(123, "renamed", "纸箱车"), kart(124, "renamed", "紙箱 X"),
    kart(51167, "tw51167_dummyBox_facebookX", "紙箱 X(台服)"), { ...original, systemKey: "system" }])
    assert.equal(aiKartAllowed(blocked), false);
  assert.equal(aiKartAllowed(thunder), true);
  assert.equal(aiKartAllowed(original), true);
  const all = [thunder, original, kart(795, "dummyBox_facebook", "神秘车辆")];
  assert.deepEqual(searchAIKarts(all, ""), [thunder, original]);
  assert.deepEqual(searchAIKarts(all, "1587"), [original]);
  assert.deepEqual(searchAIKarts(all, "雷霆 X"), [thunder]);
});
