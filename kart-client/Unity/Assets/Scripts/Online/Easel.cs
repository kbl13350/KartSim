using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.RegularExpressions;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// A part of a desktop page that is drawn as the web client draws its canvases: told anew what to show whenever something
    /// changes. Places that can be pressed are real buttons of that name over the picture.
    /// </summary>
    sealed class Easel : MonoBehaviour, IScrollHandler
    {
        /// <summary>A place that can be pressed.</summary>
        internal sealed class Zone : MonoBehaviour, IPointerEnterHandler, IPointerExitHandler, IPointerDownHandler, IPointerUpHandler, IDragHandler, IPointerClickHandler, ILit
        {
            public Easel board;
            public Button button;
            public bool over, held, gripped;
            public Action<Vector2> drag;
            /// <summary>For the other button of the mouse, and for the second click of two.</summary>
            public Action<Vector2> other;
            public Action twice;
            /// <summary>What happens as soon as the button goes down; a click that did not begin here does it, too.</summary>
            public Action early;
            public bool did;
            /// <summary>What a browser tells after a moment over it.</summary>
            public string title;
            public static Zone Under { get; private set; }
            /// <summary>0 at rest, 1 under the mouse, 2 pressed, 3 switched off.</summary>
            public int State => !button.interactable ? 3 : Lit;
            public int Lit => lit ?? (held && over ? 2 : over ? 1 : 0);
            int? lit;
            /// <summary>Lit by the keys, not by the mouse.</summary>
            public bool Marked => lit != null;
            public void Light(int? state) { lit = state; board.Again(); }
            public void OnPointerEnter(PointerEventData _) { over = true; Under = this; board.Again(); }
            public void OnPointerExit(PointerEventData _) { over = false; if (Under == this) Under = null; board.Again(); }
            public void OnPointerDown(PointerEventData data) { held = true; gripped = false; board.Again(); did = early != null; early?.Invoke(); drag?.Invoke(board.At(data)); }
            public void OnPointerUp(PointerEventData _) { held = false; board.Again(); }
            public void OnDrag(PointerEventData data) => drag?.Invoke(board.At(data));
            public void OnPointerClick(PointerEventData data)
            {
                if (data.button == PointerEventData.InputButton.Right) other?.Invoke(board.At(data));
                else if (data.button == PointerEventData.InputButton.Left && data.clickCount == 2) twice?.Invoke();
            }
            void OnDisable() { (over, held, lit) = (false, false, null); if (Under == this) Under = null; }
        }

        Sheet sheet, below, above;
        /// <summary>For what is painted on a race's picture as well.</summary>
        internal Sheet Sheet => sheet;
        RectTransform zones, own;
        readonly Dictionary<(string, int), Zone> known = new();
        readonly Dictionary<string, int> counts = new();
        readonly HashSet<Zone> used = new();
        Action<Easel> paint;
        bool changed = true;
        /// <summary>How large the page was when it was drawn: its frames stand on whole pixels of the screen.</summary>
        float drawn;
        float next;
        /// <summary>Where its pictures and frames are looked for before the garage's.</summary>
        public WebWindows from;
        Texture2D Look(string name) => from?.Art(name) is { } own ? own : Garage.Art(name);
        JArray[] States(string frame) => from != null && from.Frames.TryGetValue(frame, out var own) ? own : Garage.Book.frames[frame];
        /// <summary>Seconds between two pictures of something that moves; 0 when nothing does.</summary>
        public float beat;
        Vector2? resting;
        /// <summary>Nothing is lit until the mouse moves: a page of one canvas learns only then where it is.</summary>
        public void Rest() => resting = UnityEngine.InputSystem.Mouse.current?.position.ReadValue();
        /// <summary>The wheel, with the mouse's place: -1 up, 1 down.</summary>
        public Action<Vector2, int> wheel;
        /// <summary>The same in pixels, as a browser counts them.</summary>
        public Action<Vector2, float> rolled;

        /// <summary>`zoom`: how large a pixel of its places is on the page.</summary>
        public static Easel On(Transform parent, string name, Action<Easel> paint, bool clipped = false, float x = 0, float y = 0, float width = 1600, float height = 900, float zoom = 1)
        {
            var root = WebUi.Box(name, parent, x * zoom, y * zoom, width * zoom, height * zoom);
            if (clipped) root.gameObject.AddComponent<RectMask2D>();
            var board = root.gameObject.AddComponent<Easel>();
            board.own = root;
            board.sheet = board.below = new Sheet("Sheet", root, width * zoom, height * zoom) { Zoom = zoom, Usual = Slices.Soft };
            board.zones = WebUi.Box("Zones", root, 0, 0, width * zoom, height * zoom);
            board.sheet.Moved = new Vector2(-x, -y);
            (board.paint, board.corner) = (paint, new Vector2(x, y));
            return board;
        }

        /// <summary>The wheel is told wherever the mouse is on the board, not only over what can be pressed. For windows: what lies below gets no clicks.</summary>
        public Easel Whole() { gameObject.AddComponent<Image>().color = Color.clear; return this; }

        Vector2 corner;
        /// <summary>Puts a board that covers only a part of the page somewhere else.</summary>
        public void Put(float x, float y) { corner = new Vector2(x, y); own.anchoredPosition = new Vector2(x, -y) * Zoom; sheet.Moved = -corner; }
        /// <summary>All places are the page's, also on a board that covers only a part of it.</summary>
        public Vector2 Moved { set => sheet.Moved = value - corner; }
        public float Alpha { set => sheet.Alpha = value; }
        float Zoom => sheet.Zoom;
        /// <summary>See Sheet.Close.</summary>
        public bool Close { set => sheet.Close = value; }

        public void Again() => changed = true;

        void LateUpdate()
        {
            if (beat > 0 && Time.unscaledTime >= next) { changed = true; next = Time.unscaledTime + beat; }
            if (resting != null && resting != UnityEngine.InputSystem.Mouse.current?.position.ReadValue()) (resting, changed) = (null, true);
            if (UnityEngine.InputSystem.Mouse.current?.leftButton.wasPressedThisFrame == true)
            {
                if (marked && marked.board == this) (marked, changed) = (null, true);
                if (Last && Last.board == this && !Last.over) Last = null;
            }
            if (changed || own.lossyScale.x != drawn) Now();
        }

        /// <summary>What is drawn from here on lies over that thing (a stage with a kart), what was drawn before it below.</summary>
        public void Over(Transform thing)
        {
            if (above == null)
            {
                above = new Sheet("Above", own, own.sizeDelta.x, own.sizeDelta.y) { Zoom = below.Zoom, Close = below.Close, Usual = Slices.Soft };
                thing.SetParent(own, false);
                thing.SetSiblingIndex(1);
                above.Root.SetSiblingIndex(2);
                above.Begin();
            }
            sheet = above;
            sheet.Moved = -corner;
        }

        /// <summary>Draws at once, so that a new page does not stay empty for a frame.</summary>
        public Easel Now()
        {
            (changed, drawn) = (false, own.lossyScale.x);
            (sheet = below).Begin();
            sheet.Moved = -corner;
            above?.Begin();
            counts.Clear(); used.Clear(); seen.Clear();
            paint(this);
            below.End();
            above?.End();
            if (things.Count > keep) foreach (var one in things.Keys.Where(one => !seen.Contains(one)).ToArray()) { if (things[one].picture) Destroy(things[one].picture); things.Remove(one); }
            foreach (var zone in known.Values) if (!used.Contains(zone) && zone.gameObject.activeSelf) zone.gameObject.SetActive(false);
            return this;
        }

        public void OnScroll(PointerEventData data)
        {
            if (data.scrollDelta.y == 0) return;
            wheel?.Invoke(At(data), data.scrollDelta.y > 0 ? -1 : 1);
            rolled?.Invoke(At(data), Rolled.Pixels(data));
        }

        /// <summary>The mouse's place on the page.</summary>
        public Vector2 At(PointerEventData data)
        {
            RectTransformUtility.ScreenPointToLocalPointInRectangle(own, data.position, data.pressEventCamera ? data.pressEventCamera : data.enterEventCamera, out var at);
            var rect = own.rect;
            return new Vector2(at.x - rect.xMin, rect.yMax - at.y) / Zoom + corner;
        }

        /// <summary>The same now, without an event.</summary>
        public Vector2 Mouse
        {
            get
            {
                RectTransformUtility.ScreenPointToLocalPointInRectangle(own, UnityEngine.InputSystem.Mouse.current.position.ReadValue(), null, out var at);
                return new Vector2(at.x - own.rect.xMin, own.rect.yMax - at.y) / Zoom + corner;
            }
        }

        static Zone marked;
#if DEVELOPMENT_BUILD || UNITY_EDITOR
        internal static string DevMarked => marked ? marked.name : "";
#endif
        /// <summary>The button that was used last, until the mouse is pressed elsewhere: it has the browser's focus.</summary>
        public static Zone Last { get; set; }

        /// <summary>A window has closed. After a key a browser draws its frame around the button that had opened it, until the mouse is pressed.</summary>
        public static void Back(Zone opener)
        {
            if (!opener) return;
            Last = opener;
            if (Keyboard.current?.anyKey.wasPressedThisFrame == true) Mark(opener);
        }
        public static void Mark(Zone zone) { marked = zone; zone.board.Again(); }
        /// <summary>The first place of that name in the last picture.</summary>
        public Zone Find(string name) => known.TryGetValue((name, 0), out var zone) && zone && zone.gameObject.activeSelf ? zone : null;

        // ---- what a page is made of

        /// <summary>How many places to press there are so far.</summary>
        public int Pressed => used.Count;

        public Zone Press(string name, float x, float y, float width, float height, Action pressed, bool off = false)
        {
            counts.TryGetValue(name, out int number);
            counts[name] = number + 1;
            if (!known.TryGetValue((name, number), out var zone) || !zone)
            {
                var place = WebUi.Press(zones, name, 0, 0, 1, 1, null);
                zone = known[(name, number)] = place.gameObject.AddComponent<Zone>();
                (zone.board, zone.button) = (this, place.GetComponent<Button>());
                zone.button.transition = Selectable.Transition.None;
            }
            zone.transform.SetSiblingIndex(used.Count);
            used.Add(zone);
            var rect = (RectTransform)zone.transform;
            Vector2 at = new Vector2(x - corner.x, corner.y - y) * Zoom, size = new Vector2(width, height) * Zoom;
            if (rect.anchoredPosition != at) rect.anchoredPosition = at;
            if (rect.sizeDelta != size) rect.sizeDelta = size;
            zone.button.onClick.RemoveAllListeners();
            if (pressed != null) zone.button.onClick.AddListener(() => { Last = zone; Again(); pressed(); });
            zone.button.interactable = !off;
            (zone.drag, zone.early, zone.title, zone.other, zone.twice) = (null, null, null, null, null);
            if (!zone.gameObject.activeSelf) zone.gameObject.SetActive(true);
            if (zone == marked) { if (off) marked = null; else Ring(x - 5, y - 5, width + 10, height + 10, 3, 0xa3edff); }
            return zone;
        }

        /// <summary>The same for a place that answers when the button goes down.</summary>
        public Zone PressEarly(string name, float x, float y, float width, float height, Action pressed)
        {
            var zone = Press(name, x, y, width, height, null);
            zone.early = pressed;
            zone.GetComponent<PressSound>().early = true;
            zone.button.onClick.AddListener(() => { if (!zone.did) pressed(); zone.did = false; });
            return zone;
        }

        /// <summary>Whether the mouse is on the place of that name, before it is made in this picture.</summary>
        public int StateOf(string name, bool off = false) { counts.TryGetValue(name, out int number); return off ? 3 : known.TryGetValue((name, number), out var zone) && zone && zone.gameObject.activeSelf && (resting == null || zone.Marked) ? zone.Lit : 0; }

        /// <summary>The same for what is switched off, too.</summary>
        public bool Near(string name) { counts.TryGetValue(name, out int number); return known.TryGetValue((name, number), out var zone) && zone && zone.gameObject.activeSelf && zone.over; }

        public void Fill(float x, float y, float width, float height, int color, float alpha = 1) => sheet.Fill(x, y, width, height, color, alpha);

        public void Ring(float x, float y, float width, float height, float thick, int color)
        {
            Fill(x, y, width, thick, color);
            Fill(x, y + height - thick, width, thick, color);
            Fill(x, y + thick, thick, height - 2 * thick, color);
            Fill(x + width - thick, y + thick, thick, height - 2 * thick, color);
        }

        /// <summary>A field with an edge of one pixel, drawn over it: in a window of another size a second field inside the first could cover it.</summary>
        public void Edged(float x, float y, float width, float height, int edge, int ground)
        {
            Fill(x, y, width, height, ground);
            Ring(x, y, width, height, 1, edge);
        }

        /// <summary>One of the garage's pictures, at its own size unless another is given.</summary>
        public void Art(string name, float x, float y, float width = 0, float height = 0, Rect? from = null, float alpha = 1, int tint = 0xffffff)
        {
            var picture = Look(name);
            if (!picture) return;
            sheet.Draw(picture, x, y, width > 0 ? width : from?.width ?? picture.width, height > 0 ? height : from?.height ?? picture.height, from, alpha, tint);
        }

        /// <summary>A part of a picture that shares it with others, on whole pixels of the screen (ui/atlas-slice.ts).</summary>
        public void Slice(string name, float x, float y, float width, float height, Rect from) => Slice(Look(name), x, y, width, height, from);
        /// <summary>The same, of which only what lies `within` a place is seen.</summary>
        public void Slice(Texture2D picture, float x, float y, float width, float height, Rect from, Rect? within = null)
        {
            slices.Clear();
            slices.Add(new Slice(from, new Rect(x, y, width, height)));
            sheet.Draw(picture, slices, within: within);
        }

        public void Draw(Texture2D picture, float x, float y, float width, float height, Rect? from = null, float alpha = 1, int tint = 0xffffff, float turn = 0, float grow = 1) => sheet.Draw(picture, x, y, width, height, from, alpha, tint, turn, grow);

        /// <summary>See KartStage.Whole.</summary>
        public Rect Whole(float x, float y, float width, float height, out Vector2Int pixels) => KartStage.Whole((RectTransform)own.parent, new Rect(x, y, width, height), out pixels);

        /// <summary>What a camera sees that clears to nothing, and other pictures whose colours hold their alpha.</summary>
        public void Live(Texture picture, float x, float y, float width, float height) => sheet.Draw(picture, x, y, width, height, laid: KartStage.Laid);

        /// <summary>A picture in the middle of a place, as large as fits, but not more than `most` times its size.</summary>
        public void Fit(Texture2D picture, float x, float y, float width, float height, float most = 1, float alpha = 1)
        {
            if (!picture) return;
            float scale = Mathf.Min(width / picture.width, height / picture.height, most), wide = picture.width * scale, high = picture.height * scale;
            sheet.Draw(picture, x + (width - wide) / 2, y + (height - high) / 2, wide, high, null, alpha);
        }

        /// <summary>The moment of a film whose pictures stand in rows of eight.</summary>
        public void Film(GarageFilm film, int size, float x, float y, float width, float height, float wide, float high)
        {
            var picture = Garage.Art($"{film.name}-{size}");
            if (!picture) return;
            int at = (int)(Time.unscaledTime * 1000 % film.ms / film.ms * film.frames) % film.frames;
            sheet.Draw(picture, x, y, width, height, new Rect(at % 8 * wide, at / 8 * high, wide, high));
        }

        /// <summary>The same for one that plays only once, `after` seconds from its beginning on.</summary>
        public void Once(GarageFilm film, int size, float x, float y, float width, float height, float after)
        {
            int at = (int)(after * 1000 / film.ms * film.frames);
            if (at < film.frames && Garage.Art($"{film.name}-{size}") is { } picture) sheet.Draw(picture, x, y, width, height, new Rect(at % 8 * width, at / 8 * height, width, height));
        }

        /// <summary>The sign of a player at a phone, before a name in the middle of its field.</summary>
        public void Phone(string name, float x, float y, float width, float height, int px, float apart) => PhoneMark.Before(sheet, true, name, x - name.Length * apart / 2, y, width, height, px, 0);
        public void Say(string text, float x, float y, float width, float height, int px, int color, int align = -1, int rim = Sheet.NoRim, float thick = 0.8f, float alpha = 1, float apart = 0) =>
            sheet.Write(text, x, y, width, height, px, color, rim, align, alpha, thick, false, apart);

        readonly Dictionary<(int, int), (Texture2D picture, Rect box)> things = new();
        readonly HashSet<(int, int)> seen = new();
        /// <summary>How many pictures of things it may hold that it does not show just now.</summary>
        public int keep = int.MaxValue;
        void OnDestroy() { foreach (var (picture, _) in things.Values) if (picture) Destroy(picture); }

        /// <summary>An item where the web client's camera has it in a place of that width; false if it has no picture. With `side` it is a square picture in the middle of the place; `lower` than at rest.</summary>
        public bool Thing(int category, int itemId, float x, float y, float width, float height, float alpha = 1, float side = 0, float turn = 0, float lower = 0)
        {
            seen.Add((category, itemId));
            if (!things.TryGetValue((category, itemId), out var one))
            {
                var picture = ItemPicture.Look(category, itemId, out var found);
                things[(category, itemId)] = one = (picture, found);
            }
            if (!one.picture) return false;
            // What reaches over the edge of the place is cut off there.
            float scale = (side > 0 ? side : width) / 250, left = x + width / 2 + (one.box.x - 125) * scale, top = y + height / 2 + (one.box.y - 125) * scale + lower + (side > 0 ? 0 : category == 1 ? width * -0.097f : category == Server.KartSlot ? 3 : 2);
            float high = one.box.height * scale, above = Mathf.Max(0, y - top), below = Mathf.Max(0, top + high - y - height);
            float rows = one.picture.height / high;
            sheet.Draw(one.picture, left, top + above, one.box.width * scale, high - above - below, new Rect(0, above * rows, one.picture.width, (high - above - below) * rows), alpha, 0xffffff, turn);
            return true;
        }

        /// <summary>The picture of a track, drawn out to a place.</summary>
        public void Card(int card, float x, float y, float width, float height)
        {
            if (!things.TryGetValue((int.MinValue, card), out var one)) things[(int.MinValue, card)] = one = (ItemPicture.Card(card), default);
            if (one.picture) sheet.Draw(one.picture, x, y, width, height);
        }

        /// <summary>The figures of one of the original's rows of digits.</summary>
        public void Digits(WebNode node, string text, Rect place)
        {
            if (node.picture == null || Look(node.picture) is not { } digits) return;
            float wide = node.font[0], high = node.font[1], step = wide + (node.space ?? 0), whole = step * (text.Length - 1) + wide;
            float x = place.x + (node.right ? place.width - whole : node.middle ? (place.width - whole) / 2 : 0);
            int columns = Mathf.Max(1, (int)(digits.width / wide));
            foreach (char one in text)
            {
                int at = (node.letters ?? "0123456789").IndexOf(one);
                if (at >= 0) Art(node.picture, x, place.y, wide, high, new Rect(at % columns * wide, at / columns * high, wide, high));
                x += step;
            }
        }

        /// <summary>The picture of a track, at most `most` times its size.</summary>
        public void Track(int card, float x, float y, float width, float height, float most)
        {
            seen.Add((int.MinValue, card));
            if (!things.TryGetValue((int.MinValue, card), out var one)) things[(int.MinValue, card)] = one = (ItemPicture.Card(card), default);
            Fit(one.picture, x, y, width, height, most);
        }

        /// <summary>The sign of a counted thing, at most `most` times its size; without it, it fills the place.</summary>
        public bool Sign(int category, int itemId, float x, float y, float width, float height, float most = 0)
        {
            seen.Add((-category, itemId));
            if (!things.TryGetValue((-category, itemId), out var one)) things[(-category, itemId)] = one = (ItemPicture.Sign(category, itemId), default);
            if (most > 0) Fit(one.picture, x, y, width, height, most); else if (one.picture) sheet.Draw(one.picture, x, y, width, height);
            return one.picture;
        }

        readonly Dictionary<string, float> grips = new(), slid = new();
        /// <summary>A bar that is pressed beside its thumb: where, in which direction it goes, and when again.</summary>
        (float y, int way, float next) turning;

        /// <summary>The web client's bar beside a list of `count` pages (client/src/ui/scrollbar.ts). Its thumb stays where it is let go; beside it the mouse turns a page, and more while it is held.</summary>
        public void Bar(string name, float x, float y, float width, float height, int count, int position, Action<int> go)
        {
            if (count <= 1) return;
            float thumb = Mathf.Min(height, Mathf.Max(23, height / count)), range = height - (thumb - height / count);
            if (!slid.TryGetValue(name, out float at) || (int)at != position) slid[name] = at = position;
            float Top() => y + (int)(range * at / count);
            bool Holds(float mouse) => mouse >= Top() && mouse <= Top() + (int)thumb;
            void To(float next) { slid[name] = at = Mathf.Clamp(next, 0, count - 1); go((int)at); Again(); }
            var zone = Press(name, x, y, width, height, null);
            zone.drag = mouse =>
            {
                if (!zone.gripped)
                {
                    zone.gripped = true;
                    grips[name] = Holds(mouse.y) ? mouse.y - Top() : float.NaN;
                    if (float.IsNaN(grips[name])) { turning = (mouse.y, mouse.y < Top() ? -1 : 1, Time.unscaledTime + 0.3f); To(at + turning.way); return; }
                }
                if (!float.IsNaN(grips[name])) To(Mathf.Max(0, mouse.y - y - grips[name]) * count / height);
            };
            bool gripped = zone.held && zone.gripped && !float.IsNaN(grips[name]);
            if (zone.held && !gripped && turning.way != 0)
            {
                if (Time.unscaledTime > turning.next)
                {
                    To(turning.way < 0 && at < 2 ? 0 : at + turning.way);
                    turning = (turning.y, Holds(turning.y) ? 0 : turning.way, Time.unscaledTime + 0.077f);
                }
                Again();
            }
            var bar = Garage.Book.bar;
            Frame(bar[0], x, y, width, height);
            Frame(bar[gripped && zone.over ? 3 : 4], x, Top(), (int)width, (int)thumb);
        }

        /// <summary>The same beside rows of which `shown` are seen; it goes where the mouse is.</summary>
        public Zone Bar(string name, float x, float y, float width, float height, int rows, int shown, int first, Action<int> go)
        {
            int most = rows - shown;
            return most <= 0 ? null : Bar(name, x, y, width, height, (float)shown / rows, (float)first / most, part => go(Mathf.RoundToInt(part * most)));
        }
        /// <summary>The same beside a list that stops anywhere: `share` of it is seen, and it is moved by `part` (0 to 1) of what is not. Its first pixels may be `covered` by the list.</summary>
        public Zone Bar(string name, float x, float y, float width, float height, float share, float part, Action<float> go, float covered = 0)
        {
            float thumb = Mathf.Max(23, height * share), way = height - thumb, at = y + way * part;
            var zone = Press(name, x + covered, y, width - covered, height, null);
            zone.drag = mouse =>
            {
                if (!zone.gripped) grips[name] = mouse.y < at || mouse.y > at + thumb ? thumb / 2 : mouse.y - at;
                zone.gripped = true;
                go(Mathf.Clamp01((mouse.y - y - grips[name]) / way));
            };
            var bar = Garage.Book.bar;
            Frame(bar[0], x, y, width, height);
            Frame(bar[zone.held ? 3 : 4], x, (int)at, width, (int)thumb);
            return zone;
        }

        public float Wide(string text, int px) => sheet.Wide(text, px);

        // ---- words about a middle line, as they are measured on the web

        /// <summary>The sheet draws letters a little higher than they are told.</summary>
        const float Lift = 0.056f;

        public void Mid(string text, float x, float y, int px, int color, int rim = Sheet.NoRim, float thick = 0.6f, float alpha = 1, bool literal = false) =>
            sheet.Write(text, x - 400, y - 20 + px * Lift, 800, 40, px, color, rim, 0, alpha, thick, false, literal: literal);
        public void From(string text, float x, float y, int px, int color, int rim = Sheet.NoRim, float thick = 0.6f, float alpha = 1, bool literal = false) =>
            sheet.Write(text, x, y - 20 + px * Lift, 900, 40, px, color, rim, -1, alpha, thick, false, literal: literal);
        public void Upto(string text, float x, float y, int px, int color, int rim = Sheet.NoRim, float thick = 0.6f, float alpha = 1) => Say(text, x - 900, y - 20 + px * Lift, 900, 40, px, color, 1, rim, thick, alpha);
        /// <summary>The same with a shadow a pixel away.</summary>
        public void Shaded(string text, float x, float y, int px, int color, int align = -1, int shade = 0)
        {
            float left = align < 0 ? x : align == 0 ? x - 400 : x - 900, wide = align == 0 ? 800 : 900;
            y += px * Lift;
            Say(text, left + 1, y - 19, wide, 40, px, shade, align);
            Say(text, left, y - 20, wide, 40, px, color, align);
        }
        /// <summary>The thin small figures of the garage, which the browser takes from another font; how wide they are.</summary>
        public float Thin(string text, float x, float y, int color, bool toRight = false)
        {
            static float Step(char letter) => letter switch { ' ' => 3.63f, '-' => 5.92f, '(' or ')' => 6.05f, _ => 9.44f };
            float wide = text.Sum(Step);
            if (toRight) x -= wide;
            foreach (char letter in text)
            {
                var from = new Rect("0123456789+-()".IndexOf(letter) * 40, 0, 40, 48);
                if (letter != ' ') { Art("thin-digits", x, y - 4.5f, 10, 12, from, 1, 0); Art("thin-digits", x - 1, y - 5.5f, 10, 12, from, 1, color); }
                x += Step(letter);
            }
            return wide - 0.8f;
        }

        /// <summary>The words cut off with dots where they get too long.</summary>
        public string Short(string text, int px, float width)
        {
            if (Wide(text, px) <= width) return text;
            while (text.Length > 0 && Wide(text + "…", px) > width) text = text[..^1];
            return text + "…";
        }

        static readonly Regex pieces = new(@"[(（「『《【]*(?:[A-Za-z0-9_.\-/:%#+@&]+|.)[)）」』》】]*");

        /// <summary>Words in lines no longer than the place is wide; what closes a sentence never begins one.</summary>
        public List<string> Lines(string text, int px, float width) => Lines(text, width, words => Wide(words, px));
        public static List<string> Lines(string text, float width, Func<string, float> wide)
        {
            var lines = new List<string>();
            foreach (string whole in text.Split('\n', '|'))
            {
                string line = "";
                foreach (string piece in pieces.Matches(whole).Select(one => one.Value))
                {
                    if (line == "" || "，。、；：？！）》」』】,.;:?!)%".Contains(piece) || wide(line + piece) <= width) line += piece;
                    else { lines.Add(line); line = piece.TrimStart(); }
                }
                lines.Add(line);
            }
            return lines;
        }

        /// <summary>Broken at any letter, as the web client's message boxes and the windows of 故事模式 do it; each letter takes `rim` more.</summary>
        public List<string> Cut(string text, int px, float width, float rim = 0)
        {
            var lines = new List<string>();
            foreach (string whole in text.Split('\n'))
            {
                string line = "";
                float wide = 0;
                foreach (char letter in whole)
                {
                    float more = Wide(letter.ToString(), px) + rim;
                    if (line != "" && wide + more > width) { lines.Add(line); (line, wide) = ("", 0); }
                    (line, wide) = (line + letter, wide + more);
                }
                lines.Add(line);
            }
            return lines;
        }

        static readonly Regex letters = new(@"\[color[^\]]*\]|\[/color\]|[（《「『【“(]?[\s\S][，。、；：？！）》」』】”,.;:?!)%]*");

        /// <summary>The smallest pieces of a text that a line may end with: a letter with the signs that belong to it.</summary>
        public static IEnumerable<string> Letters(string text) => GameLanguage.Translate(text).Split('|', '\n').SelectMany((line, i) => letters.Matches(line).Select(one => one.Value).Prepend(i > 0 ? "|" : ""));

        /// <summary>Words with "|" wherever a line gets too long, also within a word; their colours go on in the next line.</summary>
        public string Broken(string text, int px, float width)
        {
            var made = new System.Text.StringBuilder();
            string tint = null;
            float wide = 0;
            void End() { made.Append(tint == null ? "|" : "[/color]|" + tint); wide = 0; }
            foreach (string piece in Letters(text))
            {
                if (piece == "|") { End(); continue; }
                if (piece.StartsWith("[color") || piece == "[/color]") tint = piece[1] == '/' ? null : piece;
                else
                {
                    float more = Wide(piece, px);
                    if (wide > 0 && wide + more > width) End();
                    wide += more;
                }
                made.Append(piece);
            }
            return made.ToString();
        }

        // ---- frames of the original

        /// <summary>A frame of the original (its picture, five parts and four margins) drawn out to a place, as ui/window-frame.ts does it.</summary>
        public void Frame(JArray frame, float x, float y, float width, float height)
        {
            if (frame == null || frame.Type == JTokenType.Null || width <= 0 || height <= 0) return;
            float[] caption = Box(frame[1]), left = Box(frame[2]), right = Box(frame[3]), client = Box(frame[4]), bottom = Box(frame[5]), margin = Box(frame[6]);
            // What is smaller than its corners gets smaller ones.
            float across = Mathf.Min(1, width / (left[2] + right[2])), down = Mathf.Min(1, height / (caption[3] + bottom[3]));
            float x1 = x + left[2] * across, x2 = x + width - right[2] * across, y1 = y + caption[3] * down, y2 = y + height - bottom[3] * down;
            slices.Clear();
            void Edge(float[] of, float at, float start, float end)
            {
                if (of[2] <= 0 || of[3] <= 0) return;
                if (start + end >= of[2])
                {
                    // Where the margins leave nothing between them, one column is drawn out.
                    start = Mathf.Floor((of[2] - 1) * start / (start + end) + 0.5f);
                    end = of[2] - 1 - start;
                }
                float scale = Mathf.Min(1, width / (start + end)), from = x + start * scale, to = x + width - end * scale, high = of[3] * down;
                Add(of[0] + start, of[1], of[2] - start - end, of[3], from, at, to, at + high);
                Add(of[0], of[1], start, of[3], x, at, from, at + high);
                Add(of[0] + of[2] - end, of[1], end, of[3], to, at, x + width, at + high);
            }
            Edge(caption, y, margin[0], margin[1]);
            Add(left[0], left[1], left[2], left[3], x, y1, x1, y2);
            Add(right[0], right[1], right[2], right[3], x2, y1, x + width, y2);
            Edge(bottom, y2, margin[2], margin[3]);
            Add(client[0], client[1], client[2], client[3], x1, y1, x2, y2, true);
            sheet.Draw(Look("frame-" + (string)frame[0]), slices);
        }

        static readonly List<Slice> slices = new();
        static void Add(float u, float v, float wide, float high, float left, float top, float right, float foot, bool plain = false) =>
            slices.Add(new Slice(new Rect(u, v, wide, high), Rect.MinMaxRect(left, top, right, foot), plain));

        static float[] Box(JToken numbers) => numbers.Select(number => (float)number).ToArray();

        public void Frame(string name, int state, float x, float y, float width, float height)
        {
            var states = States(name);
            Frame(states[Mathf.Min(state, states.Length - 1)], x, y, width, height);
        }

        float[] Inside(string name, float[] at)
        {
            var frame = States(name)[0];
            float[] caption = Box(frame[1]), left = Box(frame[2]), right = Box(frame[3]), bottom = Box(frame[5]);
            return new[] { at[0] + left[2], at[1] + caption[3], at[2] - left[2] - right[2], at[3] - caption[3] - bottom[3] };
        }

        // ---- windows of the original

        /// <summary>What a page adds to one of the original's windows, control by control.</summary>
        internal sealed class Hooks
        {
            /// <summary>Whether a control is shown; null leaves it to the window's own description.</summary>
            public Func<string, WebNode, bool?> visible;
            /// <summary>Its words; "" for none, null for its own.</summary>
            public Func<string, string> label;
            /// <summary>Another colour for them.</summary>
            public Func<string, int?> ink;
            /// <summary>Another picture for it; "" for none.</summary>
            public Func<string, string> picture;
            public Func<string, (Action act, bool off, bool chosen, string key)?> button;
            /// <summary>What else the place of a button answers.</summary>
            public Action<string, Zone> zone;
            /// <summary>Draws the control itself: true when nothing else is to be drawn of it.</summary>
            public Func<string, WebNode, Rect, bool> draw;
            public Action<string, Rect> after;
            /// <summary>All its words are meant, also those that look like the name of a string.</summary>
            public bool plain;
            /// <summary>Its words are one of these windows'.</summary>
            public Dictionary<string, string> strings;
            /// <summary>Words told to be in the middle of the height stand in that of the width, too: so do the windows that the web client draws without its common code.</summary>
            public bool centred;
            /// <summary>Letters with a rim stand apart, but the place of the words is taken as if they did not (bml-canvas.ts).</summary>
            public bool loose;
            /// <summary>The same in the windows of the tier races, whose words do not go down by the width of their rim.</summary>
            public bool reckoned;
            /// <summary>Everything as the web's common window has it (multiplayer-window-draw.ts): a button nobody has given something to do is switched off, colours fill places that have a frame, too, and the original's own words stand unless others are given.</summary>
            public bool common;
            /// <summary>Words where the original tells them, moved by its stringPos and broken at any letter: the friends' window is made of the browser's own boxes (messenger-dom.ts).</summary>
            public bool boxes;
        }

        static readonly HashSet<string> spoken = new() { "Label", "ColorLabel", "TextButton", "ImageButton", "ImageBoardButton", "Edit" };
        static readonly Regex code = new(@"^\[?\w+\]?$|^0\(-\)$|^\s*$", RegexOptions.ECMAScript);

        /// <summary>Draws one of the original's windows, moved by (dx, dy), as the web client's BmlCanvas does.</summary>
        public void Tree(WebNode node, Hooks hooks, float dx = 0, float dy = 0)
        {
            string name = node.name ?? "";
            if (!(hooks.visible?.Invoke(name, node) ?? !node.hidden)) return;
            float x = node.at[0] + dx, y = node.at[1] + dy, width = node.at[2], height = node.at[3];
            var place = new Rect(x, y, width, height);
            if (hooks.draw != null && hooks.draw(name, node, place)) return;
            if (!hooks.common && node.color != null && node.picture == null && node.frame == null && node.kind is "Panel" or "Window" && node.color != null && node.frame == null) { var (rgb, alpha) = Ink(node.color); Fill(x, y, width, height, rgb, alpha); }
            var pressed = hooks.button?.Invoke(name);
            int state = pressed is { } one ? one.off ? 3 : one.chosen ? 2 : StateOf(one.key ?? name) : hooks.common && node.kind.Contains("Button") ? 3 : 0;
            if (node.frame == "TextButton" && name == "okButton") Frame(Garage.Book.buttons["action" + new[] { "Normal", "MouseOn", "Clicked", "Disabled" }[state]], x, y, width, height);
            else if (node.frame != null) Frame(node.frame, node.frame == "CaptionDialog" ? 0 : state, x, y, width, height);
            if (hooks.common && node.color != null) { var (rgb, alpha) = Ink(node.color); Fill(x, y, width, height, rgb, alpha); }
            string other = hooks.picture?.Invoke(name);
            if (other != null) { if (other != "") Picture(other, node, x, y, width, height); }
            else if (node.series != null && (hooks.common || hooks.boxes) && Look(node.series[state] ?? node.series[0]) is { } look) Art(node.series[state] ?? node.series[0], x + (width - look.width) / 2f, y + (height - look.height) / 2f);
            else if (node.series != null) Art(node.series[state] ?? node.series[0], x, y, width, height);
            else if (node.kind == "CharPanel") { if (node.picture != null && node.text is { Length: > 0 }) Art(node.picture, x, y, node.font[0], node.font[1], new Rect(node.letters.IndexOf(node.text[0]) * node.font[0], 0, node.font[0], node.font[1])); }
            else if (node.picture != null && node.kind == "ImageButton" && Look(node.picture) is { } own) Art(node.picture, x + (width - own.width) / 2, y + (height - own.height) / 2);
            else if (node.picture != null) Picture(node.picture, node, x, y, width, height);
            if (node.kind == "CaptionWindow" && node.frame != null && (hooks.label?.Invoke(name) ?? node.text) is { Length: > 0 } title)
            {
                var caption = Box(States(node.frame)[0][1]);
                Rich(title, x, y + (node.shift?.Length > 1 ? node.shift[1] - 1 : 1), width, caption[3], 20, 0xffffff, 0, true, Sheet.NoRim);
            }
            hooks.after?.Invoke(name, place);
            if (spoken.Contains(node.kind))
            {
                string words = hooks.label?.Invoke(name) ?? (hooks.common ? node.text ?? "" : node.text == null || !hooks.plain && code.IsMatch(node.text) && !Regex.IsMatch(node.text, @"^\d+$") ? "" : node.text);
                if (words != "") Label(node, words, node.frame != null && !hooks.common && !hooks.boxes ? Inside(node.frame, new[] { x, y, width, height }) : new[] { x, y, width, height }, state, hooks);
            }
            if (pressed is { } press)
            {
                var made = Press(press.key ?? (name == "" ? "Button" : name), x, y, width, height, press.act, press.off);
                hooks.zone?.Invoke(name, made);
            }
            foreach (var part in node.parts ?? Array.Empty<WebNode>()) Tree(part, hooks, dx, dy);
        }

        void Picture(string name, WebNode node, float x, float y, float width, float height)
        {
            if (node.uv is { Length: 4 } uv) Slice(name, x, y, width, height, Rect.MinMaxRect(uv[0], uv[1], uv[2], uv[3])); else Art(name, x, y, width, height);
        }

        public static (int rgb, float alpha) Ink(string text)
        {
            if (text == null || text == "white") return (0xffffff, 1);
            if (text == "black") return (0, 1);
            if (text == "yellow") return (0xffff00, 1);
            var v = Regex.Matches(text, @"[\d.]+").Select(one => float.Parse(one.Value, CultureInfo.InvariantCulture)).ToArray();
            return v.Length < 3 ? (0xffffff, 1) : ((int)v[0] << 16 | (int)v[1] << 8 | (int)v[2], v.Length > 3 ? v[3] : 1);
        }

        /// <summary>The words of a control on another place than its own.</summary>
        public void Words(WebNode node, string words, Rect at) => Label(node, words, new[] { at.x, at.y, at.width, at.height }, 0, usual);
        static readonly Hooks usual = new();

        void Label(WebNode node, string words, float[] at, int state, Hooks hooks)
        {
            bool literal = node.name is "myRid" or "friendRid" or "rid" or "clubName";
            if (!literal) words = GameLanguage.Translate(words);
            string align = (node.align ?? (node.kind == "TextButton" ? "center" : "")).ToLowerInvariant();
            bool button = node.kind is "TextButton" or "ImageButton", center = button && !(hooks.common && node.align != null) || align.Contains("hcenter") || align.Contains("center") && (hooks.centred || !align.Contains("vcenter")) && (!hooks.common || align == "center");
            var (rgb, alpha) = Ink(hooks.common && node.kind != "TextButton" ? node.colors?[0] : node.colors?[state] ?? node.colors?[0]);
            if (hooks.ink?.Invoke(node.name ?? "") is { } ink) rgb = ink;
            if (hooks.boxes)
            {
                int px = node.size ?? 14;
                float dx = node.shift?[0] ?? 0, dy = node.shift is { Length: > 1 } ? node.shift[1] : 0, wide = at[2] - dx, step = px * 1.2f;
                var lines = (node.wrap == true ? Broken(words, px, wide) : words).Split('|');
                float top = at[1] + dy + (align.Contains("center") && align != "hcenter" ? (at[3] - dy - lines.Length * step) / 2 : 0);
                for (int i = 0; i < lines.Length; i++) Rich(lines[i], at[0] + dx, top + i * step, wide, step, px, rgb, align.Contains("right") ? 1 : align is "center" or "hcenter" ? 0 : -1, true, Sheet.NoRim, alpha);
                return;
            }
            if (hooks.reckoned && node.stroke > 0)
            {
                Rich(words, at[0] + node.stroke.Value, at[1], at[2], at[3], node.size ?? 14, rgb, align.Contains("right") ? 1 : align.Contains("left") ? -1 : center ? 0 : -1, button || align.Contains("vcenter") || align == "center",
                    Ink(node.rim ?? "black").rgb, alpha, thick: 0.55f, apart: 2 * node.stroke.Value);
                return;
            }
            if (hooks.centred || hooks.common)
            {
                // Letters set one by one from whole pixels on; words higher than their place begin at its upper edge.
                int px = node.size ?? 14, rim = (int)(node.stroke ?? 0);
                float wide = Wide(words, px) + 2 * rim * words.Length, high = (int)(1.448f * px + 2 * rim), room = at[3] - high;
                float left = Mathf.Floor(at[0] + (at[2] - wide) * (center ? 0.5f : align.Contains("right") ? 1 : 0)) + rim;
                float top = Mathf.Floor(at[1] + (button || align.Contains("vcenter") || align == "center" ? (hooks.common && button ? room : Mathf.Max(0, room)) / 2 : 0)) + rim;
                sheet.Write(words, left, top + px * Lift, wide + 4, px + 6, px, rgb, rim > 0 ? Ink(node.rim ?? "black").rgb : Sheet.NoRim, -1, alpha, 0.55f, false, 2 * rim, literal: literal);
                return;
            }
            if (node.stroke > 0)
            {
                // The web client sets letters with a rim one by one. (There runs of other colours lie over each other then; here they follow each other.)
                int px = node.size ?? 14;
                int rim = node.stroke.Value;
                if (hooks.loose) { Rich(words, at[0] + rim, at[1] + rim, at[2], at[3], px, rgb, align.Contains("right") ? 1 : align.Contains("left") ? -1 : center ? 0 : -1, button || align.Contains("vcenter") || align == "center", Ink(node.rim ?? "black").rgb, alpha, 6, 0.55f, 2 * rim); return; }
                if (tinted.IsMatch(words)) { Rich(words, at[0], at[1], at[2], at[3], px, rgb, align.Contains("right") ? 1 : center ? 0 : -1, true, Ink(node.rim ?? "black").rgb, alpha); return; }
                float drop = align is "left" or "right" ? (int)(px * 1.16f) - px * 0.436f - 0.4f - at[3] / 2
                    : align.Contains("bottom") ? 12 - at[3] / 2 : 0;  // "bottom|hcenter" is no word it knows: it begins at the top
                var several = words.Split('|');
                for (int i = 0; i < several.Length; i++) sheet.Write(several[i], at[0], at[1] + drop + px * Lift + (i - (several.Length - 1) / 2f) * (px + 6), at[2], at[3], px, rgb, Ink(node.rim ?? "black").rgb, center ? 0 : align.Contains("right") ? 1 : -1, alpha, 0.55f, false, 2 * rim);
                return;
            }
            Rich(words, at[0], at[1], at[2], at[3], node.size ?? 14, rgb, align.Contains("right") ? 1 : align.Contains("left") ? -1 : center ? 0 : -1, button || align.Contains("vcenter") || align == "center", Sheet.NoRim, alpha);
        }

        static readonly Regex tinted = new(@"\[color:\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*\]");

        /// <summary>Words in lines parted by "|", with other colours between [color:a r g b] and [/color].</summary>
        public void Rich(string text, float x, float y, float width, float height, int px, int color, int align, bool middle, int rim = Sheet.NoRim, float alpha = 1, int gap = 6, float thick = 0.6f, float apart = 0)
        {
            var lines = GameLanguage.Translate(text).Split('|');
            float line = px + gap;
            y += px * Lift + (middle ? (height - lines.Length * line) / 2 : (int)(px * 1.16f) - px * 0.436f - 0.4f - line / 2);
            foreach (string whole in lines)
            {
                var runs = new List<(string text, int color)>();
                for (string rest = whole; rest != "";)
                {
                    var open = tinted.Match(rest);
                    if (!open.Success) { runs.Add((rest, color)); break; }
                    if (open.Index > 0) runs.Add((rest[..open.Index], color));
                    rest = rest[(open.Index + open.Length)..];
                    int close = rest.IndexOf("[/color]", StringComparison.Ordinal);
                    runs.Add((close < 0 ? rest : rest[..close], int.Parse(open.Groups[2].Value) << 16 | int.Parse(open.Groups[3].Value) << 8 | int.Parse(open.Groups[4].Value)));
                    rest = close < 0 ? "" : rest[(close + 8)..];
                }
                float wide = runs.Sum(run => Wide(run.text, px)), at = align == 0 ? x + (width - wide) / 2 : align > 0 ? x + width - wide : x;
                foreach (var run in runs) { sheet.Write(run.text, at, y, Wide(run.text, px), line, px, run.color, rim, -1, alpha, thick, false, apart); at += Wide(run.text, px) + apart * run.text.Length; }
                y += line;
            }
        }
    }
}
