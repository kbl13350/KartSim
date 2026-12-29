using System;
using Cell = KartBase.Cell;
using Native = KartBase.Native;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in by the plugin
    /// <summary>KcRaceOptions of native/kart_client.h.</summary>
    [StructLayout(LayoutKind.Sequential)]
    public struct RaceOptions
    {
        public int slot, items, team, speed, adjustFramerate;
        public float itemBoosterFactor;
        public int itemBoosterBonusMs, autoDualBoost;
        public RaceMode mode;
    }

    /// <summary>KcKartParameters: what a race needs of any racer's kart.</summary>
    [StructLayout(LayoutKind.Sequential)]
    public struct KartParameters { public float mass, halfWidth, halfLength, draftTickMs, draftFactor; }

    /// <summary>KcPeer: another racer's kart to collide with, in the wire's frame.</summary>
    [StructLayout(LayoutKind.Sequential)]
    public struct RacePeer
    {
        public int slot;
        public Vector3 position;
        public Rows rotation;
        public Vector3 velocity, angularVelocity;
        public float mass, halfWidth, halfLength, scaleX, scaleY, collisionScale;
    }

    [Flags]
    public enum RaceEvent
    {
        None = 0, Prepare = 1, Three = 2, Two = 4, One = 8, Go = 16, Lap = 32, FinalLap = 64, Finish = 128, ForcedFinish = 256,
        FinishSignal = 512, RaceOver = 1024, Results = 2048, Reset = 4096, GaugeFull = 8192, TeamGaugeFull = 16384, SlotsSwapped = 32768, ResetRefused = 65536,
    }

    /// <summary>KcRaceState.</summary>
    [StructLayout(LayoutKind.Sequential)]
    public struct RaceState
    {
        /// <summary>0 no start time yet, 1 countdown, 2 racing, 3 coasting after the finish or the race's end, 5 results.</summary>
        public int phase;
        public int countdownStep;
        public RaceEvent events;
        public int raceMs, finished, finishMs, lap, laps;
        public float distance;
        public int resetPhase, resetVisible, suspended, startBoosted, boosterCount, bestLapMs, lapStartMs;
        public float teamGauge;
        public int teamSlotsLeftMs, teamGaugeFullAgeMs, resetAgeMs, kartHits;
        public float kartHitStrength;
    }

    /// <summary>KcNetwork: what the physics gives to a motion frame, as on the wire.</summary>
    [StructLayout(LayoutKind.Sequential)]
    struct RaceNetwork
    {
        public Vector3 position;
        public Vector4 rotation;  // w x y z
        public Vector3 velocity, angularVelocity, force, torque;
        public float forwardSpeed, rawSteer, tireTransient, collisionStrength;
        public int boosterState, visualScaleMode, landingSequence, collisionSequence;
        public int frontLamp, rearLamp, motorcycle, instantAcceleration;
        public int lap, finished;
        public uint finishElapsedMs;
        public int resetting;
        public uint resetStartedAt;
        public int collisionActive;
        public float collisionScaleX, collisionScaleY;
        public int physicsState, dualMode, dualBoosterState, dualTeam, chargerActive;
        public float displaySpeedKmh, dualReadyRemainingMs;
        public int motionMode;
        public Vector3 visualScale;
    }

    /// <summary>KcItemState.</summary>
    [StructLayout(LayoutKind.Sequential)]
    public struct RaceItems
    {
        public int slot0, slot1, slot2, slotCapacity, immune, canUseItem, escapeShieldLeftMs, escapeBoostLeftMs;
        public int left0, left1, left2, left3, left4, left5, left6, left7, left8, left9;
        public int steeringInverted, forwardBackSwapped, held, physicsState, hasCameraBasis;
        public Vector3 cameraRight, cameraForward, cameraUp;

        public int LeftMs(int kind) => kind switch
        {
            0 => left0, 1 => left1, 2 => left2, 3 => left3, 4 => left4, 5 => left5, 6 => left6, 7 => left7, 8 => left8, 9 => left9, _ => 0,
        };
        /// <summary>While the kart spins or flips the camera keeps this direction.</summary>
        public Quaternion CameraRotation => Quaternion.LookRotation(new Vector3(-cameraForward.x, cameraForward.y, cameraForward.z), new Vector3(-cameraUp.x, cameraUp.y, cameraUp.z));
    }
