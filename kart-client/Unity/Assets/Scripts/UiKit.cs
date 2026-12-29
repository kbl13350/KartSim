using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>Building blocks of the interface, in the look of the mobile game. A `corner` is both the anchor and the pivot.</summary>
    static class UiKit
    {
        public static readonly Color
            Yellow = new(1, 0.85f, 0.27f), YellowDeep = new(1, 0.77f, 0.13f), Brown = new(0.54f, 0.28f, 0.05f), Gold = new(1, 0.82f, 0.25f),
            Navy = new(0.13f, 0.18f, 0.36f), NavyDeep = new(0.09f, 0.13f, 0.27f), Ink = new(0.2f, 0.25f, 0.45f),
            Sky = new(0.36f, 0.7f, 1), SkyDeep = new(0.24f, 0.56f, 0.97f), Pale = new(0.62f, 0.8f, 1),
            Paper = new(0.96f, 0.97f, 1), PaperDeep = new(0.84f, 0.88f, 0.97f),
            Cyan = new(0.25f, 0.95f, 0.95f), Soft = new(0.78f, 0.87f, 1, 0.85f);
        public static readonly Vector2 Center = new(0.5f, 0.5f), TopLeft = new(0, 1), TopRight = Vector2.one, BottomLeft = Vector2.zero,
            BottomRight = new(1, 0), Bottom = new(0.5f, 0);

        static Font font;

        /// <summary>The game's own font, from tools/export.py. Phones' system fonts lack Simplified Chinese characters Unity can draw.</summary>
        public static Font Font => font ? font : font = KartBase.Art.Load<Font>("GameFont") is { } own && own ? own : Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");

        /// <summary>A picture made by tools/touch_buttons.py, or null.</summary>
        public static Sprite Picture(string name)
        {
            var texture = LocaleArt.Touch(name);
            return texture ? Sprite.Create(texture, new Rect(0, 0, texture.width, texture.height), Center, 100, 0, SpriteMeshType.FullRect) : null;
        }

        public static RectTransform Stretch(string name, Transform parent)
        {
            var rect = new GameObject(name, typeof(RectTransform)).GetComponent<RectTransform>();
            rect.SetParent(parent, false);
            rect.anchorMin = Vector2.zero; rect.anchorMax = Vector2.one;
            rect.offsetMin = rect.offsetMax = Vector2.zero;
            return rect;
        }

        public static RectTransform At(string name, Transform parent, Vector2 corner, Vector2 position, Vector2 size)
        {
            var rect = Stretch(name, parent);
            rect.anchorMin = rect.anchorMax = rect.pivot = corner;
            rect.sizeDelta = size;
            rect.anchoredPosition = position;
            return rect;
        }

        public static Slant Shape(RectTransform rect, Color top, Color bottom, float slant = 0, float leftSlant = 0)
        {
            var shape = rect.gameObject.AddComponent<Slant>();
            shape.top = top; shape.bottom = bottom; shape.right = slant; shape.left = leftSlant;
            shape.raycastTarget = false;
            return shape;
        }

        public static Image Icon(string picture, Transform parent, Vector2 corner, Vector2 position, float size)
        {
            var image = At(picture, parent, corner, position, new Vector2(size, size)).gameObject.AddComponent<Image>();
            image.sprite = Picture(picture);
            image.enabled = image.sprite;
            image.raycastTarget = false;
            return image;
        }

        public static Text Label(string text, Transform parent, Vector2 corner, Vector2 position, Vector2 size, int fontSize, TextAnchor alignment,
            Color color, bool italic = false)
        {
            var label = At("Text", parent, corner, position, size).gameObject.AddComponent<GameLabel>();
            label.font = Font; label.text = text; label.fontSize = fontSize; label.alignment = alignment; label.color = color;
            label.fontStyle = italic ? FontStyle.BoldAndItalic : FontStyle.Bold; label.raycastTarget = false;
            label.horizontalOverflow = HorizontalWrapMode.Overflow; label.verticalOverflow = VerticalWrapMode.Overflow;
            return label;
        }

        public static Text Outlined(this Text text, Color color, float width = 2)
        {
            var outline = text.gameObject.AddComponent<Outline>();
            outline.effectColor = color;
            outline.effectDistance = new Vector2(width, -width);
            return text;
        }

        public static Slant Round(RectTransform rect, Color top, Color bottom, float radius = 8)
        {
            var shape = Shape(rect, top, bottom);
            shape.radius = radius;
            return shape;
        }

        /// <summary>A rounded plate with a border; the result is its inside.</summary>
        public static RectTransform Framed(RectTransform rect, Color border, Color top, Color bottom, float radius = 8, float width = 3)
        {
            Round(rect, border, border, radius);
            var inside = Stretch("Inside", rect);
            inside.offsetMin = new Vector2(width, width); inside.offsetMax = new Vector2(-width, -width);
            Round(inside, top, bottom, Mathf.Max(0, radius - width));
            return inside;
        }

        public static Pattern Cover(RectTransform parent, Pattern.Kind kind, float tile, Color color, Pattern.Fade fade = Pattern.Fade.None, float skew = 0, float inset = 0)
        {
            var rect = Stretch(kind.ToString(), parent);
            rect.offsetMin = new Vector2(inset, inset); rect.offsetMax = new Vector2(-inset, -inset);
            var pattern = rect.gameObject.AddComponent<Pattern>();
            pattern.kind = kind; pattern.tile = tile; pattern.color = color; pattern.fade = fade; pattern.skew = skew;
            pattern.raycastTarget = false;
            return pattern;
        }

        public enum Look { Main, Second, Off }

        /// <summary>A button of the mobile game: yellow with stripes for the main thing, light blue for the others, grey when it cannot be.</summary>
        public static RectTransform Push(Transform parent, string text, Vector2 corner, Vector2 position, Vector2 size, Look look, int fontSize, Action pressed, bool italic = false)
        {
            var rect = At(text, parent, corner, position, size);
            var shape = look == Look.Main ? Round(rect, Yellow, YellowDeep, 10) : look == Look.Second ? Round(rect, Sky, SkyDeep, 10)
                : Round(rect, new Color(0.62f, 0.66f, 0.74f), new Color(0.52f, 0.56f, 0.65f), 10);
            if (look == Look.Main) Cover(rect, Pattern.Kind.Stripes, size.y * 0.9f, new Color(1, 1, 1, 0.14f), Pattern.Fade.None, 0, 3);
            if (look == Look.Second) Cover(rect, Pattern.Kind.Checker, size.y * 0.8f, new Color(1, 1, 1, 0.09f), Pattern.Fade.ToLeft, 0.5f, 3);
            Clickable(shape, pressed);
            Label(text, rect, Center, Vector2.zero, size, fontSize, TextAnchor.MiddleCenter, look == Look.Main ? Brown : Color.white, italic);
            return rect;
        }

        public static Text Fitted(this Text text)
        {
            text.resizeTextForBestFit = true;
            text.resizeTextMinSize = 12;
            text.resizeTextMaxSize = text.fontSize;
            text.horizontalOverflow = HorizontalWrapMode.Wrap;
            text.verticalOverflow = VerticalWrapMode.Truncate;
            return text;
        }

        static readonly TextGenerator measure = new();
        /// <summary>Words in lines that a label of this width holds.</summary>
        public static List<string> InLines(string words, int size, float width) => Easel.Lines(words, width, part => measure.GetPreferredWidth(part, new TextGenerationSettings
        {
            font = Font, fontSize = size, fontStyle = FontStyle.Bold, scaleFactor = 1, lineSpacing = 1, generationExtents = new Vector2(10000, 1000),
            horizontalOverflow = HorizontalWrapMode.Overflow, verticalOverflow = VerticalWrapMode.Overflow,
        }));

        /// <summary>In as many lines as it takes and smaller only when its place cannot hold them; Fitted makes Chinese smaller rather than break it.</summary>
        public static Text Wrapped(this Text text)
        {
            string words = text.text;
            var place = text.rectTransform.rect.size;
            for (; ; text.fontSize--)
            {
                text.text = string.Join("\n", InLines(words, text.fontSize, place.x));
                if (text.fontSize <= 12 || text.preferredHeight <= place.y) return text;
            }
        }

        /// <summary>A line to type in, on a light plate.</summary>
        public static InputField Field(Transform parent, Vector2 corner, Vector2 position, Vector2 size, string hint, bool secret = false, int limit = 0)
        {
            var plate = At(hint, parent, corner, position, size);
            var shape = Round(plate, new Color(0.55f, 0.65f, 0.85f), new Color(0.55f, 0.65f, 0.85f));
            shape.raycastTarget = true;
            var inside = Stretch("Inside", plate);
            inside.offsetMin = new Vector2(2, 2); inside.offsetMax = new Vector2(-2, -2);
            Round(inside, Color.white, new Color(0.94f, 0.96f, 1), 6);
            plate.gameObject.AddComponent<RectMask2D>();
            Text Line(Color color)
            {
                var line = Label("", plate, Center, Vector2.zero, size - new Vector2(40, 8), Mathf.Min(28, (int)(size.y * 0.46f)), TextAnchor.MiddleLeft, color);
                line.fontStyle = FontStyle.Normal;
                line.supportRichText = false;
                return line;
            }
            var placeholder = Line(new Color(0.2f, 0.25f, 0.45f, 0.45f));
            placeholder.text = hint;
            var field = plate.gameObject.AddComponent<InputField>();
            field.targetGraphic = shape;
            field.textComponent = Line(Ink).Literal();
            field.placeholder = placeholder;
            field.contentType = secret ? InputField.ContentType.Password : InputField.ContentType.Standard;
            field.characterLimit = limit;
            field.customCaretColor = true;
            field.caretColor = SkyDeep;
            field.caretWidth = 3;
            field.navigation = new Navigation { mode = Navigation.Mode.None };
            return field;
        }

        public static void Clickable(Graphic graphic, Action pressed)
        {
            graphic.raycastTarget = true;
            graphic.gameObject.AddComponent<PressSound>();  // before the button, whose action may take the page away
            var button = graphic.gameObject.AddComponent<Button>();
            button.targetGraphic = graphic;
            var colors = button.colors;
            colors.pressedColor = new Color(0.7f, 0.8f, 0.9f);
            button.colors = colors;
            button.navigation = new Navigation { mode = Navigation.Mode.None };  // the arrow keys and Enter belong to the race
            button.onClick.AddListener(() => pressed());
        }
    }

    /// <summary>A filled four-sided shape with a vertical colour change, whose right and left edges may lean.</summary>
    [RequireComponent(typeof(CanvasRenderer))]
    public sealed class Slant : MaskableGraphic
    {
        /// <summary>How far the lower corner of an edge is moved to the left, in units.</summary>
        public float right, left;
        public Color top = Color.white, bottom = Color.white;
        /// <summary>Fades out towards the right.</summary>
        public bool fade;
        /// <summary>Round corners, for upright shapes.</summary>
        public float radius;

        protected override void OnPopulateMesh(VertexHelper helper)
        {
            helper.Clear();
            var r = rectTransform.rect;
            float rest = fade ? 0 : 1;
            if (radius > 0) { Rounded(helper, r); return; }
            Color Faded(Color c, float alpha) => new Color(c.r, c.g, c.b, c.a * alpha) * color;
            helper.AddVert(new Vector2(r.xMin, r.yMin), Faded(bottom, 1), Vector2.zero);
            helper.AddVert(new Vector2(r.xMin + left, r.yMax), Faded(top, 1), Vector2.zero);
            helper.AddVert(new Vector2(r.xMax, r.yMax), Faded(top, rest), Vector2.zero);
            helper.AddVert(new Vector2(r.xMax - right, r.yMin), Faded(bottom, rest), Vector2.zero);
            helper.AddTriangle(0, 1, 2);
            helper.AddTriangle(0, 2, 3);
        }

        void Rounded(VertexHelper helper, Rect r)
        {
            int steps = Mathf.Clamp((int)(radius / 5), 6, 24);
            float size = Mathf.Min(radius, r.width / 2, r.height / 2);
            Color At(float y) => Color.Lerp(bottom, top, Mathf.InverseLerp(r.yMin, r.yMax, y)) * color;
            helper.AddVert(r.center, At(r.center.y), Vector2.zero);
            for (int corner = 0; corner < 4; corner++)
            {
                var middle = new Vector2(corner is 0 or 3 ? r.xMax - size : r.xMin + size, corner < 2 ? r.yMax - size : r.yMin + size);
                for (int i = 0; i <= steps; i++)
                {
                    float angle = (corner + (float)i / steps) * Mathf.PI / 2;
                    var point = middle + new Vector2(Mathf.Cos(angle), Mathf.Sin(angle)) * size;
                    helper.AddVert(point, At(point.y), Vector2.zero);
                }
            }
            int around = helper.currentVertCount - 1;
            for (int i = 0; i < around; i++) helper.AddTriangle(0, 1 + i, 1 + (i + 1) % around);
        }
    }

    /// <summary>A repeated check, stripe or dot over a plate, as the mobile game has it on everything.</summary>
    [RequireComponent(typeof(CanvasRenderer))]
    public sealed class Pattern : MaskableGraphic
    {
        public enum Kind { Checker, Stripes, Dots }
        public enum Fade { None, ToLeft, ToRight, Up }

        static readonly Texture2D[] textures = new Texture2D[3];

        public Kind kind;
        public Fade fade;
        public float tile = 40, skew;

        public override Texture mainTexture => textures[(int)kind] ? textures[(int)kind] : textures[(int)kind] = Draw(kind);

        static Texture2D Draw(Kind kind)
        {
            const int size = 64;
            var pixels = new Color32[size * size];
            for (int y = 0; y < size; y++)
                for (int x = 0; x < size; x++)
                {
                    float cover = kind switch
                    {
                        Kind.Checker => x < size / 2 == y < size / 2 ? 1 : 0,
                        Kind.Stripes => Mathf.Clamp01(16.5f - Mathf.Abs((x + y) % size - 32)),
                        _ => Mathf.Clamp01(17 - new Vector2(x - 31.5f, y - 31.5f).magnitude),
                    };
                    pixels[y * size + x] = new Color(1, 1, 1, cover);
                }
            var texture = new Texture2D(size, size, TextureFormat.RGBA32, true) { wrapMode = TextureWrapMode.Repeat, filterMode = FilterMode.Trilinear, hideFlags = HideFlags.HideAndDontSave };
            texture.SetPixels32(pixels);
            texture.Apply(true, true);
            return texture;
        }

        protected override void OnPopulateMesh(VertexHelper helper)
        {
            helper.Clear();
            var r = rectTransform.rect;
            void Corner(float x, float y)
            {
                var faded = color;
                faded.a *= fade switch { Fade.ToLeft => x, Fade.ToRight => 1 - x, Fade.Up => 1 - y, _ => 1 };
                helper.AddVert(new Vector2(r.xMin + r.width * x, r.yMin + r.height * y), faded, new Vector2(r.width * x + skew * r.height * y, r.height * y) / tile);
            }
            Corner(0, 0); Corner(0, 1); Corner(1, 1); Corner(1, 0);
            helper.AddTriangle(0, 1, 2);
            helper.AddTriangle(0, 2, 3);
        }
    }

    /// <summary>The lap as a white road: whole, or the part around the kart with the driving direction upwards.</summary>
    public sealed class RouteMap : MaskableGraphic
    {
        Vector2[] route = Array.Empty<Vector2>(), sides = Array.Empty<Vector2>();
        Vector2 center, kart, heading = Vector2.up;
        float extent = 1;
        public bool follow;

        static void Quad(VertexHelper helper, Vector2 a, Vector2 b, Vector2 c, Vector2 d, Color32 color)
        {
            int at = helper.currentVertCount;
            helper.AddVert(a, color, Vector2.zero); helper.AddVert(b, color, Vector2.zero);
            helper.AddVert(c, color, Vector2.zero); helper.AddVert(d, color, Vector2.zero);
            helper.AddTriangle(at, at + 1, at + 2);
            helper.AddTriangle(at, at + 2, at + 3);
        }

        public void SetRoute(Vector2[] points)
        {
            route = points;
            Vector2 min = points[0], max = points[0];
            foreach (var point in points) { min = Vector2.Min(min, point); max = Vector2.Max(max, point); }
            center = (min + max) / 2;
            extent = Mathf.Max(max.x - min.x, max.y - min.y, 1);
            sides = new Vector2[route.Length];
            for (int i = 0; i < route.Length; i++)
            {
                var along = route[(i + 1) % route.Length] - route[(i + route.Length - 1) % route.Length];
                sides[i] = new Vector2(-along.y, along.x).normalized;
            }
            SetVerticesDirty();
        }

        public void SetKart(Vector2 position, Vector2 direction)
        {
            kart = position;
            if (direction.sqrMagnitude > 1e-4f) heading = direction.normalized;
            SetVerticesDirty();
        }

        protected override void OnPopulateMesh(VertexHelper helper)
        {
            helper.Clear();
            var area = rectTransform.rect;
            float size = Mathf.Min(area.width, area.height);
            float scale = follow ? size / (extent * 0.42f) : size / extent;
            float half = follow ? 9 : size * 0.028f;
            Vector2 across = new(heading.y, -heading.x), middle = follow ? new Vector2(area.center.x, area.yMin + area.height * 0.4f) : area.center;
            Vector2 Turned(Vector2 v) => follow ? new Vector2(Vector2.Dot(v, across), Vector2.Dot(v, heading)) : v;
            Vector2 Place(Vector2 point) => middle + Turned(point - (follow ? kart : center)) * scale;
            for (int i = 0; i < route.Length; i++)
            {
                int next = (i + 1) % route.Length;
                Vector2 a = Place(route[i]), b = Place(route[next]);
                if (follow && ((a + b) / 2 - area.center).sqrMagnitude > size * size * 1.5f) continue;
                Vector2 sideA = Turned(sides[i]) * half, sideB = Turned(sides[next]) * half;
                Quad(helper, a - sideA, a + sideA, b + sideB, b - sideB, color);
            }
            if (follow) Quad(helper, middle + new Vector2(-14, -13), middle + new Vector2(0, 15), middle + new Vector2(14, -13), middle + new Vector2(0, -7), UiKit.Cyan);
        }
    }
}
