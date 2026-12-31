using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.InputSystem.LowLevel;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// The on-screen buttons, laid out like the mobile game's. Fingers are matched to buttons here rather than by the UI:
    /// a button answers well outside its picture, a finger can slide from one to the next, and one that strays off its
    /// button keeps holding it until it is lifted.
    /// </summary>
    [DefaultExecutionOrder(-10)]  // before the race reads the keys
    public sealed class TouchPad : MonoBehaviour
    {
        sealed class Pad
        {
            public TouchLayout.Key control;
            public RectTransform rect;
            public Image image;
            public Sprite normal, held;
            public KartKeys key;
            public Action pressed;
            public float radius, reach, extra;
            public double heldUntil;
            public int fingers;
            public bool slide;
        }

        // Keep a short tap visible. Steering and drift use the actual press and release edges,
        // so stretching the picture must not hide a quick re-press from the physics.
        const float ShortestPress = 0.034f;

        readonly List<Pad> pads = new();
        readonly Dictionary<int, Pad> fingers = new();
        readonly List<int> lifted = new();
        RectTransform area;
        TouchLayout saved, layout;
        int itemCount;
        internal static string LayoutKey => Server.Place + ".touch-layout";
        static string WheelKey => Server.Place + ".touch-wheel";
        internal static bool WheelEnabled
        {
            get => PlayerPrefs.GetInt(WheelKey, 0) != 0;
            set
            {
                if (value == WheelEnabled) return;
                PlayerPrefs.SetInt(WheelKey, value ? 1 : 0);
                PlayerPrefs.Save();
                if (RaceHud.Current && RaceHud.Current.Touch) RaceHud.Current.Touch.ApplyLayout(LoadLayout());
            }
        }
        internal static TouchLayout LoadLayout() => TouchLayout.Parse(PlayerPrefs.GetString(LayoutKey, ""), WheelEnabled);
        readonly Pad[] boosts = new Pad[3];
        readonly RawImage[] teamIcons = new RawImage[3];
        Pad exceed, left, right, steering;
        TouchWheel wheel;
        Sprite boostPicture, boostHeld, empty, emptyHeld;

        /// <summary>Off while a menu is open.</summary>
        public bool Listening { get; set; } = true;

        public static TouchPad Create(RectTransform parent)
        {
            var rect = new GameObject("Touch", typeof(RectTransform)).GetComponent<RectTransform>();
            rect.SetParent(parent, false);
            rect.anchorMin = Vector2.zero; rect.anchorMax = Vector2.one;
            rect.offsetMin = rect.offsetMax = Vector2.zero;
            var pad = rect.gameObject.AddComponent<TouchPad>();
            pad.Build(rect);
            return pad;
        }

        void Build(RectTransform rect)
        {
            area = rect;
            saved = LoadLayout();
            layout = saved.Fit(area.rect.size);
            left = Hold(TouchLayout.Left, 160, KartKeys.Left);
            right = Hold(TouchLayout.Right, 160, KartKeys.Right);
            steering = Add(TouchLayout.Wheel, 34);
            wheel = (TouchWheel)steering.image;
            ShowSteering();
            Hold(TouchLayout.Drift, 110, KartKeys.Drift);
            boosts[0] = Hold(TouchLayout.Speed[0], 60, KartKeys.Boost);
            boosts[1] = Hold(TouchLayout.Speed[1], 30, KartKeys.Boost);
            boosts[2] = Hold(TouchLayout.Speed[2], 30, KartKeys.Boost);
            for (int i = 0; i < boosts.Length; i++) teamIcons[i] = RaceHud.TeamIcon(boosts[i].rect);
            boostPicture = boosts[0].normal;
            boostHeld = boosts[0].held;
            empty = UiKit.Picture("touch_slot");
            emptyHeld = UiKit.Picture("touch_slot_down");
            Tap(TouchLayout.Small, 50, () => DriveInput.TouchSmallBoost = true, true);
            Hold(TouchLayout.Brake, 45, KartKeys.Reverse);
            exceed = Hold(TouchLayout.Burst, 30, KartKeys.Exceed);
            Tap(TouchLayout.Reset, 26, () => DriveInput.TouchReset = true, false);
        }

        internal void ApplyLayout(TouchLayout next)
        {
            saved = next;
            Release();
            ShowSteering();
            Arrange();
        }

        void ShowSteering()
        {
            left.rect.gameObject.SetActive(!saved.wheelMode);
            right.rect.gameObject.SetActive(!saved.wheelMode);
            steering.rect.gameObject.SetActive(saved.wheelMode);
        }

        void OnRectTransformDimensionsChange() => Arrange();

        void Place(Pad pad, Vector2 size)
        {
            var control = pad.control;
            float scale = layout.Scale(control);
            pad.rect.localScale = new Vector3(scale, scale, 1);
            pad.radius = control.size * scale * 0.43f;
            pad.reach = pad.extra * Mathf.Min(1, scale);
            pad.rect.anchoredPosition = layout.Position(control, size, items != null, itemCount) - Vector2.Scale(control.corner, size);
        }

        void Arrange()
        {
            if (!area || area.rect.width <= 0 || area.rect.height <= 0) return;
            var size = area.rect.size;
            layout = saved.Fit(size);
            foreach (var pad in pads) Place(pad, size);
            if (items == null) return;
            for (int i = 0; i < items.Length; i++)
            {
                locks[i].rectTransform.anchoredPosition = icons[i].rectTransform.anchoredPosition = items[i].rect.anchoredPosition;
                locks[i].rectTransform.localScale = icons[i].rectTransform.localScale = items[i].rect.localScale;
            }
            seconds.rectTransform.localScale = glow.rectTransform.localScale = items[0].rect.localScale;
            seconds.rectTransform.anchoredPosition = glow.rectTransform.anchoredPosition = items[0].rect.anchoredPosition;
        }

        // ---- a race with items: the slots stand where the boosters do otherwise, as in the mobile game

        Pad[] items;
        Pad changer;
        RawImage[] icons, locks;
        RawImage glow;
        Text seconds, swaps, changes;
        Text[] rounds;

        void BuildItems()
        {
            items = new Pad[3];
            for (int i = 0; i < items.Length; i++)
            {
                // The first slot is the item key, the others change places with it. A finger that aims may stray.
                items[i] = Hold(TouchLayout.Items[i], i == 0 ? 60 : 20, i == 0 ? KartKeys.Boost : KartKeys.Swap);
                items[i].slide = false;
            }
            changer = Hold(TouchLayout.Change, 18, KartKeys.None);
            (changer.slide, changer.pressed) = (false, () => DriveInput.TouchChange = true);
            RawImage Picture(string name, Transform parent, float size)
            {
                var image = UiKit.At(name, parent, UiKit.Center, Vector2.zero, new Vector2(size, size)).gameObject.AddComponent<RawImage>();
                image.raycastTarget = false;
                return image;
            }
            glow = Picture("Glow", area, 0);
            (glow.texture, glow.rectTransform.anchorMin, glow.rectTransform.anchorMax) = (boostHeld.texture, new Vector2(1, 0), new Vector2(1, 0));
            (icons, locks) = (new RawImage[items.Length], new RawImage[items.Length]);
            for (int i = 0; i < items.Length; i++)
            {
                icons[i] = Picture("Icon", area, 0);
                (icons[i].rectTransform.anchorMin, icons[i].rectTransform.anchorMax) = (new Vector2(1, 0), new Vector2(1, 0));
            }
            for (int i = 0; i < items.Length; i++)
            {
                locks[i] = Picture("Lock", area, TouchLayout.Items[i].size * 0.56f);
                locks[i].rectTransform.anchorMin = locks[i].rectTransform.anchorMax = UiKit.BottomRight;
                locks[i].texture = RaceArt.Picture("freeze_slot");
                locks[i].uvRect = new Rect(72 / 256f, 1 - 92 / 128f, 92 / 256f, 92 / 128f);
            }
            var shade = new Color(0.05f, 0.1f, 0.2f, 0.9f);
            Text Figures(RectTransform on, Vector2 at, int size)
            {
                var text = UiKit.Label("", area, new Vector2(1, 0), Vector2.zero, new Vector2(120, 60), size, TextAnchor.MiddleCenter, Color.white, true).Outlined(shade, 3);
                text.rectTransform.pivot = UiKit.Center;
                text.rectTransform.SetParent(on, false);
                (text.rectTransform.anchorMin, text.rectTransform.anchorMax, text.rectTransform.anchoredPosition) = (UiKit.Center, UiKit.Center, at);
                return text;
            }
            seconds = Figures(area, Vector2.zero, 74);
            seconds.rectTransform.anchorMin = seconds.rectTransform.anchorMax = new Vector2(1, 0);
            swaps = Figures(items[1].rect, new Vector2(0, -50), 24);
            changes = Figures(changer.rect, new Vector2(0, -38), 22);
            rounds = icons.Select(icon => Figures(icon.rectTransform, Vector2.zero, 40)).ToArray();
            foreach (var left in rounds) left.rectTransform.anchorMin = left.rectTransform.anchorMax = new Vector2(0.85f, 0.15f);
            var arrows = Picture("Arrows", changer.rect, 66);
            (arrows.texture, arrows.uvRect) = (UiKit.Picture("touch_reset").texture, new Rect(0.13f, 0.13f, 0.74f, 0.74f));
            UiKit.Label("?", changer.rect, UiKit.Center, Vector2.zero, new Vector2(40, 40), 34, TextAnchor.MiddleCenter, UiKit.Yellow).Outlined(shade);
            Arrange();
        }

        static string Cards(int count) => count < 0 ? "∞" : $"×{Mathf.Min(count, 999)}";

        /// <summary>What an item race holds in this frame.</summary>
        internal void ShowItems(ItemFeed feed)
        {
            int count = Mathf.Min(feed.slots.Length, boosts.Length);
            if (items == null || itemCount != count)
            {
                itemCount = count;
                if (items == null) BuildItems(); else Arrange();
            }
            for (int i = 0; i < items.Length; i++)
            {
                bool there = i < count;
                items[i].rect.gameObject.SetActive(there);
                locks[i].enabled = there && feed.lockLeftMs > 0;
                var picture = there && !locks[i].enabled ? ItemShow.Slot(feed, i) : null;
                icons[i].enabled = picture;
                string missiles = picture ? ItemShow.Rounds(feed, i) ?? "" : "";
                if (rounds[i].text != missiles) rounds[i].text = missiles;
                if (!picture) continue;
                icons[i].texture = picture;
                var (at, size) = (items[i].rect.anchoredPosition, items[i].control.size);
                var scale = items[i].rect.localScale;
                if (feed.reorder is { } way && i < 2)
                {
                    float part = 1 - Mathf.Pow(1 - Mathf.Clamp01(way), 3);
                    var other = items[1 - i];
                    at = Vector2.Lerp(other.rect.anchoredPosition, at, part);
                    float width = Mathf.Lerp(other.control.size * other.rect.localScale.x, size * scale.x, part);
                    scale = Vector3.Lerp(other.rect.localScale, scale, part);
                    size = width / scale.x;
                }
                icons[i].rectTransform.localScale = scale;
                icons[i].rectTransform.anchoredPosition = at;
                icons[i].rectTransform.sizeDelta = Vector2.one * (size * 0.6f);
            }
            string left = ItemShow.Seconds(feed) ?? "";
            if (seconds.text != left) seconds.text = left;
            string cards = feed.slotChangers == 0 ? "" : Cards(feed.slotChangers);
            if (swaps.text != cards) swaps.text = cards;
            swaps.color = new Color(1, 1, 1, feed.slotUsable ? 1 : 0.4f);
            changer.rect.gameObject.SetActive(feed.itemChangers != 0);
            cards = Cards(feed.itemChangers);
            if (changes.text != cards) changes.text = cards;
            changer.image.canvasRenderer.SetAlpha(feed.itemUsable ? 1 : 0.5f);
            // The item one starts with lights up.
            float age = feed.startItemFlash is { } since ? (float)(feed.now - since) / 900 : 1;
            glow.enabled = age is >= 0 and < 1;
            if (!glow.enabled) return;
            glow.rectTransform.sizeDelta = Vector2.one * (items[0].control.size * (1 + age * 0.6f));
            glow.color = new Color(1, 1, 1, 1 - age);
        }

        internal void EndItems()
        {
            if (items == null) return;
            foreach (var pad in items) { pads.Remove(pad); Destroy(pad.rect.gameObject); }
            pads.Remove(changer); Destroy(changer.rect.gameObject);
            foreach (var icon in icons.Concat(locks)) Destroy(icon.gameObject);
            Destroy(seconds.gameObject);
            Destroy(glow.gameObject);
            fingers.Clear();
            items = null;
            Arrange();
        }

        /// <summary>One more button that is only tapped, by its middle from the lower right corner; and away with it.</summary>
        internal RectTransform AddTap(TouchLayout.Key control, Action pressed)
        {
            var pad = Add(control, 30);
            pad.pressed = pressed;
            return pad.rect;
        }

        internal void Drop(RectTransform button)
        {
            pads.RemoveAll(pad => pad.rect == button);
            fingers.Clear();
            Destroy(button.gameObject);
        }

        Pad Hold(TouchLayout.Key control, float reach, KartKeys key)
        {
            var pad = Add(control, reach);
            pad.key = key;
            pad.slide = true;
            return pad;
        }

        void Tap(TouchLayout.Key control, float reach, Action pressed, bool slide)
        {
            var pad = Add(control, reach);
            pad.pressed = pressed;
            pad.slide = slide;
        }

        Pad Add(TouchLayout.Key control, float reach)
        {
            var (name, size) = (control.picture, control.size);
            var rect = new GameObject(name, typeof(RectTransform)).GetComponent<RectTransform>();
            rect.SetParent(area, false);
            rect.anchorMin = rect.anchorMax = control.corner;
            rect.sizeDelta = new Vector2(size, size);
            // The pictures come from tools/touch_buttons.py and leave a margin for their glow.
            var pad = new Pad { control = control, rect = rect, extra = reach };
            if (control == TouchLayout.Wheel) pad.image = rect.gameObject.AddComponent<TouchWheel>();
            else
            {
                pad.image = rect.gameObject.AddComponent<Image>();
                pad.normal = UiKit.Picture($"touch_{name}");
                pad.held = UiKit.Picture($"touch_{name}_down");
            }
            pad.image.raycastTarget = false;
            Paint(pad, false);
            pads.Add(pad);
            Place(pad, area.rect.size);
            return pad;
        }

        static void Paint(Pad pad, bool held)
        {
            if (pad.image is TouchWheel wheel) { wheel.Paint(held); return; }
            pad.image.sprite = held ? pad.held : pad.normal;
            // Without the pictures plain squares still show where to press.
            pad.image.color = pad.normal ? Color.white : new Color(1, 1, 1, held ? 0.5f : 0.25f);
        }

        void OnEnable()
        {
            Arrange();
            DriveInput.TouchForward = true;
            InputState.onChange += Changed;
        }

        void OnDisable()
        {
            InputState.onChange -= Changed;
            Release();
            DriveInput.TouchForward = false;
        }

        void Release()
        {
            fingers.Clear();
            foreach (var pad in pads) pad.heldUntil = 0;
            if (wheel) { wheel.Release(); wheel.Paint(false); }
            DriveInput.SetTouch(KartKeys.None, Time.realtimeSinceStartupAsDouble);
        }

        /// <summary>The booster buttons show the boosters in store; the burst shows only while it has charge, which most karts never do.</summary>
        public void Show(in KartState state)
        {
            for (int i = 0; i < boosts.Length; i++)
            {
                var pad = boosts[i];
                pad.rect.gameObject.SetActive(items == null && i < state.slotCapacity);
                int item = state.BoosterIcon(i);
                teamIcons[i].enabled = item == ItemIdx.TeamBooster;
                bool normal = item == ItemIdx.Booster;
                // Touch input paints before the race tick. Keep the pressed state when changing the background.
                bool pressed = pad.image.sprite == pad.held;
                pad.normal = normal ? boostPicture : empty;
                pad.held = normal ? boostHeld : emptyHeld;
                Paint(pad, pressed);
            }
            exceed.rect.gameObject.SetActive(state.instantGaugeRatio > 0 || state.exceedActive != 0);
        }

        // Touchscreen may change many times before Update. Merge each change with the
        // keyboard and controller in device order, but only update UI graphics once.
        void Changed(InputDevice device, InputEventPtr input)
        {
            if (Listening && input.valid && device is Touchscreen && device == Touchscreen.current)
                ReadTouches(input.time, false);
        }

        void Update() => ReadTouches(Time.realtimeSinceStartupAsDouble, true);

        void ReadTouches(double time, bool paint)
        {
            foreach (var pad in pads) pad.fingers = 0;
            lifted.Clear();
            lifted.AddRange(fingers.Keys);
            if (Listening && Touchscreen.current is { } screen)
                foreach (var touch in screen.touches)
                {
                    if (!touch.press.isPressed) continue;
                    bool began = touch.phase.ReadValue() == UnityEngine.InputSystem.TouchPhase.Began;
                    int id = touch.touchId.ReadValue();
                    lifted.Remove(id);
                    fingers.TryGetValue(id, out var before);
                    RectTransformUtility.ScreenPointToLocalPointInRectangle(area, touch.position.ReadValue(), null, out var point);
                    var now = before is { slide: false } ? before : Find(point, began) ?? before;
                    if (now == null) continue;
                    if (now == steering)
                    {
                        Vector2 center = area.InverseTransformPoint(steering.rect.position);
                        if (!wheel.Turn(id, (point - center) / steering.radius)) continue;
                    }
                    fingers[id] = now;
                    now.fingers++;
                    if (now == before) continue;
                    now.heldUntil = time + ShortestPress;
                    now.pressed?.Invoke();
                }
            foreach (int id in lifted) fingers.Remove(id);

            if (steering.fingers == 0) wheel.Release();
            var keys = wheel.Direction;
            foreach (var pad in pads)
            {
                bool held = pad.fingers > 0 || Listening && time < pad.heldUntil;
                if (paint) Paint(pad, held);
                if (pad.key is KartKeys.Left or KartKeys.Right or KartKeys.Drift) held = pad.fingers > 0;
                if (held) keys |= pad.key;
            }
            DriveInput.SetTouch(keys, time);
        }

        /// <summary>The button nearest to a finger, measured from its edge, if the finger is within that button's reach.</summary>
        Pad Find(Vector2 point, bool began)
        {
            Pad best = null;
            float smallest = float.MaxValue;
            foreach (var pad in pads)
            {
                if (!pad.slide && !began || !pad.rect.gameObject.activeSelf) continue;
                float distance = Vector2.Distance(point, area.InverseTransformPoint(pad.rect.position)) - pad.radius;
                if (distance > pad.reach || distance >= smallest) continue;
                smallest = distance;
                best = pad;
            }
            return best;
        }
    }
}
