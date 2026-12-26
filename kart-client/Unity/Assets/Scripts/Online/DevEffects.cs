#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.IO;
using UnityEngine;
using UnityEngine.Networking;

namespace KartClient
{
    /// <summary>
    /// Development builds only: drives karts along given states and photographs what they show, for tests/effects_look.py,
    /// which compares it with the web client's.   KartClient -dev-effects http://127.0.0.1:port
    /// KartClient -dev-keys keys.txt … -dev-record states.bin   writes the states and cameras of a race in the same form.
    /// … -dev-worn 27:4,77:9,78:1   the driver without a login wears these (slot:item), as if the garage had put them on.
    /// … -dev-run run.bin   the ghost of the track is that file; if there is none, the race is written down there.
    /// </summary>
    static class DevEffects
    {
#pragma warning disable 0649
        [Serializable] class Order { public string name, pack, track, trackId, build; public int kart, width, height, back, seed, coat, countdown; public bool blur, others, ghost, shadow, ready; public int[] shots, worn; }
#pragma warning restore 0649
        const int Columns = 50;  // as in effects_look.py

        static BinaryWriter record;

        /// <summary>One picture of a race as it is drawn.</summary>
        internal static void Record(KartEffects effects, Camera camera, TrackView track)
        {
            if (record == null || !track) return;
            var s = effects.Last;
            void Put(Vector3 v) { record.Write(v.x); record.Write(v.y); record.Write(v.z); }
            foreach (var v in new[] { s.position, Vector3.Cross(s.forward, s.up), s.up, s.forward, s.velocity, s.visualScale }) Put(v);
            for (int i = 0; i < 4; i++) record.Write(s.wheelCompression[i]);
            foreach (float value in new float[] { s.speedKmh, s.forwardSpeed, s.physicsState, s.dualBoosterMode, s.exceedActive, s.drifting, s.grounded, s.motionMode, s.landingSequence, s.crashSequence,
                99, s.chargerActive, s.chargerLastsMs, s.steering, effects.Draft ? 1 : 0, effects.DraftBurst ? 1 : 0, s.skidBlocked }) record.Write(value);
            Put(camera.transform.position);
            Put(camera.transform.forward);
            Put(camera.transform.up);
            record.Write(camera.fieldOfView);
            record.Write((float)track.SceneMs);
        }

