using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;

namespace KartClient
{
    // What tools/driving_content.py writes (tools/export/drivefx.js).
#pragma warning disable 0649
    [Serializable] public class PackPicture { public string name; public int texture; }
    /// <summary>The flames of one type of booster (its pack) and the node of the kart they hang on.</summary>
    [Serializable] public class DrivingBooster
    {
        public string type;
        public int node;
        /// <summary>The garage may put another flame here.</summary>
        public bool fitting;
    }
    [Serializable] public class DrivingTrail { public int node; public bool brief; public float width; public int[] color; }
    [Serializable] public class DrivingKart
    {
        public int id, grade, boosterMs, chargerMs;
        public DrivingBooster[] boosters;
        public DrivingTrail[] trails;
        public string wave, driftWave, exceedWave;
        /// <summary>Where the rear tyres leave their marks: x and y (backwards) of each.</summary>
        public float[] skids;
        public float skidWidth;
        /// <summary>Alpha, red, green, blue of the second layer of its motion blur; empty: it has none at all.</summary>
        public int[] blur;
        /// <summary>What a coating covers; empty: the kart takes none.</summary>
        public DrivingCoat[] coats;
    }
    /// <summary>What the garage has for karts: the colour of a lamp, the type of a flame.</summary>
    [Serializable] public class DrivingLamp { public int id; public int[] color; }
    [Serializable] public class DrivingFlame { public int id; public string type; }
    /// <summary>Triangles of a track's roads that raise dust or water, or let a kart slip.</summary>
    [Serializable] public class DrivingRoadKind { public string dust; public float speed; public bool slip; public PackBlob corners; }
    [Serializable] public class DrivingRoad { public string id; public DrivingRoadKind[] kinds; }

    public partial class PackDocument
    {
        public PackPicture[] pictures;
        public DrivingKart[] drivingKarts;
        public DrivingLamp[] drivingLamps;
        public DrivingFlame[] drivingFlames;
        public DrivingCoating[] drivingCoatings;
        public DrivingRoad[] drivingRoads;
    }
#pragma warning restore 0649

    /// <summary>
    /// What karts show while they are driven: fetches it and draws it for all karts of a race at once. One that has not been
    /// fetched (<see cref="Load"/>) before its KartView is made drives without.
    /// </summary>
    public static class KartDriving
    {
        // Flames of so many types stay in memory when no kart has them any more.
        const int Spare = 12;

        static ItemModels common, tuning;
        static readonly Dictionary<int, DrivingKart> karts = new();
        static readonly Dictionary<string, ItemModels> boosters = new();
        static readonly Dictionary<string, Texture2D> pictures = new();
        static readonly List<KartEffects> all = new();
        static PackData roadData;
        static PackDocument table;
        static ItemDraws draws;

        // What is worn on a kart, by its slot: the tyre marks, the lamps and coatings of karts before the ninth grade and of those, their flames.
        const int SkidSlot = 27;
        public const int CoatSlot = 68, LampSlot = 69, XunCoatSlot = 76, XunLampSlot = 77, FlameSlot = 78, Xun = 9;
        internal static readonly int[] GarageSlots = { CoatSlot, LampSlot, XunCoatSlot, XunLampSlot, FlameSlot }, Slots = { SkidSlot, CoatSlot, LampSlot, XunCoatSlot, XunLampSlot, FlameSlot };

        /// <summary>The option boostBlur of the settings, which the web client has turned off at first.</summary>
        public static bool Blur;

        /// <summary>The roads of the track that is driven on, null when there is nothing special about them.</summary>
        internal static KartRoads Roads { get; private set; }
        internal static ItemModels Common => common;
        internal static ItemModels Booster(string type) => boosters.TryGetValue(type, out var models) ? models : null;
        internal static Texture2D Picture(string name) => pictures[name];

        static int Worn(IReadOnlyDictionary<int, int> worn, int slot) => worn != null && worn.TryGetValue(slot, out int item) ? item : 0;

        internal static bool SameWorn(IReadOnlyDictionary<int, int> one, IReadOnlyDictionary<int, int> other) =>
            Array.TrueForAll(Slots, slot => Worn(one, slot) == Worn(other, slot));

        /// <summary>The picture of the tyre marks that are worn, or everybody's.</summary>
        internal static Texture2D Skid(IReadOnlyDictionary<int, int> worn) => pictures.TryGetValue($"skid-{Worn(worn, SkidSlot)}", out var picture) ? picture : pictures["skid"];

        /// <summary>The colour of the lamps that are worn, or null.</summary>
        internal static int[] Lamp(DrivingKart kart, IReadOnlyDictionary<int, int> worn)
        {
            int lamp = kart.grade == Xun ? Worn(worn, XunLampSlot) : kart.grade is 7 or 8 ? Worn(worn, LampSlot) : 0;
            return lamp == 0 ? null : Array.Find(table.drivingLamps, one => one.id == lamp)?.color;
        }

