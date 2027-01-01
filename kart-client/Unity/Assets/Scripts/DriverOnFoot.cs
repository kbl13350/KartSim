using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

namespace KartClient
{
    /// <summary>A driver without a kart, standing in a 3D view: in the desktop's lobby room and behind the phone's start screen.</summary>
    public sealed class DriverOnFoot : IDisposable
    {
        /// <summary>Visible on foot. The balloon stays with the kart.</summary>
        internal static readonly int[] Slots = { 2, 8, 11, 16, RiderWear.UniformSlot, RiderWear.GroundPetSlot, 26, 52 };

        readonly GamePack pack;
        readonly RiderView rider;
        static readonly Quaternion Upright = Quaternion.Euler(-90, 0, 0);
        RiderWear wear;
        readonly float lift;  // of its middle over its soles
        bool gone;

        const int Stride = 40;
        bool walks;

        public Transform Root { get; }
        /// <summary>From the soles to the top of the head, without what is worn.</summary>
        internal float Height { get; }

        DriverOnFoot(GamePack pack, Transform parent, int layer)
        {
            this.pack = pack;
            Root = new GameObject("Driver").transform;
            Root.SetParent(parent, false);
            rider = new RiderView(pack, Root, false, false, onFoot: true);
            foreach (var part in Root.GetComponentsInChildren<Transform>(true)) part.gameObject.layer = layer;
            Root.rotation = Upright;
            rider.Show(new RiderFrame { motorcycle = true }, 0);
            lift = -Lowest();
            Height = lift - Lowest(Root, null, -1);
        }

        /// <summary>Somebody of these looks; what else is worn is put on by Dress.</summary>
        public static async Awaitable<DriverOnFoot> Create(Transform parent, Outfit outfit, string server, int layer)
        {
            var data = await Content.LoadRider(outfit.character, 1, outfit.Uniform, server);
            return new DriverOnFoot(new GamePack(data, Content.Dye(outfit.dye, outfit.character)), parent, layer);
        }

        /// <summary>`room`: see RiderWearOrder.Leave.</summary>
        public async Awaitable Dress(IReadOnlyDictionary<int, int> worn, string server, bool room = false)
        {
            var items = await RiderWear.Fetch(worn, server);
            if (gone) return;
            wear?.Dispose();
            wear = new RiderWear(items, rider, lift: lift);
            wear.Leave(room);
        }

        /// <summary>Stands it on a floor, turned about the upright axis.</summary>
        public void Place(Vector3 floor, Quaternion turn, float size = 1)
        {
            Root.SetPositionAndRotation(floor + Vector3.up * (lift * size), turn * Upright);
            Root.localScale = Vector3.one * size;
        }

        /// <summary>What it walks with (rooms/walk.kpk).</summary>
        internal void Learn(GamePack strides, int clip)
        {
            rider.Learn(Stride, strides, strides.Document.rider.clips[clip], 400);
            walks = true;
        }

        public void Show(float deltaTime, bool walking = false)
        {
            var frame = new RiderFrame { motorcycle = true, begin = walking && walks ? Stride : 0 };
            rider.Show(frame, deltaTime);
            wear?.Show(frame, deltaTime);
        }

        float Lowest() => Lowest(Root);

        /// <summary>
        /// The lowest point of a figure or kart, bent parts as they are at rest: so the web client stands it on the floor. The lights of a kart and what is `without` do not count.
        /// With a `side` of -1 it is the highest, as a negative number.
        /// </summary>
        internal static float Lowest(Transform root, Predicate<Transform> without = null, int side = 1)
        {
            float low = float.MaxValue;
            foreach (var part in root.GetComponentsInChildren<Renderer>())
            {
                if (part.name == "Outline" || part.name.StartsWith("Lamp ") || without?.Invoke(part.transform) == true) continue;
                var box = part is SkinnedMeshRenderer skin ? skin.sharedMesh.bounds : part.GetComponent<MeshFilter>().sharedMesh.bounds;
                for (int i = 0; i < 8; i++)
                    low = Mathf.Min(low, side * part.transform.TransformPoint(box.center + Vector3.Scale(box.extents, new Vector3(i % 2 * 2 - 1, i / 2 % 2 * 2 - 1, i / 4 * 2 - 1))).y);
            }
            return low;
        }

        public void Dispose()
        {
            gone = true;
            wear?.Dispose();
            wear = null;
            if (Root) UnityEngine.Object.Destroy(Root.gameObject);
            pack.Dispose();
        }
    }

    /// <summary>Where a phone page wants a driver: the spot between its feet in the page's pixels (1280 × 720).</summary>
    public readonly struct DriverSpot
    {
        public readonly Outfit outfit;
        public readonly Vector2 feet;
        /// <summary>How far it is turned from the camera, in degrees, and its height next to that of most drivers.</summary>
        public readonly float yaw, size;
        public DriverSpot(Outfit outfit, float x, float y, float yaw = 0, float size = 1) => (this.outfit, feet, this.yaw, this.size) = (outfit, new Vector2(x, y), yaw, size);
    }

