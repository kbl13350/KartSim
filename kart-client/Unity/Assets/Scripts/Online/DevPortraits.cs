#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.Networking;

namespace KartClient
{
    /// <summary>
    /// Development builds only: draws karts for tests/kart_look.py, which compares them with the web client's.
    /// KartClient -dev-portraits http://127.0.0.1:port   GET /next tells what to draw, /shot/&lt;id&gt;/&lt;n&gt; takes the raw pictures.
    /// </summary>
    static class DevPortraits
    {
#pragma warning disable 0649
        [Serializable] class Frame { public float[] position, target; public float fov, open; }
        [Serializable] class Order { public string id, pack; public int size, paint, back; public int around; public bool drive; public Frame[] frames; }
#pragma warning restore 0649
        const float Step = 0.016f;

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static async void Run()
        {
            var arguments = Environment.GetCommandLineArgs();
            int at = Array.IndexOf(arguments, "-dev-portraits");
            if (at < 0) return;
            string address = arguments[at + 1];
            Application.runInBackground = true;
            QualitySettings.vSyncCount = 0;
            foreach (var game in UnityEngine.Object.FindObjectsByType<RaceGame>(FindObjectsInactive.Include)) UnityEngine.Object.DestroyImmediate(game.gameObject);
            await Content.Open();
            var view = new GameObject("Portrait camera").AddComponent<Camera>();
            view.enabled = false;
            view.clearFlags = CameraClearFlags.SolidColor;
            view.nearClipPlane = 0.3f;
            view.farClipPlane = 100;
            view.allowHDR = view.allowMSAA = false;
            Texture2D copy = null;
            RenderTexture target = null;
            while (true)
            {
                using var next = UnityWebRequest.Get(address + "/next");
                await next.SendWebRequest();
                if (next.result != UnityWebRequest.Result.Success || next.downloadHandler.text.Length == 0) break;
                var order = JsonUtility.FromJson<Order>(next.downloadHandler.text);
                if (!target || target.width != order.size)
                {
                    target = new RenderTexture(order.size, order.size, 24, RenderTextureFormat.ARGB32) { antiAliasing = 1 };
                    copy = new Texture2D(order.size, order.size, TextureFormat.RGBA32, false);
                    view.targetTexture = target;
                }
                view.backgroundColor = new Color32((byte)(order.back >> 16), (byte)(order.back >> 8), (byte)order.back, 255);
                KartView kart = null;
                string problem = null;
                try
                {
                    kart = KartView.Create(new GamePack(new PackData(File.ReadAllBytes(order.pack)), Content.Paint(order.paint)), null);
                    kart.transform.SetPositionAndRotation(Vector3.zero, Quaternion.identity);
                    kart.Around.Forward = kart.Around.Reverse = order.around == 1;
                    kart.Around.Running = order.around == 2;
                    float moment = -1;
                    for (int shot = 0; shot < order.frames.Length; shot++)
                    {
                        var frame = order.frames[shot];
                        if (frame.open != moment)
                        {
                            kart.ResetPose();
                            var state = new KartState { forward = Vector3.forward, up = Vector3.up, right = Vector3.right, visualScale = Vector3.one,
                                wheelCompression = Vector4.one * 0.5f, grounded = 1, physicsState = frame.open > 0 ? 3 : 0 };
                            if (order.drive) (state.wheelCompression, state.steering, state.velocity, state.speedKmh) = (new Vector4(0.58f, 0.45f, 0.42f, 0.75f), 0.1f, new Vector3(0, 0, 10), 36);
                            kart.Show(state, 0, 0);
                            for (float time = 0; time < (order.drive ? 0.5f : frame.open) - 1e-4f; time += Step) kart.Show(state, 0, Step);
                            moment = frame.open;
                        }
                        // Effects hang beside the model, only the lamps in it.
                        foreach (Transform part in kart.transform) if (part.name != "Model" && part.name != order.around switch { 1 => "Shadow", 2 => "Smoke", _ => "" }) part.gameObject.SetActive(false);
                        if (order.around != 1) foreach (var part in kart.GetComponentsInChildren<MeshRenderer>()) if (part.name.StartsWith("Lamp ")) part.enabled = false;
                        Vector3 eye = new(-frame.position[0], frame.position[1], frame.position[2]), look = new(-frame.target[0], frame.target[1], frame.target[2]);
                        view.fieldOfView = frame.fov;
                        view.transform.SetPositionAndRotation(eye, Quaternion.LookRotation(look - eye, Vector3.up));
                        view.Render();
                        RenderTexture.active = target;
                        copy.ReadPixels(new Rect(0, 0, order.size, order.size), 0, 0, false);
                        RenderTexture.active = null;
                        await Send($"{address}/shot/{order.id}/{shot}", copy.GetRawTextureData());
                    }
                }
                catch (Exception error) { problem = error.ToString(); }
                await Send($"{address}/{(problem == null ? "ready" : "failed")}/{order.id}", System.Text.Encoding.UTF8.GetBytes(problem ?? "ok"));
                if (kart) UnityEngine.Object.DestroyImmediate(kart.gameObject);
            }
            Application.Quit();
        }

        static async Awaitable Send(string address, byte[] body)
        {
            using var request = new UnityWebRequest(address, "POST") { uploadHandler = new UploadHandlerRaw(body), downloadHandler = new DownloadHandlerBuffer() };
            await request.SendWebRequest();
        }
    }
}
#endif
