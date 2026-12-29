using UnityEngine;
using UnityEngine.InputSystem;
using static KartBase.BootEffects;
using Text = UnityEngine.UI.Text;
using RawImage = UnityEngine.UI.RawImage;

namespace KartBase
{
    // Only base-package resources are available until the game has started.
    internal sealed class BootScreen
    {
        readonly RectTransform canvas;
        readonly RawImage circuit, racer, logo, kart;
        readonly BootEffects road, front;
        readonly Text status, detail, percent, button;
        readonly BootTrack track = new();
        static readonly Color Navy = new Color32(4, 13, 46, 255);
        static readonly Color Ice = new Color32(74, 230, 255, 255);
        static readonly Color Gold = new Color32(255, 220, 46, 255);
        float time, boost, hover, textLength;
        float halfWidth, bottom, left, right;
        int lastPercent = -1;
        long lastSize = -1, lastTotal;
        bool prompt;

        internal BootScreen(RectTransform parent, Font font)
        {
            canvas = parent;
            T Add<T>(string name) where T : UnityEngine.UI.Graphic
            {
                var obj = new GameObject(name, typeof(RectTransform), typeof(T));
                var graphic = obj.GetComponent<T>();
                graphic.rectTransform.SetParent(canvas, false);
                graphic.raycastTarget = false;
                return graphic;
            }
            RawImage Picture(string name)
            {
                var image = Add<RawImage>(name);
                image.texture = Resources.Load<Texture2D>("Boot/" + name);
                image.enabled = image.texture;
                return image;
            }
            BootEffects Effects(string name, System.Action<BootEffects> draw)
            {
                var layer = Add<BootEffects>(name);
                layer.rectTransform.anchorMin = Vector2.zero;
                layer.rectTransform.anchorMax = Vector2.one;
                layer.rectTransform.sizeDelta = Vector2.zero;
                layer.Paint = draw;
                return layer;
            }
            Text Label(string name, int size, TextAnchor alignment, Color color)
            {
                var label = Add<Text>(name);
                label.font = font;
                label.fontSize = size;
                label.color = color;
                label.alignment = alignment;
                label.supportRichText = false;
                return label;
            }

            circuit = Picture("Circuit");
            road = Effects("SpeedLines", DrawRoad);
            racer = Picture("Racer");
            logo = Picture("Wordmark");
            front = Effects("Drift", DrawFront);
            kart = Picture("Kart");
            status = Label("Status", 31, TextAnchor.MiddleLeft, Color.white);
            detail = Label("Transfer", 24, TextAnchor.MiddleLeft, new Color32(178, 220, 255, 255));
            percent = Label("Percent", 52, TextAnchor.MiddleRight, Gold);
            percent.fontStyle = FontStyle.BoldAndItalic;
            button = Label("Action", 32, TextAnchor.MiddleCenter, Navy);
        }

        internal void Unload()
        {
            // These textures are exclusive to the launcher. Don't retain them during races.
            Release(circuit);
            Release(racer);
            Release(logo);
            Release(kart);
            static void Release(RawImage image)
            {
                if (image && image.texture) Resources.UnloadAsset(image.texture);
            }
        }

        internal void Show(string message)
        {
            status.text = message;
            textLength = status.preferredWidth;
            prompt = false;
            button.text = "";
        }

        internal void Offer(string text)
        {
            prompt = true;
            button.text = text;
        }

        internal bool Contains(Vector2 point) => RectTransformUtility.RectangleContainsScreenPoint(button.rectTransform, point);

        static void Place(RectTransform rect, float x, float y, float w, float h)
        {
            rect.anchoredPosition = new Vector2(x, y);
            rect.sizeDelta = new Vector2(w, h);
        }

        internal void Tick(long received, long total)
        {
            float dt = Mathf.Min(Time.unscaledDeltaTime, .1f);
            time += dt;
            Vector2 size = canvas.rect.size;
            halfWidth = size.x * .5f;
            float units = size.x / Mathf.Max(Screen.width, 1);
            Rect safe = Screen.safeArea;
            bottom = safe.yMin * units - size.y * .5f;
            float cx = safe.center.x * units - halfWidth;
            float width = Mathf.Min(safe.width * units * .84f, 1520);
            left = cx - width * .5f;
            right = cx + width * .5f;

            // Track the outside of the corner, then push in as the kart boosts.
            float stageHeight = Mathf.Max(1, safe.height * units - 205);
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

            received = System.Math.Clamp(received, 0, total);
            track.Step(left, right, bottom + 149, received, total, dt, kart, prompt);
            UpdateLabels(width, received, total);
            bool over = prompt && Pointer.current != null && Contains(Pointer.current.position.ReadValue());
            hover = Mathf.MoveTowards(hover, over ? 1 : 0, dt * 8);
            road.SetVerticesDirty();
            front.SetVerticesDirty();
        }

        void UpdateLabels(float width, long received, long total)
        {
            int value = total == 0 ? -1 : received == total ? 100 : (int)(received * 100d / total);
            if (lastPercent != value)
            {
                lastPercent = value;
                percent.text = value < 0 ? "" : value + "%";
            }
            long size = (long)System.Math.Round(received * 10d / 1048576);
            if (size != lastSize || total != lastTotal)
            {
                lastSize = size;
                lastTotal = total;
                detail.text = total == 0 ? "" : $"{size / 10d:0.0} / {total / 1048576d:0.0} MB";
            }
            float y = bottom + (prompt ? 99 : 58);
            float textWidth = width - 70 - (prompt ? 360 : total > 0 ? 540 : 0);
            Place(status.rectTransform, left + 66 + textWidth * .5f, y, textWidth, 100);
            Place(detail.rectTransform, left + 66 + Mathf.Min(textWidth, textLength) + 205, y - 2, 360, 66);
            Place(percent.rectTransform, right - 97, y + 3, 190, 84);
            Place(button.rectTransform, right - 157, y, 314, 90);
        }

        static Vector2 OnArt(RawImage image, float u, float v)
        {
            var r = image.rectTransform;
            Vector2 local = r.rect.size * new Vector2(u - .5f, .5f - v);
            return r.anchoredPosition + (Vector2)(r.localRotation * local);
        }

        void DrawRoad(BootEffects fx)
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

        void DrawFront(BootEffects fx)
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
            if (prompt)
            {
                var at = button.rectTransform.anchoredPosition;
                fx.Band(at.x - 165, at.y - 48, 310, 90, new Color32(196, 72, 0, 255), Gold, 20);
                fx.Band(at.x - 165, at.y - 40, 310, 84, Color.Lerp(new Color32(255, 165, 7, 255), Gold, hover),
                    Color.Lerp(Gold, Color.white, hover * .72f), 20);
            }
            else track.Draw(fx, time);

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
