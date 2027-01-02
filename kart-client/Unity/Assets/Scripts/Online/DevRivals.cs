#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using UnityEngine;

namespace KartClient
{
    /// <summary>Development builds only: "-dev-rivals folder" plays the races that kart-native's tools/trace-school.ts wrote down there (mode rivals) with
    /// StoryRivals and compares every tick: places, leads, effects, what each holds, and every attack. Those of mode ways: how far the recorded rivals of 追击, 逃脱
    /// and 淘汰赛 have come, who is out, and when it is decided. The verdict goes to the folder's result.txt.</summary>
    static class DevRivals
    {
#pragma warning disable 0649
        sealed class Blow { public double ms, etaMs; public int item; public string from; public string[] targets; public double[] point; }
        sealed class Play { public string name, track; public int laps, seed; public double radius; public StoryAi ai; public BattleBook campaign; public BattleRun run; public double[][] boxes; public Blow[] attacks; }
        sealed class Way { public string name, chapter, track; public int step; }
#pragma warning restore 0649

        internal static async void Run()
        {
            var arguments = Environment.GetCommandLineArgs();
            string Value(string name) { int at = Array.IndexOf(arguments, name); return at >= 0 ? arguments[at + 1] : null; }
            if (Value("-dev-rivals") is not { } folder) return;
            UnityEngine.Object.FindAnyObjectByType<RaceGame>().gameObject.SetActive(false);
            Application.runInBackground = true;
            var said = new List<string>();
            try
            {
                await Content.Open();
                string address = Value("-dev-address");
                var mode = new SoloMode(SoloMode.Standard, false);
                await SpeedLevels.Load(mode, address);
                var kart = await Content.Get("karts", Content.Kart(849), address);
                foreach (string file in Directory.GetFiles(folder, "*.play.json").OrderBy(name => name))
                {
                    var play = JsonConvert.DeserializeObject<Play>(File.ReadAllText(file).Replace("\"me\"", $"\"{LocalItems.Player}\""));
                    var lines = Content.Solo(StoryRivals.Lines(play.track)) == null ? null : await SchoolPack.Open(StoryRivals.Lines(play.track), address);
                    using var physics = new KartPhysics(Content.WriteScene(await Content.Get("tracks", Content.Track(play.track), address), kart, mode));
                    said.Add(play.name + ": " + Compare(play, File.ReadAllBytes(file.Replace(".json", ".bin")), lines, physics.Handle));
                }
                var chapters = JsonConvert.DeserializeObject<StoryChapter[]>((await SchoolPack.Open("chapters", address)).Data.Document.story);
                foreach (string file in Directory.GetFiles(folder, "*.way.json").OrderBy(name => name))
                {
                    var way = JsonConvert.DeserializeObject<Way>(File.ReadAllText(file));
                    var pack = await SchoolPack.Open("story-" + way.chapter, address);
                    using var physics = new KartPhysics(Content.WriteScene(await Content.Get("tracks", Content.Track(way.track), address), kart, mode));
                    said.Add(way.name + ": " + Compare(chapters.First(one => one.name == way.chapter).steps.First(one => one.id == way.step).mission, Ksv.Read(pack.File($"run-{way.step}.ksv")), File.ReadAllBytes(file.Replace(".json", ".bin")), physics));
                }
            }
            catch (Exception error) { Debug.LogException(error); said.Add("broke: " + error.Message); }
            File.WriteAllLines(Path.Combine(folder, "result.txt"), said);
            Application.Quit();
        }

