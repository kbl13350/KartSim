// Runs the client wrappers against both engines. Same inputs from the installed packs. No Unity player or server needed.
using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using KartBase;
using KartClient;
using Newtonsoft.Json.Linq;
using UnityEngine;

static class PhysicsUpdate
{
    static byte[] Scene(string folder, string track)
    {
        using var scene = new MemoryStream();
        void Append(string name, string field)
        {
            using var source = File.OpenRead(Path.Combine(folder, name + ".kpk"));
            using var input = new GZipStream(source, CompressionMode.Decompress);
            using var file = new BinaryReader(input);
            if (new string(file.ReadChars(4)) != "KPK1") throw new InvalidDataException(name);
            var blob = JObject.Parse(System.Text.Encoding.UTF8.GetString(file.ReadBytes(file.ReadInt32())))[field];
            Span<byte> skip = stackalloc byte[8192];
            for (int left = (int)blob["at"]; left > 0;)
            {
                int read = file.Read(skip.Slice(0, Math.Min(skip.Length, left)));
                if (read == 0) throw new EndOfStreamException(name);
                left -= read;
            }
            scene.Write(file.ReadBytes((int)blob["bytes"]));
        }
        Append("tracks/" + track, "physicsHead");
        Append("karts/1587", "physicsKart");
        Append("tracks/" + track, "physicsTail");
        return scene.ToArray();
    }

    static string Copy(byte[] scene)
    {
        string path = Path.GetTempFileName();
        File.WriteAllBytes(path, scene);
        return path;
    }

    static PhysicsException ExpectFailure(Action attempt)
    {
        try { attempt(); }
        catch (PhysicsException ex) { return ex; }
        throw new Exception("invalid physics operation succeeded");
    }

    static void CheckLoadFailure()
    {
        // (module (memory 16385)) parses, then exceeds the 1 GiB runtime limit by one
        // Wasm page. The runtime now owns the module, even though loading failed.
        byte[] tooLarge = { 0, 97, 115, 109, 1, 0, 0, 0, 5, 5, 1, 0, 0x81, 0x80, 1 };
        var error = ExpectFailure(() => Native.Open(tooLarge));
        if (!error.Message.Contains("runtime memory limit exceeded")) throw error;
    }

    // Drive the 98.288 s fixture's opening as a player. Use only its pedals,
    // turns and Shift to reach known windows without setting any vehicle state.
    static void CheckTaps(KartPhysics solo, JToken ticks, Action<KartState> keep)
    {
        var actions = new[] { KartKeys.Left, KartKeys.Right, KartKeys.Forward, KartKeys.Reverse, KartKeys.Drift };
        var prefix = new KartKeys[285];
        var held = KartKeys.None;
        for (int i = 0; i < prefix.Length; ++i)
        {
            foreach (var edge in ticks[i]["edges"])
            {
                int index = (int)edge["action"];
                if ((uint)index < actions.Length)
                    held = (bool)edge["down"] ? held | actions[index] : held & ~actions[index];
            }
            prefix[i] = held;
        }
        solo.AutoDualBoost(false);
        KartState Tap(int tick, KartKeys keys, KartKeys tap, bool duringNitro = false)
        {
            solo.Reset();
            for (int i = 0; i < tick; ++i)
                solo.Step(duringNitro && i == 187 ? prefix[i] | KartKeys.Boost : prefix[i]);
            solo.Step(keys, new List<KartKeys> { keys ^ tap });
            var state = solo.State;
            keep(state);
            if (state.raceMs != (tick + 1) * 16 || state.collisionSequence != 0)
                throw new Exception($"bad {tap} trace at {tick * 16} ms");
            return state;
        }
        const KartKeys gas = KartKeys.Forward, right = gas | KartKeys.Right;
        if (Tap(149, gas | KartKeys.Left, gas).physicsState != 2) throw new Exception("lost throttle re-press");
        var nitro = Tap(187, right, KartKeys.Boost);
        if (nitro.physicsState != 3 || nitro.boosterSlots != 0) throw new Exception("lost nitro tap");
        if (Tap(231, right, KartKeys.Boost, duringNitro: true).dualBoosterState != 6)
            throw new Exception("lost manual dual boost tap");
        for (int i = 232; i < 251; ++i) solo.Step(prefix[i]);
        keep(solo.State);
        if (solo.State.physicsState != 10) throw new Exception("manual dual boost did not start");
        if (Tap(285, gas, KartKeys.Exceed).exceedActive != 1) throw new Exception("lost Exceed tap");
    }

