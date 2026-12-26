// Exports karts without their riders:  ?list=<item id>,…   (0 is the practice kart)
import { Scene } from "three";
import { J5 } from "@game/generated/formats.js";
import { around } from "./around.js";
import { exportEach, kartView, loadKart, loadStage } from "./load.js";
import { Pack } from "./pack.js";

let stage;

await exportEach(async (game, item) => {
  stage ??= await loadStage(game);
  const { identity, ground: asset, paints } = await loadKart(game, stage, Number(item));
  const pack = new Pack(paints), view = kartView(asset, new Scene()), wheels = view.wheelPresentation;
  const root = view.modelMount.children[0], animation = asset.imported.animation;
  const { bySource } = asset.imported.renderScene, kart = J5(asset.imported.model), own = bySource.get(kart), mount = bySource.get(kart.children[6]?.value);
  if (!mount && !identity.hideChar) throw Error("the kart has no rider mount");
  mount?.clear();

  // ---- the kart's node tree. Its batched body mesh repeats the single parts, so the parts are what is exported.
  const nodes = [], indexOf = new Map(), objects = [];
  const sources = new Map([...bySource].map(([source, object]) => [object, source]));
  const walk = (object, parent) => {
    const index = nodes.length;
    indexOf.set(object, index);
    if (object.matrixAutoUpdate) object.updateMatrix();
    nodes.push({ name: object.name, parent, matrix: object.matrix.toArray(), visible: object.isMesh ? true : object.visible });
    const toon = object.isMesh && object.material.uniforms?.toonEnv && !object.geometry.attributes.aPartIndex, list = sources.get(object)?.className === "ReTriList";
    const shape = toon && Pack.toon(object, sources.get(object.parent).geometry.value);
    if (shape && shape.indices.length) objects.push({ node: index, mesh: pack.mesh(object.name, shape),
      material: pack.material(object.material, stage.binding.request(stage.environment)), outline: !!object.parent.children[1]?.material?.uniforms.viewportPx });
    if (list) objects.push({ node: index, mesh: pack.mesh(object.name, Pack.geometry(object)), material: pack.material(object.material) });
    for (const child of object.children) walk(child, index);
  };
  walk(root, -1);

  // ---- transform animations: the original's keys, which KartMotion.cs evaluates as the web client's animation does
  const clips = [], names = [], scene = asset.imported.scene, view32 = record => new DataView(record.buffer, record.byteOffset);
  if (animation?.hasClip(0)) {
    // Which node a channel moves is only told by what the game asks for.
    animation.scene = { nodes: { get: name => { names.push(name); } } };
    animation.applyClip(animation.clips[0], 0);
    animation.scene = scene;
  }
  for (let state = 0; state < 8; state++) {
    if (!animation?.hasClip(state)) continue;
    const { sequence, maximum, span } = animation.clips[state], tracks = [], keys = [];
    sequence.channels.forEach((channel, at) => {
      const node = scene.nodes.get(names[at]);
      if (!node) return;
      const move = channel.prs.value, seen = channel.visibility.value, turn = move.rotation?.value.components ?? [];
      const lists = [move.position?.value, ...[0, 1, 2].map(axis => turn[axis]), move.scale?.value];
      // Every key is a time and three numbers: a place or a size, or an angle with its slopes before and after.
      for (const list of lists) for (const record of list?.records ?? []) {
        const row = view32(record), smooth = list.category === "vec3" || list.keyType === 0;
        keys.push(row.getUint32(0, true), row.getFloat32(4, true), smooth ? row.getFloat32(8, true) : 0, smooth ? row.getFloat32(12, true) : 0);
      }
      const visible = seen.visibility.value.records;
      for (const record of visible) keys.push(view32(record).getUint32(0, true), record[4], 0, 0);
      const index = indexOf.get(node.object), { translation, basis, scale } = node.source.transform;
      Object.assign(nodes[index], { visible: node.source.nodeEnabled !== 0,
        matrix: [...[0, 1, 2].flatMap(column => [...[0, 1, 2].map(row => basis[row][column] * scale[column]), 0]), ...[0, 1, 2].map(row => translation[row]), 1] });
      tracks.push({ node: index, cycle: move.base.cycleMode, phase: move.base.phase, spans: [...move.firstLastCache],
        steps: turn.map(list => list.keyType === 3), seenCycle: seen.base.cycleMode, seenPhase: seen.base.phase,
        counts: [...lists.map(list => list?.records.length ?? 0), visible.length] });
    });
    clips.push({ state, duration: maximum, span, tracks, keys: pack.blob(new Float32Array(keys)) });
  }

  // Some karts have a character of their own in place of the rider; while it shows itself, the kart's `body` vanishes.
  const linked = identity.linkCharacterId ?? 0, balloon = own.children.findIndex(child => child.name === "balloon"), body = [];
  if (linked) {
    if (balloon < 0) throw Error("no balloon marks the end of its body");
    nodes[indexOf.get(own.children[balloon])].visible = false;
    body.push(...own.children.slice(0, balloon).filter(child => child !== mount).map(child => indexOf.get(child)));
  }

  const wheelOf = wheel => ({ node: indexOf.get(wheel.object) ?? -1, scale: Object.values(wheel.source.transform.scale).slice(0, 3) });
  return pack.body({ kind: "kart", id: item, title: identity.title ?? identity.name ?? "", nodes, objects, clips,
    ...await around(game, asset, pack, indexOf), linked, alwaysLinked: !!identity.alwaysLinkCharacter, body,
    mount: mount && !identity.hideChar ? indexOf.get(mount) : -1, riderSize: asset.visual.onCharacterSize, riderPose: identity.characterAniType ?? 0,
    reverse: !!asset.visual.reverse, wheelFixed: !!asset.visual.wheelFixed, ignoreWheelSteer: !!asset.visual.ignoreWheelSteer,
    wheels: wheels.mainWheels.map(wheelOf), handle: wheelOf(wheels.handle), extraWheels: wheels.extWheels.filter(Boolean).map(wheelOf),
    extraSteers: wheels.extSteers.filter(Boolean).map(wheelOf), extraWheelType: asset.visual.extWheelType, extraWheelSpeed: asset.visual.extWheelSpeed,
    autoCharge: !!asset.visual.isTransformAutoCharge, autoChargeSpeed: asset.visual.autoChargeLowSpeed, transformTime: asset.visual.transformTime });
});
