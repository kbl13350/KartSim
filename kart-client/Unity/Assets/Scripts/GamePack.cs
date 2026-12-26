using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using UnityEngine;
using UnityEngine.Networking;
using UnityEngine.Rendering;

namespace KartClient
{
    // The documents written by tools/export.py. Field names are the JSON's.
#pragma warning disable 0649
    [Serializable] public class PackBlob { public int at, bytes; }
    [Serializable] public class PackTexture { public string name; public int width, height, wrapU, wrapV; public bool point, mips; public PackBlob data, paint; public PackLevel[] levels; }
    /// <summary>A smaller picture of its own for a distance.</summary>
    [Serializable] public class PackLevel { public int width, height; public PackBlob data; }
    [Serializable]
    public class PackMaterial
    {
        public string name;
        public bool toon, blend, depthWrite, depthTest, sky;
        public int texture, environment, source, destination, depthFunction, side;
        public float textureEnabled, lighting, textureOperation, textureAlpha, currentAlpha, lightFactor;
        public float alphaTest, alphaFunction, alphaReference, uvAnimated, uvRotation;
        public float[] color, uv, normalUv;
    }
    [Serializable] public class PackMorph { public string name; public PackBlob positions, normals; }
    [Serializable] public class PackMesh { public string name; public int vertices, twoSided; public PackBlob positions, normals, uvs, colors, indices, edges; public PackMorph[] morphs; }
    [Serializable] public class PackObject { public int mesh, material, node; public bool sky, shapeUv, outline, first; public PackCurve shape; public float[] box, origin; public float bias; public int turn; }
    [Serializable] public class PackCurve { public float periodMs, delayMs, spanMs; public bool loop, step; public int frames; public PackBlob times, values; }
    [Serializable] public class PackScene { public float[] matrix; public bool sky; }
    [Serializable] public class PackSceneNode { public int scene, parent, billboard; public float[] matrix; public PackCurve move, seen; }
    [Serializable] public class PackMaterialCurve { public int material, channel; public PackCurve curve; }
    [Serializable] public class PackBlind { public float[] corners, normal; public int[] edges; }
    [Serializable] public class PackWeather { public bool rain, rainOnStart, snow, flare; public int snowPicture, flarePicture; public float[] sun; }
    [Serializable] public class PackNode { public string name; public int parent; public float[] matrix; public bool visible; }
    [Serializable] public class PackTrack { public int node, cycle, phase, seenCycle, seenPhase; public int[] spans, counts; public bool[] steps; }
    [Serializable] public class PackClip { public int state, duration, span; public PackTrack[] tracks; public PackBlob keys; }
    [Serializable] public class PackWheel { public int node; public float[] scale; }
    [Serializable] public class PackShadow { public int node, texture; public float[] rectangle; }
    [Serializable] public class PackLamp { public int node, slot, texture, onMs, offMs; public float size; public bool blink, lit; public float[] normals; }
    [Serializable] public class PackRiderNode { public string name; public int parent, bone; public bool visible; public float[] matrix; }
    [Serializable] public class PackRiderObject : PackObject { public bool face; public PackBlob bones, weights, binds; }
    [Serializable] public class PackRiderClip { public string name; public bool loop; public int span; public int[] counts, faces; public float[] faceTimes; public PackBlob keys; }
    /// <summary>The triangles of a room (nine numbers each) that stop a walking rider, and that carry one.</summary>
    [Serializable] public class PackWalls { public PackBlob solid, floor; }
    [Serializable] public class PackBone { public int parent; public bool still; }
    [Serializable] public class PackFace { public int face, texture; }
    [Serializable]
    public class PackRider
    {
        /// <summary>pose: 0 the usual seat, 1 on a bike, 2 a kart's own character; body: the picture all but the face wear.</summary>
        public int pose, body;
        public PackRiderNode[] nodes;
        public PackRiderObject[] objects;
        public PackRiderClip[] clips;
        public PackBone[] bones;
        public PackFace[] faces;
    }
    [Serializable] public class PackFog { public int mode; public float[] color; public float start, end, density; }
    [Serializable]
    public partial class PackDocument
    {
        public string kind, id, title;
        public float cameraFar;
        public PackFog fog;
        public PackBlob route, physicsHead, physicsTail, physicsKart, physicsKart4;
        /// <summary>勇者组队 (tools/brave_course.py): the start line of the course as it is and of the other way round, position and forward each.</summary>
        public double[] starts;
        public PackScene[] scenes;
        public PackSceneNode[] sceneNodes;
        public PackMaterialCurve[] curves;
        public PackBlind[] blinds;
        public PackWeather weather;
        /// <summary>What each section of the course says of its surface: norain, lensflare, rail …</summary>
        public string[] surfaces;
        public PackTexture[] textures;
        public PackMaterial[] materials;
        public PackMesh[] meshes;
        public PackObject[] objects;
        public PackNode[] nodes;
        public PackClip[] clips;
        public PackRider rider;
        public PackWalls walk;
        public PackWheel[] wheels, extraWheels, extraSteers;
        public PackWheel handle;
        public PackShadow shadow;
        public PackLamp[] lamps;
        /// <summary>The pipes' places in node 1 (three numbers each) and the picture of their smoke.</summary>
        public float[] exhausts;
        public int smoke;
        /// <summary>The node the rider sits on, or -1; its size there and which of the two poses it takes.</summary>
        public int mount, riderPose;
        public float riderSize;
        public bool reverse, wheelFixed, ignoreWheelSteer, autoCharge;
        /// <summary>The character some karts have in place of the rider (riders/linked-…, 0: none) and the nodes it hides while it shows itself.</summary>
        public int linked;
        public bool alwaysLinked;
        public int[] body;
        public float autoChargeSpeed, transformTime;
        /// <summary>When the extra wheels turn: 0 always, 1 as fast as the kart drives, 2 from the first time it opens.</summary>
        public int extraWheelType;
        public float extraWheelSpeed;
    }
#pragma warning restore 0649

