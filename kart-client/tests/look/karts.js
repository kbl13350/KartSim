// Draws karts as the web client does, for tests/kart_look.py:  ?list=<item id>,…&size=1080&paint=1
// Posts /out/frames/<id> (JSON: the cameras) and /out/shot/<id>/<n> (RGBA rows from the bottom) for each picture.
import { Box3, LinearSRGBColorSpace, NoToneMapping, PerspectiveCamera, Scene, Vector3, WebGLRenderer } from "three";
import { f4, J5, Pp } from "@game/generated/formats.js";
import { ExhaustSmoke, fr as Shadow, LampFlares } from "@game/generated/vehicle.js";
import { kartView, loadGame, loadStage } from "../../tools/export/load.js";

const query = new URLSearchParams(location.search), SIZE = Number(query.get("size")), BACK = Number(query.get("back"));
const paint = Number(query.get("paint")), FOV = 26, STEP = 16, DRIVE = query.get("drive") === "1";
// Which way the camera looks from, and the moment: seconds since the kart opened (0: at rest).
const VIEWS = query.get("views").split(";").map(view => view.split(",").map(Number));

export function camera(box, yaw, pitch) {
  const eye = new PerspectiveCamera(FOV, 1, 0.3, 100), middle = box.getCenter(new Vector3()), size = box.getSize(new Vector3());
  const distance = size.length() / 2 / Math.sin(FOV * Math.PI / 360) * 0.86, r = Math.PI / 180;
  eye.position.set(Math.sin(yaw * r) * Math.cos(pitch * r), Math.sin(pitch * r), Math.cos(yaw * r) * Math.cos(pitch * r)).multiplyScalar(distance).add(middle);
  eye.lookAt(middle);
  eye.updateMatrixWorld(true);
  return { eye, frame: { position: eye.position.toArray(), target: middle.toArray(), fov: FOV } };
}

export function bounds(root) {
  const box = new Box3();
  root.traverseVisible(mesh => {
    if (!mesh.isMesh || !mesh.geometry.attributes.position || /outline/.test(mesh.material.name)) return;
    const one = new Box3().setFromBufferAttribute(mesh.geometry.attributes.position);
    // Kart 29 has a part whose places are not numbers.
    if (!one.isEmpty() && Number.isFinite(one.min.x)) box.union(one.applyMatrix4(mesh.matrixWorld));
  });
  return box;
}

// The floor for the shadow.
const track = { rayQuery: (from, movement) => ({ point: { x: from.x - movement.x * from.y / movement.y, y: 0, z: from.z - movement.z * from.y / movement.y }, normal: { x: 0, y: 1, z: 0 } }) };

const PROFILE = item => ({ initial: "", equipment: { kartSerial: 0, itemIds: {
  ...Object.fromEntries(Array.from({ length: 80 }, (_, index) => [index, 0])), 2: paint, 3: item } } });

try {
  const { library, builder } = await loadGame(), stage = await loadStage({ library }), karts = (await library.timeAttackGarageCatalog()).karts;
  const canvas = new OffscreenCanvas(SIZE, SIZE);
  const renderer = new WebGLRenderer({ canvas, antialias: false, alpha: false, preserveDrawingBuffer: true });
  renderer.outputColorSpace = LinearSRGBColorSpace;
  renderer.toneMapping = NoToneMapping;
  renderer.setSize(SIZE, SIZE, false);
  const gl = renderer.getContext(), pixels = new Uint8Array(SIZE * SIZE * 4), clear = [BACK >> 16 & 255, BACK >> 8 & 255, BACK & 255].map(v => v / 255);
  if (query.get("outline") === "0") Pp(false);
  const send = (name, body) => fetch(`/out/${name}`, { method: "POST", body });
  for (const id of query.get("list").split(",").map(Number)) {
    let view;
    try {
      const identity = karts.find(row => id === 0 ? row.systemKey === "practiceKart" : row.itemId === id);
      if (!identity) throw Error(`no kart ${id}`);
      const asset = await builder.loadVehicleRuntime(identity.path, identity.textureKey, identity.fixedPlateId, library,
        stage.environment, stage.binding, PROFILE(id), undefined, undefined, undefined, identity.systemKey, false, false);
      const scene = new Scene();
      view = kartView(asset, scene);
      let shadow, lamps, smoke;
      if (query.get("around") === "2") smoke = await ExhaustSmoke.load(library, { next: () => 16383 }, asset.imported.renderScene, asset.visual.attachments);
      if (query.get("around") === "1") {
        const root = J5(asset.imported.model);
        shadow = await Shadow.load(asset.resources.find(["shadow.png"]), root.simpleShadow, asset.imported.scene.bySource.get(root), true);
        lamps = await LampFlares.load(library, asset.visual, asset.imported.renderScene, false);
        lamps.setInputPair("front", true);
        lamps.setInputPair("rear", true);
      }
      const still = new Vector3(), pose = { x: 0, y: 0, z: 0, right: { x: 1, y: 0, z: 0 }, up: { x: 0, y: 1, z: 0 }, forward: { x: 0, y: 0, z: 1 },
        visualScale: { x: 1, y: 1, z: 1 }, wheelCompression: DRIVE ? [0.58, 0.45, 0.42, 0.75] : [0.5, 0.5, 0.5, 0.5], steering: DRIVE ? 0.1 : 0,
        vx: 0, vy: 0, vz: DRIVE ? 10 : 0, motorcyclePresentation: 0 };
      const clips = asset.imported.animation, opens = [0, 1, 2, 3].every(state => clips?.hasClip(state)), frames = [];
      let shot = 0, moment = -1;
      for (const [yaw, pitch, open] of VIEWS) {
        if (open && !opens) continue;
        if (open !== moment) {
          view.resetAnimation();
          moment = open;
          let time = 1000;
          for (const end = time + (DRIVE ? 500 : open * 1000); ; time += STEP) {
            stage.binding.beginFrame(time);
            view.update(pose, time, { displaySpeedKmh: DRIVE ? 36 : 0, physicsState: open ? 3 : 0, dualMode: 0 });
            if (time >= end) break;
          }
          scene.updateMatrixWorld(true);
        }
        const { eye, frame } = camera(bounds(asset.imported.object), yaw, pitch);
        asset.imported.renderScene.update(eye, SIZE, SIZE);
        shadow?.update(track, true);
        if (shadow) scene.add(shadow.object);
        lamps?.update(1000, eye);
        if (smoke) scene.add(smoke.object);
        smoke?.reset();
        for (let time = 1000; smoke && time < 1500 + STEP; time += STEP) smoke.update(time, 36, { x: 0, y: 0, z: 10 }, eye, true);
        gl.clearColor(...clear, 1);
        renderer.setRenderTarget(null);
        renderer.autoClear = false;
        renderer.state.buffers.depth.setMask(true);
        gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
        f4(renderer, scene, eye);
        gl.readPixels(0, 0, SIZE, SIZE, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
        await send(`shot/${id}/${shot++}`, pixels);
        frames.push({ ...frame, open });
      }
      await send(`frames/${id}`, JSON.stringify({ path: identity.path, opens, link: identity.linkCharacterId ?? 0, hide: !!identity.hideChar, always: !!identity.alwaysLinkCharacter, frames }));
    } catch (error) { await send(`failed/${id}`, String(error?.stack ?? error)); }
    if (view) view.clearModel();
  }
  await send("done", "");
} catch (error) { await fetch("/out/error", { method: "POST", body: String(error?.stack ?? error) }); }
