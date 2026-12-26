using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

namespace KartClient
{
    /// <summary>
    /// One model of something worn, hung in a place of the scene, with a clock of its own that starts at its reset. What is
    /// turned to the camera is settled for each camera (Face).
    /// </summary>
    sealed class WornModel
    {
        sealed class Node { public int parent, billboard; public Matrix4x4 local, world; public Motion.Curve move, seen; public bool shown; }
        sealed class Look { public Material material; public readonly Motion.Curve[] channels = new Motion.Curve[7]; public Vector4 uv, stage, extra; public float rotation; }
        sealed class Part { public int node; public Transform outer, inner; public Renderer renderer, line; public Mesh mesh; public Motion.Curve shape; public Vector3[] points; public Vector2[] pairs; public float reach; public PackObject source; public Material[] toon; public bool mirrored; }

        readonly GamePack pack;
        readonly Matrix4x4 scene;
        readonly Node[] nodes;
        readonly Part[] parts;
        readonly List<Look> looks = new();
        readonly bool turns, moves;
        double begun;
        bool shown = true;

        public readonly Transform Root;
        public readonly string Key;
        public readonly int LengthMs;

        public WornModel(GamePack pack, PackWornModel model, Transform parent, RiderWearOrder order)
        {
            (this.pack, Key, LengthMs) = (pack, model.key, model.lengthMs);
            Root = Place($"Worn {pack.Document.id} {model.key}", parent);
            var document = pack.Document;
            scene = Motion.Raw(document.scenes[model.scene].matrix);
            nodes = new Node[model.nodeCount];
            for (int i = 0; i < nodes.Length; i++)
            {
                var source = document.sceneNodes[model.nodes + i];
                nodes[i] = new Node { parent = source.parent < 0 ? -1 : source.parent - model.nodes, billboard = source.billboard, local = Motion.Raw(source.matrix),
                    move = Motion.Curve.Of(pack, source.move), seen = Motion.Curve.Of(pack, source.seen) };
                turns |= source.billboard >= 0;
                moves |= nodes[i].move != null || nodes[i].seen != null;
            }
            var byMaterial = new Dictionary<int, Look>();
            for (int i = 0; i < model.curveCount; i++)
            {
                var curve = document.curves[model.curves + i];
                if (!byMaterial.TryGetValue(curve.material, out var look))
                {
                    var material = pack.Material(curve.material);
                    looks.Add(byMaterial[curve.material] = look = new Look { material = material, uv = material.GetVector(Motion.uvOffsetScale), rotation = material.GetFloat(Motion.uvRotation),
                        stage = material.HasVector(Motion.stage) ? material.GetVector(Motion.stage) : default, extra = material.GetVector(Motion.extra) });
                }
                look.channels[curve.channel] = Motion.Curve.Of(pack, curve.curve);
            }
            parts = new Part[model.objectCount];
            float size = Root.lossyScale.magnitude;
            var planes = new Dictionary<Vector3Int, int>();
            // What is solid but writes no depth has to come after the whole track, and then the model's other solid parts after it.
            bool late = false;
            // The web client keeps the points of all parts together, those of toon parts apart from the others'; what changes its shape has its own.
            Bounds? toons = null, others = null;
            for (int i = 0; i < parts.Length; i++)
            {
                var source = document.objects[model.objects + i];
                var material = document.materials[source.material];
                late |= material is { blend: false, depthWrite: false };
                if (source.shape is { frames: > 1 }) continue;
                var box = pack.Mesh(source.mesh).bounds;
                ref var all = ref (material.toon ? ref toons : ref others);
                if (all is { } known) box.Encapsulate(known);
                all = box;
            }
            for (int i = 0; i < parts.Length; i++)
            {
                var source = document.objects[model.objects + i];
                var (blend, first) = (document.materials[source.material].blend, source.first || late && !document.materials[source.material].blend);
                // Of solid parts in one place the one made last is seen: the web client draws in that order.
                if (first || !blend) pack.Material(source.material).renderQueue = first ? (int)RenderQueue.Transparent - 1 : Mathf.Min((int)RenderQueue.Geometry + 1 + source.material, (int)RenderQueue.GeometryLast);
                var mesh = pack.Mesh(source.mesh);
                var outer = Place("Part", Root);
                var part = parts[i] = new Part { node = source.node < 0 ? -1 : source.node - model.nodes, outer = outer, inner = Place("Mesh", outer), mesh = mesh, shape = Motion.Curve.Of(pack, source.shape),
                    reach = mesh.bounds.center.magnitude + mesh.bounds.extents.magnitude };
                part.renderer = Draw(part.inner, mesh, pack.Materials(source));
                if (document.materials[source.material].toon) (part.source, part.toon) = (source, part.renderer.sharedMaterials);
                if (first || blend) order.Add(part.renderer, outer, source.bias - 0.01f, part.reach * size, this, first, ((part.shape != null ? null : part.toon != null ? toons : others) ?? mesh.bounds).center);
                // Of two sheets in one plane that both write depth the later one has to win; depths that are only nearly equal leave that to chance.
                if (blend && mesh.vertexCount == 4 && document.materials[source.material].depthWrite)
                {
                    var at = Vector3Int.RoundToInt(Rest(part.node).GetPosition() * 1000);
                    int below = planes.GetValueOrDefault(at);
                    planes[at] = below + 1;
                    // Far from the middle of a track two of them are up to some dozens of steps apart.
                    if (below > 0) foreach (var material in part.renderer.sharedMaterials) { material.SetFloat("_Lift", -below); material.SetFloat("_LiftBy", -64 * below); }
                }
                if (source.outline && pack.Outline(source.mesh) is { } line)
                {
                    part.line = Draw(Place("Outline", part.inner), line, pack.OutlineMaterial);
                    order.Add(part.line, outer, source.bias, part.reach * size, this, false);
                }
                if (part.shape == null) continue;
                mesh.MarkDynamic();
                part.reach *= 3;
                mesh.bounds = new Bounds(Vector3.zero, Vector3.one * (part.reach * 2));
                if (source.shapeUv) part.pairs = new Vector2[mesh.vertexCount]; else part.points = new Vector3[mesh.vertexCount];
            }
            Settle(null);
        }