    /// <summary>One .kpk file: turns its meshes, pictures and materials into Unity objects, mirrored into Unity's frame.</summary>
    public sealed class GamePack
    {
        public PackDocument Document => data.Document;
        internal PackData Data => data;
        readonly PackData data;
        readonly ColorEntry paint;
        /// <summary>The coating over a kart's parts, or null.</summary>
        internal KartCoat Coat;
        /// <summary>The number plate that is worn, 0 for none; set before the first picture is asked for.</summary>
        internal int Plate;
        /// <summary>
        /// On a page its parts lie over what is behind the kart as in the web client's garage, where all is one picture: light covers
        /// nothing. Else their alpha is that of a canvas of its own there.
        /// </summary>
        internal bool Upon
        {
            set
            {
                if (upon == value) return;
                upon = value;
                foreach (var made in owned) if (made is Material material && material.HasFloat("_SrcCover")) Cover(material);
            }
        }
        bool upon;
        readonly Dictionary<int, Texture2D> textures = new();
        readonly Dictionary<int, Material> materials = new();
        readonly Dictionary<(int, bool), Material> oneSided = new();
        readonly List<UnityEngine.Object> owned = new();
        Material outline, bentOutline;

        /// <summary>`paint` colours the textures that take a paint or a dye.</summary>
        public GamePack(PackData data, ColorEntry paint = null)
        {
            this.data = data;
            this.paint = paint;
        }

        public static string Folder => Application.streamingAssetsPath + "/Game/";

        /// <summary>Reads a file of StreamingAssets/Game; on Android those are inside the installed package.</summary>
        public static async Awaitable<byte[]> Read(string path)
        {
            string source = Folder + path;
            if (!source.Contains("://"))
            {
                if (!File.Exists(source)) throw new FileNotFoundException($"缺少游戏资源 {path}，请先运行 kart-client/tools/export.py。");
                return await File.ReadAllBytesAsync(source);
            }
            using var request = UnityWebRequest.Get(source);
            await request.SendWebRequest();
            if (request.result != UnityWebRequest.Result.Success) throw new IOException($"缺少游戏资源 {path}：{request.error}");
            return request.downloadHandler.data;
        }

