import { AccountServiceError } from "../account/account-api";
import { newRequestId, parseDrawResult, parseLotteryActivity, parseLotteryDaily, parseLotteryItem,
  parseLotteryPacks, parseOwnedItemRef, type DrawResult, type LotteryActivity, type LotteryDaily,
  type LotteryDraw, type LotteryItem, type LotteryPack, type LotterySession, type OwnedItemRef } from "./lottery-api";

export interface BingoCell { index: number; number: number; marked: boolean }
export interface BingoLine {
  index: number;
  cells: number[];
  stockId: number;
  rewards: LotteryItem[];
  complete: boolean;
  rewarded: boolean;
}
export interface BingoSet { id: number; mileagePoints: number; rewards: LotteryItem[] }
export interface BingoState {
  activity: LotteryActivity;
  eventId: number;
  setId: number;
  points: number;
  sets: BingoSet[];
  board: {
    round: number;
    cells: BingoCell[];
    lines: BingoLine[];
    completedLines: number[];
    rewardedLines: number[];
    lastNumber: number | null;
    complete: boolean;
  };
  canSelect: boolean;
  canClaimMileage: boolean;
  materials: { regular: OwnedItemRef; event: OwnedItemRef; key: OwnedItemRef };
  packs: LotteryPack[];
  daily: LotteryDaily;
  serverTime: number;
}
export interface BingoDraw extends LotteryDraw {
  bingo?: { number: number; duplicate: boolean; lines: number[] };
}
export interface BingoResult extends DrawResult { bingo: BingoState; draws: BingoDraw[] }

function invalid(what: string): never {
  throw new AccountServiceError("INVALID_RESPONSE", 0, `BINGO2: ${what}`);
}
function object(value: unknown, what: string): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) invalid(what);
  return value as Record<string, unknown>;
}
function array(value: unknown, what: string): unknown[] {
  if (!Array.isArray(value)) invalid(what);
  return value;
}
function integer(value: unknown, what: string, min = 0, max = Number.MAX_SAFE_INTEGER): number {
  if (typeof value !== "number" || !Number.isSafeInteger(value) || value < min || value > max) invalid(what);
  return value;
}
function boolean(value: unknown, what: string): boolean {
  if (typeof value !== "boolean") invalid(what);
  return value;
}
function indices(value: unknown, what: string, max: number): number[] {
  const result = array(value, what).map(n => integer(n, what, 0, max));
  if (new Set(result).size !== result.length) invalid(what);
  return result;
}
function rewards(value: unknown): LotteryItem[] { return array(value, "rewards").map(parseLotteryItem); }

/** Validate all board indices before they are used to place original artwork. */
export function parseBingoState(value: unknown): BingoState {
  const body = object(value, "state"), board = object(body.board, "board");
  const materials = object(body.materials, "materials");
  const cells = array(board.cells, "cells").map(raw => {
    const cell = object(raw, "cell");
    return { index: integer(cell.index, "cell.index", 0, 24), number: integer(cell.number, "cell.number", 1, 50),
      marked: boolean(cell.marked, "cell.marked") };
  });
  if (cells.length !== 25 || new Set(cells.map(c => c.index)).size !== 25 ||
    new Set(cells.map(c => c.number)).size !== 25) invalid("cells");
  const lines = array(board.lines, "lines").map(raw => {
    const line = object(raw, "line");
    const cells = indices(line.cells, "line.cells", 24);
    if (cells.length !== 5) invalid("line.cells");
    return { index: integer(line.index, "line.index", 0, 11), cells,
      stockId: integer(line.stockId, "line.stockId", 1), rewards: rewards(line.rewards),
      complete: boolean(line.complete, "line.complete"), rewarded: boolean(line.rewarded, "line.rewarded") };
  });
  if (lines.length !== 12 || new Set(lines.map(l => l.index)).size !== 12) invalid("lines");
  const sets = array(body.sets, "sets").map(raw => {
    const set = object(raw, "set");
    return { id: integer(set.id, "set.id", 1), mileagePoints: integer(set.mileagePoints, "set.mileagePoints", 1),
      rewards: rewards(set.rewards) };
  });
  const setId = integer(body.setId, "setId", 1);
  if (new Set(sets.map(s => s.id)).size !== sets.length || !sets.some(s => s.id === setId)) invalid("sets");
  return {
    activity: parseLotteryActivity(body.activity), eventId: integer(body.eventId, "eventId", 1), setId,
    points: integer(body.points, "points"), sets,
    board: { round: integer(board.round, "round"), cells, lines,
      completedLines: indices(board.completedLines, "completedLines", 11),
      rewardedLines: indices(board.rewardedLines, "rewardedLines", 11),
      lastNumber: board.lastNumber === null ? null : integer(board.lastNumber, "lastNumber", 1, 50),
      complete: boolean(board.complete, "board.complete") },
    canSelect: boolean(body.canSelect, "canSelect"), canClaimMileage: boolean(body.canClaimMileage, "canClaimMileage"),
    materials: { regular: parseOwnedItemRef(materials.regular), event: parseOwnedItemRef(materials.event),
      key: parseOwnedItemRef(materials.key) },
    packs: parseLotteryPacks(body.packs), daily: parseLotteryDaily(body.daily),
    serverTime: integer(body.serverTime, "serverTime"),
  };
}

export function parseBingoResult(value: unknown): BingoResult {
  const body = object(value, "result"), result = parseDrawResult(body);
  const rawDraws = array(body.draws, "draws");
  const draws: BingoDraw[] = result.draws.map((draw, index) => {
    const raw = object(rawDraws[index], "draw");
    if (raw.bingo === undefined) return draw;
    const bingo = object(raw.bingo, "draw.bingo");
    return { ...draw, bingo: { number: integer(bingo.number, "draw.number", 1, 50),
      duplicate: boolean(bingo.duplicate, "draw.duplicate"), lines: indices(bingo.lines, "draw.lines", 11) } };
  });
  return { ...result, draws, bingo: parseBingoState(body.bingo) };
}

/** Account-backed Bingo; all outcomes and balances come from the data service. */
export class BingoApi {
  constructor(readonly session: LotterySession) {}

  async state(): Promise<BingoState> {
    return parseBingoState(await this.session.requestJson("/api/lottery/bingo"));
  }
  private async post(action: string, body: object): Promise<BingoResult> {
    return parseBingoResult(await this.session.requestJson(`/api/lottery/bingo/${action}`,
      { method: "POST", body: JSON.stringify(body) }));
  }
  select(setId: number, requestId = newRequestId()): Promise<BingoResult> {
    return this.post("select", { requestId, setId });
  }
  draw(itemId: number, count: 1 | 10, requestId = newRequestId()): Promise<BingoResult> {
    return this.post("draw", { requestId, itemId, count });
  }
  claim(mode: "board" | "mileage", requestId = newRequestId()): Promise<BingoResult> {
    return this.post("claim", { requestId, mode });
  }
}
