// Exports riders:  ?list=<item id>-<pose>,…   Pose 0 is the usual seat, 1 that of the bikes. linked-<item id>-0: the character a kart turns into.
// uniform-<uniform>-<item id>-<pose>: a driver of the story or of 挑战赛 in other clothes.
// The model with its bones, the motion clips with the original's keys, and the pictures of the faces; RiderMotion.cs
// plays them as the web client's motion-sequencer.ts and animation-selectors.ts do.
import { exportEach, loadRider, loadStage } from "./load.js";
import { Pack } from "./pack.js";
import { motionClip, skeleton, toonPart } from "./skin.js";

// The bone each child of a character's root hangs on (character-scene-render.js); the last three without a place of their own.
const HUNG = [undefined, [5, true], [5, true], [5, false], [9, false], [14, false]];
const UNIT = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
// Room previews use the character's own expressions and speech, including their face textures.
const ROOM_MOTIONS = ["f01", "f02", "f03", "f04", "f05", "f06", "f07", "f20", "f21"];
let stage;

await exportEach(async (game, item) => {
  stage ??= await loadStage(game);
  const linked = item.startsWith("linked-"), [itemId, animationType] = item.split("-").slice(-2).map(Number);
  const uniform = item.startsWith("uniform-") ? Number(item.split("-")[1]) : 0;
  const room = !linked && !uniform && animationType === 0;
  const { row, ground: rider, paints, missing } = await loadRider(game, stage, itemId, animationType, linked, uniform, room ? ROOM_MOTIONS : []);
  const pack = new Pack(paints), nodes = [], objects = [], environment = stage.binding.request(stage.environment);
  missing.forEach(name => pack.warnings.add(`no ${name}`));
  let bones, body;

  /** A part of the rider at one of its nodes. */
  function part(node, face, mesh, index) {
    const source = node.geometry.value, skinned = !!source.bones;
    if (skinned) {
      const own = skeleton(source);
      if (bones && JSON.stringify(bones) !== JSON.stringify(own)) throw Error("its meshes have different bones");
      bones = own;
      for (let at = index; at > 0; at = nodes[at].parent) if (nodes[at].matrix.some((value, i) => Math.abs(value - UNIT[i]) > 1e-6)) throw Error("its skin is not where its bones are");
    }
    const material = pack.material(mesh.material, environment);
    if (skinned) body ??= pack.materials[material].texture;
    objects.push({ node: index, face, material, ...toonPart(pack, node) });
  }

  (function walk({ value: node }, object, parent, face, hung) {
    const index = nodes.length;
    nodes.push({ name: node.name, parent, bone: hung ? hung[0] : -1, visible: node.nodeEnabled !== 0, matrix: hung && !hung[1] ? UNIT : rider.places.get(object) });
    face ||= node.name === "face";
    const drawn = node.className === "ReToonRigid" || node.className === "ReToonSkinned";
    if (drawn) part(node, face, object.children[0], index);
    node.children.forEach((child, at) => walk(child, object.children[at + (drawn ? 2 : 0)], index, face, parent < 0 ? HUNG[at] : undefined));
  })(rider.model.root, rider.scene.getDecorationOwner(), -1, false);
  if (!objects.length) throw Error("the rider has no parts");

  // Keep the racing pose unchanged. Room previews play the full f00 between actions.
  const clips = [...rider.motions].filter(([name]) => !room || !ROOM_MOTIONS.includes(name))
    .map(([name, { root: { value: clip } }]) => motionClip(pack, name, clip, name === "f00"));
  const roomClips = room ? ["f00", ...ROOM_MOTIONS].map(name => motionClip(pack, name, rider.motions.get(name).root.value)) : undefined;
  return pack.body({ kind: "rider", id: item, title: row.title ?? row.name ?? "", rider: { pose: linked ? 2 : animationType, nodes, objects, clips,
    roomClips, bones, body, faces: [...rider.faces].map(([face, texture]) => ({ face, texture: pack.texture(texture) })) } });
});
