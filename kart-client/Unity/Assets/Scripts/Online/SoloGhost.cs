using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.Rendering;

namespace KartClient
{
    /// <summary>
    /// A recorded kart that drives along (timeattack/ghost-runtime.ts, ghost-visual-update.ts of the web client): 我的幻影, which is
    /// the best run on a track, or whom a task has one race against.
    /// </summary>
    public sealed class SoloGhost
    {
        static readonly Ksv.Recorder recorder = new();
        static bool? wanted;

        KartView view;
        internal KartView View => view;
        Ksv.Stamp[] stamps;
        /// <summary>Of a driver whom the race itself moves (极速方程): how he stands, in place of the stamps.</summary>
        Func<KartState> live;
        KartPhysics route;
        int place, passed, offset;
        bool seen;

        /// <summary>Its race is over: it is seen no more, neither on the road nor in the list.</summary>
        public bool Out;
        public string Name { get; private set; }
        /// <summary>The colour of its driver's clothes for the list and the small map, -1 for none.</summary>
        public int Color { get; private set; }
        /// <summary>Its place on the start line.</summary>
        public int Slot { get; private set; }
        /// <summary>The number of its kart.</summary>
        public int Kart { get; private set; }
        public KartState Now { get; private set; }
        /// <summary>How far it is along the route.</summary>
        public float Distance => Now.lapDistance;
        /// <summary>How long its recording is, from the countdown on.</summary>
        public int LastMs => stamps[^1].Ms;

        // ---- what is kept

        static string Folder => Path.Combine(Application.persistentDataPath, "ghosts", Server.Place);
        static string Place(string key) => Path.Combine(Folder, Records.Owner, key + ".ksv");
        static string WantedKey => Server.Place + ".ghost";

        /// <summary>The switch of the ready page.</summary>
        public static bool Wanted
        {
            get => wanted ??= PlayerPrefs.GetInt(WantedKey, 1) == 1;
            set => PlayerPrefs.SetInt(WantedKey, (wanted = value) == true ? 1 : 0);
        }

        public static bool Kept(string key) => File.Exists(Place(key));

        /// <summary>The recording of the best run in this way (SoloMode.Key), or null.</summary>
        public static Ksv Recording(string key)
        {
            try { return Kept(key) ? Ksv.Read(File.ReadAllBytes(Place(key))) : null; }
            catch (Exception error) when (error is IOException or InvalidDataException)
            {
                Debug.LogWarning($"ghost of {key}: {error.Message}");
                return null;
            }
        }

        internal static void Forget()
        {
            PlayerPrefs.DeleteKey(WantedKey);
            if (Directory.Exists(Folder)) Directory.Delete(Folder, true);
        }

        // ---- the run that is driven

        public static void Begin(in KartState start) => recorder.Begin(start);
        public static void Note(in KartState state) => recorder.Note(state);

        /// <summary>What was driven, as a file.</summary>
        public static Ksv Driven(string track, int speed, int ms, Outfit outfit, string name, int slot) => new()
        {
            track = track, speed = speed, bestMs = ms, recorder = name,
            players = { new Ksv.Player { name = name, kart = outfit.kart, character = outfit.character, paint = outfit.paint, dye = outfit.dye, startSlot = slot,
                worn = outfit.worn?.Where(one => one.Key == KartPlate.Slot || RiderWear.OnGhosts.Contains(one.Key)).ToDictionary(one => one.Key, one => one.Value) ?? new() } },
            records = { recorder.Stamps() },
        };

        public static void Keep(string key, Ksv run)
        {
            try
            {
                Directory.CreateDirectory(Path.Combine(Folder, Records.Owner));
                File.WriteAllBytes(Place(key), run.Write());
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException) { Debug.LogWarning($"ghost of {key}: {error.Message}"); }
        }

        /// <summary>What is kept for this player, newest first.</summary>
        public static FileInfo[] All()
        {
            var folder = new DirectoryInfo(Path.Combine(Folder, Records.Owner));
            return folder.Exists ? folder.GetFiles("*.ksv").OrderByDescending(file => file.LastWriteTimeUtc).ToArray() : Array.Empty<FileInfo>();
        }

