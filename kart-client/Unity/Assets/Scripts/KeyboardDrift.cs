using System.Collections.Generic;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.InputSystem.LowLevel;

namespace KartClient
{
    /// <summary>Keep each player input edge until the 16 ms physics tick that contains it.</summary>
    sealed class KeyboardDrift
    {
        readonly List<(double time, KartKeys keys)> devices = new(8);
        readonly List<(double time, KartKeys keys)> pending = new(8);
        readonly List<KartKeys> delivered = new(8);
        KartKeys applied;
        bool listening;
        internal double SampleTime { get; private set; }
        int lastTurn;

        // InputEventPtr.time uses real seconds since startup. Read the clock once for all
        // ticks of a frame, even when simulation or drawing takes appreciable time.
        static double FrameTime => Time.realtimeSinceStartupAsDouble;

        internal void Listen(bool active)
        {
            if (listening == active) return;
            listening = active;
            if (active)
            {
                SampleTime = -1;
                InputState.onChange += Changed;
                DriveInput.TouchChanged += Record;
            }
            else
            {
                InputState.onChange -= Changed;
                DriveInput.TouchChanged -= Record;
                devices.Clear();
                pending.Clear();
                delivered.Clear();
                applied = KartKeys.None;
                lastTurn = 0;
            }
        }

        // onChange observes the merged bindings after each device event, including both Shift keys.
        void Changed(InputDevice device, InputEventPtr input)
        {
            if (device is Keyboard && device == Keyboard.current || device is Gamepad && device == Gamepad.current)
                Record(input.valid ? input.time : FrameTime);
        }

        void Record(double time)
        {
            var keys = DriveInput.Read();
            if (devices.Count == 0 || devices[^1].keys != keys) devices.Add((time, keys));
        }

        void Append(double time, KartKeys keys)
        {
            var before = pending.Count == 0 ? applied : pending[^1].keys;
            if (pending.Count > 0 && keys == before) return;
            // Native processes Left then Right when both go down in the same device state.
            if ((keys & ~before & KartKeys.Left) != 0) lastTurn = 1;
            if ((keys & ~before & KartKeys.Right) != 0) lastTurn = -1;
            pending.Add((time, keys));
        }

        internal int Steer(KartKeys keys) => (keys & (KartKeys.Left | KartKeys.Right)) switch
        {
            KartKeys.Left => 1,
            KartKeys.Right => -1,
            KartKeys.None => 0,
            _ => lastTurn
        };

        // Apply assists to intermediate states too, otherwise a steering press on a phone
        // could accidentally release the throttle. Polling also covers changes of assist.
        internal void Sample(KartKeys held, KartKeys pedal = KartKeys.None, bool suppressExceed = false)
        {
            if (!listening) return;
            // If we just resumed, the existing held state predates the first tick. Sending
            // a neutral tick before it would fabricate a release and a new press.
            bool resume = SampleTime < 0 && devices.Count == 0;
            SampleTime = FrameTime;
            foreach (var (time, raw) in devices)
            {
                var keys = suppressExceed ? raw & ~KartKeys.Exceed : raw;
                if ((keys & KartKeys.Reverse) == 0) keys |= pedal;
                Append(time, keys);
            }
            devices.Clear();
            if (pending.Count > 0 || applied != held) Append(resume ? double.NegativeInfinity : SampleTime, held);
        }

        // Countdown consumes the entire frame before physics starts.
        internal List<KartKeys> Drain(KartKeys held, bool pressForward = false) =>
            Drain(ref held, 0, pressForward);

        // The final held state is passed separately from the intermediate changes. Leave later
        // events queued, even if they have already reached the renderer. Keep device order for
        // events with equal timestamps and allow for rounding in Unity's float accumulator.
        internal List<KartKeys> Drain(ref KartKeys held, double remainingSeconds, bool pressForward = false)
        {
            delivered.Clear();
            double until = SampleTime - remainingSeconds + 0.000001;
            int count = 0;
            while (count < pending.Count && pending[count].time <= until)
            {
                if (count > 0) delivered.Add(applied);
                applied = pending[count++].keys;
            }
            if (count > 0) pending.RemoveRange(0, count);
            if (listening) held = applied;
            // The touch button is an explicit lift and re-press, even at the end of the boost window.
            var lifted = held & ~KartKeys.Forward;
            if (pressForward && lifted != held && (delivered.Count == 0 || delivered[^1] != lifted)) delivered.Add(lifted);
            return delivered;
        }
    }
}
