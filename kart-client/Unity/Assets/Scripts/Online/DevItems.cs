#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using UnityEngine;
using Debug = UnityEngine.Debug;

namespace KartClient
{
    /// <summary>
    /// Development builds only: looks at the items without a race, then quits.
    /// -dev-items all|(part of a scene's name) -dev-steps steps.json -dev-out folder: the scenes of the web client's item preview
    /// (tools/item_preview.py), with pictures at the same times and seen.json, what stood where and what was heard.
    /// -dev-items race -dev-track id -dev-out folder: eight karts that use every item on a track, and how long a frame takes.
    /// -dev-items boxes -dev-steps boxes.json -dev-out folder: the boxes and traps of tracks from the web client's cameras.
    /// All take the packs from -dev-address.
    /// </summary>
    static class DevItems
    {
#pragma warning disable 0649
        [Serializable] class Step { public int at, useId, item, count, shot, hold; public string call, user, victim, by, variant, kind, target; public string[] targets; public float[] point, facing; public bool blocked, visibleToMe, tail, extra; public float startMs, etaMs, durationMs; }
        [Serializable] class Scene { public string name; public float[] camera; public Step[] steps; }
        [Serializable] class Script { public int[] shots; public Scene[] scenes; }
        [Serializable] class Seen { public string model; public float ms; public float[] mount; }
        [Serializable] class Heard { public int at; public string path; public float volume, pan; }
        [Serializable] class Kart { public string id; public float opacity; public bool balloon; public float[] motion; }
        [Serializable] class Shot { public int at; public List<Seen> seen = new(); public List<Kart> karts = new(); }
        [Serializable] class Report { public string name; public List<Shot> shots = new(); public List<Heard> sounds = new(); }
        [Serializable] class Reports { public List<Report> scenes = new(); }
#pragma warning restore 0649

        sealed class Race : IRaceView
        {
            public readonly List<Racer> racers = new();
            public IRaceLink Link => null;
            RaceSnapshot IRaceView.Race => null;
            public bool Team => false;
            public bool Items => true;
            public Racer Own => racers[0];
            public IReadOnlyList<Racer> Racers => racers;
            public Racer Of(string playerId) => racers.Find(racer => racer.member.playerId == playerId);
            public double RaceMs { get; set; }
            public float TeamGauge => 0;
            public Camera Camera { get; set; }
        }

#pragma warning disable 0649
        [Serializable] class BoxShot { public string name; public int at; public float[] position, forward, up; }
        [Serializable] class BoxTrack { public string id; public int taken; public BoxShot[] shots; }
        [Serializable] class BoxScript { public BoxTrack[] tracks; }
#pragma warning restore 0649

        const int StepMs = 16;
        // Fields, so that unloading what is unused between the tracks spares them.
        static RenderTexture target;
        static Texture2D picture;

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static async void Run()
        {
            var arguments = Environment.GetCommandLineArgs();
            string Value(string name) { int at = Array.IndexOf(arguments, name); return at >= 0 && at + 1 < arguments.Length ? arguments[at + 1] : null; }
            if (Value("-dev-items") is not { } wanted) return;
            UnityEngine.Object.FindAnyObjectByType<RaceGame>().gameObject.SetActive(false);
            Application.runInBackground = true;
            QualitySettings.vSyncCount = 0;
            Application.targetFrameRate = -1;
            var camera = Camera.main ? Camera.main : UnityEngine.Object.FindAnyObjectByType<Camera>(FindObjectsInactive.Include);
            camera.transform.SetParent(null);
            camera.gameObject.SetActive(true);
            try
            {
                await Content.Open();
                if (wanted == "race") await Drive(Value("-dev-track"), Value("-dev-address"), Value("-dev-out"), camera);
                else if (wanted == "boxes") await Photograph(JsonUtility.FromJson<BoxScript>(File.ReadAllText(Value("-dev-steps"))), Value("-dev-address"), Value("-dev-out"), camera);
                else await Play(wanted, JsonUtility.FromJson<Script>(File.ReadAllText(Value("-dev-steps"))), Value("-dev-address"), Value("-dev-out"), camera);
            }
            catch (Exception error) { Debug.LogException(error); }
            Application.Quit();
        }

