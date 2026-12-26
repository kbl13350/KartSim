using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>The roads of 卡丁城 in cells of two metres with one or two levels (city-nav.ts), for the way to a place.</summary>
    sealed class CityNav
    {
        const float Connector = 4;
        static readonly float[] edgeCost = { 1.9f, 1.4f, 1.15f, 1.05f, 1 };
        static readonly (int x, int z)[] directions = { (1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1) };

        public readonly float cell, x0, z0;
        public readonly int width, height, count;
        public readonly int[] nodeCell;
        public readonly byte[] road;
        readonly int[] first;
        readonly ushort[] edges;
        readonly float[] factor, heights;
        readonly uint[] doubled;

        public CityNav(byte[] bytes)
        {
            using var read = new BinaryReader(new MemoryStream(bytes));
            if (read.ReadUInt32() != 0x564e434b || read.ReadUInt16() != 1) throw new InvalidDataException("导航数据格式不对。");
            read.ReadUInt16();
            (cell, x0, z0, width, height, count) = (read.ReadSingle(), read.ReadSingle(), read.ReadSingle(), read.ReadUInt16(), read.ReadUInt16(), (int)read.ReadUInt32());
            int runs = (int)read.ReadUInt32(), multi = (int)read.ReadUInt32();
            read.ReadSingle();
            var run = new int[runs * 3];
            for (int i = 0; i < run.Length; i++) run[i] = read.ReadUInt16();
            doubled = new uint[multi];
            for (int i = 0; i < multi; i++) doubled[i] = read.ReadUInt32();
            heights = new float[multi * 2];
            for (int i = 0; i < heights.Length; i++) heights[i] = (float)(read.ReadInt16() / 10.0);
            edges = new ushort[count];
            for (int i = 0; i < count; i++) edges[i] = read.ReadUInt16();
            road = read.ReadBytes(count);
            nodeCell = new int[count];
            first = new int[width * height];
            Array.Fill(first, -1);
            int id = 0, next = 0;
            for (int r = 0; r < runs; r++)
                for (int c = 0; c < run[r * 3 + 2]; c++)
                {
                    int at = run[r * 3] * width + run[r * 3 + 1] + c;
                    first[at] = id;
                    nodeCell[id++] = at;
                    if (next < multi && doubled[next] == at) { nodeCell[id++] = at; next++; }
                }
            factor = Costs();
        }

        public int Neighbour(int node, int direction)
        {
            int bits = edges[node];
            if ((bits & 1 << direction) == 0) return -1;
            var (dx, dz) = directions[direction];
            return first[nodeCell[node] + dz * width + dx] + (bits >> direction + 8 & 1);
        }

        public (double x, double z) Point(int node) { int at = nodeCell[node]; return ((double)x0 + (at % width + 0.5) * cell, (double)z0 + (at / width + 0.5) * cell); }

        int InCell(int at, double? y)
        {
            int one = first[at];
            if (one < 0 || one + 1 >= count || nodeCell[one + 1] != at || y is not { } high) return one;
            int found = Array.BinarySearch(doubled, (uint)at);
            return found >= 0 && Math.Abs(high - heights[found * 2 + 1]) < Math.Abs(high - heights[found * 2]) ? one + 1 : one;
        }

        /// <summary>The node next to a place, on the level nearest to `y`; -1 when there is none within `radius` metres.</summary>
        public int Nearest(double x, double z, double radius = 60, double? y = null, Func<int, bool> accept = null)
        {
            int cx = (int)Math.Floor((x - x0) / cell), cz = (int)Math.Floor((z - z0) / cell), rings = (int)Math.Ceiling(radius / cell), best = -1;
            double least = double.PositiveInfinity;
            for (int r = 0; r <= rings; r++)
            {
                if (best >= 0 && (r - 1) * cell > least) break;
                for (int dz = -r; dz <= r; dz++)
                {
                    int z1 = cz + dz;
                    if (z1 < 0 || z1 >= height) continue;
                    int step = Math.Abs(dz) == r ? 1 : 2 * r;
                    for (int dx = -r; dx <= r; dx += Math.Max(step, 1))
                    {
                        int x1 = cx + dx;
                        if (x1 < 0 || x1 >= width) continue;
                        int at = z1 * width + x1, node = InCell(at, y);
                        if (node < 0) continue;
                        if (accept != null && !accept(node))
                        {
                            int other = node == first[at] ? node + 1 : first[at];
                            if (other >= count || nodeCell[other] != at || !accept(other)) continue;
                            node = other;
                        }
                        var (px, pz) = Point(node);
                        double apart = CityData.Apart(px, pz, x, z);
                        if (apart < least && apart <= radius) (best, least) = (node, apart);
                    }
                }
            }
            return best;
        }

        /// <summary>The middle of a road is better than its rim, and what only joins roads is worst.</summary>
        float[] Costs()
        {
            var cost = new float[count];
            var depth = new byte[count];
            Array.Fill(depth, (byte)255);
            var rim = new List<int>();
            for (int n = 0; n < count; n++)
            {
                if (road[n] == 0) { cost[n] = Connector; continue; }
                for (int d = 0; d < 8; d++)
                    if (Neighbour(n, d) is var m && (m < 0 || road[m] == 0)) { depth[n] = 0; rim.Add(n); break; }
            }
            for (int ring = 1; ring < edgeCost.Length && rim.Count > 0; ring++)
            {
                var next = new List<int>();
                foreach (int n in rim)
                    for (int d = 0; d < 4; d++)
                        if (Neighbour(n, d) is var m && m >= 0 && road[m] != 0 && depth[m] == 255) { depth[m] = (byte)ring; next.Add(m); }
                rim = next;
            }
            for (int n = 0; n < count; n++) if (road[n] != 0) cost[n] = edgeCost[Math.Min(depth[n], edgeCost.Length - 1)];
            return cost;
        }

        /// <summary>How far every node is from one of them, found a little at a time; from then on every way there is known.</summary>
        public sealed class Field
        {
            readonly CityNav nav;
            readonly int goal;
            readonly float[] distance;
            readonly int[] next;
            readonly bool[] closed;
            double[] keys = new double[1024];
            int[] nodes = new int[1024];
            int size;
            public bool Done { get; private set; }

            public Field(CityNav nav, int goal)
            {
                (this.nav, this.goal, distance, next, closed) = (nav, goal, new float[nav.count], new int[nav.count], new bool[nav.count]);
                Array.Fill(distance, float.PositiveInfinity);
                Array.Fill(next, -1);
                distance[goal] = 0;
                Push(0, goal);
            }

            public bool Closed(int node) => closed[node];

            void Push(double key, int node)
            {
                if (size == keys.Length) { Array.Resize(ref keys, size * 2); Array.Resize(ref nodes, size * 2); }
                int i = size++;
                while (i > 0)
                {
                    int parent = i - 1 >> 1;
                    if (keys[parent] <= key) break;
                    (keys[i], nodes[i]) = (keys[parent], nodes[parent]);
                    i = parent;
                }
                (keys[i], nodes[i]) = (key, node);
            }

            (double key, int node) Pop()
            {
                var least = (keys[0], nodes[0]);
                double lastKey = keys[--size];
                int last = nodes[size], i = 0;
                while (i * 2 + 1 is var child && child < size)
                {
                    if (child + 1 < size && keys[child + 1] < keys[child]) child++;
                    if (keys[child] >= lastKey) break;
                    (keys[i], nodes[i]) = (keys[child], nodes[child]);
                    i = child;
                }
                (keys[i], nodes[i]) = (lastKey, last);
                return least;
            }

            public void Grow(double budgetMs)
            {
                if (Done) return;
                double until = Time.realtimeSinceStartupAsDouble * 1000 + budgetMs;
                for (int steps = 1; size > 0; steps++)
                {
                    var (key, n) = Pop();
                    if (closed[n]) continue;
                    closed[n] = true;
                    for (int d = 0; d < 8; d++)
                    {
                        int m = nav.Neighbour(n, d);
                        if (m < 0 || closed[m]) continue;
                        double value = key + (d < 4 ? 1 : 1.4142135623730951) * nav.cell * nav.factor[n];
                        if (value < distance[m]) { distance[m] = (float)value; next[m] = n; Push(value, m); }
                    }
                    if ((steps & 1023) == 0 && Time.realtimeSinceStartupAsDouble * 1000 >= until) return;
                }
                Done = true;
            }

            public List<(double x, double z)> Chain(int from)
            {
                if (!closed[from]) return null;
                var points = new List<(double x, double z)>();
                for (int n = from; n >= 0 && points.Count <= nav.count; n = next[n])
                {
                    points.Add(nav.Point(n));
                    if (n == goal) return points;
                }
                return null;
            }
        }

        /// <summary>The points that a line needs to stay within `tolerance` metres.</summary>
        public static List<(double x, double z)> Simplify(List<(double x, double z)> points, double tolerance)
        {
            if (points.Count < 3) return points;
            var keep = new bool[points.Count];
            keep[0] = keep[^1] = true;
            var open = new Stack<(int, int)>();
            open.Push((0, points.Count - 1));
            while (open.Count > 0)
            {
                var (a, b) = open.Pop();
                var (p, q) = (points[a], points[b]);
                double dx = q.x - p.x, dz = q.z - p.z, length = Math.Sqrt(dx * dx + dz * dz), most = tolerance;
                int worst = -1;
                for (int i = a + 1; i < b; i++)
                {
                    var r = points[i];
                    double apart = length < 1e-9 ? CityData.Apart(r.x, r.z, p.x, p.z) : Math.Abs(dx * (p.z - r.z) - dz * (p.x - r.x)) / length;
                    if (apart > most) (worst, most) = (i, apart);
                }
                if (worst >= 0) { keep[worst] = true; open.Push((a, worst)); open.Push((worst, b)); }
            }
            return points.Where((_, i) => keep[i]).ToList();
        }

        /// <summary>Each bend is cut `radius` metres off its corner and bridged by a curve.</summary>
        public static List<(double x, double z)> Rounded(List<(double x, double z)> points, double radius)
        {
            const int Steps = 4;
            if (points.Count < 3) return points;
            var made = new List<(double x, double z)> { points[0] };
            for (int i = 1; i < points.Count - 1; i++)
            {
                var (a, b, c) = (points[i - 1], points[i], points[i + 1]);
                double before = CityData.Apart(a.x, a.z, b.x, b.z), after = CityData.Apart(b.x, b.z, c.x, c.z), cut = Math.Min(radius, Math.Min(before / 3, after / 3));
                if (cut < 0.2) { made.Add(b); continue; }
                double px = b.x + (a.x - b.x) / before * cut, pz = b.z + (a.z - b.z) / before * cut, qx = b.x + (c.x - b.x) / after * cut, qz = b.z + (c.z - b.z) / after * cut;
                for (int s = 0; s <= Steps; s++)
                {
                    double t = (double)s / Steps, u = 1 - t;
                    made.Add((u * u * px + 2 * u * t * b.x + t * t * qx, u * u * pz + 2 * u * t * b.z + t * t * qz));
                }
            }
            made.Add(points[^1]);
            return made;
        }

        public static double Length(List<(double x, double z)> points)
        {
            double length = 0;
            for (int i = 1; i < points.Count; i++) length += CityData.Apart(points[i].x, points[i].z, points[i - 1].x, points[i - 1].z);
            return length;
        }
    }

    /// <summary>The way to a place chosen on the map (city-navigator.ts), found anew several times a second.</summary>
    sealed class CityNavigator
    {
        public enum Way { None, Routing, Active, OffRoad }
        const double Arrived = 18, GoalNear = 150, StartNear = 80, Again = 200, Budget = 3;

        static CityNav nav;
        static bool loading;
        readonly Func<CityPose?> pose;
        readonly Action<string> notice;
        CityNav.Field field;
        double routedAt = double.NegativeInfinity;

        public (double x, double z, string label)? Goal { get; private set; }
        public List<(double x, double z)> Route { get; private set; } = new();
        public double Left { get; private set; }
        public Way Now { get; private set; }
        /// <summary>Counts whatever changes of the way.</summary>
        public int Turn { get; private set; }
        public CityNav Nav => nav;

        public CityNavigator(Func<CityPose?> pose, Action<string> notice) { (this.pose, this.notice) = (pose, notice); Ready(); }

        static async void Ready()
        {
            if (nav != null || loading) return;
            loading = true;
            await Awaitable.BackgroundThreadAsync();
            CityNav read = null;
            try { read = new CityNav(CityData.Nav); }
            catch (Exception error) { Debug.LogWarning($"卡丁城导航数据未能载入：{error.Message}"); }
            await Awaitable.MainThreadAsync();
            (nav, loading) = (read, false);
        }

        /// <summary>Leads to the road next to a place, or says why not.</summary>
        public void Lead(double x, double z, string label = null)
        {
            if (nav == null) { Ready(); notice("导航数据未能载入，请稍后再试。"); return; }
            int node = nav.Nearest(x, z, GoalNear);
            if (node < 0) { notice("这里附近没有能开车到的路。"); return; }
            var at = nav.Point(node);
            Goal = (at.x, at.z, label ?? CityData.DistrictAt(at.x, at.z) ?? "目的地");
            field = new CityNav.Field(nav, node);
            Set(new(), Way.Routing);
            routedAt = double.NegativeInfinity;
        }

        public void Clear()
        {
            if (Goal == null) return;
            (Goal, field) = (null, null);
            Set(new(), Way.None);
        }

        void Set(List<(double x, double z)> route, Way now) { (Route, Left, Now) = (route, CityNav.Length(route), now); Turn++; }

        public void Frame(double now)
        {
            if (field == null || Goal is not { } goal) return;
            field.Grow(Budget);
            if (now - routedAt < Again) return;
            routedAt = now;
            if (pose() is not { } at) return;
            if (CityData.Apart(at.x, at.z, goal.x, goal.z) <= Arrived)
            {
                notice($"已到达目的地：{goal.label}。");
                Clear();
                return;
            }
            int start = nav.Nearest(at.x, at.z, StartNear, at.y);
            if (start >= 0 && !field.Closed(start))
            {
                // Not found yet; or, when all is found, a piece of road that nothing joins.
                if (!field.Done) { if (Now != Way.Routing) { Now = Way.Routing; Turn++; } return; }
                start = nav.Nearest(at.x, at.z, StartNear, at.y, field.Closed);
            }
            var chain = start >= 0 ? field.Chain(start) : null;
            if (chain == null) { if (Route.Count > 0 || Now != Way.OffRoad) Set(new(), Way.OffRoad); return; }
            var route = CityNav.Simplify(chain, 3);
            route.Insert(0, (at.x, at.z));
            Set(CityNav.Rounded(route, 6), Way.Active);
        }

        public string Text => Goal is not { } goal ? "点击地图选择目的地" : Now switch
        {
            Way.Routing => $"{goal.label} · 正在规划路线…",
            Way.OffRoad => $"{goal.label} · 离道路太远，先开回路上",
            _ => $"{goal.label} · {Far(Left)}",
        };

        /// <summary>850 m, 1.2 km.</summary>
        public static string Far(double metres) => metres < 1000 ? $"{Math.Max(0, Math.Floor(metres / 10 + 0.5) * 10)} m" : FormattableString.Invariant($"{metres / 1000:0.0} km");
    }
}
