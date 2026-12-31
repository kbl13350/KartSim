using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>A thumb can drag the hub sideways, or grab the rim anywhere and rotate it.
    /// Keep the turn relative to the first contact, including across the bottom of the wheel.</summary>
    sealed class TouchWheel : Image
    {
        int? finger;
        float angle, bearing, origin, shown;
        bool hub;

        // The caller measures position from the centre in radii, before the graphic's rotation.
        internal bool Turn(int id, Vector2 point)
        {
            if (finger != null && finger != id) return false;
            float now = Mathf.Atan2(point.x, point.y) * Mathf.Rad2Deg;
            if (finger == null)
            {
                finger = id;
                origin = point.x;
                bearing = now;
                hub = point.sqrMagnitude < 0.36f;
            }
            // A swipe across the centre has no useful polar angle.
            if (!hub && point.sqrMagnitude < 0.09f) { hub = true; origin = 0; }
            angle = Mathf.Clamp(hub ? (point.x - origin) * 105 : angle + Mathf.DeltaAngle(bearing, now), -120, 120);
            bearing = now;
            return true;
        }

        internal void Release() { finger = null; angle = 0; }

        // Use the same digital steering edges as the buttons and gamepad. The dead zone absorbs tremor.
        internal KartKeys Direction => angle < -8 ? KartKeys.Left : angle > 8 ? KartKeys.Right : KartKeys.None;

        internal void Paint(bool held)
        {
            color = held ? Color.white : new Color(1, 1, 1, 0.77f);
            if (shown == angle) return;
            shown = angle;
            rectTransform.localRotation = Quaternion.Euler(0, 0, -angle);
        }

        protected override void OnPopulateMesh(VertexHelper mesh)
        {
            mesh.Clear();
            var box = rectTransform.rect;
            float radius = box.width * 0.43f;
            var navy = new Color32(12, 35, 72, 230);
            var rim = new Color32(215, 245, 255, 255);
            var cyan = new Color32(58, 222, 255, 255);
            var gold = new Color32(255, 221, 69, 255);
            Vector2 Point(float degrees, float distance)
            {
                float a = degrees * Mathf.Deg2Rad;
                return box.center + new Vector2(Mathf.Sin(a), Mathf.Cos(a)) * (radius * distance);
            }
            void Quad(Vector2 a, Vector2 b, Vector2 c, Vector2 d, Color shade)
            {
                int n = mesh.currentVertCount;
                Color32 ink = shade * color;
                mesh.AddVert(a, ink, Vector2.zero); mesh.AddVert(b, ink, Vector2.zero);
                mesh.AddVert(c, ink, Vector2.zero); mesh.AddVert(d, ink, Vector2.zero);
                mesh.AddTriangle(n, n + 1, n + 2); mesh.AddTriangle(n, n + 2, n + 3);
            }
            void Arc(float inner, float outer, Color shade, float from = 0, float to = 360)
            {
                for (float a = from; a < to; a += 5)
                {
                    float b = Mathf.Min(a + 5, to);
                    Quad(Point(a, inner), Point(a, outer), Point(b, outer), Point(b, inner), shade);
                }
            }
            Arc(0, 1, new Color32(8, 35, 71, 80));
            Arc(0.76f, 1, navy);
            Arc(0.955f, 1, rim);
            Arc(0.77f, 0.81f, cyan);
            foreach (int a in new[] { 90, 180, 270 })
            {
                Quad(Point(a - 38, 0.24f), Point(a - 7, 0.85f), Point(a + 7, 0.85f), Point(a + 38, 0.24f), navy);
                Quad(Point(a - 28, 0.24f), Point(a - 4, 0.81f), Point(a + 4, 0.81f), Point(a + 28, 0.24f), rim);
                Arc(0.845f, 0.92f, cyan, a - 23, a + 23);
            }
            Arc(0.756f, 1.02f, gold, -6, 6);
            Arc(0, 0.31f, navy);
            Arc(0.235f, 0.27f, cyan);
            Quad(Point(-120, 0.17f), Point(0, 0.16f), Point(120, 0.17f), Point(180, 0.01f), gold);
        }
    }
}
