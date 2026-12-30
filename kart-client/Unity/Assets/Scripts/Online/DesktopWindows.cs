using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>What the original's windows have in common in the web client (te in its library.js, ui/game-popups.ts, ui/multiplayer-window-combo.ts).</summary>
    sealed partial class DesktopPages
    {
        const int Ink = 0x2a3750, Muted = 0x546481;
        readonly List<RectTransform> stack = new();

        /// <summary>A window over the page or over the uppermost window; Escape leaves it, Enter answers it. What lies below gets no clicks.</summary>
        RectTransform Raise(string name, Action leave, Action enter = null)
        {
            stack.RemoveAll(one => !one);
            var window = stack.Count > 0 ? WebUi.Box(name, stack[^1], 0, 0, 1600, 900) : OpenWindow(leave);
            window.name = name;
            WebUi.Fill(window, 0, 0, 1600, 900, Color.clear, true);
            window.gameObject.AddComponent<HomeKeys>().Set(leave, null);
            if (enter != null) window.gameObject.AddComponent<Answers>().yes = enter;
            stack.Add(window);
            return window;
        }

        /// <summary>`back`: what had the focus before has it again, as after the web client's own windows; those of the original give it to nothing.</summary>
        void Lower(RectTransform window, bool back = false)
        {
            if (!window || !stack.Remove(window)) return;
            window.gameObject.SetActive(false);
            if (window == dialog) { Shut(); if (!back) Unfocus(); }
            else
            {
                UnityEngine.Object.Destroy(window.gameObject);
                // The window below does not get it back: Tab begins at the page's first place.
                if (stack.Count > 0 && stack[^1].TryGetComponent<Beside>(out var beside)) (beside.now.name, beside.below, onPage.name, onPage.next) = (null, true, null, "Back");
            }
            if (spared == null || stack.Any(one => one && one != spared)) return;
            stack.Remove(spared);
            spared = null;
            foreach (var one in silent) if (one) one.enabled = true;
        }

        RectTransform spared;
        MonoBehaviour[] silent;

        /// <summary>To be called before a window comes up by itself: a window that one of the pages has open stays, below it and without its keys.</summary>
        void Spare()
        {
            stack.RemoveAll(one => !one);
            if (EventSystem.current) EventSystem.current.SetSelectedGameObject(null);
            if (stack.Count > 0 || !dialog) return;
            stack.Add(spared = dialog);
            silent = dialog.GetComponentsInChildren<MonoBehaviour>().Where(one => one.enabled && one is Keys or TabKey or Fields).ToArray();
            foreach (var one in silent) one.enabled = false;
        }

        /// <summary>Enter, but not the blank: that one belongs to the words that are typed.</summary>
        sealed class Answers : MonoBehaviour
        {
            public Action yes;
            int since;
            void Awake() => since = Time.frameCount;
            void Update()
            {
                if (Keyboard.current is not { } keys || !keys.enterKey.wasPressedThisFrame && !keys.numpadEnterKey.wasPressedThisFrame || Time.frameCount == since) return;
                if (GetComponentsInChildren<HomeKeys>().Length < 2 && !HomeKeys.Has(null)) { HomeKeys.Take(); yes(); }
            }
        }

        /// <summary>The message box of the messenger: a title and words, 确定, and 取消 beside it when something is asked.</summary>
        async Awaitable<bool> Message(string title, string words, string yes = "确定", string no = null, Func<bool> current = null)
        {
            bool? answer = null;
            var window = Raise("Message", null);
            WindowFocus(window, yes, () => answer = false);
            Easel.On(window, "Box", b =>
            {
                var lines = b.Cut(words.Replace('|', '\n'), 16, 408);
                int more = Mathf.Max(0, Mathf.CeilToInt((lines.Count - 1) * 13.5f - 15));  // the web's box keeps its size: a third line lies on its rule, a fourth under the button
                b.Frame("CaptionDialog", 0, 568, 340 - more, 464, 219 + 2 * more);
                b.Mid(title, 800, 363 - more, 20, 0xffffff);
                for (int i = 0; i < lines.Count; i++) b.Mid(lines[i], 800, 453.2f + (i - (lines.Count - 1) / 2f) * 27, 16, Ink, literal: current != null);
                b.Fill(596, 482 + more, 408, 1, 0xb5bccb);
                Push(b, yes, no == null ? 734 : 663, 498 + more, 132, 42, true, () => answer = true);
                if (no != null) Push(b, no, 805, 498 + more, 132, 42, false, () => answer = false);
            }).Now();
            while (window && answer == null && (current == null || current())) await Awaitable.NextFrameAsync();
            Lower(window);
            return answer == true;
        }

        /// <summary>The message box of the game, with its sign; the page behind it gets darker.</summary>
        async Awaitable<bool> Asked(string title, string words, string yes = "确定", string no = null, float dark = 0.392f)
        {
            bool? answer = null;
            void Say(bool given) => answer = given;
            var window = Raise("Question", () => Say(no == null));
            UnityEngine.Object.DestroyImmediate(window.GetComponent<HomeKeys>());
            Workshop.Box(window, title, words, 12, 27, "information", dark, 900, yes, no, () => Say(true), () => Say(false));
            while (window && answer == null) await Awaitable.NextFrameAsync();
            Lower(window);
            return answer == true;
        }

        static void Push(Easel b, string name, float x, float y, float width, float height, bool main, Action pressed, bool off = false, int px = 16)
        {
            int state = b.StateOf(name, off);
            b.Frame(main ? "DefaultFocusedButton" : "DefaultStaticButton", state, x, y, width, height);
            b.Mid(name, x + width / 2, y + height / 2, px, (main ? whiteInks : otherInks)[state]);
            b.Press(name, x, y, width, height, pressed, off);
        }

        /// <summary>The field where a window of the original has one: letters 4 pixels from its edge, a blue rim while one types.</summary>
        static InputField Field(RectTransform window, WebNode node, bool secret, int limit, string text = "", bool rimmed = true, int color = Muted)
        {
            float[] at = node.at;
            bool middle = (node.align ?? "").Contains("center") && !(node.align ?? "").Contains("vcenter");
            var field = WebUi.Type(window, node.name, at[0] - 2, at[1], at[2] + 4, at[3], node.size ?? 14, color, secret, limit, middle ? TextAnchor.MiddleCenter : TextAnchor.MiddleLeft);
            field.text = text;
            if (rimmed) { var rim = field.gameObject.AddComponent<FocusRim>(); (rim.at, rim.hollow) = (at, color == 0xffffff); }
            return field;
        }

        /// <summary>The browser's line round a field in which one types.</summary>
        sealed class FocusRim : MonoBehaviour
        {
            public float[] at;
            /// <summary>Fields with white words show what is under them.</summary>
            public bool hollow;
            InputField field;
            RectTransform rim;
            void Start()
            {
                field = GetComponent<InputField>();
                rim = WebUi.Box("Rim", transform.parent, at[0] - 1, at[1] - 1, at[2] + 2, at[3] + 2);
                if (hollow)
                {
                    Rim(WebUi.Box("Around", rim, -1, -1, at[2] + 4, at[3] + 4), 1, 0xffffff);
                    Rim(rim, 2, 0x005fcc);
                }
                else
                {
                    UiKit.Round(rim, WebUi.Hex(0x0b57d0), WebUi.Hex(0x0b57d0), 3).raycastTarget = false;
                    UiKit.Round(WebUi.Box("Inside", rim, 2, 2, at[2] - 2, at[3] - 2), Color.white, Color.white, 1.5f).raycastTarget = false;
                }
                rim.SetSiblingIndex(transform.GetSiblingIndex());
                rim.gameObject.SetActive(false);
            }
            void LateUpdate() { if (rim.gameObject.activeSelf != field.isFocused) rim.gameObject.SetActive(field.isFocused); }
        }

        static void Check(Easel b, string name, Rect at, bool on, Action pressed, bool off = false)
        {
            b.Frame("DefaultCheckButton", on ? 1 : 0, at.x, at.y, at.width, at.height);
            b.Press(name, at.x, at.y, at.width, at.height, pressed, off);
        }

        /// <summary>The lists of a window that drop down over it. One is open at a time.</summary>
        sealed class Drops
        {
            /// <summary>How many of them are seen, how high each is and how the one under the mouse is marked.</summary>
            public int most = 7;
            public float row = 20;
            public string look = "SelectBtn";
            /// <summary>Under its field with the names at the left; else it lies over the field.</summary>
            public bool below;
            string open;
            Rect at;
            string[] values;
            Action<int> pick;
            int chosen, first;
            bool drawn;
            public bool Open => open != null;

            public void Close(Easel b) { open = null; b.Again(); }

            /// <summary>A closed one: its value in the middle of a frame.</summary>
            public void Draw(Easel b, string name, Rect place, string[] all, int now, Action<int> chose, bool off = false, string shown = null)
            {
                b.Frame("DefaultEdit", 0, place.x, place.y, place.width, place.height);
                b.Mid(b.Short(shown ?? all[now], 16, place.width - 8), place.x + place.width / 2, place.y + place.height / 2 - 0.5f, 16, Ink);
                Offer(b, name, place, all, now, chose, off);
            }

            /// <summary>What opens a list whose field the window draws itself.</summary>
            public void Offer(Easel b, string name, Rect place, string[] all, int now, Action<int> chose, bool off)
            {
                b.Press(name, place.x, place.y, place.width, place.height, () => (open, chosen, first, values) = (name, now, Mathf.Clamp(now - most / 2, 0, Mathf.Max(0, all.Length - most)), all), off);
                if (open == name) (at, pick, drawn) = (place, chose, true);
            }

            /// <summary>The open one, drawn after all else of the window.</summary>
            public void Over(Easel b)
            {
                if (open == null || !drawn) return;
                drawn = false;
                int shown = Mathf.Min(most, values.Length);
                bool more = values.Length > most;
                float top = below ? at.yMax : at.y, x = at.x + 6, y = top + 6, wide = at.width - 12 - (more ? 12 : 0);
                b.Press("收起", 0, 0, 1600, 900, () => Close(b));
                b.Frame("DefaultEdit", 0, at.x, top, at.width, shown * row + 12);
                // The one under the mouse is marked, and until the mouse comes the one that was chosen.
                for (int i = 0; i < shown; i++) if (b.StateOf("≡" + (first + i)) > 0) chosen = first + i;
                for (int i = 0; i < shown; i++)
                {
                    int index = first + i;
                    if (index == chosen) b.Frame(look, 1, x, y + i * row, wide, row);
                    string name = b.Short(values[index], below ? 14 : 16, wide - 8);
                    if (below) b.From(name, x + 6, y + (i + 0.5f) * row, 14, Ink); else b.Mid(name, x + wide / 2, y + (i + 0.5f) * row - 1, 16, Ink);
                    b.Press("≡" + index, x, y + i * row, wide, row, () => { Close(b); pick(index); });
                }
                if (more) b.Bar("ListBar", x + wide, y, 12, shown * row, values.Length, shown, first, to => { first = to; b.Again(); });
            }

            public void Turn(Easel b, int by) { if (open != null) { first = Mathf.Clamp(first + by, 0, Mathf.Max(0, values.Length - most)); b.Again(); } }
        }
    }
}
