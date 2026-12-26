// Exports tracks with everything that moves on them:  ?list=<id>,…
import { Matrix3, Matrix4, PerspectiveCamera, Vector3 } from "three";
import { sortRecord, updateMaterialEntry } from "@game/generated/formats.js";
import { loadLensFlareEffect } from "@game/vehicle/lens-flare.ts";
import { loadSnowScreenEffect } from "@game/vehicle/snow-screen-effect.ts";
import { decodePngRgba } from "@game/resources/png-decoder.ts";
import { exportEach, loadTrack } from "./load.js";
import { checkMotion } from "./check.js";
import { START, colorCurve, keyCurve, morphCurve, nodeMotion } from "./motion.js";
import { Pack } from "./pack.js";
import { trackShow, warpCamera } from "./trackshow.js";

const CELL = 120;  // metres: opaque scenery is merged per material and cell, so Unity can still cull it

await exportEach(async (game, id, query) => {
  const map = await loadTrack(game, id);
  // The model that is drawn (the Christmas one on the ice tracks): the exporter compares it with the physics', which a room has not.
  if (map.path) await fetch(`/out/model/${id}`, { method: "POST", body: await game.library.get(map.path).bytes() });
  const pack = new Pack(), environment = map.stageBinding.request(map.environment);
  const groups = new Map(), objects = [], scenes = [], nodes = [], curves = [], blinds = [], entryOf = new Map(), made = [];
  const camera = new PerspectiveCamera(60, 16 / 9, 0.1, 100000);
  camera.updateMatrixWorld(true);

  const addMaterial = (mesh, sky) => {
    const material = mesh.material, count = pack.materials.length, index = pack.material(material, environment, sky);
    const entry = entryOf.get(material);
    made[index] ??= material.id;
    if (index < count || !entry?.needsUpdate) return index;
    const add = (channel, curve) => { if (curve) curves.push({ material: index, channel, curve }); };
    entry.state.uvControllers?.forEach((controller, channel) => add(channel, keyCurve(pack, controller)));
    if (entry.state.alphaController && !entry.toon) add(5, keyCurve(pack, entry.state.alphaController));
    const colors = [1, 3].map(slot => entry.materialControllers?.[slot]).filter(Boolean);
    if (colors.length && material.uniforms.materialColor) {
      entry.materialControllers.forEach(controller => controller?.reset(START));
      add(6, colorCurve(pack, colors, now => { updateMaterialEntry(entry, now); return material.uniforms.materialColor.value.toArray(); }));
    }
    return index;
  };
  // What is seen through is drawn by the depth of its origin, moved by its bias; equals in the order of the scene.
  const turns = new Map();
  const turnOf = (mesh, material, world) => {
    if (material !== undefined && !pack.materials[material].blend) return {};
    const { bias, keyOffset } = sortRecord(mesh);
    return { bias: bias + keyOffset, turn: turns.get(mesh), origin: world ? world.elements.slice(12, 15) : [0, 0, 0] };
  };
  // `unit`: what a blind hides as a whole (blinds below); its parts stay apart from the others'.
  const put = (mesh, geometry, sky, unit, world = mesh.matrixWorld) => {
    if (!geometry.indices.length) return;
    const material = addMaterial(mesh, sky), p = geometry.positions, n = p.length / 3;
    let cx = 0, cz = 0; for (let i = 0; i < p.length; i += 3) { cx += p[i]; cz += p[i + 2]; }
    // Blended objects keep their own mesh: Unity sorts them by distance like the game does.
    const key = pack.materials[material].blend || sky ? `one|${groups.size}` : unit ? `${material}|unit ${unit.index}`
      : `${material}|${Math.floor(cx / n / CELL)}|${Math.floor(cz / n / CELL)}`;
    if (!groups.has(key)) groups.set(key, { material, name: mesh.name, parts: [], sky, box: unit?.box, ...turnOf(mesh, material, world) });
    groups.get(key).parts.push(geometry);
  };

  const checks = [];
  let watching;
  const collect = (root, scene, sky) => {
    scene.reset(START);
    scene.update(START, camera);  // with the picture's size toon parts would be cut down to what this camera sees
    root.updateMatrixWorld(true);
    root.traverse(object => turns.set(object, turns.size));
    const store = scene.store, state = [], known = new Set();
    if (store) {
      for (const entry of scene.materialEntries) { entryOf.set(entry.material, entry); if (entry.needsUpdate) updateMaterialEntry(entry, START); }
      const morphs = new Map(scene.morphControllers.map(controller => [controller.geometry, controller]));
      const sceneIndex = scenes.push({ matrix: scene.object.matrixWorld.toArray(), sky }) - 1;
      for (let index = 0; index < store.count; index++) {
        const source = store.source[index], parent = store.parent[index], above = parent < 0 ? { shown: true, moves: false, world: new Matrix4() } : state[parent];
        const own = { shown: above.shown && source.nodeEnabled !== 0, moves: false, matrix: store.serializedLocal[index].toArray(), billboard: -1 };
        state.push(own);
        if (!own.shown) continue;
        if (store.prs[index]) { const motion = nodeMotion(pack, store.prs[index], store.prsFallback[index]); own.matrix = motion.matrix; own.move = motion.move; own.above = motion.above; }
        if (source.className === "ReBillboard") own.billboard = source.orientationMode ?? 0;
        const visibility = store.visibility[index];
        if (visibility) {
          own.seen = keyCurve(pack, visibility);
          visibility.reset(START);
          if (!own.seen && visibility.update(START) === 0) { own.shown = false; continue; }
        }
        own.world = above.world.clone();
        for (const { matrix } of [...own.above ?? [], own]) own.world.multiply(new Matrix4().fromArray(matrix));
        // Some curves are broken (NaN): their parts are nowhere, and must not mix up the order of the others.
        if (!own.world.elements.every(Number.isFinite)) { own.shown = false; continue; }
        own.moves = above.moves || !!own.move || own.above?.some(({ move }) => move) || !!own.seen || own.billboard >= 0;
      }
      // Blinds: quads (the original's black planes) that hide whatever stands wholly behind them, by its bounds.
      for (const { vertices, planeNormal, edgeEnabled } of scene.blackPlanes) {
        const corner = new Vector3(), corners = vertices.flatMap(vertex => corner.fromArray(vertex).applyMatrix4(scene.object.matrixWorld).toArray());
        const normal = new Vector3().fromArray(planeNormal).applyMatrix3(new Matrix3().getNormalMatrix(scene.object.matrixWorld)).normalize();
        blinds.push({ corners, normal: normal.toArray(), edges: [...edgeEnabled] });
      }
      const unitOf = index => {
        if (!scene.blackPlanes.length) return undefined;
        // Below a node that is judged as a whole its children are not looked at.
        let unit = index;
        for (let at = store.parent[index]; at >= 0; at = store.parent[at]) if ([2, 3].includes(store.cullingTraversalMode[at])) unit = at;
        const bounds = store.cullingTraversalMode[unit] === 1 ? undefined : store.runtimeBounds[unit];
        return { index: unit, box: bounds?.kind === "ordinary" ? [...bounds.min, ...bounds.max] : undefined };
      };
      const nodeOf = index => {
        if (index < 0) return -1;
        const own = state[index];
        if (own.node === undefined) {
          let parent = nodeOf(store.parent[index]);
          for (const { matrix, move } of own.above ?? []) parent = nodes.push({ scene: sceneIndex, parent, matrix, billboard: -1, move }) - 1;
          own.node = nodes.push({ scene: sceneIndex, parent, matrix: own.matrix, billboard: own.billboard, move: own.move, seen: own.seen }) - 1;
        }
        return own.node;
      };
      for (let index = 0; index < store.count; index++) {
        const own = state[index], toon = store.source[index].className === "ReToonRigid";
        const [mesh, line] = toon && !store.object[index].isMesh ? store.object[index].children : [store.object[index]];
        known.add(store.object[index]);
        if (!mesh.isMesh || !own.shown || !mesh.geometry.attributes.position) continue;
        const morph = morphs.get(mesh.geometry);
        const world = scene.object.matrixWorld.clone().multiply(own.world);
        if (!morph && !own.moves && !toon) { put(mesh, Pack.geometry(mesh, world), sky, unitOf(index), world); continue; }
        const channel = morph?.channel === "uv" ? "uvs" : "positions";
        const shape = morph && morphCurve(pack, morph, () => Pack.geometry(mesh)[channel]);
        if (morph) { morph.reset(START); morph.update(START); }
        const geometry = toon ? Pack.toon(mesh, store.source[index].rigidGeometry) : Pack.geometry(mesh);
        if (!geometry.indices.length) continue;
        const material = addMaterial(mesh, sky), object = { mesh: pack.mesh(mesh.name, geometry), material, sky, node: nodeOf(index) };
        objects.push({ ...object, shape, shapeUv: channel === "uvs", ...turnOf(mesh, material) });
        if (line) objects.push({ ...object, outline: true, ...turnOf(line) });
      }
      if (!sky) watching = warpCamera(scene, nodeOf);
    }
    if (query.has("check") && store) checks.push(() => checkMotion(pack, scene, camera, state, nodes));
    root.traverse(mesh => {
      if (!mesh.isMesh || known.has(mesh) || !mesh.geometry.attributes.position || !mesh.material.uniforms?.baseMap) return;
      // An outline of a mesh above, or an item on a carrier (itemtrack.js).
      for (let o = mesh.parent; o; o = o.parent) if (known.has(o) || o.name.startsWith("hazardItem:")) return;
      pack.warnings.add(`an extra object stands still: ${mesh.name}`);
      put(mesh, Pack.geometry(mesh, mesh.matrixWorld), sky);
    });
  };
  collect(map.world.group, map.renderScene, false);
  if (map.world.skydome) collect(map.world.skydome, map.skydome, true);
  const triangles = new Map(), over = new Set();
  for (const { name, parts, ...group } of groups.values()) {
    const geometry = Pack.merge(parts), { positions, indices } = geometry, id = made[group.material];
    if (!group.sky && !pack.materials[group.material].blend) for (let i = 0; i < indices.length; i += 3) {
      const key = [0, 1, 2].map(corner => [0, 1, 2].map(axis => Math.round(positions[indices[i + corner] * 3 + axis] * 1000)).join()).sort().join(" ");
      const other = triangles.get(key) ?? id;
      if (other !== id) over.add(Math.max(other, id));
      triangles.set(key, Math.min(other, id));
    }
    objects.push({ mesh: pack.mesh(name, geometry), node: -1, ...group });
  }

  // Solid parts are drawn in the order in which their materials were made. It shows where some write no depth (whatever comes
  // after covers them) and where two have a triangle in common, as a zebra crossing on its road: the later one is seen.
  const solid = objects.filter(({ material, outline }) => !outline && !pack.materials[material].blend);
  const flat = [...new Set([...over, ...solid.filter(({ sky, material }) => !sky && !pack.materials[material].depthWrite).map(({ material }) => made[material])])];
  for (const object of solid) {
    const id = made[object.material];
    object.turn = object.sky ? solid.filter(({ sky, material }) => sky && made[material] < id).length
      : -2 * flat.filter(other => other > id).length - (flat.includes(id) ? 1 : 0);
  }

  if (checks.length) return (await Promise.all(checks.slice(0, 1).map(check => check()))).join("\n");

  const show = await trackShow(game, map, pack, environment, { objects, scenes, nodes, curves });
  const settings = map.renderScene.settings ?? {}, far = settings.cameraFar ?? 300, fog = settings.fog;
  // world.js kv(): mode 3 is linear, 1 exponential, 2 exponential squared. The colour is the track's own: the web client's race
  // renderer writes what it is given (generated/app.js: outputColorSpace: qe, three's LinearSRGBColorSpace).
  const fogOut = !fog || ![1, 2, 3].includes(fog.mode) ? { mode: 0, color: [0, 0, 0], start: 0, end: 1, density: 0 }
    : { mode: fog.mode, color: [fog.r / 255, fog.g / 255, fog.b / 255], start: (fog.start ?? 0.5) * far, end: (fog.end ?? 1) * far,
      density: (fog.density ?? 1) / far };
  const { rainEnabled: rain, rainOnStart, snowEnabled: snow } = map.data.weather, flare = !!map.lensFlarePoint;
  const pictureOf = async load => pack.texture(await load(game.library, decodePngRgba, (_, texture) => texture));
  const weather = { rain, rainOnStart, snow, flare,
    snowPicture: snow ? await pictureOf((library, decode, make) => loadSnowScreenEffect(library, undefined, decode, make)) : -1,
    flarePicture: flare ? await pictureOf((library, decode, make) => loadLensFlareEffect(library, map.lensFlarePoint, decode, make)) : -1,
    sun: flare ? [map.lensFlarePoint[0], map.lensFlarePoint[2], -map.lensFlarePoint[1]] : [0, 0, 0] };
  const route = map.data.sections.flatMap(section => section.frames.flatMap(frame => [frame.position.x, frame.position.y, frame.position.z]));
  const body = pack.body({ kind: "track", id, title: map.title, cameraFar: far, fog: fogOut, objects, scenes, sceneNodes: nodes, curves, blinds, weather, warpCamera: watching, ...show,
    surfaces: map.data.sections.map(section => section.surface),
    route: pack.blob(new Float32Array(route)) });
  map.world.dispose?.();
  return body;
});
