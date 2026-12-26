using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// What moves on a track: parts of the scenery, obstacles, textures and colours, all by the scene's clock. The physics
    /// moves its obstacles by the same clock, so they are where they are seen.
    /// </summary>
    sealed class Motion
    {
        /// <summary>Values sampled over one period (tools/export/motion.js).</summary>
        internal sealed class Curve
        {
            readonly PackCurve source;
            readonly int width;
            readonly float[] times, values;
            readonly HashSet<int> turns;  // samples with so much of a turn to the next that the matrices between them would shrink

            Curve(PackCurve source, float[] times, float[] values)
            {
                this.source = source;
                if (times.Length == 0) times = Enumerable.Range(0, source.frames).Select(at => at * source.periodMs / (source.frames - 1)).ToArray();  // a pack from before there were times
                (this.times, this.values) = (times, values);
                width = values.Length / source.frames;
                for (int from = 0; width == 16 && from < values.Length - 16; from += 16)
                    for (int column = from; column < from + 12; column += 4)
                        if (Vector3.Angle(Column(column), Column(column + 16)) > 2) (turns ??= new()).Add(from);
            }
            Vector3 Column(int at) => new(values[at], values[at + 1], values[at + 2]);
            public static Curve Of(GamePack pack, PackCurve source) => source is { frames: > 1 } ? new Curve(source, pack.Array<float>(source.times), pack.Array<float>(source.values)) : null;

            /// <summary>`length`: how long the whole curve is to take instead of its own time.</summary>
            public (int from, int to, float at) Place(double time, float length = 0)
            {
                if (length > 0 && source.spanMs > 0) time *= source.spanMs / length;
                time -= source.delayMs;
                double period = source.periodMs;
                time = source.loop ? time - System.Math.Floor(time / period) * period : System.Math.Clamp(time, 0, period);
                int from = System.Array.BinarySearch(times, (float)time);
                if (from < 0) from = System.Math.Max(0, ~from - 1);
                int to = System.Math.Min(from + 1, times.Length - 1);
                return (from * width, to * width, source.step || to == from ? 0 : (float)(time - times[from]) / (times[to] - times[from]));
            }

            public float Value(double time, float length = 0) { var (from, to, at) = Place(time, length); return Mathf.LerpUnclamped(values[from], values[to], at); }
            public Vector4 Four(double time, float length = 0)
            {
                var (from, to, at) = Place(time, length);
                return Vector4.LerpUnclamped(new Vector4(values[from], values[from + 1], values[from + 2], values[from + 3]), new Vector4(values[to], values[to + 1], values[to + 2], values[to + 3]), at);
            }
            public Matrix4x4 Matrix(double time, float length = 0)
            {
                var (from, to, at) = Place(time, length);
                var matrix = new Matrix4x4();
                if (turns?.Contains(from) == true)
                {
                    var next = matrix;
                    for (int i = 0; i < 16; i++) (matrix[i], next[i]) = (values[from + i], values[to + i]);
                    // The turn goes round, and only the rest straight: the original's matrices are not quite even, which shows on what is far from its centre.
                    GamePack.Split(matrix, out var place, out var turn, out _);
                    GamePack.Split(next, out var nextPlace, out var nextTurn, out _);
                    (matrix, next) = (Matrix4x4.Rotate(Quaternion.Inverse(turn)) * matrix, Matrix4x4.Rotate(Quaternion.Inverse(nextTurn)) * next);
                    for (int i = 0; i < 12; i++) matrix[i] = Mathf.LerpUnclamped(matrix[i], next[i], at);
                    matrix = Matrix4x4.Rotate(Quaternion.SlerpUnclamped(turn, nextTurn, at)) * matrix;
                    matrix.SetColumn(3, (Vector4)Vector3.LerpUnclamped(place, nextPlace, at) + new Vector4(0, 0, 0, 1));
                    return matrix;
                }
                for (int i = 0; i < 16; i++) matrix[i] = Mathf.LerpUnclamped(values[from + i], values[to + i], at);
                return matrix;
            }
            public void Vectors(double time, Vector3[] into)
            {
                var (from, to, at) = Place(time);
                for (int i = 0; i < into.Length; i++)
                    into[i] = new Vector3(-Mathf.LerpUnclamped(values[from + i * 3], values[to + i * 3], at),
                        Mathf.LerpUnclamped(values[from + i * 3 + 1], values[to + i * 3 + 1], at), Mathf.LerpUnclamped(values[from + i * 3 + 2], values[to + i * 3 + 2], at));
            }
            public void Pairs(double time, Vector2[] into)
            {
                var (from, to, at) = Place(time);
                for (int i = 0; i < into.Length; i++)
                    into[i] = new Vector2(Mathf.LerpUnclamped(values[from + i * 2], values[to + i * 2], at), Mathf.LerpUnclamped(values[from + i * 2 + 1], values[to + i * 2 + 1], at));
            }
        }

        // Matrices stay in the game's own frame until the end: its billboards are described in it.
        sealed class Node { public int scene, parent, billboard; public Matrix4x4 local, world; public Curve move, seen; public bool shown; }
        sealed class Part { public int node; public Transform outer, place; public Renderer renderer; public Mesh mesh; public Curve shape; public Vector3[] points; public Vector2[] pairs; }
        sealed class Look { public Material material; public readonly Curve[] channels = new Curve[7]; public Vector4 uv, stage, extra; public float rotation; }

        internal static readonly int light = Shader.PropertyToID("_Light"), uvOffsetScale = Shader.PropertyToID("_UvOffsetScale"), uvRotation = Shader.PropertyToID("_UvRotation"),
            stage = Shader.PropertyToID("_Stage"), extra = Shader.PropertyToID("_Extra"), materialColor = Shader.PropertyToID("_MaterialColor");

        readonly (Matrix4x4 matrix, Matrix4x4 inverse, bool sky)[] scenes;
        readonly Node[] nodes;
        readonly List<Part> parts = new();
        readonly List<Look> looks = new();

        public Motion(GamePack pack)
        {
            var document = pack.Document;
            scenes = System.Array.ConvertAll(document.scenes ?? System.Array.Empty<PackScene>(), scene => (Raw(scene.matrix), Raw(scene.matrix).inverse, scene.sky));
            // The models of a track (PackModel) move by themselves.
            var first = document.models is { Length: > 0 } models ? models[0] : null;
            var sceneNodes = document.sceneNodes ?? System.Array.Empty<PackSceneNode>();
            var curves = document.curves ?? System.Array.Empty<PackMaterialCurve>();
            if (first != null) (sceneNodes, curves) = (sceneNodes[..first.nodes], curves[..first.curves]);
            nodes = System.Array.ConvertAll(sceneNodes, node => new Node
                { scene = node.scene, parent = node.parent, billboard = node.billboard, local = Raw(node.matrix), move = Curve.Of(pack, node.move), seen = Curve.Of(pack, node.seen) });
            var byMaterial = new Dictionary<int, Look>();
            foreach (var curve in curves)
            {
                if (!byMaterial.TryGetValue(curve.material, out var look))
                {
                    var material = pack.Material(curve.material);
                    looks.Add(byMaterial[curve.material] = look = new Look
                        { material = material, uv = material.GetVector(uvOffsetScale), rotation = material.GetFloat(uvRotation), stage = material.HasVector(stage) ? material.GetVector(stage) : default, extra = material.GetVector(extra) });
                }
                look.channels[curve.channel] = Curve.Of(pack, curve.curve);
            }
        }

        /// <summary>The original keeps an alpha as a byte: what is over 1 starts again at nothing.</summary>
        internal static float Bytes(float alpha) => alpha == 1 ? 1 : ((int)(alpha * 255) & 255) / 255f;

        internal static Matrix4x4 Raw(float[] m)
        {
            var matrix = new Matrix4x4();
            for (int i = 0; i < 16; i++) matrix[i] = m[i];
            return matrix;
        }

        public void Add(GamePack pack, PackObject item, Mesh mesh, Renderer renderer)
        {
            var outer = new GameObject(renderer.name).transform;
            outer.SetParent(renderer.transform.parent, false);
            renderer.transform.SetParent(outer, false);
            var part = new Part { node = item.node, outer = outer, place = renderer.transform, renderer = renderer, mesh = mesh, shape = Curve.Of(pack, item.shape) };
            if (part.shape != null)
            {
                mesh.MarkDynamic();
                var room = mesh.bounds;
                room.Expand(room.size.magnitude + 1);  // for what it becomes
                mesh.bounds = room;
                if (item.shapeUv) part.pairs = new Vector2[mesh.vertexCount]; else part.points = new Vector3[mesh.vertexCount];
            }
            parts.Add(part);
        }

        public void Show(double time, Transform view)
        {
            foreach (var look in looks)
            {
                float Channel(int index, float still) => look.channels[index]?.Value(time) ?? still;
                look.material.SetVector(uvOffsetScale, new Vector4(Channel(0, look.uv.x), Channel(1, look.uv.y), Channel(2, look.uv.z), Channel(3, look.uv.w)));
                if (look.channels[4] != null) look.material.SetFloat(uvRotation, Channel(4, look.rotation));
                if (look.channels[5] != null)
                {
                    float alpha = Channel(5, 1);
                    look.material.SetVector(stage, new Vector4(look.stage.x, look.stage.y, look.stage.z, Bytes(alpha)));
                    look.material.SetVector(extra, new Vector4(alpha, look.extra.y, look.extra.z, look.extra.w));
                }
                if (look.channels[6] != null) look.material.SetVector(materialColor, look.channels[6].Four(time));
            }
            foreach (var node in nodes)
            {
                var above = node.parent < 0 ? null : nodes[node.parent];
                node.shown = (above == null || above.shown) && (node.seen == null || node.seen.Value(time) != 0);
                if (!node.shown) continue;
                var local = node.move?.Matrix(time) ?? node.local;
                node.world = above == null ? local : above.world * local;
                if (node.billboard >= 0) node.world = Facing(node.world, node.billboard, scenes[node.scene], view);
                // The game has a few broken curves (0/0): nothing is drawn there. Unity would leave the thing where it last stood.
                node.shown = Whole(node.world);
            }
            foreach (var part in parts)
            {
                if (part.node >= 0)
                {
                    var node = nodes[part.node];
                    if (part.renderer.enabled != node.shown) part.renderer.enabled = node.shown;
                    if (!node.shown) continue;
                    GamePack.Place(part.outer, part.place, GamePack.Mirrored(scenes[node.scene].matrix * node.world));
                }
                if (part.shape == null || !part.renderer.isVisible) continue;
                if (part.pairs != null) { part.shape.Pairs(time, part.pairs); part.mesh.SetUVs(0, part.pairs); }
                else { part.shape.Vectors(time, part.points); part.mesh.SetVertices(part.points); }
            }
        }

        static bool Whole(in Matrix4x4 m) => float.IsFinite(m.m00 + m.m01 + m.m02 + m.m03 + m.m10 + m.m11 + m.m12 + m.m13 + m.m20 + m.m21 + m.m22 + m.m23);

        /// <summary>Where a node is at any time. For a camera: the rest can only turn to it once it stands.</summary>
        public Matrix4x4 PlaceOf(int node, double time)
        {
            var place = Matrix4x4.identity;
            for (int i = node; i >= 0; i = nodes[i].parent) place = (nodes[i].move?.Matrix(time) ?? nodes[i].local) * place;
            return GamePack.Mirrored(scenes[nodes[node].scene].matrix * place);
        }

        /// <summary>Where a node is since the last Show.</summary>
        public Vector3 PositionOf(int node) => GamePack.Mirrored(scenes[nodes[node].scene].matrix * nodes[node].world).GetColumn(3);

        // ---- billboards: orientTrackBillboard of the web client (resources/billboard-orientation.ts)

        static Vector3 Mirror(Vector3 v) => new(-v.x, v.y, v.z);

        static Matrix4x4 Basis(Vector3 right, Vector3 up, Vector3 back, Vector3 position) =>
            new(right, up, back, new Vector4(position.x, position.y, position.z, 1));

        internal static Matrix4x4 Facing(Matrix4x4 source, int mode, in (Matrix4x4 matrix, Matrix4x4 inverse, bool sky) scene, Transform view)
        {
            // The sky moves with the camera.
            Vector3 camera = scene.inverse.MultiplyPoint3x4(scene.sky ? Vector3.zero : Mirror(view.position));
            Vector3 cameraRight = scene.inverse.MultiplyVector(Mirror(view.right)).normalized, cameraUp = scene.inverse.MultiplyVector(Mirror(view.up)).normalized,
                cameraBack = scene.inverse.MultiplyVector(-Mirror(view.forward)).normalized;
            Vector3 x = source.GetColumn(0), y = source.GetColumn(1), z = source.GetColumn(2), position = source.GetColumn(3);
            Vector3 nx = x.normalized, ny = y.normalized, nz = z.normalized;
            Vector3 World(Vector3 axis) => x * axis.x + y * axis.y + z * axis.z;
            Vector3 Local(Vector3 axis) => new(Vector3.Dot(nx, axis), Vector3.Dot(ny, axis), Vector3.Dot(nz, axis));
            var toCamera = camera - position;
            switch (mode)
            {
                case 3:
                {
                    float side = Vector3.Dot(toCamera, nx), depth = Vector3.Dot(toCamera, nz), distance = Mathf.Sqrt(side * side + depth * depth);
                    if (distance < 1e-18f) return source;
                    float angle = Mathf.Acos(Mathf.Clamp(side / distance, -1, 1)), turn = depth >= 0 ? Mathf.PI / 2 - angle : angle + Mathf.PI / 2;
                    float cos = Mathf.Cos(turn), sin = Mathf.Sin(turn);
                    return Basis(x * cos - z * sin, y, x * sin + z * cos, position);
                }
                case 5:
                {
                    if (toCamera.sqrMagnitude < 0.01f) return source;
                    toCamera.Normalize();
                    float dot = Vector3.Dot(cameraBack, toCamera);
                    Vector3 right = cameraRight, up = cameraUp;
                    if (dot < 0.9999989867210388f)
                    {
                        var axis = Vector3.Cross(toCamera, cameraBack);
                        float angle = Mathf.Acos(Mathf.Clamp(dot, -1, 1));
                        right = Turned(axis, angle, right);
                        up = Turned(axis, angle, up);
                    }
                    return Basis(World(Local(right)), World(Local(up)), World(Local(-toCamera)), position);
                }
                case 4:
                    return Basis(World(Local(-cameraRight)), World(Local(cameraUp)), World(Local(cameraBack)), position);
                case 1:
                {
                    Vector3 back = Local(cameraBack), up = Local(cameraUp), right = Local(-cameraRight);
                    float height = Mathf.Sqrt(up.z * up.z + right.z * right.z);
                    if (height > 1e-20f)
                        return Basis(World((up * up.z + right * right.z) / height), World((up * right.z - right * up.z) / height), World(-back), position);
                    return Basis(World(right), World(up), World(-back), position);
                }
                default:
                    return Basis(nx, ny, nz, position);
            }
        }

        // The original's rotation, with its transposed matrix and an axis that is not made one long.
        static Vector3 Turned(Vector3 axis, float angle, Vector3 v)
        {
            float cos = Mathf.Cos(angle), sin = Mathf.Sin(angle), rest = 1 - cos, x = axis.x, y = axis.y, z = axis.z;
            return new Vector3(
                v.x * (x * x * rest + cos) + v.y * (z * sin + x * y * rest) + v.z * (x * z * rest - y * sin),
                v.x * (x * y * rest - z * sin) + v.y * (y * y * rest + cos) + v.z * (x * sin + y * z * rest),
                v.x * (y * sin + x * z * rest) + v.y * (y * z * rest - x * sin) + v.z * (z * z * rest + cos));
        }
    }
}
