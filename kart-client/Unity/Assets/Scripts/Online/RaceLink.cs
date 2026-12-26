using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>One race on its game server (race-session.ts of the web client). The lobby keeps it and ends it.</summary>
    sealed class RaceLink : IRaceLink
    {
        const string Expired = "Race connection scope expired";
        /// <summary>A frame that would wait behind this many bytes is left out: the next one is newer.</summary>
        const int MostBacklog = 8192;

        readonly Lobby lobby;
        readonly RoomSocket socket;
        readonly byte tag;
        readonly Dictionary<int, string> players = new();
        readonly Dictionary<string, MotionFrame> received = new();
        readonly Dictionary<string, float> latencies = new();
        bool open;
        /// <summary>The service itself watches the frames: who falls, who holds the flag.</summary>
        bool watched;
        int recipients;
        uint sequence;

        public RaceLink(Lobby lobby, RoomSocket socket, string playerId, RoomSnapshot room)
        {
            (this.lobby, this.socket, PlayerId, RoomId, RaceId) = (lobby, socket, playerId, room.roomId, room.race.raceId);
            tag = byte.Parse(RaceId.Substring(0, 2), NumberStyles.HexNumber, CultureInfo.InvariantCulture);
            Read(room);
        }

        public string RoomId { get; }
        public string RaceId { get; }
        public string PlayerId { get; }
        public int Slot { get; private set; }
        public RoomSnapshot Room { get; private set; }
        public double ServerNow => socket.ServerNow;
        public float RoundTripMs => socket.RoundTripMs;
        public float? LatencyOf(string playerId) => latencies.TryGetValue(playerId, out float ms) ? ms : null;
        public bool Ended { get; private set; }
        public event Action Updated;
        public event Action<string> Over;
        public event Action<MotionFrame> Motion;
        public event Action<JObject> Item;
        public event Action<JObject> TeamGauge;
        /// <summary>Another racer grew, shrank or froze (巨人模式).</summary>
        public event Action<JObject> Giant;
        /// <summary>勇者组队: a kart of each team met.</summary>
        public event Action<JObject> Brave;
        public event Action<ChatLine> Chat;
        /// <summary>Another winner moves on the award stand: who, and RiderMotion.Act's number.</summary>
        public event Action<string, int> Acted;

        void Read(RoomSnapshot room)
        {
            Room = room;
            var race = room.race;
            players.Clear();
            recipients = 0;
            string gameplay = race.gameplay ?? room.gameplay;
            // A frame names nobody beyond the eighth seat; in 50人乱斗 the service sends it on to whom it concerns.
            bool crowd = gameplay == "brawl";
            watched = RoomGames.Arena(gameplay);
            foreach (var member in room.members)
            {
                if (race.roster.All(racer => racer.playerId != member.playerId)) continue;
                int slot = RoomGames.MotionSlot(race, member);
                players[slot] = member.playerId;
                if (member.playerId == PlayerId) Slot = slot;
                else if (race.loadedIds.Contains(member.playerId)) recipients |= crowd ? 0xff : 1 << slot;
            }
            foreach (var racer in race.roster)
            {
                if (!racer.ai) continue;
                players[racer.slot] = racer.playerId;
                recipients = 0xff;
            }
            open = room.phase is "countdown" or "racing" || room.phase == "loading" && race.loadedIds.Contains(PlayerId);
        }

        internal void Take(RoomSnapshot room)
        {
            Read(room);
            Updated?.Invoke();
        }

        internal void End(string reason)
        {
            if (Ended) return;
            Ended = true;
            open = false;
            Over?.Invoke(reason);
        }

        // ---- motion

        /// <summary>
        /// To be called once in every 64 ms. Slot, observed slot, sequence and race are filled in here, and with a recipientMask of 0 also
        /// who gets the frame: everybody.
        /// </summary>
        public void Send(in MotionFrame frame)
        {
            int to = frame.recipientMask == 0 ? recipients : frame.recipientMask & recipients;
            if (!open || to == 0 && !watched || socket.Backlog > MostBacklog) return;
            var sent = frame;
            (sent.slot, sent.observedSlot, sent.recipientMask, sent.sequence) = (Slot, Slot, to, sequence + 1);
            // The codec refuses a reset older than its 2 s, which rounding on two clocks makes of the last frame (2001 ms).
            if ((sent.parts & MotionPart.Reset) != 0) sent.resetStartedAt = unchecked(sent.tick - (uint)Math.Clamp((int)(sent.tick - sent.resetStartedAt), 0, 2000));
            if (MotionCodec.Encode(sent, tag) is not { } data) return;
            sequence++;
            socket.Send(data);
        }

        internal void Hear(byte[] data)
        {
            if (Ended || !MotionCodec.Decode(data, tag, out var frame)) return;
            if (!players.TryGetValue(frame.slot, out string from) || from == PlayerId) return;
            if (received.TryGetValue(from, out var last) && unchecked(frame.sequence - last.sequence) is 0 or >= 0x80000000) return;
            received[from] = frame;
            Motion?.Invoke(frame);
        }

        // ---- messages

        internal void Hear(ChatLine line) => Chat?.Invoke(line);

        internal void Hear(JObject message)
        {
            if ((string)message["raceId"] != RaceId) return;
            switch ((string)message["type"])
            {
                case "item" when message["requestId"] == null:
                    Item?.Invoke(message);
                    break;
                case "giant-state" when message["requestId"] == null:
                    Giant?.Invoke(message);
                    break;
                case "brave-collision" when message["requestId"] == null:
                    Brave?.Invoke(message);
                    break;
                case "team-gauge":
                    TeamGauge?.Invoke(message);
                    break;
                case "award-motion" when (string)message["playerId"] != PlayerId:
                    Acted?.Invoke((string)message["playerId"], (int)message["motion"]);
                    break;
                case "latency":
                    latencies[(string)message["playerId"]] = (float)message["latencyMs"];
                    break;
            }
        }

        async Awaitable<JObject> Ask(string type, JObject fields = null)
        {
            if (Ended) throw new LobbyException(Expired);
            return await socket.Request(new JObject(fields ?? new JObject()) { ["type"] = type, ["roomId"] = RoomId, ["raceId"] = RaceId });
        }

        public async Awaitable Loaded() => await Ask("loaded");
        /// <summary>The race is over for this player with that, whatever the service answers.</summary>
        public async Awaitable LoadFailed()
        {
            var asked = Ask("load-failed");
            lobby.Miss(this);
            await asked;
        }
        public async Awaitable Say(string text) => await Ask("race-chat", new JObject { ["text"] = text });
        public async Awaitable Act(int motion) => await Ask("award-motion", new JObject { ["motion"] = motion });
        public async Awaitable Return()
        {
            try { await Ask("return-room"); }
            catch (LobbyException)
            {
                // The last one's return sends the room home, sometimes before the answer: the connection is let go first, then Over tells.
                await Awaitable.NextFrameAsync();
                if (!Ended) throw;
            }
        }
        public async Awaitable Leave() { if (!Ended) await lobby.Leave(); }

        public async Awaitable Finish(int elapsedMs, int boosterCount, bool? perfectStart = null)
        {
            var fields = new JObject { ["elapsedMs"] = elapsedMs };
            if (boosterCount > 0) fields["boosterCount"] = boosterCount;
            if (perfectStart is { } perfect && Room.Items) fields["perfectStart"] = perfect;
            await Ask("finish", fields);
        }

        public async Awaitable SendGiant(int main, int extra, int status, int sequence) =>
            await Ask("giant-state", new JObject { ["main"] = main, ["extra"] = extra, ["status"] = status, ["sequence"] = sequence });
        public async Awaitable SendBrave(string targetId) => await Ask("brave-collision", new JObject { ["targetId"] = targetId });
        /// <summary>死斗模式: the karts touched; the service judges whose hit it was.</summary>
        public async Awaitable SendContact(string targetId, int sequence, int lifeSeq, int targetLifeSeq) =>
            await Ask("deathmatch-contact", new JObject { ["targetId"] = targetId, ["sequence"] = sequence, ["lifeSeq"] = lifeSeq, ["targetLifeSeq"] = targetLifeSeq });

        double nextCharge;

        /// <summary>At most one every 100 ms goes out; what comes sooner waits.</summary>
        public async Awaitable SendTeamCharge(float charge, int sequence)
        {
            double at = Math.Max(RoomSocket.Now, nextCharge);
            nextCharge = at + 100;
            while (RoomSocket.Now < at) await Awaitable.NextFrameAsync();
            await Ask("team-charge", new JObject { ["charge"] = charge, ["sequence"] = sequence });
        }

        // ---- items: one request at a time, each with the next number

        // Refused before the service looked at the number, which is then still free.
        static readonly HashSet<string> Unconsumed = new()
        {
            "INVALID_SEQUENCE", "ITEM_UNAVAILABLE", "RACE_NOT_FOUND", "NOT_RACE_PARTICIPANT", "INVALID_ROOMID", "INVALID_RACEID",
            "ROOM_NOT_FOUND", "NOT_IN_ROOM", "NOT_ROOM_MEMBER", "RATE_LIMITED", "Not connected", "Connection busy", Expired,
        };
        // After a lost reply the counts may be one apart.
        static readonly int[] Probes = { 1, 2, 0 };
        readonly Queue<AwaitableCompletionSource> waiting = new();
        bool asking;
        int items;

        public async Awaitable<JObject> SendItem(string action, JObject fields = null)
        {
            if (asking)
            {
                var turn = new AwaitableCompletionSource();
                waiting.Enqueue(turn);
                await turn.Awaitable;
            }
            asking = true;
            try
            {
                int before = items;
                foreach (int probe in Probes)
                {
                    int number = before + probe;
                    if (number < 1) continue;
                    try
                    {
                        var reply = await Ask("item", new JObject(fields ?? new JObject()) { ["sequence"] = number, ["action"] = action });
                        items = number;
                        return reply;
                    }
                    catch (LobbyException refused) when (refused.Message == "INVALID_SEQUENCE") { }
                    catch (LobbyException refused)
                    {
                        if (!Unconsumed.Contains(refused.Message)) items = number;
                        throw;
                    }
                }
                throw new LobbyException("INVALID_SEQUENCE");
            }
            finally
            {
                if (waiting.TryDequeue(out var next)) next.SetResult();
                else asking = false;
            }
        }
    }
}
