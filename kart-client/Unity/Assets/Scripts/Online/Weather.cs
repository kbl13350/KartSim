using System;
using UnityEngine;
using UnityEngine.Rendering;
using Random = UnityEngine.Random;

namespace KartClient
{
    /// <summary>
    /// Rain, snow and the sun's flare of one track, as the web client shows them (rain-screen-effect.ts, snow-screen-effect.ts,
    /// lens-flare.ts). Parts of the course turn them on and off: under a roof it does not rain.
    /// </summary>
    sealed class Weather
    {
        const float Near = 1.5f;       // of the web client's camera
        const float Front = Near * 1.01f;
        const int Fade = 1500;         // milliseconds
        const float High = 900;        // of the picture the web client counts its pixels in; that is always 16:9

        struct Drop { public bool falls; public Vector3 at; public float size, speed, u; public int left; }

        sealed class Fall
        {
            public bool snow, on;
            public int fade, waited, due;
            public readonly Drop[] drops = new Drop[200];
            public Sheet sheet;

            public void Turn(bool to) { fade = to && !on ? Fade : to ? fade : 0; on = to; }
            /// <summary>As at the start of a race: snow is there at once, rain comes slowly where it comes by itself.</summary>
            public void Begin(bool to) { Array.Clear(drops, 0, drops.Length); fade = waited = due = 0; on = snow; if (!snow) Turn(to); }
        }

        /// <summary>Squares given anew for every picture.</summary>
        sealed class Sheet
        {
            public readonly Vector3[] points;
            public readonly Color[] colors;
            public readonly Vector2[] uvs;
            public int count;
            readonly Mesh mesh = new();
            readonly MeshRenderer renderer;

            public Sheet(string name, int squares, Transform parent, Texture picture, BlendMode source, BlendMode destination, CompareFunction depth, Vector2 cut)
            {
                points = new Vector3[squares * 4]; colors = new Color[squares * 4]; uvs = new Vector2[squares * 4];
                var corners = new int[squares * 6];
                for (int i = 0; i < corners.Length; i++) corners[i] = i / 6 * 4 + (i % 6) switch { 0 or 3 => 0, 1 => 1, 2 or 4 => 2, _ => 3 };
                mesh.MarkDynamic();
                mesh.vertices = points;
                mesh.triangles = corners;
                mesh.bounds = new Bounds(Vector3.zero, Vector3.one * 1e6f);
                var part = new GameObject(name, typeof(MeshFilter), typeof(MeshRenderer));
                part.transform.SetParent(parent, false);
                part.GetComponent<MeshFilter>().sharedMesh = mesh;
                renderer = part.GetComponent<MeshRenderer>();
                var material = new Material(GamePack.LoadShader("KartWeather"));
                if (picture) material.mainTexture = picture;
                material.SetFloat("_SrcBlend", (float)source);
                material.SetFloat("_DstBlend", (float)destination);
                material.SetFloat("_ZTest", (float)depth);
                material.SetVector("_Cut", cut);
                renderer.sharedMaterial = material;
                renderer.enabled = false;
            }

            /// <summary>A square around a point of the camera's picture (-1 to 1 both ways), so far away.</summary>
            public void Put(in Eye eye, float left, float right, float bottom, float top, float depth, float u0, float v0, float u1, float v1, Color color)
            {
                int at = count++ * 4;
                points[at] = eye.At(left, top, depth); points[at + 1] = eye.At(left, bottom, depth);
                points[at + 2] = eye.At(right, bottom, depth); points[at + 3] = eye.At(right, top, depth);
                uvs[at] = new Vector2(u0, v0); uvs[at + 1] = new Vector2(u0, v1); uvs[at + 2] = new Vector2(u1, v1); uvs[at + 3] = new Vector2(u1, v0);
                for (int i = 0; i < 4; i++) colors[at + i] = color;
            }

            public void Draw()
            {
                renderer.enabled = count > 0;
                if (count == 0) return;
                Array.Clear(points, count * 4, points.Length - count * 4);
                mesh.SetVertices(points); mesh.SetColors(colors); mesh.SetUVs(0, uvs);
                count = 0;
            }

            public void Dispose() { UnityEngine.Object.Destroy(mesh); UnityEngine.Object.Destroy(renderer.sharedMaterial); }
        }

