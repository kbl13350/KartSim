using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.Rendering;

namespace KartClient
{
    /// <summary>The lanes and turns that the node drives its cars on, and the lights over the junctions (city-traffic-network.ts).</summary>
    sealed class CityStreets
    {
        public sealed class Path
        {
            public int index;
            public int[] next;
            public double[] x, z, y, s;
            public double length;
            internal float[] ground;
        }
        public sealed class Plan { public double greenA, greenB, yellow, allRed, offset; }
        public sealed class Lamp { public double x, y, z, heading, length; public int group; public Plan plan; }
        public struct Spot { public double x, z, y, dx, dz; }

        public readonly uint wire;
        public readonly Path[] paths;
        public readonly List<Lamp> lamps = new();

        public CityStreets(JObject from)
        {
            wire = Convert.ToUInt32(((string)from["id"])[..8], 16);
            paths = from["paths"].Select((one, index) =>
            {
                double[] all = one["p"].Select(value => (double)value).ToArray();
                int count = all.Length / 3;
                var path = new Path { index = index, next = one["next"].Select(value => (int)value).ToArray(), x = new double[count], z = new double[count], y = new double[count], s = new double[count] };
                for (int k = 0; k < count; k++)
                {
                    (path.x[k], path.z[k], path.y[k]) = (all[3 * k], all[3 * k + 1], all[3 * k + 2]);
                    if (k > 0) path.s[k] = path.s[k - 1] + CityData.Apart(path.x[k], path.z[k], path.x[k - 1], path.z[k - 1]);
                }
                path.length = path.s[count - 1];
                return path;
            }).ToArray();
            foreach (var junction in from["junctions"])
            {
                if ((string)junction["control"] != "signal" || junction["signal"] is not JObject signal || junction["lamps"] is not JArray heads) continue;
                var plan = signal.ToObject<Plan>();
                foreach (var head in heads)
                {
                    if (junction["approaches"].ElementAtOrDefault((int)head["approach"]) is not { } approach) continue;
                    var lamp = head.ToObject<Lamp>();
                    (lamp.plan, lamp.group) = (plan, (int?)approach["group"] ?? 0);
                    lamps.Add(lamp);
                }
            }
        }

        /// <summary>The place at a distance along a path, `aside` metres to its left, with the way it leads there.</summary>
        public static Spot At(Path path, double distance, double aside = 0)
        {
            int low = 0, high = path.s.Length - 2;
            while (low < high) { int middle = low + high + 1 >> 1; if (path.s[middle] <= distance) low = middle; else high = middle - 1; }
            double length = path.s[low + 1] - path.s[low], t = length > 0 ? Math.Max(0, Math.Min(1, (distance - path.s[low]) / length)) : 0;
            double dx = path.x[low + 1] - path.x[low], dz = path.z[low + 1] - path.z[low], far = CityData.Apart(dx, dz, 0, 0);
            if (far == 0) far = 1;
            (dx, dz) = (dx / far, dz / far);
            return new Spot
            {
                dx = dx, dz = dz, x = path.x[low] + (path.x[low + 1] - path.x[low]) * t + dz * aside, z = path.z[low] + (path.z[low + 1] - path.z[low]) * t - dx * aside,
                y = path.y[low] + (path.y[low + 1] - path.y[low]) * t,
            };
        }

        /// <summary>What a group of lights shows at a time of the node: 0 red, 1 green, 2 yellow.</summary>
        public static int Shows(Plan plan, int group, double tick)
        {
            static double Ms(double seconds) => Math.Floor(seconds * 1000 + 0.5);
            double a = Ms(plan.greenA), b = Ms(plan.greenB), yellow = Ms(plan.yellow), red = Ms(plan.allRed), cycle = a + b + 2 * (yellow + red);
            double t = (Math.Truncate(tick) + Ms(plan.offset)) % cycle;
            if (t < 0) t += cycle;
            double local = (t - (group == 1 ? a + yellow + red : 0) + cycle) % cycle, green = group == 1 ? b : a;
            return local < green ? 1 : local < green + yellow ? 2 : 0;
        }
    }

