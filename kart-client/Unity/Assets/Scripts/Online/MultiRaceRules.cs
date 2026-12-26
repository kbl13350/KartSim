using System;
using System.Collections.Generic;
using UnityEngine;

namespace KartClient
{
    /// <summary>What racers near each other do to each other's driving, their order, and the colours of their drivers.</summary>
    public static class MultiRaceRules
    {
        // ---- race-driving-scales.ts

        /// <summary>Whoever trails the leader drives a little more easily.</summary>
        public static (float drag, float steering, float? charger) CatchUp(double distance, IReadOnlyList<double> others)
        {
            double leader = distance;
            for (int i = 0; i < others.Count; i++) if (double.IsFinite(others[i]) && others[i] > leader) leader = others[i];
            float gap = (float)(leader - distance);
            if (!double.IsFinite(distance) || distance < 0 || leader == distance) return (1, 1, null);
            float drag = gap < 300 ? 1 - Mathf.Min(0.1f, gap / 400) : 1 - (0.1f + Mathf.Min(0.05f, gap / 16000));
            return (drag, 1 - Mathf.Min(0.05f, gap / 1000), gap >= 701 ? 1.8f : gap >= 401 ? 1.4f : gap >= 201 ? 1.2f : 1);
        }

        public struct Ahead { public string playerId; public Vector3 position, forward; }

        /// <summary>The push out of another kart's wake: 2.5 s in it, then the boost, then 3 s without.</summary>
        public sealed class Slipstream
        {
            readonly Dictionary<string, List<Vector3>> wakes = new();
            readonly List<string> gone = new();
            double? chargingSince, activeSince, restingSince;

            /// <summary>What the kart shows: it gathers speed behind another; it has the push, told one tick later.</summary>
            public bool Gathering { get; private set; }
            public bool Pushed { get; private set; }

            public float Update(double now, Vector3 position, float speedKmh, IReadOnlyList<Ahead> others, in KartParameters own, bool suspended)
            {
                (Gathering, Pushed) = (false, activeSince != null);
                gone.Clear();
                foreach (string id in wakes.Keys)
                {
                    bool here = false;
                    for (int i = 0; i < others.Count; i++) here |= others[i].playerId == id;
                    if (!here) gone.Add(id);
                }
                foreach (string id in gone) wakes.Remove(id);

                bool inside = false;
                for (int i = 0; i < others.Count; i++)
                {
                    var other = others[i];
                    if (!wakes.TryGetValue(other.playerId, out var wake)) wakes[other.playerId] = wake = new List<Vector3>();
                    if (wake.Count == 0 || Vector3.Distance(other.position, wake[^1]) > 6)
                    {
                        wake.Add(other.position);
                        if (wake.Count > 5) wake.RemoveAt(0);
                    }
                    if (inside || wake.Count < 2 || Vector3.Distance(other.position, position) > 50) continue;
                    for (int at = wake.Count - 1; at >= 0; at--)
                    {
                        if (Vector3.Distance(wake[at], position) >= 6) continue;
                        // Beside or before its newest point is not behind it.
                        inside = at < wake.Count - 1 || Vector3.Dot(other.position - position, other.forward) >= 0;
                        break;
                    }
                }
                if (!(own.draftTickMs > 0) || !(own.draftFactor is > 1 and <= 4) || suspended || speedKmh < 100) inside = false;

                if (activeSince is { } since)
                {
                    if (now <= since + own.draftTickMs) { chargingSince = null; return own.draftFactor; }
                    (activeSince, restingSince) = (null, now);
                }
                if (!inside) { chargingSince = null; return 1; }
                if (now < restingSince + 3000) return 1;
                chargingSince ??= now;
                Gathering = true;
                if (now <= chargingSince + 2500) return 1;
                activeSince = now;
                return own.draftFactor;
            }

            public void Reset()
            {
                wakes.Clear();
                chargingSince = activeSince = restingSince = null;
                Gathering = Pushed = false;
            }
        }

        // ---- the order

        /// <summary>
        /// Who is where: by the results once they are there, else the finished by their time and the others by their way.
        /// `ranked` starts as the race's roster and stays so until every racer has told how far they are.
        /// </summary>
        public static void Rank(IReadOnlyList<Racer> roster, List<Racer> ranked, Func<Racer, bool> known, RaceResult[] results)
        {
            if (results != null)
            {
                foreach (var racer in roster) racer.rank = Array.Find(results, result => result.playerId == racer.member.playerId)?.rank ?? roster.Count;  // who never loaded has no result
                ranked.Sort((a, b) => a.rank.CompareTo(b.rank));
                return;
            }
            foreach (var racer in roster) if (!known(racer) && !racer.departed) return;
            // Who left before saying anything is last.
            double Way(Racer racer) => known(racer) ? racer.distance : double.NegativeInfinity;
            int Place(Racer racer) { for (int i = 0; ; i++) if (roster[i] == racer) return i; }
            ranked.Sort((a, b) =>
            {
                if (a.finished != b.finished) return a.finished ? -1 : 1;
                int order = a.finished ? a.finishMs.CompareTo(b.finishMs) : Way(b).CompareTo(Way(a));
                return order != 0 ? order : Place(a).CompareTo(Place(b));
            });
            for (int i = 0; i < ranked.Count; i++) ranked[i].rank = i + 1;
        }

        // ---- individual-rider-colors.ts, and zeta_/cn/teamSystem/team.xml for teams

        static readonly int[] Dyes = { 1, 2, 3, 4, 5, 6, 7, 9 };

        /// <summary>The colour of a driver in a room: the team's (red, blue), or one of the room's own for each seat.</summary>
        public static int RiderDye(RoomSnapshot room, RoomMember member)
        {
            if (RoomGames.Dye(room, member) is { } own) return own;
            if (room.Team) return member.team == 2 ? 6 : 1;
            // Beyond the eight seats of a usual room everybody keeps the dye of the own outfit.
            if (member.slot >= Dyes.Length && member.equipment?.itemIds.TryGetValue(70, out int worn) == true) return worn;
            uint state = 0x811c9dc5;
            unchecked
            {
                foreach (char letter in room.roomId) state = (state ^ letter) * 0x01000193;
                uint Next()
                {
                    state += 0x6d2b79f5;
                    uint value = (state ^ state >> 15) * (state | 1);
                    value ^= value + (value ^ value >> 7) * (value | 61);
                    return value ^ value >> 14;
                }
                var dyes = (int[])Dyes.Clone();
                for (int i = dyes.Length - 1; i > 0; i--)
                {
                    int pick = (int)(Next() / 4294967296.0 * (i + 1));
                    (dyes[i], dyes[pick]) = (dyes[pick], dyes[i]);
                }
                return dyes[member.slot % dyes.Length];
            }
        }
    }
}
