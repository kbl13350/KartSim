using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in by JsonUtility
    public partial class PackDocument { public PackCity city; }
    /// <summary>items/city.kpk (tools/city.py): what 卡丁城 needs beside its scenery.</summary>
    [Serializable] public sealed class PackCity { public PackBlob roads, kerbs, nav, city, dusk, night, minimap, snow, tank, full, half, low, loading1, loading2; }
#pragma warning restore 0649

    /// <summary>The map of 卡丁城 (city-coordinates.ts, city-track.ts): x to the east, z to the south, y up; the scene is moved and mirrored against it.</summary>
    static class CityData
    {
        public const string Track = "kartcity";
        /// <summary>Every kart, driver and walker is half as large as elsewhere.</summary>
        public const float Scale = 0.5f;

        public sealed class Road { public string name, type; public bool closed; public double[][] points; }
        public sealed class District { public string id, name; public double[][] polygon; }
        public sealed class Place
        {
            public string id, name, kind, desc;
            public double x, y, z, heading;
            public double[][] zone;
            /// <summary>Where a kart stands to be filled up.</summary>
            public CityPose? park;
            public int number;
        }

        static PackData pack;
        static JObject text;

        public static double OffsetX { get; private set; }
        public static double OffsetZ { get; private set; }
        public static double SeaLevel { get; private set; }
        /// <summary>Of the whole map: the small map's picture shows it with its longer side.</summary>
        public static double MiddleX { get; private set; }
        public static double MiddleZ { get; private set; }
        public static double LongSide { get; private set; }
        public static WebMap SmallMap => new() { centerX = (float)(MiddleX + OffsetX), centerY = -(float)(MiddleZ - OffsetZ), scale = (float)(944 / LongSide) };
        /// <summary>x z y tx tz of a sample about every ten metres of all roads.</summary>
        public static double[] Samples { get; private set; }
        public static int[] Kerbs { get; private set; }
        public static Road[] Roads { get; private set; }
        public static District[] Districts { get; private set; }
        public static Place[] Places { get; private set; }
        public static JObject Network => (JObject)text["network"];
        public static JArray People => (JArray)text["people"];
        public static JObject Quests => (JObject)text["quests"];
        public static JArray Songs => (JArray)text["songs"];
        public static byte[] Nav => pack.Bytes(pack.Document.city.nav).ToArray();

        /// <summary>Fetches and opens it, once.</summary>
        public static async Awaitable Load(string server, Action<float> progress = null)
        {
            if (text != null) return;
            pack ??= await Content.Get("items", Content.Item("city") ?? throw new InvalidDataException("这个版本还没有卡丁城，请把游戏更新到最新版本"), server, progress);
            await Awaitable.BackgroundThreadAsync();
            try
            {
                var of = pack.Document.city;
                var read = JObject.Parse(Encoding.UTF8.GetString(pack.Bytes(of.city)));
                Samples = MemoryMarshal.Cast<byte, double>(pack.Bytes(of.roads)).ToArray();
                Kerbs = MemoryMarshal.Cast<byte, int>(pack.Bytes(of.kerbs)).ToArray();
                var map = read["map"];
                (OffsetX, OffsetZ, SeaLevel) = (-(double)map["extent"][0][0], (double)map["extent"][1][1], (double)map["seaLevel"]);
                double x0 = (double)map["extent"][0][0], z0 = (double)map["extent"][0][1], x1 = (double)map["extent"][1][0], z1 = (double)map["extent"][1][1];
                (MiddleX, MiddleZ, LongSide) = ((x0 + x1) / 2, (z0 + z1) / 2, Math.Max(x1 - x0, z1 - z0));
                Roads = map["roads"].Select(road => new Road { name = (string)road["name"], type = (string)road["type"], closed = (bool?)road["closed"] == true, points = Points(road["points"]) }).ToArray();
                Districts = map["districts"].Select(one => new District { id = (string)one["id"], name = (string)one["name"], polygon = Points(one["polygon"]) }).ToArray();
                Places = map["pois"].Select(one => new Place
                {
                    id = (string)one["id"], name = (string)one["name"], kind = (string)one["kind"], desc = (string)one["desc"], number = (int?)one["n"] ?? 0,
                    x = (double)one["at"][0], z = (double)one["at"][1], y = (double)one["y"], heading = (double?)one["heading"] ?? 0,
                    zone = one["zone"] is JArray zone ? Points(zone) : null,
                    park = one["park"] is JObject park ? new CityPose { x = (double)park["at"][0], z = (double)park["at"][1], y = (double)park["y"], heading = (double)park["heading"] } : null,
                }).ToArray();
                text = read;
            }
            finally { await Awaitable.MainThreadAsync(); }
        }

        static double[][] Points(JToken list) => list.Select(point => point.Select(value => (double)value).ToArray()).ToArray();

        /// <summary>A picture of the pack; whoever asks destroys it.</summary>
        /// <summary>`sky`: the web client marks it as sRGB and draws what the graphics card makes of it, light, which is darker than its numbers (city-atmosphere.ts).</summary>
        public static Texture2D Picture(PackBlob part, bool sky = false)
        {
            var picture = new Texture2D(2, 2, TextureFormat.RGBA32, sky) { wrapMode = TextureWrapMode.Clamp, anisoLevel = sky ? 4 : 1 };
            picture.LoadImage(pack.Bytes(part).ToArray(), !sky);
            if (!sky) return picture;
            var pixels = picture.GetPixels32();
            var light = new byte[256];
            for (int i = 0; i < 256; i++) light[i] = (byte)Mathf.RoundToInt(Mathf.GammaToLinearSpace(i / 255f) * 255);
            for (int i = 0; i < pixels.Length; i++) pixels[i] = new Color32(light[pixels[i].r], light[pixels[i].g], light[pixels[i].b], pixels[i].a);
            picture.SetPixels32(pixels);
            picture.Apply(true, true);
            return picture;
        }
        public static PackCity Parts => pack.Document.city;

        // ---- places

        /// <summary>In the scene.</summary>
        public static Vector3 World(double x, double y, double z) => new((float)-(x + OffsetX), (float)y, (float)(z - OffsetZ));
        public static Vector3 World(in CityPose pose) => World(pose.x, pose.y, pose.z);
        /// <summary>On the map.</summary>
        public static (double x, double z) Design(Vector3 scene) => (-(double)scene.x - OffsetX, scene.z + OffsetZ);
        public static Quaternion Turn(double heading) => Quaternion.Euler(0, 180 + (float)heading, 0);
        public static double Heading(Vector3 forward)
        {
            double degrees = Math.Atan2(-forward.x, -forward.z) * 180 / Math.PI;
            return (degrees % 360 + 360) % 360;
        }
        public static CityPose PoseOf(Vector3 at, Vector3 forward) { var (x, z) = Design(at); return new CityPose { x = x, y = at.y, z = z, heading = Heading(forward) }; }

        public static string DistrictAt(double x, double z) => Districts.FirstOrDefault(one => Inside(x, z, one.polygon))?.name;

        /// <summary>Whether a point lies inside of a polygon (even and odd crossings).</summary>
        public static bool Inside(double x, double z, double[][] polygon)
        {
            bool inside = false;
            for (int i = 0, j = polygon.Length - 1; i < polygon.Length; j = i++)
            {
                double xi = polygon[i][0], zi = polygon[i][1], xj = polygon[j][0], zj = polygon[j][1];
                if (zi > z != zj > z && x < (xj - xi) * (z - zi) / (zj - zi) + xi) inside = !inside;
            }
            return inside;
        }

        public static double Apart(double ax, double az, double bx, double bz) => Math.Sqrt((ax - bx) * (ax - bx) + (az - bz) * (az - bz));

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        internal static string DevAbout => $"{Samples.Length / 5} samples, {Kerbs.Length} kerbs, {Roads.Length} roads, {Places.Length} places";
#endif
    }
}
