// What a track shows beside its scenery: the camera that watches a warp, what its events put on the kart that touches
// them, and whether its carriers hold items (those are in items/tracks/, itemtrack.js).
import { W1, sn, y9 } from "@game/generated/formats.js";
import { carriedHazards } from "@game/item/hazard-scenery-items.ts";
import { hasEventSound } from "@game/world/track-event-effect-pool.ts";
import { SceneWriter } from "./scene.js";
import { packedSound } from "./sound.js";

const CAMERA = "warpnextcamera_cam", FOLDER = "item/eventObject", FOLDERS = [FOLDER, "sound_/fx/surround"], ENDINGS = ["ogg", "wav", "flac"];
const FINE = { step: 1000 / 60, longest: 12000 };

/** The camera of the track's warps (vehicle/ready-camera.ts warpNextCamera); `nodeOf`: the pack's node of one of the store's. */
export function warpCamera({ store }, nodeOf) {
  const at = store.source.findIndex(node => node.name === CAMERA);
  if (at < 0) return undefined;
  const { fieldOfViewDegrees: fov, nearClip: near, farClip: far } = store.source[at].camera;
  return { node: nodeOf(at), fov, near, far };
}

/**
 * The events in the order of `eventProjections`, which is that of the physics' EVNT: model and sound by their numbers from
 * 1 on (0: none), how long the model is seen. The models are written like items' behind all that is there; TrackView leaves
 * them out of the scenery.
 */
export async function trackShow({ library }, map, pack, environment, { objects, scenes, nodes, curves }) {
  const writer = Object.assign(new SceneWriter(pack, environment, { keepBlended: true, fine: FINE, size: 0 }), { objects, scenes, nodes, curves });
  const models = [], sounds = [], known = new Map(), textures = new Map();
  const once = async (key, make) => { if (!known.has(key)) known.set(key, await make()); return known.get(key); };

  const model = async name => {
    const path = `${FOLDER}/${name}.1s`, [file] = library.exactCanonicalCandidates(path);
    if (!file) return 0;
    // Its textures come from its own folder or not at all (TrackEventEffectPool.resolveTexture).
    const scene = await W1(y9(await file.bytes()), library, `event:${name}`, reference => {
      const found = sn(library, path, undefined, reference);
      if (found.status !== "found") return found;
      const folder = found.source.canonicalPrefix.replaceAll("\\", "/").replace(/^\.\//, "").replace(/^\/+|\/+$/g, "").toLowerCase();
      return found.source.kind === "track" && folder === FOLDER.toLowerCase() ? { status: "found", entry: found.entry } : { status: "unresolved", reason: "not in item/eventObject" };
    }, { environment: map.environment, stageBinding: map.stageBinding, advanceEnvironment: false, textureCache: textures });
    const at = [objects.length, nodes.length, curves.length];
    writer.collect(scene);
    writer.finish();
    return models.push({ key: path, scene: scenes.length - 1, objects: at[0], nodes: at[1], curves: at[2],
      objectCount: objects.length - at[0], nodeCount: nodes.length - at[1], curveCount: curves.length - at[2] });
  };
  const sound = async name => {
    for (const folder of FOLDERS) for (const ending of ENDINGS) {
      const path = `${folder}/${name}.${ending}`, [file] = library.exactCanonicalCandidates(path);
      if (file) return sounds.push(await packedSound(pack, path, await file.bytes()));
    }
    return 0;
  };
  const events = [];
  for (const { effect } of map.eventProjections) {
    const number = effect ? await once(`model ${effect.model.toLowerCase()}`, () => model(effect.model)) : 0;
    // Without its model an event is silent too.
    const heard = number && hasEventSound(effect) ? await once(`sound ${effect.soundName.toLowerCase()}`, () => sound(effect.soundName)) : 0;
    events.push({ model: number, sound: heard, ms: effect?.tickMs ?? 0 });
  }
  return { events, models, sounds, carried: carriedHazards(map.hazardSceneryObjects ?? []).length };
}