        Matrix4x4 Rest(int node) => node < 0 ? Matrix4x4.identity : Rest(nodes[node].parent) * nodes[node].local;

        static Transform Place(string name, Transform parent)
        {
            var made = new GameObject(name) { layer = parent.gameObject.layer }.transform;
            made.SetParent(parent, false);
            return made;
        }

        internal static MeshRenderer Draw(Transform at, Mesh mesh, params Material[] materials)
        {
            at.gameObject.AddComponent<MeshFilter>().sharedMesh = mesh;
            var renderer = at.gameObject.AddComponent<MeshRenderer>();
            renderer.sharedMaterials = materials;
            (renderer.shadowCastingMode, renderer.receiveShadows) = (ShadowCastingMode.Off, false);
            (renderer.lightProbeUsage, renderer.reflectionProbeUsage) = (LightProbeUsage.Off, ReflectionProbeUsage.Off);
            return renderer;
        }

        public bool Visible { get => shown; set { if (shown != value) Root.gameObject.SetActive(shown = value); } }

        public void Reset(double now) { begun = now; Show(now); }

        public void Show(double now)
        {
            if (!Root.gameObject.activeInHierarchy) return;
            double time = now - begun;
            foreach (var look in looks)
            {
                float Channel(int index, float still) => look.channels[index]?.Value(time) ?? still;
                look.material.SetVector(Motion.uvOffsetScale, new Vector4(Channel(0, look.uv.x), Channel(1, look.uv.y), Channel(2, look.uv.z), Channel(3, look.uv.w)));
                if (look.channels[4] != null) look.material.SetFloat(Motion.uvRotation, Channel(4, look.rotation));
                if (look.channels[5] != null)
                {
                    float alpha = Channel(5, 1);
                    look.material.SetVector(Motion.stage, new Vector4(look.stage.x, look.stage.y, look.stage.z, Motion.Bytes(alpha)));
                    look.material.SetVector(Motion.extra, new Vector4(alpha, look.extra.y, look.extra.z, look.extra.w));
                }
                if (look.channels[6] != null) look.material.SetVector(Motion.materialColor, look.channels[6].Four(time));
            }
            foreach (var part in parts)
            {
                if (part.pairs != null) { part.shape.Pairs(time, part.pairs); part.mesh.SetUVs(0, part.pairs); }
                else if (part.points != null) { part.shape.Vectors(time, part.points); part.mesh.SetVertices(part.points); }
            }
            if (!moves) return;
            foreach (var node in nodes)
            {
                node.shown = (node.parent < 0 || nodes[node.parent].shown) && (node.seen == null || node.seen.Value(time) != 0);
                if (node.shown && node.move != null) node.local = node.move.Matrix(time);
            }
            if (!turns) Settle(null);
        }

        /// <summary>Puts every part where its node is, for this view where some are turned to it.</summary>
        void Settle(Transform view)
        {
            var whole = turns && view ? GamePack.Mirrored(Root.localToWorldMatrix) * scene : default;
            var around = (whole, turns && view ? whole.inverse : default, false);
            foreach (var node in nodes)
            {
                if (!moves) node.shown = true;
                if (!node.shown) continue;
                node.world = node.parent < 0 ? node.local : nodes[node.parent].world * node.local;
                if (node.billboard >= 0 && view) node.world = Motion.Facing(node.world, node.billboard, around, view);
            }
            foreach (var part in parts)
            {
                var node = part.node < 0 ? null : nodes[part.node];
                var place = node == null ? scene : scene * node.world;
                // What is shrunk to nothing cannot be turned to a camera.
                bool shown = (node == null || node.shown) && float.IsFinite(place.determinant);
                if (part.renderer.enabled != shown) { part.renderer.enabled = shown; if (part.line) part.line.forceRenderingOff = !shown; }  // whether there are lines at all is a setting
                if (!shown) continue;
                GamePack.Place(part.outer, part.inner, GamePack.Mirrored(place));
                if (part.toon == null) continue;
                if (place.determinant < 0 != part.mirrored) part.renderer.sharedMaterials = part.toon = pack.Materials(part.source, part.mirrored = !part.mirrored);
                // However it is held, a worn thing is lit as if it stood upright (clientWorld in track-scene-assembly.js begins at its own root).
                var own = node == null ? Matrix4x4.identity : node.world;
                var light = own.GetRow(2) / ((Vector3)own.GetColumn(0)).magnitude;
                foreach (var material in part.toon) material.SetVector(Motion.light, new Vector4(-light.x, light.y, light.z, 1));
            }
        }

        public void Face(Transform view) { if (turns && Root.gameObject.activeInHierarchy) Settle(view); }
    }
}