        static Material Plain(string shader, Color color)
        {
            var material = new Material(GamePack.LoadShader(shader));
            if (shader == "KartToon")
            {
                var picture = new Texture2D(1, 1);
                picture.SetPixel(0, 0, color);
                picture.Apply();
                material.SetTexture("_BaseMap", picture);
            }
            else material.SetVector("_Stage", new Vector4(0, 0, 1, 1));  // the colours of the vertices
            return material;
        }

        static GameObject Body(string name, Mesh mesh, Material material, Transform parent = null)
        {
            var body = new GameObject(name, typeof(MeshFilter), typeof(MeshRenderer));
            body.transform.SetParent(parent, false);
            body.GetComponent<MeshFilter>().sharedMesh = mesh;
            body.GetComponent<MeshRenderer>().sharedMaterial = material;
            return body;
        }

        static Mesh Grid()
        {
            var (points, colors) = (new List<Vector3>(), new List<Color>());
            Color32 middle = new(0x2a, 0x3a, 0x4a, 255), other = new(0x44, 0x55, 0x66, 255);
            for (int i = 0; i <= 80; i++)
            {
                float at = -200 + i * 5;
                points.AddRange(new[] { new Vector3(-200, 0, at), new Vector3(200, 0, at), new Vector3(at, 0, -200), new Vector3(at, 0, 200) });
                for (int k = 0; k < 4; k++) colors.Add(i == 40 ? middle : other);
            }
            var mesh = new Mesh();
            mesh.SetVertices(points);
            mesh.SetColors(colors);
            mesh.SetIndices(Enumerable.Range(0, points.Count).ToArray(), MeshTopology.Lines, 0);
            return mesh;
        }

        static Mesh Cone()
        {
            var points = new List<Vector3> { new(0, 0, 0.45f) };
            for (int i = 0; i < 12; i++) points.Add(new Vector3(Mathf.Sin(i * Mathf.PI / 6) * 0.4f, Mathf.Cos(i * Mathf.PI / 6) * 0.4f, -0.45f));
            var mesh = new Mesh { vertices = points.ToArray(), triangles = Enumerable.Range(0, 12).SelectMany(i => new[] { 0, (i + 1) % 12 + 1, i + 1 }).ToArray() };
            mesh.RecalculateNormals();
            return mesh;
        }

        /// <summary>The preview's dummy: a box with a cone on its nose.</summary>
        static Racer Dummy(string id, Vector3 place, Color32 color, bool own)
        {
            var view = new GameObject(id).transform;
            var box = GameObject.CreatePrimitive(PrimitiveType.Cube);
            box.transform.SetParent(view, false);
            box.transform.localPosition = Vector3.up * 0.4f;
            box.transform.localScale = new Vector3(1.6f, 0.8f, 2.4f);
            box.GetComponent<MeshRenderer>().sharedMaterial = Plain("KartToon", color);
            var nose = Body("Nose", Cone(), Plain("KartToon", Color.white), view);
            nose.transform.localPosition = new Vector3(0, 0.6f, 1.5f);
            view.position = place;
            return new Racer { member = new RoomMember { playerId = id }, own = own, shown = true, position = place, view = view };
        }