        /// <summary>A real file path for the physics library, which opens its scene by itself.</summary>
        public static async Awaitable<string> LocalFile(string path)
        {
            if (!Folder.Contains("://")) return Folder + path;
            string target = Path.Combine(Application.persistentDataPath, Path.GetFileName(path));
            // Copied once for each version of the app, straight to the disk.
            string copied = "copied." + Path.GetFileName(path);
            if (File.Exists(target) && PlayerPrefs.GetString(copied) == Application.buildGUID) return target;
            using var request = new UnityWebRequest(Folder + path, "GET") { downloadHandler = new DownloadHandlerFile(target) { removeFileOnAbort = true } };
            await request.SendWebRequest();
            if (request.result != UnityWebRequest.Result.Success) throw new IOException($"{path}: {request.error}");
            PlayerPrefs.SetString(copied, Application.buildGUID);
            return target;
        }

        public T[] Array<T>(PackBlob part) where T : struct =>
            MemoryMarshal.Cast<byte, T>(data.Bytes(part)).ToArray();

        public Vector3[] Vectors(PackBlob part)
        {
            var values = Array<Vector3>(part);
            for (int i = 0; i < values.Length; i++) values[i].x = -values[i].x;
            return values;
        }

        /// <summary>A column-major matrix of the game's frame, seen in Unity's.</summary>
        public static Matrix4x4 Mirrored(ReadOnlySpan<float> m) => new(
            new Vector4(m[0], -m[1], -m[2], m[3]), new Vector4(-m[4], m[5], m[6], m[7]),
            new Vector4(-m[8], m[9], m[10], m[11]), new Vector4(-m[12], m[13], m[14], m[15]));

        public static void Place(Transform node, Matrix4x4 matrix)
        {
            Split(matrix, out var position, out var rotation, out var scale);
            node.SetLocalPositionAndRotation(position, rotation);
            node.localScale = scale;
        }

        /// <summary>
        /// Also for a matrix that slants (a turn below a stretch), which one transform cannot hold: then `outer` takes the
        /// stretch along the axes that stay square to each other, and `inner`, its child, the turn into them.
        /// </summary>
        public static void Place(Transform outer, Transform inner, Matrix4x4 matrix)
        {
            var turn = Quaternion.identity;
            for (int i = 0; i < 12; i++)
            {
                var m = matrix * Matrix4x4.Rotate(turn);
                Vector3 x = m.GetColumn(0), y = m.GetColumn(1), z = m.GetColumn(2);
                float xy = Vector3.Dot(x, y), yz = Vector3.Dot(y, z), zx = Vector3.Dot(z, x), xx = x.sqrMagnitude, yy = y.sqrMagnitude, zz = z.sqrMagnitude;
                float a = xy * xy / (xx * yy + 1e-30f), b = yz * yz / (yy * zz + 1e-30f), c = zx * zx / (zz * xx + 1e-30f);
                if (a < 1e-8f && b < 1e-8f && c < 1e-8f) break;  // Mathf.Max of three makes an array each time
                turn *= a >= b && a >= c ? Quaternion.AngleAxis(Mathf.Atan2(2 * xy, xx - yy) * Mathf.Rad2Deg / 2, Vector3.forward)
                    : b >= c ? Quaternion.AngleAxis(Mathf.Atan2(2 * yz, yy - zz) * Mathf.Rad2Deg / 2, Vector3.right)
                    : Quaternion.AngleAxis(Mathf.Atan2(2 * zx, zz - xx) * Mathf.Rad2Deg / 2, Vector3.up);
            }
            Place(outer, matrix * Matrix4x4.Rotate(turn));
            inner.localRotation = Quaternion.Inverse(turn);
        }

