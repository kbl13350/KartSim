using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>A button out of its photographs: at rest, under the mouse, pressed (-over, -down) and switched off (-off).</summary>
    sealed class Skin : MonoBehaviour, IPointerEnterHandler, IPointerExitHandler, IPointerDownHandler, IPointerUpHandler
    {
        RawImage image;
        Button button;
        string look;
        bool on, held, lit, resting;
        Text words;
        Color[] inks;

        public static Skin Make(Transform parent, string name, string look, float x, float y, float width, float height, Action pressed)
        {
            var image = WebUi.Draw(parent, "ui/" + look, x, y, width, height);
            image.name = name;
            UiKit.Clickable(image, pressed);
            var skin = image.gameObject.AddComponent<Skin>();
            (skin.image, skin.look, skin.button) = (image, look, image.GetComponent<Button>());
            skin.button.transition = Selectable.Transition.None;
            return skin;
        }

        /// <summary>Words of its own, in the colours at rest, under the mouse, pressed and switched off.</summary>
        public Skin Say(string text, float px, float aside, float down, params int[] colors)
        {
            var size = ((RectTransform)transform).sizeDelta;
            words = WebUi.Say(transform, text, aside, down, size.x, size.y, px, colors[0], TextAnchor.MiddleCenter);
            inks = Array.ConvertAll(colors, color => WebUi.Hex(color));
            Show();
            return this;
        }

        /// <summary>Its words stay pale, whatever the mouse does.</summary>
        public void Faint() { inks = new[] { inks[0] * new Color(1, 1, 1, 0.55f) }; Show(); }

        public void Press() { if (!Off) button.onClick.Invoke(); }
        public bool Off { get => !button.interactable; set { button.interactable = !value; Show(); } }
        /// <summary>It stays dark until the mouse moves: a page of one canvas learns only then where that is.</summary>
        public async void Rest()
        {
            var at = TabKey.Mouse;
            resting = true;
            Show();
            while (this && TabKey.Mouse == at) await Awaitable.NextFrameAsync();
            if (!this) return;
            resting = false;
            Show();
        }
        /// <summary>The keyboard is on it: it looks as if the mouse were.</summary>
        public bool Lit { set { lit = value; Show(); } }

        void Show()
        {
            int state = Off ? 3 : (!on || resting) && !lit ? 0 : held ? 2 : 1;
            image.texture = WebUi.Picture($"ui/{look}{new[] { "", "-over", "-down", "-off" }[state]}");
            if (words) words.color = inks[Mathf.Min(state, inks.Length - 1)];
        }

        public void OnPointerEnter(PointerEventData _) { on = true; Show(); }
        public void OnPointerExit(PointerEventData _) { on = held = false; Show(); }
        public void OnPointerDown(PointerEventData _) { held = true; Show(); }
        public void OnPointerUp(PointerEventData _) { held = false; Show(); }
        /// <summary>Hidden under the mouse it is not told that the mouse left.</summary>
        void OnDisable() { on = held = false; Show(); }
    }

    /// <summary>
    /// Sets a text as the browser does: at every size of the window as large and as wide as there, each letter on whole pixels of the
    /// screen; between them it is blurred and pale. Unity's own `fontSize` and widths only know whole pixels.
    /// </summary>
    class Crisp : BaseMeshEffect
    {
        /// <summary>The height of the letters, what is between them besides and from line to line (0: as the font has it), in pixels of the page.</summary>
        public float px, step, line;
        /// <summary>Korean letters come from the system's font, which Unity knows only as a thin one: they are drawn twice.</summary>
        public bool twice;
        /// <summary>The browser gets whole lines and takes out the empty halves between two brackets, commas and the like; in the gift windows it gets every letter by itself.</summary>
        public bool joined;
        /// <summary>Some pairs of letters stand closer to each other.</summary>
        public bool close;
        float scale;

        void LateUpdate() { if (((Text)graphic).pixelsPerUnit != scale) Fit(); }

        /// <summary>Takes the size that comes closest at this size of the window.</summary>
        public void Fit()
        {
            var text = (Text)graphic;
            scale = text.pixelsPerUnit;
            float Off(int size) => Mathf.Abs(Mathf.Floor(size * scale + 0.001f) - px * scale);
            int best = Mathf.FloorToInt(px);
            for (int size = best + 1; size <= px + 2; size++) if (Off(size) < Off(best)) best = size;
            text.fontSize = best;
            text.SetVerticesDirty();
        }

        public override void ModifyMesh(VertexHelper helper)
        {
            if (!IsActive() || graphic is not Text text || helper.currentVertCount < 4) return;
            var (lines, letters) = (text.cachedTextGenerator.lines, text.cachedTextGenerator.characters);
            string words = text.text;
            var rect = text.rectTransform.rect;
            float unit = 1 / text.pixelsPerUnit, begin = Text.GetTextAnchorPivot(text.alignment).x;
            int drawn = Mathf.FloorToInt(text.fontSize * text.pixelsPerUnit + 0.001f);
            var corner = new UIVertex();
            var again = new List<UIVertex>();
            for (int i = 0, vertex = 0; i < lines.Count; i++)
            {
                int from = lines[i].startCharIdx, to = i + 1 < lines.Count ? lines[i + 1].startCharIdx : words.Length;
                float x = rect.xMin + (rect.width - text.Wide(words[from..to])) * begin, foot = Whole(0, text.Foot(i)).y;
                for (int k = from; k < to; k++)
                {
                    float aside = Whole(x, 0).x - letters[k].cursorPos.x * unit;
                    x += text.Wide(words, k) + step;
                    if (char.IsWhiteSpace(words[k])) continue;  // Unity makes no picture for it
                    text.font.GetCharacterInfo(words[k], out var letter, drawn, text.fontStyle);
                    helper.PopulateUIVertex(ref corner, vertex);
                    float rise = foot + letter.maxY * unit - corner.position.y;
                    bool korean = twice && ShopUi.Korean(words[k]);
                    if (korean) aside -= 0.8f * unit;
                    for (int end = Mathf.Min(vertex + 4, helper.currentVertCount); vertex < end; vertex++)
                    {
                        helper.PopulateUIVertex(ref corner, vertex);
                        corner.position += new Vector3(aside, rise);
                        helper.SetUIVertex(corner, vertex);
                        if (!korean) continue;
                        corner.position += new Vector3(0.3f * unit, 0);
                        again.Add(corner);
                    }
                }
            }
            for (int i = 0; i + 3 < again.Count; i += 4) helper.AddUIVertexQuad(new[] { again[i], again[i + 1], again[i + 2], again[i + 3] });
        }

        /// <summary>The nearest place between the pixels of the screen.</summary>
        Vector3 Whole(float x, float y)
        {
            var at = transform.TransformPoint(x, y, 0);
            return transform.InverseTransformPoint(Mathf.Round(at.x), Mathf.Round(at.y), at.z);
        }
    }

    /// <summary>With an edge all round.</summary>
    sealed class Lettering : Crisp
    {
        static readonly Vector2[] round = { new(1, 0), new(-1, 0), new(0, 1), new(0, -1), new(1, 1), new(-1, -1), new(1, -1), new(-1, 1) };
        public Color edge = Color.black;
        public float width = 1;

        public override void ModifyMesh(VertexHelper helper)
        {
            if (!IsActive()) return;
            base.ModifyMesh(helper);
            var corners = new List<UIVertex>();
            helper.GetUIVertexStream(corners);
            var all = new List<UIVertex>(corners.Count * (round.Length + 1));
            foreach (var side in round)
                foreach (var one in corners)
                {
                    var corner = one;
                    corner.position += (Vector3)(side * width);
                    Color32 color = edge;
                    color.a = (byte)(color.a * one.color.a / 255);
                    corner.color = color;
                    all.Add(corner);
                }
            all.AddRange(corners);
            helper.Clear();
            helper.AddUIVertexTriangleStream(all);
        }
    }

    /// <summary>Tells when the mouse is pressed on something and let go; an EventTrigger would keep the wheel from the list below.</summary>
    sealed class Hold : MonoBehaviour, IPointerDownHandler, IPointerUpHandler, IPointerExitHandler
    {
        public Action<bool> held;
        public void OnPointerDown(PointerEventData _) => held(true);
        public void OnPointerUp(PointerEventData _) => held(false);
        public void OnPointerExit(PointerEventData _) => held(false);
    }

    /// <summary>The mouse wheel over a part of a page, in whole steps of a list; `turned` tells whether it moved.</summary>
    sealed class Wheel : MonoBehaviour, IScrollHandler
    {
        public Func<int, bool> turned;
        /// <summary>One step at every turn, however far.</summary>
        public bool each;
        float left;

        public void OnScroll(PointerEventData data)
        {
            if (each) { if (data.scrollDelta.y != 0) turned(data.scrollDelta.y < 0 ? 1 : -1); return; }
            left -= data.scrollDelta.y / 3.6f;  // a notch of the wheel is 6
            int steps = (int)(left + Mathf.Sign(left) * 0.001f);
            if (steps == 0) return;
            left -= steps;
            if (!turned(Mathf.Clamp(steps, -3, 3))) left = 0;
        }
    }

    /// <summary>The mouse wheel in pixels, as a browser counts them.</summary>
    sealed class Rolled : MonoBehaviour, IScrollHandler
    {
        public Action<float> by;
        public static float Pixels(PointerEventData data) => data.scrollDelta.y / -6 * 100;
        public void OnScroll(PointerEventData data) { if (data.scrollDelta.y != 0) by(Pixels(data)); }
    }

    /// <summary>The thumb of a scroll bar, which lights up under the mouse; `dragged` tells how far from where it was taken.</summary>
    sealed class Thumb : MonoBehaviour, IPointerEnterHandler, IPointerExitHandler, IPointerDownHandler, IPointerUpHandler, IDragHandler, IPointerClickHandler
    {
        const string Look = "shop-bar-thumb";
        public Image face;
        public Action<float> dragged;
        public Action taken;
        bool on, held;

        public static Image Make(Transform bar, float width, float height, float scale) =>
            ShopUi.Frame(bar, Look, 0, 0, width, height, 5, 11, 5, 12, scale);

        void Show() => face.sprite = ShopUi.Sprite(held ? Look + "-down" : on ? Look + "-over" : Look, face.sprite.border);
        public void OnPointerEnter(PointerEventData _) { on = true; Show(); }
        public void OnPointerExit(PointerEventData _) { on = false; Show(); }
        public void OnPointerDown(PointerEventData _) { held = true; Show(); taken?.Invoke(); }
        public void OnPointerUp(PointerEventData _) { held = false; Show(); }
        public void OnPointerClick(PointerEventData _) { }  // not one on the bar behind it
        public void OnDrag(PointerEventData data) => dragged?.Invoke((data.position.y - data.pressPosition.y) / -transform.lossyScale.y);
    }

    /// <summary>Keys of a window or page, and Enter only when it does not end a Chinese word.</summary>
    sealed class Keys : MonoBehaviour
    {
        public Action enter;
        public Action<int> leaf, side;
        UnityEngine.InputSystem.Keyboard heard;
        int composed;  // the frame in which a Chinese input method last had something open; its Enter is its own

        void Hear(UnityEngine.InputSystem.LowLevel.IMECompositionString text) => composed = Time.frameCount;
        void OnEnable() { heard = UnityEngine.InputSystem.Keyboard.current; if (heard != null) heard.onIMECompositionChange += Hear; }
        void OnDisable() { if (heard != null) heard.onIMECompositionChange -= Hear; }

        void Update()
        {
            var keys = heard;
            if (keys == null || DesktopPages.Writing) return;
            if (enter != null && Time.frameCount - composed > 2 && (keys.enterKey.wasPressedThisFrame || keys.numpadEnterKey.wasPressedThisFrame)) enter();
            if (leaf != null && (keys.pageUpKey.wasPressedThisFrame || keys.pageDownKey.wasPressedThisFrame)) leaf(keys.pageDownKey.wasPressedThisFrame ? 1 : -1);
            if (side != null && (keys.leftArrowKey.wasPressedThisFrame || keys.rightArrowKey.wasPressedThisFrame)) side(keys.rightArrowKey.wasPressedThisFrame ? 1 : -1);
        }
    }

    /// <summary>Tab goes round the fields and buttons of a window; a button it is on looks as if the mouse were there, until the mouse moves.</summary>
    sealed class TabKey : MonoBehaviour
    {
        /// <summary>All of them in their order; one that is gone, hidden or switched off is passed over.</summary>
        public Func<Component[]> stops;
        /// <summary>The button that the space bar presses, and Enter if it has no other meaning (`enter`).</summary>
        public Skin on;
        public bool enter;
        public int at = -1;
        Vector2 mouse;

        internal static Vector2 Mouse => UnityEngine.InputSystem.Pointer.current?.position.ReadValue() ?? Vector2.zero;
        void Start() => mouse = Mouse;

        void Update()
        {
            var keys = UnityEngine.InputSystem.Keyboard.current;
            bool pressed = UnityEngine.InputSystem.Pointer.current?.press.wasPressedThisFrame == true;
            if (on && (pressed || Mouse != mouse)) on.Lit = false;
            if (pressed) (on, at) = (null, Array.FindIndex(stops(), one => one && one.gameObject.activeInHierarchy && RectTransformUtility.RectangleContainsScreenPoint((RectTransform)one.transform, Mouse)));
            mouse = Mouse;
            if (keys == null || DesktopPages.Writing) return;
            if (on && (keys.spaceKey.wasPressedThisFrame || enter && (keys.enterKey.wasPressedThisFrame || keys.numpadEnterKey.wasPressedThisFrame))) on.Press();
            if (keys.tabKey.wasPressedThisFrame) Step(keys.shiftKey.isPressed ? -1 : 1);
        }

        void Step(int by)
        {
            var all = stops();
            if (EventSystem.current.currentSelectedGameObject is { } chosen && chosen)
                for (int i = 0; i < all.Length; i++) if (all[i] && all[i].gameObject == chosen) at = i;
            if (at < 0 && by < 0) at = 0;
            for (int i = 0; i < all.Length; i++)
            {
                at = (at + by + all.Length) % all.Length;
                if (!all[at] || !all[at].gameObject.activeInHierarchy || all[at] is Skin { Off: true }) continue;
                if (on) on.Lit = false;
                on = all[at] as Skin;
                if (on) { EventSystem.current.SetSelectedGameObject(null); on.Lit = true; }
                else if (all[at] is InputField field) field.Select();
                return;
            }
        }
    }

    static class ShopUi
    {
        static readonly Dictionary<string, Sprite> sprites = new();
        static Font plain;
        static Material full;
        /// <summary>The web client's shop is 1080 pixels high, with letters of 12 to 16 of them.</summary>
        const float Tall = 1.2f;

        /// <summary>Where the mouse is on a page, in pixels from its upper left corner.</summary>
        public static Vector2 Pointer(RectTransform page)
        {
            var mouse = UnityEngine.InputSystem.Pointer.current?.position.ReadValue() ?? Vector2.zero;
            RectTransformUtility.ScreenPointToLocalPointInRectangle(page, mouse, null, out var at);
            return new Vector2(at.x - page.rect.xMin, page.rect.yMax - at.y);
        }

        public static Sprite Sprite(string picture, Vector4 border)
        {
            if (sprites.TryGetValue(picture, out var known)) return known;
            var texture = WebUi.Picture("ui/" + picture);
            return sprites[picture] = UnityEngine.Sprite.Create(texture, new Rect(0, 0, texture.width, texture.height), Vector2.one / 2, 200, 0, SpriteMeshType.FullRect, border);
        }

        /// <summary>A photographed frame drawn out to any size; the edges, in pixels of the page, keep theirs or are drawn `scale` times as large.</summary>
        public static Image Frame(Transform parent, string picture, float x, float y, float width, float height, float left, float top, float right, float bottom, float scale = 1)
        {
            var image = WebUi.Box(picture, parent, x, y, width, height).gameObject.AddComponent<Image>();
            (image.sprite, image.type, image.pixelsPerUnitMultiplier) = (Sprite(picture, new Vector4(left, bottom, right, top) * 2), Image.Type.Sliced, 1 / scale);
            return image;
        }

        /// <summary>
        /// In the computer's own Chinese font, in which the web client writes some texts of the shop. Unity does not find the Mac's PingFang SC;
        /// Helvetica Neue has figures as narrow. What it takes for the rest is thinner, which shows in light letters (`light`).
        /// </summary>
        public static Text Plain(this Text text, bool light = false)
        {
            if (!full) (full = new Material(WebInk.Material)).SetFloat("_Full", 1.7f);
            if (light) text.material = full;
            (text.font, text.fontStyle, text.text) = (Face, FontStyle.Normal, text.text.Replace('-', '–'));  // PingFang's is that long
            return text;
        }

        public static Font Face => plain ? plain : plain = Font.CreateDynamicFontFromOSFont(new[] { "PingFang SC", "Helvetica Neue", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC" }, 14);

        /// <summary>Where the letters of a line stand: in the browser its height is shared out above and below them.</summary>
        public static float Foot(this Text text, int row = 0)
        {
            var (rect, letters) = (text.rectTransform.rect, text.Letters());
            var (above, below) = text.font == plain ? (1.06f, 0.34f) : (1.16f, 0.288f);
            // On the shop's page the browser takes whole pixels for each.
            float deep = letters.px < 14 ? (Mathf.Round(above * letters.px * Tall) - Mathf.Round(below * letters.px * Tall)) / Tall : (above - below) * letters.px;
            return (letters.line > 0 ? rect.yMax - (row + 0.5f) * letters.line : rect.center.y) - deep / 2;
        }

        /// <summary>All texts below set as in the browser.</summary>
        public static void Sharpen(this Transform root, bool joined = false)
        {
            foreach (var text in root.GetComponentsInChildren<Text>(true)) if (!text.GetComponentInParent<InputField>(true)) text.Letters().joined |= joined;
        }

        public static bool Korean(char one) => one is >= '가' and <= '힣';

        internal static Crisp Letters(this Text text)
        {
            if (!text.TryGetComponent(out Crisp crisp)) crisp = text.gameObject.AddComponent<Crisp>();
            if (crisp.px > 0) return crisp;
            // The gift windows have larger letters, and pixels like the page.
            crisp.px = text.fontSize < 14 ? Mathf.Round(text.fontSize * Tall) / Tall : text.fontSize;
            crisp.joined = text.fontSize < 14;
            if (text.TryGetComponent(out WebInk stretched)) stretched.enabled = false;
            if (text.fontStyle == FontStyle.Bold && text.text.Any(Korean)) (text.fontStyle, crisp.twice) = (FontStyle.Normal, true);  // Unity would thicken them until they close up
            crisp.Fit();
            return crisp;
        }

        /// <summary>As much of the text as fits, then an ellipsis.</summary>
        public static Text Short(this Text text)
        {
            float width = text.rectTransform.sizeDelta.x;
            string whole = text.text;
            for (int length = whole.Length - 1; length > 0 && text.Wide(text.text) > width; length--) text.text = whole[..length] + "…";
            return text;
        }

        // How wide the characters from the space to ~ are in thousandths of the height: in PingFang SC, and in the game's font.
        static readonly short[] slim =
        {
            333, 333, 427, 600, 600, 970, 726, 244, 333, 333, 506, 605, 264, 605, 264, 500, 600, 401, 600, 600, 600, 600, 600, 547, 600, 600, 264, 264, 605, 605, 605, 537,
            858, 657, 677, 728, 706, 637, 577, 748, 720, 237, 517, 690, 588, 882, 719, 767, 642, 767, 676, 632, 619, 714, 639, 930, 637, 662, 624, 333, 500, 333, 518, 500,
            333, 559, 586, 547, 586, 555, 373, 591, 556, 256, 267, 529, 235, 855, 559, 586, 586, 586, 365, 505, 355, 560, 482, 755, 509, 496, 487, 333, 195, 333, 500,
        }, bold =
        {
            227, 370, 574, 590, 590, 963, 740, 325, 378, 378, 507, 590, 325, 370, 325, 387, 590, 590, 590, 590, 590, 590, 590, 590, 590, 590, 325, 325, 590, 590, 590, 514,
            1007, 641, 681, 656, 714, 615, 585, 717, 757, 330, 568, 686, 578, 853, 749, 770, 667, 770, 682, 624, 625, 748, 619, 915, 627, 580, 613, 378, 387, 378, 590, 567,
            626, 591, 644, 527, 644, 581, 372, 597, 640, 304, 306, 604, 315, 964, 641, 626, 644, 644, 436, 495, 421, 637, 576, 863, 562, 574, 511, 378, 296, 378, 590,
        };

        static float Wide(bool plainly, char one) => one switch
        {
            >= ' ' and <= '~' => (plainly ? slim : bold)[one - ' '] / 1000f, '\u00a0' => plainly ? 0.333f : 0.227f, < ' ' => 0,
            _ when Korean(one) => 0.865f, '·' when plainly => 0.5f, '–' when plainly => 0.605f, '—' when !plainly => 0.908f, _ => 1,
        };
        /// <summary>Letters the browser sets closer to each other: by how many hundredths of their height, the first one and all that may follow it.</summary>
        const string pairs =
            "12.Y 11.T 8.V 7.t 6.v 4.Ww 3.U 2.y -4.j 8AT 2AVYtvy -2Aas 3BT 2BJSYvy 4CCGOQt 3CS 2CTUYgvy 6DJ 3DTX 2DYZxz 5Ex 3Et 15FJ 10F. 5Fz 4FAavx 3FSXZgswy " +
            "2Fcdemnopqru 2GTV 4JJ 3J. 5Kt 4Kvy 3KCGOQTYwx 2KSUVcdeoqz 14LT 9LVY 7LW 6Lvy 4LCGOQUw 3LSt 2Lcdefoq 6OJ 3OTX 2OYZxz 16PJ 14P. 7PZ 6PA 4Pa 3PX " +
            "2PTcdegoqxz 6QJ 3QTX 2QYZxz 2RJSTxz 3St 2SJSTY 14TJ 13T. 8Tacdegoqz 7Ts 5TZmnpru 4TA 3TCGOQSvwxy 2TXYft 6UJ 3U. 2UAYx 8V.J 4Va 3Vu 2VAZcdegmnopqrsxz " +
            "6WJ 4W. 2Wa 3XCGOQftvy 2XSTcdeoqwz 12Y. 11YJ 8Ya 7Yg 6Ycdeoqsz 5Yt 4Ymnprux 3YZw 2YACGOQSTvy 3ZJSx 2ZCGOQYZacdefoqtuvwy 3aTVY 2at 7bT 6bY 3btx 2bV " +
            "3cYcdeoq 2cTV 4eY 3eTV 2eJSx 7f. 2fafz -3fX -5fTW -6fY -7fV 4gT 2gYacdeoqz -5gj 3hTY 5kT 4kt 3kcdeoq 2kYuxz 3mTY 3nTY 7oT 6oY 3otx 2oV 7pT 6pY 3ptx " +
            "2pV 3qY 2qTV 9r. 8rJ 3ra 2rA 3sT 2sYt 2tTacdeoqtx 3uY 2uTV 6v. 4vJ 3vz 2vTYa 8w. 3wJTYz 2wX 4xY 3xTcdeoqt 2x.V 6y. 4yJ 3yz 2yTYax 3zT 2zYa";
        static Dictionary<(char, char), float> closer;

        public static float Closer(char one, char next)
        {
            if (closer == null)
            {
                closer = new();
                foreach (string pair in pairs.Split(' '))
                {
                    int at = pair.TakeWhile(letter => letter < 'A' && letter != '.').Count();
                    foreach (char follows in pair[(at + 1)..]) closer[(pair[at], follows)] = int.Parse(pair[..at]) / 100f;
                }
            }
            return closer.GetValueOrDefault((one, next));
        }

        /// <summary>How far the next letter is from this one.</summary>
        public static float Wide(this Text text, string words, int at, bool joined = false)
        {
            const string left = "）」』”’】》，。、：；", right = "（「『“‘【《";
            float wide = Wide(text.font == plain, words[at]);
            if ((joined || text.Letters().joined) && at + 1 < words.Length && (right.Contains(words[at + 1]) ? left.Contains(words[at]) || right.Contains(words[at]) : left.Contains(words[at + 1]) && left.Contains(words[at]))) wide -= 0.5f;
            if (at + 1 < words.Length && text.Letters().close) wide -= Closer(words[at], words[at + 1]);
            return wide * text.Letters().px;
        }
        public static float Wide(this Text text, string words)
        {
            float wide = Mathf.Max(0, words.Length - 1) * text.Letters().step;
            for (int i = 0; i < words.Length; i++) wide += text.Wide(words, i);
            return wide;
        }

        /// <summary>Several lines, broken where they must; `line` is the height of one. Returns the height of all.</summary>
        public static float Wrapped(this Text text, float line)
        {
            // Unity would break at a space before anywhere else, the web client breaks after the last character that fits.
            const string neverFirst = "，。、！？；：）」』”’》】…,.!?;:)%";
            float most = text.rectTransform.sizeDelta.x;
            var lines = new List<string>();
            foreach (string part in text.text.Split('\n'))
            {
                int from = 0;
                float width = 0;
                for (int i = 0; i < part.Length; i++)
                {
                    if ((width += text.Wide(part, i, true)) <= most || i == from || part[i] == ' ') continue;
                    if (neverFirst.IndexOf(part[i]) >= 0 && i - 1 > from) i--;
                    lines.Add(part[from..i]);
                    (from, width) = (i--, 0);
                }
                lines.Add(part[from..]);
            }
            text.text = string.Join("\n", lines);
            text.Letters().line = line;
            return lines.Count * line;
        }
    }
}