    /// <summary>The lamps of the traffic lights, one mesh of discs before the bars of the scenery (city-traffic-lights.ts).</summary>
    sealed class CityLamps
    {
        const int Sides = 12, Corners = (Sides + 1) * 3;
        const float Radius = 0.15f, Before = 0.24f;
        // three.js makes light of these numbers, which is darker, and the race's renderer writes it as it is.
        static readonly Color[] lit = Light(0xff2a1a, 0xffc21a, 0x2aff6a), dark = Light(0x3a0c08, 0x3a2a06, 0x08301a);
        static Color[] Light(params int[] colors) => Array.ConvertAll(colors, color => WebUi.Hex(color).linear);

        readonly CityStreets streets;
        readonly GameObject root;
        readonly Mesh mesh;
        readonly Material look;
        readonly Color[] colors;
        readonly int[] shown;
        double at = double.NegativeInfinity;

        public CityLamps(CityStreets streets, Transform parent)
        {
            this.streets = streets;
            var places = new List<Vector3>();
            var triangles = new List<int>();
            foreach (var lamp in streets.lamps)
            {
                double h = lamp.heading * Math.PI / 180, fx = Math.Sin(h), fz = -Math.Cos(h);
                // The drivers' left.
                double lx = -fz, lz = fx;
                for (int k = 0; k < 3; k++)
                {
                    double along = lamp.length * 0.32 * (1 - k);
                    int first = places.Count;
                    var middle = CityData.World(lamp.x + fx * Before + lx * along, lamp.y, lamp.z + fz * Before + lz * along);
                    places.Add(middle);
                    for (int i = 0; i < Sides; i++)
                    {
                        float turn = i * 2 * Mathf.PI / Sides;
                        places.Add(middle + new Vector3(-(float)lx * Mathf.Cos(turn), Mathf.Sin(turn), (float)lz * Mathf.Cos(turn)) * Radius);
                        triangles.AddRange(new[] { first, first + 1 + i, first + 1 + (i + 1) % Sides });
                    }
                }
            }
            (colors, shown) = (new Color[places.Count], Enumerable.Repeat(-1, streets.lamps.Count).ToArray());
            mesh = new Mesh { indexFormat = IndexFormat.UInt32, vertices = places.ToArray(), triangles = triangles.ToArray(), uv = new Vector2[places.Count], colors = colors };
            mesh.RecalculateBounds();
            look = new Material(KartBase.Art.Load<Shader>("KartScenery"));
            look.SetVector("_Stage", new Vector4(0, 0, 1, 1));
            look.SetVector("_Extra", new Vector4(1, 1, 0, -1));
            look.SetFloat("_Cull", 0);
            root = new GameObject("Traffic lights", typeof(MeshFilter), typeof(MeshRenderer));
            root.transform.SetParent(parent, false);
            root.GetComponent<MeshFilter>().sharedMesh = mesh;
            root.GetComponent<MeshRenderer>().sharedMaterial = look;
        }

        public void Frame(double now, double tick)
        {
            if (now - at < 200) return;
            at = now;
            bool changed = false;
            for (int i = 0; i < shown.Length; i++)
            {
                int shows = CityStreets.Shows(streets.lamps[i].plan, streets.lamps[i].group, tick);
                if (shown[i] == shows) continue;
                (shown[i], changed) = (shows, true);
                for (int k = 0; k < 3; k++)
                {
                    var color = shows == new[] { 0, 2, 1 }[k] ? lit[k] : dark[k];
                    for (int c = 0; c < Sides + 1; c++) colors[i * Corners + k * (Sides + 1) + c] = color;
                }
            }
            if (changed) mesh.colors = colors;
        }

        public void Dispose() { UnityEngine.Object.Destroy(root); UnityEngine.Object.Destroy(mesh); UnityEngine.Object.Destroy(look); }
    }

    /// <summary>
    /// The cars of the node (city-traffic.ts): shown a little in the past, between two of its frames along the lanes and turns they drove,
    /// set onto the road and drawn as karts with drivers; a few of these are lent to the cars that are nearest.
    /// </summary>
    sealed class CityCars
    {
        const double Behind = 260, Forgotten = 1600, Lift = 0.12, Step = 2;
        const int MostDrawn = 22, MostKept = 28, From = 190;
        const int Brakes = 1, Horn = 16;

