using UnityEngine;

namespace KartClient
{
    /// <summary>The streaks of air that fly past the camera above 170 km/h (class lv of the web client's vehicle.js).</summary>
    sealed class KartAir
    {
        const int Most = 50;
        static readonly (float intervalMs, float radius, int perHalf)[] rows = { (120, 38, 2), (110, 37.5f, 3), (100, 37, 4), (80, 36.5f, 4), (70, 36, 5), (70, 36, 5) };
        static readonly Vector3 from = new Vector3(-Mathf.Tan(75 * Mathf.Deg2Rad), 0, 50).normalized;
        static readonly Color32 color = new(255, 255, 255, 175);

        struct Streak { public Vector3 place; public float angle; public int picture; }

        readonly KartChance chance = new();
        readonly KartStreaks streaks = new("Air", KartDriving.Picture("zetAir"), Most, 3);
        readonly Streak[] all = new Streak[Most];
        int count;
        long emitted;

        public void Reset() { streaks.Clear(); streaks.Show(); }

        public void Draw(float speedKmh, Vector3 velocity, Transform camera, long now, int steps, bool seen)
        {
            streaks.Clear();
            if (seen && speedKmh > 170)
            {
                int row = speedKmh > 400 ? 5 : (int)((speedKmh - 170) / 230 * 5);
                for (int step = 0; step < steps; step++) Step(row, speedKmh * 0.25f, velocity, camera, now);
                Write(camera);
            }
            streaks.Show();
        }

        void Step(int row, float speed, Vector3 velocity, Transform camera, long now)
        {
            if (emitted == 0) emitted = now;
            float since = now - emitted;
            // In the camera's frame as three.js counts it: z towards the eye.
            var back = camera.InverseTransformDirection(-velocity);
            back.z = -back.z;
            back = (Quaternion.AngleAxis(10, Vector3.right) * back).normalized * (since * speed * 0.05f);
            for (int i = 0; i < count; i++) all[i].place += back;
            if (since <= rows[row].intervalMs) return;
            for (int half = 0; half < 2; half++)
                for (int i = 0; i < rows[row].perHalf; i++)
                {
                    float angle = Mathf.PI * (half - 0.5f) + Mathf.PI / rows[row].perHalf * i + chance.Share() * 5 * Mathf.Deg2Rad;
                    int picture = chance.Next() & (row < 2 ? 2 : 3);
                    if (count == Most) System.Array.Copy(all, 1, all, 0, --count);
                    all[count++] = new Streak { angle = angle, picture = picture, place = new Vector3(from.x * Mathf.Cos(angle), -from.x * Mathf.Sin(angle), from.z) * rows[row].radius };
                }
            emitted = now;
        }

        void Write(Transform camera)
        {
            for (int i = 0; i < count; i++)
            {
                var streak = all[i];
                float cos = Mathf.Cos(streak.angle), sin = Mathf.Sin(streak.angle), v = streak.picture * 42 / 128f;
                Vector3 At(float x, float y, float z) => camera.TransformPoint(x * cos + y * sin + streak.place.x, y * cos - x * sin + streak.place.y, -z - streak.place.z);
                streaks.Add(At(0, 0.2f, -70), At(0, -0.2f, -70), At(0.3f, 0.2f, -24.5f), At(0.3f, -0.2f, -24.5f), new Vector2(1, 0), new Vector2(1, v), new Vector2(0, 0), new Vector2(0, v), color);
            }
        }

        public void Dispose() => streaks.Dispose();
    }

    /// <summary>The two sprays of a hard hit against a wall (classes nv and IS): each flies apart in the upright plane across the kart.</summary>
    sealed class KartCrash
    {
        const int Most = 50, SeenMs = 300, EmitterMs = 180;

        struct Drop { public Vector2 way, place; public long born; public float scale; }
        sealed class Spray
        {
            public float lifeMs, intervalMs, speed, shrink, size;
            public int first, count;
            public bool active;
            public long begun, before, emitted;
            public KartStreaks streaks;
            public readonly Drop[] all = new Drop[Most];
        }

