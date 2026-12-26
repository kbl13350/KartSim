using UnityEngine;

namespace KartClient
{
    /// <summary>The marks of the rear tyres on the road and the sparks beside them while a kart drifts, slips or spins (vehicle/drift-effect.ts).</summary>
    sealed class KartDrift
    {
        const int Marks = 96, Pairs = 47, Segments = Pairs - 1, Born = 10, Ages = 20;
        const float Lift = 0.02f;

        struct Pair { public Vector3 middle, first, second; public float v; }
        sealed class Mark
        {
            public int slot, count;
            public long commit, stop = -1, delay;
            public readonly Pair[] pairs = new Pair[Pairs];
        }
        struct Spark { public Vector3 origin, right, rear, up; public float phase, scale, shown; public int side, age; }
        /// <summary>The sparks of one kind, the oldest first.</summary>
        sealed class Sparks { public readonly Spark[] all = new Spark[Born * 2]; public int count; }

        readonly float[] sources;
        readonly float width;
        readonly KartChance chance = new();
        readonly float[] spans = new float[2];
        readonly KartStreaks marks, sparks, spins;
        readonly Mark[] slots = new Mark[Marks];
        readonly Mark[] active = new Mark[2];
        readonly Sparks drifting = new(), spinning = new();
        int next, highest, mode;
        bool second;

        public KartDrift(DrivingKart kart)
        {
            (sources, width) = (kart.skids, kart.skidWidth);
            spans[0] = -0.2f * chance.Share();
            chance.Next();
            spans[1] = 0.2f * chance.Share();
            chance.Next();
            marks = new KartStreaks("Tyre marks", KartDriving.Picture("skid"), Marks * Segments, 0);
            sparks = new KartStreaks("Sparks", KartDriving.Picture("drift"), Born * 2, 2);
            spins = new KartStreaks("Spin sparks", KartDriving.Picture("spinSlip"), Born * 2, 2, 3001);
        }

        /// <summary>The picture of the marks, with the left tyre's in its left half.</summary>
        public void Look(Texture picture) => marks.Look(picture, false);

        public void Reset()
        {
            active[0] = active[1] = null;
            next = highest = drifting.count = spinning.count = 0;
            second = false;
            marks.Show(0, 0, 0);
            Turn(0);
            Write();
        }

        /// <summary>The velocity's direction and what is right of it, and the kart's own axes, all in the frame of the scene.</summary>
        struct Axes { public Vector3 ahead, aside, right, forward; }

        /// <summary>`steps`: pictures of the web client since the last time; `emit`: the kart is to be seen.</summary>
        public void Show(in KartState state, bool slip, long now, int steps, bool emit, KartAround.RoadRay road)
        {
            // Not state.right: the web's counts x the other way round, and RaceGame's state between two ticks does not.
            var right = Vector3.Cross(state.forward, state.up);
            var axes = new Axes { right = right, forward = state.forward, ahead = state.forward, aside = right };
            if (state.velocity != Vector3.zero)
            {
                axes.ahead = state.velocity.normalized;
                axes.aside = Vector3.Cross(axes.ahead, state.up);
            }
            if (!slip) for (int side = 0; side * 2 < sources.Length; side++) Roll(side, state, axes, now, road);
            Turn(state.motionMode is 2 or 3 ? 2 : slip && state.speedKmh > 25 ? 1 : 0);
            for (int step = 0; step < steps; step++) Spray(state, axes, emit);
            Write();
        }

        // ---- tyre marks: each side draws one at a time, which stays until 95 others have come

        void Roll(int side, in KartState state, in Axes axes, long now, KartAround.RoadRay road)
        {
            float pressed = state.wheelCompression[2 + side] - 0.5f;
            bool blocked = !(pressed > -0.2f && pressed < 0.5f) || state.skidBlocked != 0;
            var mark = active[side];
            if (state.drifting != 0 && !blocked)
            {
                var pair = Touch(side, state, axes, road);
                if (mark == null)
                {
                    mark = active[side] = Begin();
                    (mark.pairs[0], mark.pairs[1], mark.count, mark.commit) = (pair, pair, 2, now);
                }
                mark.stop = -1;
                Extend(mark, pair, now);
                return;
            }
            if (mark == null) return;
            if (mark.stop < 0) (mark.stop, mark.delay) = (now, blocked ? 0 : 100);
            if (now - mark.stop >= mark.delay) active[side] = null;
            else Extend(mark, Touch(side, state, axes, road), now);
        }

        Mark Begin()
        {
            while (slots[next] != null && (slots[next] == active[0] || slots[next] == active[1])) next = (next + 1) % Marks;
            var mark = slots[next] ??= new Mark { slot = next };
            highest = Mathf.Max(highest, next + 1);
            next = (next + 1) % Marks;
            mark.stop = -1;
            for (int i = 0; i < Segments; i++) marks.Set(mark.slot * Segments + i, default, default, default, default, default, default, default, default, default);
            marks.Show(mark.slot * Segments, Segments, highest * Segments);
            return mark;
        }

        Pair Touch(int side, in KartState state, in Axes axes, KartAround.RoadRay road)
        {
            var place = state.position + axes.right * (sources[side * 2] * state.visualScale.x) - axes.forward * (sources[side * 2 + 1] * state.visualScale.z);
            if (road != null && road(place + Vector3.up, Vector3.down * 2, out var point, out _)) place = point;
            place.y += Lift;
            var half = axes.aside * (width * state.visualScale.x * Mathf.Max(Vector3.Dot(axes.aside, axes.right), 0.7f) / 2);
            return new Pair { middle = place, first = place - half, second = place + half };
        }