    /// <summary>The drivers that the phone's pages show in the view behind them.</summary>
    public sealed class LobbyDrivers : MonoBehaviour
    {
        /// <summary>Next to the kart in the lobby they are larger than life, as in the mobile game.</summary>
        const float Size = 1.12f;

        sealed class Place
        {
            public DriverOnFoot driver;
            public Outfit shown, asked;
            public bool busy, known;
            public GameObject shadow;
        }
        readonly List<Place> places = new();
        Material shade;
        Mesh sheet;

        /// <summary>Stands them on the ground, where `ground` finds a page's pixel; without spots nobody is seen.</summary>
        public void Show(IReadOnlyList<DriverSpot> spots, string server, Func<Vector2, Vector3> ground, Quaternion facing)
        {
            for (int i = 0; i < Math.Max(places.Count, spots?.Count ?? 0); i++)
            {
                if (i == places.Count) places.Add(new Place { shadow = Shadow() });
                var place = places[i];
                bool on = i < (spots?.Count ?? 0);
                if (on)
                {
                    var outfit = Looks(spots[i].outfit);
                    if (!place.busy && !(place.known && place.asked.Equals(outfit))) Fetch(place, outfit, server);
                }
                // While another is on the way the last one stays, but only for the same person.
                bool seen = on && place.driver != null && place.shown.character == spots[i].outfit.character;
                place.driver?.Root.gameObject.SetActive(seen);
                place.shadow.SetActive(seen);
                if (!seen) continue;
                var (floor, size) = (ground(spots[i].feet), Size * spots[i].size);
                place.driver.Place(floor, facing * Quaternion.Euler(0, spots[i].yaw, 0), size);
                place.driver.Show(Time.deltaTime);
                place.shadow.transform.position = floor + Vector3.up * 0.015f;
                place.shadow.transform.localScale = new Vector3(size, 1, size * 0.8f);
            }
        }

        /// <summary>Only what is seen on a driver on foot: another kart is no reason to fetch it anew.</summary>
        static Outfit Looks(Outfit outfit) => new(0, outfit.character, outfit.worn != null && outfit.worn.ContainsKey(52) ? outfit.paint : 0, outfit.dye, outfit.worn);

        async void Fetch(Place place, Outfit outfit, string server)
        {
            (place.busy, place.known, place.asked) = (true, true, outfit);
            try
            {
                var driver = await DriverOnFoot.Create(transform, outfit, server, KartStage.Layer);
                if (!this) { driver.Dispose(); return; }
                place.driver?.Dispose();
                (place.driver, place.shown) = (driver, outfit);
                if (outfit.worn != null) await driver.Dress(outfit.worn, server);
            }
            catch (Exception error) { Debug.LogWarning($"no driver {outfit.character} behind the page: {error.Message}"); }
            finally { place.busy = false; }
        }

        void OnDestroy()
        {
            foreach (var place in places) place.driver?.Dispose();
            if (shade) { Destroy(shade.GetTexture("_BaseMap")); Destroy(shade); }
            if (sheet) Destroy(sheet);
        }

        GameObject Shadow()
        {
            if (!sheet)
            {
                const int size = 64;
                var soft = new Texture2D(size, size, TextureFormat.RGBA32, true) { name = "Shadow", wrapMode = TextureWrapMode.Clamp };
                for (int i = 0; i < size * size; i++)
                {
                    float away = new Vector2((i % size + 0.5f) / size * 2 - 1, (i / size + 0.5f) / size * 2 - 1).magnitude;
                    soft.SetPixel(i % size, i / size, new Color(0.03f, 0.05f, 0.12f, 0.55f * Mathf.SmoothStep(1, 0, Mathf.InverseLerp(0.25f, 1, away))));
                }
                soft.Apply();
                var white = new[] { Color.white, Color.white, Color.white, Color.white };
                sheet = new Mesh { name = "Shadow", vertices = new Vector3[] { new(-0.75f, 0, -0.75f), new(0.75f, 0, -0.75f), new(-0.75f, 0, 0.75f), new(0.75f, 0, 0.75f) },
                    uv = new Vector2[] { new(0, 0), new(1, 0), new(0, 1), new(1, 1) }, uv2 = new Vector2[4], colors = white, triangles = new[] { 0, 2, 1, 2, 3, 1 } };
                shade = new Material(GamePack.LoadShader("KartSprite")) { renderQueue = 2900 };
                shade.SetTexture("_BaseMap", soft);
                shade.SetFloat("_SrcBlend", (float)BlendMode.SrcAlpha);
                shade.SetFloat("_DstBlend", (float)BlendMode.OneMinusSrcAlpha);
            }
            var part = new GameObject("Driver's shadow", typeof(MeshFilter), typeof(MeshRenderer)) { layer = KartStage.Layer };
            part.transform.SetParent(transform, false);
            part.GetComponent<MeshFilter>().sharedMesh = sheet;
            part.GetComponent<MeshRenderer>().sharedMaterial = shade;
            return part;
        }
    }
}
