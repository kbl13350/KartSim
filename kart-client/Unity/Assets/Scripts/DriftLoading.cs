using System;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.DriftEffects;

namespace KartClient
{
    // This entire screen belongs to Kart.Game. The original launcher has none of
    // these types or pictures, and runs the game only after verifying its files.
    internal sealed class DriftLoading : MonoBehaviour
    {
        static readonly string[] Names = { "Kart", "Circuit", "Racer", "Wordmark" };
        static readonly Color Navy = new Color32(4, 13, 46, 255);
        static readonly Color Ice = new Color32(74, 230, 255, 255);
        static readonly Color Gold = new Color32(255, 220, 46, 255);
        static byte[][] pictures;
        static bool reported;
        internal static bool Starting { get; set; } = true;
        readonly DriftTrack track = new();
        RectTransform canvas, viewport;
        RawImage kart, circuit, racer, logo;
        Text status, detail, percent;
        DriftEffects road, front;
        float time, boost, halfWidth, bottom, left, right, target, lastRead;
        bool small, intro;
        int lastPercent = -1;
        long size, total, shown = -1, shownTotal;
        string lastStatus;

        internal static async Awaitable Prepare()
        {
            if (pictures != null) return;
            try
            {
                // All entries are in the signed start set. Do not initiate an
                // extra network request or touch the player's previous cache.
                var bytes = new byte[Names.Length][];
                for (int i = 0; i < Names.Length; ++i)
                {
                    string file = "drift/" + Names[i] + ".png";
                    if (!KartBase.Files.Here(file)) return;
                    bytes[i] = await GamePack.Read(file);
                }
                pictures = bytes;
            }
            catch (Exception ex) { Debug.LogWarning("Drift artwork: " + ex.Message); }
        }

        // Start above the non-interactive final frame of the old launcher, never
        // above its download confirmation, retry button, or failure message.
        internal static DriftLoading Launch(Transform game)
        {
            if (pictures == null) return null;
            var root = new GameObject("Drift intro", typeof(Canvas));
            root.transform.SetParent(game, false);
            var overlay = root.GetComponent<Canvas>();
            overlay.renderMode = RenderMode.ScreenSpaceOverlay;
            overlay.sortingOrder = 32001;
            var intro = Attach(root.transform);
            if (!intro) { Destroy(root); return null; }
            intro.intro = true;
            intro.Set(Local("正在读取资源目录", "Loading catalog", "리소스 목록 로딩 중"), .14f);
            return intro;
        }

        internal static string Local(string zh, string en, string ko) =>
            GameLanguage.Index == 1 ? en : GameLanguage.Index == 2 ? ko : zh;

        internal void CloseIntro()
        {
            if (!intro) return;
            var root = transform.parent.gameObject;
            root.SetActive(false);
            Destroy(root);
        }

        internal static DriftLoading Attach(Transform parent, bool compact = false)
        {
            if (pictures == null) return null;
            var host = UiKit.Stretch("Drift", parent);
            try
            {
                var view = host.gameObject.AddComponent<DriftLoading>();
                view.Build(host, compact);
                return view;
            }
            catch (Exception ex)
            {
                host.gameObject.SetActive(false);
                Destroy(host.gameObject);
                Debug.LogWarning("Drift display: " + ex.Message);
                return null;
            }
        }

        void Build(RectTransform host, bool compact)
        {
            viewport = host;
            small = compact;
            canvas = UiKit.At("Course", host, UiKit.Center, Vector2.zero, new Vector2(1440, 810));
            if (!small)
            {
                circuit = Picture(1);
                road = Layer("Speed", DrawRoad);
                racer = Picture(2);
                logo = Picture(3);
            }
            front = Layer("Drift", small ? DrawMini : DrawFront);
            kart = Picture(0);
            if (!small)
            {
                status = Label("Status", 31, TextAnchor.MiddleLeft, Color.white);
                detail = Label("Bytes", 23, TextAnchor.MiddleRight, new Color32(178, 220, 255, 255));
                percent = Label("Progress", 50, TextAnchor.MiddleRight, Gold);
                percent.fontStyle = FontStyle.BoldAndItalic;
                Content.Reading += Reading;
            }
            Layout(0);
        }

