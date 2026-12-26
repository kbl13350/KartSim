#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// Development builds only: goes with a new account (or -dev-account, a file with name and password) into a room, races there as a player would, and quits.
    /// -dev-race "address host|join room players channel track", -dev-drive route, drift (through the bends), meet (into an opponent that comes near) or a file with one key mask per tick (none: stands still),
    /// -dev-out folder for pictures at -dev-shots (seconds after GO), result.txt, and track.csv with every tick's places of all karts.
    /// -dev-rounds races one after another, -dev-leave seconds after GO leaves by the leaving page,
    /// -dev-show "slot:item;slot:item,…" for the seats, whatever they wear, -dev-pet shows the own flying pet, -dev-lose loses the race's server then, -dev-fail 1 cannot load,
    /// -dev-wait seconds more until it has loaded, -dev-reset seconds after GO presses the reset key. -dev-fx: any of log (effects.csv: what each kart's effects are told, whenever that changes),
    /// boost (all others boost all the time), blur (that option is on), measure (3 s with the effects and 3 s without them, in turns, and what a frame costs each way).
    /// </summary>
    static class DevRace
    {
        static string Value(string name)
        {
            var arguments = Environment.GetCommandLineArgs();
            int at = Array.IndexOf(arguments, name);
            return at >= 0 && at + 1 < arguments.Length ? arguments[at + 1] : null;
        }

        static void Log(string text) => Debug.LogFormat(LogType.Log, LogOption.NoStacktrace, null, "Dev race: {0}", text);

        static async Awaitable Until(Func<bool> met, string what, float seconds)
        {
            for (float end = Time.realtimeSinceStartup + seconds; !met();)
            {
                if (Time.realtimeSinceStartup > end) throw new Exception("waited in vain for " + what);
                await Awaitable.NextFrameAsync();
            }
        }

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static async void Run()
        {
            if (Value("-dev-race") is not { } how) return;
            DriveInput.ForceTouch = Array.IndexOf(Environment.GetCommandLineArgs(), "-dev-touch") >= 0;
            var part = how.Split(' ');
            var (address, host, room, players, channel, track) = (part[0], part[1] == "host", part[2], int.Parse(part[3]), part[4], part[5]);
            string folder = Value("-dev-out");
            Server.Place = $"dev{System.Diagnostics.Process.GetCurrentProcess().Id}";
            PlayerPrefs.SetString(Server.Place + ".address", "http://" + address);  // for downloads
            Application.runInBackground = true;
            Directory.CreateDirectory(folder);
            var lobby = Parts.Lobby;
            string over = null;
            var toRoom = Parts.BackToRoom;
            Parts.BackToRoom = reason => { over = reason ?? "all well"; toRoom?.Invoke(reason); };
            lobby.Said += (text, trouble) => Log($"told{(trouble ? " (trouble)" : "")}: {text}");
            if (Array.IndexOf(Environment.GetCommandLineArgs(), "-dev-pet") >= 0) RiderWear.PetInRace = true;
            // Comes before the race looks at them.
            if (Value("-dev-show") is { } show)
                lobby.RaceStarting += link =>
                {
                    var kits = show.Split(',').Select(kit => kit.Split(';').Select(worn => worn.Split(':').Select(int.Parse).ToArray()).ToArray()).ToArray();
                    foreach (var member in link.Room.race.roster)
                        foreach (var worn in kits[member.slot % kits.Length]) member.equipment.itemIds[worn[0]] = worn[1];
                };
            lobby.RaceStarting += link => link.Over += reason => Log("the link is over: " + (reason ?? "all well"));
            var ticks = new StringBuilder();
            bool blurs = (Value("-dev-fx") ?? "").Contains("blur");
            MultiRace.DevTick = (race, at) => { KartDriving.Blur |= blurs; Note(ticks, race, at); };
            MultiRace.DevKeys = Driver(Value("-dev-drive"));
            MultiRace.DevFail = Value("-dev-fail") != null;
            MultiRace.DevWait = float.Parse(Value("-dev-wait") ?? "0", CultureInfo.InvariantCulture);
            string effects = Value("-dev-fx") ?? "";
            (logs, boosts, measures) = (effects.Contains("log"), effects.Contains("boost"), effects.Contains("measure"));
            var game = UnityEngine.Object.FindAnyObjectByType<RaceGame>();
            int code = 0;
            try
            {
                await Until(() => game.DevAtHome || game.DevAtTitle, "the title", 60);
                string name = "r" + Guid.NewGuid().ToString("N").Substring(0, 11);
                // The account and the room page a player has.
                const BindingFlags Own = BindingFlags.NonPublic | BindingFlags.Instance;
                var pages = game.DevOnlinePages;
                var server = (Server)typeof(OnlinePages).GetField("server", Own).GetValue(pages);
                if (Value("-dev-account") is { } login)  // a file with the name and the password of an account that is there already
                {
                    var lines = File.ReadAllLines(login);
                    await server.DevGo(address).Enter(name = lines[0], lines[1]);
                }
                else
                {
                    await server.DevGo(address).Enter(name, Guid.NewGuid().ToString("N"), name);
                    await server.TakeStarter(2, 6, 4);
                }
                await server.LoadOwned();
                await Until(() => !UnityEngine.Object.FindAnyObjectByType<Startup>(), "the end of the first screen", 60);
                Music.Open(server.Address);
                PageSounds.Open();
                await lobby.Open(server.Address, server.Token, name, server.Worn);
                if (host)
                {
                    await lobby.Create(new JObject { ["name"] = room, ["channelName"] = channel, ["capacity"] = 8, ["password"] = "" });
                    if (track != "-") await Ask(lobby, "track", new JObject { ["trackId"] = track });
                }
                else await Join(lobby, room, channel);
                typeof(OnlinePages).GetMethod("OpenRooms", Own).Invoke(pages, new object[] { "speedCustom" });
                Log($"in room {lobby.Room.name} as slot {lobby.Room.members.First(member => member.playerId == lobby.PlayerId).slot}");
                for (int round = 1, rounds = int.Parse(Value("-dev-rounds") ?? "1"); round <= rounds; round++)
                {
                    over = null;
                    if (host)
                    {
                        await Until(() => lobby.Room.members.Length >= players && lobby.Room.members.All(member => member.ready || member.playerId == lobby.Room.hostId), "the others", 100);
                        await Ask(lobby, "start");
                    }
                    else await Ask(lobby, "ready", new JObject { ["ready"] = true });
                    await One(folder, round);
                    await Until(() => over != null, "the way back", 40);
                    Log("back in the room: " + over);
                    for (int i = 0; i < 20; i++) await Awaitable.NextFrameAsync();
                    await Picture(Path.Combine(folder, $"after{round}.png"));
                    if (round < rounds) await Until(() => lobby.Room?.phase == "open", "the open room", 40);
                }
            }
            catch (Exception error) { Debug.LogException(error); await Picture(Path.Combine(folder, "failed.png")); code = 1; }
            File.WriteAllText(Path.Combine(folder, "track.csv"), ticks.ToString());
            lobby.Close();
            DevOnline.Forget();
            await Awaitable.WaitForSecondsAsync(0.3f);
            Application.Quit(code);
        }

        /// <summary>Again when somebody else changed the room in the same moment.</summary>
        static async Awaitable Ask(ILobby lobby, string type, JObject fields = null)
        {
            for (int tries = 0; ; tries++)
                try { await lobby.Command(type, fields); return; }
                catch (LobbyException refused) when (refused.Message == "STALE_REVISION" && tries < 10) { await Awaitable.WaitForSecondsAsync(0.2f); }
        }

        static async Awaitable Join(ILobby lobby, string room, string channel)
        {
            for (float end = Time.realtimeSinceStartup + 60; ;)
            {
                try
                {
                    var (rooms, _) = await lobby.List(channel.StartsWith("item") ? "item" : "ordinary", 0);
                    if (rooms.FirstOrDefault(line => line.name == room) is { } line)
                    {
                        await lobby.Join(line.roomId, "");
                        return;
                    }
                }
                catch (LobbyException slow) { Log("the room list: " + slow.Message); }
                if (Time.realtimeSinceStartup > end) throw new Exception("no room " + room);
                await Awaitable.WaitForSecondsAsync(1);
            }
        }

        static async Awaitable Picture(string file)
        {
            await Awaitable.EndOfFrameAsync();
            ScreenCapture.CaptureScreenshot(file);
            await Awaitable.NextFrameAsync();
            await Awaitable.NextFrameAsync();
        }

        static async Awaitable One(string folder, int round)
        {
            var shots = (Value("-dev-shots") ?? "").Split(',', StringSplitOptions.RemoveEmptyEntries).Select(text => float.Parse(text, CultureInfo.InvariantCulture)).ToList();
            await Until(() => MultiRace.DevCurrent, "the race", 100);
            var race = MultiRace.DevCurrent;
            float begun = Time.realtimeSinceStartup;
            (told, costs) = (new(), new[] { new List<double[]>(), new List<double[]>() });
            var seen = new StringBuilder();
            await Awaitable.NextFrameAsync();
            await Picture(Path.Combine(folder, $"loading{round}.png"));
            await Until(() => !race || race.DevRunning, "the loading", 60);
            if (!race) return;
            Log($"loaded after {Time.realtimeSinceStartup - begun:0.00} s, clock {race.DevClock:0.0}, round trip {race.Link.RoundTripMs:0.0} ms, {race.Racers.Count} racers");
            var frames = new List<float>();
            var slow = new List<string>();
            var cleaned = new List<float>();
            int collected = GC.CollectionCount(0);
            float leave = float.Parse(Value("-dev-leave") ?? "0", CultureInfo.InvariantCulture), lose = float.Parse(Value("-dev-lose") ?? "0", CultureInfo.InvariantCulture), reset = float.Parse(Value("-dev-reset") ?? "0", CultureInfo.InvariantCulture), results = 0, resultsAt = 0;
            RaceState last = default;
            while (race)
            {
                await Awaitable.EndOfFrameAsync();
                if (!race) break;
                last = race.DevRaceState;
                if (logs) Look(race, seen);
                if (measures) Measure(race);
                if (race.RaceMs > 0 && !Shooting)
                {
                    float ms = Time.unscaledDeltaTime * 1000;
                    frames.Add(ms);
                    if (GC.CollectionCount(0) > collected) cleaned.Add(ms);
                    if (ms > 40) slow.Add($"{race.RaceMs / 1000.0:0.0}s:{ms:0}{(GC.CollectionCount(0) > collected ? "gc" : "")}");
                }
                (Shooting, collected) = (false, GC.CollectionCount(0));
                if (shots.Count > 0 && race.RaceMs / 1000 >= shots[0])
                {
                    ScreenCapture.CaptureScreenshot(Path.Combine(folder, $"shot{round}-{shots[0]:000.0}.png"));
                    shots.RemoveAt(0);
                    Shooting = true;
                }
                if (reset > 0 && race.RaceMs > reset * 1000) { reset = 0; race.DevAskReset(); }
                if (leave > 0 && race.RaceMs > leave * 1000) { leave = 0; race.DevAskToLeave(); await Picture(Path.Combine(folder, "leave.png")); race.DevLeave(); }
                if (lose > 0 && race && race.RaceMs > lose * 1000) { lose = 0; ((System.Net.WebSockets.WebSocket)Hidden(Hidden(Parts.Lobby, "node"), "socket")).Abort(); }
                if (race && race.Race.results.Length > 0 && results == 0) results = Time.realtimeSinceStartup;
                if (race && results > 0 && last.phase == 5 && Time.realtimeSinceStartup > results + 5) { results = float.MaxValue; resultsAt = Time.realtimeSinceStartup; await Picture(Path.Combine(folder, $"results{round}.png")); if (race) race.DevAct(12); }
                if (race && resultsAt > 0 && Time.realtimeSinceStartup > resultsAt + 4) { resultsAt = 0; await Picture(Path.Combine(folder, $"results{round}-later.png")); }
                if (race) moved = race.DevMoved;
                if (race) order = string.Join(" ", race.Racers.Select(racer => $"{racer.rank}:{(racer.own ? "own" : racer.member.name)}:{racer.distance:0}:{racer.finishMs}{(racer.departed ? ":gone" : "")}"));
            }
            if (logs) File.WriteAllText(Path.Combine(folder, "effects.csv"), seen.ToString());
            if (measures) Log($"ms (median/mean/99 %) with effects, {Costs(costs[1])}; without, {Costs(costs[0])}");
            foreach (var effects in taken.Values) effects.Dispose();
            taken.Clear();
            frames.Sort();
            float Share(double part) => frames.Count == 0 ? 0 : frames[(int)((frames.Count - 1) * part)];
            File.AppendAllText(Path.Combine(folder, "result.txt"), $"round={round} finished={last.finished} finishMs={last.finishMs} lap={last.lap}/{last.laps} hits={hits} boosters={last.boosterCount} best={last.bestLapMs} "
                + $"team={last.teamGauge:0.00} frames={frames.Count} median={Share(0.5):0.0} p99={Share(0.99):0.0} worst={Share(1):0.0} slow={string.Join(",", slow.Take(20))} gcs={cleaned.Count} ({string.Join(" ", cleaned.OrderByDescending(ms => ms).Take(5).Select(ms => $"{ms:0.0}"))}) heap={GC.GetTotalMemory(false) >> 20}MB clock moved={moved:0.0} order={order}\n");
        }

        static bool logs, boosts, measures;
        static Dictionary<string, string> told;
        static List<double[]>[] costs;
        static readonly FieldInfo shownEffects = typeof(KartView).GetField("effects", BindingFlags.NonPublic | BindingFlags.Instance);
        static readonly Dictionary<KartView, KartEffects> taken = new();
        static readonly FrameTiming[] timing = new FrameTiming[1];

        static void Look(MultiRace race, StringBuilder to)
        {
            if (race.RaceMs < 200)
            {
                var (kart, camera) = (race.DevState, race.Camera);
                string Of(Vector3 at) => FormattableString.Invariant($"{Vector3.Dot(at, kart.right):0.0000},{Vector3.Dot(at, kart.up):0.0000},{Vector3.Dot(at, kart.forward):0.0000}");
                to.Append(FormattableString.Invariant($"camera,{race.RaceMs:0.0},{Of(camera.transform.position - kart.position)},{Of(camera.transform.forward)},{camera.fieldOfView:0.000},{camera.nearClipPlane},{camera.farClipPlane}\n"));
            }
            foreach (var (racer, view) in race.DevViews)
            {
                if (!view || view.Effects is not { } effects) continue;
                var state = effects.Last;
                string now = $"{state.physicsState},{state.dualBoosterMode},{(effects.DualTeam == true ? 1 : 0)},{state.exceedActive},{state.chargerActive},{(effects.Draft ? 1 : 0)},{(effects.DraftBurst ? 1 : 0)},{(effects.MagnetHidden ? 1 : 0)},{(view.gameObject.activeSelf ? 1 : 0)}";
                if (told.TryGetValue(racer.member.playerId, out string before) && before == now) continue;
                told[racer.member.playerId] = now;
                to.Append($"{race.RaceMs:0},{racer.member.slot},{now}\n");
            }
        }

        static void Measure(MultiRace race)
        {
            FrameTimingManager.CaptureFrameTimings();
            double ms = race.RaceMs;
            bool with = ms < 3000 || (long)ms / 3000 % 2 == 0;
            foreach (var (_, view) in race.DevViews)
            {
                if (with && taken.Remove(view, out var effects)) shownEffects.SetValue(view, effects);
                if (with || view.Effects == null) continue;
                (taken[view] = view.Effects).Reset();
                shownEffects.SetValue(view, null);
            }
            // The numbers come some frames later.
            if (ms > 3000 && ms % 3000 > 400 && race.DevRaceState.phase == 2 && FrameTimingManager.GetLatestTimings(1, timing) > 0)
                costs[with ? 1 : 0].Add(new[] { timing[0].cpuMainThreadFrameTime, timing[0].cpuRenderThreadFrameTime, timing[0].gpuFrameTime });
        }

        static string Costs(List<double[]> all)
        {
            string One(int part) { var row = all.Select(one => one[part]).OrderBy(ms => ms).ToArray(); return row.Length == 0 ? "-" : $"{row[row.Length / 2]:0.00}/{row.Average():0.00}/{row[(int)((row.Length - 1) * 0.99)]:0.00}"; }
            return $"{all.Count} frames: main {One(0)} render {One(1)} gpu {One(2)}";
        }

        static object Hidden(object of, string name) => of.GetType().GetField(name, System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance).GetValue(of);
        static bool Shooting;
        static double moved;
        static string order = "";
        static int hits;

        static void Note(StringBuilder to, MultiRace race, double at)
        {
            if (race.DevRaceState.kartHits != 0) hits++;
            if (boosts)
                foreach (var kart in race.DevFleet.Karts)
                    if (kart.Frame is { } frame)
                    {
                        // A booster, the dual one, the team's and the team's dual one, 3 s each; a kart opens for the dual one half of the time before.
                        int ms = Mathf.Max(0, (int)race.RaceMs), kind = ms / 3000 % 4;
                        frame.physicsState = frame.boosterState = new[] { 3, 10, 4, 10 }[kind];
                        (frame.dualMode, frame.dualTeam, frame.chargerActive, frame.instantAcceleration) = (kind % 2 == 1 ? 3 : ms % 3000 / 1500, kind > 1, true, true);
                        kart.Frame = frame;
                    }
            string Of(float value) => value.ToString("0.###", CultureInfo.InvariantCulture);
            string Place(Vector3 p, Quaternion turn) { var f = turn * Vector3.forward; return $"{Of(p.x)},{Of(p.y)},{Of(p.z)},{Of(f.x)},{Of(f.y)},{Of(f.z)}"; }
            var state = race.DevState;
            to.Append($"{(at + race.DevClock).ToString("0.0", CultureInfo.InvariantCulture)},{race.Link.Slot},{Place(state.position, state.Rotation)}");
            foreach (var kart in race.DevFleet.Karts)
                if (kart.HasPose) to.Append($",{kart.slot},{Place(kart.Pose.position.Web.Unity, kart.Pose.rotation.Unity)}");
            to.Append($"|{race.DevRaceState.raceMs},{race.DevRaceState.phase},{state.physicsState},{Of(state.speedKmh)},{race.DevRaceState.resetPhase},{Of(race.DevRaceState.teamGauge)},{race.Own.rank},{race.DevRaceState.boosterCount},{race.DevRaceState.kartHits},{Of(race.DevRaceState.kartHitStrength)},{state.collisionSequence},{Of(state.collisionStrength)}\n");
        }

        static Func<MultiRace, double, KartKeys> Driver(string how)
        {
            if (how == null) return (_, _) => KartKeys.None;
            if (how is not ("route" or "drift" or "meet" or "hunt" or "bait"))
            {
                var keys = File.ReadAllLines(how).Select(line => (KartKeys)uint.Parse(line)).ToArray();
                return (race, _) => race.DevRaceState.phase == 2 || race.DevRaceState.raceMs >= -16 && race.DevRaceState.phase == 1
                    ? keys[Mathf.Clamp((race.DevRaceState.raceMs + 16) / 16, 0, keys.Length - 1)] : KartKeys.None;
            }
            // Along the middle of the road, as well as a line can be followed without looking ahead for more.
            double slowSince = 0, backUntil = 0, roundUntil = 0, touched = double.NegativeInfinity;
            int stuck = 0;
            return (race, at) =>
            {
                var now = race.DevRaceState;
                if (now.phase == 0 || now.phase == 1 && now.raceMs < -40) return KartKeys.None;
                var keys = KartKeys.Forward;
                var state = race.DevState;
                if (now.phase != 2 || state.speedKmh > 15) slowSince = at;
                // Something in the way: back, then past it on the left, on the right, and the third time from the middle of the road.
                else if (how == "bait" && at - slowSince > 2500) { slowSince = at; race.DevAskReset(); }
                else if (how is "route" or "drift" or "meet" && at - slowSince > 1500)
                {
                    slowSince = at + 1000;
                    if (++stuck % 3 != 0) (backUntil, roundUntil) = (at + 1000, at + 3000); else race.DevAskReset();
                }
                if (how == "bait")  // stands until somebody touches it, then drives over the edge
                {
                    if (now.kartHits != 0) touched = at;
                    return at - touched < 5000 ? KartKeys.Forward : KartKeys.None;
                }
                if (how == "hunt")
                {
                    // What stands in the way is left backwards.
                    if (at < backUntil) return KartKeys.Reverse | KartKeys.Left;
                    if (now.phase == 2 && at - slowSince > 1200) { (slowSince, backUntil) = (at + 1500, at + 1500); return KartKeys.Reverse; }
                    float turn = race.DevAim() ?? 20;
                    if (race.Race.rules?.arena != null && state.speedKmh > 60) keys = KartKeys.None;
                    return keys | (turn > 5 ? KartKeys.Right : turn < -5 ? KartKeys.Left : KartKeys.None);
                }
                if (at < backUntil) return KartKeys.Reverse;
                if (race.DevPhysics.RouteAhead(8 + state.speedKmh / 8) is not { } aim) return keys;
                float angle = Vector3.SignedAngle(Vector3.ProjectOnPlane(state.forward, Vector3.up), Vector3.ProjectOnPlane(aim - state.position, Vector3.up), Vector3.up);
                if (how == "meet" && race.DevNear() < 60 && race.DevAim() is { } other && Mathf.Abs(other) < 60) angle = other;  // into who comes the other way
                if (at < roundUntil) angle += stuck % 3 == 1 ? -40 : 40;
                if (angle > 4) keys |= KartKeys.Right;
                if (angle < -4) keys |= KartKeys.Left;
                if (how == "drift" && Mathf.Abs(angle) > 18 && state.speedKmh > 90) keys |= KartKeys.Drift;
                else if (Mathf.Abs(angle) > 38 && state.speedKmh > 110 || Mathf.Abs(angle) > 70 && state.speedKmh > 50) keys &= ~KartKeys.Forward;
                if (Mathf.Abs(angle) < 6 && state.boosterSlots > 0 && state.physicsState == 0 && (long)at / 200 % 2 == 0) keys |= KartKeys.Boost;
                return keys;
            };
        }
    }
}
#endif
