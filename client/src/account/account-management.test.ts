import assert from "node:assert/strict";
import test from "node:test";
import { deleteAccount, deleteKart, managedKarts, managementError } from "./account-management";
import { accountService, item, summaryFixture, TEST_ORIGIN, TEST_TOKEN } from "./account-test-fixtures";
import { BrowserAccountSession } from "./browser-session";
import { defaultLocalProfile } from "../ui/local-profile";

async function setup() {
  const profile = defaultLocalProfile();
  profile.lockedItems = [{ category: 3, itemId: 2, serial: 0 }];
  profile.myRoom.displayKarts = [{ category: 3, itemId: 3, serial: 0 }];
  const service = accountService(summaryFixture(), [
    item(3, 0, { systemKey: "practiceKart" }), item(3, 387), item(3, 1, { quantity: 2 }),
    item(3, 2), item(3, 3), item(3, 4, { expiresAt: 5 }), item(3, 5, { quantity: 0 }), item(52, 1),
  ], 1000);
  const cleared: string[] = [];
  const session = new BrowserAccountSession({ backendOrigin: TEST_ORIGIN, token: TEST_TOKEN,
    fetch: service.fetch, now: () => 1000, clearToken: origin => cleared.push(origin) });
  await session.refresh();
  service.calls.length = 0;
  const entries = managedKarts(session, profile, [{ itemId: 1, title: "爆烈 C1" }]);
  return { service, session, cleared, profile, entries };
}

test("only the current account with explicit credentials may be permanently deleted", async () => {
  const { session, service, cleared } = await setup();
  await assert.rejects(deleteAccount(session, "other", "pw"), /INVALID_CONFIRMATION/);
  await assert.rejects(deleteAccount(session, "driver_1", ""), /INVALID_CREDENTIALS/);
  assert.deepEqual(service.paths(), []);
  service.on("POST /api/account/delete", { status: 401, body: { error: "INVALID_CREDENTIALS" } });
  await assert.rejects(deleteAccount(session, "driver_1", "wrong"), /INVALID_CREDENTIALS/);
  assert.equal(session.expired, false);
  assert.deepEqual(cleared, []);
  service.on("POST /api/account/delete", { status: 200, body: {} });
  await assert.rejects(deleteAccount(session, "driver_1", "pw"), /UNCONFIRMED_CHANGE/);
  assert.equal(session.isClosed, false);
  service.on("POST /api/account/delete", { status: 200, body: { ok: true } });
  await deleteAccount(session, "driver_1", "pw");
  assert.deepEqual(service.calls.at(-1), { path: "/api/account/delete", method: "POST",
    authorization: "Bearer " + TEST_TOKEN, body: { username: "driver_1", password: "pw", confirm: "DELETE" } });
  session.finishAccountDeletion();
  assert.equal(session.summary(), undefined);
  assert.deepEqual(session.inventory(), []);
  assert.deepEqual(cleared, [TEST_ORIGIN]);
});

test("private inventory omits catalog entries, starter karts, expired rows and unrelated categories", async () => {
  const { entries } = await setup();
  assert.deepEqual(entries.map(k => [k.itemId, k.protected]), [[387, true], [1, false], [2, true], [3, true]]);
  assert.equal(entries[1]!.title, "爆烈 C1");
});

test("deletion waits for profile writes and refuses changed or protected karts without posting", async () => {
  const { entries, session, service } = await setup();
  const kart = entries[1]!;
  const options = { settleProfile: async () => true, current: () => kart, applyProfile: () => {} };
  await assert.rejects(deleteKart(session, kart, { ...options, settleProfile: async () => false }), /PROFILE_PENDING/);
  await assert.rejects(deleteKart(session, kart, { ...options, current: () => ({ ...kart, quantity: 1 }) }),
    /GARAGE_CHANGED/);
  for (const protectedKart of entries.filter(k => k.protected))
    await assert.rejects(deleteKart(session, protectedKart, { ...options, current: () => protectedKart }),
      /KART_PROTECTED/);
  assert.deepEqual(service.paths(), []);
});

test("one successful kart deletion reloads profile and inventory and never repeats a POST on refresh failure", async () => {
  const { entries, session, service, profile } = await setup();
  const kart = entries[1]!;
  let updated: unknown;
  const options = { settleProfile: async () => true, current: () => kart,
    applyProfile(document: unknown) { updated = document; } };
  service.on("POST /api/inventory/delete-kart", { status: 200, body: { ok: true } });
  service.on("GET /api/account/profile", { status: 200, body: profile });
  assert.equal(await deleteKart(session, kart, options), "deleted");
  assert.deepEqual(service.paths(), ["POST /api/inventory/delete-kart", "GET /api/account/profile",
    "GET /api/account", "GET /api/inventory"]);
  assert.deepEqual(service.calls[0]!.body, { itemId: 1, quantity: 2, confirm: "DELETE" });
  assert.deepEqual(updated, profile);
  service.calls.length = 0;
  service.on("GET /api/account/profile", { status: 503 });
  assert.equal(await deleteKart(session, kart, options), "reload");
  assert.equal(service.calls.filter(c => c.method === "POST").length, 1);
  assert.match(managementError(new Error("ACCOUNT_IN_USE")), /家园/);
});