        readonly struct Eye
        {
            readonly Vector3 place, right, up, forward;
            readonly float wide, high;

            public Eye(Camera camera)
            {
                var view = camera.transform;
                (place, right, up, forward) = (view.position, view.right, view.up, view.forward);
                high = Mathf.Tan(camera.fieldOfView * Mathf.Deg2Rad / 2);
                wide = high * camera.aspect;
            }

            public Vector3 At(float x, float y, float depth) => place + (right * (x * wide) + up * (y * high) + forward) * depth;

            public Vector3 Seen(Vector3 point)
            {
                point -= place;
                float depth = Vector3.Dot(point, forward);
                return new Vector3(Vector3.Dot(point, right) / (depth * wide), Vector3.Dot(point, up) / (depth * high), depth);
            }
        }

        // For each square of the flare: where on the line through the middle, size, its part of the picture, shift.
        static readonly float[,] flares =
        {
            { 1, 1.5f, 0, 0, 0, 0.5f, 0.5f, 0 }, { 0.8f, 0.125f, 0, 0.5f, 0.25f, 0.75f, 0.5f, 0 }, { 0.7f, 0.2f, 0, 0.5f, 0.25f, 0.75f, 0.5f, 0 },
            { 0.5f, 0.3f, 0, 0.5f, 0, 0.75f, 0.25f, 0 }, { 0.333f, 0.25f, 0, 0, 0.5f, 0.5f, 1, 0 }, { 0.125f, 0.125f, 0, 0.5f, 0, 0.75f, 0.25f, 0 },
            { -0.181f, 0.25f, 0, 0.75f, 0, 1, 0.25f, 0 }, { -0.25f, 0.4f, 0, 0.5f, 0.25f, 0.75f, 0.5f, 0.1f }, { -0.4f, 0.5f, 0, 0, 0.5f, 0.5f, 1, 0.125f },
            { -0.8f, 1, 0, 0, 0.5f, 0.5f, 1, 0.25f },
        };

        readonly PackWeather source;
        readonly string[] surfaces;
        readonly float far;
        readonly Fall rain;
        Fall snow;
        readonly Sheet flare;
        readonly Vector3 sun;
        bool shines;
        int section = -1;
        double last;
        uint seen;

        public Weather(GamePack pack, Transform parent)
        {
            var document = pack.Document;
            (source, surfaces, far) = (document.weather, document.surfaces, document.cameraFar);
            if (source.rain) rain = new Fall { sheet = new Sheet("Rain", 200, parent, null, BlendMode.SrcAlpha, BlendMode.OneMinusSrcAlpha, CompareFunction.LessEqual, default) };
            if (source.snow) Whiten(parent, pack.Picture(source.snowPicture));
            Begin();
            if (!source.flare) return;
            flare = new Sheet("Flare", flares.GetLength(0), parent, pack.Picture(source.flarePicture), BlendMode.SrcColor, BlendMode.One, CompareFunction.LessEqual, default);
            sun = new Vector3(-source.sun[0], source.sun[1], source.sun[2]);
        }

        /// <summary>With this picture of the flakes it can snow, and it does until somebody says no.</summary>
        internal void Whiten(Transform parent, Texture flakes) => snow = new Fall { snow = true, on = true, sheet = new Sheet("Snow", 200, parent, flakes, BlendMode.SrcAlpha, BlendMode.OneMinusSrcAlpha, CompareFunction.Always, new Vector2(0.3f, 0.65f)) };

        /// <summary>As the web client begins every race; its clock then starts at 0.</summary>
        internal void Begin()
        {
            rain?.Begin(source.rainOnStart);
            snow?.Begin(true);
            (shines, section, last, seen) = (false, -1, 0, 0);
        }

        bool ordered, wet, white;
        /// <summary>
        /// Whether it rains and snows is told from outside, and no more by the course. Only a change is heard, as in the web client:
        /// it snows in 卡丁城 from the first moment on, also under a clear sky, until the first snow of its clock ends.
        /// </summary>
        public void Order(bool rains, bool snows)
        {
            ordered = true;
            if (rains != wet) rain?.Turn(rains);
            if (snows != white) snow?.Turn(snows);
            (wet, white) = (rains, snows);
        }

        /// <summary>A clock that runs back is a race that starts again.</summary>
        public void Show(double ms, int place, Camera camera)
        {
            if (ms < last) Begin();
            last = ms;
            if (section < 0) section = place;
            else if (place != section) Enter(place);
            var eye = new Eye(camera);
            // Whole milliseconds; what fell stays where it is while the clock stands.
            uint now = unchecked((uint)(long)ms);
            if (now != seen)
            {
                int elapsed = (int)Math.Min(1000, unchecked(now - seen));
                seen = now;
                if (rain != null) Move(rain, elapsed, eye, camera.aspect);
                if (snow != null) Move(snow, elapsed, eye, camera.aspect);
            }
            if (flare != null) Shine(eye, camera.aspect);
        }