        static async Awaitable Play(string wanted, Script script, string address, string folder, Camera camera)
        {
            Directory.CreateDirectory(folder);
            Shader.SetGlobalVector("_KartFog", Vector4.zero);
            camera.clearFlags = CameraClearFlags.SolidColor;
            camera.backgroundColor = new Color32(0x6f, 0x8f, 0xb0, 255);
            (camera.fieldOfView, camera.nearClipPlane, camera.farClipPlane) = (60, 0.5f, 2000);
            Body("Grid", Grid(), Plain("KartScenery", Color.white));
            var race = new Race { Camera = camera };
            race.racers.Add(Dummy("A", Vector3.zero, new Color32(0x30, 0x70, 0xff, 255), true));
            race.racers.Add(Dummy("B", new Vector3(0, 0, 24), new Color32(0x30, 0xc0, 0x60, 255), false));
            race.racers.Add(Dummy("C", new Vector3(7, 0, 42), new Color32(0xe0, 0x40, 0x40, 255), false));
            var watch = Stopwatch.StartNew();
            await ItemFiles.Load("", address);
            Debug.Log($"Dev items: loaded in {watch.ElapsedMilliseconds} ms");
            watch.Restart();
            var scene = (ItemScene)Parts.NewItemScene(race, null);
            ItemModel.Blind = true;
            for (int i = 0; i < 2000; i++) scene.Show(race, -1);
            Debug.Log($"Dev items: made in {watch.ElapsedMilliseconds} ms");
            var reports = new Reports();
            foreach (var one in script.scenes.Where(one => wanted == "all" || one.name.Contains(wanted)))
            {
                scene.Reset();
                var from = one.camera is { Length: 6 } own ? own : new float[] { 9, 7, -9, -2, 1, 20 };
                camera.transform.position = new Vector3(-from[0], from[1], from[2]);
                camera.transform.LookAt(new Vector3(-from[3], from[4], from[5]));
                var report = new Report { name = one.name };
                reports.scenes.Add(report);
                Shot shot = null;
                int at = 0;
                scene.DevSeen = (model, ms, mount) => shot?.seen.Add(new Seen { model = model, ms = (float)ms, mount = Numbers(mount) });
                scene.DevHeard = (path, volume, pan) => report.sounds.Add(new Heard { at = at, path = path, volume = volume, pan = pan });
                int end = script.shots.Last(ms => File.Exists(Path.Combine(Path.GetDirectoryName(Argument("-dev-steps")), Picture(one, ms))));
                for (int next = 0; at <= end; at += StepMs)
                {
                    foreach (var racer in race.racers) racer.view.SetPositionAndRotation(racer.position, racer.rotation);
                    race.RaceMs = at;
                    for (; next < one.steps.Length && one.steps[next].at <= at; next++) Tell(scene, one.steps[next]);
                    shot = Array.IndexOf(script.shots, at) >= 0 ? new Shot { at = at } : null;
                    ItemModel.Blind = shot == null;
                    scene.Show(race, at);
                    if (shot == null) continue;
                    foreach (var racer in race.racers) racer.view.SetPositionAndRotation(racer.position, racer.rotation);  // hits do not move the preview's karts
                    foreach (var racer in race.racers)
                        shot.karts.Add(new Kart { id = racer.member.playerId, opacity = scene.Opacity(racer.member.playerId), balloon = scene.BalloonVisible(racer.member.playerId), motion = scene.MotionOf(racer.member.playerId, at) is { } motion ? Numbers(Matrix4x4.TRS(motion.position, motion.rotation, Vector3.one)) : Array.Empty<float>() });
                    report.shots.Add(shot);
                    await Awaitable.EndOfFrameAsync();
                    var picture = ScreenCapture.CaptureScreenshotAsTexture();
                    File.WriteAllBytes(Path.Combine(folder, Picture(one, at)), picture.EncodeToPNG());
                    UnityEngine.Object.Destroy(picture);
                    await Awaitable.NextFrameAsync();
                }
            }
            File.WriteAllText(Path.Combine(folder, "seen.json"), JsonUtility.ToJson(reports));
            Debug.Log($"Dev items: {reports.scenes.Count} scenes");
            scene.Dispose();
        }

        static string Argument(string name) { var arguments = Environment.GetCommandLineArgs(); return arguments[Array.IndexOf(arguments, name) + 1]; }
        static string Picture(Scene scene, int at) => $"{scene.name[..2]}-{at:0000}.png";

        /// <summary>As the web client has it: its x runs the other way.</summary>
        static float[] Numbers(Matrix4x4 matrix) { var own = GamePack.Mirrored(matrix); return Enumerable.Range(0, 16).Select(i => own[i]).ToArray(); }

        static void Tell(IItemScene scene, Step step)
        {
            static Vector3? Mirrored(float[] of) => of is { Length: 3 } ? new Vector3(-of[0], of[1], of[2]) : null;
            Vector3? point = Mirrored(step.point), facing = Mirrored(step.facing);
            string Said(string text) => text.Length > 0 ? text : null;
            switch (step.call)
            {
                case "used": scene.Used(new ItemUse { useId = step.useId, item = step.item, count = step.count, user = step.user, targets = step.targets, startMs = step.startMs, etaMs = step.etaMs, point = point, facing = facing, extra = step.extra }); break;
                case "placed": scene.Placed(new ItemPlacement { useId = step.useId, item = step.item, user = step.user, point = point.Value, facing = facing, startMs = step.startMs }); break;
                case "hit": scene.Hit(new ItemHit { useId = step.useId, item = step.item, shot = step.shot, victim = step.victim, user = step.user, by = Said(step.by), variant = Said(step.variant), blocked = step.blocked, atMs = step.startMs, position = point }); break;
                case "removed": scene.Removed(step.useId); break;
                case "kartEffect": scene.KartEffect(step.victim, step.kind, step.startMs, step.durationMs, Said(step.target), step.visibleToMe, step.item, step.hold); break;
                case "endKartEffect": scene.EndKartEffect(step.victim, step.kind, step.tail, step.hold, step.startMs); break;
            }
        }