        public static void Split(Matrix4x4 m, out Vector3 position, out Quaternion rotation, out Vector3 scale)
        {
            Vector3 x = m.GetColumn(0), y = m.GetColumn(1), z = m.GetColumn(2);
            position = m.GetColumn(3);
            scale = new Vector3(x.magnitude, y.magnitude, z.magnitude);
            // Divided here, because Vector3.normalized and LookRotation take what is shorter than 1e-5 for nothing.
            static Vector3 Unit(Vector3 axis, float length) => length > 1e-9f ? axis / length : Vector3.zero;
            (x, y, z) = (Unit(x, scale.x), Unit(y, scale.y), Unit(z, scale.z));
            if (Vector3.Dot(Vector3.Cross(x, y), z) < 0) scale.x = -scale.x;
            // Flat discs are often made by pressing one axis to nothing: it still stands square to the two others.
            if (z == Vector3.zero) z = Vector3.Cross(x, y);
            else if (y == Vector3.zero) y = Vector3.Cross(z, x);
            rotation = y != Vector3.zero && z != Vector3.zero ? Quaternion.LookRotation(z, y) : Quaternion.identity;
        }

        /// <summary>Pictures in blocks, a quarter or an eighth as large and hardly worse: 卡丁城 on phones, whose pictures are 560 MB otherwise.</summary>
        internal bool Squeezed;

        /// <summary>Makes what the objects need, a little in every frame, so that the page over it stays alive.</summary>
        internal async Awaitable Warm(Func<bool> wanted)
        {
            var watch = System.Diagnostics.Stopwatch.StartNew();
            foreach (var item in Document.objects)
            {
                Mesh(item.mesh);
                Materials(item);
                if (watch.ElapsedMilliseconds < 40) continue;
                await Awaitable.NextFrameAsync();
                if (!wanted()) return;
                watch.Restart();
            }
        }

        /// <summary>Set before anything is made of the pack: for a ghost, through whose nearer faces the farther ones are seen when they are drawn first.</summary>
        internal bool Through;

        /// <summary>
        /// The faces as the original has them. In the pack the two-sided ones come last; where they were between the others is told by the
        /// edges, which go from face to face and leave out one whose neighbours all came before. A two-sided face comes twice, once for each side.
        /// </summary>
        int[] InOrder(PackMesh source, int[] indices)
        {
            int faces = indices.Length / 3, single = faces - source.twoSided;
            var after = new int[faces];  // the face of the other kind that comes before
            var listed = new bool[faces];
            var edges = Array<ushort>(source.edges);
            int one = -1, two = single - 1;
            void Raise(int face, int other) { if (other != ushort.MaxValue && face < single != other < single) after[face] = Math.Max(after[face], other); }
            for (int i = 0; i < faces; i++) after[i] = -1;
            for (int i = 0; i < edges.Length; i += 4)
            {
                int own = edges[i + 2], other = edges[i + 3];
                listed[own] = true;
                if (own < single) one = own; else two = own;
                Raise(own, own < single ? two : one);
                if (other != ushort.MaxValue && !listed[other]) Raise(other, own);
            }
            var order = new List<int>(indices.Length + source.twoSided * 3);
            void Put(int face)
            {
                for (int i = 0; i < 3; i++) order.Add(indices[face * 3 + i]);
                if (face >= single) for (int i = 2; i >= 0; i--) order.Add(indices[face * 3 + i]);
            }
            for (int a = 0, b = single; a < single || b < faces;)
                if (b == faces || a < single && after[a] < b) Put(a++);
                else Put(b++);
            return order.ToArray();
        }

        public Mesh Mesh(int index)
        {
            var source = Document.meshes[index];
            var mesh = new Mesh { name = source.name, indexFormat = source.vertices > 65535 ? IndexFormat.UInt32 : IndexFormat.UInt16 };
            owned.Add(mesh);
            var positions = Vectors(source.positions);
            var normals = Vectors(source.normals);
            var indices = Array<int>(source.indices);
            for (int i = 0; i < indices.Length; i += 3) (indices[i + 1], indices[i + 2]) = (indices[i + 2], indices[i + 1]);
            mesh.vertices = positions;
            mesh.normals = normals;
            mesh.uv = Array<Vector2>(source.uvs);
            mesh.colors = Array<Color>(source.colors);
            mesh.triangles = indices;
            int single = indices.Length - source.twoSided * 3;
            if (Through && single > 0 && single < indices.Length) mesh.SetTriangles(InOrder(source, indices), 0);
            else if (single > 0 && single < indices.Length)
            {
                mesh.subMeshCount = 2;
                mesh.SetTriangles(indices[..single], 0);
                mesh.SetTriangles(indices[single..], 1);
            }
            mesh.RecalculateBounds();
            return mesh;
        }

