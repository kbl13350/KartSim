import assert from "node:assert/strict";
import test from "node:test";
import { Matrix4 } from "three";
import { assembleTrackScene } from "../resources/track-scene-assembly.js";
import { loadTrackMap, type TrackMapOps } from "./load-track-map";

function mapFixture(cancelAt: string) {
  const abort = new AbortController();
  const events: string[] = [];
  const step = (name: string) => {
    events.push(name);
    if (name === cancelAt) abort.abort();
  };
  const asset = (name: string) => ({
    name, extension: "1s", virtualPath: name, sourceName: "stage_common.rho",
    async bytes() { step(name); return new Uint8Array(); },
  });
  const owned = (name: string) => {
    step(name);
    return { object: {}, dispose() { events.push("dispose " + name); } };
  };
  const library = {
    files: [asset("readyCamera.1s")],
    trackMetadata: async () => ({ cnTitle: "测试", laps: 3 }),
    findSibling: () => asset("skydome.1s"),
  };
  const owner = { assetHost: {
    mapLoadSignal: abort.signal, toonStageBinding: {}, generationValue: () => 1,
    getLibrary: () => library, requireAsset: () => asset("track.1s"),
    isGenerationCurrent: () => true,
  } };
  const ops: Partial<TrackMapOps> = {
    decodeModel() {
      step("decode");
      return { root: { kind: "track", scene: { children: [] }, trackObjects: [{ kind: "ToMinimap" }] } };
    },
    loadWeather: async () => ({}), loadWarp: async () => undefined,
    assetProvenance: () => ({}), validateCourse: () => ({ records: [] }),
    lensFlareAnchor: () => undefined, dummySounds: () => [],
    extractRoad: () => ({ collisionTriangles: [], deferredRoadTriangles: [], roadIssues: [] }),
    mapMovingObjects: () => [], additionalMatrixRoots: () => [], makeEventRuntime: () => ({}),
    makeReadyCamera: () => ({}), loadAdvertisements: async () => [],
    loadEnvironment: async () => owned("environment"),
    async loadScene(_model, _library, _path, _metadata, options) {
      assert.equal(options.signal, abort.signal);
      return owned(options.cameraCentered ? "sky" : "scene");
    },
    warpNextCamera: () => undefined, configureSkydome: () => step("configure"),
  };
  const start = () => loadTrackMap(owner, "track.1s", "test", "speed-individual",
    () => ({}), false, ops as TrackMapOps);
  return { start, events };
}

test("leaving the race during a shared map read skips decoding", async () => {
  const { start, events } = mapFixture("track.1s");
  await assert.rejects(start, { name: "AbortError" });
  assert.deepEqual(events, ["track.1s"]);
});

test("cancellation stops the next map stage and releases every completed owner once", async () => {
  for (const [stage, owners] of [
    ["environment", ["environment"]],
    ["scene", ["scene", "environment"]],
    ["skydome.1s", ["scene", "environment"]],
    ["sky", ["scene", "sky", "environment"]],
  ] as const) {
    const { start, events } = mapFixture(stage);
    await assert.rejects(start, { name: "AbortError" });
    assert.deepEqual(events.slice(events.indexOf(stage) + 1), owners.map(name => "dispose " + name));
  }
});

test("a texture completing after cancellation is released by its own cache", async () => {
  for (const shared of [false, true]) {
    const abort = new AbortController();
    const released: string[] = [];
    const node = { serializedBoundsOverride: 0, slotOccurrences: [] };
    const candidate = { node, state: { texture: { value: {} } } };
    const texture = { dispose: () => released.push("texture") };
    const environment = { dispose: () => released.push("environment") };
    const textureCache = new Map();
    await assert.rejects(assembleTrackScene({ root: node }, {}, "scene",
      () => ({ status: "found", entry: { virtualPath: "texture" } }),
      { stageBinding: {}, signal: abort.signal, ...(shared ? { textureCache, environment } : {}) }, {
        inspectRoot: () => ({ candidates: [candidate] }), validateInspection: () => {},
        isMorphGeometry: () => true, loadEnvironment: async () => environment,
        localNodeMatrix: () => new Matrix4(), prsController: () => undefined,
        async loadTexture() { abort.abort(); return texture; },
      }), { name: "AbortError" });
    assert.deepEqual(released, shared ? [] : ["texture", "environment"]);
    if (shared) assert.deepEqual([...textureCache.values()], [texture]);
  }
});

test("a long cached scene gives a queued room update a turn before building more nodes", async t => {
  const abort = new AbortController();
  let now = 0;
  t.mock.method(performance, "now", () => now);
  const node = { serializedBoundsOverride: 0, slotOccurrences: [], children: [] };
  const built: unknown[] = [];
  const root = { ...node, children: [node] };
  await assert.rejects(assembleTrackScene({ root }, {}, "scene", () => {},
    { stageBinding: {}, environment: {}, signal: abort.signal }, {
      inspectRoot: () => ({ candidates: [] }), validateInspection: () => {},
      prsController: () => undefined,
      localNodeMatrix(current: unknown) {
        built.push(current);
        setTimeout(() => abort.abort(), 0);
        now += 50;
        return new Matrix4();
      },
    }), { name: "AbortError" });
  assert.deepEqual(built, [root]);
});
