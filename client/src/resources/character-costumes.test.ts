import assert from "node:assert/strict";
import test from "node:test";
import { SR as resolveFaces } from "../generated/formats.js";
import { costumeTables, dressCharacter, fallbackFaceSources, uniformRiders } from "./character-costumes";
import { encodeTrackXml, makeXml } from "./track-binary-writer";

const driver = { internalId: "Dao", uniform: "skin", itemId: 2 };

function fixtures() {
  let reads = 0;
  const descriptor = (name: string, sourceName: string, rider: string, uniform: string) => ({
    sourceName, name, bytes: async () => {
      ++reads;
      return encodeTrackXml(makeXml("costume", {}, [makeXml(rider, {}, [makeXml(uniform)])]));
    },
  });
  const library = {
    files: [descriptor("costume.bml", "character_.rho", "Bazzi", "jersey"),
      descriptor("costumeSet.bml", "season_costumes.rho", "Dao", "mummy")],
    itemTableGarageDefinitions: async () => [
      { kind: "pet", itemId: 149, internalId: "cat" },
      { kind: "uniform", itemId: 149, internalId: "mummy" },
      { kind: "uniform", itemId: 3, internalId: "jersey" },
    ],
  };
  return { library, reads: () => reads };
}

test("the preview, driver and export share both costume tables per library and respect name case", async () => {
  const { library, reads } = fixtures();
  const [index, again] = await Promise.all([uniformRiders(library), uniformRiders(library)]);
  assert.equal(index, again);
  assert.equal((await costumeTables(library)).length, 2);
  assert.deepEqual(index, new Map([["jersey", new Set(["Bazzi"])], ["mummy", new Set(["Dao"])]]));
  assert.equal(reads(), 2);
  assert.equal(index.get("mummy")?.has("dao"), false);
  assert.notEqual(await uniformRiders(fixtures().library), index);
});

test("equipping and removing a uniform never changes the original rider or replaces another character", async () => {
  const { library, reads } = fixtures();
  const load = async (item: typeof driver) => item;
  assert.equal((await dressCharacter(library, driver, 0, load)).rider, driver);
  assert.equal(reads(), 0);
  const result = await dressCharacter(library, driver, 149, load);
  assert.deepEqual(result, { rider: { ...driver, uniform: "mummy" }, unavailable: false });
  for (const id of [3, 999]) {
    const mismatch = await dressCharacter(library, driver, id, load);
    assert.equal(mismatch.rider, driver);
    assert.equal(mismatch.unavailable, true);
  }
  assert.equal((await dressCharacter(library, driver, 0, load)).rider.uniform, "skin");
  assert.equal(reads(), 2);
});

test("an incomplete outfit falls back once while an error in the base rider still propagates", async () => {
  const { library } = fixtures();
  const calls: string[] = [];
  const worn = await dressCharacter(library, driver, 149, async item => {
    calls.push(item.uniform);
    if (item.uniform === "mummy") throw Error("missing face");
    return item;
  });
  assert.deepEqual(calls, ["mummy", "skin"]);
  assert.equal(worn.unavailable, true);
  assert.equal(worn.rider, driver);
  await assert.rejects(dressCharacter(library, driver, 3, async () => { throw Error("base"); }), /base/);
});

test("a costume can use its neutral face for missing room expressions without hiding a corrupt face", () => {
  const costume = { kind: "costume-set", faceFolder: "suit" };
  const files = ["suit/f00.png", "suit/f01.png"];
  const sources = fallbackFaceSources(files, costume, [0, 1, 9, 18], resolveFaces);
  assert.deepEqual(sources.get(1), { kind: "direct", image: files[1] });
  for (const id of [9, 18]) assert.deepEqual(sources.get(id), { kind: "direct", image: files[0] });
  assert.throws(() => fallbackFaceSources(files, { ...costume, kind: "base" }, [0, 9], resolveFaces), /f09/);
  const split = ["suit/f00_0.png", "suit/f00_1.png", "suit/f01_0.png"];
  assert.throws(() => fallbackFaceSources(split, costume, [0, 9, 1], resolveFaces), /f01/);
});
