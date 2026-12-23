import assert from "node:assert/strict";
import test from "node:test";

test("season channels admit only their original gameplay and freeze its mode, team and item flags", async () => {
  const previous = globalThis.document;
  globalThis.document = { createElement: () => ({ relList: { supports: () => true } }) };
  let formats, library;
  try {
    [formats, library] = await Promise.all([
      import("../src/generated/formats.js"), import("../src/generated/library.js"),
    ]);
  } finally {
    if (previous === undefined) delete globalThis.document;
    else globalThis.document = previous;
  }

  const modes = [
    ["tierSpeed", "tierMatching_speedIndi", 1, "ordinary", false],
    ["tierItem", "tierMatching_itemNewItemIndi", 2, "item", false],
    ["rpSpeed", "bokbulbokSpeedIndi", 29, "rp", false],
    ["rpItem", "bokbulbokItemNewItemIndi", 27, "item", false],
    ["speedDuo", "RotationMode", 68, "ordinary", true],
    ["itemDuo", "RotationMode", 67, "item", true],
    ["miniGround", "RotationMode", 51, "item", true],
    ["miniBoost", "RotationMode", 50, "item", false],
    ["flagIndi", "RotationMode", 8, "item", false],
    ["flagTeam", "flagTeam", 7, "item", true],
  ];
  for (const [gameplay, channelName, modeId, kind, team] of modes) {
    assert.equal(formats.cw(gameplay), true, gameplay);
    assert.doesNotThrow(() => library.MI(gameplay));
    for (const channel of Object.keys(formats.He)) {
      assert.equal(formats.To(gameplay, channel, "p3553"), channel === channelName, gameplay + "/" + channel);
      assert.equal(formats.To(gameplay, channel, "p948"), false);
    }
    for (const old of ["ordinary", "item", "rp", "brave", "deathmatch"])
      assert.equal(formats.To(old, channelName, "p3553"), false, old + "/" + channelName);
    const mode = library.vI(formats.SX({ gameplay, channelName }));
    assert.deepEqual([mode.modeId, mode.kind, mode.team], [modeId, kind, team], gameplay);
    assert.ok(Object.isFrozen(mode));
    assert.doesNotThrow(() => library.Q00(mode));
    assert.throws(() => library.Q00(Object.freeze({ ...mode, team: !team })));
  }
});
