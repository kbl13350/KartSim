import assert from "node:assert/strict";
import test from "node:test";
import type { AccountSession } from "../account/account-session";
import { AI_RUN_DUPLICATE, AIRunError, uploadAIInput } from "./ai-runs-api";

/** A session whose data service gives one answer. */
function answering(status: number, body: unknown): AccountSession {
  return { authorizedFetch: async () => new Response(JSON.stringify(body), { status }) } as unknown as AccountSession;
}
const upload = (session: AccountSession) => uploadAIInput(session, new Blob(["{}"]), "指法.json", "request",
  { trackId: "village_R01", kartId: 1587, laps: 2, speed: 7, booster: 0 });
async function refused(session: AccountSession): Promise<AIRunError> {
  const error = await upload(session).then(() => undefined, (error: unknown) => error);
  assert.ok(error instanceof AIRunError);
  return error;
}

test("an upload of a 指法 the AI 榜 already has says whose record is in the way", async () => {
  const own = await refused(answering(409, { error: "AI_RUN_DUPLICATE", self: true }));
  assert.equal(own.code, AI_RUN_DUPLICATE);
  assert.match(own.message, /^你已经上传过这份指法/);
  assert.match(own.message, /不能重复上传/);
  const other = await refused(answering(409, { error: "AI_RUN_DUPLICATE", self: false }));
  assert.equal(other.code, AI_RUN_DUPLICATE);
  assert.match(other.message, /^已有玩家上传过相同的指法/);
  // An answer without the field is not taken for the player's own record.
  assert.equal((await refused(answering(409, { error: "AI_RUN_DUPLICATE" }))).message, other.message);
});

test("other refusals keep their own words and carry the server's code", async () => {
  const conflict = await refused(answering(409, { error: "AI_RUN_CONFLICT" }));
  assert.equal(conflict.code, "AI_RUN_CONFLICT");
  assert.equal(conflict.message, "该记录已保存其他结果，请刷新列表。");
  const unknown = await refused(answering(503, { error: "SOMETHING_NEW" }));
  assert.equal(unknown.code, "SOMETHING_NEW");
  assert.equal(unknown.message, "请求失败（503），请稍后重试。");
  assert.equal((await refused(answering(500, null))).code, "");
});

test("an accepted upload answers with its record", async () => {
  const row = { id: 7, trackId: "village_R01", status: "pending", nickname: "玩家" };
  assert.deepEqual(await upload(answering(200, row)), row);
});
