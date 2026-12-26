using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

namespace KartClient
{
    /// <summary>
    /// The renderers for all items of a frame. What is seen through is drawn from far to near by the depth of its origin, and
    /// where that is equal in the order it came (e4 and jm in the web client's formats.js); between the track's own such parts
    /// too. Among those of one sortingOrder Unity goes by the middle of the bounds: they get one each on the way ahead, and
    /// none the same. Of parts of one origin each comes a hair nearer than the one before: pictures in one plane, all turned
    /// to the camera, would flicker through each other.
    /// </summary>
    sealed class ItemDraws
    {
        sealed class One { public Mesh mesh; public Material[] materials; public MaterialPropertyBlock look; public Matrix4x4 place; public float depth; public double exact, apart; public int turn; }
        sealed class Body { public Transform outer, inner; public MeshFilter filter; public MeshRenderer renderer; public Mesh mesh; public Material[] materials; public bool looks; public int order; }
        sealed class Pool { public readonly List<Body> bodies = new(); public int count, shown; }

        readonly Transform root = new GameObject("Item parts").transform;
        readonly List<One> all = new();
        readonly Pool solid = new(), clear = new();
        readonly int layer;
        int count;

        public ItemDraws(int layer = 0) => this.layer = layer;

        public void Solid(Mesh mesh, Material[] materials, MaterialPropertyBlock look, in Matrix4x4 place) => Put(solid, mesh, materials, look, place);

        /// <summary>
        /// `depth` as rounded as the web client's; two of the same are drawn in the order they come. So are two whose `exact` depths
        /// differ by less than `apart`: they have one origin there.
        /// </summary>
        public void Clear(Mesh mesh, Material[] materials, MaterialPropertyBlock look, in Matrix4x4 place, float depth, double exact, double apart)
        {
            if (count == all.Count) all.Add(new One());
            var one = all[count];
            (one.mesh, one.materials, one.look, one.place, one.depth, one.exact, one.apart, one.turn) = (mesh, materials, look, place, depth, exact, apart, count++);
        }

        /// <summary>What was handed over since the last time; nothing else is seen any more.</summary>
        public void Show(Transform view, float far, TrackView track)
        {
            Sort(0, count, false);
            for (int from = 0, to = 0; from < count; from = to)
            {
                for (to++; to < count && Same(all[to - 1], all[to]);) to++;
                Sort(from, to, true);
            }
            float last = 0;
            for (int i = 0; i < count; i++)
            {
                var one = all[i];
                var body = Put(clear, one.mesh, one.materials, one.look, one.place);
                last = Mathf.Max(one.depth, last + Mathf.Max(1e-4f, last * 1e-5f));
                body.renderer.bounds = new Bounds(view.position + view.forward * Mathf.Min(last, far), Vector3.one * 10000);
                int order = track ? track.OrderAt(one.depth) : 0;
                if (body.order != order) body.renderer.sortingOrder = body.order = order;
            }
            count = 0;
            End(solid);
            End(clear);
        }

        static bool Same(One nearer, One further) => nearer.depth == further.depth || Math.Abs(further.exact - nearer.exact) < Math.Max(nearer.apart, further.apart);

        /// <summary>From near to far, or from the last that came to the first; List.Sort leaves garbage in every frame.</summary>
        void Sort(int from, int to, bool turns)
        {
            for (int gap = (to - from) / 2; gap > 0; gap /= 2)
                for (int i = from + gap; i < to; i++)
                {
                    var one = all[i];
                    int at = i;
                    for (; at >= from + gap && (turns ? all[at - gap].turn < one.turn : all[at - gap].depth > one.depth); at -= gap) all[at] = all[at - gap];
                    all[at] = one;
                }
        }

        Body Put(Pool pool, Mesh mesh, Material[] materials, MaterialPropertyBlock look, in Matrix4x4 place)
        {
            if (pool.count == pool.bodies.Count) pool.bodies.Add(New());
            var body = pool.bodies[pool.count++];
            if (body.mesh != mesh) body.filter.sharedMesh = body.mesh = mesh;
            if (body.materials != materials) body.renderer.sharedMaterials = body.materials = materials;
            if (look != null || body.looks) body.renderer.SetPropertyBlock(look);
            body.looks = look != null;
            GamePack.Place(body.outer, body.inner, place);
            if (pool.count > pool.shown) body.renderer.enabled = true;
            return body;
        }

