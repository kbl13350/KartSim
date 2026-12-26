using UnityEngine;

namespace KartClient
{
    /// <summary>The coloured ribbons behind the lamps and pipes of a kart that boosts (vehicle/tail-lamp-effect.ts).</summary>
    sealed class KartTrails
    {
        const int Capacity = 47;
        const float Lifetime = 0.09f, GhostLifetime = 0.4f, Brief = 0.6f;

        struct Point { public Vector3 place, first; public float scale, age; }
        sealed class Trail
        {
            public DrivingTrail source;
            public Transform node;
            public float width;
            public Color32 color;
            public bool active, pending;
            public long since, last;
            public readonly Point[] points = new Point[Capacity];
            public int from, count;
            public ref Point At(int index) => ref points[(from + index) % Capacity];
        }

        readonly Trail[] trails;
        readonly KartStreaks streaks;
        readonly Transform scene, body;

        /// <summary>A ghost's are longer, stay as wide in every bend as its kart stands, and one that begins anew goes on with the old.</summary>
        public bool Ghost;
        /// <summary>The kart stands: each is a straight piece behind it, as the web client's garage draws it.</summary>
        public bool Standing;
        const float Piece = 1.3f;

        float Life(Trail trail) => (Ghost ? GhostLifetime : Lifetime) * (trail.source.brief ? Brief : 1);

        public KartTrails(DrivingTrail[] source, Transform[] nodes, Transform body)
        {
            (scene, this.body) = (nodes[1], body);
            trails = System.Array.ConvertAll(source, trail => new Trail { source = trail, node = nodes[trail.node], width = trail.width });
            if (trails.Length > 0) streaks = new KartStreaks("Trails", KartDriving.Picture("trail"), trails.Length * (Capacity - 1), 1);
            streaks?.Look(KartDriving.Picture("trail"), true);
        }

        /// <summary>Those of the lamps take the colour of the worn ones; null: the kart's own.</summary>
        public void Look(int[] lamp)
        {
            foreach (var trail in trails)
            {
                var color = trail.source.brief ? trail.source.color : lamp ?? trail.source.color;
                trail.color = new Color32((byte)color[0], (byte)color[1], (byte)color[2], 255);
            }
        }

        public void Reset()
        {
            foreach (var trail in trails) (trail.active, trail.pending, trail.count) = (false, false, 0);
            streaks?.Clear();
            streaks?.Show();
        }

        /// <summary>One point more behind each of them, as in every picture of the web client.</summary>
        public void Show(int physicsState, long now)
        {
            var up = scene.TransformVector(Vector3.up);  // the frame of the kart's model, which an item can press flat
            foreach (var trail in trails)
            {
                if (physicsState == 0) trail.active = trail.pending = false;
                else if (physicsState is not (1 or 2) && !trail.active && !trail.pending) (trail.count, trail.pending, trail.since) = (Ghost ? trail.count : 0, true, now);
                if (trail.pending && now - trail.since >= 100) (trail.pending, trail.active, trail.last) = (false, true, now);
                if (!trail.active || Standing) continue;
                float elapsed = (now - trail.last) * 0.001f, life = Life(trail);
                trail.last = now;
                if (trail.count < Capacity)
                {
                    trail.count++;
                    trail.At(trail.count - 1) = new Point { place = trail.node.position, first = up, scale = up.magnitude };
                }
                for (int i = 0; i < trail.count; i++) trail.At(i).age += elapsed;
                while (trail.count > 0 && trail.At(0).age >= life) (trail.from, trail.count) = ((trail.from + 1) % Capacity, trail.count - 1);
            }
        }

        public void Draw(Vector3 eye, bool seen)
        {
            if (streaks == null) return;
            streaks.Clear();
            foreach (var trail in trails)
            {
                if (!trail.active || !seen) continue;
                float life = Life(trail);
                if (Standing && trail.count == 0)
                {
                    // Laid once, and only here: the kart has just been put on the stage of the page.
                    trail.count = 2;
                    for (int i = 0; i < 2; i++) trail.At(i) = new Point { place = trail.node.position + body.forward * (-Piece * i), first = body.forward, scale = scene.TransformVector(Vector3.up).magnitude, age = life * i };
                }
                Vector3 left = default, right = default;
                float old = 0;
                for (int i = 0; i < trail.count; i++)
                {
                    ref var point = ref trail.At(i);
                    var along = Ghost || Standing ? point.first : trail.At(Mathf.Min(i + 1, trail.count - 1)).place - trail.At(Mathf.Max(i - 1, 0)).place;
                    if (along == Vector3.zero) along = point.first;
                    var across = Vector3.Cross(eye - point.place, along);
                    float length = across.magnitude, age = Mathf.Min(1, point.age / life);
                    // The mirror turns the cross product round.
                    if (length > 0) across *= -trail.width * point.scale / 2 / length;
                    Vector3 a = point.place - across, b = point.place + across;
                    if (i > 0) streaks.Add(left, right, a, b, new Vector2(0, old), new Vector2(1, old), new Vector2(0, age), new Vector2(1, age), trail.color);
                    (left, right, old) = (a, b, age);
                }
            }
            streaks.Show();
        }

        public void Dispose() => streaks?.Dispose();
    }
}
