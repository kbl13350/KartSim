#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// Development builds only: pictures of riders on a kart, to be laid beside the web client's, then quits.
    /// KartClient -dev-riders list.txt -dev-out folder -dev-states states.json -dev-content folder[;folder …]
    ///   -dev-show state,state/view,view [-dev-size 320] [-dev-karts 0,1426] [-dev-body]
    /// A line of the list is "item-pose[:dye[:kart]]" or "linked-item-0:paint:kart", states.json holds the motions and cameras in the web's frame.
    /// </summary>
    static class DevRiders
    {
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static async void Run()
        {
            var arguments = Environment.GetCommandLineArgs();
            string Value(string name) { int at = Array.IndexOf(arguments, name); return at >= 0 && at + 1 < arguments.Length ? arguments[at + 1] : null; }
            if (Value("-dev-riders") is not { } list) return;
            Server.Place = $"dev{System.Diagnostics.Process.GetCurrentProcess().Id}";
            Application.runInBackground = true;
            QualitySettings.vSyncCount = 0;
            try { await Draw(File.ReadAllLines(list), Value); }
            catch (Exception error) { Debug.LogException(error); }
            Application.Quit();
        }

        static async Awaitable Draw(string[] items, Func<string, string> value)
        {
            var folders = value("-dev-content").Split(';');
            PackData Pack(string kind, string id) => new(File.ReadAllBytes(folders.Select(folder => $"{folder}/{kind}/{id}.kpk").First(File.Exists)));
            var plan = JObject.Parse(File.ReadAllText(value("-dev-states")));
            var show = value("-dev-show").Split('/');
            string[] states = show[0].Split(','), views = show[1].Split(',');
            string[] karts = (value("-dev-karts") ?? "0,1426").Split(',');
            int size = int.Parse(value("-dev-size") ?? "320");
            bool body = Array.IndexOf(Environment.GetCommandLineArgs(), "-dev-body") >= 0;

            await Content.Open();
            while (!UnityEngine.Object.FindAnyObjectByType<RaceGame>()) await Awaitable.NextFrameAsync();
            for (int i = 0; i < 5; i++) await Awaitable.NextFrameAsync();
            foreach (var other in UnityEngine.Object.FindObjectsByType<Camera>(FindObjectsInactive.Include)) other.enabled = false;
            var target = new RenderTexture(size, size, 24, RenderTextureFormat.ARGB32) { antiAliasing = 4 };
            var camera = new GameObject("DevCamera").AddComponent<Camera>();
            camera.targetTexture = target;
            camera.clearFlags = CameraClearFlags.SolidColor;
            camera.backgroundColor = new Color32(128, 128, 128, 255);
            camera.cullingMask = 1 << KartStage.Layer;
            camera.nearClipPlane = 0.1f;
            camera.farClipPlane = 100;
            camera.allowHDR = false;
            RenderSettings.fog = false;
            var strip = new Texture2D(size * states.Length, size * views.Length, TextureFormat.RGB24, false);
            float begun = Time.realtimeSinceStartup;
            int done = 0;
            foreach (string item in items.Where(line => line.Length > 0))
            {
                string path = Path.Combine(value("-dev-out"), item.Replace(':', '_') + ".png");
                if (File.Exists(path)) continue;
                KartView kart = null;
                try
                {
                    var part = item.Split(':');
                    var name = part[0].Split('-');
                    int id = int.Parse(name[^2]), pose = int.Parse(name[^1]), colour = part.Length > 1 ? int.Parse(part[1]) : 1;
                    kart = KartView.Create(new GamePack(Pack("karts", part.Length > 2 ? part[2] : karts[pose]), Content.Paint(1)),
                        new GamePack(Pack("riders", part[0]), name.Length > 2 ? Content.Paint(colour) : Content.Dye(colour, id)));
                    foreach (var child in kart.GetComponentsInChildren<Transform>(true)) child.gameObject.layer = KartStage.Layer;
                    foreach (var drawn in kart.GetComponentsInChildren<Renderer>(true)) if (drawn.name is "Flame" or "Trail") drawn.forceRenderingOff = true;
                    if (!body) foreach (var drawn in kart.GetComponentsInChildren<Renderer>(true)) if (!Under(drawn.transform, "Rider")) drawn.forceRenderingOff = true;
                    for (int column = 0; column < states.Length; column++)
                    {
                        kart.ResetPose();
                        int events = 0;
                        foreach (var phase in plan["states"][states[column]])
                        {
                            var motion = (JObject)phase[1];
                            float Of(string name, float missing = 0) => motion.TryGetValue(name, out var given) ? (float)given : missing;
                            var state = new KartState { up = Vector3.up, forward = Vector3.forward, right = Vector3.right, visualScale = Vector3.one,
                                wheelCompression = Vector4.one * 0.5f, forwardSpeed = Of("forwardSpeed", 30), physicsState = (int)Of("boosterState"),
                                tireTransient = Of("tireTransient"), motorcycleType = pose };
                            if (Of("finishMotion") > 0) kart.Celebrate(Of("finishMotion") == 12);
                            for (int time = 0; time < (int)phase[0]; time += 16)
                            {
                                if (motion.ContainsKey("collisionHit")) (state.collisionSequence, state.collisionStrength) = (++events, Of("collisionStrength"));
                                if (motion.ContainsKey("landingTrigger")) state.landingSequence = ++events;
                                kart.Show(state, Of("rawSteer"), 0.016f);
                            }
                        }
                        for (int line = 0; line < views.Length; line++)
                        {
                            var view = plan["views"][views[line]];
                            Vector3 Point(string name) => new(-(float)view[name][0], (float)view[name][1], (float)view[name][2]);
                            camera.fieldOfView = (float)view["fov"];
                            camera.transform.position = Point("from");
                            camera.transform.LookAt(Point("at"));
                            await Awaitable.EndOfFrameAsync();
                            RenderTexture.active = target;
                            strip.ReadPixels(new Rect(0, 0, size, size), column * size, (views.Length - 1 - line) * size, false);
                            RenderTexture.active = null;
                            await Awaitable.NextFrameAsync();
                        }
                    }
                    File.WriteAllBytes(path, strip.EncodeToPNG());
                }
                catch (Exception error) { Debug.LogWarning($"Dev riders: {item}: {error}"); }
                if (kart) UnityEngine.Object.Destroy(kart.gameObject);
                if (++done % 50 == 0) Debug.Log($"Dev riders: {done} after {Time.realtimeSinceStartup - begun:0} s");
                await Awaitable.NextFrameAsync();
            }
            Debug.Log($"Dev riders: all {done} after {Time.realtimeSinceStartup - begun:0} s");
        }

        static bool Under(Transform node, string name)
        {
            for (; node; node = node.parent) if (node.name == name) return true;
            return false;
        }
    }
}
#endif
