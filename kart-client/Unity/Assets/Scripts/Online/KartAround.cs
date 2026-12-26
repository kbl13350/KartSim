using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

namespace KartClient
{
    /// <summary>
    /// What a kart has around it at all times, as the web client's vehicle.js draws it: its shadow on the road (class fr), its
    /// lamps (s6) and the smoke of its exhaust (rv).
    /// </summary>
    public sealed class KartAround
    {
        /// <summary>Where a movement from a point first meets the road.</summary>
        public delegate bool RoadRay(Vector3 from, Vector3 movement, out Vector3 point, out Vector3 normal);

        /// <summary>The track's own ray; without it the shadow lies on the plane the wheels stand on.</summary>
        public RoadRay Road;
        /// <summary>The pedals held now: the front lamps burn while driving forwards, the rear ones backwards.</summary>
        public bool Forward, Reverse;
        /// <summary>In a race the exhaust smokes; a kart that is only looked at has its engine off.</summary>
        public bool Running;
        /// <summary>False while the kart's body is not to be seen.</summary>
        public bool Shadow = true;
        /// <summary>Some of the web client's pages show the kart without it.</summary>
        internal bool Floats;

        /// <summary>The shadow comes right after what is 2000 m away, before everything else that is seen through (ca(…, 2e3) in the web client).</summary>
        internal int ShadowOrder { set { if (shadowPlace && shadowPlace.sortingOrder != value) shadowPlace.sortingOrder = value; } }
        /// <summary>The lamps of the other racers' karts are hidden by what stands before them, those of the own kart never.</summary>
        public bool Others { set { foreach (var lamp in lamps) lamp.material.SetFloat("_ZTest", (float)(value ? CompareFunction.LessEqual : CompareFunction.Always)); } }

        sealed class Lamp { public PackLamp source; public GameObject glow; public Material material; public bool on; public float since; }
        struct Puff { public Vector3 position, blown, driven; public float blownSpeed, drivenSpeed, scale, shownScale, alpha; }

        const int Puffs = 10;
        readonly GamePack pack;
        readonly Transform scene, body;
        readonly List<Lamp> lamps = new();
        readonly List<Puff> puffs = new();
        readonly GameObject shadow, smoke;
        readonly Mesh shadowMesh, smokeMesh;
        readonly UnityEngine.Rendering.SortingGroup shadowPlace;
        readonly Vector3[] corners = new Vector3[4], places = new Vector3[Puffs * 4];
        readonly Vector2[] spread = new Vector2[Puffs * 4];
        readonly Color[] shade = new Color[Puffs * 4];
        float sinceSmoke;

        public KartAround(GamePack pack, Transform[] nodes, Transform kart)
        {
            this.pack = pack;
            var document = pack.Document;
            scene = nodes[1];
            if (document.shadow?.rectangle?.Length == 4)
            {
                body = nodes[document.shadow.node];
                shadowMesh = pack.Owned(new Mesh { name = "Shadow", vertices = corners, uv = new Vector2[] { new(0, 0), new(1, 0), new(0, 1), new(1, 1) },
                    uv2 = new Vector2[4], colors = new[] { Color.white, Color.white, Color.white, Color.white }, triangles = new[] { 0, 1, 2, 2, 1, 3 } });
                shadow = Part("Shadow", kart, shadowMesh, document.shadow.texture, BlendMode.SrcAlpha, BlendMode.OneMinusSrcAlpha, 2900);
                (shadowPlace = shadow.AddComponent<UnityEngine.Rendering.SortingGroup>()).sortAtRoot = true;
            }
            foreach (var source in document.lamps ?? System.Array.Empty<PackLamp>())
            {
                float half = source.size / 2;
                Vector3 Normal(int at) => new(-source.normals[at], source.normals[at + 1], source.normals[at + 2]);
                T[] Four<T>(T value) => new[] { value, value, value, value };
                var mesh = pack.Owned(new Mesh { name = "Lamp", vertices = new Vector3[4], uv = new Vector2[] { new(0, 0), new(1, 0), new(0, 1), new(1, 1) },
                    uv2 = new Vector2[] { new(-half, -half), new(half, -half), new(-half, half), new(half, half) }, colors = Four(Color.white),
                    normals = Four(Normal(0)), tangents = Four((Vector4)Normal(3)), triangles = new[] { 0, 1, 2, 2, 1, 3 }, bounds = new Bounds(Vector3.zero, Vector3.one * (source.size * 1.5f)) });
                mesh.SetUVs(2, Four(Normal(6)));
                var glow = Part($"Lamp {source.slot}", nodes[source.node], mesh, source.texture, BlendMode.SrcColor, BlendMode.One, 3900);
                var material = glow.GetComponent<MeshRenderer>().sharedMaterial;
                material.SetFloat("_OneSided", 1);
                lamps.Add(new Lamp { source = source, glow = glow, material = material });
            }
            Others = false;
            if (document.exhausts?.Length > 0)
            {
                var uv = new Vector2[Puffs * 4];
                var triangles = new int[Puffs * 6];
                for (int i = 0; i < Puffs; i++)
                {
                    (uv[i * 4], uv[i * 4 + 1], uv[i * 4 + 2], uv[i * 4 + 3]) = (new(0, 0), new(0, 1), new(1, 0), new(1, 1));
                    int at = 0;
                    foreach (int corner in new[] { 0, 1, 2, 1, 3, 2 }) triangles[i * 6 + at++] = i * 4 + corner;
                }
                smokeMesh = pack.Owned(new Mesh { name = "Smoke", vertices = places, uv = uv, triangles = triangles, bounds = new Bounds(Vector3.zero, Vector3.one * 1e5f) });
                smoke = Part("Smoke", kart, smokeMesh, document.smoke, BlendMode.SrcAlpha, BlendMode.OneMinusSrcAlpha, 3000);
            }
        }

