// Draws what drivers wear as the web client does, for tests/wear_look.py:  ?size=320&orders=<JSON list>
// An order: {id, kart, pose, character, dye, paint, worn: {slot: item}, race, room, page: [r, g, b], alone, body, speed, yaw, boost: [[ms, state]…], launch, goes, ghost,
// times: [ms…], views: [{from, at, fov}…]} — see wear_look.py. Posts a PNG for each: a row per view, a column per moment.
import { Color, LinearSRGBColorSpace, Matrix4, Mesh, NoToneMapping, PerspectiveCamera, Scene, SRGBColorSpace, Vector3, WebGLRenderer } from "three";
import { e4 as sort, f4, J5, wK as LineBatch, Yb, yo as inside, ZG as refreshMesh } from "@game/generated/formats.js";
import { ev as attachAura, hr as loadWorn, Jw as loadBalloon } from "@game/generated/vehicle.js";
import { S4 as FlyingPet, _a as LinkedShow, f6 as copyToon, OL as prepareClone, zn as isToon } from "@game/generated/world.js";
import { cloneGhostToonMaterials } from "@game/timeattack/ghost-visual-helpers.ts";
import { kartAlignedPetOwner } from "@game/world/flying-pet-mount.ts";
import { equipGroundPet } from "@game/vehicle/rider-pet.ts";
import { kartView, loadGame, loadStage } from "../../tools/export/load.js";

const query = new URLSearchParams(location.search), size = Number(query.get("size")), STEP = 16;
const send = (name, body) => fetch(`/out/${name}`, { method: "POST", body });
const profile = worn => ({ initial: "", garage: {}, equipment: { kartSerial: 0, itemIds: { ...Object.fromEntries(Array.from({ length: 80 }, (_, at) => [at, 0])), ...worn } } });
const SOCKETS = { 8: ["goggle", 3, 0], 11: ["headBand", 3, 3], 16: ["handGearL", 4, 0] };