        public static void Delete(string key) { if (Kept(key)) File.Delete(Place(key)); }

        // ---- the ghost in the race

        /// <summary>The ghosts of the own best run, if they are wanted: more than one only from a file that was read in.</summary>
        public static async Awaitable<SoloGhost[]> Load(string key, string server) =>
            Wanted && Recording(key) is { } run ? await Of(run, server) : Array.Empty<SoloGhost>();

        /// <summary>A kart for each driver of the recording. `offsetMs`: they run so far ahead of the clock, or behind it (negative).</summary>
        public static async Awaitable<SoloGhost[]> Of(Ksv run, string server, int offsetMs = 0, bool solid = false, int most = 8)
        {
            var ghosts = new List<SoloGhost>();
            for (int i = 0; i < Math.Min(run.players.Count, run.records.Count) && ghosts.Count < most; i++)
                if (run.records[i].Length > 0) ghosts.Add(await Of(run.players[i], run.records[i], server, offsetMs, solid));
            return ghosts.ToArray();
        }

        internal static Awaitable<SoloGhost> Of(Ksv.Player player, Func<KartState> live, string server) => Of(player, null, server, 0, true, live);

        static async Awaitable<SoloGhost> Of(Ksv.Player player, Ksv.Stamp[] stamps, string server, int offset, bool solid, Func<KartState> live = null)
        {
            var view = await Build(player, server, solid);
            var ghost = new SoloGhost { view = view, Name = string.IsNullOrWhiteSpace(player.name) ? "Ghost" : player.name.Trim(), Color = RaceHud.ColorOf(player.dye, player.character),
                Slot = player.startSlot, Kart = player.kart, stamps = stamps, offset = offset, live = live };
            view.name = "Ghost";
            if (view.Effects != null) view.Effects.Ghost = true;
            view.Racing = true;
            if (!solid) SeeThrough(view);
            view.Depart();
            if (live == null) ghost.Show(0, 0);
            return ghost;
        }

        /// <summary>Somebody's kart with its driver, dressed.</summary>
        internal static async Awaitable<KartView> Build(Ksv.Player player, string server, bool solid)
        {
            var entry = Content.Kart(player.kart) ?? Content.Kart(0);
            var chassis = await Content.Get("karts", entry, server);
            int linked = chassis.Document.linked;
            // Some karts of 极速方程 have their driver in their own model.
            var rider = player.character < 0 ? null : linked > 0 ? Content.Linked(linked) : Content.Rider(player.character, entry.pose, player.uniform) ?? Content.Rider(player.character, entry.pose) ?? Content.Rider(2, entry.pose);
            var driver = rider == null || chassis.Document.mount < 0 ? null : await Content.Get("riders", rider, server);
            await KartDriving.Load(int.Parse(entry.id), server, null, false);
            var worn = await RiderWear.Fetch(new Dictionary<int, int>(player.worn) { [2] = player.paint }, server);
            var view = KartView.Create(new GamePack(chassis, Content.Paint(player.paint)) { Through = !solid, Plate = player.worn.GetValueOrDefault(KartPlate.Slot) }, driver == null ? null
                : new GamePack(driver, linked > 0 ? Content.Paint(player.paint) : Content.Dye(player.dye, player.character)) { Through = !solid });
            worn.through = !solid;
            view.Dress(worn);
            return view;
        }

        /// <summary>As the web client's: lit by the pale row of the light ramp, whose alpha lets the road through; and no shadow.</summary>
        internal static void SeeThrough(KartView view)
        {
            const float PaleRow = 0.6796875f, Greater = 5;
            foreach (var part in view.GetComponentsInChildren<Renderer>(true))
            {
                if (part.name == "Shadow") { part.enabled = false; continue; }
                foreach (var material in part.sharedMaterials.Where(one => one && one.HasProperty("_NormalUv")))
                {
                    material.SetVector("_NormalUv", new Vector4(material.GetVector("_NormalUv").x, PaleRow));
                    material.SetVector("_AlphaTest", new Vector4(1, Greater, 0));
                    material.SetFloat("_SrcBlend", (float)BlendMode.SrcAlpha);
                    material.SetFloat("_DstBlend", (float)BlendMode.OneMinusSrcAlpha);
                    material.SetShaderPassEnabled("SRPDefaultUnlit", false);
                    material.renderQueue = (int)RenderQueue.Transparent;
                }
            }
            view.SeeThrough();
        }

