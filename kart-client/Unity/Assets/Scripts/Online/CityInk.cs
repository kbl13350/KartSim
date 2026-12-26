using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>Lines and shapes with smooth edges, drawn anew each time as on the web's 2D canvas: x to the right and y down, in units of its layer.</summary>
    [RequireComponent(typeof(CanvasRenderer))]
    sealed class CityInk : MaskableGraphic
    {
        readonly List<UIVertex> corners = new();
        readonly List<int> triangles = new();
        readonly List<Vector2> path = new();
        /// <summary>Added to every place.</summary>
        public Vector2 Moved;
        /// <summary>Degrees clockwise and size, about `Moved`.</summary>
        public float Turned, Size = 1;
        float edge = 1;

        public static CityInk On(Transform parent, string name)
        {
            var ink = UiKit.Stretch(name, parent).gameObject.AddComponent<CityInk>();
            ink.raycastTarget = false;
            return ink;
        }

        public void Begin() { corners.Clear(); triangles.Clear(); path.Clear(); (Moved, Turned, Size) = (Vector2.zero, 0, 1); edge = 1 / Mathf.Max(rectTransform.lossyScale.y, 0.01f); }
        public void End() => SetVerticesDirty();

        Vector2 Put(float x, float y)
        {
            var at = new Vector2(x, y) * Size;
            if (Turned != 0) { float sin = Mathf.Sin(Turned * Mathf.Deg2Rad), cos = Mathf.Cos(Turned * Mathf.Deg2Rad); at = new Vector2(at.x * cos - at.y * sin, at.x * sin + at.y * cos); }
            return at + Moved;
        }

        // ---- a path

        public CityInk To(float x, float y) { path.Add(Put(x, y)); return this; }

        /// <summary>Radians clockwise from the right.</summary>
        public CityInk Arc(float x, float y, float radius, float from = 0, float to = Mathf.PI * 2)
        {
            int steps = Mathf.Clamp(Mathf.CeilToInt(Mathf.Abs(to - from) * Mathf.Sqrt(radius * Size / edge) * 0.9f), 3, 96);
            for (int i = 0; i <= steps; i++) { float a = from + (to - from) * i / steps; To(x + Mathf.Cos(a) * radius, y + Mathf.Sin(a) * radius); }
            return this;
        }

        public CityInk Box(float x, float y, float width, float height, float round = 0) => Box(x, y, width, height, round, round);
        public CityInk Box(float x, float y, float width, float height, float above, float below)
        {
            if (above <= 0) To(x, y).To(x + width, y); else Arc(x + above, y + above, above, Mathf.PI, Mathf.PI * 1.5f).Arc(x + width - above, y + above, above, -Mathf.PI / 2, 0);
            if (below <= 0) To(x + width, y + height).To(x, y + height); else Arc(x + width - below, y + height - below, below, 0, Mathf.PI / 2).Arc(x + below, y + height - below, below, Mathf.PI / 2, Mathf.PI);
            return this;
        }

        // ---- what is done with it

        int Corner(Vector2 at, Color32 color)
        {
            corners.Add(new UIVertex { position = at, color = color });
            return corners.Count - 1;
        }
        void Four(int a, int b, int c, int d) { triangles.Add(a); triangles.Add(b); triangles.Add(c); triangles.Add(a); triangles.Add(c); triangles.Add(d); }

        /// <summary>Fills it; what is seen from its first point (a star, an arrow) is right too. `low`: the colour at the lower end.</summary>
        public CityInk Fill(Color color, Color? low = null, bool keep = false)
        {
            Tidy();
            if (path.Count > 2)
            {
                float top = float.PositiveInfinity, bottom = float.NegativeInfinity, area = 0;
                for (int i = 0; i < path.Count; i++)
                {
                    var (p, q) = (path[i], path[(i + 1) % path.Count]);
                    (top, bottom) = (Mathf.Min(top, p.y), Mathf.Max(bottom, p.y));
                    area += p.x * q.y - q.x * p.y;
                }
                Color At(float y) => low is { } other ? Color.Lerp(color, other, (y - top) / Mathf.Max(bottom - top, 0.01f)) : color;
                float side = area > 0 ? 1 : -1;
                int inner = corners.Count;
                for (int i = 0; i < path.Count; i++)
                {
                    var outward = Bend(i, true, side);
                    var tone = At(path[i].y);
                    Corner(path[i] - outward * edge / 2, tone);
                    tone.a = 0;
                    Corner(path[i] + outward * edge / 2, tone);
                }
                foreach (int corner in Cut(side)) triangles.Add(inner + corner * 2);
                for (int i = 0; i < path.Count; i++) { int j = (i + 1) % path.Count; Four(inner + i * 2, inner + i * 2 + 1, inner + j * 2 + 1, inner + j * 2); }
            }
            if (!keep) path.Clear();
            return this;
        }

        public CityInk Stroke(Color color, float width, bool closed = true, bool round = false, float dash = 0, float gap = 0)
        {
            Tidy();
            width *= Size;
            if (dash > 0) Dashes(color, width, closed, dash * Size, gap * Size);
            else if (path.Count > 1) Line(path, color, width, closed, round);
            path.Clear();
            return this;
        }

        void Line(List<Vector2> points, Color color, float width, bool closed, bool round)
        {
            Color clear = color; clear.a = 0;
            float half = Mathf.Max(width / 2 - edge / 2, 0), rim = width / 2 + edge / 2;
            if (width < edge) { color.a *= width / edge; rim = edge; }
            int begin = corners.Count, count = points.Count;
            for (int i = 0; i < count; i++)
            {
                var side = Bend(points, i, closed, 1);
                Corner(points[i] + side * rim, clear);
                Corner(points[i] + side * half, color);
                Corner(points[i] - side * half, color);
                Corner(points[i] - side * rim, clear);
            }
            for (int i = 0; i < (closed ? count : count - 1); i++)
            {
                int a = begin + i * 4, b = begin + (i + 1) % count * 4;
                for (int k = 0; k < 3; k++) Four(a + k, a + k + 1, b + k + 1, b + k);
            }
            if (closed || !round) return;
            foreach (var end in new[] { points[0], points[^1] }) Dot(end, width / 2, color);
        }

        void Dot(Vector2 at, float radius, Color color)
        {
            Color clear = color; clear.a = 0;
            int middle = Corner(at, color), steps = Mathf.Clamp(Mathf.CeilToInt(Mathf.Sqrt(radius / edge) * 7), 8, 48);
            for (int i = 0; i < steps; i++)
            {
                var way = new Vector2(Mathf.Cos(i * Mathf.PI * 2 / steps), Mathf.Sin(i * Mathf.PI * 2 / steps));
                Corner(at + way * Mathf.Max(radius - edge / 2, 0), color);
                Corner(at + way * (radius + edge / 2), clear);
            }
            for (int i = 0; i < steps; i++)
            {
                int a = middle + 1 + i * 2, b = middle + 1 + (i + 1) % steps * 2;
                triangles.Add(middle); triangles.Add(a); triangles.Add(b);
                Four(a, a + 1, b + 1, b);
            }
        }

        void Dashes(Color color, float width, bool closed, float dash, float gap)
        {
            var piece = new List<Vector2>();
            float left = dash;
            bool on = true;
            piece.Add(path[0]);
            for (int i = 0; i < (closed ? path.Count : path.Count - 1); i++)
            {
                Vector2 at = path[i], end = path[(i + 1) % path.Count];
                while ((end - at).magnitude is var way && way > left)
                {
                    at += (end - at) / way * left;
                    if (on) { piece.Add(at); Line(piece, color, width, false, false); }
                    piece.Clear();
                    on = !on;
                    left = on ? dash : gap;
                    if (on) piece.Add(at);
                }
                left -= (end - at).magnitude;
                if (on) piece.Add(end);
            }
            if (on && piece.Count > 1) Line(piece, color, width, false, false);
        }

        void Tidy()
        {
            for (int i = path.Count - 1; i > 0; i--) if ((path[i] - path[i - 1]).sqrMagnitude < 1e-6f) path.RemoveAt(i);
            if (path.Count > 1 && (path[0] - path[^1]).sqrMagnitude < 1e-6f) path.RemoveAt(path.Count - 1);
        }

        Vector2 Bend(int i, bool closed, float side) => Bend(path, i, closed, side);

        /// <summary>The way out of the line at a point, as long as the bend asks for.</summary>
        static Vector2 Bend(List<Vector2> points, int i, bool closed, float side)
        {
            int count = points.Count;
            var before = i > 0 ? points[i] - points[i - 1] : closed ? points[0] - points[^1] : points[1] - points[0];
            var after = i < count - 1 ? points[i + 1] - points[i] : closed ? points[0] - points[^1] : points[^1] - points[^2];
            (before, after) = (before.normalized, after.normalized);
            Vector2 a = new Vector2(before.y, -before.x) * side, b = new Vector2(after.y, -after.x) * side, middle = (a + b).normalized;
            if (middle == Vector2.zero) return a;
            return middle / Mathf.Max(Vector2.Dot(middle, a), 0.35f);
        }

        /// <summary>The triangles of the path (ears are cut off it one after another).</summary>
        List<int> Cut(float side)
        {
            var made = new List<int>();
            var left = new List<int>();
            for (int i = 0; i < path.Count; i++) left.Add(i);
            static float Cross(Vector2 a, Vector2 b, Vector2 c) => (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
            for (int tried = 0, at = 0; left.Count > 3 && tried < left.Count;)
            {
                int n = left.Count, ia = left[(at + n - 1) % n], ib = left[at % n], ic = left[(at + 1) % n];
                Vector2 a = path[ia], b = path[ib], c = path[ic];
                bool ear = Cross(a, b, c) * side >= 0;
                for (int k = 0; ear && k < n; k++)
                {
                    int other = left[k];
                    if (other == ia || other == ib || other == ic) continue;
                    var p = path[other];
                    ear = !(Cross(a, b, p) * side > 0 && Cross(b, c, p) * side > 0 && Cross(c, a, p) * side > 0);
                }
                if (!ear) { at = (at + 1) % n; tried++; continue; }
                made.Add(ia); made.Add(ib); made.Add(ic);
                left.RemoveAt(at % n);
                (tried, at) = (0, at % left.Count);
            }
            for (int k = 1; k < left.Count - 1; k++) { made.Add(left[0]); made.Add(left[k]); made.Add(left[k + 1]); }
            return made;
        }

        protected override void OnPopulateMesh(VertexHelper helper)
        {
            helper.Clear();
            var corner = new Vector2(rectTransform.rect.xMin, rectTransform.rect.yMax);
            foreach (var one in corners)
            {
                var put = one;
                put.position = new Vector3(corner.x + one.position.x, corner.y - one.position.y);
                helper.AddVert(put);
            }
            for (int i = 0; i + 2 < triangles.Count; i += 3) helper.AddTriangle(triangles[i], triangles[i + 1], triangles[i + 2]);
        }

        // ---- the signs of the city's maps (city-fuel-hud.ts, city-route-minimap.ts, city-map-window.ts)

        public static readonly Color Dark = WebUi.Hex(0x040e24, 0.9f);

        public CityInk Pump(float x, float y, float size, Color color)
        {
            Box(x, y + size * 0.08f, size * 0.58f, size * 0.88f, size * 0.08f).Fill(color);
            Box(x + size * 0.12f, y + size * 0.2f, size * 0.34f, size * 0.22f).Fill(WebUi.Hex(0x0a1c42, 0.9f));
            return To(x + size * 0.58f, y + size * 0.3f).To(x + size * 0.82f, y + size * 0.42f).To(x + size * 0.82f, y + size * 0.78f).To(x + size * 0.66f, y + size * 0.86f).Stroke(color, size * 0.09f, false, true);
        }

        public CityInk Pin(float x, float y, float size)
        {
            Arc(x, y - size * 0.35f, size * 0.75f, Mathf.PI * 0.85f, Mathf.PI * 2.15f).To(x, y + size).Fill(WebUi.Hex(0x26c43c), keep: true).Stroke(Color.white, Mathf.Max(1.5f, size * 0.25f));
            return Arc(x, y - size * 0.35f, size * 0.28f).Fill(Color.white);
        }

        /// <summary>The arrow for the own place, `heading` degrees from north.</summary>
        public CityInk Me(float x, float y, float heading, float size = 1)
        {
            var (moved, turned, sized) = (Moved, Turned, Size);
            (Moved, Turned, Size) = (Put(x, y), Turned + heading, Size * size);
            To(0, -11).To(8, 8).To(0, 4).To(-8, 8).Fill(WebUi.Hex(0x5fe3ff), keep: true).Stroke(Dark, 2);
            (Moved, Turned, Size) = (moved, turned, sized);
            return this;
        }
    }
}