        // Kart, driver, name, paint, dye.
        static readonly (int kart, int character, string driver, int paint, int dye)[] all =
        {
            (967, 5, "胖墩", 2, 3), (30, 4, "葱头", 2, 4), (345, 3, "黑妞", 1, 9), (27, 1, "宝宝", 6, 1), (1046, 7, "小强", 1, 8), (1417, 8, "小乖", 9, 9), (252, 2, "皮蛋", 4, 4), (44, 12, "R博士", 8, 10),
            (931, 15, "吉米", 8, 6), (99, 14, "妮妮", 10, 9), (682, 9, "海盗船长", 1, 8), (384, 18, "嘟嘟", 2, 5), (1421, 10, "奇奇", 3, 7), (758, 19, "茜茜", 11, 6), (467, 6, "蓝蓝", 1, 6), (346, 25, "雯雯", 5, 2),
        };

        internal struct Shot { public double tick; public CityCar of; }
        public sealed class Car
        {
            internal int id, model, honks;
            internal readonly List<Shot> shots = new();
            internal double seenAt, honkAt = double.NegativeInfinity, speed;
            internal bool brakes;
            internal float steer;
            internal Loan loan;
            internal Pose pose;
        }
        internal sealed class Loan { public int preset, index; public KartView view; public Car car; }
        /// <summary>In the game's frame, x east and z south as on the map.</summary>
        internal struct Pose { public double x, y, z; public Vector3 forward, right, up; public Vector3 Unity => new(-(float)x, (float)y, (float)z); }

        public readonly CityStreets streets;
        readonly string instance, server;
        readonly Func<double> node;
        readonly Func<double, double, double, double?> groundAt;
        readonly CityFleet.VehicleRoad road;
        readonly Dictionary<int, Car> cars = new();
        readonly List<Loan> loans = new();
        readonly (int kart, int character, string driver, int paint, int dye)[] presets;
        readonly HashSet<int> broken = new();
        double assigned = double.NegativeInfinity;
        int next;
        bool loading, closed;

        public CityCars(CityStreets streets, string instance, string server, Func<double> node, Func<double, double, double, double?> groundAt, CityFleet.VehicleRoad road)
        {
            (this.streets, this.instance, this.server, this.node, this.groundAt, this.road) = (streets, instance, server, node, groundAt, road);
            presets = all.Where(one => Content.Kart(one.kart) != null && Content.Rider(one.character, 0) != null).ToArray();
        }

        // ---- the node's frames

        public void Receive(uint tick32, uint network, CityCar[] states)
        {
            if (closed || network != streets.wire) return;
            double now = MultiRace.Now, server = node(), span = 4294967296.0, tick = tick32 + Math.Floor((server - tick32) / span + 0.5) * span;
            foreach (var state in states)
            {
                if (state.path >= streets.paths.Length) continue;
                if (!cars.TryGetValue(state.id, out var car)) cars[state.id] = car = new Car { id = state.id };
                if (car.shots.Count > 0)
                {
                    var last = car.shots[^1];
                    if (tick <= last.tick) continue;
                    // It started again somewhere else.
                    if (Way(last.of, state) == null) car.shots.Clear();
                }
                car.shots.Add(new Shot { tick = tick, of = state });
                if ((state.flags & Horn) != 0 && now - car.honkAt > 1500) { car.honkAt = now; car.honks++; }
                if (car.shots.Count > 8) car.shots.RemoveAt(0);
                (car.model, car.seenAt) = (state.model, now);
            }
        }

        /// <summary>What it drove from one state to the next, over at most three paths; null when they do not follow each other.</summary>
        (CityStreets.Path path, double from, double to)[] Way(in CityCar a, in CityCar b)
        {
            var paths = streets.paths;
            CityStreets.Path first = paths[a.path], last = paths[b.path];
            if (a.path == b.path && b.distance >= a.distance - 0.25) return new[] { (first, a.distance, Math.Max(a.distance, b.distance)) };
            if (Array.IndexOf(first.next, b.path) >= 0) return new[] { (first, a.distance, first.length), (last, 0, b.distance) };
            foreach (int between in first.next)
                if (Array.IndexOf(paths[between].next, b.path) >= 0) return new[] { (first, a.distance, first.length), (paths[between], 0, paths[between].length), (last, 0, b.distance) };
            return null;
        }

        // ---- each picture