        void Enter(int place)
        {
            string Of(int at) => surfaces != null && at >= 0 && at < surfaces.Length ? surfaces[at] : "";
            string from = Of(section), to = Of(place);
            section = place;
            if (from == to || ordered) return;
            foreach (var (name, inside) in new[] { (from, false), (to, true) })
            {
                if (name is "norain" or "rail, norain") rain?.Turn(!inside);
                else if (name == "nosnow") snow?.Turn(!inside);
                else if (name == "lensflare") shines = inside;
            }
        }

        void Move(Fall fall, int elapsed, in Eye eye, float aspect)
        {
            bool snow = fall.snow;
            fall.fade = Math.Max(0, fall.fade - elapsed);
            float shown = 1 - fall.fade / (float)Fade, wide = High * aspect;
            fall.waited += elapsed;
            int due = fall.due;
            if (fall.waited > (snow ? 500 : 300)) { due += fall.waited >> 7; fall.waited = 0; }
            fall.due = 0;
            float wind = Random.Range(-25, 25) * elapsed * 0.001f;
            for (int i = 0; i < fall.drops.Length; i++)
            {
                ref var drop = ref fall.drops[i];
                if (!drop.falls)
                {
                    if (!fall.on || due <= 0) continue;
                    due--;
                    float depth = 10 + Random.Range(0, 100) * 1.9f;
                    drop = new Drop
                    {
                        falls = true, at = eye.At(Random.Range(0, 200) * 0.01f - 1, Random.Range(0, 200) * 0.01f - (snow ? 1 : 0.5f), depth),
                        size = snow ? Random.Range(5, 12) : Random.Range(10, 24), speed = snow ? Random.Range(40, 80) : Random.Range(300, 600),
                        left = Random.Range(2000, snow ? 7000 : 5000), u = Random.Range(0, 2) * 0.5f,
                    };
                }
                if (drop.left <= elapsed) { drop.falls = false; fall.due++; continue; }
                drop.left -= elapsed;
                drop.at += new Vector3(wind * Random.Range(0, 20) * 0.05f, -drop.speed * elapsed * 0.001f, wind * Random.Range(0, 20) * 0.05f);
                var seen = eye.Seen(drop.at);
                float aside = snow ? 1 : 1.2f;
                // One that leaves the picture is counted here and once more when its time is up in the next one. So each of them brings two:
                // that is how the web client's picture fills within seconds.
                if (seen.z < Near || seen.z > far || Mathf.Abs(seen.x) > aside || seen.y < -1 || seen.y > (snow ? 1 : 1.5f)) { drop.left = 0; fall.due++; continue; }
                float size = (1.8f - far * (seen.z - Near) / (seen.z * (far - Near))) * drop.size, alpha = Mathf.Min(1, drop.left * 0.001f) * shown;
                float half = snow ? size * 4 / wide : Mathf.Max(1, size * 0.12f) / wide, tall = size * (snow ? 16 : 4.8f) / High;
                fall.sheet.Put(eye, seen.x - half, seen.x + half, seen.y - tall, seen.y + tall, seen.z, drop.u - 0.5f, 0, drop.u, 0.5f,
                    snow ? new Color(1, 1, 1, alpha) : new Color(0.85f, 0.9f, 1, alpha * 0.45f));
            }
            fall.sheet.Draw();
        }

        void Shine(in Eye eye, float aspect)
        {
            var seen = eye.Seen(sun);
            if (shines && seen.z > 1e-5f && Mathf.Abs(seen.x) <= 1 && Mathf.Abs(seen.y) <= 1)
                for (int i = 0; i < flares.GetLength(0); i++)
                {
                    float x = seen.x * flares[i, 0], y = seen.y * flares[i, 0], half = flares[i, 1] * 0.4f, tall = half * aspect, shift = seen.x * flares[i, 7];
                    flare.Put(eye, x - half, x + half, y - tall, y + tall, Front, flares[i, 3], flares[i, 4], flares[i, 5], flares[i, 6], Color.white);
                    // Only the upper two corners are shifted.
                    int at = (flare.count - 1) * 4;
                    flare.points[at] = eye.At(x - half + shift, y + tall, Front);
                    flare.points[at + 3] = eye.At(x + half + shift, y + tall, Front);
                }
            flare.Draw();
        }

        public void Dispose() { rain?.sheet.Dispose(); snow?.sheet.Dispose(); flare?.Dispose(); }
    }
}