        /// <summary>
        /// Where a toon part's dark outline may run, or null: a quad for every edge, which KartOutline.shader opens while the
        /// edge is one of the silhouette. Normal and tangent are those of the faces on both sides.
        /// </summary>
        public Mesh Outline(int index)
        {
            var source = Document.meshes[index];
            if (source.edges.bytes == 0) return null;
            var positions = Vectors(source.positions);
            var corners = Array<int>(source.indices);
            var edges = Array<ushort>(source.edges);
            int single = corners.Length / 3 - source.twoSided;
            Vector3 Normal(int face)
            {
                Vector3 a = positions[corners[face * 3]], b = positions[corners[face * 3 + 1]], c = positions[corners[face * 3 + 2]];
                var normal = Vector3.Cross(c - a, b - a);
                return normal / Mathf.Max(normal.magnitude, 1e-20f);
            }
            var places = new List<Vector3>();
            var own = new List<Vector3>();
            var other = new List<Vector4>();
            var corner = new List<Vector4>();
            var triangles = new List<int>();
            for (int i = 0; i < edges.Length; i += 4)
            {
                Vector3 from = positions[edges[i]], along = (positions[edges[i + 1]] - from).normalized, normal = Normal(edges[i + 2]);
                bool open = edges[i + 3] == ushort.MaxValue;
                var beyond = open ? default : Normal(edges[i + 3]);
                // w tells what the tangent is: the other face's normal, whose cross product with the first runs along the edge
                // (1) or against it (-1), or the edge itself: 0 without another face, 2 with one folded back onto the first.
                Vector4 tangent = along;
                if (!open)
                {
                    var cross = Vector3.Cross(normal, beyond);
                    if (cross.magnitude > 1e-3f)
                    {
                        tangent = beyond;
                        tangent.w = Vector3.Dot(cross, along) > 0 ? 1 : -1;
                    }
                    else if (Vector3.Dot(normal, beyond) < 0) tangent.w = 2;
                    else continue;
                }
                int at = places.Count;
                for (int end = 0; end < 2; end++)
                    for (int outer = 0; outer < 2; outer++)
                    {
                        places.Add(positions[edges[i + end]]);
                        own.Add(normal);
                        other.Add(tangent);
                        corner.Add(new Vector4(outer, end * 2 - 1, edges[i + 2] < single ? 0 : 1, open || edges[i + 3] < single ? 0 : 1));
                    }
                triangles.AddRange(new[] { at, at + 1, at + 2, at + 2, at + 1, at + 3 });
            }
            if (places.Count == 0) return null;
            var mesh = new Mesh { name = source.name + " outline", indexFormat = places.Count > 65535 ? IndexFormat.UInt32 : IndexFormat.UInt16 };
            owned.Add(mesh);
            mesh.SetVertices(places);
            mesh.SetNormals(own);
            mesh.SetTangents(other);
            mesh.SetUVs(0, corner);
            mesh.SetTriangles(triangles, 0);
            return mesh;
        }

        struct BentCorner
        {
            public Vector3 at, to, own, other;
            public Vector4 weights;
            public Color32 bones, others, corner;
        }

