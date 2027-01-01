using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>Bones and the parts they carry: a rider's or a pet's.</summary>
    sealed class BoneFigure
    {
        readonly GamePack pack;
        readonly PackRider source;
        readonly List<Material> faces = new();
        /// <summary>The dark lines of the parts that bend: KartOutline.shader moves their corners by these rows of each bone.</summary>
        readonly List<(MeshRenderer line, Matrix4x4[] binds, Vector4[] rows)> lines = new();
        readonly MaterialPropertyBlock block = new();
        static readonly int Rows = Shader.PropertyToID("_Bones");
        const int MostBones = 32;
        int? face;
        /// <summary>The face stays as it is, as that of a ghost does in the web client.</summary>
        internal bool FaceKept;
        /// <summary>Faces that its pack does not have.</summary>
        internal System.Func<int, Texture2D> Lent;

        public readonly Transform[] Nodes, Bones;

        public BoneFigure(GamePack pack, PackRider source, Transform parent)
        {
            (this.pack, this.source) = (pack, source);
            Nodes = new Transform[source.nodes.Length];
            Nodes[0] = Child(source.nodes[0].name.Length > 0 ? source.nodes[0].name : "Character", parent, source.nodes[0].matrix);
            Bones = new Transform[source.bones.Length];
            for (int i = 0; i < Bones.Length; i++) Bones[i] = Child($"Bone {i}", source.bones[i].parent < 0 ? Nodes[0] : Bones[source.bones[i].parent]);
            for (int i = 1; i < Nodes.Length; i++)
            {
                var node = source.nodes[i];
                Nodes[i] = Child(node.name.Length > 0 ? node.name : "node", node.bone >= 0 ? Bones[node.bone] : Nodes[node.parent], node.matrix);
                Nodes[i].gameObject.SetActive(node.visible);
            }
            foreach (var item in source.objects) Add(item, Nodes[item.node]);
        }

        void Add(PackRiderObject item, Transform node)
        {
            var mesh = pack.Mesh(item.mesh);
            var materials = pack.Materials(item);
            if (item.face) faces.AddRange(materials);
            BoneWeight[] held = null;
            if (item.weights.bytes > 0)
            {
                int[] by = pack.Array<int>(item.bones);
                var weights = pack.Array<float>(item.weights);
                held = new BoneWeight[mesh.vertexCount];
                for (int i = 0; i < held.Length; i++)
                    held[i] = new BoneWeight { boneIndex0 = by[i * 2], boneIndex1 = by[i * 2 + 1], weight0 = weights[i * 2], weight1 = weights[i * 2 + 1] };
                mesh.boneWeights = held;
            }
            var part = Child("Part", node).gameObject;
            if (held == null)
            {
                Draw(part, mesh).sharedMaterials = materials;
                if (pack.Outline(item.mesh) is { } line) Draw(Child("Outline", node).gameObject, line).sharedMaterial = pack.OutlineMaterial;
                return;
            }
            var numbers = pack.Array<float>(item.binds);
            var binds = Enumerable.Range(0, Bones.Length).Select(i => GamePack.Mirrored(new System.ReadOnlySpan<float>(numbers, i * 16, 16))).ToArray();
            mesh.bindposes = binds;
            var skin = part.AddComponent<SkinnedMeshRenderer>();
            skin.quality = SkinQuality.Bone2;
            skin.bones = Bones;
            skin.sharedMesh = mesh;
            skin.sharedMaterials = materials;
            skin.localBounds = new Bounds(Vector3.zero, Vector3.one * 5);
            if (Bones.Length > MostBones) throw new System.IO.InvalidDataException($"{Bones.Length} bones");
            if (pack.BentOutline(item.mesh, held) is not { } bent) return;
            var renderer = Draw(Child("Outline", node).gameObject, bent);
            renderer.sharedMaterial = pack.BentOutlineMaterial;
            renderer.localBounds = skin.localBounds;
            lines.Add((renderer, binds, new Vector4[MostBones * 3]));
            Bend();
        }

        static MeshRenderer Draw(GameObject part, Mesh mesh)
        {
            part.AddComponent<MeshFilter>().sharedMesh = mesh;
            return part.AddComponent<MeshRenderer>();
        }

        /// <summary>Measure the posed figure once for a live card. Renderer bounds include the whole
        /// animation range, and the bind pose can have the head much lower than its standing pose.</summary>
        internal (float bottom, float top) HeightRange(float origin)
        {
            float bottom = float.MaxValue, top = float.MinValue;
            void Include(float y) { bottom = Mathf.Min(bottom, y); top = Mathf.Max(top, y); }
            foreach (var item in source.objects)
            {
                var node = Nodes[item.node];
                if (!node.gameObject.activeInHierarchy) continue;
                var points = pack.Vectors(pack.Document.meshes[item.mesh].positions);
                if (item.weights.bytes == 0)
                {
                    var place = node.localToWorldMatrix;
                    foreach (var point in points) Include(place.MultiplyPoint3x4(point).y - origin);
                    continue;
                }
                var binds = pack.Array<float>(item.binds);
                var posed = new Matrix4x4[Bones.Length];
                for (int i = 0; i < posed.Length; i++)
                    posed[i] = Bones[i].localToWorldMatrix * GamePack.Mirrored(new System.ReadOnlySpan<float>(binds, i * 16, 16));
                var indices = pack.Array<int>(item.bones);
                var weights = pack.Array<float>(item.weights);
                float Height(int k) => (posed[indices[k]].MultiplyPoint3x4(points[k / 2]).y - origin) * weights[k];
                for (int k = 0; k < weights.Length; k += 2) Include(Height(k) + Height(k + 1));
            }
            return (bottom, top);
        }

        /// <summary>After bones were moved: the lines follow.</summary>
        public void Bend()
        {
            foreach (var (line, binds, rows) in lines)
            {
                if (!line.enabled) continue;
                var place = line.transform.worldToLocalMatrix;
                for (int i = 0; i < binds.Length; i++)
                {
                    var bone = place * Bones[i].localToWorldMatrix * binds[i];
                    (rows[i * 3], rows[i * 3 + 1], rows[i * 3 + 2]) = (bone.GetRow(0), bone.GetRow(1), bone.GetRow(2));
                }
                block.SetVectorArray(Rows, rows);
                line.SetPropertyBlock(block);
            }
        }

        static Transform Child(string name, Transform parent, float[] matrix = null)
        {
            var node = new GameObject(name).transform;
            node.gameObject.layer = parent.gameObject.layer;
            node.SetParent(parent, false);
            if (matrix != null) GamePack.Place(node, GamePack.Mirrored(matrix));
            return node;
        }

        /// <summary>The nodes that hang in another, in the pack's order.</summary>
        public Transform Child(int node, int at)
        {
            for (int i = 1; i < Nodes.Length; i++) if (source.nodes[i].parent == node && at-- == 0) return Nodes[i];
            return null;
        }
        public int IndexOf(Transform node) => System.Array.IndexOf(Nodes, node);

        public void Pose(Vector3[] places, Quaternion[] turns, int shownFace)
        {
            for (int i = 0; i < Bones.Length; i++) if (!source.bones[i].still) Bones[i].SetLocalPositionAndRotation(places[i], turns[i]);
            Bend();
            if (face == shownFace || FaceKept) return;
            face = shownFace;
            // One without a picture of its own shows the body's.
            var own = source.faces.FirstOrDefault(one => one.face == shownFace);
            var picture = own == null && Lent?.Invoke(shownFace) is { } lent ? lent : pack.Picture(own?.texture ?? source.body);
            foreach (var material in faces) material.SetTexture("_BaseMap", picture);
        }
    }
}
