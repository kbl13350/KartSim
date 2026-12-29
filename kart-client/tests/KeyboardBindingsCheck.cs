// Copy into Assets/Scripts of an isolated Kart.Game project with DesktopOnly/webui/solo/solo.json.
// unity run <project> -- -nographics -executeMethod KartClient.KeyboardBindingsCheck.Run
using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using Newtonsoft.Json;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.InputSystem.LowLevel;

namespace KartClient
{
    public static class KeyboardBindingsCheck
    {
        public static void Run()
        {
            if (!Application.isBatchMode) throw new InvalidOperationException("Use a fresh batch editor.");
            var file = Path.Combine(Application.dataPath, "../DesktopOnly/webui/solo/solo.json");
            var data = JsonConvert.DeserializeObject<SoloData>(File.ReadAllText(file));
            var draft = data.settings.defaults.Copy();
            var map = draft.keyMap;
            var changes = new Dictionary<int, int>();
            const BindingFlags flags = BindingFlags.Static | BindingFlags.NonPublic;
            typeof(Solo).GetField("data", flags).SetValue(null, data);
            typeof(WebUi).GetField("here", flags).SetValue(null, true);
            // Round-trip the draft through the same JSON format, leaving PlayerPrefs untouched.
            void Apply() => typeof(GameOptions).GetField("current", flags).SetValue(null, draft.Copy());
            string Bind(int slot, int code) => DesktopPages.BindKey(data.settings, map, changes, slot, code);
            int checks = 0;
            void Expect(bool pass, string name)
            {
                if (!pass) throw new Exception("Key binding failed: " + name);
                checks++;
            }
            // Editor-only updates do not advance the player frame used by wasPressedThisFrame.
            var fixture = Activator.CreateInstance(Type.GetType("UnityEngine.InputSystem.InputTestFixture, Unity.InputSystem.TestFramework", true));
            fixture.GetType().GetMethod("Setup").Invoke(fixture, null);
            var board = InputSystem.AddDevice<Keyboard>();
            void Frame(params Key[] keys)
            {
                InputSystem.QueueStateEvent(board, new KeyboardState(keys));
                InputSystem.Update();
            }
            try
            {
                Apply();
                Frame(Key.RightShift);
                int shift = GameOptions.PressedKey();
                Expect(shift == 54, "Right Shift captured");
                Expect(Bind(4, shift) == null && map[4] == 54 && map[14] == 42, "promote alternate drift");
                Expect(changes[4] == 54 && changes[14] == 42 && GameOptions.Current.keyMap[4] == 42, "both draft fields");
                Apply();
                Expect(GameOptions.Current.keyMap[4] == 54 && DriveInput.Read() == KartKeys.Drift, "saved drift");
                Expect(Bind(14, shift) == null && map[4] == 42 && map[14] == 54, "swap back");
                Expect(Bind(5, shift) == null && map[14] == 29 && map[5] == 54, "alternate to another primary");
                Apply();
                Expect(DriveInput.Read() == KartKeys.Boost, "no simultaneous drift");
                Frame(Key.LeftShift);
                Expect(DriveInput.Read() == KartKeys.Drift, "left Shift retained");
                Expect(Bind(4, 54) == "alreadyUsedKey" && Bind(14, 157) == "alreadyUsedKey", "protect other slots");
                Expect(Bind(4, 1) == "invalidKey" && map[4] == 42 && changes[14] == 29, "reject without edits");
                Expect(Bind(8, 45) == null && map[20] == 57 && map[19] == 45, "alternate 20 and hidden 19");
                Expect(Bind(5, 29) == null && Bind(7, 54) == null && map[14] == 44 && map[18] == 44, "item change and hidden 18");
                Apply();
                Frame(Key.RightShift);
                Expect(DriveInput.ChangePressed() && DriveInput.Read() == KartKeys.None, "item change");
                Frame(Key.Z);
                Expect(!DriveInput.ChangePressed() && DriveInput.Read() == KartKeys.Drift, "old item key moved to drift");
                var pad = InputSystem.AddDevice<Gamepad>();
                InputSystem.QueueStateEvent(pad, new GamepadState(GamepadButton.LeftShoulder));
                Frame();
                Expect(pad.leftShoulder.isPressed && !DriveInput.ChangePressed(), "gamepad unaffected");
                DriveInput.TouchChange = true;
                Expect(DriveInput.ChangePressed() && !DriveInput.ChangePressed(), "touch change remains one-shot");
                map[15] = map[14];
                Expect(Bind(4, map[14]) == "alreadyUsedKey" && map[4] == 42, "ambiguous alternate");
                Debug.Log($"KartSim keyboard bindings - {checks} checks passed");
            }
            finally { fixture.GetType().GetMethod("TearDown").Invoke(fixture, null); }
        }
    }
}