        readonly KartChance chance;
        readonly Spray[] sprays;
        readonly ItemModel model;
        long begun = -1;

        public KartCrash(ItemModel model)
        {
            this.model = model;
            chance = new KartChance();
            sprays = new[]
            {
                new Spray { lifeMs = 250, intervalMs = 60, first = 2, speed = 12, shrink = 0.9f, size = 0.7f, streaks = new KartStreaks("Crash 1", KartDriving.Picture("crash1"), Most, 0) },
                new Spray { lifeMs = 300, intervalMs = 50, first = 3, speed = 31, shrink = 0.98f, size = 0.1f, streaks = new KartStreaks("Crash 2", KartDriving.Picture("crash2"), Most, 0) },
            };
        }

        public void Reset()
        {
            begun = -1;
            foreach (var spray in sprays)
            {
                (spray.count, spray.active, spray.begun, spray.before, spray.emitted) = (0, false, 0, 0, 0);
                spray.streaks.Clear();
                spray.streaks.Show();
            }
        }

        public void Draw(bool hit, Transform kart, Transform camera, TrackView track, ItemDraws draws, long now, int steps)
        {
            if (hit)
            {
                begun = now;
                foreach (var spray in sprays)
                {
                    (spray.active, spray.begun, spray.before) = (true, now, now);
                    for (int i = 0; i < spray.first; i++) Spawn(spray, now);
                }
            }
            bool seen = begun >= 0 && now - begun <= SeenMs;
            if (seen) model.Draw(now - begun, kart.localToWorldMatrix, camera, draws);
            foreach (var spray in sprays)
            {
                spray.streaks.Clear();
                if (seen)
                {
                    // Both under the model, which stands at the same place, and the second under the first.
                    spray.streaks.Sort(Vector3.Dot(kart.position - camera.position, camera.forward) + (spray == sprays[1] ? -0.001f : -0.002f), camera, track);
                    for (int i = 0; i < spray.count; i++)
                    {
                        var drop = spray.all[i];
                        float half = spray.size * drop.scale / 2;
                        Vector3 place = kart.TransformPoint(-drop.place.x, drop.place.y, 0), right = camera.right * half, up = camera.up * half;
                        spray.streaks.Add(place - right - up, place + right - up, place - right + up, place + right + up, new Vector2(0, 0), new Vector2(0, 1), new Vector2(1, 0), new Vector2(1, 1), new Color32(255, 255, 255, 255));
                    }
                }
                spray.streaks.Show();
                if (spray.active) Move(spray, now, steps);
            }
        }

        void Move(Spray spray, long now, int steps)
        {
            if (now - spray.begun > EmitterMs) spray.active = false;
            if (now - spray.emitted > spray.intervalMs)
            {
                Spawn(spray, now);
                spray.emitted = now;
            }
            float far = (now - spray.before) * 0.001f * spray.speed;
            spray.before = now;
            int kept = 0;
            for (int i = 0; i < spray.count; i++)
            {
                var drop = spray.all[i];
                if (now - drop.born > spray.lifeMs) continue;
                drop.place += drop.way * far;
                for (int step = 0; step < steps; step++) drop.scale *= spray.shrink;
                spray.all[kept++] = drop;
            }
            spray.count = kept;
        }

        void Spawn(Spray spray, long now)
        {
            float angle = (chance.Share() - 0.5f) * Mathf.PI;
            var way = new Vector2(Mathf.Sin(angle), Mathf.Cos(angle));
            if (spray.count == Most) System.Array.Copy(spray.all, 1, spray.all, 0, --spray.count);
            spray.all[spray.count++] = new Drop { way = way, place = way * (chance.Share() * 0.6f), born = now, scale = 1 };
        }

        public void Dispose() { foreach (var spray in sprays) spray.streaks.Dispose(); }
    }
}
