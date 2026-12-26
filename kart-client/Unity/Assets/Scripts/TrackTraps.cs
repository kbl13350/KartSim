using System;
using System.Collections.Generic;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// Races without items on a track whose carriers hold water mines or springs (item/hazard-traps.ts): what they hold, the
    /// bubble around who touches a mine, the shield after it and the kick of a spring, all shown by the scene of the item races.
    /// What happens to the own kart the physics tells. Of the others nothing is sent: one that stops dead right after touching
    /// a mine is taken to sit in a bubble, until it drives off or the time is over.
    /// </summary>
    sealed class TrackTraps : IRaceView, IDisposable
    {
        // REMOTE_TRAP_TUNING, and ITEM_EFFECT_TUNING.escapeMinimumMs.
        const float StillM = 0.3f, ApproachSpeed = 5, EscapedM = 1;
        const double StillMs = 250, ApproachMs = 150, TouchMs = 800, SoonestEscapeMs = 500;

        sealed class Watched
        {
            public readonly List<(double at, Vector3 point)> trail = new();
            /// <summary>When this racer last touched a mine, in the order of the first touches.</summary>
            public readonly List<(int hazard, double at)> touched = new();
            public readonly HashSet<int> inside = new();
            public (double from, double until, Vector3 point)? trap;
            public double shieldUntil;
        }

        static readonly RoomMember alone = new() { playerId = "own", name = "" };

        readonly IRaceView race;
        readonly ItemScene scene;
        readonly PackHazard[] acting;
        readonly double trapMs, shieldMs;
        readonly List<Racer> racers = new();
        readonly Dictionary<string, Watched> others = new();
        RaceItems items;
        bool shielded;

        // ---- the race as the scene sees it: everybody where they are drawn in this frame, not where the last tick had them

        public IRaceLink Link => race?.Link;
        public RaceSnapshot Race => race?.Race;
        public bool Team => race is { Team: true };
        public bool Items => false;
        public Racer Own { get; } = new() { own = true };
        public IReadOnlyList<Racer> Racers => racers;
        public Racer Of(string playerId) => racers.Find(racer => racer.member.playerId == playerId);
        public double RaceMs { get; private set; }
        public float TeamGauge => 0;
        public Camera Camera { get; }

        TrackTraps(TrackView track, IRaceView race, Camera camera, ItemFiles files)
        {
            (this.race, Camera) = (race, camera);
            Own.member = race?.Own.member ?? alone;
            racers.Add(Own);
            acting = Array.FindAll(files.track.Document.hazards, hazard => hazard.item is ItemIdx.WaterMine or ItemIdx.ForceZone);
            var mine = ItemCatalog.Current.Get(ItemIdx.WaterMine).behaviour;
            (trapMs, shieldMs) = (mine.effectMs, mine.escapeShieldMs ?? 0);
            scene = new ItemScene(this, track, files);
        }

        /// <summary>`race` is null for a race of one's own. Null when the server has nothing about the track's items.</summary>
        public static async Awaitable<TrackTraps> Load(string id, TrackView track, IRaceView race, Camera camera, string server, Action<float> progress)
        {
            var files = await ItemFiles.Fetch(id, server, progress, true);
            return track && files.track != null ? new TrackTraps(track, race, camera, files) : null;
        }

        public void Reset()
        {
            (items, shielded) = (default, false);
            others.Clear();
            scene.Reset();
        }

        /// <summary>After a tick that ended at `at` of the race.</summary>
        public void Hear(in TrackState before, in TrackState state, in RaceItems now, double at)
        {
            string own = Own.member.playerId;
            items = now;
            if (state.traps != before.traps && state.lastTrap >= 0 && state.lastTrap < acting.Length)
            {
                var hazard = acting[state.lastTrap];
                bool spring = hazard.item == ItemIdx.ForceZone;
                scene.Hit(new ItemHit { item = hazard.item, shot = -1, victim = own, atMs = at, position = scene.HazardPosition(hazard.id) });
                scene.KartEffect(own, spring ? "knockback" : "trap", at, spring ? state.knockbackLeftMs : state.trapLeftMs, item: spring ? ItemIdx.ForceZone : 0);
            }
            else
            {
                if (before.trapLeftMs > 0 && state.trapLeftMs == 0) scene.EndKartEffect(own, "trap");
                if (before.knockbackLeftMs > 0 && state.knockbackLeftMs == 0) scene.EndKartEffect(own, "knockback");
            }
            if (shielded == now.escapeShieldLeftMs > 0) return;
            shielded = !shielded;
            if (shielded) scene.KartEffect(own, "escapeShield", at, now.escapeShieldLeftMs); else scene.EndKartEffect(own, "escapeShield");
        }

        /// <summary>For the camera: it goes along with a kart that is lifted, but does not turn with one that is thrown about.</summary>
        public void Steady(ref KartState shown, double raceMs)
        {
            RaceMs = raceMs;
            shown.position += scene.Lift(Own.member.playerId);
            if (items.hasCameraBasis == 0) return;
            var turn = items.CameraRotation;
            (shown.right, shown.up, shown.forward) = (turn * Vector3.right, turn * Vector3.up, turn * Vector3.forward);
        }

        /// <summary>Each frame, after the karts are drawn and the track has moved. `kart`: the own one's view.</summary>
        public void Show(Transform kart, double raceMs)
        {
            RaceMs = raceMs;
            Own.view = kart;
            if (race != null)
            {
                racers.Clear();
                foreach (var racer in race.Racers) racers.Add(racer.own ? Own : Drawn(racer));
            }
            foreach (var racer in racers) if (racer.view) (racer.position, racer.rotation) = (racer.view.position, racer.view.rotation);
            foreach (var racer in racers) if (!racer.own && !racer.departed && racer.shown) Watch(racer);
            scene.Show(this, raceMs);
        }

        readonly Dictionary<string, Racer> drawn = new();

        Racer Drawn(Racer racer)
        {
            if (!drawn.TryGetValue(racer.member.playerId, out var copy)) drawn[racer.member.playerId] = copy = new Racer { member = racer.member };
            (copy.view, copy.shown, copy.departed, copy.finished) = (racer.view, racer.shown, racer.departed, racer.finished);
            return copy;
        }

        /// <summary>HazardTraps.watchRemotes.</summary>
        void Watch(Racer racer)
        {
            string id = racer.member.playerId;
            var at = racer.position;
            double now = RaceMs;
            if (!others.TryGetValue(id, out var state)) others[id] = state = new Watched();
            var trail = state.trail;
            trail.Add((now, at));
            while (trail.Count > 2 && now - trail[1].at >= StillMs + ApproachMs) trail.RemoveAt(0);
            foreach (var hazard in acting)
            {
                if (hazard.item != ItemIdx.WaterMine) continue;  // who jumps is seen to jump
                if (scene.HazardPosition(hazard.id) is { } place && Vector3.Distance(at, place) <= hazard.radius)
                {
                    if (!state.inside.Add(hazard.id)) continue;
                    int known = state.touched.FindIndex(one => one.hazard == hazard.id);
                    if (known < 0) state.touched.Add((hazard.id, now)); else state.touched[known] = (hazard.id, now);
                }
                else state.inside.Remove(hazard.id);
            }
            if (state.trap is { } trap)
            {
                if (now >= trap.until)
                {
                    (state.trap, state.shieldUntil) = (null, trap.until + shieldMs);
                    scene.KartEffect(id, "escapeShield", trap.until, shieldMs);
                }
                else if (now - trap.from >= SoonestEscapeMs && Vector3.Distance(at, trap.point) > EscapedM)
                {
                    (state.trap, state.shieldUntil) = (null, now + shieldMs);
                    scene.EndKartEffect(id, "trap");
                    scene.KartEffect(id, "escapeShield", now, shieldMs);
                }
                return;
            }
            if (now < state.shieldUntil) return;
            // Still for StillMs, and fast in the ApproachMs before that.
            int still = trail.FindLastIndex(point => now - point.at >= StillMs);
            if (still < 0 || Vector3.Distance(at, trail[still].point) >= StillM) return;
            double approach = trail[still].at - trail[0].at;
            if (approach < ApproachMs / 2 || Vector3.Distance(trail[still].point, trail[0].point) / (approach / 1000) < ApproachSpeed) return;
            state.touched.RemoveAll(one => now - one.at > TouchMs);
            if (state.touched.Count == 0) return;
            int touched = state.touched[^1].hazard, item = ItemIdx.WaterMine;
            state.touched.Clear();
            double from = trail[still].at;
            state.trap = (from, from + trapMs, at);
            scene.Hit(new ItemHit { item = item, shot = -1, victim = id, atMs = from, position = scene.HazardPosition(touched) });
            scene.KartEffect(id, "trap", from, trapMs, item: item);
        }

        public void Dispose() => scene.Dispose();
    }
}
