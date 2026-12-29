using System;
using System.Collections.Generic;
using Cell = KartBase.Cell;
using Native = KartBase.Native;
using System.Linq;
using System.Runtime.InteropServices;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in by the plugin
    /// <summary>KcEntered of native/kart_client.h: a section with a surface that the kart came onto in this tick; `resetting`: while it was put back.</summary>
    [StructLayout(LayoutKind.Sequential)]
    struct EnteredSection { public int section, lap, resetting; }
#pragma warning restore 0649

    /// <summary>
    /// What a lesson of 驾照考试, a step of 故事模式 or a 挑战赛 adds to a race of one's own (story/story-race.ts of the web client): who
    /// drives, items, drivers of its own, and rules that may end it before the line. It drives the ticks itself, in the web's order.
    /// </summary>
    abstract class SoloMission
    {
        [StructLayout(LayoutKind.Sequential)]
        struct Options { public int items, slotCapacity; public float itemBoosterFactor; public int itemBoosterBonusMs, laps, failsOffCourse; }

        static int kc_struct_size(int index) => unchecked((int)Native.Call("kc_struct_size", index));
        static unsafe void kc_mission(IntPtr race, in Options mission)
        {
            fixed (Options* pMission = &mission)
                Native.Call("kc_mission", race, Cell.In(pMission, sizeof(Options)));
        }
        static void kc_no_mission(IntPtr race, IntPtr none) => Native.Call("kc_mission", race, none);
        static void kc_mission_run(IntPtr race) => Native.Call("kc_mission_run", race);
        static void kc_mission_end(IntPtr race) => Native.Call("kc_mission_end", race);
        static int kc_mission_finish(IntPtr race, int failed) => unchecked((int)Native.Call("kc_mission_finish", race, failed));
        static int kc_mission_result(IntPtr race) => unchecked((int)Native.Call("kc_mission_result", race));
        static int kc_mission_reset(IntPtr race) => unchecked((int)Native.Call("kc_mission_reset", race));
        static unsafe int kc_mission_entered(IntPtr race, EnteredSection[] entered, int capacity)
        {
            fixed (EnteredSection* pEntered = entered)
                return unchecked((int)Native.Call("kc_mission_entered", race, Cell.Out(pEntered, checked(entered.Length * sizeof(EnteredSection))), capacity));
        }
        static void kc_mission_checkpoint(IntPtr race, int entered) => Native.Call("kc_mission_checkpoint", race, entered);
        static string kc_section_surface(IntPtr race, int section) => Native.Text("kc_section_surface", race, section, count: 2);
        static int kc_first_section(IntPtr race) => unchecked((int)Native.Call("kc_first_section", race));

        /// <summary>Who drives what in it; null: as the player is dressed.</summary>
        public Outfit? outfit;
        /// <summary>0: as many as the track has.</summary>
        public int laps;
        /// <summary>What the mission timer counts down, 0 for none.</summary>
        public int limitMs;
        /// <summary>Its courses have no rails: whoever leaves them has failed.</summary>
        public bool failsOffCourse;
        public bool hideMap, hideTime, noWrongWay;
        /// <summary>For races with items: who can be hit, and what gives them.</summary>
        public LocalItems items;

        protected KartPhysics physics { get; private set; }
        /// <summary>The time of the tick that runs, or ran last.</summary>
        public double RaceMs { get; private set; }
        protected MissionDisplay display { get; private set; }
        protected bool Suspended => physics.Track is var track && (track.resetPhase != 0 || track.Warping);
        TrackView track;
        KartKeys held;
        bool change;
        readonly EnteredSection[] entered = new EnteredSection[16];

        /// <summary>The page it belongs to.</summary>
        public abstract string Title { get; }

        /// <summary>What it races against, and everything else that has to be fetched for it.</summary>
        public virtual async Awaitable<SoloGhost[]> Load(TrackEntry entry, TrackView track, string server)
        {
            this.track = track;
            if (items != null)
            {
                await items.Load(entry.id, server);
                items.BoosterBonusMs = ItemPassives.BoosterBonusMs(new RoomEquipment { itemIds = outfit?.worn?.ToDictionary(one => one.Key, one => one.Value) });
            }
            return Array.Empty<SoloGhost>();
        }

        // ---- the race

        /// <summary>Right before a reset of the physics; without a mission it is an ordinary race again.</summary>
        internal static void Take(KartPhysics physics, SoloMission next, RaceHud hud, Camera camera)
        {
            if (kc_struct_size(16) != Marshal.SizeOf<Options>() || kc_struct_size(17) != Marshal.SizeOf<EnteredSection>()) throw new InvalidOperationException("The kartclient library does not match SoloMission.cs; run native/build.sh again.");
            if (next == null) { kc_no_mission(physics.Handle, IntPtr.Zero); return; }
            next.physics = physics;
            DevCurrent = next;
            var options = new Options { laps = next.laps, failsOffCourse = next.failsOffCourse ? 1 : 0 };
            if (next.items is { } items) (options.items, options.slotCapacity, options.itemBoosterFactor, options.itemBoosterBonusMs) = (1, items.Capacity, items.BoosterFactor, items.BoosterBonusMs);
            kc_mission(physics.Handle, options);
            next.display ??= new MissionDisplay(hud);
            next.display.Clear();
            next.Prepare();
            next.camera = camera;
        }

        Camera camera;
        internal static SoloMission DevCurrent { get; private set; }
        protected void DevAt(KartPhysics on, double raceMs) => (physics, RaceMs) = (on, raceMs);
        internal string DevScene => display?.Playing;

        /// <summary>After the reset: from the start once more.</summary>
        internal void Start(KartView kart)
        {
            (RaceMs, held, change) = (0, KartKeys.None, false);
            items?.Begin(physics, track, camera, kart.transform);
            Began(camera);
        }

        /// <summary>At GO, when the physics began anew with the keys of the countdown: what belongs to the race that was replaced.</summary>
        internal virtual void Gone() { }

        /// <summary>For drivers in the physics, before its reset.</summary>
        protected virtual void Prepare() { }
        protected virtual void Began(Camera camera) { }

        /// <summary>The key Z, seen by the frame that comes before the next tick.</summary>
        public void Change() => change = true;

        void ItemKeys(KartKeys keys)
        {
            if ((keys & KartKeys.Boost) != (held & KartKeys.Boost)) items.Race.Use((keys & KartKeys.Boost) != 0);
            if ((keys & ~held & KartKeys.Swap) != 0) items.Race.Swap();
            held = keys;
        }

        public void Step(KartKeys keys, List<KartKeys> changes = null)
        {
            RaceMs += physics.TickSeconds * 1000;
            var state = physics.State;
            if (items != null)
            {
                items.At(RaceMs, state, Suspended);
                if (state.done == 0)
                {
                    if (changes != null) foreach (var sample in changes) ItemKeys(sample);
                    ItemKeys(keys);
                    if (change) items.Race.Change();
                }
                change = false;
            }
            held = keys;
            physics.BeginMission(keys, changes);
            if (state.done == 0) BeforeRun(state);
            items?.Update(state.done == 0);
            kc_mission_run(physics.Handle);
            state = physics.State;
            if (state.done == 0)
                for (int i = 0, count = kc_mission_entered(physics.Handle, entered, entered.Length); i < count && i < entered.Length; i++) Entered(i, entered[i], Surface(entered[i].section));
            if (state.done == 0) AfterRun(state);
            kc_mission_end(physics.Handle);
            state = physics.State;
            if (state.done == 0) Rules(state, keys);
            items?.Deliver();
        }

        /// <summary>Ends it here, unless it has ended.</summary>
        protected void End(bool failed) => kc_mission_finish(physics.Handle, failed ? 1 : 0);
        protected void Reset() => kc_mission_reset(physics.Handle);
        /// <summary>Resets lead from now on to where this one of the sections was entered, or to the first section (-1).</summary>
        protected void Checkpoint(int which) => kc_mission_checkpoint(physics.Handle, which);
        /// <summary>null: there is no such section.</summary>
        protected string Surface(int section) => kc_section_surface(physics.Handle, section);
        protected int FirstSection => kc_first_section(physics.Handle);

        /// <summary>After the keys and before the kart moves.</summary>
        protected virtual void BeforeRun(in KartState state) { }
        /// <summary>The kart came onto a section that has a name.</summary>
        protected virtual void Entered(int which, in EnteredSection section, string surface) { }
        /// <summary>After the kart has moved, before the finish on this same tick counts.</summary>
        protected virtual void AfterRun(in KartState state) { }
        /// <summary>After its laps are counted.</summary>
        protected virtual void Rules(in KartState state, KartKeys keys)
        {
            if (TimeLimit > 0 && RaceMs >= TimeLimit) End(true);
        }
        /// <summary>What the mission timer counts down now, with what was won on the way.</summary>
        protected virtual double TimeLimit => limitMs;

        /// <summary>null when it ended at the line, else whether it was cleared before.</summary>
        public bool? Forced => kc_mission_result(physics.Handle) switch { 1 => true, 2 => false, _ => null };
        /// <summary>At the line: whether the time is good enough and everything else was done.</summary>
        public virtual bool Met(int elapsedMs) => true;

        // ---- the picture

        /// <summary>Each frame of the race. `raceMs` goes on after its end; `running`: before that.</summary>
        internal virtual void Show(double raceMs, in KartState shown, bool running)
        {
            items?.Present(raceMs, shown);
            display.Time(TimeLimit > 0 && running && !physics.Track.Warping ? Math.Max(0, TimeLimit - Math.Max(0, raceMs)) : null);
            display.Show(raceMs);
        }

        /// <summary>For the camera: it goes along with a kart that an item throws, but looks at it as if it did not spin or flip.</summary>
        internal KartState Steady(KartState shown) => items == null ? shown : items.Steady(shown);

        internal virtual void Close()
        {
            items?.Dispose();
            display?.Remove();
            display = null;
        }
    }
}
