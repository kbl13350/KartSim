using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>A separate preview, never a second input pad. A drag belongs to its first finger until release.</summary>
    sealed class TouchLayoutEditor : MonoBehaviour, IPointerDownHandler, IDragHandler, IPointerUpHandler
    {
        sealed class Preview
        {
            internal TouchLayout.Key key;
            internal Image image;
            internal Sprite normal, held;
            internal RectTransform Rect => image.rectTransform;
        }

        const string Hint = "拖动改位置，选中调大小";
        const float Step = 0.05f, Travel = 200;
        static readonly Color Warning = new(1, 0.56f, 0.43f);
        readonly List<Preview> buttons = new();
        TouchLayout draft;
        RectTransform area, highlight, slider, knob, fill, horizontal, vertical;
        RaceDash dash;
        Text status, selection, percent;
        Preview selected;
        int? finger;
        Vector2 offset;
        bool items, sizing, moved;
        string conflict;

        internal static void Open(RectTransform page, Action back)
        {
            var editor = page.gameObject.AddComponent<TouchLayoutEditor>();
            editor.Build(page, back);
        }

        void Build(RectTransform page, Action back)
        {
            draft = TouchPad.LoadLayout();
            area = At("TouchLayout", page, Center, Vector2.zero, Vector2.zero);
            Shape(area, Color.clear, Color.clear).raycastTarget = true;
            References();
            var controls = Stretch("Buttons", area);
            foreach (var group in new[] { draft.Shared, TouchLayout.Speed, TouchLayout.Items })
                foreach (var key in group)
                {
                    bool wheel = key == TouchLayout.Wheel;
                    var image = wheel
                        ? At(key.id, controls, BottomLeft, Vector2.zero, Vector2.one * key.size).gameObject.AddComponent<TouchWheel>()
                        : Icon("touch_" + key.picture, controls, BottomLeft, Vector2.zero, key.size);
                    image.name = key.id;
                    image.raycastTarget = false;
                    image.rectTransform.pivot = Center;
                    buttons.Add(new Preview { key = key, image = image, normal = image.sprite, held = wheel ? null : Picture("touch_" + key.picture + "_down") });
                    if (key.picture == "slot")
                        Label(key == TouchLayout.Change ? "?" : key.title, image.transform, Center, Vector2.zero,
                            Vector2.one * (key.size * 0.72f), 32, TextAnchor.MiddleCenter, Gold, true).Outlined(Navy);
                }

            var bar = At("Toolbar", area, new Vector2(0.5f, 1), Vector2.zero, new Vector2(0, TouchLayout.Toolbar));
            bar.anchorMin = TopLeft;
            bar.anchorMax = TopRight;
            var band = Stretch("Band", bar);
            band.sizeDelta = new Vector2(1200, 0); // extend the background under display cutouts
            Shape(band, NavyDeep, Navy);
            Label("自定义按键", bar, TopLeft, new Vector2(26, -8), new Vector2(308, 50), 36, TextAnchor.MiddleLeft, Color.white, true);
            status = Label(Hint, bar, TopLeft, new Vector2(26, -56), new Vector2(320, 38), 26, TextAnchor.MiddleLeft, Pale);

            var tabs = At("Modes", bar, new Vector2(0.31f, 0.5f), Vector2.zero, new Vector2(276, 76));
            tabs.pivot = Center;
            void Tab(string name, float x, bool forItems)
            {
                var tab = At(name, tabs, TopLeft, new Vector2(x, 0), new Vector2(132, 76));
                Clickable(Round(tab, Ink, NavyDeep, 10), () => { if (finger == null) Show(forItems); });
                Label(name, tab, Center, Vector2.zero, tab.sizeDelta, 30, TextAnchor.MiddleCenter, Color.white);
            }
            Tab("竞速赛", 0, false);
            Tab("道具赛", 144, true);
            highlight = At("Selected", tabs, BottomLeft, Vector2.zero, new Vector2(112, 6));
            Round(highlight, Cyan, Cyan, 3);

            SizeControls(bar);
            Push(bar, "恢复默认", TopRight, new Vector2(-326, -16), new Vector2(192, 76), Look.Second, 28, () =>
            {
                if (finger != null) return;
                draft.ResetVisible();
                Show(items);
                Message("保存后恢复默认按键", Cyan);
            }).GetComponentInChildren<Text>().rectTransform.sizeDelta -= new Vector2(24, 0);
            Push(bar, "取消", TopRight, new Vector2(-188, -16), new Vector2(124, 76), Look.Second, 30, back);
            Push(bar, "保存", TopRight, new Vector2(-24, -16), new Vector2(150, 76), Look.Main, 32, () =>
            {
                if (finger != null) return;
                try
                {
                    PlayerPrefs.SetString(TouchPad.LayoutKey, draft.Encode());
                    PlayerPrefs.Save();
                }
                catch (PlayerPrefsException) { Message("按键保存失败，请重试", Warning); return; }
                if (RaceHud.Current && RaceHud.Current.Touch) RaceHud.Current.Touch.ApplyLayout(draft);
                back();
            });
            selected = buttons[0];
            Fit();
        }

        // The map and the speed display are fixed reference points when moving the thumb controls.
        void References()
        {
            var hud = RaceHud.Current;
            var guides = Stretch("References", area);
            guides.gameObject.AddComponent<CanvasGroup>().alpha = 0.58f;
            dash = RaceDash.Create(guides);
            dash.Show(default);
            if (hud.Route is { Length: > 0 } route)
            {
                var map = At("MiniMap", guides, TopRight, hud.MapBox.anchoredPosition, hud.MapBox.sizeDelta);
                Round(map, NavyDeep, Navy, 12);
                var line = At("Route", map, Center, new Vector2(0, -16), new Vector2(150, 150)).gameObject.AddComponent<RouteMap>();
                line.SetRoute(route);
                line.raycastTarget = false;
            }
            var tint = new Color(Cyan.r, Cyan.g, Cyan.b, 0.48f);
            horizontal = At("Horizontal", area, BottomLeft, Vector2.zero, new Vector2(0, 2));
            horizontal.anchorMax = BottomRight;
            vertical = At("Vertical", area, BottomLeft, Vector2.zero, new Vector2(2, 0));
            vertical.anchorMax = TopLeft;
            Shape(horizontal, tint, tint);
            Shape(vertical, tint, tint);
        }

        void SizeControls(RectTransform bar)
        {
            slider = At("SizeSlider", bar, new Vector2(0.535f, 0.5f), Vector2.zero, new Vector2(236, 96));
            slider.pivot = Center;
            void StepBy(float amount)
            {
                if (finger == null) Resize(draft.Scale(selected.key) + amount);
            }
            Push(slider, "-", new Vector2(0, 0.5f), new Vector2(-76, 0), new Vector2(76, 76), Look.Second, 48, () => StepBy(-Step)).GetComponentInChildren<Text>().Literal();
            Push(slider, "+", new Vector2(1, 0.5f), new Vector2(76, 0), new Vector2(76, 76), Look.Second, 44, () => StepBy(Step)).GetComponentInChildren<Text>().Literal();
            selection = Label("", slider, TopLeft, new Vector2(10, 0), new Vector2(131, 40), 26, TextAnchor.MiddleLeft, Color.white);
            percent = Label("", slider, TopRight, new Vector2(-10, 0), new Vector2(80, 40), 28, TextAnchor.MiddleRight, Cyan);
            Round(At("Rail", slider, BottomLeft, new Vector2(18, 23), new Vector2(Travel, 12)), Ink, Ink, 6);
            fill = At("Fill", slider, BottomLeft, new Vector2(18, 23), Vector2.zero);
            Round(fill, Cyan, Sky, 6);
            knob = At("Knob", slider, BottomLeft, Vector2.zero, new Vector2(36, 36));
            Round(knob, Color.white, Pale, 18);
        }

        void OnDestroy()
        {
            // UiKit creates a sprite per picture. Only the backing textures are shared.
            foreach (var button in buttons)
            {
                Destroy(button.normal);
                Destroy(button.held);
            }
        }

        void OnRectTransformDimensionsChange() { if (selected != null) Fit(); }
        void OnApplicationFocus(bool focused) { if (!focused && finger != null) Show(items); }

        void Fit()
        {
            var size = ((RectTransform)transform).rect.size;
            float scale = RaceHud.RaceScale(size.x);
            if (scale <= 0) return;
            area.localScale = new Vector3(scale, scale, 1);
            area.sizeDelta = size / scale;
            ((RectTransform)dash.transform).anchoredPosition = RaceHud.Current.Dash.anchoredPosition;
            draft = draft.Fit(area.rect.size);
            Show(items);
        }

        void Message(string text, Color color) => (status.text, status.color) = (text, color);

        void Show(bool forItems)
        {
            items = forItems;
            dash.Gauge = !items;
            horizontal.gameObject.SetActive(false);
            vertical.gameObject.SetActive(false);
            finger = null;
            Message(Hint, Pale);
            highlight.anchoredPosition = new Vector2(items ? 154 : 10, 0);
            foreach (var button in buttons)
            {
                var key = button.key;
                bool visible = Array.IndexOf(items ? TouchLayout.Speed : TouchLayout.Items, key) < 0;
                button.image.gameObject.SetActive(visible);
                if (!visible) continue;
                button.Rect.anchoredPosition = draft.Position(key, area.rect.size, items);
                button.Rect.localScale = Vector3.one * draft.Scale(key);
                button.image.sprite = button.normal;
                button.image.color = Color.white;
            }
            Select(selected.image.gameObject.activeSelf ? selected : buttons[0]);
        }

        void Select(Preview button)
        {
            selected.image.sprite = selected.normal;
            if (selected.image is TouchWheel old) old.Paint(false);
            selected = button;
            selected.Rect.SetAsLastSibling();
            selected.image.sprite = selected.held;
            if (selected.image is TouchWheel wheel) wheel.Paint(true);
            selection.text = selected.key.title;
            Gauge(draft.Scale(selected.key));
        }

        void Gauge(float scale)
        {
            float x = Travel * Mathf.InverseLerp(TouchLayout.Minimum, TouchLayout.Maximum, scale);
            fill.sizeDelta = new Vector2(x, 12);
            knob.anchoredPosition = new Vector2(x, 11);
            percent.text = $"{Mathf.RoundToInt(scale * 100)}%";
        }

        void Resize(float value)
        {
            var key = selected.key;
            float scale = Mathf.Clamp(Mathf.Round(value / Step) * Step, TouchLayout.Minimum, TouchLayout.Maximum);
            var size = area.rect.size;
            var at = TouchLayout.Limit(key, size, selected.Rect.anchoredPosition, scale);
            string problem = draft.Conflict(key, size, at, scale, items);
            if (problem != null) { Message(problem, Warning); return; }
            draft.Set(key, size, at, scale);
            selected.Rect.anchoredPosition = at;
            selected.Rect.localScale = Vector3.one * scale;
            Gauge(scale);
            Message(Hint, Pale);
        }

        void Slide(PointerEventData data)
        {
            RectTransformUtility.ScreenPointToLocalPointInRectangle(slider, data.position, data.pressEventCamera, out var point);
            Resize(Mathf.Lerp(TouchLayout.Minimum, TouchLayout.Maximum, 0.5f + point.x / Travel));
        }

        Vector2 Point(PointerEventData data)
        {
            RectTransformUtility.ScreenPointToLocalPointInRectangle(area, data.position, data.pressEventCamera, out var local);
            return local - area.rect.min;
        }

        public void OnPointerDown(PointerEventData data)
        {
            if (finger != null) return;
            sizing = RectTransformUtility.RectangleContainsScreenPoint(slider, data.position, data.pressEventCamera);
            if (sizing) { finger = data.pointerId; Slide(data); return; }
            var point = Point(data);
            if (point.y > area.rect.height - TouchLayout.Toolbar) return;
            Preview hit = null;
            float nearest = 0;
            foreach (var button in buttons)
            {
                if (!button.image.gameObject.activeSelf) continue;
                float d = Vector2.Distance(button.Rect.anchoredPosition, point) - button.key.size * draft.Scale(button.key) * 0.5f;
                if (d > nearest) continue;
                nearest = d;
                hit = button;
            }
            if (hit == null) return;
            Select(hit);
            finger = data.pointerId;
            offset = selected.Rect.anchoredPosition - point;
            moved = false;
            conflict = null;
            Message(Hint, Pale);
        }

        public void OnDrag(PointerEventData data)
        {
            if (data.pointerId != finger) return;
            if (sizing) { Slide(data); return; }
            horizontal.gameObject.SetActive(true);
            vertical.gameObject.SetActive(true);
            moved = true;
            var key = selected.key;
            var size = area.rect.size;
            float scale = draft.Scale(key);
            var at = TouchLayout.Limit(key, size, Point(data) + offset, scale);
            selected.Rect.anchoredPosition = at;
            horizontal.anchoredPosition = new Vector2(0, at.y);
            vertical.anchoredPosition = new Vector2(at.x, 0);
            conflict = draft.Conflict(key, size, at, scale, items);
            selected.image.color = conflict == null ? Color.white : Warning;
            Message(conflict ?? Hint, conflict == null ? Pale : Warning);
        }

        public void OnPointerUp(PointerEventData data)
        {
            if (data.pointerId != finger) return;
            if (sizing) { Slide(data); finger = null; return; }
            // InputSystem can deliver the final motion together with the release.
            if (moved || Vector2.Distance(data.position, data.pressPosition) >= EventSystem.current.pixelDragThreshold)
                OnDrag(data);
            if (moved && conflict == null)
                draft.Set(selected.key, area.rect.size, selected.Rect.anchoredPosition, draft.Scale(selected.key));
            Show(items);
            if (conflict != null) Message(conflict, Warning);
        }
    }
}
