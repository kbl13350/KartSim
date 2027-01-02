import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";
import type { Mesh, Object3D } from "three";
import { ItemIdx } from "../item/item-catalog";
import { FakePhysics } from "../item/item-race-test-support";
import type { RemoteGroundTrack } from "../multiplayer/remote-pose-grounding";
import { createStoryAiRace } from "./story-ai";

test("熊猫 11、15 关用原车手、车辆和路线进行三圈道具对决", async () => {
  const { loadResourceLibrary } = await import("../../tools/economy-export/resource-library.mjs");
  const { library, formats } = await loadResourceLibrary(fileURLToPath(new URL("../../../", import.meta.url)));
  const { StoryResources } = await import("./story-resources");
  const { Tr: Importer } = await import("../generated/library.js");
  const { if0: Loader } = await import("../generated/timeattack.js");
  const { _L: Track, LL: decodePose, kL: poseBuffer } = await import("../generated/world.js");
  const { LicenseItemRace } = await import("../license/license-item-race");
  const { updateLicenseMission } = await import("../license/license-mission");
  const loader = new Loader({ generationValue: () => 1, isGenerationCurrent: () => true,
    importer: new Importer(), userProfile: { equipment: { itemIds: { 70: 0 } } },
    requireAsset: (path: string) => library.get(path), getLibrary: () => library, toonStageBinding: new formats.ha() });
  const story = new StoryResources(library);
  const steps = await story.loadSteps("chapter_panda");
  for (const [step, track, kart, character, boxCount] of [
    [11, "panda_I01", 1645, 502, 39], [15, "brodi_I01", 1537, 60, 30],
  ] as const) {
    const mission = await story.loadMission("chapter_panda", steps.find(s => s.id === step)!);
    assert.equal(mission.track, track);
    assert.equal(mission.laps, 3);
    assert.ok(mission.ai);
    assert.deepEqual(mission.ai.items, [ItemIdx.rocket, ItemIdx.waterBomb, ItemIdx.booster, ItemIdx.waterFly,
      ItemIdx.shield]);
    assert.deepEqual([mission.ai.speed, mission.ai.accel, mission.ai.level], [45, 32, 1]);
    const ai = await createStoryAiRace(library, mission.ai, track, mission.laps);
    assert.equal(ai.ghost.equipment.kart, kart);
    assert.equal(ai.ghost.equipment.character, character);
    assert.equal(ai.ghost.solid, true);
    const map = await loader.loadAssetMap("track_/" + track + "/track.1s", track);
    const world = new Track(map.data, map.scene, map.renderScene, map.skydome) as unknown as RemoteGroundTrack;
    try {
      ai.bindRoute(map.data, world);
      // Load all four chapter riders through the actual race importer.
      for (const id of step === 11 ? [502, 503, 504, 505] : [character]) {
        const ghost = { ...ai.ghost, equipment: { ...ai.ghost.equipment, character: id } };
        const assets = await loader.loadGhostKartAssets(ghost, map.environment, map.stageBinding,
          mission.speed, "国服", undefined) as {
            imported: { renderScene: { dispose(): void } };
            character: { object: Object3D; dispose(): void };
          };
        try {
          assert.ok(assets.imported.renderScene);
          let vertices = 0;
          assets.character.object.traverse((node: Object3D) => {
            if ((node as Mesh).isMesh) vertices += (node as Mesh).geometry.attributes.position?.count ?? 0;
          });
          assert.ok(vertices > 0, "角色 " + id + " 须包含可绘制的网格");
        } finally {
          assets.character.dispose();
          assets.imported.renderScene?.dispose();
        }
      }
      const physics = new FakePhysics();
      const items = await LicenseItemRace.load({ library, spec: ai.spec, trackId: track, model: map.admission.parsed,
        environment: map.environment, stageBinding: map.stageBinding, physics });
      try {
        assert.equal(items.cubes?.cubes.length, boxCount);
        const results: unknown[] = [];
        const lifecycle = { phase: 2, startAtMs: 1000, finishAtMs: 0, effectiveTime: (t: number) => t,
          forceFinish(now: number, result: { failed: boolean }) { lifecycle.finishAtMs = now; return [result]; } };
        let playerDistance = 50000;
        const host = { paused: false, session: { lifecycle, selection: { story: { license: ai.spec } }, licenseItems: items },
          getPhysics: () => ({ runtime: { localForwardSpeed: 0 } }),
          getTrack: () => ({ data: {}, getRouteState: () => ({ distance: playerDistance }) }),
          handleTimeAttackActions: (actions: unknown[]) => results.push(...actions) };
        // This chapter restricts the AI to fly, rocket, bomb, shield, booster.
        // Against a leading player the first ticket is the water fly.
        ai.chance = () => 0;
        ai.draw = () => ItemIdx.waterFly;
        const start = ai.sample(0);
        // A stationary test player ranked ahead receives the rival's attacks.
        for (let t = 0; t < 160000 && ai.target.alive; t += 50) {
          items.update(host, t + 1000);
          updateLicenseMission({ host }, t + 1000);
          await Promise.resolve();
          if (t % 1000 === 0) {
            const pose = decodePose(ai.sample(t + 7000), poseBuffer());
            const p = pose.position;
            assert.ok(Number.isFinite(p.x + p.y + p.z + pose.forward.z));
            const ground = world.rayQuery({ ...p, y: p.y + 0.35 }, { x: 0, y: -1, z: 0 }, false);
            if (ground && ground.normal.y > 0.65) assert.ok(p.y >= ground.point.y - 0.001);
          }
        }
        assert.ok(physics.itemEffects.applied.some(event => event.kind === "trap"));
        assert.deepEqual(results, [{ failed: true }]);
        const elapsed = lifecycle.finishAtMs - lifecycle.startAtMs;
        assert.ok(ai.won(elapsed - 100));
        assert.ok(!ai.won(elapsed));
        // Restart before the next GO, then let the player attack a rival in front.
        lifecycle.finishAtMs = 0;
        playerDistance = 0;
        items.restart();
        assert.deepEqual(ai.sample(0), start);
        assert.equal(ai.target.alive, true);
        assert.deepEqual(items.authority.currentSlots, [-1, -1]);
        items.update(host, 2000);
        assert.ok(ai.ahead);
        physics.body.position = { ...ai.target.pose.position };
        await items.authority.sendItem("cube", { cubeId: 1 });
        assert.deepEqual(items.authority.currentSlots, [ItemIdx.waterFly, -1]);
        await items.authority.sendItem("use", { itemId: ItemIdx.waterFly });
        items.update(host, 2300);
        const halted = ai.target.pose.position;
        items.update(host, 2800);
        assert.deepEqual(ai.target.pose.position, halted);
        items.update(host, 3600);
        assert.notDeepEqual(ai.target.pose.position, halted);
        // Ahead of the player, only shield and boost retain weight here.
        // A shield blocks one missile, a second one lands.
        items.restart();
        ai.chance = () => 0;
        for (let now = 1000; now <= 7100; now += 50) items.update(host, now);
        const missile = items.catalog.get(ItemIdx.rocket)!.behaviour;
        assert.deepEqual(ai.hit(ItemIdx.rocket, missile), { result: "blocked", by: "shield" });
        assert.deepEqual(ai.hit(ItemIdx.rocket, missile), { result: "hit" });
        items.restart();
        ai.chance = () => 0.35;
        for (let now = 1000; now <= 7100; now += 50) items.update(host, now);
        assert.equal(ai.sample(13100).status, 1);
      } finally { items.dispose(); }
    } finally {
      map.renderScene.dispose();
      map.skydome?.dispose();
      map.environment.dispose();
    }
  }
});
