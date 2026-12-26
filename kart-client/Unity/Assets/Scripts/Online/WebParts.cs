using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>More of the web client's pieces: words as its canvas sets them, stretched frames, lists that move by whole rows, buttons with drawn states.</summary>
    static class WebParts
    {
        /// <summary>Words by the left end (or the middle, or the right end) of their base line, `apart` more pixels between the letters.</summary>
        public static Text Word(Transform parent, string text, float x, float line, float px, int color, TextAnchor anchor = TextAnchor.MiddleLeft, float apart = 0)
        {
            const float Wide = 900;
            float left = anchor == TextAnchor.MiddleCenter ? x - Wide / 2 : anchor == TextAnchor.MiddleRight ? x - Wide : x;
            var label = WebUi.Say(parent, text, left, line - px * 1.436f, Wide, px * 2, px, color, anchor);
            label.gameObject.AddComponent<Spaced>().apart = apart;
            return label;
        }

        /// <summary>The place nearest to `at` where a pixel of the screen begins, of two the later one as in the browser; 0 lies at `from` on the screen.</summary>
        static float Whole(float at, float from, float scale) => (Mathf.Floor(from + at * scale + 0.51f) - from) / scale;

        /// <summary>A way that moves things by whole pixels of the screen.</summary>
        public static float Whole(Transform on, float way) => Whole(way, 0, on.lossyScale.y);

        /// <summary>A frame whose rim of `edge` pixels keeps its size; the photograph is `scale` times the size. It fills whole pixels of the screen, or lines of its rim would be lost.</summary>
        public static RectTransform Frame(Transform parent, string picture, float x, float y, float width, float height, float edge, float scale = 2)
        {
            var box = WebUi.Box("Frame", parent, x, y, width, height);
            var texture = WebUi.Picture(picture);
            float w = texture.width / scale, h = texture.height / scale, side = Mathf.Min(edge, width / 2), top = Mathf.Min(edge, height / 2);
            float[] left = { 0, side, width - side, width }, up = { 0, top, height - top, height }, from = { 0, side, w - side, w }, down = { 0, top, h - top, h };
            float large = box.lossyScale.y;
            for (int i = 0; i < 4; i++) (left[i], up[i]) = (Whole(left[i], box.position.x, large), Whole(up[i], -box.position.y, large));
            for (int row = 0; row < 3; row++)
                for (int column = 0; column < 3; column++)
                {
                    float wide = left[column + 1] - left[column], high = up[row + 1] - up[row];
                    if (wide <= 0 || high <= 0) continue;
                    WebUi.Draw(box, picture, left[column], up[row], wide, high).Cut(scale * from[column], scale * down[row], scale * (from[column + 1] - from[column]), scale * (down[row + 1] - down[row]));
                }
            return box;
        }

        /// <summary>A place to press that is told how the mouse stands to it: 0 away, 1 on it, 2 pressed.</summary>
        public static RectTransform Stated(Transform parent, string name, float x, float y, float width, float height, Action pressed, Action<int> state)
        {
            var rect = WebUi.Press(parent, name, x, y, width, height, pressed);
            rect.gameObject.AddComponent<WebState>().changed = state;
            state(0);
            return rect;
        }

        /// <summary>A button that is one of three pictures: at rest, with the mouse on it, pressed.</summary>
        public static RectTransform Button(Transform parent, string name, Func<int, string> picture, float x, float y, float width, float height, Action pressed)
        {
            var image = WebUi.Draw(parent, picture(0), x, y, width, height);
            return Stated(parent, name, x, y, width, height, pressed, state => image.texture = WebUi.Picture(picture(state)));
        }

        /// <summary>For Button: `picture`, `picture`-over and `picture`-down.</summary>
        public static Func<int, string> Looks(string picture) => state => picture + (state == 0 ? "" : state == 1 ? "-over" : "-down");

        /// <summary>An edge of `width` pixels round the letters, as the canvas strokes them.</summary>
        public static Text Rimmed(this Text text, float width, int color = 0)
        {
            var rim = text.gameObject.AddComponent<TextRim>();
            (rim.width, rim.color) = (width, WebUi.Hex(color));
            return text;
        }

        public static void Clear(Transform parent) { for (int i = parent.childCount - 1; i >= 0; i--) UnityEngine.Object.Destroy(parent.GetChild(i).gameObject); }
    }

    /// <summary>
    /// Letters where the browser's canvas has them, `apart` more pixels between them: Unity gives each one a whole number of
    /// pixels, and none of its meshes to a blank.
    /// </summary>
    sealed class Spaced : BaseMeshEffect
    {
        /// <summary>The widths of GameFont's letters from the blank to ~ in thousandths of its size; the Chinese ones are whole.</summary>
        static readonly short[] widths =
        {
            227, 370, 574, 590, 590, 963, 740, 325, 378, 378, 507, 590, 325, 370, 325, 387, 590, 590, 590, 590, 590, 590, 590, 590, 590, 590, 325, 325, 590, 590, 590, 514,
            1007, 641, 681, 656, 714, 615, 585, 717, 757, 330, 568, 686, 578, 853, 749, 770, 667, 770, 682, 624, 625, 748, 619, 915, 627, 580, 613, 378, 387, 378, 590, 567,
            626, 591, 644, 527, 644, 581, 372, 597, 640, 304, 306, 604, 315, 964, 641, 626, 644, 644, 436, 495, 421, 637, 576, 863, 562, 574, 511, 378, 296, 378, 590,
        };
        public float apart;
        /// <summary>The widths of another font than the one that is shown for it, and then the one of –: every letter stands in the middle of its place, and the dash fills it.</summary>
        public short[] own;
        readonly List<UIVertex> all = new();

        /// <summary>How long a line becomes.</summary>
        public float Length(string words)
        {
            var text = GetComponent<Text>();
            float all = 0;
            foreach (char one in words) all += (Known(one) is >= 0 and var known ? (own ?? widths)[known] * text.fontSize / 1000f : text.fontSize) + apart;
            return all;
        }

        int Known(char one) => one is >= ' ' and <= '~' ? one - ' ' : own != null && one == '–' ? own.Length - 1 : -1;

        public override void ModifyMesh(VertexHelper helper)
        {
            if (!IsActive() || !TryGetComponent<Text>(out var text)) return;
            all.Clear();
            helper.GetUIVertexStream(all);
            string words = text.text;
            var set = text.cachedTextGenerator.characters;
            float unit = WebInk.More(text) / text.pixelsPerUnit, moved = 0;
            for (int i = 0, at = 0; i < words.Length && i < set.Count; i++)
            {
                int known = Known(words[i]);
                float wide = set[i].charWidth * unit, more = known < 0 ? 0 : (own ?? widths)[known] * text.fontSize / 1000f - wide;
                if (!char.IsWhiteSpace(words[i]))
                {
                    if (words[i] == '–' && more > 0) Stretch(at, 1 + more / wide);
                    for (int end = Mathf.Min(at + 6, all.Count); at < end; at++) Move(at, moved + (own == null ? 0 : more / 2));
                }
                moved += more;
                if (i < words.Length - 1) moved += apart;
            }
            float back = moved * Text.GetTextAnchorPivot(text.alignment).x;
            if (back != 0) for (int i = 0; i < all.Count; i++) Move(i, -back);
            helper.Clear();
            helper.AddUIVertexTriangleStream(all);
        }

        void Stretch(int at, float by)
        {
            if (at + 6 > all.Count) return;
            float middle = (all[at].position.x + all[at + 2].position.x) / 2;
            for (int end = at + 6; at < end; at++) Move(at, (all[at].position.x - middle) * (by - 1));
        }

        void Move(int at, float by) { var vertex = all[at]; vertex.position.x += by; all[at] = vertex; }
    }

    sealed class TextRim : BaseMeshEffect
    {
        /// <summary>The eight lie over each other; together they are as dark as the browser's line.</summary>
        const float Weight = 0.3f;
        public float width;
        public Color32 color = Color.black;
        readonly List<UIVertex> all = new();

        public override void ModifyMesh(VertexHelper helper)
        {
            if (!IsActive()) return;
            all.Clear();
            helper.GetUIVertexStream(all);
            int count = all.Count;
            var edged = new List<UIVertex>(count * 9);
            for (int side = 0; side < 8; side++)
            {
                var away = new Vector3(Mathf.Cos(side * Mathf.PI / 4), Mathf.Sin(side * Mathf.PI / 4)) * width;
                for (int i = 0; i < count; i++)
                {
                    var vertex = all[i];
                    vertex.position += away;
                    vertex.color = new Color32(color.r, color.g, color.b, (byte)(vertex.color.a * Weight));
                    edged.Add(vertex);
                }
            }
            edged.AddRange(all);
            helper.Clear();
            helper.AddUIVertexTriangleStream(edged);
        }
    }

    sealed class WebState : MonoBehaviour, ILit, IPointerEnterHandler, IPointerMoveHandler, IPointerExitHandler, IPointerDownHandler, IPointerUpHandler
    {
        public Action<int> changed;
        /// <summary>What comes up under a resting mouse knows of it only when that moves or is pressed.</summary>
        public bool byMove;
        bool on, held;

        void Tell() => changed?.Invoke(!on ? 0 : held ? 2 : 1);
        public void Light(int? state) { if (state is { } wanted) changed?.Invoke(wanted); else Tell(); }
        public void OnPointerEnter(PointerEventData _) { if (byMove) return; on = true; Tell(); }
        public void OnPointerMove(PointerEventData _) { if (on) return; on = true; Tell(); }
        public void OnPointerExit(PointerEventData _) { on = false; Tell(); }
        public void OnPointerDown(PointerEventData e) { if (e.button == PointerEventData.InputButton.Left) { on = held = true; Tell(); } }
        public void OnPointerUp(PointerEventData _) { held = false; Tell(); }
    }

    /// <summary>
    /// The web client's scroll bar (ui/scrollbar.ts): positions are whole numbers, a press beside the thumb goes on a step at a
    /// time, first after 300 ms and then every 77 ms.
    /// </summary>
    sealed class WebBar : MonoBehaviour, IPointerDownHandler, IPointerUpHandler, IDragHandler
    {
        float height, length, least, offset, grab, next, pointer;
        string thumb;
        Action<float> moved;
        RectTransform button;
        bool held;
        int direction;

        /// <summary>For `length` pixels of which the bar's height is in sight, `offset` of them passed; `thumb` is the photograph's name without the state (3 at rest, 2 held), `least` its smallest height.</summary>
        public static WebBar Create(Transform parent, string area, string thumb, float x, float y, float width, float height, float length, float offset, float least, Action<float> moved)
        {
            var box = WebParts.Frame(parent, area, x, y, width, height, 5);
            box.gameObject.AddComponent<Image>().color = Color.clear;
            var bar = box.gameObject.AddComponent<WebBar>();
            (bar.height, bar.length, bar.least, bar.thumb, bar.moved, bar.offset) = (height, length, least, thumb, moved, offset);
            bar.Show();
            return bar;
        }

        float Size => Mathf.Min(height, Mathf.Max(least, height * height / length));
        float Top => Mathf.Floor((height - (Size - height * height / length)) * offset / length);

        void Show()
        {
            if (button) Destroy(button.gameObject);
            button = WebParts.Frame(transform, $"{thumb}{(held && direction == 0 ? 2 : 3)}", 0, Top, ((RectTransform)transform).sizeDelta.x, Mathf.Floor(Size), 11);
        }

        void Move(float to)
        {
            float before = offset;
            offset = Mathf.Clamp(to, 0, length - height);
            Show();
            if (offset != before) moved(offset);
        }

        /// <summary>By the wheel: back to the start from less than a step away.</summary>
        public void Turn(float by) => Move(by < 0 && offset + by < -by ? 0 : offset + by);

        float At(PointerEventData e)
        {
            RectTransformUtility.ScreenPointToLocalPointInRectangle((RectTransform)transform, e.position, e.pressEventCamera, out var local);
            return -local.y;
        }

        public void OnPointerDown(PointerEventData e)
        {
            if (e.button != PointerEventData.InputButton.Left) return;
            held = true;
            pointer = At(e);
            if (pointer >= Top && pointer <= Top + Size) { (direction, grab) = (0, pointer - Top); Show(); return; }
            direction = pointer < Top ? -1 : 1;
            next = Time.unscaledTime + 0.3f;
            Move(offset + direction * height);
        }

        public void OnDrag(PointerEventData e) { pointer = At(e); if (held && direction == 0) Move(Mathf.Max(0, pointer - grab) * length / height); }
        public void OnPointerUp(PointerEventData _) { held = false; Show(); }

        void Update()
        {
            if (!held || direction == 0 || Time.unscaledTime < next) return;
            next = Time.unscaledTime + 0.077f;
            if (pointer >= Top && pointer <= Top + Size) direction = 0; else Move(offset + direction * height);
        }
    }

    /// <summary>A list that moves by whole rows, or by whole pages of them, by the wheel or its bar.</summary>
    sealed class WebRows : MonoBehaviour, IScrollHandler
    {
        RectTransform cells;
        int columns, rows, count, stride;
        float stepX, stepY, barHeight;
        Action<RectTransform, int> fill;
        Action<int> moved;
        WebBar bar;

        /// <summary>The first row in sight, or the page.</summary>
        public int First { get; private set; }
        int Last => Mathf.Max(0, ((count + columns - 1) / columns - rows + stride - 1) / stride);

        public static WebRows Create(Transform parent, Rect at, int count, int columns, int rows, float stepX, float stepY, int first, Action<RectTransform, int> fill, Rect bar, float least, Action<int> moved = null, bool pages = false)
        {
            var box = WebUi.Box("Rows", parent, at.x, at.y, at.width, at.height);
            box.gameObject.AddComponent<Image>().color = Color.clear;
            var list = box.gameObject.AddComponent<WebRows>();
            (list.columns, list.rows, list.count, list.stepX, list.stepY, list.fill, list.stride) = (columns, rows, count, stepX, stepY, fill, pages ? rows : 1);
            list.cells = WebUi.Box("Cells", box, 0, 0, at.width, at.height);
            list.First = Mathf.Clamp(first, 0, list.Last);
            if (list.Last > 0)
                list.bar = WebBar.Create(parent, "solo/picker-bar", "solo/picker-thumb", bar.x, bar.y, bar.width, bar.height, (list.Last + 1) * bar.height, list.First * bar.height, least, offset =>
                {
                    int row = (int)(offset / bar.height + 0.001f);
                    if (row == list.First) return;
                    list.First = row;
                    list.Show();
                    list.moved?.Invoke(row);
                });
            list.barHeight = bar.height;
            list.moved = moved;
            list.Show();
            return list;
        }

        public void Show()
        {
            WebParts.Clear(cells);
            int from = First * stride * columns;
            for (int i = from; i < Mathf.Min(count, from + rows * columns); i++)
            {
                int place = i - from;
                fill(WebUi.Box("Cell", cells, place % columns * stepX, place / columns * stepY, stepX, stepY), i);
            }
        }

        public void OnScroll(PointerEventData e) { if (bar && e.scrollDelta.y != 0) bar.Turn(e.scrollDelta.y > 0 ? -barHeight : barHeight); }
    }

    /// <summary>The keys and gamepad buttons that are struck while a window is open, by the numbers of GameOptions. Escape is the page's own.</summary>
    sealed class WebKeys : MonoBehaviour
    {
        Action<int> key, button;
        public void Set(Action<int> key, Action<int> button = null) => (this.key, this.button) = (key, button);

        void Update()
        {
            int struck = GameOptions.PressedKey(), pressed = button == null ? -1 : GameOptions.PressedButton();
            if (struck > 1) key(struck); else if (pressed >= 0) button(pressed);
        }
    }

    sealed class WebWheel : MonoBehaviour, IScrollHandler
    {
        public Action<int> turned;
        public void OnScroll(PointerEventData e) { if (e.scrollDelta.y != 0) turned(e.scrollDelta.y > 0 ? -1 : 1); }
    }

    /// <summary>Does a step when pressed, after 300 ms again, and then every 77 ms.</summary>
    sealed class WebHeld : MonoBehaviour, IPointerDownHandler, IPointerUpHandler
    {
        public Action step;
        float next;
        bool held;
        public void OnPointerDown(PointerEventData _) { (held, next) = (true, Time.unscaledTime + 0.3f); step(); }
        public void OnPointerUp(PointerEventData _) => held = false;
        void Update() { if (held && Time.unscaledTime >= next) { next = Time.unscaledTime + 0.077f; step(); } }
    }
}
