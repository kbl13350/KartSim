using System.Runtime.InteropServices;
using Unity.Collections;
using UnityEngine;
using UnityEngine.Rendering;

namespace KartClient
{
    /// <summary>Quads in the frame of the scene whose corners are written anew while a kart drives, without anything left to collect.</summary>
    sealed class KartStreaks
    {
        [StructLayout(LayoutKind.Sequential)]
        struct Corner { public Vector3 place; public Color32 color; public Vector2 uv; }

        const MeshUpdateFlags Quiet = MeshUpdateFlags.DontValidateIndices | MeshUpdateFlags.DontNotifyMeshUsers | MeshUpdateFlags.DontRecalculateBounds | MeshUpdateFlags.DontResetBoneBounds;
        static readonly VertexAttributeDescriptor[] layout =
        {
            new(VertexAttribute.Position, VertexAttributeFormat.Float32, 3), new(VertexAttribute.Color, VertexAttributeFormat.UNorm8, 4),
            new(VertexAttribute.TexCoord0, VertexAttributeFormat.Float32, 2),
        };
        static readonly int baseMap = Shader.PropertyToID("_BaseMap"), destination = Shader.PropertyToID("_DstBlend");

        readonly GameObject part;
        readonly Mesh mesh;
        readonly MeshRenderer renderer;
        readonly Material material;
        NativeArray<Corner> corners;
        int count, shown, order;

        /// <summary>`queue`: among those of the same Order the lower is drawn first.</summary>
        public KartStreaks(string name, Texture picture, int quads, int order, int queue = 3000)
        {
            corners = new NativeArray<Corner>(quads * 4, Allocator.Persistent);
            var indices = new ushort[quads * 6];
            for (int i = 0; i < quads; i++)
            {
                int at = i * 6, corner = i * 4;
                (indices[at], indices[at + 1], indices[at + 2], indices[at + 3], indices[at + 4], indices[at + 5]) =
                    ((ushort)corner, (ushort)(corner + 1), (ushort)(corner + 2), (ushort)(corner + 2), (ushort)(corner + 1), (ushort)(corner + 3));
            }
            mesh = new Mesh { name = name };
            mesh.MarkDynamic();
            mesh.SetVertexBufferParams(corners.Length, layout);
            mesh.SetIndexBufferParams(indices.Length, IndexFormat.UInt16);
            mesh.SetIndexBufferData(indices, 0, 0, indices.Length);
            mesh.bounds = new Bounds(Vector3.zero, Vector3.one * 1e5f);
            material = new Material(GamePack.LoadShader("KartStreak")) { renderQueue = queue };
            part = new GameObject(name, typeof(MeshFilter), typeof(MeshRenderer)) { layer = KartStage.Layer };
            part.GetComponent<MeshFilter>().sharedMesh = mesh;
            renderer = part.GetComponent<MeshRenderer>();
            renderer.sharedMaterial = material;
            (renderer.shadowCastingMode, renderer.receiveShadows, renderer.enabled) = (ShadowCastingMode.Off, false, false);
            (renderer.lightProbeUsage, renderer.reflectionProbeUsage) = (LightProbeUsage.Off, ReflectionProbeUsage.Off);
            renderer.sortingOrder = this.order = order;
            Look(picture, false);
        }

        public void Look(Texture picture, bool adds)
        {
            material.SetTexture(baseMap, picture);
            material.SetFloat(destination, (float)(adds ? BlendMode.One : BlendMode.OneMinusSrcAlpha));
        }

        /// <summary>Drawn among what is seen through as something that is so far ahead.</summary>
        public void Sort(float depth, Transform view, TrackView track)
        {
            int wanted = track ? track.OrderAt(depth) : 0;
            if (order != wanted) renderer.sortingOrder = order = wanted;
            renderer.bounds = new Bounds(view.position + view.forward * depth, Vector3.one * 1e5f);
        }

        public void Clear() => count = 0;

        /// <summary>One more quad: its corners as in the triangles (0 1 2) (2 1 3).</summary>
        public void Add(Vector3 a, Vector3 b, Vector3 c, Vector3 d, Vector2 uvA, Vector2 uvB, Vector2 uvC, Vector2 uvD, Color32 color)
        {
            if (count * 4 < corners.Length) Set(count++, a, b, c, d, uvA, uvB, uvC, uvD, color);
        }

        public void Set(int quad, Vector3 a, Vector3 b, Vector3 c, Vector3 d, Vector2 uvA, Vector2 uvB, Vector2 uvC, Vector2 uvD, Color32 color)
        {
            int at = quad * 4;
            corners[at] = new Corner { place = a, uv = uvA, color = color };
            corners[at + 1] = new Corner { place = b, uv = uvB, color = color };
            corners[at + 2] = new Corner { place = c, uv = uvC, color = color };
            corners[at + 3] = new Corner { place = d, uv = uvD, color = color };
        }

        /// <summary>Shows what was added since Clear.</summary>
        public void Show()
        {
            if (count > 0) mesh.SetVertexBufferData(corners, 0, 0, count * 4, 0, Quiet);
            Extent(count);
        }

        /// <summary>Hands over only these quads and shows the first `all`.</summary>
        public void Show(int from, int changed, int all)
        {
            if (changed > 0) mesh.SetVertexBufferData(corners, from * 4, from * 4, changed * 4, 0, Quiet);
            Extent(all);
        }

        void Extent(int quads)
        {
            if (quads == shown) return;
            shown = quads;
            if (quads > 0) mesh.SetSubMesh(0, new SubMeshDescriptor(0, quads * 6) { vertexCount = quads * 4, bounds = new Bounds(Vector3.zero, Vector3.one * 1e5f) }, Quiet);
            renderer.enabled = quads > 0;
        }

        public void Dispose()
        {
            if (corners.IsCreated) corners.Dispose();
            foreach (var item in new Object[] { part, mesh, material }) Object.Destroy(item);
        }
    }

    /// <summary>The game's own chance (0 to 32767), so that a comparison can give both sides the same.</summary>
    sealed class KartChance
    {
        /// <summary>For DevEffects: the next one that is made begins here.</summary>
        internal static uint Seed;
        uint state = Seed != 0 ? Seed : (uint)Random.Range(1, int.MaxValue);
        public int Next() => (int)((state = state * 214013 + 2531011) >> 16 & 32767);
        public float Share() => Next() / 32767f;
    }
}
