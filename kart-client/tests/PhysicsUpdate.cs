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

    static void ExpectFailure(Action attempt)
    {
        try { attempt(); }
        catch (PhysicsException) { return; }
        throw new Exception("invalid physics operation succeeded");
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
                solo.AutoDualBoost((bool?)recording["race"]["dualBoostAuto"] ?? true);
                solo.Reset();
                var pairs = new List<int>();
                double* xyz = stackalloc double[3];
                int n = 0;
                foreach (var tick in recording["ticks"])
                {
                    pairs.Clear();
                    foreach (var edge in tick["edges"]) { pairs.Add((int)edge["action"]); pairs.Add((bool)edge["down"] ? 1 : 0); }
                    fixed (int* keys = pairs.ToArray())
                        Native.Call("kc_step_events", solo.Handle, Cell.In(keys, 4 * pairs.Count), pairs.Count / 2);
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

        using var race = new RacePhysics(Copy(scene), new RaceOptions { items = 1, itemBoosterFactor = 1 });
        race.Schedule(4000);
        for (int i = 1; i <= 680; ++i)
        {
            double t = i * race.TickMs;
            if (i == 300) race.SetItemSlots(new[] { 1, 2 });
            if (i == 310) race.Apply("spin", 300);
            race.Keys(t, KartKeys.Forward);
            Keep(race.Step(t));
            Keep(race.Kart);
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
        byte[] baseline = Run(scene, recording);
        Native.Open(wasm);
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
