import assert from "node:assert/strict";
import test from "node:test";
import { characterArchive } from "./character-archive";
import { encodeTrackXml, makeXml } from "./track-binary-writer";

function entry(id: string, name: string, parent?: string) {
  return {
    containerId: id,
    sourceName: `character_${id}.rho`,
    virtualPath: `character_/${id}/${name}`,
    bytes: async () => encodeTrackXml(makeXml("Character", parent ? { addModelFolder: parent } : {})),
  };
}

test("赛车、车库与小屋共用角色参数指定的附加动作和表情，保留皮肤本身的覆盖", async () => {
  const model = entry("taki_wedding", "model.1s");
  const face = entry("taki", "f00.png");
  const clip = entry("taki", "f08.1s");
  const own = entry("taki_wedding", "f01.png");
  const files = [
    model,
    entry("taki_wedding", "parameter.bml", "TaKi"),
    own,
    entry("taki", "1.png"),
    entry("taki", "costume/set/f00.png"),
    entry("taki", "model.1s"),
    entry("taki", "f01.png"),
    face,
    clip,
    entry("other", "f02.png"),
    entry("other", "f00.png"),
  ];
  const result = await characterArchive(files, model);
  assert.equal(result.get("model.1s"), model);
  assert.equal(result.get("f00.png"), face);
  assert.equal(result.get("f01.png"), own);
  assert.equal(result.get("f08.1s"), clip);
  assert.equal(result.has("1.png"), false);
  assert.equal(result.has("f02.png"), false);
  assert.equal(result.has("costume/set/f00.png"), false);
});

test("没有指定附加目录的角色仅从自己的容器读取", async () => {
  const model = entry("dao", "model.1s");
  for (const parent of [undefined, "../mobi", "mobi/face"]) {
    const files = [model, entry("dao", "parameter.bml", parent), entry("mobi", "f08.1s")];
    assert.deepEqual([...(await characterArchive(files, model)).keys()], ["model.1s", "parameter.bml"]);
  }
});
