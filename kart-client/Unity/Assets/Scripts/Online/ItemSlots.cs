using System;
using System.Collections.Generic;

namespace KartClient
{
    /// <summary>
    /// This player's copy of the slots the service keeps (item-race-slots.ts). A use or a swap shows at once, on top of what the service
    /// said last, until its answer comes; a refusal takes it back.
    /// </summary>
    sealed class ItemSlots
    {
        public const int Empty = -1, Rocket5Rounds = 5;
        readonly List<(int token, bool swap)> pending = new();
        readonly int[] confirmed, rounds;       // rounds: missiles left where the launcher of five is, 0 elsewhere
        int tokens;

        public ItemSlots(int capacity)
        {
            confirmed = new int[capacity >= 3 ? 3 : capacity == 1 ? 1 : 2];
            rounds = new int[confirmed.Length];
            Array.Fill(confirmed, Empty);
        }

        public int Capacity => confirmed.Length;
        public bool Busy => pending.Count > 0;

        public int[] Now => Shown.slots;

        public (int[] slots, int[] rounds) Shown
        {
            get
            {
                var shown = ((int[])confirmed.Clone(), (int[])rounds.Clone());
                foreach (var (_, swap) in pending) Do(swap, shown.Item1, shown.Item2);
                return shown;
            }
        }

        static void Do(bool swap, int[] slots, int[] rounds)
        {
            if (swap)
            {
                if (slots.Length > 1 && slots[0] != Empty && slots[1] != Empty) (slots[0], slots[1], rounds[0], rounds[1]) = (slots[1], slots[0], rounds[1], rounds[0]);
            }
            else if (rounds[0] > 1) rounds[0]--;
            else
            {
                Array.Copy(slots, 1, slots, 0, slots.Length - 1);
                Array.Copy(rounds, 1, rounds, 0, rounds.Length - 1);
                (slots[^1], rounds[^1]) = (Empty, 0);
            }
        }

        public int Begin(bool swap) { pending.Add((++tokens, swap)); return tokens; }

        /// <summary>The slots of an answer. Where it does not say how many missiles are left, they follow from what it answers.</summary>
        public void Confirm(ItemEvent from, int token = 0)
        {
            int answered = pending.FindIndex(one => one.token == token);
            if (answered >= 0 && from.slots != null) Do(pending[answered].swap, confirmed, rounds);
            Reject(token);
            if (from.slots == null) return;
            for (int i = 0; i < confirmed.Length; i++)
            {
                int item = i < from.slots.Length && from.slots[i] >= 0 ? from.slots[i] : Empty;
                rounds[i] = item != ItemIdx.Rocket5 ? 0 : i < from.slotRounds?.Length && from.slotRounds[i] > 0 ? from.slotRounds[i] : confirmed[i] == item ? rounds[i] : Rocket5Rounds;
                confirmed[i] = item;
            }
        }

        public void Reject(int token) => pending.RemoveAll(one => one.token == token);
    }

    /// <summary>
    /// The cards that swap the two slots (Alt) or change the first item (Z), item-race-changers.ts: the service's last count less
    /// what is on its way. -1 is a voucher: as often as one likes.
    /// </summary>
    sealed class ItemChangers
    {
        public struct Count { public int slot, item; public bool armed; }

        Count? held;
        int swaps;
        public bool Changing { get; private set; }

        public void Confirm(Count? count) => held = count ?? held;
        public int SlotCards => Left(held?.slot ?? 0, swaps);
        public int ItemCards => Left(held?.item ?? 0, Changing ? 1 : 0);
        public bool HoldsAny => held is { } count && (count.slot != 0 || count.item != 0);
        static int Left(int count, int spent) => count == -1 ? -1 : Math.Max(0, count - spent);

        /// <summary>Also under a slot lock.</summary>
        public bool CanSwap(int[] slots) => SlotCards != 0 && slots.Length > 1 && slots[0] != ItemSlots.Empty && slots[1] != ItemSlots.Empty;
        /// <summary>Once for each new item, not under a slot lock.</summary>
        public bool CanChange(int[] slots, bool locked) => ItemCards != 0 && held is { armed: true } && !Changing && !locked && slots[0] != ItemSlots.Empty;

        public void BeginSwap() => swaps++;
        public void EndSwap(Count? count = null) { swaps = Math.Max(0, swaps - 1); Confirm(count); }
        public void BeginChange() => Changing = true;
        public void EndChange(Count? count = null) { Changing = false; Confirm(count); }
    }
}
