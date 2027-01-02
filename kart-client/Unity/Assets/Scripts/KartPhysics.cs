using System;
using Cell = KartBase.Cell;
using Native = KartBase.Native;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using UnityEngine;

namespace KartClient
{
    [Flags]
    public enum KartKeys : uint
    {
        None = 0, Forward = 1, Reverse = 2, Left = 4, Right = 8, Drift = 16, Boost = 32, Exceed = 64, Swap = 128,
    }

    /// <summary>KcState of native/kart_client.h, field by field. Vectors are in the game's frame until <see cref="Mirror"/>.</summary>
    [StructLayout(LayoutKind.Sequential)]
    public struct KartState
    {
        public Vector3 position, right, up, forward, velocity, visualScale;
        public Vector4 wheelCompression;
        public float steering, motorcyclePresentation, speedKmh, forwardSpeed;
        public float gaugeRatio, instantGaugeRatio, boostRemainingMs;
        public Vector3 wheelNormal, eventScaleSecondary;
        public float reverseScalar, lapDistance, lapLength;
        public int boosterSlots, slotCapacity, physicsState, dualBoosterState, dualBoosterMode, motionMode;
        public int grounded, drifting, exceedActive, mrContact, hwContact, motorcycleType, wallHit;
        public int lap, laps, lapsDone, section, done, rescues;
        public int raceMs, finishMs;
        public float chargeSpeedKmh, wallSpeedKmh, instantUsableRatio;
        public int wallCooldownMs, wallAgeMs, refillAgeMs, refilling, speedGauge;
        public int chargerCount, chargerCapacity, chargerActive, chargerLeftMs, chargerLastsMs, crashes, boosters;
        // For the driver: one-shots are counted.
        public int landingSequence, collisionSequence;
        public float collisionStrength;
        public int visualScaleMode;
        public float tireTransient;
        /// <summary>How often the drift gauge was full, a hit kept the charge of a drift, and a normal booster began.</summary>
        public int gaugeFullSequence, gaugePreserveSequence, normalBoosterSequence;
        public int boosterUnlimited;
        /// <summary>The tyres leave no marks: a wheel stands on an obstacle, or the kart is moved past the physics.</summary>
        public int skidBlocked;
        /// <summary>How often it hit a wall so hard that sparks fly.</summary>
        public int crashSequence;
        public int speedSlot0, speedSlot1, speedSlot2, speedSlotDisabledMask, teamSlotsLeftMs;

        /// <summary>Item ID for a speed slot. Only newly converted boosters flash during the one-second lock, as in item-slot-hud.ts.</summary>
        public readonly int BoosterIcon(int slot)
        {
            if (slot >= slotCapacity) return -1;
            int item = slot switch { 0 => speedSlot0, 1 => speedSlot1, 2 => speedSlot2, _ => -1 };
            if (teamSlotsLeftMs > 0 && (speedSlotDisabledMask & (1 << slot)) != 0 && (1000 - teamSlotsLeftMs) / 100 % 2 == 1)
                return 6; // ordinary booster
            return item;
        }

        public bool Finished => done == 1;
        public bool Boosting => physicsState > 2 && physicsState < 17;
        public Quaternion Rotation => Quaternion.LookRotation(forward, up);

        /// <summary>The game counts x the other way round.</summary>
        internal void Mirror()
        {
            position.x = -position.x; velocity.x = -velocity.x;
            right.x = -right.x; up.x = -up.x; forward.x = -forward.x; wheelNormal.x = -wheelNormal.x;
        }
    }