        public void Frame(double now, float seconds, Vector3 eye)
        {
            foreach (var car in cars.Values.Where(car => now - car.seenAt > Forgotten).ToArray()) { Return(car); cars.Remove(car.id); }
            double tick = node() - Behind;
            foreach (var car in cars.Values) Place(car, tick);
            if (now - assigned >= 250) { assigned = now; Assign(eye); }
            foreach (var loan in loans)
            {
                if (!loan.view) continue;
                bool seen = loan.car != null;
                if (loan.view.gameObject.activeSelf != seen) loan.view.gameObject.SetActive(seen);
                if (!seen) continue;
                var car = loan.car;
                (loan.view.Around.Forward, loan.view.Around.Reverse) = (false, car.brakes);
                loan.view.Show(new KartState
                {
                    position = car.pose.Unity, right = car.pose.right, up = car.pose.up, forward = car.pose.forward, visualScale = Vector3.one * CityData.Scale, wheelCompression = Vector4.one * 0.5f,
                    eventScaleSecondary = Vector3.one, velocity = car.pose.forward * (float)car.speed, speedKmh = (float)(car.speed * 3.6), forwardSpeed = (float)car.speed,
                }, car.steer, seconds);
            }
        }

        void Place(Car car, double tick)
        {
            int index = car.shots.Count - 1;
            while (index > 0 && car.shots[index].tick > tick) index--;
            var a = car.shots[index];
            CityStreets.Path path;
            double distance, aside;
            int flags;
            if (index + 1 < car.shots.Count && car.shots[index + 1] is var b && Way(a.of, b.of) is { } way)
            {
                double f = Math.Max(0, Math.Min(1, (tick - a.tick) / Math.Max(1, b.tick - a.tick))), left = way.Sum(part => part.to - part.from) * f;
                var part = way[^1];
                foreach (var one in way) { if (left <= one.to - one.from) { part = one; break; } left -= one.to - one.from; }
                (path, distance) = (part.path, Math.Min(part.to, part.from + left));
                (aside, car.speed, flags) = (a.of.lateral + (b.of.lateral - a.of.lateral) * f, a.of.speed + (b.of.speed - a.of.speed) * f, f < 0.5 ? a.of.flags : b.of.flags);
            }
            else
            {
                var last = index + 1 < car.shots.Count ? car.shots[index + 1] : a;
                path = streets.paths[last.of.path];
                distance = Math.Min(path.length, last.of.distance + last.of.speed * (Math.Max(0, Math.Min(600, tick - last.tick)) / 1000));
                (aside, car.speed, flags) = (last.of.lateral, last.of.speed, last.of.flags);
            }
            car.pose = On(path, distance, aside);
            car.brakes = (flags & Brakes) != 0;
            CityStreets.Spot here = CityStreets.At(path, distance), ahead = CityStreets.At(path, Math.Min(path.length, distance + 3));
            car.steer = -(float)Math.Max(-1, Math.Min(1, Math.Atan2(here.dx * ahead.dz - here.dz * ahead.dx, here.dx * ahead.dx + here.dz * ahead.dz) * 3));
        }

        Pose On(CityStreets.Path path, double distance, double aside)
        {
            var spot = CityStreets.At(path, distance, aside);
            double ground = GroundAt(path, distance) ?? spot.y, back = GroundAt(path, Math.Max(0, distance - 1.2)) ?? ground, front = GroundAt(path, Math.Min(path.length, distance + 1.2)) ?? ground;
            double span = Math.Min(distance, 1.2) + Math.Min(path.length - distance, 1.2), rise = span > 0.1 ? (front - back) / span : 0, far = Math.Sqrt(spot.dx * spot.dx + rise * rise + spot.dz * spot.dz);
            var forward = new Vector3(-(float)(spot.dx / far), (float)(rise / far), (float)(spot.dz / far));
            var turn = Quaternion.LookRotation(forward);
            return new Pose { x = spot.x + CityData.OffsetX, y = ground + Lift, z = spot.z - CityData.OffsetZ, forward = forward, right = turn * Vector3.right, up = turn * Vector3.up };
        }

        /// <summary>How high the road is under a path, looked up once for every two metres.</summary>
        double? GroundAt(CityStreets.Path path, double distance)
        {
            path.ground ??= Enumerable.Repeat(float.NaN, (int)Math.Ceiling(path.length / Step) + 1).ToArray();
            double at = distance / Step;
            int i = Math.Max(0, Math.Min(path.ground.Length - 1, (int)Math.Floor(at))), j = Math.Min(path.ground.Length - 1, i + 1);
            double? low = Sample(path, i), high = Sample(path, j);
            return low == null || high == null ? low ?? high : low + (high - low) * Math.Max(0, Math.Min(1, at - i));
        }