        /// <summary>
        /// The same for a part that bends, whose faces turn with their three corners: each corner of a quad has both ends of its edge
        /// and the third corners of the two faces, all with the bones that hold them.
        /// </summary>
        public Mesh BentOutline(int index, BoneWeight[] weights)
        {
            var source = Document.meshes[index];
            if (source.edges.bytes == 0) return null;
            var positions = Vectors(source.positions);
            var corners = Array<int>(source.indices);
            var edges = Array<ushort>(source.edges);
            int single = corners.Length / 3 - source.twoSided, at = 0;
            int Third(int face, int from, int to)
            {
                for (int i = face * 3; i < face * 3 + 3; i++)
                    if (!positions[corners[i]].Equals(positions[from]) && !positions[corners[i]].Equals(positions[to])) return corners[i];
                return from;
            }
            var places = new BentCorner[edges.Length];
            var triangles = new int[edges.Length / 4 * 6];
            for (int i = 0; i < edges.Length; i += 4)
            {
                int from = edges[i], to = edges[i + 1], own = Third(edges[i + 2], from, to);
                bool open = edges[i + 3] == ushort.MaxValue;
                int other = open ? from : Third(edges[i + 3], from, to);
                byte near = (byte)(edges[i + 2] < single ? 0 : 255), far = (byte)(open ? 255 : edges[i + 3] < single ? 0 : 128);
                for (int corner = 0; corner < 4; corner++)
                {
                    var (one, two) = corner < 2 ? (from, to) : (to, from);
                    BoneWeight a = weights[one], b = weights[two], c = weights[own], d = weights[other];
                    places[i + corner] = new BentCorner
                    {
                        at = positions[one], to = positions[two], own = positions[own], other = positions[other],
                        weights = new Vector4(a.weight0, b.weight0, c.weight0, d.weight0),
                        bones = new Color32((byte)a.boneIndex0, (byte)a.boneIndex1, (byte)b.boneIndex0, (byte)b.boneIndex1),
                        others = new Color32((byte)c.boneIndex0, (byte)c.boneIndex1, (byte)d.boneIndex0, (byte)d.boneIndex1),
                        corner = new Color32((byte)(corner % 2 * 255), (byte)(corner / 2 * 255), near, far),
                    };
                }
                foreach (int corner in new[] { 0, 1, 2, 2, 1, 3 }) triangles[at++] = i + corner;
            }
            var mesh = new Mesh { name = source.name + " outline", indexFormat = places.Length > 65535 ? IndexFormat.UInt32 : IndexFormat.UInt16 };
            owned.Add(mesh);
            VertexAttributeDescriptor Part(VertexAttribute part, VertexAttributeFormat format, int size) => new(part, format, size);
            mesh.SetVertexBufferParams(places.Length, Part(VertexAttribute.Position, VertexAttributeFormat.Float32, 3), Part(VertexAttribute.TexCoord0, VertexAttributeFormat.Float32, 3),
                Part(VertexAttribute.TexCoord1, VertexAttributeFormat.Float32, 3), Part(VertexAttribute.TexCoord2, VertexAttributeFormat.Float32, 3), Part(VertexAttribute.TexCoord3, VertexAttributeFormat.Float32, 4),
                Part(VertexAttribute.TexCoord4, VertexAttributeFormat.UNorm8, 4), Part(VertexAttribute.TexCoord5, VertexAttributeFormat.UNorm8, 4), Part(VertexAttribute.TexCoord6, VertexAttributeFormat.UNorm8, 4));
            mesh.SetVertexBufferData(places, 0, 0, places.Length);
            mesh.SetTriangles(triangles, 0);
            mesh.UploadMeshData(true);
            return mesh;
        }

        public Material OutlineMaterial
        {
            get
            {
                if (outline) return outline;
                owned.Add(outline = new Material(LoadShader("KartOutline")) { renderQueue = (int)RenderQueue.Transparent });
                Cover(outline);
                return outline;
            }
        }

        /// <summary>For BentOutline.</summary>
        public Material BentOutlineMaterial
        {
            get
            {
                if (bentOutline) return bentOutline;
                owned.Add(bentOutline = new Material(OutlineMaterial));
                bentOutline.EnableKeyword("BONES");
                return bentOutline;
            }
        }

        public static Matrix4x4 Mirrored(Matrix4x4 m)
        {
            // The first row and the first column change their signs, their crossing twice.
            m.m01 = -m.m01; m.m02 = -m.m02; m.m03 = -m.m03;
            m.m10 = -m.m10; m.m20 = -m.m20; m.m30 = -m.m30;
            return m;
        }

