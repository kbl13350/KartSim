using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>Something that looks another way with the mouse on it: it can be made to look so without, or null for how the mouse stands to it.</summary>
    interface ILit { void Light(int? state); }

    /// <summary>
    /// The browser's focus on the lobby, the single player pages, the menu and the small windows: Tab goes from place to place in the web
    /// page's order, Enter and Space press the one that has come to have it. A line around it is only there after a key.
    /// </summary>
    sealed partial class DesktopPages
    {
        /// <summary>What has the focus, whether a line tells so, and whether its button is lit until the mouse moves. It outlives the page: the bar is on the next one too.</summary>
        sealed class FocusOn
        {
            public string name;
            /// <summary>Where Tab goes when nothing has it, and where it goes after a press beside all places.</summary>
            public string next, first;
            public bool shown, lit;
        }

        /// <summary>A place the focus can come to. Without a `rim` its button is lit.</summary>
        sealed class Stop { public string name; public RectTransform place; public Func<RectTransform, GameObject> rim; public Action reached; }

        readonly FocusOn onPage = new();

        /// <summary>A window has closed with the focus in it, which the browser gives to nothing else: Tab goes on where the page of the web ends.</summary>
        void Unfocus() => (onPage.name, onPage.next) = (null, "Language");

        /// <summary>
        /// On a window of the original's, none of whose buttons has the focus at first. The button of the page that has it keeps the keys, until
        /// the mouse is pressed in the window; without such a one Tab comes into it.
        /// </summary>
        [DefaultExecutionOrder(-1)]  // the window hears of the same press
        sealed class Beside : MonoBehaviour
        {
            public readonly FocusOn now = new();
            public bool below;
            void Update() => below &= Mouse.current?.leftButton.wasPressedThisFrame != true;
        }

        /// <summary>Keeps on every page whether a key or the mouse was used last.</summary>
        [DefaultExecutionOrder(-1)]  // before those that ask
        sealed class LastUsed : MonoBehaviour
        {
            void Update()
            {
                bool key = Keyboard.current?.anyKey.wasPressedThisFrame == true;
                if (key || Mouse.current?.leftButton.wasPressedThisFrame == true) WebFocus.byKey = key;
                WebFocus.typed |= key;
            }
        }

        sealed class WebFocus : MonoBehaviour
        {
            /// <summary>What was used last, and whether a key was since one of the page's own buttons was pressed: a window drawn over it leaves the browser believing in the keys.</summary>
            public static bool byKey, typed;
            FocusOn now;
            Func<IEnumerable<Stop>> stops;
            Func<bool> heard;
            /// <summary>Whether the mouse has done enough to put the light out.</summary>
            Func<bool> quits;
            /// <summary>Its places are buttons of the web page itself, not only drawn ones.</summary>
            public bool pages;
            bool had;
            Vector2 mouse;
            GameObject ring;
            RectTransform ringed, lit;

            public static WebFocus Add(Component on, FocusOn now, Func<IEnumerable<Stop>> stops, Func<bool> heard = null, Func<bool> quits = null)
            {
                var focus = on.gameObject.AddComponent<WebFocus>();
                (focus.now, focus.stops, focus.heard, focus.quits, focus.mouse) = (now, stops, heard ?? (() => !Dropped.Open), quits, Pointer);
                return focus;
            }

            static Vector2 Pointer => Mouse.current?.position.ReadValue() ?? default;
            Stop Find() => now.name == null ? null : stops().FirstOrDefault(one => one.name == now.name);

            /// <summary>Does what the place is for that has the focus, or `other` when none has it.</summary>
            public void Press(Action other = null)
            {
                if (Find()?.place.GetComponentInParent<Button>() is { } button)
                {
                    if (button.TryGetComponent<PressSound>(out var sound)) sound.Pressed();
                    button.onClick.Invoke();
                }
                else other?.Invoke();
            }

            /// <summary>The page gives the focus to that place, which may still have to be drawn.</summary>
            public void Give(string name) => (now.name, now.lit, mouse) = (name, true, Pointer);

            void To(Stop stop)
            {
                if (Find()?.place is { } before && before && before.TryGetComponent<InputField>(out var left)) left.DeactivateInputField();
                (now.name, now.shown, now.lit) = (stop.name, true, stop.rim == null);
                mouse = Pointer;
                if (stop.place.TryGetComponent<InputField>(out var field)) field.ActivateInputField();
                stop.reached?.Invoke();
            }

            public void Step(int by)
            {
                var all = stops().ToArray();
                if (all.Length == 0) return;
                int at = Array.FindIndex(all, one => one.name == now.name), begin = Mathf.Max(0, Array.FindIndex(all, one => one.name == now.next));
                To(all[at < 0 ? by > 0 ? begin : (begin + all.Length - 1) % all.Length : (at + by + all.Length) % all.Length]);
            }

            void Pointed()
            {
                var under = new List<RaycastResult>();
                EventSystem.current.RaycastAll(new PointerEventData(EventSystem.current) { position = Pointer }, under);
                // A box to tick and its row are two places, and the row lies over the box.
                var hit = under.Count == 0 ? null : stops().LastOrDefault(one => under[0].gameObject.transform.IsChildOf(one.place.name == "Place" ? one.place.parent : one.place));
                now.shown &= hit != null && hit.name == now.name;  // the browser keeps the line around what has it already
                (now.name, now.next, now.lit) = (hit?.name, hit == null ? now.first : null, false);
                if (hit != null && pages && !now.shown) typed = false;
            }

            void Update()
            {
                var (keys, push) = (Keyboard.current, Mouse.current?.leftButton.wasPressedThisFrame == true);
                bool key = keys?.anyKey.wasPressedThisFrame == true, mine = !City.OverPages && heard();
                if (mine != had) { had = mine; now.shown = mine && byKey; return; }  // the key that brought it back is used up
                if (!mine) return;
                if (push) { Pointed(); return; }
                if (!key) return;
                now.shown |= Find()?.rim != BarRim;  // the bar draws its line only when the focus comes
                if (GetComponent<WebKeys>()) return;  // the settings hand on what they do not need themselves
                if (keys.tabKey.wasPressedThisFrame) Step(keys.shiftKey.isPressed ? -1 : 1);
                else if (GetComponent<HomeKeys>()) return;  // and other windows Enter
                else if (keys.enterKey.wasPressedThisFrame || keys.numpadEnterKey.wasPressedThisFrame || keys.spaceKey.wasPressedThisFrame) { HomeKeys.Take(); Press(); }
                else if ((keys.upArrowKey.wasPressedThisFrame || keys.downArrowKey.wasPressedThisFrame) && now.name?.StartsWith(Shortcut) == true)
                {
                    var rows = stops().Where(one => one.name.StartsWith(Shortcut)).ToArray();
                    To(rows[(Array.FindIndex(rows, one => one.name == now.name) + (keys.downArrowKey.wasPressedThisFrame ? 1 : rows.Length - 1)) % rows.Length]);
                }
            }

            void LateUpdate()
            {
                if (now.lit && Pointer != mouse && (quits == null || quits())) now.lit = false;
                var stop = now.shown || now.lit ? Find() : null;
                var light = now.lit && stop is { rim: null } ? stop.place : null;
                if (light != lit || light && !lit)
                {
                    foreach (var one in stops().Where(one => one.rim == null))
                        foreach (var part in one.place.GetComponents<ILit>()) part.Light(!light ? null : one.place == light ? 1 : 0);
                    lit = light;
                }
                var round = now.shown && had && stop is { rim: { } } ? stop.place : null;
                if (round == ringed && (bool)round == (bool)ring) return;
                if (ring) Destroy(ring);
                ring = round ? stop.rim(ringed = round) : null;
                if (!round) ringed = null;
            }

            void OnDisable() { if (ring) Destroy(ring); }
        }

        // ---- the places of the pages

        const string Shortcut = "→", Gear = "Head/快速进入设置";
        readonly List<RectTransform> tray = new();
        Action<int> markShortcut;

        /// <summary>The bar's buttons draw the line within themselves.</summary>
        static GameObject BarRim(RectTransform place) => Rim(place, 2, 0xa3edff);

        /// <summary>The garage's stands around a place, see Easel.Mark.</summary>
        static GameObject GarageRim(RectTransform place)
        {
            var around = WebUi.Box("Rim", place, -5, -5, place.sizeDelta.x + 10, place.sizeDelta.y + 10);
            Rim(around, 3, 0xa3edff);
            return around.gameObject;
        }

        static GameObject Rim(RectTransform place, float thick, int color)
        {
            float width = place.rect.width, height = place.rect.height;
            var box = WebUi.Box("Rim", place, 0, 0, width, height);
            void Line(float x, float y, float wide, float high) => WebUi.Fill(box, x, y, wide, high, WebUi.Hex(color));
            Line(0, 0, width, thick);
            Line(0, height - thick, width, thick);
            Line(0, thick, thick, height - 2 * thick);
            Line(width - thick, thick, thick, height - 2 * thick);
            return box.gameObject;
        }

        /// <summary>The browser's line around the whole of a window that has just come and takes the focus, after a key; `until` that field gets it.</summary>
        internal static void Outline(RectTransform window, InputField until = null) =>
            Rim(window, 1 / window.lossyScale.x, 0x005fcc).AddComponent<Outlined>().until = until;

        sealed class Outlined : MonoBehaviour
        {
            public InputField until;
            void Update() { if (until && until.isFocused) Destroy(gameObject); }
        }

        /// <summary>
        /// The lobby's yellow line of 0.3 hundredths of its height, 0.2 away from the place, whose corners are `round`. The browser cuts both to
        /// whole pixels and begins at whole ones too; `within` it lies inside of the edge.
        /// </summary>
        static Func<RectTransform, GameObject> Yellow(float round = 0, bool within = false) => place =>
        {
            float scale = place.lossyScale.y, line = Mathf.Max(1, Mathf.Floor(2.502f * scale + 0.01f)), gap = within ? -line : Mathf.Floor(1.668f * scale + 0.01f), more = line + gap;
            var corners = new Vector3[4];
            place.GetWorldCorners(corners);
            float left = Mathf.Round(corners[0].x), right = Mathf.Round(corners[2].x), low = Mathf.Round(corners[0].y), high = Mathf.Round(corners[2].y);
            int width = (int)(right - left + 2 * more), height = (int)(high - low + 2 * more);
            float curve = round == 0 ? 0 : Mathf.Max(0, round * scale + more);
            var texture = new Texture2D(width, height, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp, name = "Rim" };
            var dots = new Color32[width * height];
            for (int i = 0; i < dots.Length; i++)
            {
                var from = new Vector2(Mathf.Abs(i % width + 0.5f - width / 2f) - width / 2f + curve, Mathf.Abs(i / width + 0.5f - height / 2f) - height / 2f + curve);
                float inside = curve - Vector2.Max(from, Vector2.zero).magnitude - Mathf.Min(0, Mathf.Max(from.x, from.y));
                dots[i] = WebUi.Hex(0xffe66b, Mathf.Clamp01(inside + 0.5f) * Mathf.Clamp01(line - inside + 0.5f));
            }
            texture.SetPixels32(dots);
            texture.Apply(false, true);
            var image = WebUi.Draw(place, texture, 0, 0, width / scale, height / scale);
            image.transform.position = new Vector3(left - more, high + more);
            image.gameObject.AddComponent<OwnPicture>().texture = texture;
            return image.gameObject;
        };

        /// <summary>Two places nobody sees come before the bar: the web page's button back from a race, and what the game is drawn on.</summary>
        const string PlayField = "PlayField";
        IEnumerable<Stop> Unseen() => new[] { "Back", PlayField }.Select(name => new Stop { name = name, place = (RectTransform)page.Find("Unseen"), rim = place => WebUi.Box("Rim", place, 0, 0, 0, 0).gameObject });

        IEnumerable<Stop> BarStops() => tray.Select(one => new Stop { name = one.name, place = one, rim = BarRim });

        IEnumerable<Stop> LobbyStops()
        {
            Stop At(Transform on, string name, Func<RectTransform, GameObject> rim) => on.Find(name) is RectTransform place && place.gameObject.activeSelf ? new Stop { name = name, place = place, rim = rim } : null;
            IEnumerable<Stop> All()
            {
                if (page.Find("Top") is { } top) { yield return At(top, "Account", Yellow(3.34f)); yield return At(top, "资源下载", Yellow(4)); }
                yield return At(list, Gear, Yellow(2.5f));
                foreach (Transform row in list.Find("Rows"))
                    yield return new Stop { name = Shortcut + row.name, place = (RectTransform)row.Find("Place"), rim = Yellow(), reached = () => markShortcut(row.GetSiblingIndex()) };
                yield return At(carousel, "Film", Yellow(4.17f, true));
                yield return At(carousel, "Link", Yellow(4.17f, true));
                foreach (Transform dot in carousel) if (dot.name.StartsWith("Picture ")) yield return new Stop { name = dot.name, place = (RectTransform)dot.Find("Place"), rim = Yellow(4.17f) };
                foreach (Transform board in boards) if (board.GetComponent<Button>()) yield return new Stop { name = "Board" + board.localPosition.y, place = (RectTransform)board, rim = Yellow(3.34f) };
                foreach (var one in eventBox.GetComponentsInChildren<Button>()) yield return new Stop { name = one.name, place = (RectTransform)(one.transform.Find("Place") ?? one.transform), rim = Yellow() };
                if (languageBox) yield return new Stop { name = "Language", place = (RectTransform)languageBox.GetComponentInChildren<Clicked>().transform, rim = LanguageRim };
            }
            return All().Where(one => one != null).Concat(Unseen()).Concat(BarStops());
        }

        static GameObject LanguageRim(RectTransform place)
        {
            var ring = UnityEngine.Object.Instantiate(place.Find("Ring").gameObject, place, false);
            ring.transform.SetAsFirstSibling();
            ring.SetActive(true);
            return ring;
        }

        /// <summary>The page whose places are there, and the one before it; none when that was a page without.</summary>
        string placed, before;

        /// <summary>The page hears the keys while nothing is open over it.</summary>
        void PageFocus(Func<IEnumerable<Stop>> stops)
        {
            var mine = page;
            WebUi.Box("Unseen", page, 0, 0, 0, 0);
            // What had the focus went with its page. The bar is on every one, the row of 单人游戏 on several.
            if (before != view && tray.All(one => one.name != onPage.name) && (before == null || stops().All(one => one.name != onPage.name))) (onPage.name, onPage.next) = (null, null);
            placed = view;
            WebFocus.Add(page, onPage, stops, () => page == mine && server.LoggedIn && (!dialog || dialog.TryGetComponent<Beside>(out var window) && window.below) && !menu && !giftBox && !behind && !Dropped.Open).pages = true;
        }

        /// <summary>Tab, Enter and Escape on such a window: without the focus in it Escape does nothing. `first` has it at once, and Enter does `enter` whatever has it.</summary>
        WebFocus BesideFocus(RectTransform window, Action leave, Func<IEnumerable<Stop>> stops = null, string first = null, Action enter = null)
        {
            var beside = window.gameObject.AddComponent<Beside>();
            var now = beside.now;
            (now.name, beside.below) = (first, first == null && onPage.name != null);
            stops ??= () => Places(window, null).Where(one => !one.name.StartsWith("≡"));
            var focus = WebFocus.Add(window, now, () => beside.below ? Enumerable.Empty<Stop>() : stops(), () => stack.Count > 0 && stack[^1] == window);
            window.GetComponent<HomeKeys>().Set(() => { if (now.name != null) leave(); }, () => { if (enter == null || Keyboard.current.spaceKey.wasPressedThisFrame) focus.Press(); else if (now.name != null) enter(); });
            return focus;
        }

        static Stop Typed(InputField field) => new() { name = field.name, place = (RectTransform)field.transform };

        /// <summary>The buttons of a window by their names.</summary>
        static IEnumerable<Stop> Named(Transform window, params string[] names) =>
            names.Select(name => window.Cast<Transform>().FirstOrDefault(child => child.name == name)).Where(place => place).Select(place => new Stop { name = place.name, place = (RectTransform)place });
    }
}
