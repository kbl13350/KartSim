// The newest web client's resource library and track loader in Node: no browser, no GPU. For tools that
// tools/bundle-head.mjs bundles.
import { findTrackChoice } from "@head/resources/track-duplicates.ts";
import { closeSync, openSync, readFileSync, readSync } from "node:fs";
import path from "node:path";
import { inflateSync } from "node:zlib";
import { Group } from "three";
import { loadTrackMap } from "@head/vehicle/load-track-map.ts";
import { cityTrackChoice } from "@head/city/city-track.ts";

(globalThis as any).document ??= { createElement: () => ({ relList: { supports: () => true }, style: {} }) };

/** `site`: a built web client's folder with p3553/ and __p3553/. */
export async function openLibrary(site: string): Promise<any> {
  const { Sw } = await import("@head/generated/library.js") as any;
  const index = JSON.parse(inflateSync(readFileSync(path.join(site, "__p3553/archive-index"))).toString("utf8"),
    (_key, value) => value?.$u8 ? Uint8Array.from(Buffer.from(value.$u8, "base64")) : value);
  const manifest = JSON.parse(readFileSync(path.join(site, "__p3553/resources"), "utf8"));
  const source = (name: string, size: number) => {
    const read = (start: number, end: number) => {
      const bytes = new Uint8Array(end - start), file = openSync(path.join(site, "p3553", name), "r");
      try {
        for (let at = 0; at < bytes.length;) {
          const count = readSync(file, bytes, at, bytes.length - at, start + at);
          if (!count) throw new Error(`${name}: short read`);
          at += count;
        }
      } finally { closeSync(file); }
      return bytes.buffer;
    };
    return { name, size, arrayBuffer: async () => read(0, size), slice: (start = 0, end = size) => ({ arrayBuffer: async () => read(start, end) }) };
  };
  return Sw.load(manifest.files.map((file: any) => source(file.name, file.size)), undefined, index);
}

export interface HeadTrack {
  /** loadTrackMap()'s own result. */
  map: any;
  /** The decoded model, after the web changed it (practice scenes). */
  model: any;
  /** The bytes of the model the web races, which is the Christmas one on the ice tracks. */
  bytes: Uint8Array;
  /** What the web hands its scene: additionalRoots, rootPoseOverrides, hiddenNodes. */
  sceneOptions: any;
}

const quietMatrix = Float64Array.of(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1);
/** Stands for the drawn scene where only the data of a track is wanted. */
const quietScene = () => ({ object: new Group(), settings: {}, clientWorldElements: () => quietMatrix,
  clientWorldBounds: () => ({ kind: "ordinary", min: [0, 0, 0], max: [0, 0, 0] }),
  reset() {}, update() {}, dispose() {} });

/** The frozen rules with which the web loads a brave race's or a deathmatch's track. */
export interface TrackRules { brave?: any; deathmatch?: any }

/**
 * Loads a track the way a race does: "time-attack", or "speed-individual" for a multiplayer race (`itemGame`: an item
 * race). `drawn`: with the web's real scene, whose matrices then follow scene.update(); otherwise with none. `bare`: that
 * scene's nodes, matrices and boxes without the meshes and textures, the web's own `matrixOnlyRoots` for every root.
 * `lentCamera`: a track without the camera of its warp gets an empty one; the web would give up the race there.
 */
export async function loadHeadTrack(library: any, id: string, { mode = "time-attack", drawn = false, itemGame = false, bare = false, lentCamera = false, rules = {} as TrackRules } = {}): Promise<HeadTrack> {
  const { trackMapOps } = await import("@head/generated/vehicle.js") as any;
  const row = findTrackChoice(await library.timeAttackTrackCatalog() as any[], id) as any ?? cityTrackChoice(library, id);
  const loaded: Partial<HeadTrack> = {};
  const ops = { ...trackMapOps, makeReadyCamera: () => ({}),
    decodeModel: (bytes: Uint8Array) => {
      const model = trackMapOps.decodeModel(bytes);
      if (!loaded.model) { loaded.model = model; loaded.bytes = bytes; }
      return model;
    },
    loadScene: async (...args: any[]) => {
      if (!loaded.sceneOptions) loaded.sceneOptions = args[4];
      if (bare) args[4] = { ...args[4], matrixOnlyRoots: [args[0].root.kind === "track" ? args[0].root.scene : args[0].root, ...args[4].additionalRoots ?? []] };
      return drawn ? trackMapOps.loadScene(...args) : quietScene();
    } };
  if (!drawn) Object.assign(ops, { loadEnvironment: async () => ({ dispose() {} }), loadAdvertisements: async () => [],
    warpNextCamera: () => ({}), configureSkydome() {}, textureCandidates: () => ({ candidates: [] }) });
  if (lentCamera) ops.warpNextCamera = (...args: any[]) => trackMapOps.warpNextCamera(...args) ?? (() => {});
  const owner = { assetHost: { generationValue: () => 1, isGenerationCurrent: () => true, getLibrary: () => library,
    requireAsset: (asset: string) => { const file = library.get(asset); if (!file) throw Error(`missing resource ${asset}`); return file; },
    toonStageBinding: { request: () => undefined, lightFactor: () => 1, setLightFactor() {}, beginFrame() {}, retain: () => () => {},
      dispose() {}, prepareCoatingStage() {} } } };
  const admit = mode === "time-attack" ? trackMapOps.loadAdmission : trackMapOps.loadMultiplayerAdmission;
  loaded.map = await loadTrackMap(owner, row?.path ?? `track_/${id}/track.1s`, id, mode, admit, false, ops as any, itemGame, rules.brave, rules.deathmatch);
  return loaded as HeadTrack;
}
