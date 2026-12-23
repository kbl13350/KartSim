import assert from "node:assert/strict";
import test from "node:test";
import { AccountServiceError } from "../account/account-api";
import type { BrowserAccountSession } from "../account/browser-session";
import { isOpen, dates, levelOf, SeasonApi } from "./api";
import { replayPixel } from "./pixel";

test("inclusive release start and exclusive end in Beijing time", () => {
  const r = { from: Date.UTC(2026, 11, 30, 22), until: Date.UTC(2027, 0, 20, 22) };
  assert(!isOpen(r, r.from - 1));
  assert(isOpen(r, r.from));
  assert(!isOpen(r, r.until));
  assert.equal(dates(r), "12-31 06:00 至 01-21 05:59");
  const track = {
    kind: "premium",
    item: 97,
    price: 580,
    stages: [0, 10, 25].map((points, i) => ({ level: i + 1, points, stocks: [] })),
  };
  assert.deepEqual(
    [0, 9, 10, 25, 100].map((n) => levelOf(track, n)),
    [1, 1, 2, 3, 3],
  );
});
test("pixel replay agrees with the server for uint32 wrap, missed and repeated grabs", () => {
  const r = { level: 3, seed: 4294967294, key: "round", start: 0, end: 60000 };
  const moves = [2, 5, 5, 3, 5, 8, 3].map((column, i) => ({ column, at: i * 1600 + 500 }));
  const replay = replayPixel(r, moves);
  assert.equal(replay.score, 1200);
  assert.deepEqual([...replay.taken], [16, 20, 19, 21, 28, 36]);
  for (const move of [
    { at: 60000, column: 4 },
    { at: 0, column: 3 },
    { at: 200, column: 9 },
    { at: 400, column: -1 },
  ]) {
    assert.throws(() => replayPixel(r, [move]));
  }
  assert.throws(() =>
    replayPixel(r, [
      { at: 400, column: 4 },
      { at: 450, column: 4 },
    ]),
  );
});
test("a failed response after submitting a purchase must not double charge on retry", async () => {
  const ids: string[] = [];
  const api = new SeasonApi({
    requestJson: async (_: string, req: RequestInit) => {
      ids.push(JSON.parse(String(req.body)).requestId);
      if (ids.length === 1) throw new AccountServiceError("DATA_SERVICE_UNAVAILABLE");
      if (ids.length === 2) return {};
      if (ids.length === 4) throw new AccountServiceError("ITEM_NOT_ENOUGH", 409);
      return { message: "ok" };
    },
  } as unknown as BrowserAccountSession);
  const buy = () => api.submit({ action: "exchange", key: "example" });
  await assert.rejects(buy());
  await assert.rejects(buy());
  await buy();
  await assert.rejects(buy());
  await buy();
  assert.equal(ids[0], ids[1]);
  assert.equal(ids[1], ids[2]);
  assert.notEqual(ids[2], ids[3]);
  assert.notEqual(ids[3], ids[4]);
});