try {
  const { library, builder } = await loadGame(), stage = await loadStage({ library }), garage = await library.timeAttackGarageCatalog();
  // Pages lay a canvas that is clear where nothing stands over what they have behind it.
  const [solid, clear] = [false, true].map(alpha => {
    const renderer = new WebGLRenderer({ canvas: document.createElement("canvas"), alpha, antialias: true, preserveDrawingBuffer: true });
    renderer.toneMapping = NoToneMapping;
    renderer.setSize(size, size, false);
    return renderer;
  });
  let stood = {};
  async function driver(order) {
    const key = [order.kart, order.character, order.dye, order.paint, order.ghost, order.worn[18], order.worn[21], order.race].join(), lines = order.ghost && new LineBatch();
    if (stood.key === key) return stood;
    stood.rider?.dispose();
    const row = garage.karts.find(item => order.kart === 0 ? item.systemKey === "practiceKart" : item.itemId === order.kart);
    const asset = await builder.loadVehicleRuntime(row.path, row.textureKey, row.fixedPlateId, library, stage.environment, stage.binding, profile({ 2: order.paint, 3: order.kart }), undefined, undefined, undefined, row.systemKey, lines ?? false, false);
    const scene = new Scene(), view = kartView(asset, scene), root = J5(asset.imported.model), mountSource = root.children[6].value;
    const mount = asset.imported.renderScene.bySource.get(mountSource), linkId = row.linkCharacterId ?? 0;
    const identity = linkId ? await library.timeAttackLinkedCharacterItem(linkId) : garage.characters.find(item => item.itemId === order.character);
    const character = linkId ? identity : await library.timeAttackCharacterItem(identity.itemId, identity.path);
    const rider = (await builder.loadCharacterAsset(identity.path, character, !!asset.visual.reverse, linkId ? 0 : row.characterAniType ?? 0, row.characterAniType === 1, stage.environment, stage.binding,
      linkId ? row.alwaysLinkCharacter ? "always" : "conditional" : undefined, profile({
        ...linkId ? { 2: order.paint } : { 1: order.character, 70: order.dye, 18: order.worn[18] },
        21: order.race ? order.worn[21] : 0,
      }), lines)).scene;
    if (!order.race) await equipGroundPet(rider, library, order.worn[21], stage.environment, stage.binding,
      linkId && !row.alwaysLinkCharacter ? "linked-preview" : "preview");
    if (lines) scene.add(lines.object);  // race-asset-builder.ts: the lines of ghosts are one mesh
    mount.clear(); mount.add(rider.object); rider.object.scale.setScalar(asset.visual.onCharacterSize);
    return stood = { key, lines, row, asset, scene, view, root: asset.imported.renderScene.bySource.get(root), mount, mountSource, rider, identity, linked: !!linkId };
  }
  for (const order of JSON.parse(query.get("orders"))) {
    const added = [];
    try {
      const { lines, row, asset, scene, view, root, mount, mountSource, rider, identity, linked } = await driver(order);
      const turning = linked && new LinkedShow(root, mount, rider.object, !!row.alwaysLinkCharacter);
      const updates = [], colors = await Yb(library, order.race ? order.paint || 1 : order.paint);
      const hang = (parent, object) => { parent.add(object); added.push(object); };
      // At first the kart stands and sits as it will: auras and balloons take their places from it.
      const pose = { x: 0, y: 0, z: 0, right: { x: 1, y: 0, z: 0 }, up: { x: 0, y: 1, z: 0 }, forward: { x: 0, y: 0, z: 1 }, visualScale: { x: 1, y: 1, z: 1 }, wheelCompression: [0.5, 0.5, 0.5, 0.5], steering: 0, vx: 0, vy: 0, vz: 0, motorcyclePresentation: 0 };
      view.resetAnimation(); view.updatePose(pose); rider.reset(); scene.updateMatrixWorld(true);
      let aura, pet;
      for (const [slot, id] of Object.entries(order.worn).map(([slot, id]) => [Number(slot), id])) {
        if (slot === 18 || slot === 21) continue; // worn by the character itself
        if (slot === 52) {
          const item = { ...(await library.timeAttackGarageCatalog()).equipment.find(one => one.kind === "flyingPet" && one.itemId === id) };
          const options = { library, item, environment: stage.environment, binding: stage.binding, colors, random: { next: () => 0 } };
          pet = order.race ? await FlyingPet.race({ ...options, role: "local", grandparentScale: mountSource.transform.scale })
            : await FlyingPet.preview({ ...options, animate: !!order.room, previewPosition: order.room ? [1.05, -0.75, 2] : undefined });
          const owner = order.race ? kartAlignedPetOwner(rider.getDecorationOwner(), mount) : rider.getDecorationOwner(), before = new Set(owner.children);
          pet.mount(owner);
          added.push(...owner.children.filter(one => !before.has(one)));
          continue;
        }
        const item = await library.timeAttackDecorationItem(slot, id);
        if (slot === 9) {
          const balloon = await loadBalloon(library, item.internalId, stage.environment, stage.binding, { ...item, wireColor: order.race && !order.paint ? undefined : colors.primary });
          balloon.scene.reset(1000);
          hang(view.getAttachment(16), balloon.scene.object);
          updates.push(balloon.scene);
          continue;
        }
        const [kind, ...place] = SOCKETS[slot] ?? ["aura"];
        const render = await loadWorn(library, kind, item.internalId, stage.environment, stage.binding, { convertClientCoordinates: false, goggleType: kind === "goggle" && !order.race ? identity.goggleType ?? "" : undefined });
        render.scene.reset(1000);
        const socket = place.length ? rider.getDecorationSocket(...place) : rider.getDecorationOwner();
        hang(socket, render.scene.object);
        if (kind === "aura") { aura = render; if (!order.room) attachAura(socket, root, render.scene.object); }
        updates.push({ update: (now, ...rest) => { if (kind === "headBand" && order.race) render.setOwnerState(boosting(now - 1000), now); render.scene.update(now, ...rest); } });
      }
      const boosting = after => (order.boost ?? []).findLast(([from]) => after >= from)?.[1] ?? 0;
      const hidden = [];
      const hide = object => { if (object.visible) { object.visible = false; hidden.push(object); } };
      if (!order.body) {
        const marker = view.getAttachment(16);
        for (let at = mount; at && at !== scene; at = at.parent) for (const other of at.parent?.children ?? []) if (other !== at && other !== marker) hide(other);
      }
      if (order.ghost) cloneGhostToonMaterials(scene, undefined, { isMesh: one => one instanceof Mesh, isToon, prepareClone, refreshMesh, copyToon });
      if (order.alone) hide(mount);
      const strip = new OffscreenCanvas(size * order.times.length, size * order.views.length), paper = strip.getContext("2d", { alpha: false }), renderer = order.page ? clear : solid;
      renderer.outputColorSpace = order.room ? SRGBColorSpace : LinearSRGBColorSpace;  // my-room-scene.ts alone writes sRGB
      renderer.setClearColor(order.page ? 0 : new Color().setRGB(128 / 255, 128 / 255, 128 / 255, renderer.outputColorSpace), order.page ? 0 : 1);
      if (order.page) { paper.fillStyle = `rgb(${order.page})`; paper.fillRect(0, 0, strip.width, strip.height); }
      if (turning) order.ghost || order.page ? turning.setMode(0) : turning.resetForRacePresentation();
      let time = 1000, turn = 0;
      for (const [column, moment] of order.times.entries()) {
        const camera = new PerspectiveCamera(32, 1, 0.1, 100), looks = [];
        const look = ({ from, at, fov }) => {
          camera.fov = fov; camera.updateProjectionMatrix();
          camera.position.set(...from).applyMatrix4(view.root.matrix); camera.lookAt(new Vector3(...at).applyMatrix4(view.root.matrix)); camera.updateMatrixWorld(true);
        };
        const update = change => {
          const state = boosting(time - 1000);
          rider.update(time, camera, size, size, { linkedPresentationMotion: change, forwardSpeed: order.speed ?? 0, rawSteer: 0, tireTransient: 0, boosterState: state, instantAccelerationActive: false,
            motorcycle: row.characterAniType === 1, finishMotion: time >= 2000 ? order.finishMotion : undefined,
            visualScaleMode: 0, landingTrigger: false, collisionHit: false, collisionStrength: 0 });
          for (const one of updates) one.update(time, camera, size, size);
          pet?.update(time, camera, size, size, true);
          scene.updateMatrixWorld(true);
          asset.imported.renderScene.update(camera, size, size);
          lines?.flush();
          sort(scene, camera);  // a pet moves on as it is drawn
        };
        while (time - 1000 < moment) {
          time += STEP;
          stage.binding.beginFrame(time);
          turn += (order.yaw ?? 0) * STEP / 1000;
          const speed = order.speed ?? 0, state = boosting(time - 1000);
          pose.x += Math.sin(turn) * speed * STEP / 1000; pose.z += Math.cos(turn) * speed * STEP / 1000;
          pose.right = { x: Math.cos(turn), y: 0, z: -Math.sin(turn) }; pose.forward = { x: Math.sin(turn), y: 0, z: Math.cos(turn) };
          view.updatePose(pose);
          if (order.body) view.updateAnimation(time, { displaySpeedKmh: 0, physicsState: state, dualMode: 0 });
          if (order.launch && time - 1000 >= order.launch) pet?.launch();
          if (order.goes && time - 1000 >= order.goes) aura?.requestDespawn?.();
          look(order.views[0]);
          update(turning ? turning.updateSpeedRace(state, time) : undefined);
        }
        for (const [line, one] of order.views.entries()) {
          look(one);
          // Once more at the same moment for what is turned to this camera; the balloon's own clock then stands still.
          update();
          if (order.room) inside(renderer, () => renderer.render(scene, camera));  // my-room-scene.ts leaves the order to three.js
          else f4(renderer, scene, camera);
          paper.drawImage(renderer.domElement, column * size, line * size);
        }
      }
      hidden.forEach(object => { object.visible = true; });
      if (turning || order.ghost) stood = {};
      pet?.dispose();
      await send(`item/${order.id}`, await strip.convertToBlob({ type: "image/png" }));
    } catch (error) { stood = {}; await send(`failed/${order.id}`, String(error?.stack ?? error)); }
    for (const object of added) object.removeFromParent();
  }
  await send("done", "");
} catch (error) { await send("error", String(error?.stack ?? error)); }
