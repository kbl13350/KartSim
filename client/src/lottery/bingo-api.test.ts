import assert from "node:assert/strict";
import test from "node:test";
import { AccountServiceError } from "../account/account-api";
import { BingoApi, parseBingoResult, parseBingoState } from "./bingo-api";
import { LotteryApi } from "./lottery-api";

const material = { category: 24, itemId: 1241, name: "光明骑士幸运宝石", owned: 10 };
const reward = { category: 3, itemId: 1609, name: "奖励车辆", count: 1, days: 0 };
const state = {
  activity: { open: true, enabled: true, start: null, end: null }, eventId: 16, setId: 1, points: 2,
  sets: [{ id: 1, mileagePoints: 900, rewards: [reward] }],
  board: { round: 1, cells: Array.from({ length: 25 }, (_, index) => ({ index, number: index + 26, marked: index < 5 })),
    lines: Array.from({ length: 12 }, (_, index) => ({ index, cells: [0, 1, 2, 3, 4], stockId: 1,
      rewards: [reward], complete: index === 0, rewarded: index === 0 })),
    completedLines: [0], rewardedLines: [0], lastNumber: 50, complete: false },
  canSelect: false, canClaimMileage: false,
  materials: { regular: material, event: { ...material, itemId: 1242, owned: 2 }, key: { ...material, itemId: 862 } },
  packs: [], daily: { available: true, claimed: false, items: [reward] }, serverTime: 1_800_000_000_000,
};
const result = { bingo: state, draws: [{ stocks: [1], items: [reward],
  bingo: { number: 50, duplicate: true, lines: [] } }], prizes: [],
  wallet: { coupon: 10, lucci: 20, koin: 30 }, holdings: { "24:1241": 9 } };

test("Bingo parses a persisted board, 1–50 numbers, rewards and balances", () => {
  const parsed = parseBingoState(state);
  assert.equal(parsed.board.cells[24]!.number, 50);
  assert.equal(parsed.board.lines[0]!.rewarded, true);
  assert.equal(parsed.materials.event.itemId, 1242);
  assert.deepEqual(parsed.board.rewardedLines, [0]);
  assert.equal(parsed.activity.start, undefined);
  const draw = parseBingoResult(result);
  assert.equal(draw.draws[0]!.bingo!.duplicate, true);
  assert.equal(draw.holdings.get("24:1241"), 9);
  assert.equal(draw.counters.size, 0);
});

test("invalid board data cannot become an actionable Bingo screen", () => {
  const invalid = (value: unknown) => assert.throws(() => parseBingoState(value),
    (error: unknown) => error instanceof AccountServiceError && error.code === "INVALID_RESPONSE");
  invalid({ ...state, setId: 7 });
  invalid({ ...state, points: -1 });
  invalid({ ...state, board: { ...state.board, cells: state.board.cells.slice(1) } });
  invalid({ ...state, board: { ...state.board, cells: state.board.cells.map(c => ({ ...c, number: 1 })) } });
  invalid({ ...state, board: { ...state.board, lines: state.board.lines.map(l => ({ ...l, index: 12 })) } });
  invalid({ ...state, board: { ...state.board, lastNumber: 51 } });
  invalid({ ...state, board: { ...state.board, rewardedLines: [0, 0] } });
  invalid({ ...state, board: { ...state.board, complete: "false" } });
});

test("Bingo requests keep their operation and idempotency id; daily uses Bingo", async () => {
  const calls: Array<{ path: string; body?: object; method?: string }> = [];
  const session = { async requestJson(path: string, init?: RequestInit) {
    calls.push({ path, ...(init ? { body: JSON.parse(String(init.body)), method: init.method } : {}) });
    if (path === "/api/lottery/bingo") return state;
    if (path === "/api/lottery/daily") return { wallet: result.wallet, items: [] };
    return result;
  } };
  const api = new BingoApi(session);
  await api.state();
  await api.select(1, "selection-id");
  await api.draw(1242, 10, "draw-id");
  await api.claim("board", "claim-id");
  await api.claim("mileage", "mileage-id");
  await new LotteryApi(session).claimDaily("bingo");
  assert.deepEqual(calls, [
    { path: "/api/lottery/bingo" },
    { path: "/api/lottery/bingo/select", method: "POST", body: { requestId: "selection-id", setId: 1 } },
    { path: "/api/lottery/bingo/draw", method: "POST", body: { requestId: "draw-id", itemId: 1242, count: 10 } },
    { path: "/api/lottery/bingo/claim", method: "POST", body: { requestId: "claim-id", mode: "board" } },
    { path: "/api/lottery/bingo/claim", method: "POST", body: { requestId: "mileage-id", mode: "mileage" } },
    { path: "/api/lottery/daily", method: "POST", body: { activity: "bingo" } },
  ]);
});
