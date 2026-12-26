// Writes an assembled scene (an item's model, a track's traps) into a pack: what stands still as merged meshes, what
// moves as nodes with their curves.
import { Matrix4, PerspectiveCamera } from "three";
import { updateMaterialEntry } from "@game/generated/formats.js";
import { START, colorCurve, keyCurve, morphCurve, nodeMotion } from "./motion.js";
import { Pack } from "./pack.js";

const CELL = 120;  // metres: opaque scenery is merged per material and cell, so Unity can still cull it
const cell = (x, size) => size ? Math.floor(x / size) : 0;

export class SceneWriter {
  objects = []; scenes = []; nodes = []; curves = []; checks = [];
  #groups = new Map(); #entryOf = new Map();

  /** `keepBlended`: blended parts keep their node even if it stands still (it says how they are sorted). `fine`: how
   *  motion.js samples it. `size`: of the cells, 0 for none. */
  constructor(pack, environment, { keepBlended = false, fine, size = CELL } = {}) {
    Object.assign(this, { pack, environment, keepBlended, fine, size });
    this.camera = new PerspectiveCamera(60, 16 / 9, 0.1, 100000);
    this.camera.updateMatrixWorld(true);
  }

  #material(mesh, sky) {
    const { pack, curves, fine } = this, material = mesh.material, count = pack.materials.length, index = pack.material(material, this.environment, sky);
    const entry = this.#entryOf.get(material);
    if (index < count || !entry?.needsUpdate) return index;
    const add = (channel, curve) => { if (curve) curves.push({ material: index, channel, curve }); };
    entry.state.uvControllers?.forEach((controller, channel) => add(channel, keyCurve(pack, controller, fine)));
    if (entry.state.alphaController && !entry.toon) add(5, keyCurve(pack, entry.state.alphaController, fine, true));
    const colors = [1, 3].map(slot => entry.materialControllers?.[slot]).filter(Boolean);
    if (colors.length && material.uniforms.materialColor) {
      entry.materialControllers.forEach(controller => controller?.reset(START));
      add(6, colorCurve(pack, colors, now => { updateMaterialEntry(entry, now); return material.uniforms.materialColor.value.toArray(); }, fine));
    }
    return index;
  }

  put(mesh, geometry, sky) {
    if (!geometry.indices.length) return;
    const groups = this.#groups, material = this.#material(mesh, sky), p = geometry.positions, n = p.length / 3;
    let cx = 0, cz = 0; for (let i = 0; i < p.length; i += 3) { cx += p[i]; cz += p[i + 2]; }
    // Blended objects keep their own mesh: Unity sorts them by distance like the game does.
    const key = this.pack.materials[material].blend || sky ? `one|${groups.size}` : `${material}|${cell(cx / n, this.size)}|${cell(cz / n, this.size)}`;
    if (!groups.has(key)) groups.set(key, { material, name: mesh.name, parts: [], sky });
    groups.get(key).parts.push(geometry);
  }

  /** `only`: the source nodes at the top of what is wanted (all without it), `meshes: false`: where they are, not what is seen
   *  there. Returns the pack's node of a source node. */
  collect(scene, { sky = false, only, meshes = true, start = () => scene.reset(START) } = {}) {
    const { pack, camera, objects, nodes, fine } = this, store = scene.store, state = [];
    start();
    scene.update(START, camera);  // without the picture's size: with it, toon bodies are cut down to what this camera sees
    if (!store) return undefined;
    for (const entry of scene.materialEntries) { this.#entryOf.set(entry.material, entry); if (entry.needsUpdate) updateMaterialEntry(entry, START); }
    const morphs = new Map(scene.morphControllers.map(controller => [controller.geometry, controller]));
    const sceneIndex = this.scenes.push({ matrix: scene.object.matrixWorld.toArray(), sky }) - 1;
    for (let index = 0; index < store.count; index++) {
      const source = store.source[index], parent = store.parent[index], above = parent < 0 ? { shown: true, moves: false, wanted: !only || only.has(source), world: new Matrix4() } : state[parent];
      const own = { shown: !meshes || above.shown && source.nodeEnabled !== 0, moves: false, wanted: above.wanted, matrix: store.serializedLocal[index].toArray(), billboard: -1 };
      state.push(own);
      if (!own.shown || !own.wanted) continue;
      if (store.prs[index]) { const motion = nodeMotion(pack, store.prs[index], store.prsFallback[index], fine); own.matrix = motion.matrix; own.move = motion.move; own.above = motion.above; }
      if (source.className === "ReBillboard") own.billboard = source.orientationMode ?? 0;
      const visibility = store.visibility[index];
      if (visibility && meshes) {
        own.seen = keyCurve(pack, visibility, fine);
        visibility.reset(START);
        if (!own.seen && visibility.update(START) === 0) { own.shown = false; continue; }
      }
      own.world = above.world.clone();
      for (const { matrix } of [...own.above ?? [], own]) own.world.multiply(new Matrix4().fromArray(matrix));
      own.moves = above.moves || !!own.move || own.above?.some(({ move }) => move) || !!own.seen || own.billboard >= 0;
    }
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
    for (let index = 0; meshes && index < store.count; index++) {
      const own = state[index], source = store.source[index], toon = source.className === "ReToonRigid", lined = toon && !store.object[index].isMesh;
      const mesh = lined ? store.object[index].children[0] : store.object[index];  // the other child is its outline
      if (!mesh?.isMesh || !own.shown || !own.wanted || !mesh.geometry.attributes.position) continue;
      const morph = morphs.get(mesh.geometry);
      if (!morph && !own.moves && !toon && !(this.keepBlended && mesh.material.transparent)) {
        this.put(mesh, Pack.geometry(mesh, scene.object.matrixWorld.clone().multiply(own.world)), sky);
        continue;
      }
      const channel = morph?.channel === "uv" ? "uvs" : "positions";
      const shape = morph && morphCurve(pack, morph, () => Pack.geometry(mesh)[channel]);
      if (morph) { morph.reset(START); morph.update(START); }
      const geometry = toon ? Pack.toon(mesh, source.rigidGeometry) : Pack.geometry(mesh);
      if (geometry.indices.length)
        objects.push({ mesh: pack.mesh(mesh.name, geometry), material: this.#material(mesh, sky), sky, node: nodeOf(index), shape, shapeUv: channel === "uvs", outline: lined, bias: source.sortDepthBias, first: mesh.userData.first });
    }
    this.last = { state, nodeOf };
    return source => { const index = store.indexBySource.get(source); return index === undefined || !state[index].shown ? -1 : nodeOf(index); };
  }

  /** The meshes of what stands still; once, after everything is collected. */
  finish() {
    for (const group of this.#groups.values())
      this.objects.push({ mesh: this.pack.mesh(group.name, Pack.merge(group.parts)), material: group.material, sky: group.sky, node: -1 });
    this.#groups.clear();
  }
}