        static void End(Pool pool)
        {
            for (int i = pool.count; i < pool.shown; i++) pool.bodies[i].renderer.enabled = false;
            (pool.shown, pool.count) = (pool.count, 0);
        }

        Body New()
        {
            var outer = new GameObject("Part").transform;
            outer.SetParent(root, false);
            var inner = new GameObject("Mesh", typeof(MeshFilter), typeof(MeshRenderer)).transform;
            inner.SetParent(outer, false);
            inner.gameObject.layer = layer;
            var body = new Body { outer = outer, inner = inner, filter = inner.GetComponent<MeshFilter>(), renderer = inner.GetComponent<MeshRenderer>() };
            (body.renderer.shadowCastingMode, body.renderer.receiveShadows) = (ShadowCastingMode.Off, false);
            (body.renderer.lightProbeUsage, body.renderer.reflectionProbeUsage) = (LightProbeUsage.Off, ReflectionProbeUsage.Off);
            return body;
        }

        public void Dispose() { if (root) UnityEngine.Object.Destroy(root.gameObject); }
    }

    /// <summary>
    /// One model of an item with everything that moves in it. It keeps no copies: each frame it is drawn as often as it is seen,
    /// at any time of its own clock and at any place.
    /// </summary>
    sealed class ItemModel
    {
        sealed class Node { public int parent, billboard; public Matrix4x4 still, local, world; public Motion.Curve move, seen; public bool shown; }
        sealed class Look { public readonly List<MaterialPropertyBlock> blocks = new(); public readonly Motion.Curve[] channels = new Motion.Curve[7]; public Vector4 uv, stage, extra; public float rotation; public bool faded; }
        sealed class Part
        {
            public int node;
            public Mesh mesh, outline;
            /// <summary>A mesh that changes its shape has a copy for each time it is drawn in a frame.</summary>
            public readonly List<Mesh> shapes = new();
            public Material[] materials, line;
            public bool blend;
            /// <summary>Leaves nothing behind while its look is faded.</summary>
            public bool fades;
            public float bias;
            public Look look;
            public Motion.Curve shape;
            public Vector3[] points;
            public Vector2[] pairs;
        }

        readonly PackModel range;
        readonly Matrix4x4 scene;
        readonly Node[] nodes;
        readonly Part[] parts;
        readonly List<Look> looks = new();
        readonly bool turns;
        double sampled = double.NaN;
        float sampledLength;
        int frame, drawn, block;

        /// <summary>For DevItems: steps between its pictures draw nothing.</summary>
        internal static bool Blind;

        public bool Placed => range.placed;
        /// <summary>How far the resting model reaches from its origin.</summary>
        public float Reach { get; }

        public ItemModel(GamePack pack, PackModel model)
        {
            range = model;
            var document = pack.Document;
            scene = Motion.Raw(document.scenes[model.scene].matrix);
            nodes = new Node[model.nodeCount];
            for (int i = 0; i < nodes.Length; i++)
            {
                var source = document.sceneNodes[model.nodes + i];
                nodes[i] = new Node { parent = source.parent < 0 ? -1 : source.parent - model.nodes, billboard = source.billboard, still = Motion.Raw(source.matrix),
                    move = Motion.Curve.Of(pack, source.move), seen = Motion.Curve.Of(pack, source.seen) };
                turns |= source.billboard >= 0;
            }
            var byMaterial = new Dictionary<int, Look>();
            for (int i = 0; i < model.curveCount; i++)
            {
                var curve = document.curves[model.curves + i];
                if (!byMaterial.TryGetValue(curve.material, out var look))
                {
                    var material = pack.Material(curve.material);
                    looks.Add(byMaterial[curve.material] = look = new Look { uv = material.GetVector(Motion.uvOffsetScale),
                        rotation = material.GetFloat(Motion.uvRotation), extra = material.GetVector(Motion.extra), stage = material.HasVector(Motion.stage) ? material.GetVector(Motion.stage) : default });
                }
                look.channels[curve.channel] = Motion.Curve.Of(pack, curve.curve);
            }
            parts = new Part[model.objectCount];
            for (int i = 0; i < parts.Length; i++)
            {
                var source = document.objects[model.objects + i];
                var material = document.materials[source.material];
                var mesh = pack.Mesh(source.mesh);
                var part = parts[i] = new Part { node = source.node < 0 ? -1 : source.node - model.nodes, materials = pack.Materials(source),
                    blend = material.blend, fades = material.blend && !material.depthWrite && material.source == 204 && material.destination is 201 or 205 && !material.toon && material.textureEnabled != 0 && material.textureOperation == 1, bias = source.bias, look = byMaterial.GetValueOrDefault(source.material), shape = Motion.Curve.Of(pack, source.shape) };
                (part.mesh, part.outline) = (mesh, source.outline ? pack.Outline(source.mesh) : null);
                if (part.outline) part.line = new[] { pack.OutlineMaterial };
                Reach = Mathf.Max(Reach, mesh.bounds.center.magnitude + mesh.bounds.extents.magnitude);
                if (part.shape == null) continue;
                if (source.shapeUv) part.pairs = new Vector2[mesh.vertexCount]; else part.points = new Vector3[mesh.vertexCount];
            }
        }

