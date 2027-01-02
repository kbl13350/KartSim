// Compiled with the runtime selection code by test_appearance.py. No model or server is required.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using UnityEngine;

namespace KartClient
{
    static class KartPlate { public const int Slot = 4; }
    static class KartDriving
    {
        public static readonly int[] GarageSlots = Array.Empty<int>();
        public static bool SameWorn(IReadOnlyDictionary<int, int> a, IReadOnlyDictionary<int, int> b) => true;
    }
    class Server
    {
        public const int KartSlot = 3;
        public Dictionary<string, ShopItem> Items = new() { ["1:3"] = new ShopItem { name = "黑妞" } };
    }
    class ShopItem { public string name; }
    static class ItemPicture { public static string Name(int category, int id) => null; }

    static class RiderWear
    {
        // Runtime slots
        // Runtime comparison
    }

    // Supply unpacked keyframes to the real animation loader without rendering a model.
    public class PackRiderClip
    {
        public string name;
        public bool loop;
        public int span;
        public int[] counts, faces;
        public float[] keys, faceTimes;
    }
    public class PackRider { public int pose; public object[] bones; public PackRiderClip[] clips, roomClips; }
    public class GamePack
    {
        public PackRider rider;
        public GamePack Document => this;
        public T[] Array<T>(T[] keys) => keys;
    }

    // Outfit

    static class Content
    {
        class Debug { public static void LogWarning(string message) { } }
        public class PackEntry { public string id; }
        public class PackData : PackEntry { }
        static Dictionary<string, PackEntry> riders;
        static readonly Dictionary<int, int> uniformModels = new();
        internal static string missing;

        static Task<PackData> Get(string folder, PackEntry entry, string address, CancellationToken stop)
        {
            if (folder != "riders") throw new Exception(folder);
            if (entry.id == missing) throw new IOException("model unavailable");
            return Task.FromResult(new PackData { id = entry.id });
        }

        // Rider lookup
        public static void Open(params string[] names)
        {
            var read = new { riders = names.Select(name => new PackEntry { id = name }) };
            // Rider index
        }
    }

    // Only type references for the unused position and timing helpers of Ksv.
    public struct KartState
    {
        public Vector3 position;
        public Quaternion Rotation;
        public int physicsState, drifting, exceedActive, raceMs;
    }
    static class Wire
    {
        public static Vector3 Point(Vector3 v) => v;
        public static Vector3 FromPoint(Vector3 v) => v;
        public static Quaternion Turn(Quaternion q) => q;
        public static Quaternion FromTurn(Quaternion q) => q;
    }

    class AppearanceCheck
    {
        readonly Server server = new();

        // Uniform preview

        static void Check(bool ok, string what)
        {
            if (!ok) throw new Exception(what);
        }

        static void CheckPetMotion()
        {
            // The seated models of pets 116, 121 and 163 have 30 bones but only 20 pairs of tracks.
            var clip = new PackRiderClip { name = "40", counts = new int[40], keys = new float[] { 0, 1, 2, 3, 0, 0, 1, 0, 0 } };
            clip.counts[38] = clip.counts[39] = 1;
            var motion = RiderMotion.Load(new GamePack(), clip, 30);
            var places = Enumerable.Repeat(Vector3.one, 30).ToArray();
            var turns = new Quaternion[30];
            RiderMotion.Sample(motion, 16, places, turns);
            Check(places[19].Equals(new Vector3(-1, 2, 3)) && turns[19].Equals(new Quaternion(0, -1, 0, 0)), "last animated bone");
            for (int i = 20; i < 30; i++)
                Check(places[i].Equals(Vector3.zero) && turns[i].Equals(Quaternion.identity), $"static bone {i}");
        }

        static void Main(string[] args)
        {
            CheckPetMotion();
            var baseLook = new Outfit(1587, 2, 1, 3);
            var shirt = baseLook.With(18, 150);
            var pet = shirt.With(21, 2);
            var both = pet.With(52, 2);
            Check(!baseLook.Equals(shirt), "uniform invalidates the preview");
            Check(!shirt.Equals(pet) && !pet.Equals(both), "different pets in independent slots");
            Check(both.With(21, 0).Equals(shirt.With(52, 2)), "keep the flying pet");
            Check(both.With(52, 0).With(21, 0).With(18, 0).Equals(baseLook), "restore the original");
            Check(both.With(3, 0).Uniform == 150 && baseLook.worn == null, "change kart without mutating the account");

            Content.Open("2-0", "3-0", "3-1", "linked-12-0", "uniform-150-6-1", "uniform-150-3-0", "uniform-150-3-1");
            var page = new AppearanceCheck();
            var preview = page.PreviewUniform(both, out string notice);
            Check(preview.character == 3 && both.character == 2 && preview.worn[21] == 2, "preview only");
            Check(notice.Contains("黑妞") && !notice.Contains("3"), "catalog rider name");
            var table = Newtonsoft.Json.JsonConvert.DeserializeObject<Dictionary<string, string[]>>(File.ReadAllText(args[0]));
            table["黑妞"] = new[] { "Dizni", "디지니" };
            var translations = new LanguageTable(table);
            Check(translations.Get(notice, 0).Contains("Dizni") && translations.Get(notice, 1).Contains("디지니"), "translated model name");
            Check(page.PreviewUniform(both.With(1, 6), out notice).character == 6 && notice == null, "prefer selected rider");
            string Lookup(int rider, int pose, int linked = 0) => Content.LoadRider(rider, pose, both.Uniform, "", linked).Result.id;
            Check(Lookup(3, 0) == "uniform-150-3-0" && Lookup(3, 1) == "uniform-150-3-1", "driving and standing");
            Check(Lookup(2, 0) == "2-0" && Lookup(3, 0, 12) == "linked-12-0", "incompatible and fixed driver");
            Content.missing = "uniform-150-3-0";
            Check(Lookup(3, 0) == "3-0", "unavailable outfit does not replace the driver");
            var run = new Ksv { players = { new Ksv.Player { character = 3, uniform = 150, kart = 1587, worn = { [8] = 6 } } } };
            var loaded = Ksv.Read(run.Write()).players.Single();
            Check(loaded.uniform == 150 && loaded.character == 3 && loaded.worn[8] == 6, "replay keeps clothes and goggles");
        }
    }
}