        /// <summary>The picture of the coating that is worn, or 0.</summary>
        internal static int Coating(DrivingKart kart, IReadOnlyDictionary<int, int> worn)
        {
            int coat = kart.grade == Xun ? Worn(worn, XunCoatSlot) : kart.grade == 8 ? Worn(worn, CoatSlot) : 0;
            return coat == 0 || !(kart.coats?.Length > 0) ? 0 : Array.Find(table.drivingCoatings, one => one.id == coat && one.xun == (kart.grade == Xun))?.picture ?? 0;
        }

        internal static DrivingKart Row(string kart) => int.TryParse(kart, out int id) && karts.TryGetValue(id, out var row) ? row : null;

        static string Flame(DrivingBooster booster, IReadOnlyDictionary<int, int> worn)
        {
            int flame = booster.fitting ? Worn(worn, FlameSlot) : 0;
            return flame == 0 ? null : Array.Find(table.drivingFlames, one => one.id == flame)?.type;
        }

        /// <summary>The type of flames that burn there: the worn one, or the kart's own where that could not be fetched.</summary>
        internal static string TypeOf(DrivingBooster booster, IReadOnlyDictionary<int, int> worn) => Flame(booster, worn) is { } flame && boosters.ContainsKey(flame) ? flame : booster.type;

        /// <summary>Told while the race begins: the pages are gone as soon as the last pack is there.</summary>
        internal static async void Tell(Transform over, string trouble)
        {
            string text = trouble + "，这辆车有的特效看不到";
            var box = UiKit.At("Trouble", over, new Vector2(0.5f, 1), new Vector2(0, -110), new Vector2(text.Length * 28 + 60, 60));
            UiKit.Round(box, new Color(0.08f, 0.12f, 0.26f, 0.9f), new Color(0.08f, 0.12f, 0.26f, 0.9f), 12).raycastTarget = false;
            UiKit.Label(text, box, UiKit.Center, Vector2.zero, box.sizeDelta, 25, TextAnchor.MiddleCenter, Color.white);
            for (float end = Time.realtimeSinceStartup + 5; box && Time.realtimeSinceStartup < end;) await Awaitable.NextFrameAsync();
            if (box) UnityEngine.Object.Destroy(box.gameObject);
        }

        /// <summary>Fetches packs for a kart and keeps why the first could not be had.</summary>
        sealed class Errand
        {
            readonly int kart;
            readonly string address;
            public string trouble;

            public Errand(int kart, string address) => (this.kart, this.address) = (kart, address);

            public async Awaitable<PackData> Get(string id)
            {
                try { return await Content.Get("driving", Pack(id), address); }
                catch (Exception error) when (error is IOException or InvalidDataException)
                {
                    Debug.LogWarning($"kart {kart} drives without driving/{id}: {error.Message}");
                    trouble ??= error.Message;
                    return null;
                }
            }

            /// <summary>The kart's row of the table, or null.</summary>
            public async Awaitable<DrivingKart> Row()
            {
                if (table == null && await Get("karts") is { } rows && table == null)
                {
                    table = rows.Document;
                    foreach (var row in table.drivingKarts) karts[row.id] = row;
                }
                return karts.GetValueOrDefault(kart);
            }

            public async Awaitable Coat(IReadOnlyDictionary<int, int> worn)
            {
                if (await Row() is { } its && Coating(its, worn) is > 0 and var number && !KartCoat.Has(number) && await Get($"coat-{number}") is { } data && !KartCoat.Has(number)) KartCoat.Take(number, data);
            }
        }

        /// <summary>For a kart that is only looked at: just its coating.</summary>
        public static Awaitable LoadCoat(int kart, string address, IReadOnlyDictionary<int, int> worn) => new Errand(kart, address).Coat(worn);

        /// <summary>The models and the picture for KartTuning, or null.</summary>
        internal static async Awaitable<ItemModels> LoadTuning(int kart, string address)
        {
            if (tuning == null && await new Errand(kart, address).Get("tuning") is { } data) tuning ??= new ItemModels(data);
            return tuning;
        }