        RawImage Picture(int i)
        {
            var raw = UiKit.At(Names[i], canvas, UiKit.Center, Vector2.zero, Vector2.zero).gameObject.AddComponent<RawImage>();
            raw.raycastTarget = false;
            var image = new Texture2D(2, 2, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp };
            raw.texture = image;
            if (!image.LoadImage(pictures[i], true)) { Destroy(image); throw new InvalidOperationException(Names[i]); }
            return raw;
        }

        DriftEffects Layer(string name, Action<DriftEffects> paint)
        {
            var fx = UiKit.Stretch(name, canvas).gameObject.AddComponent<DriftEffects>();
            fx.raycastTarget = false;
            fx.Paint = paint;
            return fx;
        }

        Text Label(string name, int size, TextAnchor anchor, Color color)
        {
            var text = UiKit.At(name, canvas, UiKit.Center, Vector2.zero, Vector2.zero).gameObject.AddComponent<Text>();
            text.raycastTarget = false;
            text.font = UiKit.Font;
            text.fontSize = size;
            text.alignment = anchor;
            text.color = color;
            text.supportRichText = false;
            text.resizeTextForBestFit = true;
            text.resizeTextMinSize = 16;
            text.resizeTextMaxSize = size;
            return text;
        }

        void OnDisable() => Content.Reading -= Reading;

        void OnDestroy()
        {
            Release(kart);
            Release(circuit);
            Release(racer);
            Release(logo);
        }

        static void Release(RawImage image)
        {
            if (image && image.texture) Destroy(image.texture);
        }

        void Reading(string name, long received, long bytes)
        {
            if (bytes <= 0 || received <= 0) return;
            lastRead = Time.unscaledTime;
            size = Math.Min(received, bytes);
            total = bytes;
        }

        internal void Set(string message, float done)
        {
            target = Mathf.Clamp01(done);
            if (small || lastStatus == message) return;
            lastStatus = message;
            status.text = string.IsNullOrEmpty(message) ? Local("正在准备赛道", "Preparing track", "트랙 준비 중") : GameLanguage.Translate(message);
        }

        internal async Awaitable FinishIntro()
        {
            Set(Local("正在进入游戏", "Entering game", "게임 시작 중"), 1);
            // Only the original base needs a visible hand-off when all files
            // are cached. Never delay login on slow starts, races or reconnects.
            float until = Time.realtimeSinceStartup + 1.25f;
            while (this && isActiveAndEnabled && track.Distance < 1 && time < 1.35f && Time.realtimeSinceStartup < until)
                await Awaitable.NextFrameAsync();
        }

        void LateUpdate()
        {
            float dt = Mathf.Min(Time.unscaledDeltaTime, .08f);
            time += dt;
            Layout(dt);
            if (intro && !reported && time > .05f)
            {
                reported = true;
                Debug.Log("Kart drift ready");
            }
        }

        static void Place(RectTransform rect, float x, float y, float w, float h)
        {
            rect.anchoredPosition = new Vector2(x, y);
            rect.sizeDelta = new Vector2(w, h);
        }

