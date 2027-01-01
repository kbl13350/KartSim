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
    /// Development builds only: pictures of what drivers wear, to be laid beside the web client's (tests/wear_look.py), then quits.
    /// KartClient -dev-wear orders.json -dev-out folder -dev-content folder[;folder …] [-dev-size 320]
    /// </summary>
    static class DevWear
    {
        const float Step = 0.016f;

        internal static async void Run()
        {
            var arguments = Environment.GetCommandLineArgs();
            string Value(string name) { int at = Array.IndexOf(arguments, name); return at >= 0 && at + 1 < arguments.Length ? arguments[at + 1] : null; }
            if (Value("-dev-wear") is not { } list) return;
            Server.Place = $"dev{System.Diagnostics.Process.GetCurrentProcess().Id}";
            Application.runInBackground = true;
            QualitySettings.vSyncCount = 0;
            foreach (var game in UnityEngine.Object.FindObjectsByType<RaceGame>(FindObjectsInactive.Include)) UnityEngine.Object.DestroyImmediate(game.gameObject);
            try { await Draw(JArray.Parse(File.ReadAllText(list)), Value("-dev-out"), Value("-dev-content").Split(';'), int.Parse(Value("-dev-size") ?? "320")); }
            catch (Exception error) { Debug.LogException(error); }
            Application.Quit();
        }

        /// <summary>Waiting pets move by chance; here as the web page of the comparison has it.</summary>
        sealed class Least : System.Random { public override int Next(int end) => 0; public override int Next(int start, int end) => start; }

        static async Awaitable Draw(JArray orders, string folder, string[] packs, int size)
        {
            PackData Pack(string kind, string id) => new(File.ReadAllBytes(packs.Select(place => $"{place}/{kind}/{id}.kpk").First(File.Exists)));
            await Content.Open();
            foreach (var other in UnityEngine.Object.FindObjectsByType<Camera>(FindObjectsInactive.Include)) other.enabled = false;
            var target = new RenderTexture(size, size, 24, RenderTextureFormat.ARGB32) { antiAliasing = 4 };
            var laid = new RenderTexture(size, size, 0, RenderTextureFormat.ARGB32);
            var camera = new GameObject("DevCamera").AddComponent<Camera>();
            (camera.targetTexture, camera.enabled) = (target, false);
            camera.clearFlags = CameraClearFlags.SolidColor;
            (camera.nearClipPlane, camera.farClipPlane, camera.allowHDR) = (0.1f, 100, false);
            RenderSettings.fog = false;
            (RiderWear.PetInRace, PetBody.random) = (true, new Least());
            float begun = Time.realtimeSinceStartup;
            int done = 0;
            foreach (var order in orders)
            {
                string name = (string)order["id"], path = Path.Combine(folder, name + ".png");
                if (File.Exists(path)) continue;
                KartView kart = null;
                try
                {
                    int paint = (int)order["paint"], character = (int)order["character"], dye = (int)order["dye"];
                    var chassis = Pack("karts", (string)order["kart"]);
                    int linked = chassis.Document.linked, bike = Content.Kart((int)order["kart"]).pose == 1 ? 1 : 0;
                    int uniform = (int?)order["worn"]?["18"] ?? 0;
                    var chosen = linked > 0 ? Content.Linked(linked) : Content.Rider(character, bike, uniform) ?? Content.Rider(character, bike);
                    var rider = new GamePack(Pack("riders", chosen.id), linked > 0 ? Content.Paint(paint) : Content.Dye(dye, character)) { Through = (bool?)order["ghost"] ?? false };
                    kart = KartView.Create(new GamePack(chassis, Content.Paint(paint)) { Through = rider.Through }, rider);
                    bool Is(string key) => (bool?)order[key] ?? false;
                    float Of(string key) => (float?)order[key] ?? 0;
                    var items = new WornItems { paint = paint, through = Is("ghost") };
                    foreach (var one in ((JObject)order["worn"]).Properties())
                    {
                        int slot = int.Parse(one.Name);
                        if (slot == RiderWear.UniformSlot) continue;
                        items.packs[slot] = Pack("wear", $"{RiderWear.Kind(slot)}-{one.Value}");
                        if (slot == 52) items.petFx = Pack("wear", "petFx");
                    }
                    // A lone figure in the room, as the lobby shows it: with the kart's seat, so that both stand alike.
                    RiderWear alone = null;
                    if (Is("room"))
                    {
                        var hung = new WornItems { paint = paint };
                        if (items.packs.TryGetValue(9, out var balloon)) hung.packs[9] = balloon;
                        kart.Dress(hung);
                        kart.Leave(true);
                        alone = new RiderWear(items, kart.DevRider);
                        alone.Leave(true);
                    }
                    else kart.Dress(items);
                    if (Is("ghost") || order["page"] != null) kart.Depart();
                    if (Is("alone")) kart.ShowRider(false);
                    var ground = order["page"] is { } page ? new Color32((byte)page[0], (byte)page[1], (byte)page[2], 255) : new Color32(128, 128, 128, 255);
                    camera.backgroundColor = order["page"] != null ? Color.clear : ground;
                    if (order["page"] != null)  // it comes from a race
                    {
                        kart.gameObject.AddComponent<UnityEngine.Rendering.SortingGroup>();
                        camera.transform.position = new Vector3(0, 2, -5);
                        kart.Arrange(camera.transform);
                        UnityEngine.Rendering.SortingGroup.UpdateAllSortingGroups();
                    }
                    kart.Racing = Is("race");
                    if (Is("race")) kart.gameObject.AddComponent<UnityEngine.Rendering.SortingGroup>();  // as DrawOrder does
                    foreach (Transform part in kart.transform) if (part.name != "Model") part.gameObject.SetActive(false);
                    foreach (var drawn in kart.GetComponentsInChildren<Renderer>(true))
                        if (drawn.name.StartsWith("Lamp ") || drawn.name == "Flame" || !Is("body") && !Under(drawn.transform)) drawn.forceRenderingOff = true;
                    if (Is("ghost")) SoloGhost.SeeThrough(kart);
                    var times = order["times"].Select(time => (int)time).ToArray();
                    var views = order["views"].ToArray();
                    var strip = new Texture2D(size * times.Length, size * views.Length, TextureFormat.RGB24, false);
                    Vector3 place = Vector3.zero;
                    float turn = 0, speed = Of("speed");
                    int passed = 0, begin = 0;
                    for (int column = 0; column < times.Length; column++)
                    {
                        for (; passed < times[column];)
                        {
                            passed += 16;
                            turn -= Of("yaw") * Step;  // the packs' frame is mirrored
                            var facing = Quaternion.Euler(0, turn * Mathf.Rad2Deg, 0);
                            place += facing * Vector3.forward * (speed * Step);
                            foreach (var change in order["boost"] ?? new JArray()) if ((int)change[0] <= passed) begin = (int)change[1];
                            if (Of("launch") > 0 && passed >= Of("launch")) kart.Count(2);
                            if (Of("goes") > 0 && passed >= Of("goes")) kart.Count(1);
                            if (Of("finishMotion") > 0 && passed >= 1000) kart.Celebrate(Of("finishMotion") == 12);
                            var state = new KartState { position = place, forward = facing * Vector3.forward, right = facing * Vector3.right, up = Vector3.up, visualScale = Vector3.one, motorcycleType = bike,
                                wheelCompression = Vector4.one * 0.5f, forwardSpeed = speed, physicsState = begin };
                            kart.Show(state, 0, Step);
                            alone?.Show(default, Step);
                        }
                        await Awaitable.NextFrameAsync();  // skins are bent once per frame
                        for (int line = 0; line < views.Length; line++)
                        {
                            Vector3 Point(string key) => kart.transform.TransformPoint(new Vector3(-(float)views[line][key][0], (float)views[line][key][1], (float)views[line][key][2]));
                            camera.fieldOfView = (float)views[line]["fov"];
                            camera.transform.position = Point("from");
                            camera.transform.LookAt(Point("at"));
                            if (Is("race"))
                            {
                                kart.Arrange(camera.transform);
                                UnityEngine.Rendering.SortingGroup.UpdateAllSortingGroups();  // in the game Unity does this once a frame, after all scripts
                            }
                            else if (order["page"] != null) kart.Leave(false);
                            camera.Render();
                            RenderTexture.active = target;
                            if (order["page"] != null) Lay(target, laid, ground);
                            strip.ReadPixels(new Rect(0, 0, size, size), column * size, (views.Length - 1 - line) * size, false);
                            RenderTexture.active = null;
                        }
                    }
                    File.WriteAllBytes(path, strip.EncodeToPNG());
                    UnityEngine.Object.Destroy(strip);
                    alone?.Dispose();
                }
                catch (Exception error) { Debug.LogWarning($"Dev wear: {name}: {error}"); }
                if (kart) UnityEngine.Object.Destroy(kart.gameObject);
                if (++done % 100 == 0) Debug.Log($"Dev wear: {done} after {Time.realtimeSinceStartup - begun:0} s");
                await Awaitable.NextFrameAsync();
            }
            Debug.Log($"Dev wear: all {done} after {Time.realtimeSinceStartup - begun:0} s");
        }

        /// <summary>As a page shows it.</summary>
        static void Lay(Texture picture, RenderTexture page, Color ground)
        {
            RenderTexture.active = page;
            GL.Clear(false, true, ground);
            KartStage.Laid.mainTexture = picture;
            KartStage.Laid.SetPass(0);
            GL.PushMatrix();
            GL.LoadOrtho();
            GL.Begin(GL.QUADS);
            GL.Color(Color.white);
            foreach (var corner in new Vector2[] { new(0, 0), new(0, 1), new(1, 1), new(1, 0) }) { GL.TexCoord(corner); GL.Vertex(corner); }
            GL.End();
            GL.PopMatrix();
        }

        static bool Under(Transform node)
        {
            for (; node; node = node.parent) if (node.name is "Rider" or "Balloon" or "Pet") return true;
            return false;
        }
    }
}
#endif
