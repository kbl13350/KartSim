import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

import { Group, PerspectiveCamera } from "three";

import { openMirrorLibrary } from "../ui/item-hud-test-support";
import { loadGroundPet } from "./ground-pet";

const stage = { environment: undefined, binding: undefined };

test("slot 21 uses its own catalog entries and never requests flying-pet resources", async () => {
  const reads: string[] = [];
  const library = {
    itemTableGarageDefinitions: async () => [
      { kind: "flyingPet", itemId: 1, internalId: "air" },
      { kind: "pet", itemId: 1, internalId: "dog2" },
    ],
    exactCanonicalCandidates(path: string) { reads.push(path); return []; },
  };
  for (const itemId of [undefined, 0, 2]) {
    assert.equal(await loadGroundPet({ ...stage, library, itemId }), undefined);
  }
  for (const item of [{ internalId: "../dog2" }, { kind: "flyingPet", internalId: "air" }]) {
    assert.equal(await loadGroundPet({ ...stage, library, item }), undefined);
  }
  assert.deepEqual(reads, []);
  assert.equal(await loadGroundPet({ ...stage, library, itemId: 1 }), undefined);
  assert.deepEqual(reads, ["pet_/dog2/param.bml"]);
});

const mirror = fileURLToPath(new URL("../../../mirror/p3553/", import.meta.url));
const containers = existsSync(mirror) ? readdirSync(mirror).filter(file => /^pet_.+\.rho$/i.test(file)) : [];
const missing = !containers.length || containers.some(file => statSync(join(mirror, file)).size < 256);

test("all ordinary pets load their actual idle and riding skins, animate, remount and release", {
  skip: missing && "Local pet archives missing or Git LFS pointers",
}, async () => {
  const catalog = JSON.parse(readFileSync(new URL("../../../server-go/internal/data/economy/catalog.json",
    import.meta.url), "utf8")) as { items: { kind: string; itemId: number; internalId: string }[] };
  const items = catalog.items.filter(item => item.kind === "pet");
  assert.equal(items.length, 206);
  const library = { ...openMirrorLibrary(containers), itemTableGarageDefinitions: async () => items };
  const camera = new PerspectiveCamera();
  camera.position.set(0, -5, 1);
  camera.lookAt(0, 0, 0);
  const kart = new Group(), next = new Group();

  for (const item of items) {
    for (const mode of ["preview", "race"] as const) {
      const pet = await loadGroundPet({ ...stage, library, mode, itemId: item.itemId });
      const label = item.internalId + " " + mode;
      assert.ok(pet, label);
      try {
        assert.equal(pet.state, undefined, label);
        assert.equal(pet.modelSource.root.value.className, "RePet2", label);
        if (mode === "preview") assert.equal(pet.idle.clips.size, 8, label);
        else assert.ok(pet.equipped && pet.initial === pet.equipped, label);
        pet.mount(kart);
        assert.ok(pet.object.matrix.elements[12] < 0, label);
        for (const time of [1, 150, 1120, 8410, 29000]) {
          pet.update(time, camera, 880, 460, false);
          pet.first.collect();
          const box = pet.first.skin.geometry.boundingBox;
          assert.ok(!box.isEmpty() && [...box.min, ...box.max].every(Number.isFinite), label);
          assert.ok(pet.object.visible, label);
        }
        pet.reset();
        pet.mount(next);
        assert.equal(kart.children.length, 0, label);
        assert.equal(next.children.length, 1, label);
      } finally {
        pet.dispose();
      }
      assert.equal(next.children.length, 0, label);
      assert.equal(pet.resources.length, 0, label);
    }
  }
});
