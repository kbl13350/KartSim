// The questions of samples.ts, which need no race of the tests, asked to the C# side.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    static partial class Replay
    {
        /// <summary>With a scene of the physics (.kns, any road) the effects are asked to the real RacePhysics and its plugin.</summary>
        static int Samples(JToken samples, string catalogFile, string scene)
        {
            var catalog = new ItemCatalog(JObject.Parse(File.ReadAllText(catalogFile)));
            int wrong = 0;
            void Ask(string what, Func<JToken, IEnumerable<object>> answer)
            {
                int asked = 0, different = 0;
                foreach (var one in samples[what])
                {
                    asked++;
                    if (Difference(one["web"], Json(answer(one))) is { } text && different++ < 3) Console.WriteLine($"DIFFERENT {what} {Short(one)}\n    {text}");
                }
                wrong += different;
                Console.WriteLine($"{what}: {asked} asked, {different} answered differently");
            }

            foreach (var one in samples["vectors"])
                one["web"] = new JArray(one["hash"], one["roll"]);
            Ask("vectors", one => new object[] { ItemPassives.Hash((string)one["key"]), ItemPassives.Number((string)one["raceId"], (long)one["useId"], (long)one["hazardId"], (string)one["victimId"], (string)one["kind"]) });
            Ask("equipment", one =>
            {
                var worn = new ItemPassives(catalog, one["itemIds"].ToObject<Dictionary<int, int>>());
                var roll = new ItemPassives.Roll { raceId = (string)one["raceId"], victim = (string)one["victimId"], track = (string)one["trackId"], useId = (long)one["useId"], hazard = (int?)one["hazardId"] ?? 0, item = (int)one["itemId"] };
                var block = worn.Defence(roll);
                return new object[] { block is { } b ? new object[] { b.by, b.bonus } : null, worn.Softened(roll, (bool)one["spent"]), worn.QuickEscape(roll), worn.Cloud.opacity, worn.Cloud.duration, worn.BoosterBonus };
            });
            Ask("sweeps", one =>
            {
                Vector3? from = Point(one["from"]);
                Vector3 to = Point(one["to"]).Value, at = Point(one["at"]).Value;
                Vector3 facing = Point(one["facing"]).Value, up = Point(one["up"]).Value, across = ItemTuning.RoadAxis(facing, up);
                double radius = (double)one["radius"];
                return new object[] { ItemTuning.CameFrom(from, to, (double)one["elapsed"]) != null, ItemTuning.WentThrough(from, to, at, (float)radius), ItemTuning.WentThroughCloud(from, to, at, facing, up),
                    from is { } start ? new object[] { ItemTuning.Entry(Spot.Of(start), Spot.Of(to), Spot.Of(at), radius), ItemTuning.On(Spot.Of(start), Spot.Of(to), (double)one["part"]) } : null, across };
            });
            Ask("aims", one => new object[] { ItemTuning.Level(Point(one["axis"]).Value, Point(one["up"]).Value),
                ItemTuning.Aim(Point(one["position"]).Value, Point(one["axis"]).Value, one["karts"].Select(kart => ((string)kart["playerId"], Point(kart["position"]).Value)).ToList(), (string)one["currentId"]) });
            Ask("hits", one =>
            {
                var behaviour = tests.Get((int)one["item"]).behaviour;
                var worn = one["equipment"]["block"] is JObject block ? new ItemPassives.Block { by = (string)block["by"], bonus = (bool)block["bonus"] } : (ItemPassives.Block?)null;
                var done = ItemTuning.Decide(behaviour, new ItemTuning.Defences { immune = (bool)one["immune"], shield = (bool)one["shield"], angel = (bool)one["angel"], invincible = (bool)one["invincible"], suspended = (bool)one["suspended"] },
                    worn, (string)one["equipment"]["variant"]);
                return new object[] { done.blocked, done.by, done.variant, done.keepsShield, ItemTuning.EffectAfter(behaviour, (double)one["eta"]), ItemTuning.Warning(behaviour), ItemTuning.IsPhysics(behaviour.effect) };
            });
            Ask("events", one =>
            {
                var read = ItemEvent.Read((JObject)one["event"]);
                return new object[] { read != null, read?.slotRounds, (read?.objects ?? Array.Empty<(int, Spot)>()).Select(other => new Dictionary<string, object> { ["useId"] = other.Item1, ["point"] = ItemEvent.ToWire(other.Item2.Unity) }) };
            });
            Console.WriteLine($"events: {samples["events"].Count(one => (bool)one["web"][0])} valid, {samples["events"].Count(one => one["web"][1].HasValues)} with missiles, {samples["events"].Count(one => one["web"][2].HasValues)} with objects");
            Ask("drives", Drive);
            if (scene == null) { Console.WriteLine("effects: not asked, no scene given"); return wrong; }
            using var physics = new Kart(scene);
            Ask("effects", physics.Take);
            Ask("struck", one => Struck(one, scene));
            var begun = samples["struck"].SelectMany(one => one["web"]).Where(told => (string)told[1] == "kartEffect").ToList();
            Console.WriteLine($"struck: {begun.Count} effects begun of {string.Join(", ", begun.Select(told => (string)told[3]).Distinct())}; {begun.Count(told => (double)told[4] < (double)told[0])} earlier than their frame, {begun.Count(told => (double)told[5] == 0)} over already");
            return wrong;
        }

        /// <summary>The own kart of a race on the plugin's physics, a while after the start.</summary>
        sealed class Kart : IDisposable
        {
            public readonly RacePhysics race;
            double now;

            /// <summary>It stands at `raceMs` of the race.</summary>
            public Kart(string scene, double raceMs = 6000)
            {
                now = raceMs - 6000;
                string copy = Path.GetTempFileName();   // RacePhysics removes what it has read
                File.Copy(scene, copy, true);
                race = new RacePhysics(copy, new RaceOptions { items = 1, itemBoosterFactor = 1 });
                race.Schedule(4000);
                Run(10000);
            }

            void Run(double ms) { for (double end = now + ms; now < end;) { race.Keys(now += race.TickMs, KartKeys.None); race.Step(now); } }

            public IEnumerable<object> Take(JToken one)
            {
                string kind = (string)one["kind"];
                race.TakeEvents();
                bool done = race.Apply(kind, (double)one["lasts"], (JObject)one["options"]);
                double left = race.LeftMs(kind);
                int frames = 0;
                for (; race.LeftMs(kind) > 0; frames++) Run(race.TickMs);
                string end = race.TakeEvents().FirstOrDefault(what => what.phase == "end").reason;
                Run(496);
                return new object[] { done, left, frames, end };
            }

            /// <summary>A race on these physics: what lands on the kart in each frame, and all that the scene is told of its effects.</summary>
            public IEnumerable<object> Drive(ItemRace items, Fake fake, JToken frames)
            {
                race.TakeEvents();
                foreach (var frame in frames)
                {
                    fake.World["now"] = frame["now"];
                    fake.Set(fake.World);
                    foreach (var news in frame["news"]) fake.Emit(Whole(news));
                    items.Step(fake.Clock);
                    Run(race.TickMs);
                    foreach (var told in fake.Out.Where(told => (string)told[0] is "kartEffect" or "endKartEffect" && (string)told[1] == "self")) yield return new JArray(told.Prepend(frame["now"]));
                    fake.Out.Clear();
                }
            }

            public void Dispose() => race.Dispose();
        }

        static IEnumerable<object> Struck(JToken one, string scene)
        {
            using var kart = new Kart(scene, (double)one["frames"][0]["now"] - 16);
            var fake = Still();
            foreach (var what in kart.Drive(fake.Race_ = new ItemRace(fake, kart.race, fake, null, tests), fake, one["frames"])) yield return what;
        }

        static ItemCatalog tests;

        /// <summary>A race in which nothing happens by itself.</summary>
        static Fake Still()
        {
            var fake = new Fake(JObject.Parse(@"{""teamRace"":false,""capacity"":2,""raceId"":""race"",""trackId"":"""",""itemIds"":{}}"));
            fake.Set(JObject.Parse(@"{""body"":{""position"":{""x"":0,""y"":0,""z"":0},""forward"":{""x"":0,""y"":0,""z"":1},""up"":{""x"":0,""y"":1,""z"":0},""linearVelocity"":{""x"":0,""y"":0,""z"":0}},""poses"":{},""racing"":true,""suspended"":false,
                ""now"":0,""route"":{},""axis"":null,""immune"":false,""canUse"":true,""blue"":0,""clock"":0,""effects"":{},""refuse"":[],""events"":[],""presses"":[],""active"":[],""sources"":{}}"));
            return fake;
        }

        /// <summary>The whole ItemRace drives; what it reports to the server is what it stepped on.</summary>
        static IEnumerable<object> Drive(JToken drive)
        {
            var fake = Still();
            var world = fake.World;
            var kinds = drive["kinds"].ToObject<int[]>();
            var places = drive["places"].Select(one => Point(one).Value).ToArray();
            for (int i = 0; i < places.Length; i++) fake.Traps.Add(new ItemHazard { id = i + 1, item = kinds[i], radius = (float)drive["radii"][i] });
            ItemRace race = null;
            foreach (var step in drive["steps"])
            {
                world["now"] = step["now"];
                world["body"]["position"] = step["kart"];
                world["suspended"] = !(bool)step["free"];
                fake.Set(world);
                int moving = 0;
                foreach (var at in step["moved"]) places[3 * moving++] = Point(at).Value;
                fake.Places = places;
                race ??= fake.Race_ = new ItemRace(fake, fake, fake, null, tests);
                int before = fake.Out.Count;
                race.Step(fake.Clock);
                foreach (var sent in fake.Out.Skip(before).Where(one => (string)one[0] == "send" && (string)one[1] == "hit" && one[2]["hazardId"] != null).ToArray())
                    yield return new object[] { sent[2]["hazardId"], sent[2]["itemId"], step["now"] };
            }
        }
    }
}