    /// <summary>One solo race driven by the C++ physics. It only moves in whole ticks.</summary>
    public sealed class KartPhysics : IDisposable
    {
        static int kc_state_size() => unchecked((int)Native.Call("kc_state_size"));
        static unsafe IntPtr kc_create_from(byte[] scene, int size)
        {
            fixed (byte* pScene = scene)
                return new IntPtr(unchecked((long)Native.Call("kc_create_from", Cell.In(pScene, checked(scene.Length * sizeof(byte))), size)));
        }
        static void kc_destroy(IntPtr race) => Native.Call("kc_destroy", race);
        internal static string kc_last_error() => Native.Text("kc_last_error");
        static string kc_fault(IntPtr race) => Native.Text("kc_fault", race, count: 1);
        static void kc_reset(IntPtr race) => Native.Call("kc_reset", race);
        static unsafe void kc_start(IntPtr race, int[] held, int count)
        {
            fixed (int* pHeld = held)
                Native.Call("kc_start", race, Cell.In(pHeld, checked(held.Length * sizeof(int))), count);
        }
        static void kc_step(IntPtr race, uint keys) => Native.Call("kc_step", race, keys);
        static void kc_rescue(IntPtr race) => Native.Call("kc_rescue", race);
        static unsafe void kc_get_state(IntPtr race, out KartState state)
        {
            state = default;
            fixed (KartState* pState = &state)
                Native.Call("kc_get_state", race, Cell.Out(pState, sizeof(KartState)));
        }
        static void kc_set_auto_dual_boost(IntPtr race, int on) => Native.Call("kc_set_auto_dual_boost", race, on);
        static float kc_tick_ms(IntPtr race) => BitConverter.Int32BitsToSingle(unchecked((int)Native.Call("kc_tick_ms", race)));
        static unsafe int kc_lap_times(IntPtr race, int[] times, int capacity)
        {
            fixed (int* pTimes = times)
                return unchecked((int)Native.Call("kc_lap_times", race, Cell.Out(pTimes, checked(times.Length * sizeof(int))), capacity));
        }
        static int kc_best_lap(IntPtr race) => unchecked((int)Native.Call("kc_best_lap", race));
        static float kc_solo_team_gauge(IntPtr race) => BitConverter.Int32BitsToSingle(unchecked((int)Native.Call("kc_solo_team_gauge", race)));
        static void kc_set_start_slot(IntPtr race, int slot) => Native.Call("kc_set_start_slot", race, slot);
        static unsafe void kc_follow_begin(IntPtr race, int which, in Vector3 point)
        {
            fixed (Vector3* pPoint = &point)
                Native.Call("kc_follow_begin", race, which, Cell.In(pPoint, sizeof(Vector3)));
        }
        static unsafe float kc_follow(IntPtr race, int which, in Vector3 point)
        {
            fixed (Vector3* pPoint = &point)
                return BitConverter.Int32BitsToSingle(unchecked((int)Native.Call("kc_follow", race, which, Cell.In(pPoint, sizeof(Vector3)))));
        }
        static int kc_follow_lap(IntPtr race, int which) => unchecked((int)Native.Call("kc_follow_lap", race, which));
        static unsafe int kc_ray(IntPtr race, in Vector3 origin, in Vector3 movement, int includeWalls, out Vector3 point, out Vector3 normal)
        {
            point = default; normal = default;
            fixed (Vector3* pOrigin = &origin)
            fixed (Vector3* pMovement = &movement)
            fixed (Vector3* pPoint = &point)
            fixed (Vector3* pNormal = &normal)
                return unchecked((int)Native.Call("kc_ray", race, Cell.In(pOrigin, sizeof(Vector3)), Cell.In(pMovement, sizeof(Vector3)), includeWalls, Cell.Out(pPoint, sizeof(Vector3)), Cell.Out(pNormal, sizeof(Vector3))));
        }
        static int kc_struct_size(int index) => unchecked((int)Native.Call("kc_struct_size", index));
        static void kc_set_scene_phase(IntPtr race, int ms) => Native.Call("kc_set_scene_phase", race, ms);
        static unsafe void kc_track_state(IntPtr race, out TrackState state)
        {
            state = default;
            fixed (TrackState* pState = &state)
                Native.Call("kc_track_state", race, Cell.Out(pState, sizeof(TrackState)));
        }
        static unsafe void kc_set_camera(IntPtr race, float[] axes)
        {
            fixed (float* pAxes = axes)
                Native.Call("kc_set_camera", race, Cell.In(pAxes, checked(axes.Length * sizeof(float))));
        }

        readonly float[] axes = new float[9];
        IntPtr race;
        /// <summary>For RacePhysics, which drives the same race with others.</summary>
        internal IntPtr Handle => race;
        public float TickSeconds { get; }

        public KartPhysics(string scenePath)
        {
            if (kc_state_size() != Marshal.SizeOf<KartState>() || kc_struct_size(10) != Marshal.SizeOf<TrackState>())
                throw new InvalidOperationException("The kartclient library does not match KartPhysics.cs; run native/build.sh again.");
            var scene = File.ReadAllBytes(scenePath);
            race = kc_create_from(scene, scene.Length);
            File.Delete(scenePath);
            if (race == IntPtr.Zero) throw new InvalidOperationException(kc_last_error());
            kc_set_scene_phase(race, (int)TrackView.SceneAtGo);
            TickSeconds = kc_tick_ms(race) / 1000f;
        }

        public KartState State
        {
            get { kc_get_state(race, out var state); state.Mirror(); return state; }
        }

        /// <summary>How full the team gauge is, in a race of one's own with one (SoloMode).</summary>
        public float TeamGauge => kc_solo_team_gauge(race);
        /// <summary>The own place on the start line, from the next Reset on.</summary>
        public void StartAt(int slot) => kc_set_start_slot(race, slot);
        /// <summary>How far a recorded kart is along the route once it has moved to this point; `anew` puts it down there.</summary>
        internal float Follow(int which, Vector3 point, bool anew = false)
        {
            point.x = -point.x;
            if (anew) kc_follow_begin(race, which, point);
            return kc_follow(race, which, point);
        }
        internal int FollowedLap(int which) => kc_follow_lap(race, which);
        /// <summary>
        /// Why the race stands for good, null while it runs: the web's route gives up on a few ways (on tomb_F01 over the corner before the start gate),
        /// and its game stops there. Asked for after every tick, before the states, which are those of half a tick then. Reset and Start begin anew.
        /// </summary>
        public string Fault => kc_fault(race);