        static KartState State(float[] r, int row)
        {
            int at = row * Columns;
            Vector3 Three(int column) => new(r[at + column], r[at + column + 1], r[at + column + 2]);
            float One(int column) => r[at + column];
            return new KartState
            {
                position = Three(0), right = Three(3), up = Three(6), forward = Three(9), velocity = Three(12), visualScale = Three(15), wheelCompression = new Vector4(One(18), One(19), One(20), One(21)),
                speedKmh = One(22), forwardSpeed = One(23), physicsState = (int)One(24), dualBoosterMode = (int)One(25), exceedActive = (byte)One(26), drifting = (byte)One(27), grounded = (byte)One(28),
                motionMode = (int)One(29), landingSequence = (int)One(30), skidBlocked = (int)One(38), chargerActive = (byte)One(33), chargerLastsMs = (int)One(34), steering = One(35),
            };
        }

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static async void Run()
        {
            var arguments = Environment.GetCommandLineArgs();
            string Value(string name) { int at = Array.IndexOf(arguments, name); return at >= 0 ? arguments[at + 1] : null; }
            if (Value("-dev-record") is { } file)
            {
                record = new BinaryWriter(File.Create(file));
                Application.quitting += () => { record.Dispose(); record = null; };
            }
            if (Value("-dev-worn") is { } wear)
            {
                var (its, worn) = (OnlinePages.DevOutfit, new System.Collections.Generic.Dictionary<int, int>());
                foreach (string one in wear.Split(',')) worn[int.Parse(one.Split(':')[0])] = int.Parse(one.Split(':')[1]);
                OnlinePages.DevOutfit = new Outfit(its.kart, its.character, its.paint, its.dye, worn);
            }
            if (Value("-dev-run") is { } ghost)
            {
                string folder = Path.Combine(Application.persistentDataPath, "ghosts", $"dev{System.Diagnostics.Process.GetCurrentProcess().Id}"), kept = Path.Combine(folder, "village_R01.ksv");
                Directory.CreateDirectory(folder);
                if (File.Exists(ghost)) File.Copy(ghost, kept);
                Application.quitting += () => { if (Directory.Exists(folder)) Directory.Delete(folder, true); };
                bool given = File.Exists(ghost);
                async void Take()
                {
                    var game = UnityEngine.Object.FindAnyObjectByType<RaceGame>();
                    while (given && !game.DevAtHome && !game.DevAtTitle) await Awaitable.NextFrameAsync();
                    if (given) RaceHud.Ghosts = await SoloGhost.Load("village_R01", Value("-dev-address"));
                    if (given) return;
                    while (game.DevState.done == 0) await Awaitable.NextFrameAsync();
                    game.DevBest(game.DevState.finishMs);
                    File.Copy(kept, ghost);
                }
                Take();
            }
            if (Value("-dev-effects") is not { } address) return;
            Application.runInBackground = true;
            QualitySettings.vSyncCount = 0;
            foreach (var game in UnityEngine.Object.FindObjectsByType<RaceGame>(FindObjectsInactive.Include)) UnityEngine.Object.DestroyImmediate(game.gameObject);
            await Content.Open();
            var camera = new GameObject("Effects camera").AddComponent<Camera>();
            (camera.enabled, camera.clearFlags, camera.allowHDR, camera.allowMSAA, camera.transparencySortMode) = (false, CameraClearFlags.SolidColor, false, false, TransparencySortMode.Orthographic);
            while (true)
            {
                using var next = UnityWebRequest.Get(address + "/next");
                await next.SendWebRequest();
                if (next.result != UnityWebRequest.Result.Success || next.downloadHandler.text.Length == 0) break;
                var order = JsonUtility.FromJson<Order>(next.downloadHandler.text);
                string problem = null;
                try
                {
                    using var states = UnityWebRequest.Get($"{address}/states/{order.name}");
                    await states.SendWebRequest();
                    var rows = new float[states.downloadHandler.data.Length / 4];
                    Buffer.BlockCopy(states.downloadHandler.data, 0, rows, 0, rows.Length * 4);
                    await Drive(order, rows, camera, address);
                }
                catch (Exception error) { problem = error.ToString(); }
                await Send($"{address}/{(problem == null ? "ready" : "failed")}/{order.name}", System.Text.Encoding.UTF8.GetBytes(problem ?? "ok"));
            }
            Application.Quit();
        }

