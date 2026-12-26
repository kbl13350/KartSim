#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using UnityEngine;
using Debug = UnityEngine.Debug;

namespace KartClient
{
    /// <summary>
    /// Development builds only: photographs tracks from given cameras for tests/track_pictures.py, then quits.
    /// KartClient -batchmode -dev-tracks jobs.txt   Each line: pack, cameras (JSON of tests/tracks/web.js), folder for the pictures.
    /// With -dev-address the items on a track's carriers are there too, from the packs of that server.
    /// </summary>
    static class DevTracks
    {
#pragma warning disable 0649
        [Serializable] class Seat { public float[] position, forward, up; }
        [Serializable] class Shot { public int view, time; }
        [Serializable] class Warp : Seat { public int time; public float fov, near, far; }
        [Serializable] class Effect : Seat { public int @event, age, time; }
        [Serializable] class Views { public Seat[] cameras; public Shot[] shots; public Warp[] warps; public Effect[] effects; }
#pragma warning restore 0649
        const int Width = 960, Height = 540, Timed = 60;

        // Fields, so that unloading what is unused between the tracks spares them.
        static Texture2D picture;
        static RenderTexture small, large;

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static async void Run()
        {
            var arguments = Environment.GetCommandLineArgs();
            int at = Array.IndexOf(arguments, "-dev-tracks");
            if (at < 0) return;
            var game = UnityEngine.Object.FindAnyObjectByType<RaceGame>();
            game.enabled = false;  // before its Start: no pages, no login
            var camera = UnityEngine.Object.FindAnyObjectByType<Camera>();
            Application.runInBackground = true;
            QualitySettings.vSyncCount = 0;
            if (Array.IndexOf(arguments, "-dev-flat") >= 0) QualitySettings.anisotropicFiltering = AnisotropicFiltering.Disable;  // as blurred at flat angles as the web's
            picture = new Texture2D(Width, Height, TextureFormat.RGB24, false);
            small = new RenderTexture(Width, Height, 24, RenderTextureFormat.ARGB32) { antiAliasing = 4 };
            large = new RenderTexture(1600, 900, 24, RenderTextureFormat.ARGB32) { antiAliasing = 4 };
            camera.nearClipPlane = 1.5f;
            int from = Array.IndexOf(arguments, "-dev-address");
            string address = from < 0 ? null : arguments[from + 1];
            if (address != null) await Content.Open();
            foreach (string line in File.ReadAllLines(arguments[at + 1]))
            {
                var job = line.Split('\t');
                try { await Photograph(job[0], job[1], job[2], camera, address); }
                catch (Exception error) { Debug.Log($"Dev track {Path.GetFileNameWithoutExtension(job[0])} failed"); Debug.LogException(error); }
                await Awaitable.NextFrameAsync();
                await Resources.UnloadUnusedAssets();
            }
            Application.Quit();
        }

