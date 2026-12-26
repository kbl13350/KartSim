// For tests/track_pictures.py: loads tracks as the web client's time attack does and photographs them:  ?list=<id>,…
// The cameras stand where the race camera does, at the start line and evenly along the course.
// &close=1: instead, close to some of what the course's own cameras may miss: toon parts, changing shapes, what faces the camera, what moves.
import { Box3, Group, LinearSRGBColorSpace, PerspectiveCamera, Scene, Vector3, WebGLRenderer } from "three";
import { f4 as renderWorld, ie as mark, jm as order, updateMaterialEntry } from "@game/generated/formats.js";
import { _L, b7 as EventEffects, kv as applyTrackFog } from "@game/generated/world.js";
import { loadGame } from "../../tools/export/load.js";

const START = 1000, FRAME = 16, WIDTH = 960, HEIGHT = 540, ALONG = 9, TIMES = [[5117], [5117, 11483]];  // not where keys at 30 a second change
const WARPS = [12007, 13515, 14491], AGES = [103, 487, 951];  // the camera of a warp; what events put on a kart
const query = new URLSearchParams(location.search);
const post = (name, body) => fetch(`/out/${name}`, { method: "POST", body });
const V = p => new Vector3(p.x, p.y, p.z);

/** The middle of the road once around: every section's first way on. */
function course(data) {
  const points = [], seen = new Set();
  for (let at = data.firstSection; at !== undefined && !seen.has(at);) {
    seen.add(at);
    for (const frame of data.sections[at].frames) points.push(V(frame.position));
    if (at === data.lastSection) break;
    at = data.sections[at].outgoing[0]?.section;
  }
  return points;
}

function cameras(data) {
  const line = course(data), lengths = [0];
  for (let i = 1; i < line.length; i++) lengths.push(lengths[i - 1] + line[i].distanceTo(line[i - 1]));
  const total = lengths.at(-1), at = distance => {
    const d = Math.min(Math.max(distance, 0), total); let i = 1;
    while (i < line.length - 1 && lengths[i] < d) i++;
    return line[i - 1].clone().lerp(line[i], (d - lengths[i - 1]) / (lengths[i] - lengths[i - 1] || 1));
  };
  const seat = (place, ahead) => {
    const right = new Vector3().crossVectors(ahead, new Vector3(0, 1, 0)).normalize(), up = new Vector3().crossVectors(right, ahead).normalize();
    const position = place.clone().addScaledVector(up, 3).addScaledVector(ahead, -5.5);
    return { position: position.toArray(), forward: ahead.clone().applyAxisAngle(right, -0.25).toArray(), up: up.applyAxisAngle(right, -0.25).toArray() };
  };
  const out = [seat(V(data.start.position), V(data.start.forward).normalize())];
  for (let i = 1; i <= ALONG; i++) {
    const place = total * i / (ALONG + 1), ahead = at(place + 5).sub(at(place - 1));
    if (ahead.length() > 0.01) out.push(seat(at(place), ahead.normalize()));
  }
  return out;
}

function closeUps(data, { store }, count) {
  const kinds = [[], [], [], []], line = course(data);
  store.object.forEach((object, index) => {
    if (!object || !store.enabled[index]) return;
    const mesh = object.isMesh ? object : object.children?.[0]?.isMesh && store.source[index].className === "ReToonRigid" ? object.children[0] : undefined;
    if (!mesh?.geometry?.attributes.position?.count) return;
    let moves = false, faces = false;
    for (let at = index; at >= 0; at = store.parent[at]) { moves ||= !!store.prs[at]; faces ||= store.source[at].className === "ReBillboard"; }
    const kind = store.source[index].className === "ReToonRigid" ? 0 : mesh.geometry.morphAttributes?.position || store.source[index].morphTargets ? 1 : faces ? 2 : moves ? 3 : -1;
    if (kind >= 0) kinds[kind].push(mesh);
  });
  const chosen = [];
  for (let left = count; left > 0;) {
    const open = kinds.filter(kind => kind.length);
    if (!open.length) break;
    for (const kind of open) if (left-- > 0) chosen.push(kind.splice(Math.floor(kind.length * ((chosen.length * 0.618) % 1)), 1)[0]);
  }
  return chosen.map(mesh => {
    const { drawRange, index, attributes: { position } } = mesh.geometry, box = new Box3(), point = new Vector3();  // many share their points
    for (let i = drawRange.start; i < Math.min(drawRange.start + drawRange.count, index ? index.count : position.count); i++)
      box.expandByPoint(point.fromBufferAttribute(position, index ? index.getX(i) : i).applyMatrix4(mesh.matrixWorld));
    const middle = box.getCenter(new Vector3()), size = box.getSize(new Vector3()).length() / 2;
    if (!Number.isFinite(size) || size > 150) return undefined;
    const road = line.reduce((near, point) => point.distanceTo(middle) < near.distanceTo(middle) ? point : near).clone().add(new Vector3(0, 2, 0));
    const away = road.sub(middle).setY(Math.max(road.y, size * 0.3));
    if (away.length() < 0.1) away.set(1, 0.5, 0);
    away.normalize();
    const forward = away.clone().negate(), right = new Vector3().crossVectors(forward, new Vector3(0, 1, 0)).normalize();
    if (right.length() < 0.5) return undefined;
    return { position: middle.addScaledVector(away, Math.max(3, size * 2.2)).toArray(), forward: forward.toArray(), up: new Vector3().crossVectors(right, forward).toArray() };
  }).filter(Boolean);
}

