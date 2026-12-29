// Copy this file into Assets/Scripts in an isolated Unity project with Kart.Game, then run
// unity run <project> -- -nographics -executeMethod KartClient.KeyboardDriftCheck.Run
// A virtual keyboard drives the actual Input System. Each Update can deliver several states.
using System;
using System.Collections.Generic;
using System.Reflection;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.InputSystem.LowLevel;
using static UnityEngine.InputSystem.Key;

namespace KartClient
{
    public static class KeyboardDriftCheck
    {
        public static void Run()
        {
            if (!Application.isBatchMode) throw new InvalidOperationException("Use a fresh batch editor.");
            var board = InputSystem.AddDevice<Keyboard>();
            var pad = InputSystem.AddDevice<Gamepad>();
            var drift = new KeyboardDrift();
            int checks = 0;
            void Queue(params Key[] keys) => InputSystem.QueueStateEvent(board, new KeyboardState(keys));
            void Frame(params Key[] keys) { Queue(keys); InputSystem.Update(); }
            void Expect(string name, KartKeys value, KartKeys expected)
            {
                if (value != expected) throw new Exception($"{name}: got {value}, expected {expected}");
                checks++;
            }
            void Batch(string name, KartKeys final, params KartKeys[] intermediate)
            {
                var held = DriveInput.Read();
                Expect(name, held, final);
                drift.Sample(held);
                Check(name, drift.Drain(held), intermediate);
            }
            void Check(string name, List<KartKeys> got, params KartKeys[] expected)
            {
                if (got.Count != expected.Length)
                    throw new Exception($"{name}: got [{string.Join(", ", got)}], expected [{string.Join(", ", expected)}]");
                for (int i = 0; i < expected.Length; i++) Expect(name, got[i], expected[i]);
                checks++;
            }
            const KartKeys up = KartKeys.Forward, left = up | KartKeys.Left, right = up | KartKeys.Right;
            const KartKeys slide = left | KartKeys.Drift, shift = up | KartKeys.Drift;
            try
            {
                DriveInput.ForceTouch = true;
                drift.Listen(true);

                // One slow frame can include several physics ticks and a partial tick.
                // The same wall-clock events must reach the same ticks on a fast screen.
                InputSystem.Update();
                // Negative QueueStateEvent times mean "now" during a fresh editor startup.
                if (Time.realtimeSinceStartupAsDouble < 0.14) System.Threading.Thread.Sleep(140);
                double start = Time.realtimeSinceStartupAsDouble - 0.14;
                void At(int ms, params Key[] keys) =>
                    InputSystem.QueueStateEvent(board, new KeyboardState(keys), start + ms * 0.001);
                void Tick(int ms, KartKeys expected, params KartKeys[] intermediate)
                {
                    var keys = DriveInput.Read();
                    Check($"changes at {ms} ms", drift.Drain(ref keys, drift.SampleTime - (start + ms * 0.001)), intermediate);
                    Expect($"held at {ms} ms", keys, expected);
                }
                const KartKeys both = slide | KartKeys.Right;
                At(1, UpArrow);
                At(17, UpArrow, LeftArrow, LeftShift);
                At(32, UpArrow, LeftArrow, RightArrow, LeftShift);
                At(33, UpArrow, RightArrow, LeftShift);
                InputSystem.Update();
                drift.Sample(DriveInput.Read());
                Tick(16, up);
                Tick(32, both, slide);
                Tick(48, right | KartKeys.Drift);
                At(50, UpArrow, RightArrow, LeftArrow, LeftShift);
                InputSystem.Update();
                drift.Sample(DriveInput.Read());
                if (drift.Steer(both) != 1) throw new Exception("last turn left");
                Tick(64, both);
                At(69, UpArrow, LeftArrow, LeftShift);
                At(72, UpArrow, LeftArrow, RightArrow, LeftShift);
                InputSystem.Update();
                drift.Sample(DriveInput.Read());
                if (drift.Steer(both) != -1) throw new Exception("last turn right");
                Tick(80, both, slide);
                drift.Listen(false);
                Frame();
                drift.Listen(true);
                DriveInput.SetTouch(KartKeys.Left, start + 0.081);
                DriveInput.SetTouch(KartKeys.Left | KartKeys.Drift, start + 0.097);
                DriveInput.SetTouch(KartKeys.Left, start + 0.113);
                drift.Sample(left, up);
                Tick(96, left);
                Tick(112, slide);
                Tick(128, left);
                drift.Listen(false);
                DriveInput.Touch = KartKeys.None;
                drift.Listen(true);
                Frame(UpArrow, LeftArrow);
                Queue(UpArrow, LeftArrow, LeftShift);
                Frame(UpArrow, LeftArrow);
                Batch("shift tap within one frame", left, left, slide);
                Check("catch-up tick", drift.Drain(left));

                Frame(UpArrow, LeftArrow, RightShift);
                drift.Sample(DriveInput.Read());
                Frame(UpArrow, LeftArrow);
                Batch("two frames without a physics tick", left, slide);

                Queue(UpArrow, LeftShift);
                Queue(UpArrow);
                Frame(UpArrow, RightArrow);
                Batch("no Shift and right overlap", right, shift, up);
                Queue(UpArrow, LeftShift);
                Queue(UpArrow, LeftShift, LeftArrow);
                Frame(UpArrow, RightArrow, LeftShift);
                Batch("turn before counter-steering", right | KartKeys.Drift, shift, slide);
                Queue(UpArrow, RightArrow);
                Frame(UpArrow, RightArrow, LeftShift);
                Batch("re-press", right | KartKeys.Drift, right);
                Queue(UpArrow, RightArrow, LeftShift, RightShift);
                Frame(UpArrow, RightArrow, RightShift);
                Batch("one Shift still held", right | KartKeys.Drift);
                DriveInput.Touch = KartKeys.Drift;
                Frame(UpArrow, RightArrow);
                Batch("touch still held", right | KartKeys.Drift);
                DriveInput.Touch = KartKeys.None;
                Batch("last source released", right);

                Frame(UpArrow);
                Batch("straight", up);
                Queue();
                Queue(UpArrow);
                Queue(UpArrow, LeftCtrl);
                Queue(UpArrow);
                Queue(UpArrow, X);
                Frame(UpArrow);
                Batch("lift and press, nitro, exceed", up, KartKeys.None, up, up | KartKeys.Boost, up, up | KartKeys.Exceed);
                InputSystem.QueueStateEvent(pad, new GamepadState().WithButton(GamepadButton.South));
                Queue(UpArrow, LeftShift);
                InputSystem.QueueStateEvent(pad, new GamepadState());
                InputSystem.Update();
                Batch("keyboard still holds gamepad drift", shift);
                Frame();
                drift.Sample(up, up);
                Check("mobile lift and press", drift.Drain(up, true), KartKeys.None);
                Check("second tick keeps throttle", drift.Drain(up));
                Queue(X);
                Frame(DownArrow);
                drift.Sample(KartKeys.Reverse, up, true);
                Check("consumed exceed and automatic throttle", drift.Drain(KartKeys.Reverse), up);

                Frame(UpArrow, LeftArrow, LeftShift);
                drift.Sample(DriveInput.Read());
                drift.Listen(false);
                Frame(UpArrow, LeftArrow);
                drift.Listen(true);
                Batch("cancel before tick", left);
                drift.Listen(false);
                Queue(UpArrow, LeftArrow, RightShift);
                Frame(UpArrow, LeftArrow);
                drift.Listen(true);
                drift.Sample(DriveInput.Read());
                var resumed = KartKeys.None;
                Check("resume without a fake release", drift.Drain(ref resumed, 0.05));
                Expect("keys held through pause", resumed, left);
                Batch("paused or typing", left);

                // Supply a desktop profile without touching PlayerPrefs or requiring any exported assets.
                const BindingFlags flags = BindingFlags.Static | BindingFlags.NonPublic;
                typeof(WebUi).GetField("here", flags).SetValue(null, true);
                typeof(GameOptions).GetField("keys", flags).SetValue(null, new Dictionary<int, Key>
                    { [200] = UpArrow, [203] = LeftArrow, [42] = LeftShift, [46] = C });
                typeof(GameOptions).GetField("current", flags).SetValue(null, new GameOptions
                    { keyMap = { [0] = 203, [2] = 200, [4] = 42, [14] = 46 } });
                DriveInput.ForceTouch = false;
                Queue(UpArrow, LeftArrow, RightShift);
                Frame(UpArrow, LeftArrow);
                Batch("unbound Shift", left);
                Queue(UpArrow, LeftArrow, C);
                Frame(UpArrow, LeftArrow);
                Batch("remapped alternate", left, slide);
                Debug.Log($"KartSim drift - {checks} checks passed");
            }
            finally
            {
                drift.Listen(false);
                DriveInput.Touch = KartKeys.None;
                InputSystem.RemoveDevice(pad);
                InputSystem.RemoveDevice(board);
            }
        }
    }
}
