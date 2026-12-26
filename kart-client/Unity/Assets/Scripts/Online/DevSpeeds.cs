#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// Development builds only: holds what karts drive with at every speed level against the web client's numbers
    /// ("python3 tools/solo_content.py check file"), then quits.
    /// KartClient -batchmode -nographics -dev-speeds file -dev-content folder -dev-address server [-dev-out folder]
    /// With -dev-out the kart's part of 1587 is written for a few ways of racing, to be held against dump-scene.ts's.
    /// </summary>
    static class DevSpeeds
    {
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static async void Run()
        {
            var arguments = Environment.GetCommandLineArgs();
            string Value(string name) { int at = Array.IndexOf(arguments, name); return at >= 0 && at + 1 < arguments.Length ? arguments[at + 1] : null; }
            if (Value("-dev-speeds") is not { } file) return;
            foreach (var game in UnityEngine.Object.FindObjectsByType<RaceGame>(FindObjectsInactive.Include)) UnityEngine.Object.DestroyImmediate(game.gameObject);
            int failed = 1;
            try
            {
                await Content.Open();
                var mode = new SoloMode(6, true);
                await SpeedLevels.Load(mode, Value("-dev-address"));
                string karts = Path.Combine(Value("-dev-content"), "karts");
                await Garage.Read();
                failed = Compare(JsonConvert.DeserializeObject<Web>(File.ReadAllText(file)), karts);
                if (Value("-dev-out") is { } folder)
                    foreach (var one in new[] { mode, new SoloMode(4, true), new SoloMode(7, true), new SoloMode(2, false), new SoloMode(5, true, "韩服复古") })
                        File.WriteAllBytes(Path.Combine(folder, $"{one.version}-{one.speed}-{(one.team ? 1 : 0)}.part"), SpeedLevels.Part(new PackData(File.ReadAllBytes(Path.Combine(karts, "1587.kpk"))), one, 0));
            }
            catch (Exception error) { Debug.LogException(error); }
            Application.Quit(failed > 0 ? 1 : 0);
        }

        sealed class Asked { public string version; public int speed; public bool competition; }
        sealed class Named { public string name; public int speed; public Asked asks; }
        /// <summary>By kart and way of racing (version, speed level, flying pet, number of the build and, in a room, its speed) the numbers; the builds of each kart; and what the names of rooms ask for.</summary>
        sealed class Web { public Dictionary<string, Dictionary<string, Dictionary<string, double>>> karts; public Dictionary<string, JObject[]> builds; public Named[] rooms; }

        static int Compare(Web all, string folder)
        {
            var web = all.karts;
            int ways = 0, numbers = 0, missing = 0;
            var wrong = new System.Collections.Concurrent.ConcurrentBag<string>();
            foreach (var one in all.rooms)
            {
                var room = new RoomSnapshot { name = one.name, speed = one.speed };
                var mine = RoomGames.Driving(room);
                if ((mine.version, mine.speed, RoomGames.Contest(room)) != (one.asks.version, one.asks.speed, one.asks.competition)) wrong.Add($"room \"{one.name}\" {one.speed}: {mine.version} {mine.speed} instead of {one.asks.version} {one.asks.speed}");
            }
            Parallel.ForEach(web, new ParallelOptions { MaxDegreeOfParallelism = 4 }, kart =>
            {
                string path = Path.Combine(folder, kart.Key + ".kpk");
                if (!File.Exists(path)) { System.Threading.Interlocked.Increment(ref missing); return; }
                var pack = new PackData(File.ReadAllBytes(path));
                var standard = kart.Value["国服 7 0 0"];
                foreach (var (way, changed) in kart.Value)
                {
                    var words = way.Split(' ');
                    var mine = new KartNumbers(SpeedLevels.Part(pack, new SoloMode(int.Parse(words[1]), false, words[0]), int.Parse(words[2]),
                        words[3] != "0" ? GarageTuning.Of(int.Parse(kart.Key), all.builds[kart.Key][int.Parse(words[3])]) : null, words.Length > 4 ? int.Parse(words[4]) : null));
                    System.Threading.Interlocked.Increment(ref ways);
                    foreach (var (name, plain) in standard)
                    {
                        if (!mine.Has(name)) continue;
                        double wanted = changed.TryGetValue(name, out double other) ? other : plain;
                        System.Threading.Interlocked.Increment(ref numbers);
                        if (mine[name] != (float)wanted) wrong.Add($"{kart.Key} {way} {name}: {mine[name]:R} instead of {wanted:R}");
                    }
                }
            });
            foreach (string line in wrong.OrderBy(line => line).Take(60)) Debug.Log("Dev speeds: " + line);
            Debug.Log($"Dev speeds: {web.Count - missing} karts ({missing} without a pack), {ways} ways to race, {numbers} numbers, {all.rooms.Length} rooms, {wrong.Count} wrong");
            return wrong.Count;
        }
    }
}
#endif