// As the page shows the canvas: its colours on the black page, whatever its alpha. toBlob divides them by the alpha and loses what has none.
const sheet = Object.assign(document.createElement("canvas"), { width: WIDTH, height: HEIGHT }), pen = sheet.getContext("2d");
function flat(gl) {
  const raw = new Uint8Array(WIDTH * HEIGHT * 4), image = pen.createImageData(WIDTH, HEIGHT);
  gl.readPixels(0, 0, WIDTH, HEIGHT, gl.RGBA, gl.UNSIGNED_BYTE, raw);
  for (let y = 0; y < HEIGHT; y++) image.data.set(raw.subarray((HEIGHT - 1 - y) * WIDTH * 4, (HEIGHT - y) * WIDTH * 4), y * WIDTH * 4);
  for (let i = 3; i < image.data.length; i += 4) image.data[i] = 255;
  pen.putImageData(image, 0, 0);
  return new Promise(done => sheet.toBlob(done, "image/jpeg", 0.93));
}

try {
  const game = await loadGame(), catalog = await game.library.timeAttackTrackCatalog();
  const canvas = document.createElement("canvas"), renderer = new WebGLRenderer({ canvas, powerPreference: "high-performance", preserveDrawingBuffer: true });
  renderer.outputColorSpace = LinearSRGBColorSpace;  // as the race's (qe in generated/app.js): the fog is as its numbers
  renderer.setDrawingBufferSize(WIDTH, HEIGHT, 1);
  const gl = renderer.getContext(), info = gl.getExtension("WEBGL_debug_renderer_info");
  await post("info/renderer", `${info && gl.getParameter(info.UNMASKED_RENDERER_WEBGL)}`);
  for (const id of query.get("list").split(",")) {
    const notes = [], begun = performance.now();
    let scene, track, map;
    try {
      const row = catalog.find(item => item.id?.toLowerCase() === id.toLowerCase());
      if (!row) throw Error("not in the time attack catalogue");
      map = await game.builder.loadAssetMap(row.path, row.id);
      scene = new Scene();
      scene.matrixWorldAutoUpdate = scene.matrixAutoUpdate = scene.matrixWorldNeedsUpdate = false;
      track = new _L(map.data, map.scene, map.renderScene, map.skydome);
      scene.add(track.group);
      applyTrackFog(scene, track);
      const loaded = performance.now() - begun;
      let views = cameras(map.data);
      const camera = new PerspectiveCamera(59.84044, WIDTH / HEIGHT, 1.5, track.cameraFar ?? 300);
      const aim = view => {
        camera.position.fromArray(view.position); camera.up.fromArray(view.up);
        camera.lookAt(new Vector3().fromArray(view.position).add(new Vector3().fromArray(view.forward)));
        camera.updateMatrixWorld(true);
      };
      aim(views[0]);
      track.resetRender(START, camera, WIDTH, HEIGHT);
      const draw = () => {
        renderer.autoClear = true; renderer.setClearColor(0, 1); renderer.clear(true, true, false); renderer.autoClear = false;
        if (track.skydome) renderWorld(renderer, track.skydome, camera);
        renderWorld(renderer, scene, camera);
      };
      // Whatever swings to and fro counts its turns from frame to frame, so every frame is played; what is out of sight too.
      const scenes = [map.renderScene, map.skydome].filter(Boolean);
      let now = 0;
      const play = until => {
        for (; now < until; now += FRAME)
          for (const played of scenes) {
            played.update(START + now, camera, WIDTH, HEIGHT);
            for (const entry of played.materialEntries ?? []) if (entry.needsUpdate) updateMaterialEntry(entry, START + now);
            for (const morph of played.morphControllers ?? []) morph.update(START + now);
          }
      };
      if (query.has("close")) {
        play(TIMES[0][0]);
        track.updateRender(START + TIMES[0][0], camera, WIDTH, HEIGHT);
        views = closeUps(map.data, map.renderScene, 8);
      }
      const shots = query.has("close") ? views.map((_, view) => ({ view, time: TIMES[0][0] })) : views.flatMap((_, view) => TIMES[view % 4 === 0 ? 1 : 0].map(time => ({ view, time })));
      shots.sort((a, b) => a.time - b.time);
      for (const { view, time } of shots) {
        play(time);
        aim(views[view]);
        track.updateRender(START + time, camera, WIDTH, HEIGHT);
        try { draw(); }
        catch (error) {
          // The released client marks no order on some skydome meshes and stops there; drawn as kart-train's copy does.
          if (!/render record marker/.test(error.message)) throw error;
          if (!notes.length) notes.push(`the web client itself stops: ${error.message}`);
          for (const root of [track.skydome, scene]) root?.traverse(mesh => {
            if (mesh.isMesh) try { order({ object: mesh }, { object: mesh }); } catch { mark(mesh, 0, false); }
          });
          draw();
        }
        const blob = await flat(gl);
        await post(`picture/${id}/${view}-${time}`, blob);
      }
      const photograph = async name => post(`picture/${id}/${name}`, await flat(gl));
      // Afterwards what only races show. The warp's camera (timeattack/stage-update.ts):
      const warps = [], effects = [], reading = () => {
        const { position, quaternion, fov, near, far } = camera, turned = v => new Vector3(...v).applyQuaternion(quaternion).toArray();
        return { position: position.toArray(), forward: turned([0, 0, -1]), up: turned([0, 1, 0]), fov, near, far };
      };
      const kept = [camera.near, camera.far, camera.fov];
      if (map.warpNextCamera) for (const time of WARPS) {
        play(time);
        track.updateRender(START + time, camera, WIDTH, HEIGHT);
        map.warpNextCamera(camera);
        track.updateRender(START + time, camera, WIDTH, HEIGHT);
        draw();
        warps.push({ time, ...reading() });
        await photograph(`warp-${time}`);
      }
      [camera.near, camera.far, camera.fov] = kept;
      camera.updateProjectionMatrix();
      // and each model of an event, on a kart at the start line.
      const kinds = [...new Map(map.eventProjections.map((event, index) => [event.effect?.model.toLowerCase(), index]).filter(([model]) => model)).values()];
      if (kinds.length) {
        const mount = new Group(), { position, forward, up } = map.data.start, ahead = V(forward), high = V(up);
        mount.matrixAutoUpdate = mount.matrixWorldAutoUpdate = false;
        mount.matrixWorld.makeBasis(new Vector3().crossVectors(high, ahead), high, ahead).setPosition(V(position));
        scene.add(mount);
        aim(views[0]);
        const pool = await EventEffects.load(game.library, map.eventProjections, mount, map.environment, map.stageBinding, new AudioContext());
        let time = Math.max(now, WARPS.at(-1)) + 16;
        for (const index of kinds) {
          const { effect } = map.eventProjections[index], begun = time;
          pool.trigger(effect, START + begun);
          for (const age of AGES) {
            for (; time < begun + age; time += Math.min(FRAME, begun + age - time)) pool.update(START + time, camera, WIDTH, HEIGHT);
            play(time);
            track.updateRender(START + time, camera, WIDTH, HEIGHT);
            pool.update(START + time, camera, WIDTH, HEIGHT);
            mount.matrixWorldNeedsUpdate = true;
            mount.updateMatrixWorld();
            draw();
            effects.push({ event: index, age, time });
            await photograph(`event${index}-${age}`);
          }
          pool.remove(effect);
          time += 16;
        }
        effects.forEach(shot => Object.assign(shot, { position: V(position).toArray(), forward: ahead.toArray(), up: high.toArray() }));
        pool.dispose();
      }
      const calls = renderer.info.render.calls;
      await post(`track/${id}`, JSON.stringify({ id, cameraFar: track.cameraFar ?? 300, fog: track.fog, cameras: views, shots, warps, effects, notes, loadMs: Math.round(loaded), calls,
        weather: map.data.weather, lensFlare: map.lensFlarePoint, events: map.eventProjections.length, obstacles: map.data.obstacleAnimators.length, blackPlanes: map.renderScene.blackPlanes?.length ?? 0 }));
    } catch (error) { await post(`failed/${id}`, String(error?.stack ?? error)); }
    track?.dispose?.();
    map?.environment?.dispose?.();
    renderer.renderLists?.dispose();
  }
  await post("done", "");
} catch (error) { await post("error", String(error?.stack ?? error)); }