        static string Compare(StoryMission mission, Ksv run, byte[] file, KartPhysics physics)
        {
            var race = new StoryRace(mission, default, null);
            int count = run.records.Count, width = 8 + 2 * count, ticks = file.Length / 8 / width, decided = 0;
            var mine = new double[2 * count];
            for (int tick = 0; tick < ticks; tick++)
            {
                double At(int value) => BitConverter.ToDouble(file, (tick * width + value) * 8);
                var player = new KartState { lap = (int)At(1), lapDistance = (float)At(2),
                    position = new Spot(At(width - 3), At(width - 2), At(width - 1)).Unity };
                int now = race.DevRule(physics, tick == 0 ? run : null, At(0), player, mine);
                if (decided == 0) decided = now;
                if (decided != (int)At(3)) return $"DIFFERENT at tick {tick} of {ticks}: verdict {decided}, web {At(3)}";
                if (race.DevOut != (int)At(4)) return $"DIFFERENT at tick {tick} of {ticks}: out {race.DevOut}, web {At(4)}";
                for (int i = 0; i < mine.Length; i++) if (mine[i] != At(5 + i)) return $"DIFFERENT at tick {tick} of {ticks}, rival {i / 2}, {(i % 2 == 0 ? "distance" : "lap")}: {mine[i]:R}, web {At(5 + i):R}";
            }
            return $"same, {ticks} ticks, {count} rivals, decided {decided}";
        }

        static string Compare(Play play, byte[] file, SchoolPack lines, IntPtr race)
        {
            var ai = play.ai;
            if (play.campaign != null && JsonConvert.SerializeObject(ai = Battle.Grid(play.campaign, play.run)) is var built && built != JsonConvert.SerializeObject(play.ai)) return $"DIFFERENT drivers: {built}";
            var rivals = new StoryRivals(ai, lines, play.laps);
            uint draws = (uint)play.seed;
            var blows = new List<Blow>();
            double now = 0;
            rivals.Chance = () => (draws = unchecked(draws * 48271)) / 4294967296.0;
            rivals.Attack = (item, from, eta, targets, point) => blows.Add(new Blow { ms = now, etaMs = eta, item = item, from = from, targets = targets, point = point is { } place ? new[] { place.x, place.y, place.z } : null });
            var boxes = Array.ConvertAll(play.boxes, one => new Spot(one[0], one[1], one[2]).Unity);
            rivals.Boxed = (from, to) => Array.Exists(boxes, box => ItemTuning.WentThrough(from.Unity, to.Unity, box, (float)play.radius));
            rivals.Enter(race);
            const int Each = 9;
            int width = 4 + Each * rivals.All.Length, ticks = file.Length / 8 / width;
            double At(int tick, int value) => BitConverter.ToDouble(file, ((tick - 1) * width + value) * 8);
            string[] names = { "x", "y", "z", "lead", "boost", "shield", "angel", "held", "alive" };
            for (int tick = 1; tick <= ticks; tick++)
            {
                now = tick * 16;
                if (play.ai.mode == "speed") rivals.Drive(now);
                else rivals.Drive(now, new Spot(At(tick, 0), At(tick, 1), At(tick, 2)), At(tick, 3));
                if (play.ai.mode != "speed" && tick % 700 == 0) foreach (var one in rivals.All) rivals.Hit(one.target, tick % 1400 != 0 ? ItemIdx.Rocket : ItemIdx.WaterBomb);
                foreach (var one in rivals.All)
                {
                    var mine = one.DevNow;
                    for (int i = 0; i < Each; i++)
                        if (mine[i] != At(tick, 4 + one.lane * Each + i)) return $"DIFFERENT at tick {tick} of {ticks}, driver {one.lane}, {names[i]}: {mine[i]:R}, web {At(tick, 4 + one.lane * Each + i):R}";
                }
            }
            string Told(Blow one) => JsonConvert.SerializeObject(one);
            for (int i = 0; i < Math.Max(blows.Count, play.attacks.Length); i++)
                if (i >= blows.Count || i >= play.attacks.Length || Told(blows[i]) != Told(play.attacks[i])) return $"DIFFERENT attack {i}: {(i < blows.Count ? Told(blows[i]) : "none")}, web {(i < play.attacks.Length ? Told(play.attacks[i]) : "none")}";
            return $"same, {ticks} ticks, {rivals.All.Length} drivers, {blows.Count} attacks";
        }
    }
}
#endif
