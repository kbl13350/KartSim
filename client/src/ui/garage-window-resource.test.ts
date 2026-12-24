import assert from "node:assert/strict";
import test from "node:test";
import { s2, T } from "../generated/formats.js";
import { mirrorArchives } from "../resources/mirror-archives.test-support";
import { garageWindowResource } from "./garage-selection-view";

const path = "dialog/garageDialog/myGarageDialog@zz.bml";

test("我的物品 opens the seasonal and original garage layouts", async () => {
  for (const sourceName of ["season_catalog.rho", "dialog.rho"]) {
    const resource = garageWindowResource({
      canonicalCandidates(key) {
        assert.equal(key, path);
        const entry = sourceName === "dialog.rho" ? key.slice("dialog/".length) : key;
        return [{ sourceKind: "rho", sourceName, bytes: () => mirrorArchives().read(sourceName, entry) }];
      },
    });
    const panel = s2(await resource.bytes());
    assert.equal(panel.name, "Panel");
    const names = new Set<string>();
    const stack = [panel];
    while (stack.length) {
      const node = stack.pop()!;
      names.add(T(node, "name"));
      stack.push(...node.children);
    }
    for (const control of ["captionDlgFrame", "itemList", "itemListBar", "charKartPreview", "ok", "cancel"])
      assert.ok(names.has(control), `${sourceName} missing ${control}`);
  }
});

test("我的物品 requires one layout from a recognized Rho archive", () => {
  const original = { sourceKind: "rho", sourceName: "Dialog.RHO" };
  const resolve = (...files: typeof original[]) =>
    garageWindowResource({ canonicalCandidates: () => files });
  assert.equal(resolve(original), original);
  assert.throws(() => resolve(), /实际 0/);
  assert.throws(() => resolve(original, { ...original, sourceName: "season_catalog.rho" }), /实际 2/);
  assert.throws(() => resolve({ ...original, sourceKind: "rho5" }), /必须来自/);
  assert.throws(() => resolve({ ...original, sourceName: "season_room.rho" }), /必须来自/);
});
