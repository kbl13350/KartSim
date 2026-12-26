using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;

namespace KartClient
{
    /// <summary>
    /// The keyboard in the shop, as the browser and the web client's shop-view.ts and shop-buy-dialog.ts have it: one place has the focus, and
    /// a yellow line is around it when the player last touched a key and not the mouse.
    /// </summary>
    sealed partial class DesktopPages
    {
        sealed class Spot
        {
            public string name;
            public Rect at;
            public Action press;
            public ShopItem item;
            public bool off, stepped;  // stepped: only the arrow keys go there, not Tab
            public int way;  // 1: Tab comes there only forwards, -1: only back
        }

        readonly List<Spot> around = new(), rows = new(), cells = new(), finds = new(), inWindow = new();
        /// <summary>What the keys do in the buying window.</summary>
        Action<Key> windowKeys;
        Action relight;
        RectTransform ring;
        string focus;
        bool byKey;

        static Spot At(string name, float x, float y, float width, float height, Action press) => new() { name = name, at = new Rect(x, y, width, height), press = press };

        IEnumerable<Spot> Spots => dialog ? inWindow : around.Concat(rows).Concat(cells).Concat(finds);
        Spot Focused => focus == null ? null : Spots.FirstOrDefault(one => one.name == focus);
        /// <summary>The card the keyboard is on.</summary>
        ShopItem Keyed => byKey ? Focused?.item : null;

        void Focus(string name)
        {
            var before = Focused?.item;
            focus = name;
            if (Focused?.item is { } item) { hovered = false; Activate(item); }
            else if (before != null && active == before) Activate(null);
            Ring();
            relight?.Invoke();
        }

        void Ring()
        {
            if (ring) UnityEngine.Object.Destroy(ring.gameObject);
            if (!byKey || focus is "field" or "away" || Focused is not { off: false } spot) return;
            const float line = 5 / 3f, gap = 5 / 6f;
            var at = new Rect(spot.at.x - gap - line, spot.at.y - gap - line, spot.at.width + 2 * (gap + line), spot.at.height + 2 * (gap + line));
            ring = WebUi.Box("Focus", dialog ? dialog : page, at.x, at.y, at.width, at.height);
            foreach (var (x, y, width, height) in new[] { (0, 0, at.width, line), (0, at.height - line, at.width, line), (0, line, line, at.height - 2 * line), (at.width - line, line, line, at.height - 2 * line) })
                WebUi.Fill(ring, x, y, width, height, WebUi.Hex(0xffe66b));
            if (!dialog) ring.SetSiblingIndex(finder.GetSiblingIndex() + 1);
        }

        /// <summary>The mouse was pressed: what is under it gets the focus.</summary>
        void Pointed()
        {
            var mouse = ShopUi.Pointer(page);
            Spot Under() => Spots.LastOrDefault(one => one.at.Contains(mouse));
            byKey &= focus != null && Under() is { off: false } same && same.name == focus;  // the browser keeps the line around what has it already
            if (dialog) pressedInWindow?.Invoke(mouse);
            var spot = Under();
            Focus(spot is { off: false } ? spot.name : null);
        }

        void Typed(Key key)
        {
            if (!byKey) { byKey = true; Ring(); relight?.Invoke(); }
            if (dialog) { windowKeys?.Invoke(key); return; }
            if (key == Key.Tab) { Step(); return; }
            if (findField && findField.isFocused) return;
            int by = key switch { Key.LeftArrow => -1, Key.RightArrow => 1, Key.UpArrow => -3, Key.DownArrow => 3, _ => 0 };
            if (key is Key.PageUp or Key.PageDown) { Scroll(line + (key == Key.PageDown ? 3 : -3)); ToCard(0); }
            else if (key is Key.Enter or Key.NumpadEnter or Key.Space) Focused?.press();
            else if (by == 0 || focus == null) return;
            else if (focus.StartsWith("card:")) Walk(by);
            else if (by is 1 or -1 && rows.Any(one => one.name == focus))
            {
                var row = rows.Where(one => !one.off && one.name[..4] == focus[..4]).ToArray();
                var next = row[(Array.FindIndex(row, one => one.name == focus) + by + row.Length) % row.Length];
                Focus(next.name);
                next.press();
            }
        }

        void Step()
        {
            bool back = Keyboard.current.shiftKey.isPressed;
            // The buttons of a card are only there while it is lit.
            var all = Spots.Where(one => one.name == focus || !one.off && !one.stepped && one.way != (back ? 1 : -1) && (dialog || one.name[..4] is not ("buy:" or "give") || one.item == Focused?.item)).ToArray();
            if (all.Length == 0) return;
            int at = Array.FindIndex(all, one => one.name == focus);
            if (findField) findField.DeactivateInputField();
            Focus(all[at < 0 ? back ? all.Length - 1 : 0 : (at + (back ? all.Length - 1 : 1)) % all.Length].name);
            if (focus == "field") { findField.whole = true; findField.Select(); }
        }

        Spot[] Faces => cells.Where(one => one.name.StartsWith("card:")).ToArray();

        void ToCard(int index)
        {
            var faces = Faces;
            if (faces.Length > 0) Focus(faces[Mathf.Clamp(index, 0, faces.Length - 1)].name);
        }

        /// <summary>From card to card; past the last row in sight the goods move on by one.</summary>
        void Walk(int by)
        {
            var faces = Faces;
            int at = Array.FindIndex(faces, one => one.name == focus), before = line;
            if (at + by >= 0 && at + by < faces.Length) { ToCard(at + by); return; }
            Scroll(line + Math.Sign(by));
            if (line != before) ToCard(by switch { 1 => 6, 3 => 6 + at % 3, -1 => 2, _ => at % 3 });
        }

        /// <summary>Hands the keys and the presses of the mouse to the page; what is held down repeats.</summary>
        sealed class ShopKeys : MonoBehaviour
        {
            static readonly Key[] heard = { Key.LeftArrow, Key.RightArrow, Key.UpArrow, Key.DownArrow, Key.PageUp, Key.PageDown, Key.Tab, Key.Enter, Key.NumpadEnter, Key.Space };
            public DesktopPages pages;
            Key held;
            float next;

            void Update()
            {
                if (pages.giftBox || pages.menu || pages.spared || Writing) return;
                if (UnityEngine.InputSystem.Pointer.current?.press.wasPressedThisFrame == true) pages.Pointed();
                var keys = Keyboard.current;
                if (keys == null) return;
                if (held != Key.None && !keys[held].isPressed) held = Key.None;
                foreach (var key in heard)
                {
                    if (keys[key].wasPressedThisFrame) next = Time.unscaledTime + 0.5f;
                    else if (key != held || Time.unscaledTime < next) continue;
                    else next = Time.unscaledTime + 0.05f;
                    held = key is Key.Enter or Key.NumpadEnter or Key.Space ? Key.None : key;
                    pages.Typed(key);
                    return;
                }
                // Any other key shows where the focus is too.
                if (keys.anyKey.wasPressedThisFrame) pages.Typed(Key.None);
            }
        }
    }
}
