#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    public sealed partial class ItemRace
    {
        int devBox = 4000;
        /// <summary>Only a server with KART_ITEM_TEST_GRANTS gives the item one names.</summary>
        internal void DevGrant(int item) => Command(() => Send("cube", new JObject { ["cubeId"] = devBox++, ["capacity"] = slots.Capacity, ["testItemId"] = item }, Granted));
        /// <summary>Uses the item in the first slot on the first opponent, wherever that is: aimed without aiming, dropped or thrown right onto it.</summary>
        internal void DevFire() => Command(() =>
        {
            Racer victim = null;
            foreach (var racer in race.Racers) if (!racer.own && !racer.departed && !Mates(me, racer.member.playerId)) victim ??= racer;
            if (victim == null || catalog.Get(slots.Now[0]) is not { } info) return;
            if (info.behaviour.use is not ("drop" or "throw")) { Fire(info, info.behaviour.use == "aim" ? victim.member.playerId : null); return; }
            int token = slots.Begin(false);
            var fields = new JObject { ["itemId"] = info.idx, ["point"] = ItemEvent.ToWire(victim.position) };
            if (info.idx is ItemIdx.Mine or ItemIdx.WaterMine) fields["axis"] = ItemEvent.ToWire(ItemTuning.RoadAxis(victim.rotation * Vector3.forward, victim.rotation * Vector3.up));
            Send("use", fields, used => { slots.Confirm(used, token); ApplySlots(); Record(used, true); }, error => { slots.Reject(token); Resync(error, true); });
        });
        internal bool DevReady => CanAct && Usable(slots.Now[0]);
        internal string DevAiming => aiming?.phase;
        internal bool DevEnded => disposed;
    }

    /// <summary>
    /// Development builds only, with -dev-race: -dev-use "7@8 10@12.5" is given item 7 eight seconds after GO and uses it as a player would
    /// (an aimed one is held until it has locked on, at most three seconds). "swap@9", "change@9": the two cards' keys. "!7@8": right at the first
    /// opponent, without aiming, dropped or thrown onto it. Every call to scene
    /// and physics, every item message and each change of what the display is told is written to the log.
    /// </summary>
    static class DevItemRace
    {
        static IRaceView view;
        static string At(Vector3? at) => at is { } p ? $"({p.x:0.0} {p.y:0.0} {p.z:0.0})" : "-";
        static void Log(string text) => Debug.LogFormat(LogType.Log, LogOption.NoStacktrace, null, "Dev item race [{0:0.000}] {1}", (view?.RaceMs ?? 0) / 1000, text);

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Begin()
        {
            var arguments = Environment.GetCommandLineArgs();
            int at = Array.IndexOf(arguments, "-dev-use");
            if (at < 0) return;
            var make = Parts.NewItemRace;
            Parts.NewItemRace = (race, physics, scene, display) =>
            {
                view = race;
                race.Link.Item += message => Log("event " + message.ToString(Newtonsoft.Json.Formatting.None));
                var made = make(race, new Physics(physics), new Scene(scene), new Display(display));
                Play((ItemRace)made, arguments[at + 1].Split(' ', StringSplitOptions.RemoveEmptyEntries).Select(one => one.Split('@')).Select(one => (one[0], double.Parse(one[1], CultureInfo.InvariantCulture) * 1000)));
                return made;
            };
        }

        static async void Play(ItemRace race, IEnumerable<(string what, double at)> plan)
        {
            foreach (var (what, at) in plan.OrderBy(one => one.at))
            {
                while (!race.DevEnded && view.RaceMs < at) await Awaitable.NextFrameAsync();
                if (race.DevEnded) return;
                Log("do " + what);
                if (what == "swap") race.Swap();
                else if (what == "change") race.Change();
                else if (what == "use") await Use(race);
                else
                {
                    race.DevGrant(int.Parse(what.TrimStart('!')));
                    await Awaitable.WaitForSecondsAsync(0.5f);
                    // Out of a bubble or a lock first, as the service demands.
                    for (double until = view.RaceMs + 4000; !race.DevEnded && !race.DevReady && view.RaceMs < until;) await Awaitable.NextFrameAsync();
                    // The service counts a lock from the news of the hit, a little later than the client.
                    await Awaitable.WaitForSecondsAsync(0.4f);
                    if (race.DevEnded) return;
                    if (!race.DevReady) Log("cannot use " + what);
                    else if (what[0] == '!') race.DevFire();
                    else await Use(race);
                }
            }
        }

        static async Awaitable Use(ItemRace race)
        {
            race.Use(true);
            for (double until = view.RaceMs + 3000; !race.DevEnded && race.DevAiming is "aiming" or "inrange" && view.RaceMs < until;) await Awaitable.NextFrameAsync();
            if (!race.DevEnded) race.Use(false);
        }

        sealed class Display : IItemDisplay
        {
            readonly IItemDisplay real;
            string before;
            public Display(IItemDisplay real) => this.real = real;
            public void Show(ItemFeed f)
            {
                real?.Show(f);
                string text = $"slots {string.Join(",", f.slots)} rounds {string.Join(",", f.slotRounds ?? new int[0])} icons {string.Join(",", f.slotIcons ?? new int?[0])} cards {f.slotChangers}/{f.itemChangers} usable {f.slotUsable}/{f.itemUsable} lock {f.lockLeftMs != null} bomb {f.timeBombLeftMs != null} "
                    + $"aim {f.aim} warning {f.warning} cloud {f.cloud > 0}/{f.cloudVariant} overlay {f.overlay} card {f.infoCard} talisman {f.talismanDone}/{(f.talisman == null ? "" : string.Join("", f.talisman))} tutorial {f.tutorial} lucci {f.lucci} "
                    + $"notices [{string.Join(" | ", f.notices.Select(one => one.text))}] log [{string.Join(" | ", f.log.Select(one => $"{one.attacker}>{one.item}>{one.victim}{(one.failed ? " failed" : "")}"))}] scan [{string.Join(" ", f.scan.Select(one => string.Join(",", one.slots)))}]";
                if (text != before) Log("shows " + (before = text) + (f.aim == null ? "" : $" at {f.aimAt.x:0},{f.aimAt.y:0}"));
            }
            public void Hide() { Log("display hides"); real?.Hide(); }
        }

        sealed class Physics : IItemPhysics
        {
            readonly IItemPhysics real;
            double told;
            public Physics(IItemPhysics real) => this.real = real;
            public int SlotCapacity => real.SlotCapacity;
            public void SetItemSlots(int[] slots) { Log("physics slots " + string.Join(",", slots)); real.SetItemSlots(slots); }
            public bool Apply(string kind, double durationMs, JObject options = null)
            {
                bool done = real.Apply(kind, durationMs, options);
                Log($"physics apply {kind} {durationMs} {options?.ToString(Newtonsoft.Json.Formatting.None)} -> {done}");
                return done;
            }
            public bool End(string kind, int source = 0) { bool done = real.End(kind, source); Log($"physics end {kind} {source} -> {done}"); return done; }
            public bool Immune => real.Immune;
            public bool CanUseItem => real.CanUseItem;
            public double EscapeShieldLeftMs => real.EscapeShieldLeftMs;
            public double LeftMs(string kind) => real.LeftMs(kind);
            public (double sinceMs, double lengthMs)? Running(string kind) => real.Running(kind);
            public IReadOnlyList<(string kind, string phase, double atMs, string reason)> TakeEvents()
            {
                var events = real.TakeEvents();
                foreach (var one in events) Log($"physics event {one.kind} {one.phase} at {one.atMs:0} {one.reason}, left {real.LeftMs(one.kind):0}, state {real.PhysicsState}");
                return events;
            }
            public IReadOnlyList<(string direction, double atMs)> TakeDirectionPresses() => real.TakeDirectionPresses();
            public bool HasSource(string kind, int source) => real.HasSource(kind, source);
            public bool EscapeHold(double delayMs, int useId) { bool done = real.EscapeHold(delayMs, useId); Log($"physics escape hold {delayMs} of {useId} -> {done}"); return done; }
            public bool StartBooster(string kind = null, double? durationMs = null) { bool done = real.StartBooster(kind, durationMs); Log($"physics booster {kind} {durationMs} -> {done}"); return done; }
            public bool CancelBooster() { Log("physics booster cancelled"); return real.CancelBooster(); }
            public int PhysicsState => real.PhysicsState;
            public bool Suspended => real.Suspended;
            public void PullTarget(Vector3? point)
            {
                if (view.RaceMs - told >= 250) { told = view.RaceMs; Log($"physics pull to {At(point)} from {At(view.Own.position)}, left {real.LeftMs("pull"):0}"); }
                real.PullTarget(point);
            }
            public Vector3? RouteAhead(float metres) => real.RouteAhead(metres);
            public Vector3? RouteAxisAhead(float metres) => real.RouteAxisAhead(metres);
        }

        sealed class Scene : IItemScene
        {
            readonly IItemScene real;
            public Scene(IItemScene real) => this.real = real;
            public void Used(in ItemUse e) { Log($"scene used {e.useId} item {e.item} by {e.user} on {string.Join(",", e.targets)} at {e.startMs:0} eta {e.etaMs} x{e.count} {At(e.point)}{(e.extra ? " extra" : "")}{(e.facing is { } way ? " facing " + At(way) : "")}"); real?.Used(e); }
            public void Placed(in ItemPlacement e) { Log($"scene placed {e.useId} item {e.item} {At(e.point)} at {e.startMs:0}{(e.facing is { } way ? " facing " + At(way) : "")}"); real?.Placed(e); }
            public void Hit(in ItemHit e) { Log($"scene hit {e.useId} item {e.item} shot {e.shot} on {e.victim} by {e.user}: {(e.blocked ? "blocked " + e.by : "hit")} {e.variant} at {e.atMs:0} {At(e.position)}"); real?.Hit(e); }
            public Vector3 Lift(string playerId) => real?.Lift(playerId) ?? Vector3.zero;
            public float Opacity(string playerId) => real?.Opacity(playerId) ?? 1;
            public bool BalloonVisible(string playerId) => real?.BalloonVisible(playerId) ?? true;
            public bool Pulling(string playerId) => real?.Pulling(playerId) ?? false;
            public void Removed(int useId) { Log("scene removed " + useId); real?.Removed(useId); }
            public void KartEffect(string playerId, string kind, double startMs, double durationMs, string target = null, bool visibleToMe = false, int item = 0, int holdUseId = 0)
            {
                Log($"scene effect {kind} on {playerId} at {startMs:0} for {durationMs:0} item {item} {target}{(holdUseId != 0 ? " hold " + holdUseId : "")}");
                real?.KartEffect(playerId, kind, startMs, durationMs, target, visibleToMe, item, holdUseId);
            }
            public void EndKartEffect(string playerId, string kind, bool tail = true, int holdUseId = 0, double? atMs = null)
            {
                Log($"scene effect {kind} on {playerId} ends{(holdUseId != 0 ? $" hold {holdUseId} at {atMs:0}" : "")}");
                real?.EndKartEffect(playerId, kind, tail, holdUseId, atMs);
            }
            public void Sound(int item, string stem, Vector3? position = null, string key = null, bool loop = false) { Log($"scene sound {item} {stem} {At(position)} {key} {loop}"); real?.Sound(item, stem, position, key, loop); }
            public void StopSound(string key) { Log("scene stops sound " + key); real?.StopSound(key); }
            public void StartItemFlash(double atMs) { Log("scene flash"); real?.StartItemFlash(atMs); }
            public void TakeBoxes(Vector3 from, Vector3 to, double raceMs, List<int> taken)
            {
                real?.TakeBoxes(from, to, raceMs, taken);
                foreach (int box in taken) Log("scene box " + box);
            }
            public IReadOnlyList<ItemHazard> Hazards => real?.Hazards ?? Array.Empty<ItemHazard>();
            public Vector3? HazardPosition(int id) => real?.HazardPosition(id);
            public void Show(IRaceView race, double raceMs) => real?.Show(race, raceMs);
            public void Dispose() => real?.Dispose();
        }
    }
}
#endif