        /// <summary>Its way along the route is measured from here on, by the race it is in; `which` tells the ghosts of a race apart.</summary>
        internal void Join(KartPhysics race, int which)
        {
            (route, place, passed, seen) = (race, which, int.MaxValue, false);
            view.Depart();
            Show(-Ksv.GoMs, 0);
        }

        /// <summary>Where it was so long after GO; before that it waits where it starts, at its end it stays.</summary>
        public void Show(double raceMs, float deltaTime)
        {
            if (live != null && route == null) return;  // whoever drives it is not in the race yet
            double ms = Math.Max(0, raceMs + Ksv.GoMs + offset);
            int next = 0;
            var state = live?.Invoke() ?? At(stamps, ms, out next);
            if (seen && deltaTime > 0)
            {
                // Its speed and which way it steers are read from how it moves.
                var way = state.position - Now.position;
                (state.velocity, state.speedKmh, state.forwardSpeed) = (way / deltaTime, way.magnitude / deltaTime * 3.6f, Vector3.Dot(way, state.forward) / deltaTime);
                state.steering = -Mathf.DeltaAngle(Mathf.Atan2(Now.forward.x, Now.forward.z) * Mathf.Rad2Deg, Mathf.Atan2(state.forward.x, state.forward.z) * Mathf.Rad2Deg);
            }
            float steer = Math.Sign(state.steering);
            state.steering = 0;
            if (route != null && live == null)
            {
                if (next < passed) route.Follow(place, stamps[passed = Math.Min(1, stamps.Length - 1)].Point, true);
                for (; passed < next; passed++) route.Follow(place, stamps[passed].Point);
                state.lapDistance = route.Follow(place, state.position);
            }
            (Now, seen) = (state, true);
            view.gameObject.SetActive(!Out);
            view.Show(state, steer, deltaTime);
        }

        /// <summary>The place between the two stamps around this time (FD of generated/timeattack.js); `next`: the first one after it.</summary>
        internal static KartState At(Ksv.Stamp[] stamps, double ms, out int next)
        {
            int low = 0, high = stamps.Length;
            while (low < high) { int middle = (low + high) / 2; if (stamps[middle].Ms <= ms) low = middle + 1; else high = middle; }
            next = low;
            var from = stamps[Math.Max(low - 1, 0)];
            var to = stamps[Math.Min(low, stamps.Length - 1)];
            const float Jump = 100;
            float part = to.time > from.time ? (float)((ms - from.Ms) / (to.Ms - from.Ms)) : 0;
            // Over such a way it was not driven but put there.
            if (Vector3.Distance(from.Point, to.Point) >= Jump) (from, part) = (to, 0);
            // Rounded once, as in the web client: how far a rival has come is measured from here.
            float Between(float a, float b) => (float)((double)(float)(b - a) * part + a);
            Vector3 left = from.Point, right = to.Point;
            var state = Stand(new Vector3(Between(left.x, right.x), Between(left.y, right.y), Between(left.z, right.z)), Quaternion.Slerp(from.Turn, to.Turn, part), from.status);
            state.raceMs = (int)ms - Ksv.GoMs;
            return state;
        }

        /// <summary>A kart that no physics moves, with what a stamp's status tells.</summary>
        internal static KartState Stand(Vector3 position, Quaternion turn, int status)
        {
            int booster = Ksv.Booster(status);
            return new KartState
            {
                position = position, forward = turn * Vector3.forward, up = turn * Vector3.up, right = turn * Vector3.right,
                visualScale = Vector3.one, eventScaleSecondary = Vector3.one, wheelCompression = Vector4.one * 0.5f, grounded = 1,
                physicsState = booster, dualBoosterState = Ksv.Dual(status), dualBoosterMode = booster == 10 ? 3 : 0,
                drifting = Ksv.Drifts(status) ? 1 : 0, exceedActive = Ksv.Exceeds(status) ? 1 : 0,
            };
        }

        public void Dispose() { if (view) UnityEngine.Object.Destroy(view.gameObject); }
    }
}
