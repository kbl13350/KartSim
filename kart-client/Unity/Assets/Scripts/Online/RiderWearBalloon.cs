using UnityEngine;
using UnityEngine.Rendering;

namespace KartClient
{
    /// <summary>
    /// A balloon on its wire (Jw in the web client's vehicle.js, tether-motion.ts): pulled up, held by the wire and slowed by
    /// the air, all in the world, so that it stays behind when the kart moves. Counted in the web's frame.
    /// </summary>
    sealed class WornBalloon
    {
        const int Rings = 10, Frames = 30;
        const float Thick = 0.02f;
        const int PlainWire = 0x1379db;

        public readonly WornModel Model;
        readonly RiderWearOrder order;
        readonly Transform marker, root, swing;
        readonly GamePack pack;
        readonly Material wire;
        readonly Mesh line;
        readonly Vector3[] points = new Vector3[Rings], corners = new Vector3[Rings * 3];
        readonly Vector3 rest;
        readonly float limit, lift, drag;
        readonly float[] recent = new float[Frames], sorted = new float[Frames];
        readonly ColorEntry paint, previewPaint;
        Vector3 local, place, speed;
        double last;
        int frames;
        Color dye;
        bool light;

        public WornBalloon(GamePack pack, Transform marker, int paint, RiderWearOrder order)
        {
            (this.pack, this.marker, this.order) = (pack, marker, order);
            var wear = pack.Document.wear;
            rest = wear.place?.Length == 3 ? new Vector3(wear.place[0], wear.place[1], wear.place[2]) : new Vector3(0, 0.7f, 1);
            (limit, lift, drag) = (wear.wireLimit > 0 ? wear.wireLimit : 1.3f, wear.lift > 0 ? wear.lift : 80, wear.drag > 0 ? wear.drag : 3);
            (this.paint, previewPaint) = (Content.Paint(paint), Content.Paint(paint == 0 ? 1 : paint));
            root = New("Balloon", marker);
            swing = New("Swing", root);
            Model = new WornModel(pack, wear.models[0], swing, order);
            var triangles = new int[(Rings - 1) * 18];
            for (int ring = 0, at = 0; ring < Rings - 1; ring++)
                for (int side = 0; side < 3; side++)
                {
                    int a = ring * 3 + side, b = ring * 3 + (side + 1) % 3;
                    foreach (int corner in new[] { a, b, a + 3, b, b + 3, a + 3 }) triangles[at++] = corner;
                }
            line = pack.Owned(new Mesh { name = "Wire", vertices = corners, triangles = triangles, bounds = new Bounds(Vector3.zero, Vector3.one * 8) });
            line.MarkDynamic();
            wire = pack.Owned(new Material(GamePack.LoadShader("KartScenery")) { name = "Wire" });
            wire.SetVector("_Stage", new Vector4(0, 1, 0, 1));
            wire.SetVector("_Extra", new Vector4(1, 1, 0, -1));
            wire.SetFloat("_Cull", (float)CullMode.Off);
            WornModel.Draw(New("Wire", root), line, wire);
        }

        static Transform New(string name, Transform parent)
        {
            var made = new GameObject(name) { layer = parent.gameObject.layer }.transform;
            made.SetParent(parent, false);
            return made;
        }

        public bool Has(Transform part) => part.IsChildOf(root);
        public void Hide(bool on) { if (root.gameObject.activeSelf == on) root.gameObject.SetActive(!on); }

        public void Reset(double now, bool racing)
        {
            Model.Reset(now);
            (last, frames) = (0, 0);
            place = speed = Vector3.zero;
            var color = racing ? paint : previewPaint;
            dye = color != null ? new Color(color.primary[0] / 255f, color.primary[1] / 255f, color.primary[2] / 255f) : WebUi.Hex(PlainWire);
            Tint();
            Hang(rest);
        }

        /// <summary>three.js makes light of this colour's numbers, which is darker; only in the lobby's room (my-room-scene.ts) it makes numbers of it again.</summary>
        void Tint()
        {
            light = !order.Room;
            wire.SetVector("_MaterialColor", light ? dye.linear : dye);
        }

        public void Show(double now)
        {
            if (!root.gameObject.activeInHierarchy) return;
            if (light == order.Room) Tint();
            Model.Show(now);
            var frame = GamePack.Mirrored(marker.localToWorldMatrix);
            if (last == 0) (place, speed) = (frame.MultiplyPoint3x4(local), Vector3.zero);
            else if (last < now)
            {
                Fly(frame.MultiplyPoint3x4(new Vector3(rest.x, rest.y, 0)), Steady((float)(now - last) * 0.001f));
                Hang(frame.inverse.MultiplyPoint3x4(place));
            }
            last = now;
        }

        /// <summary>One picture that took far longer than the others would fling the balloon about.</summary>
        float Steady(float seconds)
        {
            recent[frames++ % Frames] = seconds;
            int count = Mathf.Min(frames, Frames);
            System.Array.Copy(recent, sorted, count);
            System.Array.Sort(sorted, 0, count);
            float median = sorted[count >> 1];
            return seconds > median * 4 + 0.004f ? median : seconds;
        }

        void Fly(Vector3 anchor, float seconds)
        {
            const float step = 0.01f;
            float length = rest.z, reach = length + length;
            for (float left = Mathf.Min(seconds, 0.05f); left > 0; left -= step)
            {
                float time = Mathf.Min(left, step);
                var offset = place - anchor;
                float distance = offset.magnitude;
                if (distance >= reach)
                {
                    offset *= reach / distance;
                    place = anchor + offset;
                    distance = reach;
                }
                var force = distance >= length ? offset / distance * (-1000 * (Mathf.Min(limit * length, distance) - length)) : Vector3.zero;
                force.y += lift;
                speed += (force - drag * speed) * time;
                place += speed * time;
            }
        }

        /// <summary>Bends the wire to where the balloon is, and turns the balloon along its end.</summary>
        void Hang(Vector3 to)
        {
            local = to;
            float x = rest.x * 2, y = rest.y * 2;
            for (int i = 1; i < Rings; i++)
            {
                float at = i / 9f, before = 1 - at;
                points[i] = i == Rings - 1 ? to : new Vector3((x * before + to.x * at) * at, (y * before + to.y * at) * at, to.z * at);
            }
            float upY = 0, upZ = x;
            for (int i = 0; i < Rings; i++)
            {
                var along = points[Mathf.Min(i + 1, Rings - 1)] - points[Mathf.Max(i - 1, 0)];
                float length = along.magnitude;
                along = length == 0 ? Vector3.up : along / length;
                float flat = Mathf.Sqrt(along.y * along.y + along.z * along.z);
                if (flat != 0) (upY, upZ) = (along.z / flat, -along.y / flat);
                Vector3 up = new(0, upY, upZ), side = new(along.z * upY - along.y * upZ, along.x * upZ, -along.x * upY);
                Put(i * 3, points[i] + up * Thick);
                Put(i * 3 + 1, points[i] - up * (Thick * 0.5f) - side * (Thick * 0.85f));
                Put(i * 3 + 2, points[i] - up * (Thick * 0.5f) + side * (Thick * 0.85f));
                if (i == Rings - 1) GamePack.Place(swing, GamePack.Mirrored(new Matrix4x4(side, up, along, new Vector4(to.x, to.y, to.z, 1))));
            }
            line.SetVertices(corners);
        }

        void Put(int corner, Vector3 at) => corners[corner] = new Vector3(-at.x, at.y, at.z);

        public void Dispose() { if (root) Object.Destroy(root.gameObject); }
    }
}