        GameObject Part(string name, Transform parent, Mesh mesh, int texture, BlendMode source, BlendMode destination, int queue)
        {
            var material = pack.Owned(new Material(GamePack.LoadShader("KartSprite")) { renderQueue = queue });
            material.SetTexture("_BaseMap", pack.Picture(texture));
            material.SetFloat("_SrcBlend", (float)source);
            material.SetFloat("_DstBlend", (float)destination);
            pack.Cover(material);
            var part = new GameObject(name, typeof(MeshFilter), typeof(MeshRenderer));
            part.transform.SetParent(parent, false);
            part.GetComponent<MeshFilter>().sharedMesh = mesh;
            part.GetComponent<MeshRenderer>().sharedMaterial = material;
            part.SetActive(false);
            return part;
        }

        public void Reset()
        {
            puffs.Clear();
            sinceSmoke = 1000;
            foreach (var lamp in lamps) (lamp.on, lamp.since) = (false, 0);
        }

        public void Show(in KartState state, float deltaTime)
        {
            if (shadow) shadow.SetActive(Shadow && !Floats && state.motionMode is not (2 or 3) && LayShadow(state));
            foreach (var lamp in lamps)
            {
                var source = lamp.source;
                lamp.since += deltaTime * 1000;
                if (!source.blink) lamp.on = source.lit || (source.slot < 2 ? Forward : Reverse);
                else if (lamp.since > (lamp.on ? source.onMs : source.offMs)) (lamp.on, lamp.since) = (!lamp.on, 0);
                lamp.glow.SetActive(lamp.on);
            }
            if (!smoke) return;
            // No smoke in any kind of booster.
            smoke.SetActive(Running && state.physicsState is 0 or 7 or 11 or 15 or 16 && state.exceedActive == 0);
            if (Running) Smoke(state, deltaTime);
        }

        bool LayShadow(in KartState state)
        {
            var plane = new Plane(state.wheelNormal.sqrMagnitude > 0.1f ? state.wheelNormal.normalized : Vector3.up, state.position);
            var (box, middle) = (pack.Document.shadow.rectangle, Vector3.zero);
            for (int i = 0; i < 4; i++)
            {
                float x = -box[(i & 1) * 2], y = box[(i >> 1) * 2 + 1];
                Vector3 from = body.TransformPoint(new Vector3(x * 0.824f, y * 0.824f, 0.5f)), movement = body.TransformPoint(new Vector3(x * 0.2f, y * 0.2f, -20)) - from;
                Vector3 point, normal = plane.normal;
                if (Road != null)
                {
                    if (!Road(from, movement, out point, out normal)) return false;
                }
                else if (state.grounded != 0 && plane.Raycast(new Ray(from, movement), out float far)) point = from + movement.normalized * far;
                else return false;
                corners[i] = point + normal * 0.025f;
                middle += corners[i] / 4;
            }
            if ((corners[0] - corners[2]).sqrMagnitude > 25 || (corners[1] - corners[3]).sqrMagnitude > 25) return false;
            for (int i = 0; i < 4; i++) corners[i] = middle + (corners[i] - middle) * 1.25f;
            shadow.transform.SetPositionAndRotation(Vector3.zero, Quaternion.identity);
            shadowMesh.vertices = corners;
            shadowMesh.RecalculateBounds();
            return true;
        }

        void Smoke(in KartState state, float deltaTime)
        {
            for (int i = puffs.Count - 1; i >= 0; i--)
            {
                var puff = puffs[i];
                puff.position += (puff.blown * puff.blownSpeed + puff.driven * puff.drivenSpeed) * deltaTime;
                // The web client slows them down by a tenth in every picture; here for 60 in a second.
                puff.drivenSpeed *= Mathf.Pow(0.9f, deltaTime * 60);
                puff.alpha -= 750 * deltaTime;
                puff.shownScale = puff.scale;
                puff.scale += 7 * deltaTime;
                if (puff.alpha > 0) puffs[i] = puff; else puffs.RemoveAt(i);
            }
            sinceSmoke += deltaTime * 1000;
            if (sinceSmoke > 120 - (int)(state.speedKmh * 0.3f))
            {
                sinceSmoke = 0;
                float speed = state.velocity.magnitude;
                for (int i = 0; i < pack.Document.exhausts.Length; i += 3)
                {
                    float aside = Random.Range(-0.1f, 0.1f);
                    var blown = (scene.rotation * new Vector3(-aside, 1, aside)).normalized;
                    var port = scene.TransformPoint(new Vector3(-pack.Document.exhausts[i], pack.Document.exhausts[i + 1], pack.Document.exhausts[i + 2]));
                    if (puffs.Count == Puffs) puffs.RemoveAt(0);
                    puffs.Add(new Puff { position = port + blown * Random.Range(0, 0.1f), blown = blown, driven = state.velocity.normalized,
                        blownSpeed = 5, drivenSpeed = speed, scale = 1, shownScale = 1, alpha = 125 });
                }
            }
            smoke.transform.SetPositionAndRotation(Vector3.zero, Quaternion.identity);
            for (int i = 0; i < Puffs; i++)
                for (int corner = 0; corner < 4; corner++)
                {
                    int at = i * 4 + corner;
                    var puff = i < puffs.Count ? puffs[i] : default;
                    places[at] = puff.position;
                    spread[at] = new Vector2((corner & 1) * 2 - 1, (corner >> 1) * 2 - 1) * (0.13f * puff.shownScale);
                    shade[at] = new Color(1, 1, 1, puff.alpha / 255);
                }
            smokeMesh.vertices = places;
            smokeMesh.uv2 = spread;
            smokeMesh.colors = shade;
        }
    }
}
