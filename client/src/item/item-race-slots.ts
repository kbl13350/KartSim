/**
 * The local mirror of the server's item slots (道具槽). The server owns the
 * slots; every accepted reply carries them. A use or a swap shows at once
 * (optimistically) and stays applied on top of the confirmed slots until its
 * reply arrives; a rejection drops it and the last confirmed slots return.
 * Requests are answered in order, so pending operations resolve first in,
 * first out.
 */

export const EMPTY_SLOT = -1;
export const ROCKET5_IDX = 15;
export const ROCKET5_ROUNDS = 5;

interface Hand {
  slots: number[];
  rounds: number[];
}

export type PendingSlotOperation = "use" | "swap";

export class ItemSlotMirror {
  readonly capacity: number;
  private confirmed: Hand;
  readonly pending: Array<{ token: number; operation: PendingSlotOperation }> = [];
  private nextToken = 1;

  constructor(capacity: number) {
    // One slot only in a 驾照考试 step (itemSlotCnt 1).
    this.capacity = capacity >= 3 ? 3 : capacity === 1 ? 1 : 2;
    this.confirmed = this.emptyHand();
  }

  /** Confirmed slots with the pending operations applied; exactly `capacity` entries. */
  get slots(): number[] { return this.projected().slots; }

  projected(): Hand {
    const hand = this.copyHand();
    for (const { operation } of this.pending) applyOperation(hand, operation);
    return hand;
  }

  private emptyHand(): Hand {
    return { slots: Array<number>(this.capacity).fill(EMPTY_SLOT), rounds: Array<number>(this.capacity).fill(0) };
  }

  private copyHand(): Hand {
    return { slots: [...this.confirmed.slots], rounds: [...this.confirmed.rounds] };
  }

  /** Start an optimistic operation; returns the token of its reply. */
  begin(operation: PendingSlotOperation): number {
    const token = this.nextToken++;
    this.pending.push({ token, operation });
    return token;
  }

  /** The server's slots from any accepted reply (cube, use, swap). */
  confirm(slots: readonly number[] | undefined, token?: number, slotRounds?: readonly number[]): void {
    const accepted = token === undefined ? undefined : this.drop(token);
    if (!slots) return;
    // Older nodes omit ammunition. Infer it only for the accepted operation,
    // then replay later pending operations on top of the new base.
    const previous = this.copyHand();
    if (accepted) applyOperation(previous, accepted);
    const normalized = normalizeSlots(slots, this.capacity);
    const rounds = normalized.map((idx, i) => {
      if (idx !== ROCKET5_IDX) return 0;
      if (slotRounds?.[i]) return slotRounds[i];
      return previous.slots[i] === idx ? previous.rounds[i]! : ROCKET5_ROUNDS;
    });
    this.confirmed = { slots: normalized, rounds };
  }

  /** A rejected or failed request: its optimistic change is undone. */
  reject(token: number): void {
    this.drop(token);
  }

  reset(): void {
    this.pending.length = 0;
    this.confirmed = this.emptyHand();
  }

  private drop(token: number): PendingSlotOperation | undefined {
    const index = this.pending.findIndex(entry => entry.token === token);
    return index < 0 ? undefined : this.pending.splice(index, 1)[0]!.operation;
  }
}

/** Pad or cut a slot list to the capacity; anything but an item index is empty. */
export function normalizeSlots(slots: readonly number[], capacity: number): number[] {
  const result: number[] = [];
  for (let index = 0; index < capacity; index++) {
    const value = slots[index];
    result.push(Number.isInteger(value) && value! >= 0 ? value! : EMPTY_SLOT);
  }
  return result;
}

function applyOperation({ slots, rounds }: Hand, operation: PendingSlotOperation): void {
  if (operation === "use") {
    if (rounds[0]! > 1) {
      rounds[0] = rounds[0]! - 1;
      return;
    }
    slots.shift();
    slots.push(EMPTY_SLOT);
    rounds.shift();
    rounds.push(0);
    return;
  }
  if (slots.length < 2 || slots[0] === EMPTY_SLOT || slots[1] === EMPTY_SLOT) return;
  [slots[0], slots[1]] = [slots[1]!, slots[0]!];
  [rounds[0], rounds[1]] = [rounds[1]!, rounds[0]!];
}

export function sameSlots(a: readonly number[], b: readonly number[]): boolean {
  return a.length === b.length && a.every((value, index) => value === b[index]);
}
