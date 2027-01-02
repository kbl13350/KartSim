#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.InputSystem.LowLevel;

namespace KartClient
{
    /// <summary>
    /// Development builds only: drives the race with recorded keys and takes pictures, then quits.
    /// KartClient -dev-keys keys.txt -dev-out folder -dev-shots 1,5,20.   keys.txt holds one key mask per tick.
    /// Add -dev-ai-v1 for masks exported from an AI v1 run. -dev-keyboard always drives as a player.
    /// -dev-physics-version 1|2 selects physics for the key masks. Untagged masks default to 1.
    /// -dev-early ms presses forward so long before GO; the log tells the first two seconds.
    /// -dev-small ms (with -dev-touch) lets the kart drive by itself and presses the small boost button so long before GO; 0: never.
    /// -dev-worn slot:item,… is worn besides, the pet in the race too.
    /// -dev-ghost seconds,… starts once more without keys and takes pictures of the ghost of that race; -dev-ghost-kart number puts it on another kart.
    /// </summary>
    static class DevReplay
    {
        internal static async void Run()
        {
            var arguments = Environment.GetCommandLineArgs();
            string Value(string name) { int at = Array.IndexOf(arguments, name); return at >= 0 && at + 1 < arguments.Length ? arguments[at + 1] : null; }
            if (Value("-dev-keys") is not { } file) return;
            var keys = File.ReadAllLines(file).Select(line => (KartKeys)uint.Parse(line)).ToArray();
            string folder = Value("-dev-out");
            Server.Place = $"dev{System.Diagnostics.Process.GetCurrentProcess().Id}";  // never the player's own login
            foreach (string key in new[] { ".address", ".token" }) PlayerPrefs.DeleteKey(Server.Place + key);  // of an earlier test with the same number
            // The test's own server: for downloads without a login, or the one that -dev-online names.
            if ((Value("-dev-address") ?? Value("-dev-online")?.Split(' ').FirstOrDefault(part => part.Contains(':') && char.IsDigit(part[^1]))) is { } address)
                PlayerPrefs.SetString(Server.Place + ".address", address.Contains("://") ? address : "http://" + address);
            if (Value("-dev-worn") is { } worn)
            {
                OnlinePages.DevOutfit = new Outfit(1587, 2, 0, 1, worn.Split(',').Select(one => one.Split(':')).ToDictionary(one => int.Parse(one[0]), one => int.Parse(one[1])));
                RiderWear.PetInRace = true;
            }
            var shots = (Value("-dev-shots") ?? "").Split(',', StringSplitOptions.RemoveEmptyEntries).Select(float.Parse).ToList();
            var game = UnityEngine.Object.FindAnyObjectByType<RaceGame>();
            // -dev-keyboard sends the keys through the keyboard device instead, as a player's would arrive.
            bool keyboard = Array.IndexOf(arguments, "-dev-keyboard") >= 0;
            if (!keyboard)
            {
                const KartKeys aiV1 = (KartKeys)(1u << 31); // KC_AI_V1 in kart_client.h
                var mode = Array.IndexOf(arguments, "-dev-ai-v1") >= 0 ? aiV1 : KartKeys.None;
                game.DevKeys = tick => (tick < keys.Length ? keys[tick] : KartKeys.None) | mode;
                game.DevRecording = (game.DevKeys, int.Parse(Value("-dev-physics-version") ?? "1"));
            }
            else InputSystem.settings.backgroundBehavior = InputSettings.BackgroundBehavior.IgnoreFocus;
            float limit = float.Parse(Value("-dev-seconds") ?? "200");
            Application.runInBackground = true;
            OnlinePages.DevGuest = Value("-dev-online") == null;
            Time.captureFramerate = DevSound.Wanted || Value("-dev-sound-wav") != null ? 0 : 60;  // a recording of the sound needs the real time
            // -dev-touch shows the phone's buttons; the pictures of the other screens are taken in passing.
            if (Value("-dev-safe")?.Split(',') is { Length: 4 } part)
            {
                float[] at = Array.ConvertAll(part, number => float.Parse(number, System.Globalization.CultureInfo.InvariantCulture));
                RaceHud.DevSafe = new Rect(at[0], at[1], at[2], at[3]);
            }
            bool touch = DriveInput.ForceTouch = Array.IndexOf(arguments, "-dev-touch") >= 0;
            async Awaitable Picture(string name)
            {
                await Awaitable.EndOfFrameAsync();
                ScreenCapture.CaptureScreenshot(Path.Combine(folder, name));
                for (int i = 0; i < 4; i++) await Awaitable.NextFrameAsync();
            }
            for (int i = 0; i < 2; i++) await Awaitable.NextFrameAsync();
            await Picture("loading.png");
            while (!game.DevAtHome && !game.DevAtTitle) await Awaitable.NextFrameAsync();
            for (int i = 0; i < 5; i++) await Awaitable.NextFrameAsync();
            await Picture("home.png");
            if (Value("-dev-online") is { } account)
            {
                game.DevSettle = true;
                try { await DevOnline.Run(account, Picture, game); }
                catch (Exception error) { Debug.LogException(error); await Picture("failed.png"); DevOnline.Forget(); Application.Quit(1); return; }
                if (WebUi.Wanted || account.StartsWith("steps ")) { DevOnline.Forget(); Application.Quit(); return; }
            }
            // -dev-look "track,seconds …" only looks at tracks: a picture of each start screen and some seconds into its race.
            if (Value("-dev-look") is { } looks)
            {
                foreach (string look in looks.Split(' '))
                {
                    var one = look.Split(',');
                    float begun = Time.realtimeSinceStartup;
                    game.DevRace(one[0], int.Parse(one[2]));
                    while (game.DevTrack != one[0] || !game.DevRacing) await Awaitable.NextFrameAsync();
                    Debug.Log($"Dev look: {one[0]} kart {one[2]} after {Time.realtimeSinceStartup - begun:0.00} s");
                    for (float end = Time.time + 3 + KartReady.Seconds + float.Parse(one[1]); Time.time < end;) await Awaitable.NextFrameAsync();
                    await Picture($"look-{one[0]}-{one[2]}.png");
                }
                Application.Quit();
                return;
            }
            if (Value("-dev-early") is { } before) game.DevEarly = int.Parse(before);
            bool alone = Value("-dev-small") != null;
            if (int.TryParse(Value("-dev-small"), out int press) && press > 0) game.DevSmall = press;
            int told = -500;
            game.DevStart();
            bool pausedOnce = false;
            float started = 0, wall = Time.realtimeSinceStartup;
            int frames = 0;
            while (Time.time < limit)
            {
                await Awaitable.EndOfFrameAsync();
                frames++;
                QualitySettings.vSyncCount = 0;
                var state = game.DevState;
                if (state.laps == 0) continue;
                if ((game.DevEarly != null || alone) && state.raceMs >= told + 500 && told < 2000)
                {
                    told += 500;
                    Debug.Log($"Dev early: {Value("-dev-early") ?? Value("-dev-small")} ms before GO, after {state.raceMs} ms {state.speedKmh:0.0} km/h, motion {state.physicsState}, at {state.lapDistance:0.00}");
                }
                if (keyboard) Press(keys[Mathf.Min(state.raceMs / 16, keys.Length - 1)]);
                if (started == 0) started = Time.time + (KartReady.Here ? KartReady.Seconds : 0);  // shots count from "3"
                if (!alone) DriveInput.TouchForward = false;  // the recording has its own
                if (touch && !pausedOnce && state.raceMs > 1000)
                {
                    pausedOnce = true;
                    game.DevPause(true);
                    await Picture("pause.png");
                    game.DevPause(false);
                }
                if (shots.Count > 0 && Time.time - started >= shots[0])
                {
                    ScreenCapture.CaptureScreenshot(Path.Combine(folder, $"shot-{shots[0]:000.0}.png"));
                    shots.RemoveAt(0);
                }
                if (state.done == 0) continue;
                for (int i = 0; i < 30; i++) await Awaitable.NextFrameAsync();
                await Picture("complete.png");
                for (int i = 0; i < (touch ? 120 : 200); i++) await Awaitable.NextFrameAsync();
                ScreenCapture.CaptureScreenshot(Path.Combine(folder, "result.png"));
                for (int i = 0; i < 10; i++) await Awaitable.NextFrameAsync();
                break;
            }
            var last = game.DevState;
            File.WriteAllText(Path.Combine(folder, "result.txt"), $"done={last.done} finishMs={last.finishMs} raceMs={last.raceMs} rescues={last.rescues} "
                + $"speed={last.speedKmh:0} lap={last.lap} section={last.section} boosters={last.boosterSlots} "
                + $"frames={frames} msPerFrame={(Time.realtimeSinceStartup - wall) * 1000 / frames:0.00}\n");
            if (Value("-dev-ghost") is { } moments)
            {
                game.DevRecording = default;
                game.DevKeys = _ => KartKeys.None;
                SoloGhost.Keep(game.DevTrack, SoloGhost.Driven(game.DevTrack, SoloMode.Standard, last.finishMs,
                    Value("-dev-ghost-kart") is { } other ? game.DevOnlinePages.Outfit.With(Server.KartSlot, int.Parse(other)) : game.DevOnlinePages.Outfit, "Ghost", 0));
                game.DevRace(game.DevTrack, 1026);
                while (RaceHud.Ghosts.Length == 0 || game.DevState.done != 0 || !game.DevRacing) await Awaitable.NextFrameAsync();
                foreach (string moment in moments.Split(','))
                {
                    while (game.DevState.raceMs < float.Parse(moment) * 1000) await Awaitable.NextFrameAsync();
                    await Picture($"ghost-{moment}.png");
                }
            }
            DevOnline.Forget();
            Application.Quit();
        }

        static void Press(KartKeys keys)
        {
            var state = new KeyboardState();
            foreach (var (bit, key) in new[] { (KartKeys.Forward, Key.UpArrow), (KartKeys.Reverse, Key.DownArrow), (KartKeys.Left, Key.LeftArrow),
                (KartKeys.Right, Key.RightArrow), (KartKeys.Drift, Key.LeftShift), (KartKeys.Boost, WebUi.Wanted ? Key.LeftCtrl : Key.Space), (KartKeys.Exceed, Key.X) })
                if ((keys & bit) != 0) state.Set(key, true);
            InputSystem.QueueStateEvent(Keyboard.current, state);
        }
    }
}
#endif