        public Texture2D Picture(int index)
        {
            if (index < 0) return Texture2D.whiteTexture;
            if (textures.TryGetValue(index, out var texture)) return texture;
            var source = Document.textures[index];
            texture = new Texture2D(2, 2, TextureFormat.RGBA32, source.mips, true) { name = source.name };
            texture.LoadImage(data.Bytes(source.data).ToArray(), false);
            if (paint != null && source.paint.bytes > 0) Paint(texture, source.paint);
            if (Plate > 0 && source.name == "kart:t1ImageName") KartPlate.Lay(texture, Plate);
            texture.filterMode = source.point ? FilterMode.Point : FilterMode.Trilinear;
            // Flames are seen along their length, and what is worn is small: there one sees that the web client's (without anisotropy) are softer.
            texture.anisoLevel = source.point || source.levels?.Length > 0 || Document.kind is "booster" or "driving" or "wear" ? 1 : 8;
            texture.wrapModeU = Wrap(source.wrapU);
            texture.wrapModeV = Wrap(source.wrapV);
            for (int i = 0; i < (source.levels?.Length ?? 0); i++)
            {
                var small = new Texture2D(2, 2, TextureFormat.RGBA32, false, true);
                small.LoadImage(data.Bytes(source.levels[i].data).ToArray(), false);
                texture.SetPixels32(small.GetPixels32(), i + 1);
                UnityEngine.Object.Destroy(small);
            }
            bool squeezed = Squeezed && texture.width % 4 == 0 && texture.height % 4 == 0;
            texture.Apply(source.mips && !(source.levels?.Length > 0), !squeezed);
            if (squeezed) { texture.Compress(false); texture.Apply(false, true); }
            owned.Add(texture);
            return textures[index] = texture;
        }

        /// <summary>Adds the two paint colours by the weights in the second picture's red and green.</summary>
        void Paint(Texture2D texture, PackBlob part)
        {
            var weights = new Texture2D(2, 2, TextureFormat.RGBA32, false, true);
            weights.LoadImage(data.Bytes(part).ToArray(), false);
            Color32[] pixels = texture.GetPixels32(), shares = weights.GetPixels32();
            UnityEngine.Object.Destroy(weights);
            byte Mixed(byte ground, Color32 share, int channel) => (byte)Mathf.Min(255, ground + (share.r * paint.primary[channel] + share.g * paint.high[channel]) / 255);
            for (int i = 0; i < pixels.Length; i++)
            {
                var (pixel, share) = (pixels[i], shares[i]);
                if ((share.r | share.g) != 0) pixels[i] = new Color32(Mixed(pixel.r, share, 0), Mixed(pixel.g, share, 1), Mixed(pixel.b, share, 2), pixel.a);
            }
            texture.SetPixels32(pixels);
        }

        static TextureWrapMode Wrap(int value) => value switch { 0 => TextureWrapMode.Repeat, 2 => TextureWrapMode.Mirror, _ => TextureWrapMode.Clamp };

        // three.js constants, starting at 200 and 0.
        static readonly BlendMode[] blends = { BlendMode.Zero, BlendMode.One, BlendMode.SrcColor, BlendMode.OneMinusSrcColor, BlendMode.SrcAlpha,
            BlendMode.OneMinusSrcAlpha, BlendMode.DstAlpha, BlendMode.OneMinusDstAlpha, BlendMode.DstColor, BlendMode.OneMinusDstColor, BlendMode.SrcAlphaSaturate };
        static readonly CompareFunction[] depths = { CompareFunction.Never, CompareFunction.Always, CompareFunction.Less, CompareFunction.LessEqual,
            CompareFunction.Equal, CompareFunction.GreaterEqual, CompareFunction.Greater, CompareFunction.NotEqual };

        /// <summary>What a kart's part is drawn with: only its two-sided triangles, a submesh of their own, show their backs. `mirrored`: turned inside out.</summary>
        public Material[] Materials(PackObject part, bool mirrored = false)
        {
            var mesh = Document.meshes[part.mesh];
            var look = !Document.materials[part.material].toon || mesh.twoSided * 3 == mesh.indices.bytes / 4 ? new[] { Material(part.material) }
                : mesh.twoSided == 0 || Through ? new[] { OneSided(part.material, mirrored) } : new[] { OneSided(part.material, mirrored), Material(part.material) };
            return Coat == null ? look : Coat.Over(part.node, look);
        }