    static void CheckTeamBoosters(byte[] scene, Action<KartState> keep)
    {
        using var race = new RacePhysics(Copy(scene), new RaceOptions { team = 1, speed = 7, autoDualBoost = 1 });
        race.Schedule(4000);
        const int normal = ItemIdx.Booster, team = ItemIdx.TeamBooster;
        int tick = 0;
        KartState Advance(RaceEvent until = RaceEvent.None, KartKeys tap = KartKeys.None)
        {
            RaceState frame;
            do
            {
                if (++tick > 3000) throw new Exception($"missing team race event {until}");
                double t = tick * race.TickMs;
                var keys = KartKeys.Forward | tap;
                // After gaining speed, alternate a left drift and driving straight to fill both slots.
                if (tick >= 480 && tick % 120 < 60) keys |= KartKeys.Left | KartKeys.Drift;
                race.Keys(t, keys);
                frame = race.Step(t);
            } while ((frame.events & until) != until);
            var state = race.Kart;
            keep(state);
            return state;
        }
        void Icons(KartState state, int first, int second = -1)
        {
            if (state.BoosterIcon(0) != first || state.BoosterIcon(1) != second || state.BoosterIcon(2) != -1)
                throw new Exception($"wrong speed slot icons at tick {tick}, expected {first}, {second}, -1");
        }

        Icons(Advance(RaceEvent.GaugeFull), normal);
        race.TeamGauge(1);
        for (int ms = 0; ms <= 1200; ms += 16)
        {
            var state = Advance(ms == 0 ? RaceEvent.TeamGaugeFull : RaceEvent.None);
            if (state.speedSlot0 != team || state.speedSlotDisabledMask != (ms < 1000 ? 1 : 0))
                throw new Exception($"wrong team booster or lock at {ms} ms after conversion");
            Icons(state, ms < 1000 && ms / 100 % 2 == 1 ? normal : team);
        }
        Icons(Advance(RaceEvent.GaugeFull), team, normal);
        Icons(Advance(tap: KartKeys.Swap), normal, team);
        Icons(Advance(tap: KartKeys.Boost), team);
    }

