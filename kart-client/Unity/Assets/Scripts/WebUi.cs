using System;
using System.Collections.Generic;
using System.IO;
using Newtonsoft.Json;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace KartClient
{
#pragma warning disable 0649  // filled in from webui.json (tools/webui.py)
    public sealed class WebGlyphs { public float left, top, right, fontWidth, fontHeight, fontX, fontY, spaceOffset, rowWidth, textureWidth, textureHeight; public string fontCharacters; public bool centerAlign, rightAlign; }
    public sealed class WebDial { public float minDegree, maxDegree, minValue, maxValue, axisX, axisY; }
    public sealed class WebPart
    {
        public string kind, name, picture, second;
        public int parent;
        public float[] at, size, uv, over;
        public bool hidden;
        public float degree, drainMs;
        public WebGlyphs characters;
        public WebDial dial;
    }
    public sealed class WebFilm { public string name, picture; public float[] at; public bool loop; public int stepMs, frames, columns; }
    public sealed class WebTacho { public string type, folder, slots; public WebPart[] nodes, boost; public WebFilm[] films; }
    public sealed class WebMap { public float centerX, centerY, scale; }
    public sealed class WebRect { public float left, top, right, bottom; }
    public sealed class WebBanner { public string texture; public float[] at; public WebRect uv; }
    public sealed class WebData
    {
        public Dictionary<string, float[]> places;
        public Dictionary<int, int> karts, unfold;
        public int[] bare;
        public Dictionary<int, WebTacho> tachos;
        public Dictionary<string, WebMap> maps;
        public Dictionary<string, WebBanner> banners;
        public WebHome home;
    }
#pragma warning restore 0649

    /// <summary>
    /// Building blocks of the desktop interface, which is the web client's own: photographed pages with live words, pictures
    /// and buttons on them. All places are pixels of its 1600 x 900 stage, from the upper left corner.
    /// </summary>
    static class WebUi
    {
        internal static string Folder => KartBase.Files.Folder("webui");
        static readonly Dictionary<string, Texture2D> pictures = new();
        static WebData data;
        static bool? here;

        /// <summary>Computers have the web client's interface, phones and tablets the mobile game's.</summary>
        public static bool Wanted => !Application.isMobilePlatform && !DriveInput.ForceTouch && (here ??= Folder != null && File.Exists(Path.Combine(Folder, "webui.json"))) == true;
        public static WebData Data => data ??= JsonConvert.DeserializeObject<WebData>(File.ReadAllText(Path.Combine(Folder, "webui.json")));

        static string LocalPicture(string file, string code)
        {
            if (code == "zh-CN") return null;
            string path = Path.Combine(Folder, code, file);
            return File.Exists(path) ? path : null;
        }

        public static string PathOf(string file) => LocalPicture(file, GameLanguage.Code) ?? Path.Combine(Folder, file);

        static void Load(Texture2D texture, string path)
        {
            if (!texture.LoadImage(File.ReadAllBytes(path), true)) throw new InvalidDataException(path);
        }

        static Texture2D Read(string file)
        {
            var texture = new Texture2D(2, 2, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp, name = file };
            Load(texture, PathOf(file));
            return texture;
        }

        // The three versions have identical dimensions. Reuse each texture so existing sprites, button
        // states and open pages see the change without rebuilding the page or losing its input fields.
        internal static void ChangeLanguage(string previous)
        {
            if (!Wanted) return;
            void Reload(Texture2D texture)
            {
                string file = texture.name;
                string path = LocalPicture(file, GameLanguage.Code);
                if (path != null || LocalPicture(file, previous) != null)
                    Load(texture, path ?? Path.Combine(Folder, file));
            }
            foreach (var texture in pictures.Values) if (texture) Reload(texture);
            foreach (var page in Resources.FindObjectsOfTypeAll<OwnPicture>())
                if (page.localized && page.texture is Texture2D texture && texture) Reload(texture);
        }

        /// <summary>A small picture, kept.</summary>
        public static Texture2D Picture(string name) => pictures.TryGetValue(name, out var known) ? known : pictures[name] = Read(name + ".png");

        public static bool Has(string name) => pictures.ContainsKey(name) || File.Exists(Path.Combine(Folder, name + ".png"));

        public static RectTransform Box(string name, Transform parent, float x, float y, float width, float height) =>
            UiKit.At(name, parent, UiKit.TopLeft, new Vector2(x, -y), new Vector2(width, height));

        public static RectTransform Middle(RectTransform rect)
        {
            // Turning and growing about the middle, at the same place.
            rect.pivot = UiKit.Center;
            rect.anchoredPosition += new Vector2(rect.sizeDelta.x, -rect.sizeDelta.y) / 2;
            return rect;
        }

        public static RawImage Draw(Transform parent, Texture2D picture, float x, float y, float width, float height)
        {
            var image = Box(picture.name, parent, x, y, width, height).gameObject.AddComponent<RawImage>();
            (image.texture, image.raycastTarget) = (picture, false);
            return image;
        }

        public static RawImage Draw(Transform parent, string picture, float x, float y, float width, float height, bool keep = true)
        {
            var image = Box(picture, parent, x, y, width, height).gameObject.AddComponent<RawImage>();
            image.texture = keep ? Picture(picture) : Read(picture);
            if (!keep)
            {
                var page = image.gameObject.AddComponent<OwnPicture>();
                (page.texture, page.localized) = (image.texture, true);
            }
            image.raycastTarget = false;
            return image;
        }

        /// <summary>A part of a picture, in pixels.</summary>
        public static RawImage Cut(this RawImage image, float left, float top, float width, float height)
        {
            float w = image.texture.width, h = image.texture.height;
            image.uvRect = new Rect(left / w, 1 - (top + height) / h, width / w, height / h);
            return image;
        }

        /// <summary>A photographed page or window where it stood; gone from memory with it. It takes the clicks.</summary>
        public static RectTransform Page(Transform parent, string name)
        {
            var at = Data.places[name];
            string file = $"ui/{name}" + (File.Exists(Path.Combine(Folder, $"ui/{name}.jpg")) ? ".jpg" : ".png");
            var image = Draw(parent, file, at[0], at[1], at[2], at[3], false);
            image.raycastTarget = true;
            return image.rectTransform;
        }

        public static Image Fill(Transform parent, float x, float y, float width, float height, Color color, bool solid = false)
        {
            // In a smaller window a line of one pixel could fall between two of the screen's.
            float least = Mathf.Min(2, 1 / Mathf.Max(0.01f, parent.lossyScale.x));
            var image = Box("Fill", parent, x, y, width < 1 ? width : Mathf.Max(width, least), height < 1 ? height : Mathf.Max(height, least)).gameObject.AddComponent<Image>();
            image.color = color;
            image.raycastTarget = solid;
            return image;
        }

        public static Color Hex(int rgb, float alpha = 1) => new((rgb >> 16 & 255) / 255f, (rgb >> 8 & 255) / 255f, (rgb & 255) / 255f, alpha);

        public static Text Say(Transform parent, string text, float x, float y, float width, float height, float px, int color, TextAnchor anchor = TextAnchor.MiddleLeft, bool heavy = true)
        {
            var label = UiKit.Label(text, parent, UiKit.TopLeft, new Vector2(x, -y), new Vector2(width, height), Mathf.RoundToInt(px), anchor, Hex(color));
            label.fontStyle = heavy ? FontStyle.Bold : FontStyle.Normal;
            label.supportRichText = false;
            label.material = WebInk.Material;
            label.gameObject.AddComponent<WebInk>();
            return label;
        }

        /// <summary>A place to press. With a `look` its photographs with the mouse on it and pressed are shown.</summary>
        public static RectTransform Press(Transform parent, string name, float x, float y, float width, float height, Action pressed, string look = null)
        {
            var rect = Box(name, parent, x, y, width, height);
            var ground = rect.gameObject.AddComponent<Image>();
            ground.color = Color.clear;
            UiKit.Clickable(ground, pressed);
            if (look != null) rect.gameObject.AddComponent<WebLook>().Set($"ui/{look}");
            return rect;
        }

        public static WebField Type(Transform parent, string name, float x, float y, float width, float height, float px, int color, bool secret = false, int limit = 0, TextAnchor anchor = TextAnchor.MiddleLeft)
        {
            var rect = Press(parent, name, x, y, width, height, () => { });
            UnityEngine.Object.DestroyImmediate(rect.GetComponent<Button>());
            rect.gameObject.AddComponent<RectMask2D>();
            var line = Say(rect, "", 6, 0, width - 12, height, px, color, anchor, false);
            line.GetComponent<WebInk>().enabled = false;  // the caret stands where Unity set the letters
            var field = rect.gameObject.AddComponent<WebField>();
            field.textComponent = line.Literal();
            field.contentType = secret ? InputField.ContentType.Password : InputField.ContentType.Standard;
            field.characterLimit = limit;
            field.customCaretColor = true;
            field.caretColor = Hex(color);
            field.transition = Selectable.Transition.None;
            field.navigation = new Navigation { mode = Navigation.Mode.None };
            rect.gameObject.AddComponent<WordClicks>();
            return field;
        }

        /// <summary>A grid of cards in a scrolled window; only the rows in sight exist.</summary>
        public static void Grid(Transform parent, float x, float y, float width, float height, int count, int columns, float stepX, float stepY, Action<RectTransform, int> fill, float scrolledTo = 0, Action<float> scrolled = null)
        {
            var view = Box("Grid", parent, x, y, width, height);
            view.gameObject.AddComponent<RectMask2D>().padding = new Vector4(-9, 0, 0, 0);  // marks may stand out at the left
            view.gameObject.AddComponent<Image>().color = Color.clear;
            int rows = (count + columns - 1) / columns;
            var content = Box("Content", view, 0, 0, width, Mathf.Max(height, rows * stepY));
            var scroll = view.gameObject.AddComponent<ScrollRect>();
            (scroll.content, scroll.viewport, scroll.horizontal, scroll.scrollSensitivity, scroll.movementType) = (content, view, false, stepY / 2, ScrollRect.MovementType.Clamped);
            var shown = new Dictionary<int, GameObject>();
            void Show()
            {
                int from = Mathf.Max(0, Mathf.FloorToInt(content.anchoredPosition.y / stepY)), to = Mathf.Min(rows - 1, Mathf.FloorToInt((content.anchoredPosition.y + height) / stepY));
                foreach (int gone in new List<int>(shown.Keys)) if (gone < from || gone > to) { UnityEngine.Object.Destroy(shown[gone]); shown.Remove(gone); }
                for (int row = from; row <= to; row++)
                {
                    if (shown.ContainsKey(row)) continue;
                    var line = Box("Row", content, 0, row * stepY, width, stepY);
                    shown[row] = line.gameObject;
                    for (int i = row * columns; i < Mathf.Min(count, (row + 1) * columns); i++) fill(Box("Card", line, i % columns * stepX, 0, stepX, stepY), i);
                }
            }
            content.anchoredPosition = new Vector2(0, Mathf.Clamp(scrolledTo, 0, content.sizeDelta.y - height));
            scroll.onValueChanged.AddListener(_ => { Show(); scrolled?.Invoke(content.anchoredPosition.y); });
            Show();
        }
    }

    /// <summary>The second click into a field marks the word there, the third all of it, as in a browser.</summary>
    [DefaultExecutionOrder(100)]  // after the field has set its caret
    sealed class WordClicks : MonoBehaviour, IPointerDownHandler
    {
        int count;
        float last;
        Vector2 place;
        bool due;

        public void OnPointerDown(PointerEventData press)
        {
            if (press.button != PointerEventData.InputButton.Left) return;
            count = Time.unscaledTime - last < 0.5f && (press.position - place).sqrMagnitude < 25 ? count + 1 : 1;
            (last, place, due) = (Time.unscaledTime, press.position, count > 1);
        }

        void LateUpdate()
        {
            if (!due) return;
            due = false;
            var field = GetComponent<InputField>();
            string text = field.text;
            if (!field.isFocused || text == "") return;
            // Figures and Latin letters, other letters, blanks and signs each hold together.
            static int Kind(char one) => one < 128 && char.IsLetterOrDigit(one) || one == '_' ? 0 : char.IsLetter(one) ? 1 : char.IsWhiteSpace(one) ? 2 : 3;
            int from = Mathf.Clamp(field.caretPosition, 0, text.Length - 1), to = from;
            if (count > 2 || field.contentType == InputField.ContentType.Password) (from, to) = (0, text.Length);
            else
            {
                int kind = Kind(text[from]);
                while (from > 0 && Kind(text[from - 1]) == kind) from--;
                while (to < text.Length && Kind(text[to]) == kind) to++;
            }
            (field.selectionAnchorPosition, field.selectionFocusPosition) = (from, to);
        }
    }

    /// <summary>Frees a page's picture with the page.</summary>
    sealed class OwnPicture : MonoBehaviour
    {
        public Texture texture;
        public bool localized;
        void OnDestroy() => Destroy(texture);
    }

    /// <summary>A button's photographs with the mouse on it and pressed.</summary>
    sealed class WebLook : MonoBehaviour, ILit, IPointerEnterHandler, IPointerExitHandler, IPointerDownHandler, IPointerUpHandler
    {
        GameObject over, down;
        bool on, held;

        public void Set(string look)
        {
            GameObject Picture(string state)
            {
                var image = UiKit.Stretch(state, transform).gameObject.AddComponent<RawImage>();
                image.texture = WebUi.Picture($"{look}-{state}");
                image.raycastTarget = false;
                image.gameObject.SetActive(false);
                return image.gameObject;
            }
            (over, down) = (Picture("over"), Picture("down"));
        }

        void Show() => Show(!on ? 0 : held ? 2 : 1);
        void Show(int state) { over.SetActive(state == 1); down.SetActive(state == 2); }
        public void Light(int? state) { if (state is { } wanted) Show(wanted); else Show(); }
        public void OnPointerEnter(PointerEventData _) { on = true; Show(); }
        public void OnPointerExit(PointerEventData _) { on = false; Show(); }
        public void OnPointerDown(PointerEventData _) { held = true; Show(); }
        public void OnPointerUp(PointerEventData _) { held = false; Show(); }
    }

    /// <summary>A row of figures out of a picture with equal cells.</summary>
    public sealed class Figures : MaskableGraphic
    {
        Texture2D picture;
        string cells, text = "";
        float cellWidth, cellHeight, advance, originX, originY;
        int perRow;
        TextAnchor anchor;

        public override Texture mainTexture => picture ? picture : s_WhiteTexture;

        internal static Figures Create(Transform parent, string picture, float x, float y, float width, float height, float cellWidth, float cellHeight, float advance,
            string cells = "0123456789:", TextAnchor anchor = TextAnchor.UpperLeft, int perRow = 99, float originX = 0, float originY = 0)
        {
            var figures = WebUi.Box("Figures", parent, x, y, width, height).gameObject.AddComponent<Figures>();
            (figures.picture, figures.cells, figures.cellWidth, figures.cellHeight, figures.advance) = (WebUi.Picture(picture), cells, cellWidth, cellHeight, advance);
            (figures.anchor, figures.perRow, figures.originX, figures.originY, figures.raycastTarget) = (anchor, perRow, originX, originY, false);
            return figures;
        }

        public string Text { get => text; set { if (value == text) return; text = value; SetVerticesDirty(); } }

        protected override void OnPopulateMesh(VertexHelper helper)
        {
            helper.Clear();
            if (!picture) return;
            var r = rectTransform.rect;
            float width = text.Length * advance, x = r.xMin + (anchor == TextAnchor.UpperCenter ? Mathf.Round((r.width - width) / 2) : anchor == TextAnchor.UpperRight ? r.width - width : 0);
            foreach (char one in text)
            {
                int cell = cells.IndexOf(one);
                if (cell >= 0)
                {
                    float u = (originX + cell % perRow * cellWidth) / picture.width, v = 1 - (originY + cell / perRow * cellHeight) / picture.height;
                    float u2 = u + cellWidth / picture.width, v2 = v - cellHeight / picture.height;
                    int at = helper.currentVertCount;
                    helper.AddVert(new Vector2(x, r.yMax), color, new Vector2(u, v)); helper.AddVert(new Vector2(x + cellWidth, r.yMax), color, new Vector2(u2, v));
                    helper.AddVert(new Vector2(x + cellWidth, r.yMax - cellHeight), color, new Vector2(u2, v2)); helper.AddVert(new Vector2(x, r.yMax - cellHeight), color, new Vector2(u, v2));
                    helper.AddTriangle(at, at + 1, at + 2); helper.AddTriangle(at, at + 2, at + 3);
                }
                x += advance;
            }
        }
    }

    /// <summary>The web client's small map: the road's picture lying on the ground, seen from behind and above the kart.</summary>
    public sealed class GroundMap : MaskableGraphic
    {
        const float Away = 96, Slope = 0.70710678f, Turning = 1.5f;
        const int Steps = 24;
        Texture2D picture;
        WebMap map;
        Vector2 place, heading = Vector2.up, aim = Vector2.up;

        public override Texture mainTexture => picture ? picture : s_WhiteTexture;

        /// <summary>In its frame of 250 x 250, as far as the web client's camera sees.</summary>
        internal static GroundMap On(RectTransform frame)
        {
            frame.gameObject.AddComponent<RectMask2D>().padding = new Vector4(0, 0, 0, 15);
            var made = UiKit.Stretch("Road", frame).gameObject.AddComponent<GroundMap>();
            made.raycastTarget = false;
            return made;
        }

        /// <summary>A track without a picture has a white ground.</summary>
        internal void Set(WebMap map, Texture2D picture, float cover = 0.3f)
        {
            (this.map, this.picture, color) = (map, picture, new Color(1, 1, 1, picture ? cover : 1));
            SetAllDirty();
        }

        /// <summary>The kart in the game's own coordinates; `anew` after a jump.</summary>
        public void Move(Vector2 place, Vector2 aim, float deltaTime, bool anew)
        {
            this.place = place;
            if (aim.sqrMagnitude > 1e-4f) this.aim = aim.normalized;
            // By the angle: Slerp does not know in which plane to turn round completely.
            float turn = anew ? 0 : Mathf.Atan2(heading.x * this.aim.y - heading.y * this.aim.x, Vector2.Dot(heading, this.aim)) * Mathf.Clamp01(deltaTime / Turning);
            heading = anew ? this.aim : new Vector2(heading.x * Mathf.Cos(turn) - heading.y * Mathf.Sin(turn), heading.x * Mathf.Sin(turn) + heading.y * Mathf.Cos(turn)).normalized;
            SetVerticesDirty();
        }

        /// <summary>Where on the picture lies what is at `at`, `x` to the right and `y` ahead of it as seen along `aim`, `high` above the ground.</summary>
        internal Vector2 See(Vector2 at, Vector2 aim, float x, float y, float high, out bool before)
        {
            var r = rectTransform.rect;
            at += new Vector2(aim.y, -aim.x) * x + aim * y - place;
            float aside = at.x * heading.y - at.y * heading.x, ahead = Vector2.Dot(at, heading) + Away * Slope, below = high - Away * Slope;
            float depth = Slope * (ahead - below), up = Slope * (ahead + below);
            before = depth > 1;  // else behind the eye
            return r.center + new Vector2(aside / depth * r.width / 2, up / depth * r.height / 2);
        }

        /// <summary>Whether a mark there is wholly before the map's camera; those nearer to it lie below the picture.</summary>
        internal bool Before(Vector2 at) => Slope * (Vector2.Dot(at - place, heading) + 2 * Away * Slope) > 30;
        /// <summary>How far a place lies before the kart.</summary>
        internal float Ahead(Vector2 at) => Vector2.Dot(at - place, heading);

        protected override void OnPopulateMesh(VertexHelper helper)
        {
            helper.Clear();
            var r = rectTransform.rect;
            var side = new Vector2(heading.y, -heading.x);
            if (!picture || map == null)
            {
                foreach (var corner in new[] { r.min, new(r.xMin, r.yMax), r.max, new(r.xMax, r.yMin) }) helper.AddVert(corner, color, Vector2.zero);
                helper.AddTriangle(0, 1, 2);
                helper.AddTriangle(0, 2, 3);
                return;
            }
            for (int row = 0; row <= Steps; row++)
                for (int column = 0; column <= Steps; column++)
                {
                    float u = column * 2f / Steps - 1, v = row * 2f / Steps - 1;
                    float far = Away / Mathf.Max(1 - v, 0.02f), ahead = -Away * Slope + far * Slope * (1 + v), aside = far * u;
                    var ground = place + heading * ahead + side * aside;
                    var at = new Vector2(0.5f + (ground.x - map.centerX) * map.scale / picture.width, 0.5f + (ground.y - map.centerY) * map.scale / picture.height);
                    helper.AddVert(new Vector2(r.center.x + u * r.width / 2, r.center.y + v * r.height / 2), color, at);
                }
            Squares(helper, 0, Steps);
        }

        internal static void Squares(VertexHelper helper, int first, int steps, bool[] seen = null)
        {
            for (int row = 0; row < steps; row++)
                for (int column = 0; column < steps; column++)
                {
                    int at = first + row * (steps + 1) + column, own = at - first;
                    if (seen != null && !(seen[own] && seen[own + 1] && seen[own + steps + 1] && seen[own + steps + 2])) continue;
                    helper.AddTriangle(at, at + steps + 1, at + steps + 2);
                    helper.AddTriangle(at, at + steps + 2, at + 1);
                }
        }
    }

    /// <summary>The marks of the karts on the small map: the game's own white pictures, 60 wide, lying above the road in their drivers' colours.</summary>
    sealed class MapMarks : MaskableGraphic
    {
        public struct Mark { public Vector2 place, aim; public int color; }

        const int Steps = 4;
        const float Half = 30;
        GroundMap road;
        Texture2D picture;
        List<Mark> marks = new();
        MapMarks near;
        readonly bool[] seen = new bool[(Steps + 1) * (Steps + 1)];

        public override Texture mainTexture => picture ? picture : s_WhiteTexture;

        /// <summary>The same marks in two places, behind and before what darkens the picture.</summary>
        public static MapMarks Create(Transform parent, Transform nearer, GroundMap road, string picture)
        {
            var all = Create(parent, road, picture);
            all.near = Create(nearer, road, picture);
            all.near.marks = all.marks;
            return all;
        }

        static MapMarks Create(Transform parent, GroundMap road, string picture)
        {
            var marks = UiKit.Stretch(picture, parent).gameObject.AddComponent<MapMarks>();
            (marks.road, marks.picture, marks.raycastTarget) = (road, RaceArt.Picture(picture), false);
            marks.material = new Material(KartBase.Art.Load<Shader>("KartCover"));
            marks.material.SetFloat("_Cut", 0.51f);
            return marks;
        }

        public void Begin() => marks.Clear();
        /// <summary>A kart in the game's own coordinates.</summary>
        public void Add(Vector2 place, Vector2 aim, int color) { if (aim.sqrMagnitude > 1e-4f) marks.Add(new Mark { place = place, aim = aim.normalized, color = color < 0 ? 0xffffff : color }); }
        public void End() { SetVerticesDirty(); near.SetVerticesDirty(); }

        protected override void OnPopulateMesh(VertexHelper helper)
        {
            helper.Clear();
            // The first lies on top.
            for (int i = marks.Count - 1; i >= 0; i--)
            {
                if (!road.Before(marks[i].place)) continue;
                int first = helper.currentVertCount;
                Color32 tint = WebUi.Hex(marks[i].color);
                for (int row = 0; row <= Steps; row++)
                    for (int column = 0; column <= Steps; column++)
                    {
                        float u = (float)column / Steps, v = (float)row / Steps;
                        helper.AddVert(road.See(marks[i].place, marks[i].aim, (u * 2 - 1) * Half, (v * 2 - 1) * Half, 10, out seen[row * (Steps + 1) + column]), tint, new Vector2(u, v));
                    }
                GroundMap.Squares(helper, first, Steps, seen);
            }
        }
    }
}
