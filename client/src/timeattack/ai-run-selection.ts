/** AI runs use resource-backed stock karts that the v12 recorder can represent. */
export interface AIKart {
  itemId: number; path: string; title: string; internalId: string; systemKey?: string;
}

export function aiKartAllowed(kart: AIKart): boolean {
  return Number.isInteger(kart.itemId) && kart.itemId > 0 && kart.itemId <= 32767 && !kart.systemKey &&
    !/dummybox/i.test(kart.internalId) && !/[纸紙]箱/.test(kart.title);
}

export function searchAIKarts(karts: AIKart[], query: string): AIKart[] {
  const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return karts.filter(kart => aiKartAllowed(kart) &&
    terms.every(term => `${kart.title} ${kart.internalId} ${kart.itemId}`.toLowerCase().includes(term)));
}