        double? Sample(CityStreets.Path path, int i)
        {
            if (float.IsNaN(path.ground[i]))
            {
                var spot = CityStreets.At(path, Math.Min(path.length, i * Step));
                path.ground[i] = (float)(groundAt(spot.x, spot.z, spot.y) ?? double.PositiveInfinity);
            }
            return float.IsInfinity(path.ground[i]) ? null : path.ground[i];
        }

        // ---- the karts that are lent

        void Assign(Vector3 eye)
        {
            var wanted = cars.Values.Select(car => (car, far: new Vector2(car.pose.Unity.x - eye.x, car.pose.Unity.z - eye.z).magnitude)).Where(one => one.far <= From).OrderBy(one => one.far).Take(MostDrawn).Select(one => one.car).ToHashSet();
            foreach (var car in cars.Values) if (!wanted.Contains(car)) Return(car);
            var working = Enumerable.Range(0, presets.Length).Where(i => !broken.Contains(i)).ToArray();
            if (working.Length == 0) return;
            foreach (var car in wanted)
            {
                if (car.loan != null) continue;
                int preset = working[car.model % working.Length];
                var loan = loans.Find(one => one.car == null && one.preset == preset && one.view) ?? loans.Find(one => one.car == null && one.preset == preset);
                if (loan == null)
                {
                    if (loans.Count >= MostKept)
                    {
                        if (loans.Find(one => one.car == null && one.view) is not { } spare) continue;
                        Drop(spare);
                    }
                    loans.Add(loan = new Loan { preset = preset, index = next++ });
                    Build();
                }
                (loan.car, car.loan) = (car, loan);
            }
        }

        static void Return(Car car) { if (car.loan != null) car.loan.car = null; car.loan = null; }

        /// <summary>One kart after the other.</summary>
        async void Build()
        {
            if (loading) return;
            loading = true;
            while (!closed && loans.Find(one => !one.view) is { } loan)
            {
                var (kart, character, _, paint, dye) = presets[loan.preset];
                try
                {
                    var made = await CityKart.Fetch(new RoomEquipment { itemIds = new Dictionary<int, int> { [1] = character, [2] = paint, [3] = kart, [70] = dye } }, server);
                    if (closed || !loans.Contains(loan)) continue;
                    loan.view = made.Build(instance, loan.index % 8);
                    loan.view.Around.Road = (Vector3 from, Vector3 movement, out Vector3 point, out Vector3 normal) => road(from, movement, out point, out normal);
                    loan.view.gameObject.SetActive(false);
                }
                catch (Exception error)
                {
                    Debug.LogWarning($"the car of {presets[loan.preset].driver}: {error.Message}");
                    broken.Add(loan.preset);
                    Drop(loan);
                }
            }
            loading = false;
        }

        void Drop(Loan loan)
        {
            if (loan.car != null) Return(loan.car);
            loans.Remove(loan);
            if (!loan.view) return;
            loan.view.Effects?.Reset();
            UnityEngine.Object.Destroy(loan.view.gameObject);
        }

        public IEnumerable<KartView> Views => loans.Where(one => one.view && one.car != null).Select(one => one.view);

        /// <summary>The cars that are seen and have just honked.</summary>
        public IEnumerable<(int id, string driver, int honks, Vector3 at)> Honking(double now, double within) =>
            loans.Where(one => one.view && one.car != null && now - one.car.honkAt <= within).Select(one => (one.car.id, presets[one.preset].driver, one.car.honks, one.car.pose.Unity));

        public void Dispose() { closed = true; foreach (var loan in loans.ToArray()) Drop(loan); cars.Clear(); }

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        /// <summary>Where every car is at a time of the node, as the web's own code says it: x, y, z, forward, speed, steering.</summary>
        internal IEnumerable<string> DevPlaces(double tick)
        {
            foreach (var car in cars.Values.OrderBy(car => car.id))
            {
                Place(car, tick - Behind);
                yield return FormattableString.Invariant($"{car.id} {car.pose.x:R} {car.pose.y:R} {car.pose.z:R} {-car.pose.forward.x:R} {car.pose.forward.y:R} {car.pose.forward.z:R} {car.speed:R} {-car.steer:R} {(car.brakes ? 1 : 0)}");
            }
        }
        internal int Seen => loans.Count(one => one.view && one.car != null);
        internal int Known => cars.Count;
#endif
    }
}