        void Layout(float dt)
        {
            Vector2 size = viewport.rect.size;
            if (size.x < 1 || size.y < 1) return;
            if (small)
            {
                float fit = Mathf.Min(size.x / 1000, size.y / 230);
                canvas.localScale = Vector3.one * fit;
                canvas.sizeDelta = new Vector2(1000, 230);
                track.Step(-448, 448, -25, target, dt, kart);
                front.SetVerticesDirty();
                return;
            }
            float scale = Mathf.Min(size.x / 1440, size.y / 810);
            canvas.localScale = Vector3.one * scale;
            size /= scale;
            canvas.sizeDelta = size;
            halfWidth = size.x * .5f;
            var safe = Screen.safeArea;
            float inset = Mathf.Max(safe.xMin, Screen.width - safe.xMax) * size.x / Mathf.Max(1, Screen.width);
            bottom = safe.yMin * size.y / Mathf.Max(1, Screen.height) - size.y * .5f;
            float cx = 0;
            float width = Mathf.Clamp((size.x - 2 * inset) * .84f, 880, 1520);
            left = -width * .5f;
            right = width * .5f;
            float stageHeight = Mathf.Max(1, size.y - (bottom + size.y * .5f) - 205);
            float mid = bottom + 205 + stageHeight * .5f;
            boost = Mathf.Pow(.5f + .5f * Mathf.Cos(time * 1.45f), 6);
            float pan = Mathf.Sin(time * .86f);
            float skyH = Mathf.Max(size.y, halfWidth) * (1.055f + .025f * boost);
            Place(circuit.rectTransform, 25 * pan, 5 * Mathf.Sin(time * 1.1f), skyH * 2, skyH);

            bool stacked = size.y > size.x * .91f;
            float w = Mathf.Min(width * .5f, stageHeight * .99f);
            float logoW = Mathf.Min(width * .49f, width * .96f - w);
            float carX = cx + width * .254f, titleX = cx - width * .27f;
            float titleY = mid + 8;
            if (stacked)
            {
                carX = titleX = cx;
                w = Mathf.Min(width * .88f, stageHeight * .76f);
                logoW = width * .73f;
                titleY += stageHeight * .31f;
                mid -= stageHeight * .14f;
            }
            float entry = Mathf.Exp(-time * 6);
            float drift = Mathf.Sin(1.45f * time);
            float bodyW = w * (1 + .067f * boost - .3f * entry);
            Place(racer.rectTransform, carX + 31 * drift - 40 * boost + 135 * entry,
                mid + 9 + 9 * pan + 1.4f * Mathf.Sin(time * 23) + 38 * entry, bodyW, bodyW * 1117 / 1408);
            racer.rectTransform.localRotation = Quaternion.Euler(0, 0, 2.8f * drift - 1.6f * boost);
            Place(logo.rectTransform, titleX - 80 * entry, titleY + 3 * pan, logoW, logoW / 3);
            logo.rectTransform.localRotation = Quaternion.Euler(0, 0, 4);


            track.Step(left, right, bottom + 149, target, dt, kart);
            Labels(width);
            road.SetVerticesDirty();
            front.SetVerticesDirty();
        }

        void Labels(float width)
        {
            int value = Mathf.FloorToInt(track.Distance * 100);
            if (lastPercent != value)
            {
                lastPercent = value;
                percent.text = value + "%";
            }
            bool active = total > 0 && Time.unscaledTime - lastRead < .65f;
            long rounded = active ? size * 10 / 1048576 : 0;
            if (rounded != shown || total != shownTotal || detail.enabled != active)
            {
                detail.enabled = active;
                shown = rounded;
                shownTotal = total;
                if (active) detail.text = $"{size / 1048576d:0.0} / {total / 1048576d:0.0} MB";
            }
            float y = bottom + 57;
            float w = width - (active ? 625 : 285);
            Place(status.rectTransform, left + 66 + w * .5f, y, w, 80);
            Place(detail.rectTransform, right - 375, y, 330, 62);
            Place(percent.rectTransform, right - 96, y, 192, 83);
        }

        void DrawMini(DriftEffects fx) => track.Draw(fx, time);

        static Vector2 OnArt(RawImage image, float u, float v)
        {
            var r = image.rectTransform;
            Vector2 local = r.rect.size * new Vector2(u - .5f, .5f - v);
            return r.anchoredPosition + (Vector2)(r.localRotation * local);
        }

