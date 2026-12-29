using System;
using UnityEngine;
using UnityEngine.UI;

namespace KartBase
{
    // One UI mesh per depth layer, using the standard UI material. A spark or a
    // section of road is just vertices, with no per-particle objects or textures.
    internal sealed class BootEffects : UnityEngine.UI.Graphic
    {
        internal Action<BootEffects> Paint;
        VertexHelper mesh;

        protected override void OnPopulateMesh(VertexHelper target)
        {
            target.Clear();
            mesh = target;
            Paint?.Invoke(this);
            mesh = null;
        }

        internal void Quad(Vector2 a, Vector2 b, Vector2 c, Vector2 d, Color low, Color high)
        {
            int n = mesh.currentVertCount;
            mesh.AddVert(a, low, Vector2.zero);
            mesh.AddVert(b, high, Vector2.zero);
            mesh.AddVert(c, high, Vector2.zero);
            mesh.AddVert(d, low, Vector2.zero);
            mesh.AddTriangle(n, n + 1, n + 2);
            mesh.AddTriangle(n, n + 2, n + 3);
        }

        internal void Band(float x, float y, float width, float height, Color low, Color high, float slant = 0)
        {
            Quad(new Vector2(x, y), new Vector2(x + slant, y + height),
                new Vector2(x + width + slant, y + height), new Vector2(x + width, y), low, high);
        }

        internal void Ray(Vector2 from, Vector2 to, float width, Color color)
        {
            var delta = to - from;
            var offset = Vector2.Perpendicular(delta).normalized * width;
            Color clear = Fade(color, 0);
            int n = mesh.currentVertCount;
            mesh.AddVert(from, color, Vector2.zero);
            mesh.AddVert(from - delta * .25f, clear, Vector2.zero);
            mesh.AddVert(from + offset, clear, Vector2.zero);
            mesh.AddVert(to, clear, Vector2.zero);
            mesh.AddVert(from - offset, clear, Vector2.zero);
            mesh.AddTriangle(n, n + 1, n + 2);
            mesh.AddTriangle(n, n + 2, n + 3);
            mesh.AddTriangle(n, n + 3, n + 4);
            mesh.AddTriangle(n, n + 4, n + 1);
        }

        internal void Glow(Vector2 at, float rx, float ry, Color color, float slope = 0)
        {
            const int sides = 20;
            int n = mesh.currentVertCount;
            mesh.AddVert(at, color, Vector2.zero);
            Color clear = Fade(color, 0);
            for (int i = 0; i < sides; ++i)
            {
                float angle = i * (Mathf.PI * 2 / sides);
                float x = rx * Mathf.Cos(angle);
                mesh.AddVert(at + new Vector2(x, x * slope + ry * Mathf.Sin(angle)), clear, Vector2.zero);
            }
            for (int i = 0; i < sides; ++i)
                mesh.AddTriangle(n, n + 1 + (i + 1) % sides, n + 1 + i);
        }

        internal void Glint(Vector2 at, float radius, Color color)
        {
            if (radius < 1) return;
            Glow(at, radius, radius * .8f, Fade(color, .42f));
            var arm = new Vector2(radius, radius * .12f);
            for (int i = 0; i < 4; ++i)
            {
                Ray(at, at + arm, radius * .22f, Color.white);
                arm = Vector2.Perpendicular(arm);
            }
        }

        internal static Color Fade(Color color, float alpha)
        {
            color.a *= alpha;
            return color;
        }
    }
}