        static async Awaitable Drive(Order order, float[] rows, Camera camera, string address)
        {
            KartChance.Seed = (uint)order.seed;
            var worn = new System.Collections.Generic.Dictionary<int, int> { [27] = order.worn[0], [69] = order.worn[1], [77] = order.worn[1], [78] = order.worn[2], [68] = order.coat, [76] = order.coat };
            if (await KartDriving.Load(order.kart, address, worn) is { } missing) throw new IOException(missing);
            var data = new PackData(File.ReadAllBytes(order.pack));
            var kart = KartView.Create(new GamePack(data, Content.Paint(1)), null);
            TrackView track = null;
            KartPhysics physics = null;
            KartAround.RoadRay road = (Vector3 from, Vector3 movement, out Vector3 point, out Vector3 normal) =>
            {
                (point, normal) = (from - movement * (from.y / movement.y), Vector3.up);
                return from.y >= 0 && from.y + movement.y <= 0;
            };
            var picture = new Texture2D(order.width, order.height, TextureFormat.RGBA32, false);
            var target = new RenderTexture(order.width, order.height, 24, RenderTextureFormat.ARGB32) { antiAliasing = 1 };
            try
            {
                if (order.track != "")
                {
                    var trackData = new PackData(File.ReadAllBytes(order.track));
                    track = TrackView.Create(new GamePack(trackData));
                    physics = new KartPhysics(Content.WriteScene(trackData, data, new SoloMode(SoloMode.Standard, false)));
                    road = physics.Road;
                    KartDriving.Enter(order.trackId);
                }
                kart.Around.Road = road;
                kart.Effects.Others = order.others;
                kart.Effects.Ghost = order.ghost;
                kart.Dress(await RiderWear.Fetch(worn, address));
                if (order.build != "") kart.Effects.Tuning = await KartTuning.Load(Newtonsoft.Json.Linq.JToken.Parse(order.build), order.kart, address);
                KartCoat.DevStart();
                KartDriving.Blur = order.blur;
                camera.targetTexture = target;
                camera.aspect = (float)order.width / order.height;
                (camera.nearClipPlane, camera.farClipPlane) = (1.5f, track ? track.CameraFar : 300);
                camera.backgroundColor = track ? Color.black : new Color32((byte)(order.back >> 16), (byte)(order.back >> 8), (byte)order.back, 255);
                kart.ResetPose();
                int shot = 0, crashes = 0;
                for (int row = 0; shot < order.shots.Length; row++)
                {
                    var state = State(rows, row);
                    float One(int column) => rows[row * Columns + column];
                    if (row > 0 && One(31) > rows[(row - 1) * Columns + 31] && One(32) > 10) crashes++;
                    state.crashSequence = crashes;
                    KartCoat.DevNow = 100000 + (long)(row * 1000 / 60.0 + 1e-6);
                    (kart.Effects.Draft, kart.Effects.DraftBurst) = (One(36) != 0 && !order.ghost, One(37) != 0 && !order.ghost);
                    kart.Show(order.ghost ? KartEffects.AsGhost(state) : state, state.steering, row == 0 ? 0 : 1 / 60f);
                    if (order.countdown > 0) kart.Effects.Count(1 + (order.countdown - row) / 60f);
                    camera.transform.SetPositionAndRotation(new Vector3(One(39), One(40), One(41)), Quaternion.LookRotation(new Vector3(One(42), One(43), One(44)), new Vector3(One(45), One(46), One(47))));
                    camera.fieldOfView = One(48);
                    if (order.ready) KartReady.Show(Mathf.Floor(row * 1000 / 60f + 1e-3f), state, camera);
                    if (track)
                    {
                        track.Show(One(49), camera.transform);
                        track.Arrange(kart, camera.transform);
                    }
                    KartDriving.Show(camera, track);
                    bool wanted = row == order.shots[shot];
                    if (!wanted && !order.blur) continue;
                    foreach (Transform part in kart.transform) if (part.name != "Model" && !(order.shadow && part.name == "Shadow")) part.gameObject.SetActive(false);
                    foreach (var part in kart.GetComponentsInChildren<MeshRenderer>()) if (part.name.StartsWith("Lamp ")) part.enabled = false;
                    UnityEngine.Rendering.SortingGroup.UpdateAllSortingGroups();  // in the game Unity does this once a frame, after all scripts
                    camera.Render();
                    if (!wanted) continue;
                    RenderTexture.active = target;
                    picture.ReadPixels(new Rect(0, 0, order.width, order.height), 0, 0, false);
                    RenderTexture.active = null;
                    await Send($"{address}/shot/{order.name}/{shot++}", picture.GetRawTextureData());
                }
            }
            finally
            {
                camera.targetTexture = null;
                UnityEngine.Object.DestroyImmediate(kart.gameObject);
                if (track) UnityEngine.Object.DestroyImmediate(track.gameObject);
                physics?.Dispose();
                UnityEngine.Object.DestroyImmediate(target);
                UnityEngine.Object.DestroyImmediate(picture);
                KartDriving.Enter("");
                KartCoat.DevNow = -1;
            }
        }

        static async Awaitable Send(string address, byte[] body)
        {
            using var request = new UnityWebRequest(address, "POST") { uploadHandler = new UploadHandlerRaw(body), downloadHandler = new DownloadHandlerBuffer() };
            await request.SendWebRequest();
        }
    }
}
#endif