        // ---- the boxes and traps of tracks

        static async Awaitable Photograph(BoxScript script, string address, string folder, Camera camera)
        {
            const int Width = 960, Height = 540;
            Directory.CreateDirectory(folder);
            target = new RenderTexture(Width, Height, 24, RenderTextureFormat.ARGB32) { antiAliasing = 4 };
            picture = new Texture2D(Width, Height, TextureFormat.RGB24, false);
            static Vector3 Mirrored(float[] v) => new(-v[0], v[1], v[2]);
            foreach (var track in script.tracks)
            {
                // Beside the script lie packs of tracks that the game does not have yet.
                string own = Path.Combine(Path.GetDirectoryName(Argument("-dev-steps")), track.id + ".kpk");
                var view = TrackView.Create(new GamePack(File.Exists(own) ? new PackData(File.ReadAllBytes(own)) : await Content.Get("tracks", Content.Track(track.id), address)));
                await ItemFiles.Load(track.id, address);
                var race = new Race { Camera = camera };
                var scene = (ItemScene)Parts.NewItemScene(race, view);
                race.racers.Add(new Racer { member = new RoomMember { playerId = "A" }, own = true, shown = true, position = scene.DevBoxes.FirstOrDefault(), view = new GameObject("A").transform });
                (camera.fieldOfView, camera.nearClipPlane, camera.farClipPlane) = (59.84044f, 1.5f, view.CameraFar);
                (camera.clearFlags, camera.backgroundColor, camera.targetTexture, camera.aspect) = (CameraClearFlags.SolidColor, Color.black, target, (float)Width / Height);
                var taken = new List<int>();
                bool ate = false;
                foreach (var shot in track.shots)
                {
                    camera.transform.SetPositionAndRotation(Mirrored(shot.position), Quaternion.LookRotation(Mirrored(shot.forward), Mirrored(shot.up)));
                    if (!ate && shot.at >= track.taken)
                    {
                        ate = true;
                        view.Show(track.taken, camera.transform);
                        scene.Show(race, track.taken);
                        if (scene.DevBoxes.Length > 0) scene.TakeBoxes(scene.DevBoxes[0], scene.DevBoxes[0], track.taken, taken);
                    }
                    // Twice: some of a track's shapes wait until they are seen.
                    for (int i = 0; i < 2; i++)
                    {
                        view.Show(shot.at, camera.transform);
                        scene.Show(race, shot.at);
                        camera.Render();
                        await Awaitable.NextFrameAsync();
                    }
                    RenderTexture.active = target;
                    picture.ReadPixels(new Rect(0, 0, Width, Height), 0, 0);
                    RenderTexture.active = null;
                    File.WriteAllBytes(Path.Combine(folder, shot.name + ".png"), picture.EncodeToPNG());
                }
                Debug.Log($"Dev items: {track.id}: {scene.DevBoxes.Length} boxes, {scene.Hazards.Count} traps, taken {string.Join(" ", taken)}");
                scene.Dispose();
                UnityEngine.Object.Destroy(view.gameObject);
                await Awaitable.NextFrameAsync();
                await Resources.UnloadUnusedAssets();
            }
        }

        // ---- a full race's load