        /// <summary>What does not depend on the place: once for all that are drawn at the same time.</summary>
        void Sample(double time, float length)
        {
            (sampled, sampledLength, block) = (time, length, drawn);
            foreach (var look in looks)
            {
                while (look.blocks.Count <= block) look.blocks.Add(new MaterialPropertyBlock());
                var values = look.blocks[block];
                float Channel(int index, float still) => look.channels[index]?.Value(time, length) ?? still;
                values.SetVector(Motion.uvOffsetScale, new Vector4(Channel(0, look.uv.x), Channel(1, look.uv.y), Channel(2, look.uv.z), Channel(3, look.uv.w)));
                if (look.channels[4] != null) values.SetFloat(Motion.uvRotation, Channel(4, look.rotation));
                if (look.channels[5] != null)
                {
                    float alpha = Channel(5, 1);
                    look.faded = Motion.Bytes(alpha) == 0;
                    values.SetVector(Motion.stage, new Vector4(look.stage.x, look.stage.y, look.stage.z, Motion.Bytes(alpha)));
                    values.SetVector(Motion.extra, new Vector4(alpha, look.extra.y, look.extra.z, look.extra.w));
                }
                if (look.channels[6] != null) values.SetVector(Motion.materialColor, look.channels[6].Four(time, length));
            }
            foreach (var node in nodes)
            {
                node.shown = (node.parent < 0 || nodes[node.parent].shown) && (node.seen == null || node.seen.Value(time) != 0);
                if (!node.shown) continue;
                node.local = node.move?.Matrix(time, length) ?? node.still;
                if (!turns) node.world = node.parent < 0 ? node.local : nodes[node.parent].world * node.local;
            }
        }

        /// <summary>
        /// Draws it in this frame at `time` of its clock; `mount`: from its frame (nose along z) to the scene. `length`: how long
        /// every movement in it is to take, each stretched by itself (playControllers of the web client); 0: as long as it does.
        /// </summary>
        public void Draw(double time, in Matrix4x4 mount, Transform view, ItemDraws draws, float length = 0)
        {
            if (Blind) return;
            if (frame != Time.frameCount) (frame, drawn, sampled) = (Time.frameCount, 0, double.NaN);
            if (time != sampled || length != sampledLength) Sample(time, length);
            var whole = GamePack.Mirrored(mount) * scene;
            Vector3 ahead = view.forward, eye = view.position;
            double begins = (double)eye.x * ahead.x + (double)eye.y * ahead.y + (double)eye.z * ahead.z;
            if (turns)
            {
                var around = (whole, whole.inverse, false);
                foreach (var node in nodes)
                {
                    if (!node.shown) continue;
                    node.world = node.parent < 0 ? node.local : nodes[node.parent].world * node.local;
                    if (node.billboard >= 0) node.world = Motion.Facing(node.world, node.billboard, around, view);
                }
            }
            for (int i = 0; i < parts.Length; i++)
            {
                var part = parts[i];
                if (part.node >= 0 && !nodes[part.node].shown || part.fades && part.look is { faded: true }) continue;
                var place = part.node < 0 ? mount : GamePack.Mirrored(whole * nodes[part.node].world);
                if (!float.IsFinite(place.determinant)) continue;  // shrunk to nothing, it cannot be turned to the camera
                var look = part.look?.blocks[block];
                var mesh = part.shape == null ? part.mesh : Shaped(part, time);
                var origin = part.node < 0 ? Vector3.zero : scene.MultiplyPoint3x4(nodes[part.node].world.GetColumn(3));
                double x = mount.m03 - (double)mount.m00 * origin.x + (double)mount.m01 * origin.y + (double)mount.m02 * origin.z;
                double y = mount.m13 - (double)mount.m10 * origin.x + (double)mount.m11 * origin.y + (double)mount.m12 * origin.z;
                double z = mount.m23 - (double)mount.m20 * origin.x + (double)mount.m21 * origin.y + (double)mount.m22 * origin.z;
                double exact = x * ahead.x + y * ahead.y + z * ahead.z - begins + part.bias, apart = 1e-6 + 2e-7 * (Math.Abs(origin.x) + Math.Abs(origin.y) + Math.Abs(origin.z));
                // Parts of one model are often less apart than these numbers are exact far from the middle of a track (iq of the web client).
                float depth = (float)((float)((float)((float)((float)x * ahead.x) + (float)((float)z * ahead.z)) + (float)((float)y * ahead.y)) - (float)begins);
                depth = (float)(part.bias + depth);
                if (part.blend) draws.Clear(mesh, part.materials, look, place, (float)(depth - 0.01f), exact - 0.01, apart);
                else draws.Solid(mesh, part.materials, look, place);
                if (part.outline) draws.Clear(part.outline, part.line, null, place, depth, exact, apart);
            }
            drawn++;
        }