        /// <summary>
        /// Fetches what this kart shows; `address`: the server that has the packs, `worn`: what is worn, by slot. Returns why
        /// something of it cannot be had, or null: the kart drives without just that.
        /// </summary>
        public static async Awaitable<string> Load(int kart, string address, IReadOnlyDictionary<int, int> worn = null, bool own = true)
        {
            var errand = new Errand(kart, address);
            async Awaitable<bool> Burns(string type)
            {
                if (!boosters.ContainsKey(type) && await errand.Get(type) is { } data && !boosters.ContainsKey(type)) boosters[type] = new ItemModels(data, true);
                return boosters.ContainsKey(type);
            }
            var its = await errand.Row();
            if (common == null)
            {
                if (table == null || await errand.Get("common") is not { } data || await errand.Get("roads") is not { } roads) return errand.trouble;
                if (common == null)
                {
                    var made = new ItemModels(data);
                    foreach (var picture in data.Document.pictures) pictures[picture.name] = made.Picture(picture.texture);
                    KartReady.Take(data);
                    (roadData, common) = (roads, made);
                }
                for (float begun = Time.realtimeSinceStartup; common.Prepare();)
                    if (Time.realtimeSinceStartup - begun > 0.02f) { await Awaitable.NextFrameAsync(); begun = Time.realtimeSinceStartup; }
            }
            if (its == null) return null;
            await errand.Coat(worn);
            foreach (var booster in its.boosters)
                if (Flame(booster, worn) is not { } flame || !await Burns(flame)) await Burns(booster.type);
            // The others leave no marks. Three items have no picture.
            string skid = $"skid-{Worn(worn, SkidSlot)}";
            if (own && Content.Driving(skid) != null && !pictures.ContainsKey(skid) && await errand.Get(skid) is { } marks)
                pictures[skid] = new GamePack(marks).Picture(marks.Document.pictures[0].texture);
            return errand.trouble;
        }

        static PackEntry Pack(string id) => Content.Driving(id) ?? throw new InvalidDataException($"driving/{id} is not in the catalogue");

        /// <summary>The track that the next race is driven on; its roads need <see cref="Load"/> before.</summary>
        public static void Enter(string track)
        {
            var found = roadData == null ? null : Array.Find(roadData.Document.drivingRoads, road => road.id == track);
            Roads = found == null ? null : new KartRoads(roadData, found);
        }

        internal static KartEffects For(string kart, Transform[] nodes, Transform body)
        {
            if (common == null || Row(kart) is not { } row) return null;
            var effects = new KartEffects(row, nodes, body);
            all.Add(effects);
            return effects;
        }

        internal static void Remove(KartEffects effects)
        {
            all.Remove(effects);
            if (boosters.Count <= Spare) return;
            foreach (string type in new List<string>(boosters.Keys))
                if (!all.Exists(other => other.Has(type)) && boosters.Remove(type, out var models)) models.Dispose();
        }

        /// <summary>Draws what the karts show now for this camera; once in a frame, after the track and all karts are shown.</summary>
        public static void Show(Camera camera, TrackView track)
        {
            if (all.Count == 0 && draws == null) return;
            draws ??= new ItemDraws(KartStage.Layer);
            foreach (var effects in all) effects.Draw(camera, track, draws);
            draws.Show(camera.transform, camera.farClipPlane, track);
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            if (all.Count > 0) DevEffects.Record(all[^1], camera, track);
#endif
        }
    }

    /// <summary>Tells what the road at a point raises behind wheels, and whether it is slippery.</summary>
    sealed class KartRoads
    {
        const float Cell = 8;
        readonly DrivingRoadKind[] kinds;
        readonly List<(Vector3 a, Vector3 b, Vector3 c, int kind)> triangles = new();
        readonly Dictionary<long, List<int>> cells = new();

        public KartRoads(PackData data, DrivingRoad road)
        {
            kinds = road.kinds;
            for (int kind = 0; kind < kinds.Length; kind++)
            {
                var corners = System.Runtime.InteropServices.MemoryMarshal.Cast<byte, Vector3>(data.Bytes(kinds[kind].corners));
                for (int i = 0; i + 2 < corners.Length; i += 3)
                {
                    Vector3 a = corners[i], b = corners[i + 1], c = corners[i + 2];
                    (a.x, b.x, c.x) = (-a.x, -b.x, -c.x);
                    Vector3 low = Vector3.Min(a, Vector3.Min(b, c)), high = Vector3.Max(a, Vector3.Max(b, c));
                    for (int x = At(low.x); x <= At(high.x); x++)
                        for (int z = At(low.z); z <= At(high.z); z++)
                        {
                            if (!cells.TryGetValue(Key(x, z), out var cell)) cells[Key(x, z)] = cell = new();
                            cell.Add(triangles.Count);
                        }
                    triangles.Add((a, b, c, kind));
                }
            }
        }

        static int At(float value) => Mathf.FloorToInt(value / Cell);
        static long Key(int x, int z) => (long)x << 32 ^ (uint)z;

        /// <summary>The kind of road at a point of its surface, or null when there is nothing about it.</summary>
        public DrivingRoadKind Find(Vector3 point)
        {
            if (!cells.TryGetValue(Key(At(point.x), At(point.z)), out var cell)) return null;
            foreach (int index in cell)
            {
                var (a, b, c, kind) = triangles[index];
                Vector3 normal = Vector3.Cross(b - a, c - a);
                float square = normal.sqrMagnitude, off = Vector3.Dot(point - a, normal);
                if (off * off > 0.05f * 0.05f * square) continue;
                bool Inside(Vector3 from, Vector3 to) => Vector3.Dot(Vector3.Cross(to - from, point - from), normal) >= -1e-3f * square;
                if (Inside(a, b) && Inside(b, c) && Inside(c, a)) return kinds[kind];
            }
            return null;
        }
    }
}