        static async Awaitable Photograph(string pack, string cameras, string folder, Camera camera, string address)
        {
            var views = JsonUtility.FromJson<Views>(File.ReadAllText(cameras));
            var watch = Stopwatch.StartNew();
            var data = new PackData(File.ReadAllBytes(pack));
            double read = watch.Elapsed.TotalMilliseconds;
            var track = TrackView.Create(new GamePack(data));
            double built = watch.Elapsed.TotalMilliseconds;
            camera.farClipPlane = track.CameraFar;
            camera.backgroundColor = Color.black;
            camera.targetTexture = small;
            camera.aspect = (float)Width / Height;
            camera.fieldOfView = 59.84044f;
            static Vector3 Mirrored(float[] v) => new(-v[0], v[1], v[2]);
            static Quaternion Turned(Seat seat) => Quaternion.LookRotation(Mirrored(seat.forward), Mirrored(seat.up));
            var kart = new GameObject("Kart").transform;
            var traps = data.Document.carried > 0 && address != null ? await TrackTraps.Load(data.Document.id, track, null, camera, address, null) : null;
            void Look(int view, double time)
            {
                var seat = views.cameras[view];
                camera.transform.SetPositionAndRotation(Mirrored(seat.position), Turned(seat));
                track.Show(time, camera.transform);
                traps?.Show(kart, time - TrackView.SceneAtGo);
            }
            void Take(string name)
            {
                camera.Render();
                RenderTexture.active = small;
                picture.ReadPixels(new Rect(0, 0, Width, Height), 0, 0);
                File.WriteAllBytes(Path.Combine(folder, $"{name}.jpg"), picture.EncodeToJPG(93));
            }
            Directory.CreateDirectory(folder);
            foreach (var shot in views.shots)
            {
                Look(shot.view, shot.time);
                camera.Render();  // tells what is visible, which some shapes wait for
                if (traps != null) await Awaitable.NextFrameAsync();  // what it draws stays for the whole frame
                Look(shot.view, shot.time);
                Take($"{shot.view}-{shot.time}");
                if (traps != null) await Awaitable.NextFrameAsync();
            }
            if (views.warps is { Length: > 0 })
            {
                var (near, far, angle) = (camera.nearClipPlane, camera.farClipPlane, camera.fieldOfView);
                foreach (var warp in views.warps)
                {
                    for (int i = 0; i < 2; i++)
                    {
                        track.PlaceWarpCamera(camera, warp.time);
                        track.Show(warp.time, camera.transform);
                        camera.Render();
                    }
                    Take($"warp-{warp.time}");
                    var place = camera.transform;
                    Debug.Log($"Dev warp {data.Document.id} {warp.time} off by {Vector3.Distance(place.position, Mirrored(warp.position)):0.00000} m "
                        + $"{Quaternion.Angle(place.rotation, Turned(warp)):0.0000} degrees, angle {camera.fieldOfView - warp.fov:0.00000} near {camera.nearClipPlane - warp.near} far {camera.farClipPlane - warp.far}");
                }
                (camera.nearClipPlane, camera.farClipPlane, camera.fieldOfView) = (near, far, angle);
            }
            foreach (var effect in views.effects ?? Array.Empty<Effect>())
            {
                if (data.Document.events[effect.@event].model == 0) continue;
                await Awaitable.NextFrameAsync();
                Look(0, effect.time);
                camera.Render();
                Look(0, effect.time);
                var model = new ItemModel(track.Pack, data.Document.models[data.Document.events[effect.@event].model - 1]);
                var draws = new ItemDraws();
                model.Draw(effect.age, Matrix4x4.TRS(Mirrored(effect.position), Turned(effect), Vector3.one), camera.transform, draws);
                draws.Show(camera.transform, camera.farClipPlane, track);
                Take($"event{effect.@event}-{effect.age}");
                await Awaitable.NextFrameAsync();
                draws.Dispose();
                model.Dispose();
            }
            camera.targetTexture = large;
            double slowest = 0, sum = 0;
            for (int view = 0; view < views.cameras.Length; view++)
            {
                double begun = 0;
                for (int i = 0; i < Timed + 5; i++)
                {
                    if (i == 5) { Wait(); begun = watch.Elapsed.TotalMilliseconds; }
                    Look(view, 20000 + i * 16);
                    camera.Render();
                }
                Wait();
                double frame = (watch.Elapsed.TotalMilliseconds - begun) / Timed;
                slowest = Math.Max(slowest, frame);
                sum += frame;
            }
            RenderTexture.active = null;
            camera.targetTexture = null;
            var meshes = track.GetComponentsInChildren<MeshFilter>(true);
            Debug.Log($"Dev track {data.Document.id} read {read:0} build {built - read:0} frame {sum / views.cameras.Length:0.00} slowest {slowest:0.00} "
                + $"objects {meshes.Length} triangles {meshes.Sum(mesh => mesh.sharedMesh.triangles.Length / 3)} megabytes {new FileInfo(pack).Length / 1e6:0.0}");
            File.WriteAllText(Path.Combine(folder, "done.txt"), "");
            traps?.Dispose();
            UnityEngine.Object.Destroy(kart.gameObject);
            UnityEngine.Object.Destroy(track.gameObject);
        }

        /// <summary>Until everything drawn is there.</summary>
        static void Wait()
        {
            RenderTexture.active = large;
            picture.ReadPixels(new Rect(0, 0, 1, 1), 0, 0);
        }
    }
}
#endif
