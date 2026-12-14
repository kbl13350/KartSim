export const REPEAT_SCHEMA = "kart-action-repeat-v2";
export const EVENT_SCHEMA = "ordered-events-v1";
export const REPEAT_HEADS = [4, 3, 2, 2, 2, 5] as const;
export const REPEAT_ORDER: readonly (readonly number[])[] = [[], [0], [1], [0, 1], [1, 0]];
export interface RepeatEdge { action: number; down: boolean }
export const REPEAT_KEYS = [["up", 2], ["down", 3], ["left", 0], ["right", 1],
  ["drift", 4], ["boost", 5], ["exceed", 8]] as const;

export function validateRepeatMetadata(file: any): void {
  const expected: Record<string, unknown> = { actionSchema: REPEAT_SCHEMA, eventSchema: EVENT_SCHEMA,
    heads: [...REPEAT_HEADS], repeatOrder: REPEAT_ORDER, ordinaryMode: "zero-drop-v8", repeat: 1 };
  for (const [key, value] of Object.entries(expected))
    if (JSON.stringify(file[key]) !== JSON.stringify(value)) throw new Error(`invalid repeat-v2 ${key}`);
  if (file.format !== 1 || (file.histFrames ?? 1) !== 1 || file.tickMs !== 8 || file.obsDim !== 176)
    throw new Error("repeat-v2 requires format=1, obsDim=176, histFrames=1 and tickMs=8");
  if (file.finishDriftGuard === true || (file.actionMode ?? "factorized") !== "factorized")
    throw new Error("repeat-v2 requires its factorized zero-drop-v8 execution rules");
  if (!Number.isInteger(file.trainedSteps) || file.trainedSteps < 1 || !Array.isArray(file.repeatCounts) ||
      file.repeatCounts.length !== 5 || file.repeatCounts.some((n: number) => !Number.isInteger(n) || n < 0) ||
      file.repeatCounts.slice(1).reduce((a: number, b: number) => a + b, 0) < 1)
    throw new Error("repeat-v2 requires a trained repeat head");
}

export function validateRepeatChoice(choice: readonly number[]): void {
  if (choice.length !== 6 || choice.some((n, i) => !Number.isInteger(n) || n < 0 || n >= REPEAT_HEADS[i]!))
    throw new Error("invalid repeat-v2 six-head choice");
}

export function accelFromEdges(held: any, edges: readonly RepeatEdge[]): number {
  let up = !!held.up, released = false, retapped = false;
  for (const edge of edges) if (edge.action === 2) {
    if (!edge.down && up) released = true;
    if (edge.down && released) retapped = true;
    up = edge.down;
  }
  return up && !retapped ? 1 : 0;
}

export function appendRepeat(ordinary: readonly RepeatEdge[], repeat: number): RepeatEdge[] {
  if (!Number.isInteger(repeat) || repeat < 0 || repeat > 4) throw new Error("invalid repeat head");
  const edges = ordinary.map(edge => ({ ...edge }));
  for (const action of REPEAT_ORDER[repeat]!) edges.push({ action, down: true });
  if (edges.length > 64) throw new Error("repeat-v2 exceeds ordered-events-v1 capacity");
  return edges;
}

export function ordinaryEdges(before: any, after: any): RepeatEdge[] {
  const edges: RepeatEdge[] = [];
  for (const [key, action] of REPEAT_KEYS) {
    const pulse = key === "up" ? after.upPulse : key === "boost" ? after.boostPulse : key === "exceed" ? after.exceedPulse : false;
    if (pulse && before[key] && after[key]) edges.push({ action, down: false }, { action, down: true });
    else if (!!before[key] !== !!after[key]) edges.push({ action, down: !!after[key] });
  }
  return edges;
}

/** Previous-action observation uses held keys and the side actually pressed last. */
export function previousFromEdges(before: readonly number[], heldBefore: any, edges: readonly RepeatEdge[], accel: number): number[] {
  const held = { ...heldBefore };
  let last = before[0]! < 0 ? -1 : before[0]! > 0 ? 1 : 0;
  for (const edge of edges) {
    const pair = REPEAT_KEYS.find(([, action]) => action === edge.action);
    if (pair) held[pair[0]] = edge.down;
    if (edge.action === 0) last = edge.down ? -1 : held.right ? 1 : 0;
    if (edge.action === 1) last = edge.down ? 1 : held.left ? -1 : 0;
  }
  const steer = held.left && held.right ? last * 2 : held.left ? -1 : held.right ? 1 : 0;
  return [steer, held.up && accel === 0 ? 0 : held.down ? -1 : accel === 1 ? 1 : 0, +held.drift, +held.boost, +held.exceed];
}

export function findRepeatLabel(raw: readonly RepeatEdge[], ordinary: readonly RepeatEdge[]): number {
  const same = (a: readonly RepeatEdge[], b: readonly RepeatEdge[]) => a.length === b.length &&
    a.every((edge, i) => edge.action === b[i]!.action && edge.down === b[i]!.down);
  for (let repeat = 0; repeat < 5; repeat++) if (same(raw, appendRepeat(ordinary, repeat))) return repeat;
  return -1;
}
