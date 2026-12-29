/** AI runs use resource-backed stock karts that the v12 recorder can represent. */
export interface AIKart {
  itemId: number; path: string; title: string; internalId: string; systemKey?: string;
}

/**
 * The one race every AI 榜 run is driven in: 标准速度 (7), 个人赛 (booster 0), and the lap count the track's own
 * resources give it. The player chooses the track and the stock kart; none of these three.
 */
export const AI_RUN_RULES = { speed: 7, booster: 0 } as const;

/** The laps of an AI 榜 run on a track: the track's own count, 2 when its resources do not say. */
export function aiRunLaps(trackLaps: number | undefined): number {
  return typeof trackLaps === "number" && Number.isInteger(trackLaps) && trackLaps >= 1 && trackLaps <= 9 ? trackLaps : 2;
}

/** 与 AI 对战: the player wins by finishing in less time than the AI run took. */
export function beatsAIRun(elapsedMs: number, aiElapsedMs: number): boolean {
  return elapsedMs > 0 && aiElapsedMs > 0 && elapsedMs < aiElapsedMs;
}

export function aiKartAllowed(kart: AIKart): boolean {
  // AI uploads and KSV store only a number. Of the system karts sharing 0, only practice V1 can use it.
  const valid = kart.itemId === 0
    ? kart.systemKey === "practiceKart" && kart.internalId === "practiceV1"
    : Number.isInteger(kart.itemId) && kart.itemId > 0 && kart.itemId <= 65535 && !kart.systemKey;
  return valid && !/dummybox/i.test(kart.internalId) && !/[纸紙]箱/.test(kart.title);
}

export function findAIKart(karts: AIKart[], id: number): AIKart | undefined {
  return karts.find(kart => kart.itemId === id && aiKartAllowed(kart));
}

export function searchAIKarts(karts: AIKart[], query: string): AIKart[] {
  const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return karts.filter(kart => aiKartAllowed(kart) &&
    terms.every(term => `${kart.title} ${kart.internalId} ${kart.itemId}`.toLowerCase().includes(term)));
}