    static unsafe byte[] Run(byte[] scene, JObject recording)
    {
        using var trace = new MemoryStream();
        void Keep<T>(T state) where T : unmanaged => trace.Write(new ReadOnlySpan<byte>(&state, sizeof(T)));

        using (var solo = new KartPhysics(Copy(scene)))
        {
            ExpectFailure(() => Native.Open(null));
            if (solo.TickSeconds != 0.016f) throw new Exception("bad tick length");
            if (recording != null)
            {
                var version = recording["physicsVersion"];
                if (version != null && (!(version.Type is JTokenType.Integer or JTokenType.Float) || (double)version is not (1 or 2)))
                    throw new InvalidDataException("physicsVersion must be 1 or 2");
                // Interleave the old 98.288 s run with a live driver on identical input. Both use the same loaded module.
                bool fixture = (int)recording["race"]["raceMs"] == 98288 && ((JArray)recording["ticks"]).Count == 6144;
                using var live = fixture ? new KartPhysics(Copy(scene)) : null;
                live?.AutoDualBoost(false);
                live?.Reset();
                solo.ReplayPhysics((int?)version ?? 1);
                if (Native.Call("kc_set_physics_version", solo.Handle, 3) != 0) throw new Exception("unknown physics accepted");
                solo.AutoDualBoost((bool?)recording["race"]["dualBoostAuto"] ?? true);
                solo.Reset();
                var pairs = new List<int>();
                void Step(KartPhysics driver, JToken tick)
                {
                    pairs.Clear();
                    foreach (var edge in tick["edges"]) { pairs.Add((int)edge["action"]); pairs.Add((bool)edge["down"] ? 1 : 0); }
                    fixed (int* keys = pairs.ToArray())
                        Native.Call("kc_step_events", driver.Handle, Cell.In(keys, 4 * pairs.Count), pairs.Count / 2);
                }
                // First position difference in the reference JS run with original axis order (13.232 s).
                const int firstPosition = 827;
                const float currentY = 29.92308807373047f;
                double* xyz = stackalloc double[3];
                int n = 0;
                foreach (var tick in recording["ticks"])
                {
                    Step(solo, tick);
                    if (live != null && n <= firstPosition) Step(live, tick);
                    Native.Call("kc_get_position64", solo.Handle, Cell.Out(xyz, 24));
                    for (int i = 0; i < 3; i++)
                        if (xyz[i] != (double)tick["state"][i]) throw new Exception($"position differs at tick {n}");
                    Keep(solo.State);
                    n++;
                }
                var end = solo.State;
                if (!end.Finished || end.rescues != 0 || end.finishMs != (int)recording["race"]["raceMs"])
                    throw new Exception($"unexpected result {end.finishMs}, rescues {end.rescues}");
                Console.WriteLine($"{n} matching ticks, {end.finishMs} ms, zero rescues");
                if (fixture)
                {
                    if (live.State.position.y != currentY) throw new Exception("replay changed another driver's physics");
                    solo.Reset();
                    for (int i = 0; i <= firstPosition; ++i) Step(solo, recording["ticks"][i]);
                    if (solo.State.position.y != currentY) throw new Exception("legacy physics survived reset");
                    CheckTaps(solo, recording["ticks"], Keep);
                }
            }
            const KartKeys gas = KartKeys.Forward, shift = KartKeys.Drift;
            solo.Reset();
            solo.Step(KartKeys.None, new List<KartKeys> { gas });
            Keep(solo.State);
            if (solo.State.physicsState != 1 || solo.State.raceMs != 16) throw new Exception("lost GO tap");
            foreach (var turn in new[] { KartKeys.Left, KartKeys.Right })
            {
                var other = turn == KartKeys.Left ? KartKeys.Right : KartKeys.Left;
                solo.Reset();
                for (int i = 0; i < 100; ++i) solo.Step(gas);
                // Whichever direction went down last wins, even when both are
                // still held and the final mask would have lost the order.
                solo.Step(gas | turn | other, new List<KartKeys> { gas | other });
                Keep(solo.State);
                if (solo.State.steering * (turn == KartKeys.Left ? 1 : -1) <= 0)
                    throw new Exception($"lost order of opposite turns, last {turn}");
                solo.Step(gas | shift);
                solo.Step(gas | turn);
                if (solo.State.drifting != 0) throw new Exception($"false Shift overlap, {turn}");

                foreach (bool mission in new[] { false, true })
                {
                    solo.Reset();
                    for (int i = 0; i < 100; ++i) solo.Step(gas);
                    // All keys up before the tyres see a turn must leave the
                    // next drift available. A Shift tap with a held turn counts.
                    solo.Step(gas, new List<KartKeys> { gas | turn, gas | turn | shift, gas | turn });
                    Keep(solo.State);
                    if (solo.State.drifting != 0 || solo.State.raceMs != 1616)
                        throw new Exception($"empty drift, {turn}");
                    var tap = new List<KartKeys> { gas | turn, gas | turn | shift };
                    if (mission)
                    {
                        solo.BeginMission(gas | turn, tap);
                        Native.Call("kc_mission_run", solo.Handle);
                        Native.Call("kc_mission_end", solo.Handle);
                    }
                    else solo.Step(gas | turn, tap);
                    Keep(solo.State);
                    if (solo.State.drifting != 1 || solo.State.raceMs != 1632)
                        throw new Exception($"missed short drift, {turn}, mission={mission}");
                }
            }
            // Keep the original turn and Shift held. Tap the other direction once during
            // drift decay and once after it. Only the player can start the second drift.
            const KartKeys aiV1 = (KartKeys)(1u << 31); // KC_AI_V1
            foreach (var turn in new[] { KartKeys.Left, KartKeys.Right })
            foreach (var mode in new[] { KartKeys.None, aiV1 })
            {
                var counter = turn == KartKeys.Left ? KartKeys.Right : KartKeys.Left;
                solo.Reset();
                solo.Start(new List<int>());
                for (int tick = 0; tick <= 124; tick++)
                {
                    var keys = KartKeys.Forward | mode;
                    if (tick >= 70) keys |= turn;
                    if (tick >= 76) keys |= KartKeys.Drift;
                    if ((tick >= 79 && tick < 82) || tick == 124) keys |= counter;
                    solo.Step(keys);
                    var state = solo.State;
                    Keep(state);
                    if ((tick == 81 && state.drifting == 0) || (tick == 123 && state.drifting != 0) ||
                        (tick == 124 && state.drifting != (mode == aiV1 ? 0 : 1)))
                        throw new Exception($"drift mismatch at {tick}, {turn}, AI v1 = {mode == aiV1}");
                }
            }
            solo.Reset();
            solo.Start(new List<int>());
            for (int i = 0; i < 1200; i++)
            {
                solo.Step(i % 200 < 130 ? KartKeys.Forward : KartKeys.Forward | KartKeys.Left | KartKeys.Drift);
                Keep(solo.State);
                Keep(solo.Track);
                if (solo.Fault != null) throw new Exception(solo.Fault);
            }
            Keep(solo.LapTimes().Length);
        }

        CheckTeamBoosters(scene, Keep);
        using var race = new RacePhysics(Copy(scene), new RaceOptions { items = 1, itemBoosterFactor = 1 });
        race.Schedule(4000);
        for (int i = 1; i <= 680; ++i)
        {
            double t = i * race.TickMs;
            if (i == 300) race.SetItemSlots(new[] { 1, 2 });
            if (i == 310) race.Apply("spin", 300);
            if (i == 420)
                race.Keys(t, KartKeys.Forward | KartKeys.Left, new List<KartKeys> { KartKeys.Forward | KartKeys.Left | KartKeys.Drift });
            else race.Keys(t, KartKeys.Forward);
            Keep(race.Step(t));
            Keep(race.Kart);
            if (i == 300 && (race.Items.slot0 != 1 || race.Items.slot1 != 2 || race.Kart.BoosterIcon(0) != -1))
                throw new Exception("item race slots mixed with speed boosters");
            if (i == 420 && race.Kart.drifting == 0) throw new Exception("lost multiplayer Shift tap");
            Keep(race.Items);
            Keep(race.Distance);
            Keep(race.RouteAhead(4) ?? default(Vector3));
            if (race.Fault != null) throw new Exception(race.Fault);
        }
        return trace.ToArray();
    }