        void DrawRoad(DriftEffects fx)
        {
            // Long reflections pass close to the camera, short ones skim the guard rail.
            float halfH = canvas.rect.height / 2;
            for (int i = 0; i < 34; ++i)
            {
                float depth = Mathf.Repeat(i * .618f, 1);
                float speed = .46f + depth * .89f;
                float x = Mathf.Repeat(time * speed + i * .739f, 1) * (2 * halfWidth + 580) - halfWidth - 80;
                float y = x * (.10f + depth * .06f) - halfH * (.05f + depth * .68f);
                var at = new Vector2(x, y);
                Color tint = i % 5 == 0 ? new Color32(255, 104, 156, 255) : Ice;
                fx.Ray(at, at - new Vector2(340, 46) * speed, 13 * speed, Fade(tint, .22f + .24f * boost));
                fx.Ray(at, at - new Vector2(220, 30) * speed, 2 * speed, Fade(Color.white, .58f));
            }
            Vector2 ground = OnArt(racer, .51f, .94f);
            float w = racer.rectTransform.rect.width;
            fx.Glow(ground, w * .65f, w * .14f, Color.black, .055f);
            fx.Glow(ground, w * .54f, w * .095f, Color.black, .055f);
            // The outer tyre throws a wider plume while the body rolls into the drift.
            Vector2 contact = OnArt(racer, .93f, .80f);
            for (int i = 0; i < 18; ++i)
            {
                float age = Mathf.Repeat(1.22f * time + i * .38f, 1);
                float size = 28 + 80 * age;
                Vector2 at = contact + new Vector2(250 * age, age * (76 + 26 * (i % 5)));
                fx.Glow(at, size * 1.6f, size, Fade(i % 2 == 0 ? Ice : Color.white, (1 - age) * (.48f - .34f * boost)));
            }
            Vector2 jet = OnArt(racer, .88f, .67f);
            fx.Glow(jet, 260, 92, Ice, .12f);
            for (int i = 0; i < 7; ++i)
            {
                float length = (154 + 210 * boost) * (1 + .23f * Mathf.Sin(time * 29 + i * 4));
                var at = jet + new Vector2(0, 8 * i);
                fx.Ray(at, at + new Vector2(length, length * .13f + i * 4), 29, i % 2 == 0 ? Ice : Color.white);
            }
        }

        void DrawFront(DriftEffects fx)
        {
            for (int i = 0; i < 2; ++i)
            {
                var light = i == 0 ? OnArt(racer, .44f, .83f) : OnArt(racer, .105f, .75f);
                fx.Glow(light, 102, 27, Fade(Ice, .5f), .1f);
                fx.Ray(light, light - new Vector2(180 + 110 * boost, 15), 5, Color.white);
                fx.Ray(light, light + new Vector2(92, 8), 3, Color.white);
            }
            for (int i = 0; i < 32; ++i)
            {
                float t = Mathf.Repeat(time * (1.48f + .15f * (i % 4)) + i * .618f, 1);
                var at = i % 3 == 0 ? OnArt(racer, .71f, .979f) : OnArt(racer, .95f, .823f);
                float lift = 35 + 15 * (i % 11);
                at += new Vector2(t * (260 + i * 5), t * (lift - 82 * t));
                fx.Glow(at, 14, 6, Fade(Gold, (1 - t) * .64f));
                fx.Ray(at, at - new Vector2(35, (lift - 164 * t) * .09f), 3.3f, Fade(Gold, 1 - t));
            }
            fx.Glint(OnArt(logo, .20f, .32f), Pulse(time) * 46, Ice);
            fx.Glint(OnArt(logo, .72f, .29f), Pulse(time - .52f) * 45, Gold);
            fx.Glint(OnArt(racer, .35f, .65f), Pulse(time - 1.72f) * 26, Gold);

            float low = -canvas.rect.height / 2;
            fx.Band(-halfWidth, low, 2 * halfWidth, bottom - low + 82, Navy, Fade(Navy, .94f));
            fx.Band(-halfWidth, bottom + 82, 2 * halfWidth, 186, Fade(Navy, .94f), Fade(Navy, 0));
            track.Draw(fx, time);

            for (int i = 0; i < 3; ++i)
            {
                float x = left + i * 16;
                float y = status.rectTransform.anchoredPosition.y;
                Color c = Fade(Ice, .63f + .37f * Mathf.Sin(8 * time - i * 1.4f));
                fx.Band(x, y - 11, 9, 11, c, c, 8);
                fx.Band(x + 8, y, 9, 11, c, c, -8);
            }
        }

        static float Pulse(float t) => Mathf.Pow(Mathf.Max(0, Mathf.Cos(t * 2)), 32);
    }
}
