using System;
using System.Collections.Generic;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>The others of the line: what the node tells of them, where they drive, the names over the heads and what is said there.</summary>
    sealed partial class City
    {
        const float HeadHeight = 1.9f * CityData.Scale, NamesFrom = 120, BalloonMs = 5000;

        /// <summary>A name over a head, with its place in the picture (parts of its width and height, from the upper left).</summary>
        internal struct Head { public string id, name, words; public bool phone; public Vector2 at; }

        CityFleet fleet;
        readonly MultiRaceRules.Slipstream slipstream = new();
        readonly List<MultiRaceRules.Ahead> fresh = new();
        static readonly List<double> none = new();
        readonly Dictionary<string, (string text, double until)> balloons = new();
        readonly List<Head> heads = new();
        /// <summary>Whether the line's server shows this player as one at a phone.</summary>
        bool phone;

        internal CityFleet Fleet => fleet;

        /// <summary>Everybody who is there when one comes.</summary>
        void Settle()
        {
            fleet = new CityFleet(Instance, Address, playerId, () => clock, physics);
            foreach (var member in snapshot.members) fleet.Add(member);
            phone = Array.Exists(snapshot.members, member => member.id == Me && member.phone);
            link.Moved += (id, frame) => fleet.Receive(id, frame, MultiRace.Now);
            link.Dots += fleet.Radar;
            SettleRest();
        }

        void HeardOf(string type, JObject of)
        {
            if (fleet == null) { early.Add((type, of)); return; }
            int id = (int?)of["id"] ?? 0;
            switch (type)
            {
                case "city-joined":
                    var member = CityRead.Member(of["member"]);
                    fleet.Add(member);
                    Joined(member, of["vehicle"] is JObject its ? CityRead.Vehicle(its) : null);
                    Talk.Hear("系统", $"{member.name} 进入了卡丁城", false);
                    break;
                case "city-left":
                    Left(id, (string)of["playerId"]);
                    fleet.Remove(id);
                    break;
                case "city-state":
                    if (fleet.Of(id) is { } peer) peer.member.state = (string)of["state"];
                    break;
                case "city-respawn":
                    if (CityRead.Pose(of["pose"]) is { } pose) fleet.Respawn(id, pose);
                    break;
                case "city-equipment":
                    var worn = Equipment.Read(of["equipment"]);
                    fleet.Wear(id, worn);
                    Worn(id, worn);
                    break;
                default:
                    HeardMore(type, of);
                    break;
            }
        }

        /// <summary>What was told between the snapshot and the first picture.</summary>
        readonly List<(string type, JObject of)> early = new();

        void TickOthers(double at)
        {
            fleet.Tick(at);
            fresh.Clear();
            foreach (var peer in fleet.All)
                if (peer.Fresh(at)) fresh.Add(new MultiRaceRules.Ahead { playerId = peer.member.playerId, position = peer.Position, forward = peer.Rotation * Vector3.forward });
            var (drag, steering, charger) = MultiRaceRules.CatchUp(physics.Distance, none);
            float draft = slipstream.Update(at, state.position, state.velocity.magnitude * 3.6f, fresh, own.Parameters, false);
            RaceHud.Draft = draft > 1;
            physics.Scales(drag, steering, draft, charger);
            fresh.Add(new MultiRaceRules.Ahead { playerId = playerId, position = state.position, forward = state.forward });
            foreach (var peer in fleet.All)
            {
                int self = fresh.FindIndex(one => one.playerId == peer.member.playerId);
                if (self < 0 || peer.kart == null) { peer.slipstream.Reset(); continue; }
                var there = fresh[self];
                fresh.RemoveAt(self);
                peer.slipstream.Update(at, there.position, peer.Velocity.magnitude * 3.6f, fresh, peer.kart.Parameters, false);
                fresh.Insert(self, there);
            }
        }

        void DrawOthers(float at, float seconds, double now) => fleet.Draw(at, seconds, now);

        /// <summary>All karts of the picture, which its see-through things lie before and behind.</summary>
        IEnumerable<KartView> Karts()
        {
            yield return view;
            foreach (var peer in fleet.All) if (peer.view) yield return peer.view;
            foreach (var other in OtherKarts()) yield return other;
        }

        // ---- over the heads

        void Said(string id, string text) => balloons[id] = (text, MultiRace.Now + BalloonMs);
        internal string Balloon(string id) => balloons.TryGetValue(id, out var said) && said.until > MultiRace.Now ? said.text : null;

        /// <summary>The names of who is near enough and before the camera, the farther ones first.</summary>
        internal IReadOnlyList<Head> Heads()
        {
            heads.Clear();
            var camera = game.Camera;
            Vector3 eye = camera.transform.position, forward = camera.transform.forward;
            void Add(string id, string name, Vector3 feet) => Put(id, name, feet, false);
            void Put(string id, string name, Vector3 feet, bool phone)
            {
                var top = feet + Vector3.up * HeadHeight;
                if (Vector3.Dot(top - eye, forward) <= 0 || (top - eye).sqrMagnitude > NamesFrom * NamesFrom) return;
                var at = camera.WorldToViewportPoint(top);
                heads.Add(new Head { id = id, name = name, words = Balloon(id), phone = phone, at = new Vector2(at.x, 1 - at.y) });
            }
            double now = MultiRace.Now;
            if (OwnFeet() is { } mine) Put(playerId, nickname, mine, phone);
            foreach (var peer in fleet.All)
                if (WalkerOf(peer.member.playerId) is { } walks) Put(peer.member.playerId, peer.member.name, walks, peer.member.phone);
                else if (peer.Visible(now)) Put(peer.member.playerId, peer.member.name, peer.view.transform.position, peer.member.phone);
            OtherHeads(Add);
            heads.Sort((a, b) => a.at.y.CompareTo(b.at.y));
            return heads;
        }

        void Send(double at)
        {
            if (Seated && fuel is not { Towed: true }) link.Send(physics.Frame(at, clock));
        }

        void CloseOthers()
        {
            fleet?.Dispose();
            CloseRest();
        }
    }
}