    // Sweep every catalogued track. Keep the full deterministic traces for just one track at a time.
    static unsafe void Sweep(string folder, byte[] wasm)
    {
        const int ticks = 256;
        var tracks = JObject.Parse(File.ReadAllText(Path.Combine(folder, "../Game/catalog.json")))["tracks"];
        int visited = 0;
        foreach (var track in tracks)
        {
            string id = (string)track["id"];
            var scene = Scene(folder, id);
            var trace = new byte[sizeof(KartState) * ticks];
            foreach (var module in new[] { null, wasm })
            {
                Native.Open(module);
                using var race = new KartPhysics(Copy(scene));
                for (int i = 0; i < ticks; i++)
                {
                    race.Step(KartKeys.Forward | ((i / 64) % 2 == 0 ? KartKeys.Right : KartKeys.Left));
                    if (race.Fault != null) throw new Exception($"{id} at {i}: {race.Fault}");
                    var state = race.State;
                    var part = trace.AsSpan(i * sizeof(KartState), sizeof(KartState));
                    var current = new ReadOnlySpan<byte>(&state, sizeof(KartState));
                    if (module == null) current.CopyTo(part);
                    else if (!current.SequenceEqual(part)) throw new Exception($"{id} at {i}: state differs");
                }
            }
            if (++visited % 50 == 0) Console.WriteLine($"{visited} tracks");
        }
        Console.WriteLine($"{visited} tracks, {visited * ticks} solo ticks matched.");
    }

    public static void Main(string[] args)
    {
        var wasm = File.ReadAllBytes(args[0]);
        if (args.Length > 2 && args[2] == "--all") { Sweep(args[1], wasm); return; }
        var scene = Scene(args[1], "village_R01");
        var recording = args.Length > 2 ? JObject.Parse(File.ReadAllText(args[2])) : null;
        Native.Open(null);
        CheckLoadFailure();
        byte[] baseline = Run(scene, recording);
        Native.Open(wasm);
        CheckLoadFailure();
        ExpectFailure(() => Native.Open(Array.Empty<byte>()));
        ExpectFailure(() => Native.Open(new byte[16]));
        ExpectFailure(() => Native.Call("kc_not_found"));
        ExpectFailure(() => Native.Call("kc_state_size", 1));
        try { using var invalid = new KartPhysics(Copy(new byte[24])); throw new Exception("bad scene accepted"); }
        catch (InvalidOperationException ex) when (!string.IsNullOrEmpty(ex.Message)) { }
        if (!Run(scene, recording).AsSpan().SequenceEqual(baseline)) throw new Exception("updated physics differs");
        Native.Open(null);
        if (!Run(scene, recording).AsSpan().SequenceEqual(baseline)) throw new Exception("fallback differs");
        Console.WriteLine($"Built-in, Wasm and restored engines matched across {baseline.Length} bytes of solo and multiplayer states.");
    }
}
