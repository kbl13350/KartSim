// Exports what the rooms' other games put onto the road, and their sounds: the giants' arrow and burst, the flags with their
// portals and arrows, the box of the random karts.
import { c5, y9, s2 as parseBml, T as attribute } from "@game/generated/formats.js";
import { convertUnmappedColorKeys } from "@game/item/item-fx-assets.ts";
import { exportEach, loadStage } from "./load.js";
import { Pack } from "./pack.js";
import { SceneWriter } from "./scene.js";
import { packedSound } from "./sound.js";

const FINE = { step: 1000 / 60, longest: 30000 }, FLAG = "item/teamFlag/", PORTAL = "stage_/flagTeamGame/portal/portal_";
const MODELS = {
  giantArrow: "item/giantEffect/arrow", giantBurst: "item/giantEffect/fired00",
  stay: `${FLAG}zoneFlag`, drop: `${FLAG}GreenFlag`, hang: `${FLAG}GreenFlag_kart`, eat: `${FLAG}fired01`,
  arrowTeam: "stage_/flagTeamGame/arrow", upTeam: "stage_/flagTeamGame/arrow/arrowup", arrowSolo: "stage_/flagIndiGame/arrow", upSolo: "stage_/flagIndiGame/arrow/arrowup",
  runnerFlag: "item/roadBlockFlag/runner_flag",
  red: `${PORTAL}red_0`, blue: `${PORTAL}blue_0`, scoreRed: `${PORTAL}red_1`, scoreBlue: `${PORTAL}blue_1`,
};
const SOUNDS = ["sound_/fx/etc/giantScale.ogg", "sound_/fx/etc/press.ogg", "sound_/fx/item/giantEffect/{itemFx}.ogg", "sound_/fx/surround/mo_돌구르기.ogg",
  `sound_/fx/${FLAG}eaten.ogg`, `sound_/fx/${FLAG}drop.ogg`, "sound_/fx/etc/flag_timewarn.flac",
  "sound_/fx/etc/복불복 상자 사운드.ogg", "sound_/fx/etc/복불복 대박 사운드.ogg", "sound_/fx/etc/복불복 꽝 사운드.ogg"];

await exportEach(async game => {
  const { library } = game, stage = await loadStage(game), textures = new Map();
  const file = path => {
    const found = library.exactCanonicalCandidates(path);
    if (found.length !== 1) throw Error(`${found.length} files ${path}`);
    return found[0].bytes();
  };
  const pack = new Pack(), writer = new SceneWriter(pack, stage.binding.request(stage.environment), { keepBlended: true, fine: FINE, size: 0 }), models = [];
  for (const [key, path] of Object.entries(MODELS)) {
    const decoded = y9(await file(`${path}.1s`));
    convertUnmappedColorKeys(decoded.root);
    const scene = await c5(decoded, library, `${path}.1s`, { id: "item" }, { environment: stage.environment, stageBinding: stage.binding, advanceEnvironment: false, textureCache: textures });
    const at = [writer.objects.length, writer.nodes.length, writer.curves.length];
    writer.collect(scene);
    writer.finish();
    models.push({ key, scene: writer.scenes.length - 1, objects: at[0], nodes: at[1], curves: at[2],
      objectCount: writer.objects.length - at[0], nodeCount: writer.nodes.length - at[1], curveCount: writer.curves.length - at[2] });
  }
  const itemFx = attribute(parseBml(await file("item/giantEffect/item.bml")).children.find(node => node.name === "state" && attribute(node, "name") === "Affect"), "itemFx");
  const sounds = [];
  for (const path of SOUNDS) { const from = path.replace("{itemFx}", itemFx); sounds.push(await packedSound(pack, from, await file(from))); }
  return pack.body({ kind: "arena", models, sounds, objects: writer.objects, scenes: writer.scenes, sceneNodes: writer.nodes, curves: writer.curves });
});