        /// <summary>What the track has done to the kart.</summary>
        public TrackState Track { get { kc_track_state(race, out var state); return state; } }
        /// <summary>What traps and items do to it.</summary>
        public RaceItems Items { get { RacePhysics.kc_item_state(race, out var state); return state; } }

        /// <summary>Tells how the camera of this frame stands: a few obstacles turn to it (the sparks on tomb_I11), and are hit as they stand.</summary>
        public void SeenBy(Transform camera)
        {
            var (right, up, back) = (camera.right, camera.up, -camera.forward);
            (axes[0], axes[1], axes[2]) = (-right.x, right.y, right.z);
            (axes[3], axes[4], axes[5]) = (-up.x, up.y, up.z);
            (axes[6], axes[7], axes[8]) = (-back.x, back.y, back.z);
            kc_set_camera(race, axes);
        }

        /// <summary>Choose the physics for recorded keys before Reset / Start. Live games use the engine default.</summary>
        internal void ReplayPhysics(int version)
        {
            if (Native.Call("kc_set_physics_version", race, version) == 0)
                throw new ArgumentOutOfRangeException(nameof(version), "physicsVersion must be 1 or 2");
        }

        public void Reset() => kc_reset(race);
        /// <summary>双喷 by itself, as without this call, or by the boost key.</summary>
        public void AutoDualBoost(bool on) => kc_set_auto_dual_boost(race, on ? 1 : 0);
        /// <summary>At GO: the race anew, with the keys of the countdown: pairs of milliseconds before GO and the keys held from then on, oldest first.
        /// What it was given since the reset has to be given again.</summary>
        public void Start(List<int> held) => kc_start(race, held.ToArray(), held.Count / 2);
        public void Step(KartKeys keys) => kc_step(race, (uint)keys);

        /// <summary>All changes since the previous physics tick, then the final held keys. Advances exactly one tick.</summary>
        public void Step(KartKeys keys, List<KartKeys> changes)
        {
            if (changes == null || changes.Count == 0) Step(keys);
            else SubmitKeys("kc_step_inputs", keys, changes);
        }

        internal void BeginMission(KartKeys keys, List<KartKeys> changes)
        {
            if (changes == null || changes.Count == 0) Native.Call("kc_mission_begin", race, (uint)keys);
            else SubmitKeys("kc_mission_inputs", keys, changes);
        }

        // Reuse the transfer buffer for all three player paths. The updater's
        // fixed bridge copies only the populated prefix into Wasm memory.
        uint[] keyMasks = new uint[8];
        internal unsafe void SubmitKeys(string operation, KartKeys keys, List<KartKeys> changes, double? nowMs = null)
        {
            int count = changes.Count;
            if (count > keyMasks.Length) keyMasks = new uint[count];
            for (int i = 0; i < count; i++) keyMasks[i] = (uint)changes[i];
            fixed (uint* masks = keyMasks)
            {
                var samples = Cell.In(masks, checked(count * sizeof(uint)));
                if (nowMs.HasValue) Native.Call(operation, race, nowMs.Value, (uint)keys, samples, count);
                else Native.Call(operation, race, (uint)keys, samples, count);
            }
        }

        /// <summary>Asks for the way back onto the road, which takes its time (<see cref="Track"/>).</summary>
        public void Rescue() => kc_rescue(race);

        /// <summary>Where a movement from a point first meets the road, all in the frame of KartState.</summary>
        public bool Road(Vector3 from, Vector3 movement, out Vector3 point, out Vector3 normal)
        {
            bool hit = kc_ray(race, Mirrored(from), Mirrored(movement), 0, out point, out normal) != 0;
            (point, normal) = (Mirrored(point), Mirrored(normal));
            return hit;
        }

        static Vector3 Mirrored(Vector3 vector) => new(-vector.x, vector.y, vector.z);

        /// <summary>The best lap as the web shows it, the first one from the line and not from GO as in `LapTimes`.</summary>
        public int BestLap => kc_best_lap(race);

        public int[] LapTimes()
        {
            var buffer = new int[64];
            Array.Resize(ref buffer, kc_lap_times(race, buffer, buffer.Length));
            return buffer;
        }

        public void Dispose()
        {
            if (race != IntPtr.Zero) kc_destroy(race);
            race = IntPtr.Zero;
            GC.SuppressFinalize(this);
        }

        ~KartPhysics()
        {
            // A trapped module can no longer release a handle. Never propagate a fault on the finalizer thread.
            try { Dispose(); }
            catch (KartBase.PhysicsException) { }
        }
    }
}
