// Exports the stand on which the winners of a race with others are shown (award-podium-scene.ts in the web client): its two
// forms with their places, the confetti, and what shows that a racer reached a new level.
import { Matrix4, Quaternion, Vector3 } from "three";
import { tw as AwardScene } from "@game/generated/formats.js";
import { LEVEL_UP_EFFECT_PATH } from "@game/resources/award-podium-scene.ts";
import { exportEach, loadStage } from "./load.js";
import { Pack } from "./pack.js";
import { SceneWriter } from "./scene.js";
import { packedSound } from "./sound.js";

const LEVEL_UP_SOUND = "sound_/fx/etc/levelup.flac", FINE = { step: 1000 / 60, longest: 12000 };

/** Where a kart stands, in the stand's frame. */
function place({ position: [x, y, z], transform: [right, forward, up], scale }) {
  const turned = new Matrix4().makeRotationX(-Math.PI / 2);
  const matrix = new Matrix4().set(...right, 0, ...forward, 0, ...up, 0, 0, 0, 0, 1).premultiply(turned).multiply(turned.clone().invert());
  return new Matrix4().compose(new Vector3(x, z, -y), new Quaternion().setFromRotationMatrix(matrix), new Vector3(scale[0], scale[2], scale[1])).toArray();
}

await exportEach(async game => {
  const { library } = game, stage = await loadStage(game), options = { environment: stage.environment, stageBinding: stage.binding };
  const pack = new Pack(), writer = new SceneWriter(pack, stage.binding.request(stage.environment), { keepBlended: true, fine: FINE, size: 0 }), models = [], stands = [];
  const add = (key, scene) => {
    const at = [writer.objects.length, writer.nodes.length, writer.curves.length];
    writer.collect(scene);
    writer.finish();
    models.push({ key, scene: writer.scenes.length - 1, objects: at[0], nodes: at[1], curves: at[2],
      objectCount: writer.objects.length - at[0], nodeCount: writer.nodes.length - at[1], curveCount: writer.curves.length - at[2] });
  };
  for (const mode of ["individual", "team"]) {
    const award = await AwardScene.load(library, { mode, map: options });
    add(mode, award.render);
    stands.push({ winners: award.slots.map(slot => ({ place: place(slot) })), levels: award.levelSlots.map(slot => ({ place: place(slot) })) });
    if (mode === "team") continue;
    add("confetti", award.confetti);
    add("levelUp", await award.createLevelUpEffect());
  }
  const file = library.exactCanonicalCandidates(LEVEL_UP_SOUND);
  if (file.length !== 1) throw Error(`${file.length} files ${LEVEL_UP_SOUND} for ${LEVEL_UP_EFFECT_PATH}`);
  return pack.body({ kind: "award", models, stands, sounds: [await packedSound(pack, LEVEL_UP_SOUND, await file[0].bytes())],
    objects: writer.objects, scenes: writer.scenes, sceneNodes: writer.nodes, curves: writer.curves });
});
