using System.Collections.Generic;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// The original's black planes: quads that hide what stands wholly behind them, judged by its bounds (cullBlackPlanes of
    /// the web client). Tracks count on it: behind a wall there may be buildings higher than the wall.
    /// </summary>
    sealed class Blinds
    {
        const int Most = 5;  // the quad itself and its four edges

        readonly PackBlind[] quads;
        readonly Vector4[] planes;
        readonly int[] counts;
        readonly List<(Renderer renderer, Vector3 middle, Vector3 half)> still = new();
        readonly List<Renderer> moving = new();

        public Blinds(PackBlind[] quads)
        {
            this.quads = quads ?? System.Array.Empty<PackBlind>();
            planes = new Vector4[this.quads.Length * Most];
            counts = new int[this.quads.Length];
        }

        public void Add(PackObject item, Renderer renderer)
        {
            if (quads.Length == 0) return;
            if (item.node >= 0) moving.Add(renderer);
            else if (item.box is { Length: 6 } b)
                still.Add((renderer, new Vector3(b[0] + b[3], b[1] + b[4], b[2] + b[5]) / 2, new Vector3(b[3] - b[0], b[4] - b[1], b[5] - b[2]) / 2));
        }

        public void Show(Vector3 eye)
        {
            if (quads.Length == 0) return;
            eye.x = -eye.x;  // the game's own frame
            for (int i = 0; i < quads.Length; i++) SetUp(i, eye);
            foreach (var (renderer, middle, half) in still) Hide(renderer, Hidden(middle, half));
            foreach (var renderer in moving)
            {
                var bounds = renderer.bounds;
                Hide(renderer, Hidden(new Vector3(-bounds.center.x, bounds.center.y, bounds.center.z), bounds.extents));
            }
        }

        static void Hide(Renderer renderer, bool hidden) { if (renderer.forceRenderingOff != hidden) renderer.forceRenderingOff = hidden; }

        /// <summary>The space behind the quad as seen from here: below 0 of all its planes.</summary>
        void SetUp(int index, Vector3 eye)
        {
            var quad = quads[index];
            Vector3 Corner(int i) => new(quad.corners[i * 3], quad.corners[i * 3 + 1], quad.corners[i * 3 + 2]);
            static Vector4 Plane(Vector3 normal, Vector3 point) => new(normal.x, normal.y, normal.z, -Vector3.Dot(normal, point));
            var normal = new Vector3(quad.normal[0], quad.normal[1], quad.normal[2]);
            bool front = Vector3.Dot(Corner(0) - eye, normal) < 0;
            int count = 0, first = index * Most;
            planes[first + count++] = Plane(front ? normal : -normal, Corner(0));
            for (int i = 0; i < 4; i++)
            {
                if (quad.edges[i] == 0) continue;
                Vector3 from = Corner(front ? i : (i + 1) & 3), to = Corner(front ? (i + 1) & 3 : i);
                var side = Vector3.Cross(from - eye, to - from);
                planes[first + count++] = Plane(side == Vector3.zero ? Vector3.one : side / side.magnitude, from);
            }
            counts[index] = count;
        }

        bool Hidden(Vector3 middle, Vector3 half)
        {
            for (int i = 0; i < counts.Length; i++)
            {
                int at = i * Most, end = at + counts[i];
                for (; at < end; at++)
                {
                    var p = planes[at];
                    if (p.x * middle.x + p.y * middle.y + p.z * middle.z + p.w + Mathf.Abs(p.x) * half.x + Mathf.Abs(p.y) * half.y + Mathf.Abs(p.z) * half.z > 0) break;
                }
                if (at == end) return true;
            }
            return false;
        }
    }
}