        Mesh Shaped(Part part, double time)
        {
            while (part.shapes.Count <= drawn) part.shapes.Add(UnityEngine.Object.Instantiate(part.mesh));
            var mesh = part.shapes[drawn];
            if (part.pairs != null) { part.shape.Pairs(time, part.pairs); mesh.SetUVs(0, part.pairs); }
            else { part.shape.Vectors(time, part.points); mesh.SetVertices(part.points); mesh.RecalculateBounds(); }
            return mesh;
        }

        /// <summary>Lets the road through all of it from now on.</summary>
        public void Fade(float opacity)
        {
            foreach (var part in parts)
            {
                part.materials = Array.ConvertAll(part.materials, own =>
                {
                    var made = new Material(own) { renderQueue = (int)RenderQueue.Transparent };
                    faded.Add(made);
                    made.SetFloat("_SrcBlend", (float)BlendMode.SrcAlpha);
                    made.SetFloat("_DstBlend", (float)BlendMode.OneMinusSrcAlpha);
                    made.SetFloat("_ZWrite", 0);
                    if (made.HasFloat("_Opacity")) made.SetFloat("_Opacity", opacity);
                    if (made.HasVector(Motion.stage)) { var stage = made.GetVector(Motion.stage); stage.w *= opacity; made.SetVector(Motion.stage, stage); }
                    return made;
                });
                part.blend = true;
            }
        }

        readonly List<Material> faded = new();

        public void Dispose()
        {
            foreach (var part in parts) foreach (var mesh in part.shapes) UnityEngine.Object.Destroy(mesh);
            foreach (var made in faded) UnityEngine.Object.Destroy(made);
        }
    }

    /// <summary>The models of a pack by their numbers, each made when it is first wanted or beforehand.</summary>
    sealed class ItemModels
    {
        readonly GamePack pack;
        readonly ItemModel[] made;

        /// <summary>`upon`: see GamePack.Upon.</summary>
        public ItemModels(PackData data, bool upon = false) { pack = new GamePack(data) { Upon = upon }; made = new ItemModel[data.Document.models.Length]; }

        public PackDocument Document => pack.Document;
        public ItemModel this[int number] => made[number - 1] ??= new ItemModel(pack, Document.models[number - 1]);
        public int Find(string key) => Array.FindIndex(Document.models, model => model.key == key) + 1;

        public Texture2D Picture(int index) => pack.Picture(index);

        /// <summary>Makes one that is not made yet; false when there is none left.</summary>
        public bool Prepare()
        {
            int next = Array.IndexOf(made, null);
            if (next >= 0) _ = this[next + 1];
            return next >= 0;
        }

        public void Dispose() { foreach (var model in made) model?.Dispose(); pack.Dispose(); }
    }
}