        Material OneSided(int index, bool mirrored)
        {
            if (oneSided.TryGetValue((index, mirrored), out var material)) return material;
            material = Owned(new Material(Material(index)));
            material.SetFloat("_Cull", (float)(mirrored ? CullMode.Front : CullMode.Back));
            return oneSided[(index, mirrored)] = material;
        }

        public Material Material(int index)
        {
            if (materials.TryGetValue(index, out var material)) return material;
            var source = Document.materials[index];
            material = new Material(LoadShader(source.toon ? "KartToon" : "KartScenery")) { name = $"{Document.id} {index}" };
            material.SetTexture("_BaseMap", Picture(source.texture));
            material.SetVector("_AlphaTest", new Vector4(source.alphaTest, source.alphaFunction, source.alphaReference));
            material.SetFloat("_SrcBlend", (float)(source.blend ? blends[source.source - 200] : BlendMode.One));
            material.SetFloat("_DstBlend", (float)(source.blend ? blends[source.destination - 200] : BlendMode.Zero));
            Cover(material);
            material.SetFloat("_ZWrite", source.depthWrite ? 1 : 0);
            material.SetFloat("_ZTest", (float)(source.depthTest ? depths[source.depthFunction] : CompareFunction.Always));
            material.SetFloat("_Cull", (float)(source.side switch { 0 => CullMode.Back, 1 => CullMode.Front, _ => CullMode.Off }));
            if (source.toon)
            {
                material.SetTexture("_RampMap", Picture(source.environment));
                material.SetVector("_NormalUv", new Vector4(source.normalUv[0], source.normalUv[1]));
            }
            else
            {
                material.SetVector("_MaterialColor", new Vector4(source.color[0], source.color[1], source.color[2], source.color[3]));
                material.SetVector("_Stage", new Vector4(source.textureEnabled, source.lighting, source.textureOperation, source.textureAlpha));
            }
            // Day and night of 卡丁城 change its scenery alone, not karts and what they show (city-atmosphere.ts: trackRoot, skydomeRoot).
            material.SetVector("_Extra", new Vector4(source.currentAlpha, source.lightFactor, source.uvAnimated, source.sky ? 1 : Document.kind == "track" ? 0 : -1));
            material.SetVector("_UvOffsetScale", new Vector4(source.uv[0], source.uv[1], source.uv[2], source.uv[3]));
            material.SetFloat("_UvRotation", source.uvRotation);
            material.renderQueue = (int)(source.sky ? RenderQueue.Background : source.blend ? RenderQueue.Transparent
                : source.alphaTest > 0 ? RenderQueue.AlphaTest : RenderQueue.Geometry);
            owned.Add(material);
            return materials[index] = material;
        }

        /// <summary>What becomes of the picture's own alpha: see Upon.</summary>
        internal void Cover(Material material)
        {
            bool line = !material.HasFloat("_DstBlend");
            float source = line ? (float)BlendMode.SrcAlpha : material.GetFloat("_SrcBlend"), destination = line ? (float)BlendMode.OneMinusSrcAlpha : material.GetFloat("_DstBlend");
            material.SetFloat("_SrcCover", !upon ? source : destination == (float)BlendMode.One ? 0 : 1);
            if (!line) material.SetFloat("_DstCover", destination);
        }

        /// <summary>Something made for this pack's things, destroyed with them.</summary>
        public T Owned<T>(T made) where T : UnityEngine.Object { owned.Add(made); return made; }

        public static Shader LoadShader(string name) =>
            Resources.Load<Shader>(name) ?? throw new InvalidOperationException($"missing shader {name}");

        /// <summary>Destroys everything this pack made.</summary>
        public void Dispose() { foreach (var item in owned) UnityEngine.Object.Destroy(item); }
    }
}