        void Extend(Mark mark, Pair pair, long now)
        {
            if (mark.count >= Pairs) return;
            pair.v = mark.pairs[mark.count - 2].v + Vector3.Distance(mark.pairs[mark.count - 2].middle, pair.middle);
            mark.pairs[mark.count - 1] = pair;
            float left = mark == active[1] ? 0.5f : 0;
            var before = mark.pairs[mark.count - 2];
            marks.Set(mark.slot * Segments + mark.count - 2, before.first, before.second, pair.first, pair.second,
                new Vector2(left, before.v), new Vector2(left + 0.499999f, before.v), new Vector2(left, pair.v), new Vector2(left + 0.499999f, pair.v), new Color32(255, 255, 255, 255));
            marks.Show(mark.slot * Segments + mark.count - 2, 1, highest * Segments);
            if (now - mark.commit <= 30) return;
            mark.pairs[mark.count++] = pair;
            mark.commit = now;
        }

        // ---- sparks

        /// <summary>0: sparks of a drift, 1: on a slippery road, 2: the kart is thrown about.</summary>
        void Turn(int wanted)
        {
            if (mode == wanted) return;
            mode = wanted;
            sparks.Look(KartDriving.Picture(mode switch { 0 => "drift", 1 => "driftSlip", _ => "driftAlternative" }), mode == 2);
            if (mode != 0) spins.Look(KartDriving.Picture(mode == 1 ? "spinSlip" : "spinAlternative"), mode == 2);
        }

        void Spray(in KartState state, in Axes axes, bool emit)
        {
            if (emit && (mode != 0 || state.drifting != 0 && state.grounded != 0 && state.speedKmh > 50 && state.forwardSpeed > 0))
            {
                for (int side = 0; side < 2; side++) Spawn(drifting, side, state, axes, mode == 0 ? 1 : 1.5f);
                if (mode != 0)
                {
                    if (!second) for (int side = 0; side < 2; side++) Spawn(spinning, side, state, axes, 1);
                    second = !second;
                }
            }
            Age(drifting);
            if (mode != 0) Age(spinning);
        }

        void Spawn(Sparks sparks, int side, in KartState state, in Axes axes, float scale)
        {
            float phase = chance.Share();
            int same = 0, oldest = -1;
            for (int i = 0; i < sparks.count; i++) if (sparks.all[i].side == side && same++ == 0) oldest = i;
            if (same >= Born) Drop(sparks, oldest);
            var size = state.visualScale;
            sparks.all[sparks.count++] = new Spark
            {
                side = side, phase = phase, scale = scale, shown = scale,
                origin = state.position + axes.right * ((side * 2 - 1) * 0.72f * size.x) - axes.forward * (0.7f * size.z),
                right = axes.aside * size.x, rear = axes.ahead * -size.z, up = state.up * size.y,
            };
        }

        static void Drop(Sparks sparks, int at)
        {
            for (int i = at + 1; i < sparks.count; i++) sparks.all[i - 1] = sparks.all[i];
            sparks.count--;
        }

        static void Age(Sparks sparks)
        {
            for (int i = sparks.count - 1; i >= 0; i--)
            {
                ref var spark = ref sparks.all[i];
                if (++spark.age > Ages) { Drop(sparks, i); continue; }
                spark.shown = spark.scale;
                spark.scale *= spark.age == 1 ? 2 : 0.3f;
            }
        }

        void Write()
        {
            var white = new Color32(255, 255, 255, 255);
            sparks.Clear();
            spins.Clear();
            for (int side = 0; side < 2; side++)
            {
                for (int i = 0; i < drifting.count; i++)
                {
                    ref var spark = ref drifting.all[i];
                    if (spark.side != side) continue;
                    var top = spark.right * (spans[side] * spark.shown) + spark.up * (0.43f * spark.shown);
                    Vector3 rear = spark.origin + spark.rear * spark.shown;
                    float v = 0.2f + 0.8f * spark.phase, u = spark.phase + 0.5f;
                    sparks.Add(rear, rear + top, spark.origin, spark.origin + top, new Vector2(spark.phase, v), new Vector2(spark.phase, 0), new Vector2(u, v), new Vector2(u, 0), white);
                }
                for (int i = 0; mode != 0 && i < spinning.count; i++)
                {
                    ref var spark = ref spinning.all[i];
                    if (spark.side != side) continue;
                    Vector3 aside = spark.right * (0.12f * spark.shown), front = spark.origin + spark.up * (0.05f * spark.shown), rear = front + spark.rear * spark.shown;
                    float u = spark.phase + 0.5f;
                    spins.Add(rear - aside, rear + aside, front - aside, front + aside, new Vector2(spark.phase, 0), new Vector2(spark.phase, 1), new Vector2(u, 0), new Vector2(u, 1), white);
                }
            }
            sparks.Show();
            spins.Show();
        }

        /// <summary>The marks lie below everything else that is seen through.</summary>
        public void Draw(Transform view, TrackView track) => marks.Sort(2000 - Vector3.Dot(view.position, view.forward), view, track);

        public void Dispose() { marks.Dispose(); sparks.Dispose(); spins.Dispose(); }
    }
}
