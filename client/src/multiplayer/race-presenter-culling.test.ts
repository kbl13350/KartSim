import assert from "node:assert/strict";
import test from "node:test";
import { BufferGeometry, Float32BufferAttribute, Group, Mesh, MeshBasicMaterial,
  PerspectiveCamera } from "three";

import { LOD_NEAR, restoreRacerDetail, updateRacePresenterParticipants,
  type RacePresenterParticipantsHost } from "./race-presenter-participants";

/** An eight-racer room seen from the origin along -z; `place` puts each remote kart. */
function room(place: Array<[number, number, number]>, scale = 1) {
  const camera = new PerspectiveCamera(60, 16 / 9, 0.1, 2000);
  camera.updateMatrixWorld();
  const calls = new Map<string, Record<string, unknown>>();
  const ids = ["me", ...place.map((_, index) => `peer${index}`)];
  const racers = ids.map(id => {
    const called: Record<string, unknown> = {};
    calls.set(id, called);
    const note = (name: string) => (..._args: unknown[]) => {
      called[name] = (called[name] as number ?? 0) + 1;
    };
    return {
      playerId: id,
      vehicle: {
        imported: { renderScene: { update: note("outlines"),
          setOutlinesSkipped(skip: boolean) { called.skipped = skip; } } },
        lampFlares: { setInputPair() {}, update() {} },
        trails: { object: { visible: true }, setState() {}, update: note("trails") },
        accessories: [{ kind: "headBand", render: { setOwnerState: note("ownerState"),
          scene: { update: note("accessory") } } }],
        decoration: { scene: { update: note("decoration") } },
      },
      characters: { ordinary: { scene: { update(...args: unknown[]) {
        called.lod = args[5];
        called.motion = args[4];
      } } } },
    };
  });
  const nut = () => {
    const geometry = new BufferGeometry();
    geometry.setAttribute("position", new Float32BufferAttribute([0.02, 0, 0, -0.02, 0, 0], 3));
    return new Mesh(geometry, new MeshBasicMaterial());
  };
  const views = new Map(ids.map(id => [id, {
    root: new Group().add(nut()), update() {}, updatePose() {},
    updateRemote() { calls.get(id)!.pose = true; },
  }]));
  const results = new Map<string, number | null>();
  const host = {
    playerId: "me", camera, views,
    assets: { map: { stageBinding: { beginFrame() {} } }, participants: racers },
    runtime: {
      local: {
        physics: { body: { position: { x: 0, y: 0, z: -5 } }, state: {},
          consumeKartAnimationInput() {} },
        track: { updateRender() {} }, resetVisible: () => true,
        warpNext: { presentationVisible: () => true },
      },
      localPresentation: undefined,
      remotes: {
        consumePresentation: () => ({ motion: { boosterState: 0, instantAccelerationActive: false },
          animation: "driving" }),
        copyWebPose(id: string) {
          const [x, y, z] = place[ids.indexOf(id) - 1]!;
          return { position: { x, y, z }, visualScale: { x: scale, y: scale, z: scale } };
        },
        presentationVisible: () => true, hasDeparted: () => false, giant: () => undefined,
      },
      finishSnapshot: () => [],
      resultSnapshot: () => [...results].map(([playerId, elapsedMs]) => ({ playerId, elapsedMs })),
      draftPresentationVisible: () => false, draftBurstActive: () => false,
    },
    initialPoses: new Map(), linkedPresentations: new Map(), giantAppearances: new Map(),
    retiredCharacterIds: new Set(), localRetirePending: false,
    winnerMotion: { consume: () => undefined },
  };
  let effects = 0;
  const update = () => updateRacePresenterParticipants(
    host as unknown as RacePresenterParticipantsHost, 1000, 1280, 720,
    { updateRemoteVehicleEffects() { effects += 1; }, updateLocalVehicleEffects() {} });
  return { calls, racers, views, results, update, effects: () => effects };
}

test("an ordinary room rests the outlines, rider and accessories of a kart out of view", () => {
  const { calls, views, racers, results, update, effects } = room([[0, 0, -20], [0, 0, 30]]);
  const poses = update();
  assert.equal(poses.length, 2); // both stay on the minimap
  assert.equal(views.get("peer0")!.root.visible, true);
  assert.equal(calls.get("peer0")!.lod, undefined); // everything, as before
  assert.equal(calls.get("peer0")!.accessory, 1);

  const behind = calls.get("peer1")!;
  assert.equal(views.get("peer1")!.root.visible, false);
  assert.equal((behind.lod as { animate: boolean }).animate, false);
  assert.equal(behind.accessory, undefined);
  // What must not jump when it comes back goes on: pose, effects, balloon, ribbon.
  assert.deepEqual([behind.pose, behind.trails, behind.decoration, behind.ownerState], [true, 1, 1, 1]);
  assert.equal(effects(), 2);
  assert.equal(racers[2]!.vehicle.trails.object.visible, true);

  // A retirement arrives once, in view or not.
  results.set("peer1", null);
  update();
  assert.equal((behind.lod as { animate: boolean }).animate, true);
  assert.equal((behind.motion as { finishMotion: number }).finishMotion, 13);
});

test("an ordinary room draws a kart at any distance, without outlines beyond LOD_NEAR", () => {
  const { calls, views, update } = room([[0, 0, -600], [0, 0, -LOD_NEAR + 1], [1, 0, -20],
    [2, 0, -20], [3, 0, -20], [4, 0, -20], [5, 0, -20]]);
  update();
  update();
  assert.equal(views.get("peer0")!.root.visible, true);
  assert.equal(calls.get("peer0")!.skipped, true);
  for (let index = 1; index < 7; index++) {
    assert.equal(calls.get(`peer${index}`)!.lod, undefined, `peer${index}`);
    assert.equal(calls.get(`peer${index}`)!.skipped, false);
  }
});

test("a giant kart stays drawn while a part of it is in view", () => {
  const beside: [number, number, number] = [0, 0, 12];
  const small = room([beside]);
  small.update();
  assert.equal(small.views.get("peer0")!.root.visible, false);
  const giant = room([beside], 4);
  giant.update();
  assert.equal(giant.views.get("peer0")!.root.visible, true);
});

test("the result pages show a kart that was far away with all its parts and outlines", () => {
  const { calls, racers, views, update } = room([[0, 0, -300]]);
  update();
  const root = views.get("peer0")!.root;
  assert.equal(root.children[0]!.layers.isEnabled(0), false);
  restoreRacerDetail(racers[1]!, views.get("peer0"));
  assert.equal(root.children[0]!.layers.isEnabled(0), true);
  assert.equal(calls.get("peer0")!.skipped, false);
});
