#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using Cell = KartBase.Cell;
using Native = KartBase.Native;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// Development builds only: -dev-tour "track,kart track,kart …" drives each track along its route and quits. Wherever the track does something
    /// to the kart (warp, event, trap, reset) it writes a line into the log and pictures into -dev-out.
    /// -dev-tour-seconds how long each (60), -dev-tour-reset at which seconds the reset key is pressed ("8,20"),
    /// -dev-tour-aim "x,y,z x,y,z …" (web coordinates): places beside the route to drive through.
    /// -dev-tour-put "warp0 event0 trap2 …" (with the plugin of tests/tracks/plugin_with_places.cpp): one after the other the kart is put 14 m
    /// before these at 26 m/s, "trap2@5/10" 5 m at 10 m/s.
    /// With -dev-race only the watching: -dev-tour race.
    /// </summary>
    static class DevTrackShow
    {
        static unsafe int kc_route_ahead(IntPtr race, float metres, out Vector3 point, IntPtr direction, IntPtr up)
        {
            point = default;
            fixed (Vector3* pPoint = &point)
                return unchecked((int)Native.Call("kc_route_ahead", race, metres, Cell.Out(pPoint, sizeof(Vector3)), direction, up));
        }
        static int kc_test_place(IntPtr race, int kind, int index, float away, float speed) => unchecked((int)Native.Call("kc_test_place", race, kind, index, away, speed));

        // Milliseconds after the beginning of each kind of thing.
        static readonly int[] warp = { 40, 150, 250, 450, 700, 1500, 2450, 2700, 2950, 3100, 3500, 3900, 4100, 4300, 4450 },
            fairy = { 20, 200, 600, 1200, 2000 }, happened = { 60, 150, 300, 500, 800, 950, 1750, 2000, 2200, 4000 }, reset = { 40, 150, 450, 560, 900, 1300, 1900, 2100 };

        static string folder, track;
        static readonly string[] puts = (Value("-dev-tour-put") ?? "").Split(' ', StringSplitOptions.RemoveEmptyEntries);
        static int put;
        static TrackState before = TrackState.Quiet;
        sealed class Going { public string name; public int[] ages; public float start; public int taken; }
        static readonly List<Going> running = new();
        static int shot;

        static string Value(string name)
        {
            var arguments = Environment.GetCommandLineArgs();
            int at = Array.IndexOf(arguments, name);
            return at >= 0 && at + 1 < arguments.Length ? arguments[at + 1] : null;
        }

        static float Number(string text) => float.Parse(text, CultureInfo.InvariantCulture);
        static void Log(string text) => Debug.LogFormat(LogType.Log, LogOption.NoStacktrace, null, "Dev show: {0}", text);

        internal static async void Run()
        {
            if (Value("-dev-tour") is not { } what) return;
            folder = Value("-dev-out");
            Directory.CreateDirectory(folder);
            if (what == "race")
            {
                track = "race";
                while (true)
                {
                    await Awaitable.EndOfFrameAsync();
                    var race = MultiRace.DevCurrent;
                    if (!race || !race.DevRunning) continue;
                    Put(race.DevPhysics.Handle, race.DevRaceState.raceMs);
                    Watch(race.DevState);
                }
            }
            Server.Place = $"dev{System.Diagnostics.Process.GetCurrentProcess().Id}";
            if (Value("-dev-address") is { } address) PlayerPrefs.SetString(Server.Place + ".address", address);
            Application.runInBackground = true;
            OnlinePages.DevGuest = true;
            Time.captureFramerate = 60;
            (QualitySettings.vSyncCount, Application.targetFrameRate) = (0, -1);  // as fast as it goes
            var game = UnityEngine.Object.FindAnyObjectByType<RaceGame>();
            while (!game.DevAtHome && !game.DevAtTitle) await Awaitable.NextFrameAsync();
            var resets = (Value("-dev-tour-reset") ?? "").Split(',', StringSplitOptions.RemoveEmptyEntries).Select(Number).ToArray();
            var aims = (Value("-dev-tour-aim") ?? "").Split(' ', StringSplitOptions.RemoveEmptyEntries).Select(text => text.Split(',').Select(Number).ToArray()).Select(p => new Vector3(-p[0], p[1], p[2])).ToArray();
            float seconds = Number(Value("-dev-tour-seconds") ?? "60");
            foreach (string one in what.Split(' '))
            {
                track = one.Split(',')[0];
                before = TrackState.Quiet;
                running.Clear();
                float slow = 0, aside = 0, until = 0;
                int pressed = 0, stuck = 0;
                put = 0;
                game.DevKeys = _ =>
                {
                    var state = game.DevState;
                    float now = state.raceMs / 1000f;
                    Put(game.DevPhysics.Handle, state.raceMs);
                    if (state.speedKmh > 12 || game.DevPhysics.Track is { Warping: true } or { trapLeftMs: > 0 } or { resetPhase: > 0 }) slow = now;
                    if (pressed < resets.Length && now >= resets[pressed] || now - slow > 2.5f)
                    {
                        if (now - slow <= 2.5f) pressed++;
                        else (aside, until) = ((stuck++ % 2 == 0 ? 1 : -1) * (4 + stuck * 2), now + 6);  // something stands in the way
                        slow = now;
                        game.DevPhysics.Rescue();
                    }
                    return Drive(game.DevPhysics.Handle, state, aims, now < until ? aside : 0);
                };
                if (Content.Track(track) == null) { Log(track + " is not in the catalogue of this build"); continue; }
                game.DevRace(track, int.Parse(one.Split(',')[1]));
                float limit = Time.realtimeSinceStartup + 60;
                while ((game.DevTrack != track || !game.DevRacing) && Time.realtimeSinceStartup < limit) await Awaitable.NextFrameAsync();
                if (!game.DevRacing) { Log(track + " did not start"); await Picture("failed"); continue; }
                Log($"{track} starts");
                float way = 0;
                var last = game.DevState.position;
                for (float end = Time.time + 3 + seconds; Time.time < end && game.DevState.done == 0;)
                {
                    if (Application.isBatchMode) await Awaitable.NextFrameAsync();
                    else await Awaitable.EndOfFrameAsync();  // there is none without a window
                    way += Vector3.Distance(last, last = game.DevState.position);
                    Watch(game.DevState);
                }
                await Picture("end");
                Log($"{track} ends at {game.DevState.raceMs} ms in lap {game.DevState.lap}, {way:0} m, done {game.DevState.done}, {game.DevPhysics.Track.teleports} teleports, {game.DevPhysics.Track.events} events, {game.DevPhysics.Track.traps} traps, {game.DevState.rescues} resets");
            }
            DevOnline.Forget();
            Application.Quit();
        }

        /// <summary>Every 7.5 seconds the next.</summary>
        static void Put(IntPtr race, int raceMs)
        {
            if (put >= puts.Length || raceMs < 1500 + put * 7500) return;
            var part = puts[put++].Split('@', '/');
            string kind = part[0].TrimEnd("0123456789".ToCharArray());
            float Part(int at, float otherwise) => part.Length > at ? Number(part[at]) : otherwise;
            int done = kc_test_place(race, Array.IndexOf(new[] { "warp", "event", "trap" }, kind), int.Parse(part[0].Substring(kind.Length)), Part(1, 14), Part(2, 26));
            Log($"{track} {raceMs} ms: put before {puts[put - 1]}: {done}");
        }

        /// <summary>The kart finds its way to the finish by itself.</summary>
        internal static void Along(RaceGame game)
        {
            float slow = 0, aside = 0, until = 0;
            int stuck = 0;
            var at = Vector3.zero;
            game.DevKeys = tick =>
            {
                var state = game.DevState;
                float now = state.raceMs / 1000f;
                if (tick == 0) (slow, until, stuck) = (0, 0, 0);
                // Not by its speed: before a post in the road it backs off and comes again.
                if ((state.position - at).sqrMagnitude > 900) (at, slow) = (state.position, now);
                if (now - slow > 3)
                {
                    (aside, until, slow) = ((stuck % 2 == 0 ? 1 : -1) * (4 + stuck++ % 6 * 2), now + 8, now);
                    game.DevPhysics.Rescue();
                }
                FormulaRace.Current?.Boost();
                return Drive(game.DevPhysics.Handle, state, Array.Empty<Vector3>(), now < until ? aside : 0);
            };
        }

        static KartKeys Drive(IntPtr race, in KartState state, Vector3[] aims, float aside)
        {
            var keys = KartKeys.Forward;
            float ahead = 8 + state.speedKmh / 8;
            if (kc_route_ahead(race, ahead, out var point, IntPtr.Zero, IntPtr.Zero) == 0) return keys;
            var aim = new Vector3(-point.x, point.y, point.z) + state.right * aside;
            foreach (var place in aims)
            {
                var way = place - state.position;
                if (way.magnitude < 45 && Vector3.Dot(way.normalized, state.forward) > 0.75f) aim = place;
            }
            float angle = Vector3.SignedAngle(Vector3.ProjectOnPlane(state.forward, Vector3.up), Vector3.ProjectOnPlane(aim - state.position, Vector3.up), Vector3.up);
            if (angle > 4) keys |= KartKeys.Right;
            if (angle < -4) keys |= KartKeys.Left;
            if (Mathf.Abs(angle) > 38 && state.speedKmh > 110) keys &= ~KartKeys.Forward;
            if (Mathf.Abs(angle) < 6 && state.boosterSlots > 0 && state.physicsState == 0 && state.raceMs / 200 % 2 == 0) keys |= KartKeys.Boost;
            return keys;
        }

        /// <summary>At the end of each frame.</summary>
        static void Watch(in KartState kart)
        {
            if (TrackShow.DevCurrent is not { } show) return;
            var now = show.DevState;
            void Begins(string name, int[] ages) => running.Add(new Going { name = $"{track}-{++shot:00}-{name}", ages = ages, start = Time.time });
            var p = kart.position;
            string at = $"{track} {kart.raceMs} ms at {-p.x:0.0} {p.y:0.0} {p.z:0.0}, {kart.speedKmh:0} km/h: ";
            if (now.warpPhase != before.warpPhase) Log(at + $"warp phase {now.warpPhase}, age {now.warpAgeMs}, view {now.warpFov:0.000}");
            if (now.teleports != before.teleports) Log(at + $"teleport {now.teleports}");
            if (now.warpPhase == 1 && before.warpPhase == 0) Begins("warp", warp);
            if (now.teleports != before.teleports && now.warpFairy != 0) Begins("fairy", fairy);
            if (now.events != before.events) { Log(at + $"event {now.lastEvent}, age {now.lastEventAgeMs}"); Begins("event" + now.lastEvent, happened); }
            if (now.traps != before.traps) { Log(at + $"trap {now.lastTrap}, bubble {now.trapLeftMs} ms, kick {now.knockbackLeftMs} ms"); Begins("trap" + now.lastTrap, happened); }
            if (now.resetPhase != before.resetPhase) Log(at + $"reset phase {now.resetPhase}, age {now.resetAgeMs}");
            if (now.resetPhase == 1 && before.resetPhase != 1) Begins("reset", reset);
            before = now;
            foreach (var one in running)
            {
                float age = (Time.time - one.start) * 1000;
                if (one.taken == one.ages.Length || age < one.ages[one.taken]) continue;
                string name = $"{one.name}-{one.ages[one.taken++]:0000}";
                if (!Application.isBatchMode) ScreenCapture.CaptureScreenshot(Path.Combine(folder, name + ".png"));
                var (camera, from) = (Camera.main, Camera.main.transform.position);
                Log($"{name}: age {age:0}, kart {-p.x:0.0} {p.y:0.0} {p.z:0.0}, camera {-from.x:0.00} {from.y:0.00} {from.z:0.00}, angle {camera.fieldOfView:0.00}");
            }
            running.RemoveAll(one => one.taken == one.ages.Length);
        }

        static async Awaitable Picture(string name)
        {
            if (Application.isBatchMode) return;
            await Awaitable.EndOfFrameAsync();
            ScreenCapture.CaptureScreenshot(Path.Combine(folder, $"{track}-{name}.png"));
            for (int i = 0; i < 3; i++) await Awaitable.NextFrameAsync();
        }
    }
}
#endif
