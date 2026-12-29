using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.InputSystem.Controls;

namespace KartClient
{
    /// <summary>
    /// What the window 设置 of the desktop pages keeps, by the web client's names and with its defaults (solo.json). Keys are
    /// the numbers of its key list: scan codes of the keyboard, buttons of the gamepad, and from 64 the two ends of each stick's axis.
    /// </summary>
    public sealed class GameOptions
    {
        internal static string Place => Server.Place + ".options";
        public Dictionary<string, bool> on = new();
        public Dictionary<string, float> volume = new();
        public Dictionary<int, int> keyMap = new(), gamepadMap = new();
        public string music = "", version = "国服";
        public int speed = 7;

        static GameOptions current;
        static Dictionary<int, Key> keys;

        public static GameOptions Current
        {
            get
            {
                if (current != null) return current;
                current = Solo.Data.settings.defaults.Copy();
                if (PlayerPrefs.HasKey(Place)) JsonConvert.PopulateObject(PlayerPrefs.GetString(Place), current);
                return current;
            }
        }

        public GameOptions Copy() => JsonConvert.DeserializeObject<GameOptions>(JsonConvert.SerializeObject(this));

        public void Keep()
        {
            current = this;
            PlayerPrefs.SetString(Place, JsonConvert.SerializeObject(this));
            PlayerPrefs.Save();
            Kept?.Invoke();
        }

        /// <summary>After other options were chosen.</summary>
        public static Action Kept;

        /// <summary>The kart's shadow and dark lines and the blur of a booster, as they are chosen.</summary>
        public static void Apply(Component kart)
        {
            KartDriving.Blur = Current.on["boostBlur"];
            foreach (var part in kart.GetComponentsInChildren<Renderer>(true))
                if (part.name is "Shadow" or "Outline") part.enabled = Current.on[part.name == "Shadow" ? "shadow" : "toonLine"];
        }

        // ---- keys

        static Dictionary<int, Key> Keys => keys ??= Solo.Data.settings.names.Where(name => name.key != null).ToDictionary(name => name.code, name => Enum.Parse<Key>(name.key));

        /// <summary>What is written on the key of an action.</summary>
        internal static string CapOf(int action) => Current.keyMap.TryGetValue(action, out int code) && Keys.TryGetValue(code, out var key) ? CityHelp.Cap(key) : "—";

        static ButtonControl Button(int code)
        {
            if (Gamepad.current is not { } pad) return null;
            return code switch
            {
                0 => pad.buttonSouth, 1 => pad.buttonEast, 2 => pad.buttonWest, 3 => pad.buttonNorth, 4 => pad.leftShoulder, 5 => pad.rightShoulder, 6 => pad.leftTrigger, 7 => pad.rightTrigger,
                8 => pad.selectButton, 9 => pad.startButton, 10 => pad.leftStickButton, 11 => pad.rightStickButton, 12 => pad.dpad.up, 13 => pad.dpad.down, 14 => pad.dpad.left, 15 => pad.dpad.right,
                64 => pad.leftStick.left, 65 => pad.leftStick.right, 66 => pad.leftStick.up, 67 => pad.leftStick.down, 68 => pad.rightStick.left, 69 => pad.rightStick.right, 70 => pad.rightStick.up, 71 => pad.rightStick.down,
                _ => null,
            };
        }

        /// <summary>The key pressed in this frame by its number, or -1.</summary>
        internal static int PressedKey()
        {
            if (Keyboard.current is not { } board || !board.anyKey.wasPressedThisFrame) return -1;
            foreach (var (code, key) in Keys) if (board[key].wasPressedThisFrame) return code;
            return -1;
        }

        internal static int PressedButton()
        {
            for (int code = 0; code < 72; code++) if (Button(code)?.wasPressedThisFrame == true) return code;
            return -1;
        }

        static bool Held(int action) =>
            Current.keyMap.TryGetValue(action, out int code) && Keys.TryGetValue(code, out var key) && Keyboard.current?[key].isPressed == true
            || Current.gamepadMap.TryGetValue(action, out int button) && Button(button)?.isPressed == true;

        internal static bool KeyStruck(int action) =>
            Current.keyMap.TryGetValue(action, out int code) && Keys.TryGetValue(code, out var key) && Keyboard.current?[key].wasPressedThisFrame == true;

        internal static bool Struck(int action) => KeyStruck(action)
            || Current.gamepadMap.TryGetValue(action, out int button) && Button(button)?.wasPressedThisFrame == true;

        /// <summary>The keys of the race that are held, each action with its second key ten further on.</summary>
        internal static KartKeys Drive()
        {
            var held = KartKeys.None;
            void Add(int action, KartKeys key) { if (Held(action) || Held(action == 8 ? 20 : action + 10)) held |= key; }
            Add(0, KartKeys.Left); Add(1, KartKeys.Right); Add(2, KartKeys.Forward); Add(3, KartKeys.Reverse);
            Add(4, KartKeys.Drift); Add(5, KartKeys.Boost); Add(6, KartKeys.Swap); Add(8, KartKeys.Exceed);
            return held;
        }
    }
}