#pragma warning restore 0649

    /// <summary>
    /// This player's part of a race with others, driven by the C++ physics: countdown, start, contacts, resets, team gauge and items.
    /// It moves in whole ticks on the clock it is given. The order of the calls in a tick is that of native/kart_client.h.
    /// </summary>
    public sealed partial class RacePhysics : IItemPhysics, IDisposable
    {
        [StructLayout(LayoutKind.Sequential)]
        struct ItemOptions
        {
            public int elapsedMs, source, mode, quick, afterBoost, escapeImmunityMs, escapeMinimumMs, direction, airMs;
            public float turns, height, speed, acceleration, maximumSpeed;
        }
        [StructLayout(LayoutKind.Sequential)] struct ItemEvent { public int kind, phase, atMs, reason; }
        [StructLayout(LayoutKind.Sequential)] struct ItemPress { public int direction, atMs; }

        static int kc_struct_size(int index) => unchecked((int)Native.Call("kc_struct_size", index));
        static unsafe int kc_kart_parameters(byte[] bytes, int size, out KartParameters parameters)
        {
            parameters = default;
            fixed (byte* pBytes = bytes)
            fixed (KartParameters* pParameters = &parameters)
                return unchecked((int)Native.Call("kc_kart_parameters", Cell.In(pBytes, checked(bytes.Length * sizeof(byte))), size, Cell.Out(pParameters, sizeof(KartParameters))));
        }
        static unsafe int kc_race_begin(IntPtr race, in RaceOptions options)
        {
            fixed (RaceOptions* pOptions = &options)
                return unchecked((int)Native.Call("kc_race_begin", race, Cell.In(pOptions, sizeof(RaceOptions))));
        }
        static unsafe int kc_race_start_pose(IntPtr race, int slot, out Vector3 position, out Vector3 right, out Vector3 up, out Vector3 forward)
        {
            position = default; right = default; up = default; forward = default;
            fixed (Vector3* pPosition = &position)
            fixed (Vector3* pRight = &right)
            fixed (Vector3* pUp = &up)
            fixed (Vector3* pForward = &forward)
                return unchecked((int)Native.Call("kc_race_start_pose", race, slot, Cell.Out(pPosition, sizeof(Vector3)), Cell.Out(pRight, sizeof(Vector3)), Cell.Out(pUp, sizeof(Vector3)), Cell.Out(pForward, sizeof(Vector3))));
        }
        static unsafe int kc_ray(IntPtr race, in Vector3 origin, in Vector3 movement, int includeWalls, out Vector3 point, out Vector3 normal)
        {
            point = default; normal = default;
            fixed (Vector3* pOrigin = &origin)
            fixed (Vector3* pMovement = &movement)
            fixed (Vector3* pPoint = &point)
            fixed (Vector3* pNormal = &normal)
                return unchecked((int)Native.Call("kc_ray", race, Cell.In(pOrigin, sizeof(Vector3)), Cell.In(pMovement, sizeof(Vector3)), includeWalls, Cell.Out(pPoint, sizeof(Vector3)), Cell.Out(pNormal, sizeof(Vector3))));
        }
        static unsafe int kc_route_ahead(IntPtr race, float metres, out Vector3 point, out Vector3 direction, out Vector3 up)
        {
            point = default; direction = default; up = default;
            fixed (Vector3* pPoint = &point)
            fixed (Vector3* pDirection = &direction)
            fixed (Vector3* pUp = &up)
                return unchecked((int)Native.Call("kc_route_ahead", race, metres, Cell.Out(pPoint, sizeof(Vector3)), Cell.Out(pDirection, sizeof(Vector3)), Cell.Out(pUp, sizeof(Vector3))));
        }
        static int kc_race_schedule(IntPtr race, double startAtMs) => unchecked((int)Native.Call("kc_race_schedule", race, startAtMs));
        static void kc_race_end(IntPtr race, double finishDeadlineMs, double raceOverAtMs, int resultsReady) => Native.Call("kc_race_end", race, finishDeadlineMs, raceOverAtMs, resultsReady);
        static void kc_race_keys(IntPtr race, double nowMs, uint keys) => Native.Call("kc_race_keys", race, nowMs, keys);
        static void kc_race_cancel_keys(IntPtr race) => Native.Call("kc_race_cancel_keys", race);
        static unsafe void kc_race_peers(IntPtr race, RacePeer[] peers, int count)
        {
            if ((uint)count > (uint)peers.Length) throw new ArgumentOutOfRangeException(nameof(count));
            fixed (RacePeer* pPeers = peers)
                Native.Call("kc_race_peers", race, Cell.In(pPeers, count * sizeof(RacePeer)), count);
        }
        static int kc_race_scales(IntPtr race, float catchupDrag, float catchupSteering, float draftAcceleration, float chargerDuration) => unchecked((int)Native.Call("kc_race_scales", race, catchupDrag, catchupSteering, draftAcceleration, chargerDuration));
        static int kc_race_step(IntPtr race, double nowMs) => unchecked((int)Native.Call("kc_race_step", race, nowMs));
        static unsafe void kc_race_state(IntPtr race, double nowMs, out RaceState state)
        {
            state = default;
            fixed (RaceState* pState = &state)
                Native.Call("kc_race_state", race, nowMs, Cell.Out(pState, sizeof(RaceState)));
        }
        static double kc_race_distance64(IntPtr race) => BitConverter.Int64BitsToDouble(unchecked((long)Native.Call("kc_race_distance64", race)));
        static unsafe void kc_race_network(IntPtr race, out RaceNetwork network)
        {
            network = default;
            fixed (RaceNetwork* pNetwork = &network)
                Native.Call("kc_race_network", race, Cell.Out(pNetwork, sizeof(RaceNetwork)));
        }
        static float kc_team_charge(IntPtr race) => BitConverter.Int32BitsToSingle(unchecked((int)Native.Call("kc_team_charge", race)));
        static void kc_team_gauge(IntPtr race, float target) => Native.Call("kc_team_gauge", race, target);
        static unsafe void kc_item_options(out ItemOptions options)
        {
            options = default;
            fixed (ItemOptions* pOptions = &options)
                Native.Call("kc_item_options", Cell.Out(pOptions, sizeof(ItemOptions)));
        }
        static unsafe int kc_item_slots(IntPtr race, int[] items, int count)
        {
            fixed (int* pItems = items)
                return unchecked((int)Native.Call("kc_item_slots", race, Cell.In(pItems, checked(items.Length * sizeof(int))), count));
        }
        static unsafe int kc_item_apply(IntPtr race, int kind, float durationMs, in ItemOptions options)
        {
            fixed (ItemOptions* pOptions = &options)
                return unchecked((int)Native.Call("kc_item_apply", race, kind, durationMs, Cell.In(pOptions, sizeof(ItemOptions))));
        }
        static unsafe void kc_item_pull_target(IntPtr race, float[] position)
        {
            fixed (float* pPosition = position)
                Native.Call("kc_item_pull_target", race, Cell.In(pPosition, (position?.Length ?? 0) * sizeof(float)));
        }
        static int kc_item_end(IntPtr race, int kind, int source) => unchecked((int)Native.Call("kc_item_end", race, kind, source));
        static int kc_item_has_source(IntPtr race, int kind, int source) => unchecked((int)Native.Call("kc_item_has_source", race, kind, source));
        static unsafe int kc_item_running(IntPtr race, int kind, out double sinceMs, out double lengthMs)
        {
            sinceMs = default; lengthMs = default;
            fixed (double* pSinceMs = &sinceMs)
            fixed (double* pLengthMs = &lengthMs)
                return unchecked((int)Native.Call("kc_item_running", race, kind, Cell.Out(pSinceMs, sizeof(double)), Cell.Out(pLengthMs, sizeof(double))));
        }
        static int kc_item_escape_hold(IntPtr race, int delayMs, int useId) => unchecked((int)Native.Call("kc_item_escape_hold", race, delayMs, useId));
        static int kc_item_booster(IntPtr race, int kind, float durationMs) => unchecked((int)Native.Call("kc_item_booster", race, kind, durationMs));
        static int kc_item_cancel_booster(IntPtr race) => unchecked((int)Native.Call("kc_item_cancel_booster", race));
        internal static unsafe void kc_item_state(IntPtr race, out RaceItems state)
        {
            state = default;
            fixed (RaceItems* pState = &state)
                Native.Call("kc_item_state", race, Cell.Out(pState, sizeof(RaceItems)));
        }
        static unsafe int kc_item_events(IntPtr race, ItemEvent[] events, int capacity)
        {
            fixed (ItemEvent* pEvents = events)
                return unchecked((int)Native.Call("kc_item_events", race, Cell.Out(pEvents, checked(events.Length * sizeof(ItemEvent))), capacity));
        }
        static unsafe int kc_item_presses(IntPtr race, ItemPress[] presses, int capacity)
        {
            fixed (ItemPress* pPresses = presses)
                return unchecked((int)Native.Call("kc_item_presses", race, Cell.Out(pPresses, checked(presses.Length * sizeof(ItemPress))), capacity));
        }

        static readonly string[] kinds = { "spin", "trap", "launch", "reverse", "slow", "shrink", "barrier", "pull", "knockback", "hold" };
        static readonly string[] modes = { "steering", "forwardBack", "all" };
        static readonly string[] boosters = { "item", "animal", "super" };
        static readonly string[] directions = { "left", "right", "up", "down" };
        static readonly string[] reasons = { null, "expired", "escaped", "cleared", "replaced", "cancelled", "arrived", "target-lost" };

        readonly KartPhysics kart;
        readonly RacePeer[] peers = new RacePeer[64];
        int peerCount;
        double now;
        IntPtr Race => kart.Handle;
        internal IntPtr Handle => kart.Handle;

        public float TickMs => kart.TickSeconds * 1000;
        /// <summary>What the kart's picture and the tachometer show.</summary>
        public KartState Kart => kart.State;
        public TrackState Track => kart.Track;
        /// <summary>KartPhysics.Fault</summary>
        public string Fault => kart.Fault;
        public void SeenBy(UnityEngine.Transform camera) => kart.SeenBy(camera);
        public int[] LapTimes() => kart.LapTimes();

        /// <summary>`starts`: position and forward of each place, six numbers in the game's frame, where the service or the track says them.</summary>
        public RacePhysics(string scenePath, in RaceOptions options, double[] starts = null)
        {
            int[] sizes = { Marshal.SizeOf<KartState>(), Marshal.SizeOf<RaceOptions>(), Marshal.SizeOf<KartParameters>(), Marshal.SizeOf<RacePeer>(), Marshal.SizeOf<RaceState>(),
                Marshal.SizeOf<RaceNetwork>(), Marshal.SizeOf<ItemOptions>(), Marshal.SizeOf<RaceItems>(), Marshal.SizeOf<ItemEvent>(), Marshal.SizeOf<ItemPress>(),
                Marshal.SizeOf<TrackState>(), Marshal.SizeOf<GiantState>(), Marshal.SizeOf<GiantVisual>() };
            for (int i = 0; i < sizes.Length; i++)
                if (kc_struct_size(i) != sizes[i]) throw new InvalidOperationException($"The kartclient library does not match RacePhysics.cs (struct {i}); run native/build.sh again.");
            kart = new KartPhysics(scenePath);
            if (starts != null) kc_race_starts(Race, starts, starts.Length / 6);
            if (kc_race_begin(Race, options) != 0) return;
            string trouble = KartPhysics.kc_last_error();
            kart.Dispose();
            throw new InvalidOperationException(trouble);
        }

        /// <summary>The items of a race of one's own (SoloMission), which owns the kart.</summary>
        internal RacePhysics(KartPhysics solo) => (kart, alone) = (solo, true);
        readonly bool alone;

        /// <summary>From a kart's part of the driving data; null when it cannot be read.</summary>
        public static KartParameters? Parameters(byte[] physicsKart) => kc_kart_parameters(physicsKart, physicsKart.Length, out var parameters) != 0 ? parameters : null;

        // ---- one tick

        /// <summary>The start on this client's clock, once it is known.</summary>
        public void Schedule(double startAtMs) => kc_race_schedule(Race, startAtMs);
        /// <summary>When the race ends, on this client's clock.</summary>
        public void End(double? finishDeadlineMs, double? raceOverAtMs, bool results) => kc_race_end(Race, finishDeadlineMs ?? -1, raceOverAtMs ?? -1, results ? 1 : 0);
        public void Keys(double nowMs, KartKeys keys) => kc_race_keys(Race, now = nowMs, (uint)keys);
        /// <summary>Dispatch all key changes once, before Step advances the multiplayer race.</summary>
        public void Keys(double nowMs, KartKeys keys, List<KartKeys> changes)
        {
            if (changes == null || changes.Count == 0) Keys(nowMs, keys);
            else kart.SubmitKeys("kc_race_inputs", keys, changes, now = nowMs);
        }
        public void LetGo() => kc_race_cancel_keys(Race);
        public void AskReset() => kart.Rescue();
        public void ClearPeers() => peerCount = 0;
        public void AddPeer(in RacePeer peer) => peers[peerCount++] = peer;
        public void Scales(float drag, float steering, float draft, float? charger) => kc_race_scales(Race, drag, steering, draft, charger ?? 0);

        public RaceState Step(double nowMs)
        {
            kc_race_peers(Race, peers, peerCount);
            kc_race_step(Race, now = nowMs);
            return State;
        }

        public RaceState State { get { kc_race_state(Race, now, out var state); return state; } }
        public double Distance => kc_race_distance64(Race);
        public float TakeTeamCharge() => kc_team_charge(Race);
        public void TeamGauge(float target) => kc_team_gauge(Race, target);

        /// <summary>The motion frame of now but for its routing. `clock` is what the server's clock is ahead of this client's.</summary>
        public MotionFrame Frame(double nowMs, double clock)
        {
            kc_race_network(Race, out var n);
            var frame = new MotionFrame
            {
                tick = unchecked((uint)(long)(nowMs + clock)),
                parts = MotionPart.Presentation | MotionPart.Progress | MotionPart.Collision | MotionPart.Animation | MotionPart.Routing | MotionPart.Scale,
                position = n.position, linearVelocity = n.velocity, angularVelocity = n.angularVelocity, force = n.force, torque = n.torque,
                rotation = new Quaternion(n.rotation.y, n.rotation.z, n.rotation.w, n.rotation.x),
                forwardSpeed = n.forwardSpeed, rawSteer = n.rawSteer, tireTransient = n.tireTransient, collisionStrength = n.collisionStrength,
                boosterState = n.boosterState, visualScaleMode = n.visualScaleMode, landingSequence = n.landingSequence, collisionSequence = n.collisionSequence,
                frontLamp = n.frontLamp != 0, rearLamp = n.rearLamp != 0, motorcycle = n.motorcycle != 0, instantAcceleration = n.instantAcceleration != 0,
                distance = Distance, lap = n.lap, finishElapsedMs = n.finished != 0 ? n.finishElapsedMs : null,
                collisionActive = n.collisionActive != 0, collisionScaleX = n.collisionScaleX, collisionScaleY = n.collisionScaleY,
                physicsState = n.physicsState, dualMode = n.dualMode, dualBoosterState = n.dualBoosterState, dualTeam = n.dualTeam != 0,
                chargerActive = n.chargerActive != 0, displaySpeedKmh = n.displaySpeedKmh, dualReadyRemainingMs = n.dualReadyRemainingMs,
                motionMode = n.motionMode, visualScale = n.visualScale,
            };
            if (n.resetting == 0) return frame;
            frame.parts |= MotionPart.Reset;
            // The library gives the low half of this client's clock. No frame that tells of an older reset is accepted.
            frame.resetStartedAt = unchecked(frame.tick - Math.Min(2000, (uint)(long)nowMs - n.resetStartedAt));
            return frame;
        }

        // ---- the track

        static Vector3 Mirrored(Vector3 v) => new(-v.x, v.y, v.z);

        /// <summary>Where a kart of this start place stands.</summary>
        public (Vector3 position, Quaternion rotation) StartPose(int slot)
        {
            kc_race_start_pose(Race, slot, out var position, out _, out var up, out var forward);
            return (Mirrored(position), Quaternion.LookRotation(Mirrored(forward), Mirrored(up)));
        }

        public bool Road(Spot from, Spot movement, out Spot point, out Spot normal)
        {
            bool hit = kc_ray(Race, new Vector3((float)from.x, (float)from.y, (float)from.z), new Vector3((float)movement.x, (float)movement.y, (float)movement.z), 0, out var at, out var across) != 0;
            (point, normal) = (new Spot(at), new Spot(across));
            return hit;
        }

        /// <summary>The same in the scene's frame.</summary>
        public bool Road(Vector3 from, Vector3 movement, out Vector3 point, out Vector3 normal)
        {
            bool hit = kc_ray(Race, Mirrored(from), Mirrored(movement), 0, out point, out normal) != 0;
            (point, normal) = (Mirrored(point), Mirrored(normal));
            return hit;
        }

        public Vector3? RouteAhead(float metres) => kc_route_ahead(Race, metres, out var point, out _, out _) != 0 ? Mirrored(point) : null;
        public Vector3? RouteAxisAhead(float metres) => kc_route_ahead(Race, metres, out _, out var direction, out var up) != 0 ? ItemTuning.RoadAxis(Mirrored(direction), Mirrored(up)) : null;

        // ---- items

        public RaceItems Items => kart.Items;
        public int SlotCapacity => Items.slotCapacity;
        public bool Immune => Items.immune != 0;
        public bool CanUseItem => Items.canUseItem != 0;
        public double EscapeShieldLeftMs => Items.escapeShieldLeftMs;
        public int PhysicsState => Items.physicsState;
        public bool Suspended => alone ? kart.Track is var track && (track.resetPhase != 0 || track.Warping) : State.suspended != 0;
        public double LeftMs(string kind) => Items.LeftMs(Array.IndexOf(kinds, kind));
        public (double sinceMs, double lengthMs)? Running(string kind) => kc_item_running(Race, Array.IndexOf(kinds, kind), out double since, out double length) != 0 ? (since, length) : null;
        public void SetItemSlots(int[] slots) => kc_item_slots(Race, slots, slots.Length);
        public bool End(string kind, int source = 0) => kc_item_end(Race, Array.IndexOf(kinds, kind), source) != 0;
        public bool HasSource(string kind, int source) => kc_item_has_source(Race, Array.IndexOf(kinds, kind), source) != 0;
        public bool EscapeHold(double delayMs, int useId) => kc_item_escape_hold(Race, (int)delayMs, useId) != 0;
        public bool StartBooster(string kind = null, double? durationMs = null) => kc_item_booster(Race, Array.IndexOf(boosters, kind ?? "item"), (float)(durationMs ?? -1)) != 0;
        public bool CancelBooster() => kc_item_cancel_booster(Race) != 0;
        public void PullTarget(Vector3? point) => kc_item_pull_target(Race, point is { } p ? new[] { -p.x, p.y, p.z } : null);

        public bool Apply(string kind, double durationMs, JObject options = null)
        {
            kc_item_options(out var given);
            int Whole(string name, int or) => options?[name] is { Type: not JTokenType.Null } value ? (int)(double)value : or;   // cut, not rounded
            float Number(string name, float or) => options?[name] is { Type: not JTokenType.Null } value ? (float)value : or;
            bool On(string name, int or) => options?[name] is { Type: not JTokenType.Null } value ? (bool)value : or != 0;
            given.elapsedMs = Whole("elapsedMs", given.elapsedMs);
            given.source = Whole("source", given.source);
            if (options?["mode"] is { Type: JTokenType.String } mode) given.mode = Array.IndexOf(modes, (string)mode);
            given.quick = On("quick", given.quick) ? 1 : 0;
            given.afterBoost = options?["afterBoost"] is { Type: JTokenType.String } ? 2 : On("afterBoost", given.afterBoost) ? 1 : 0;
            given.escapeMinimumMs = options?["escapeMinimumMs"] is { Type: JTokenType.Boolean } ? -2 : Whole("escapeMinimumMs", given.escapeMinimumMs);
            given.escapeImmunityMs = Whole("escapeImmunityMs", given.escapeImmunityMs);
            given.direction = Whole("direction", given.direction);
            given.airMs = Whole("airMs", given.airMs);
            given.turns = Number("turns", given.turns);
            given.height = Number("height", given.height);
            given.speed = Number("speed", given.speed);
            given.acceleration = Number("acceleration", given.acceleration);
            given.maximumSpeed = Number("maximumSpeed", given.maximumSpeed);
            return kc_item_apply(Race, Array.IndexOf(kinds, kind), (float)durationMs, given) != 0;
        }

        readonly ItemEvent[] eventBuffer = new ItemEvent[32];
        readonly ItemPress[] pressBuffer = new ItemPress[32];

        public IReadOnlyList<(string kind, string phase, double atMs, string reason)> TakeEvents()
        {
            var taken = new List<(string, string, double, string)>();
            for (int count = eventBuffer.Length; count == eventBuffer.Length;)
            {
                count = kc_item_events(Race, eventBuffer, eventBuffer.Length);
                for (int i = 0; i < count; i++) taken.Add((kinds[eventBuffer[i].kind], eventBuffer[i].phase == 0 ? "start" : "end", eventBuffer[i].atMs, reasons[eventBuffer[i].reason]));
            }
            return taken;
        }

        public IReadOnlyList<(string direction, double atMs)> TakeDirectionPresses()
        {
            var taken = new List<(string, double)>();
            for (int count = pressBuffer.Length; count == pressBuffer.Length;)
            {
                count = kc_item_presses(Race, pressBuffer, pressBuffer.Length);
                for (int i = 0; i < count; i++) taken.Add((directions[pressBuffer[i].direction], pressBuffer[i].atMs));
            }
            return taken;
        }

        public void Dispose() => kart.Dispose();
    }
}
