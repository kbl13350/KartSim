using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// The web client's screen while it starts (ui/startup-loading-skin.ts): the picture of these days with two bars, one for the
    /// whole start and one for the file that is read.
    /// </summary>
    sealed class Startup : MonoBehaviour
    {
        const float Left = 440, Width = 720;

        /// <summary>
        /// A font of the page's list, by the system's names for it. On a Mac that is PingFang, which Unity cannot read: Hiragino's
        /// signs and Helvetica's letters stand for it, as full as the browser draws `light` and `dark` words and in the widths of
        /// PingFang's (in thousandths, from the blank to ~, then the dash).
        /// </summary>
        sealed class Face
        {
            public string[] here, mac;
            /// <summary>Where the browser has the letters of Korea from.</summary>
            public string[] korean = Array.Empty<string>();
            public short[] widths;
            public float light, dark;
            /// <summary>A weight between Hiragino's two.</summary>
            public bool between;
            readonly Material[] inks = new Material[2];
            Font font;
            public bool Mac { get; private set; }
            public Font Font
            {
                get
                {
                    if (font) return font;
                    var known = Font.GetOSInstalledFontNames();
                    Mac = !here.Any(known.Contains) && mac != null && mac.All(known.Contains);
                    return font = Mac ? Font.CreateDynamicFontFromOSFont(mac.Concat(korean).Where(known.Contains).ToArray(), 18) : here.FirstOrDefault(known.Contains) is { } name ? Font.CreateDynamicFontFromOSFont(name, 18) : UiKit.Font;
                }
            }
            public Material Ink(bool bright)
            {
                ref var ink = ref inks[bright ? 1 : 0];
                if (!ink) (ink = new Material(WebInk.Material)).SetFloat("_Full", bright ? light : dark);
                return ink;
            }
        }

        static readonly short[]
            regular =
            {
                333, 333, 427, 600, 600, 970, 726, 244, 333, 333, 506, 605, 264, 605, 264, 500, 600, 401, 600, 600, 600, 600, 600, 547, 600, 600, 264, 264, 605, 605, 605, 537,
                858, 657, 677, 728, 706, 637, 577, 748, 720, 237, 517, 690, 588, 882, 719, 767, 642, 767, 676, 632, 619, 714, 639, 930, 637, 662, 624, 333, 500, 333, 518, 500,
                333, 559, 586, 547, 586, 555, 373, 591, 556, 256, 267, 529, 235, 855, 559, 586, 586, 586, 365, 505, 355, 560, 482, 755, 509, 496, 487, 333, 195, 333, 500,
                824,
            },
            semibold =
            {
                333, 333, 488, 600, 600, 996, 751, 281, 333, 333, 516, 605, 275, 605, 275, 500, 600, 410, 600, 600, 600, 600, 600, 553, 600, 600, 275, 275, 605, 605, 605, 558,
                866, 679, 690, 732, 720, 642, 582, 756, 736, 257, 538, 714, 592, 903, 732, 775, 655, 775, 697, 651, 615, 734, 659, 953, 664, 691, 639, 333, 500, 333, 545, 500,
                333, 572, 602, 561, 602, 567, 378, 602, 577, 275, 276, 553, 254, 884, 581, 600, 602, 602, 374, 525, 362, 582, 506, 777, 537, 526, 506, 333, 214, 333, 500,
                824,
            };
        static readonly Face
            thin = new() { here = new[] { "Microsoft YaHei UI", "Microsoft YaHei" }, mac = new[] { "Helvetica Neue", "Hiragino Sans GB" }, widths = regular, light = 1.8f, dark = 1.4f },
            medium = new() { here = thin.here, mac = thin.mac, widths = regular, light = 1.6f, dark = 1.35f, between = true },
            thick = new() { here = new[] { "Microsoft YaHei UI Bold", "Microsoft YaHei Bold" }, mac = new[] { "Helvetica Neue Bold", "Hiragino Sans GB Bold" }, korean = new[] { "Apple SD Gothic Neo" }, widths = semibold, light = 1.35f, dark = 1.15f },
            latin = new() { here = new[] { "Arial Bold" } };
        /// <summary>The browser's own bold letters, for what the web client writes in no font of the game's; how far one reaches, NaN when only Unity knows.</summary>
        public static Font Bold => thick.Font;
        public static float Reach(char letter, int size) => thick.Mac && letter is >= ' ' and <= '~' ? semibold[letter - ' '] / 1000f * size : float.NaN;

        Text title, percent, file, filePercent;
        RunningBar whole, one;
        DriftLoading course;
        RectTransform column;
        float higher;
        /// <summary>1600 x 900 in the middle, for the windows over it.</summary>
        public RectTransform Stage { get; private set; }

        /// <summary>It fills the whole window, also where the pages have black bars beside them.</summary>
        public static Startup Create(Component on)
        {
            var mine = UiKit.Stretch("Start", on.GetComponentInParent<Canvas>().rootCanvas.transform).gameObject.AddComponent<Startup>();
            mine.Build();
            return mine;
        }

        void Build()
        {
            var picture = WebUi.Draw(transform, SeasonArt.Loading, 0, 0, 1600, 900, false);
            picture.raycastTarget = true;
            WebUi.Middle(picture.rectTransform);
            var cover = picture.gameObject.AddComponent<AspectRatioFitter>();
            (cover.aspectRatio, cover.aspectMode) = (16 / 9f, AspectRatioFitter.AspectMode.EnvelopeParent);
            var shade = UiKit.Stretch("Shade", transform);
            shade.anchorMax = new Vector2(1, 0.42f);
            UiKit.Shape(shade, WebUi.Hex(0x061022, 0), WebUi.Hex(0x061022, 0.92f));
            // Its last line stands 7% above the lower edge of any window.
            column = UiKit.At("Column", transform, UiKit.Center, Vector2.zero, new Vector2(1600, 900));
            column.anchorMin = column.anchorMax = column.pivot = new Vector2(0.5f, 0.07f);
            // Keep the interactive login and language sheet above the course.
            Stage = UiKit.At("Stage", transform, UiKit.Center, Vector2.zero, new Vector2(1600, 900));
            title = Line(thick, 737, 18, Color.white, TextAnchor.MiddleLeft, 3);
            percent = Line(latin, 737, 22, WebUi.Hex(0xffd84a), TextAnchor.MiddleRight, 3);
            WebUi.Draw(column, "entry/bar", Left - 2, 750, Width + 4, 14);
            whole = Bar(752, 10, 0.35f, (0, WebUi.Hex(0x2f9bff)), (0.55f, WebUi.Hex(0x5fd0ff)), (1, WebUi.Hex(0xffd84a)));
            file = Line(medium, 789, 14, new Color(1, 1, 1, 0.9f), TextAnchor.MiddleLeft, 2);
            filePercent = Line(latin, 789, 15, WebUi.Hex(0x5fd0ff), TextAnchor.MiddleRight, 2);
            WebUi.Draw(column, "entry/bar-small", Left - 2, 801, Width + 4, 10);
            one = Bar(803, 6, 0.2f, (0, WebUi.Hex(0x00c6ff)), (1, WebUi.Hex(0x0072ff)));
            Line(thin, 833, 13, new Color(1, 1, 1, 0.72f), TextAnchor.MiddleCenter, 0).text = "首次进入需要下载游戏资源，请耐心等待";
            Read(null, 0, 0);
            Content.Reading += Read;
        }

        void OnDestroy() => Content.Reading -= Read;

        /// <summary>What a browser calls a pixel: more of them on a fine display, but not in a small window there, where things would fill the page.</summary>
        internal static float Point
        {
            get
            {
                float fine = Application.platform == RuntimePlatform.WindowsPlayer ? Screen.dpi / 96 : Mathf.Round(Screen.dpi / 110);
                return Mathf.Max(1, Mathf.Min(fine, Mathf.Min(Screen.width / 1600f, Screen.height / 900f)));
            }
        }

        /// <summary>The words and bars do not grow with the window.</summary>
        void LateUpdate()
        {
            float size = Point / transform.lossyScale.y;
            (column.localScale, column.anchoredPosition) = (Vector3.one * size, new Vector2(0, higher * size));
        }

        /// <summary>Words in the system's font by their base line, as the web client writes until its own is there.</summary>
        public static Text Word(Transform parent, string text, float x, float line, float px, Color color, TextAnchor anchor, bool heavy = false, float wide = 900) => Word(parent, heavy ? thick : thin, text, x, line, px, color, anchor, wide);

        static Text Word(Transform parent, Face face, string text, float x, float line, float px, Color color, TextAnchor anchor, float wide = 900)
        {
            var font = face.Font;
            float left = anchor == TextAnchor.MiddleCenter ? x - wide / 2 : anchor == TextAnchor.MiddleRight ? x - wide : x;
            var word = WebUi.Say(parent, text, left, line - px * 1.4f, wide, px * 2, px, 0xffffff, anchor, font == UiKit.Font && face != thin && face != medium);
            (word.font, word.color) = (font, color);
            ((GameLabel)word).Refresh();
            if (face.Mac)
            {
                word.material = face.Ink(color.grayscale > 0.5f);
                word.gameObject.AddComponent<Spaced>().own = face.widths;
            }
            word.gameObject.AddComponent<Footed>().line = px * 1.4f;
            if (!face.Mac || !face.between) return word;
            var again = word.gameObject.AddComponent<Shadow>();
            (again.effectColor, again.effectDistance) = (color, new Vector2(0.35f, 0));
            return word;
        }

        Text Line(Face font, float line, float px, Color color, TextAnchor anchor, float shadow)
        {
            var text = Word(column, font, "", anchor == TextAnchor.MiddleLeft ? Left : anchor == TextAnchor.MiddleRight ? Left + Width : Left + Width / 2, line, px, color, anchor);
            if (shadow == 0) return text.Sharp();
            var shade = text.gameObject.AddComponent<Shadow>();
            (shade.effectColor, shade.effectDistance) = (new Color(0, 0, 0, 0.5f), new Vector2(0, -shadow / 2));
            return text.Sharp();
        }

        RunningBar Bar(float y, float height, float seconds, params (float, Color)[] colors)
        {
            var bar = WebUi.Box("Fill", column, Left, y, Width, height).gameObject.AddComponent<RunningBar>();
            (bar.colors, bar.seconds, bar.raycastTarget) = (colors, seconds, false);
            return bar;
        }

        public void Reach(string text, float done)
        {
            (title.text, percent.text) = (text, $"{Mathf.FloorToInt(done)}%");
            whole.Run(done / 100);
            if (done >= 50 && done < 100 && !course)
                course = DriftLoading.Attach(WebUi.Box("Loading course", column, 440, 551, 720, 166), true);
            if (course) course.Set(null, done / 100);
        }

        public void Finish()
        {
            Reach("加载完成", 100);
            Read(null, 0, 0);
            Content.Reading -= Read;
            DesktopMenus.Fade((RectTransform)transform);
        }

        void Read(string name, long done, long all)
        {
            float share = all > 0 ? Mathf.Clamp01((float)done / all) : 0;
            file.text = name == null ? "当前下载：暂无" : $"当前下载：{name} ({Size(done)} / {Size(all)})";
            filePercent.text = $"{Mathf.FloorToInt(share * 100)}%";
            one.Run(share);
        }

        internal static string Size(long bytes) => bytes < 1024 ? $"{bytes} B" : bytes < 1048576 ? $"{bytes / 1024.0:0.0} KB" : $"{bytes / 1048576.0:0.0} MB";

        /// <summary>It cannot go on: the bars stand still in red, the reason comes below them.</summary>
        public void Fail(string text)
        {
            whole.Stop(); one.Stop();
            higher = 28;
            var word = Line(thin, 860, 12, WebUi.Hex(0xff8b84), TextAnchor.MiddleCenter, 0);
            word.text = text;
        }
    }

    /// <summary>Puts the letters on a base line, `line` below the upper edge: what Unity knows of a system font's height does not tell where they stand.</summary>
    sealed class Footed : BaseMeshEffect
    {
        public float line;

        public override void ModifyMesh(VertexHelper helper)
        {
            if (!IsActive() || !TryGetComponent<Text>(out var text) || helper.currentVertCount < 4) return;
            char first = text.text.FirstOrDefault(one => !char.IsWhiteSpace(one));
            int size = Mathf.FloorToInt(text.fontSize * text.pixelsPerUnit + 0.001f);
            if (!text.font.GetCharacterInfo(first, out var letter, size, text.fontStyle)) return;
            UIVertex vertex = default;
            float low = float.MaxValue;
            for (int i = 0; i < 4; i++) { helper.PopulateUIVertex(ref vertex, i); low = Mathf.Min(low, vertex.position.y); }
            float up = text.rectTransform.rect.yMax - line - (low - letter.minY * (float)text.fontSize / size);
            for (int i = 0; i < helper.currentVertCount; i++)
            {
                helper.PopulateUIVertex(ref vertex, i);
                vertex.position.y += up;
                helper.SetUIVertex(vertex, i);
            }
        }
    }

    /// <summary>
    /// For a word that keeps its size whatever the window's is (see Startup.Point): Unity draws letters for the window's scale, and they
    /// were soft at another one. So they are set as large as makes them right there, shrunk by as much, and stand on a whole pixel.
    /// </summary>
    [DefaultExecutionOrder(100)]  // after what they stand on has its place
    sealed class SharpWord : MonoBehaviour
    {
        Text text;
        Footed foot;
        Shadow[] shades;
        Vector2[] ways;
        Vector2 size, place;
        float px, line;
        (int, int, float) known;

        void Awake()
        {
            (text, foot, shades) = (GetComponent<Text>(), GetComponent<Footed>(), GetComponents<Shadow>());
            (px, line, size, place, ways) = (text.fontSize, foot.line, text.rectTransform.sizeDelta, text.rectTransform.anchoredPosition, shades.Select(shade => shade.effectDistance).ToArray());
        }

        void LateUpdate()
        {
            float point = Startup.Point;
            var now = (Screen.width, Screen.height, text.pixelsPerUnit);
            if (now == known) return;
            known = now;
            text.fontSize = Mathf.CeilToInt(px * point / text.pixelsPerUnit - 0.01f);
            float more = text.fontSize / px;
            var rect = text.rectTransform;
            (rect.localScale, rect.sizeDelta, rect.anchoredPosition, foot.line) = (Vector3.one / more, size * more, place, line * more);
            for (int i = 0; i < shades.Length; i++) shades[i].effectDistance = ways[i] * more;
            float stands = rect.position.y - line * point;
            rect.position += Vector3.up * (Mathf.Round(stands) - stands);
        }
    }

    static class SharpWords
    {
        /// <summary>After everything else about the word is set.</summary>
        public static Text Sharp(this Text text) { text.gameObject.AddComponent<SharpWord>(); return text; }
    }

    /// <summary>
    /// A bar with round ends that runs to its new share as the browser moves it. A light passes over it from one length before
    /// it to one behind it, as far as the track goes.
    /// </summary>
    sealed class RunningBar : MaskableGraphic
    {
        const float Pass = 1.6f;
        public (float at, Color color)[] colors;
        public float seconds;
        float from, to, since;
        bool still;

        float Share => Mathf.LerpUnclamped(from, to, Curve((Time.unscaledTime - since) / seconds, 0.25f, 0.1f, 0.25f, 1));

        public void Run(float share)
        {
            if (share == to) return;
            (from, to, since) = (Share, share, Time.unscaledTime);
        }

        public void Stop() => (still, colors) = (true, new[] { (0f, WebUi.Hex(0xff6b63)), (1f, WebUi.Hex(0xff6b63)) });

        void Update() => SetVerticesDirty();

        /// <summary>The style sheets' cubic-bezier.</summary>
        internal static float Curve(float t, float x1, float y1, float x2, float y2)
        {
            if (t <= 0 || t >= 1) return Mathf.Clamp01(t);
            static float At(float s, float a, float b) => 3 * (1 - s) * (1 - s) * s * a + 3 * (1 - s) * s * s * b + s * s * s;
            float low = 0, high = 1;
            for (int i = 0; i < 20; i++) { float middle = (low + high) / 2; if (At(middle, x1, x2) < t) low = middle; else high = middle; }
            return At(low, y1, y2);
        }

        Color Along(float share)
        {
            int next = Mathf.Max(1, Array.FindIndex(colors, stop => stop.at >= share));
            return Color.Lerp(colors[next - 1].color, colors[next].color, Mathf.InverseLerp(colors[next - 1].at, colors[next].at, share));
        }

        protected override void OnPopulateMesh(VertexHelper helper)
        {
            helper.Clear();
            var all = rectTransform.rect;
            float width = all.width * Mathf.Clamp01(Share);
            if (colors == null || width < 0.5f) return;
            Fill(helper, all, width, x => Along(x / width));
            if (still) return;
            float light = width * (2 * Curve(Time.unscaledTime % Pass / Pass, 0.42f, 0, 0.58f, 1) - 1);
            Fill(helper, all, all.width, x => new Color(1, 1, 1, 0.55f * Mathf.Max(0, 1 - Mathf.Abs(2 * (x - light) / width - 1))));
        }

        /// <summary>Upright strips under the curve of the ends, soft by half a pixel at the rim.</summary>
        static void Fill(VertexHelper helper, Rect all, float width, Func<float, Color> tint)
        {
            const int Round = 8, Straight = 48;
            float radius = Mathf.Min(width, all.height) / 2;
            int first = helper.currentVertCount;
            for (int i = 0; i <= 2 * Round + Straight; i++)
            {
                float x = i <= Round ? radius * (1 - Mathf.Cos(i * Mathf.PI / 2 / Round))
                    : i >= Round + Straight ? width - radius * (1 - Mathf.Cos((2 * Round + Straight - i) * Mathf.PI / 2 / Round))
                    : Mathf.Lerp(radius, width - radius, (float)(i - Round) / Straight);
                float end = Mathf.Max(0, radius - Mathf.Min(x, width - x)), half = all.height / 2 - radius + Mathf.Sqrt(Mathf.Max(0, radius * radius - end * end));
                Color inside = tint(x), rim = new(inside.r, inside.g, inside.b, 0);
                float inner = Mathf.Max(0, half - 0.5f);
                foreach (var (y, color) in new[] { (half + 0.5f, rim), (inner, inside), (-inner, inside), (-half - 0.5f, rim) })
                    helper.AddVert(new Vector2(all.xMin + x, all.center.y + y), color, Vector2.zero);
                if (i == 0) continue;
                for (int row = 0; row < 3; row++)
                {
                    int at = first + (i - 1) * 4 + row;
                    helper.AddTriangle(at, at + 4, at + 5);
                    helper.AddTriangle(at, at + 5, at + 1);
                }
            }
        }
    }
}