        static async Awaitable Drive(string track, string address, string folder, Camera camera)
        {
            const int Racers = 8, UseEveryMs = 400, Seconds = 30;
            const float Speed = 40;
            Directory.CreateDirectory(folder);
            var pack = new GamePack(await Content.Get("tracks", Content.Track(track), address));
            var view = TrackView.Create(pack);
            var route = pack.Vectors(pack.Document.route);
            (camera.farClipPlane, camera.nearClipPlane, camera.fieldOfView, camera.backgroundColor, camera.clearFlags) = (view.CameraFar, 0.5f, 60, Color.black, CameraClearFlags.SolidColor);
            var race = new Race { Camera = camera };
            for (int i = 0; i < Racers; i++)
            {
                var kart = KartView.Create(new GamePack(await Content.Get("karts", Content.Kart(1587), address)), null);
                race.racers.Add(new Racer { member = new RoomMember { playerId = $"p{i}" }, own = i == 0, shown = true, view = kart.transform });
            }
            await ItemFiles.Load(track, address);
            var scene = (ItemScene)Parts.NewItemScene(race, view);
            float length = 0;
            var along = new float[route.Length];
            for (int i = 1; i < route.Length; i++) along[i] = length += Vector3.Distance(route[i - 1], route[i]);
            Pose On(float way)
            {
                way = Mathf.Repeat(way, length - 1);
                int i = Mathf.Clamp(Array.BinarySearch(along, way) is var found && found < 0 ? ~found : found, 1, route.Length - 1);
                var forward = (route[i] - route[i - 1]).normalized;
                return new Pose(Vector3.Lerp(route[i - 1], route[i], (way - along[i - 1]) / Mathf.Max(1e-3f, along[i] - along[i - 1])), Quaternion.LookRotation(forward == Vector3.zero ? Vector3.forward : forward));
            }
            var kinds = new[] { 7, 9, 3, 8, 10, 4, 11, 13, 113, 2, 111, 12, 5, 114, 99, 118, 104, 120, 27, 23, 36, 107, 134, 137 };
            var taken = new List<int>();
            ItemModel.Blind = false;
            foreach (bool items in new[] { false, true })
            {
                int uses = 0, frames = 0, boxes = 0, collections = GC.CollectionCount(0);
                float worst = 0, begun = Time.realtimeSinceStartup;
                double worstOwn = 0;
                var spent = new Stopwatch();
                var before = On(0).position;
                bool pictured = false;
                for (float at = 0; at < Seconds; at = Time.realtimeSinceStartup - begun, frames++)
                {
                    race.RaceMs = at * 1000;
                    for (int i = 0; i < Racers; i++)
                    {
                        var racer = race.racers[i];
                        var pose = On(20 + at * Speed + (i % 4) * 9);
                        (racer.position, racer.rotation) = (pose.position + pose.rotation * Vector3.right * (i / 4 * 4 - 2), pose.rotation);
                        racer.view.SetPositionAndRotation(racer.position, racer.rotation);
                    }
                    var own = race.Own;
                    camera.transform.SetPositionAndRotation(own.position + own.rotation * new Vector3(0, 3.2f, -7), own.rotation * Quaternion.Euler(12, 0, 0));
                    view.Show(at * 1000, camera.transform);
                    if (items)
                    {
                        double soFar = spent.Elapsed.TotalMilliseconds;
                        spent.Start();
                        for (; uses * UseEveryMs < at * 1000; uses++) Use(scene, race, kinds[uses % kinds.Length], uses + 1, uses * UseEveryMs);
                        taken.Clear();
                        scene.TakeBoxes(before, own.position, at * 1000, taken);
                        boxes += taken.Count;
                        scene.Show(race, at * 1000);
                        spent.Stop();
                        worstOwn = Math.Max(worstOwn, spent.Elapsed.TotalMilliseconds - soFar);
                    }
                    before = own.position;
                    if (items && at > 9 && !pictured) { pictured = true; await Awaitable.EndOfFrameAsync(); ScreenCapture.CaptureScreenshot(Path.Combine(folder, $"race-{track}.png")); }
                    await Awaitable.NextFrameAsync();
                    if (at > 2) worst = Mathf.Max(worst, Time.unscaledDeltaTime);
                }
                Debug.Log($"Dev items: {track} {(items ? "with" : "without")} items: {frames} frames, {Seconds * 1000f / frames:0.00} ms each, the longest {worst * 1000:0.0} ms, items' own share {spent.Elapsed.TotalMilliseconds / frames:0.00} ms and at most {worstOwn:0.0}, {uses} uses, {boxes} boxes taken, garbage collected {GC.CollectionCount(0) - collections} times");
            }
            scene.Dispose();
        }

        static void Use(ItemScene scene, Race race, int item, int useId, double at)
        {
            string user = $"p{useId % 8}", victim = $"p{(useId + 3) % 8}";
            var there = race.Of(victim);
            scene.Used(new ItemUse { useId = useId, item = item, count = 1, user = user, targets = new[] { victim, $"p{(useId + 5) % 8}" }, startMs = at, etaMs = 800, point = there.position + there.rotation * Vector3.forward * 30 });
            scene.KartEffect(victim, new[] { "trap", "slow", "shield", "angel", "reverse", "timeBomb", "launch", "invisible" }[useId % 8], at + 800, 2000, visibleToMe: true);
        }
    }
}
#endif
