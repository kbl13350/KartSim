using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>What the seats show of the members that the room does not tell: their clubs and the emblems they wear (lobby-room-emblems.ts), asked for by name as they come in.</summary>
    sealed class SeatSigns
    {
        const int AtOnce = 3;
        const float RetrySeconds = 30;
        sealed class Entry { public string name; public RiderCard card; public bool asked; public float next; }

        readonly Dictionary<string, Entry> entries = new();
        readonly Func<string, Awaitable<RiderCard>> ask;
        readonly Action changed;
        int asking;

        public SeatSigns(Func<string, Awaitable<RiderCard>> ask, Action changed) => (this.ask, this.changed) = (ask, changed);

        /// <summary>To be called with the news of the room: those who are gone are forgotten, and whom nothing is known of is asked for.</summary>
        public void Update(RoomMember[] members)
        {
            foreach (string id in entries.Keys.Where(id => !members.Any(member => member.playerId == id && member.name == entries[id].name)).ToArray()) entries.Remove(id);
            foreach (var member in members) entries.TryAdd(member.playerId, new Entry { name = member.name });
            Next();
        }

        void Next()
        {
            foreach (var entry in entries.Values.Where(entry => entry.card == null && !entry.asked && entry.next <= Time.realtimeSinceStartup).Take(AtOnce - asking).ToArray()) Ask(entry);
        }

        async void Ask(Entry entry)
        {
            (entry.asked, asking) = (true, asking + 1);
            RiderCard card = null;
            try { card = await ask(entry.name); }
            catch (ServerException) { entry.next = Time.realtimeSinceStartup + RetrySeconds; }
            catch (Exception error) { Debug.LogException(error); entry.next = float.MaxValue; }
            (entry.asked, asking) = (false, asking - 1);
            if (card != null && entry.card == null && entries.ContainsValue(entry)) { entry.card = card; changed(); }
            Next();
        }

        /// <summary>A card that was just opened is newer than one still on its way.</summary>
        public void Refresh(RoomMember member, RiderCard card)
        {
            if (!entries.TryGetValue(member.playerId, out var entry) || entry.name != member.name) return;
            entry.card = card;
            changed();
        }

        public RiderCard Of(RoomMember member) => entries.TryGetValue(member.playerId, out var entry) && entry.name == member.name ? entry.card : null;
    }

    public partial class OnlinePages
    {
        private protected SeatSigns signs;
        /// <summary>Whose 车手信息 is open over the room or on its way. The room takes no commands meanwhile.</summary>
        private protected RoomMember looked;

        /// <summary>The fifty seats have no place for signs.</summary>
        void KnowRiders()
        {
            if (Room == null || RoomCards.Crowd(Room)) { signs = null; return; }
            (signs ??= new SeatSigns(CardOf, () => { if (showsRoom) Fresh(); })).Update(Room.members);
        }

        async Awaitable<RiderCard> CardOf(string name)
        {
            await SocialBook.Open();
            await MyRoomBook.Open();
            return await server.Rider(name);
        }

        /// <summary>车手信息 of somebody in the room (lobby-rider-card.ts).</summary>
        private protected async void LookAtSeat(RoomMember member)
        {
            if (!Free || dialog) return;
            looked = member;
            Fresh();
            RiderCard card = null;
            ServerException trouble = null;
            try { card = await CardOf(member.name); }
            catch (ServerException refused) { trouble = refused; }
            if (looked != member) return;  // called off meanwhile
            if (trouble != null)
            {
                looked = null;
                if (trouble.EndsLogin) home(); else Fresh();
                Tell(SocialBook.Refusal(trouble));
                return;
            }
            signs?.Refresh(member, card);
            ShowRider(card, member);
        }

        /// <summary>The card stays while the others get ready or change something, and goes with its rider or the room.</summary>
        bool Stays => Room is { phase: "open" } && Room.members.Any(member => member.playerId == looked.playerId && member.name == looked.name);

        void CallOff()
        {
            if (looked == null) return;
            looked = null;
            if (dialog) DropRider();
        }

        private protected virtual void DropRider() => Close();
    }
}
