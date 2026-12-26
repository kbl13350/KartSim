using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>A place of the quest under way, for the marks in the city and on the map: ? where it ends, ★ where something is to be fetched.</summary>
    struct CityMark { public char sign; public double x, z; public double? y; public string label, person; }

    /// <summary>The city from above (city-map-window.ts): where one is, one's kart, the others, the stations and the way; it is zoomed, dragged and pressed for a goal.</summary>
    sealed class CityMapView : MonoBehaviour, IPointerDownHandler, IPointerUpHandler, IDragHandler, IScrollHandler, IPointerMoveHandler, IPointerExitHandler
    {
        const float Image = 1024, Span = 944, Slop = 6, RoadsFrom = 2.5f;
        const float X0 = -2745, Z0 = -1900, X1 = -70, Z1 = 1595;
        public const float Most = 10, Step = 1.6f;

        City city;
        RawImage picture, roads;
        CityInk ink;
        Sheet words;
        Texture2D art, lanes;
        Vector2 size;
        float cx, cz, zoom, grain, pinch;
        bool centred, moved;
        Vector2? press, over;
        Vector2 pressedAt, from;
        readonly Dictionary<int, Vector2> fingers = new();

        /// <summary>`grain`: how large its signs and letters are, next to the web's.</summary>
        public static CityMapView On(RectTransform panel, City city, float grain = 1)
        {
            UiKit.Stretch("Sea", panel).gameObject.AddComponent<Image>().color = WebUi.Hex(0x22526c);
            var view = panel.gameObject.AddComponent<CityMapView>();
            (view.city, view.grain, view.size) = (city, grain, panel.rect.size);
            panel.gameObject.AddComponent<RectMask2D>();
            view.picture = Layer("Picture", panel, view.art = CityData.Picture(CityData.Parts.minimap));
            view.roads = Layer("Roads", panel, null);
            view.ink = CityInk.On(panel, "Signs");
            view.words = new Sheet(UiKit.Stretch("Words", panel));
            return view;
        }

        static RawImage Layer(string name, Transform parent, Texture2D art)
        {
            var image = UiKit.Stretch(name, parent).gameObject.AddComponent<RawImage>();
            (image.texture, image.raycastTarget) = (art, false);
            return image;
        }

        float Scale => Mathf.Min(size.x / (X1 - X0), size.y / (Z1 - Z0)) * zoom;
        Vector2 At(double x, double z) => new(size.x / 2 + ((float)x - cx) * Scale, size.y / 2 + ((float)z - cz) * Scale);
        (double x, double z) Place(Vector2 at) => (cx + (at.x - size.x / 2) / Scale, cz + (at.y - size.y / 2) / Scale);

        void Clamp()
        {
            zoom = Mathf.Clamp(zoom, 1, Most);
            float wide = size.x / 2 / Scale, high = size.y / 2 / Scale;
            static float Within(float value, float low, float top) => low > top ? (low + top) / 2 : Mathf.Clamp(value, low, top);
            (cx, cz) = (Within(cx, X0 + wide, X1 - wide), Within(cz, Z0 + high, Z1 - high));
        }

        public void Zoom(float factor, Vector2? about = null)
        {
            var at = about ?? size / 2;
            var (x, z) = Place(at);
            zoom = Mathf.Clamp(zoom * factor, 1, Most);
            (cx, cz) = ((float)x - (at.x - size.x / 2) / Scale, (float)z - (at.y - size.y / 2) / Scale);
            Clamp();
        }
        public bool Largest => zoom >= Most;
        public bool Smallest => zoom <= 1;

        public void Locate()
        {
            if (city.Here is not { } me) return;
            (cx, cz, zoom) = ((float)me.x, (float)me.z, Mathf.Max(zoom, 2));
            Clamp();
        }

        /// <summary>First the own place, and where the quest leads.</summary>
        void Centre()
        {
            centred = true;
            zoom = 1;
            var points = new List<(double x, double z)>();
            if (city.Here is { } me) points.Add((me.x, me.z));
            foreach (var mark in city.QuestMarks) points.Add((mark.x, mark.z));
            if (city.QuestArea is { } area) { points.Add((area.x - area.radius, area.z - area.radius)); points.Add((area.x + area.radius, area.z + area.radius)); }
            if (points.Count == 0) (cx, cz) = ((X0 + X1) / 2, (Z0 + Z1) / 2);
            else if (points.Count == 1) (cx, cz, zoom) = ((float)points[0].x, (float)points[0].z, 2);
            else
            {
                double x0 = points.Min(p => p.x), x1 = points.Max(p => p.x), z0 = points.Min(p => p.z), z1 = points.Max(p => p.z);
                (cx, cz) = ((float)(x0 + x1) / 2, (float)(z0 + z1) / 2);
                zoom = Mathf.Min(2, Mathf.Min(size.x / (float)(x1 - x0 + 240), size.y / (float)(z1 - z0 + 240)) / Scale);
            }
            Clamp();
        }

        /// <summary>The roads in cells of two metres, sharper than the picture.</summary>
        void Lanes(CityNav nav)
        {
            int x0 = Mathf.FloorToInt((X0 - nav.x0) / nav.cell), z0 = Mathf.FloorToInt((Z0 - nav.z0) / nav.cell), wide = Mathf.CeilToInt((X1 - X0) / nav.cell), high = Mathf.CeilToInt((Z1 - Z0) / nav.cell);
            var cells = new byte[wide * high];
            for (int n = 0; n < nav.count; n++)
            {
                if (nav.road[n] == 0) continue;
                int x = nav.nodeCell[n] % nav.width - x0, z = nav.nodeCell[n] / nav.width - z0;
                if (x >= 0 && z >= 0 && x < wide && z < high) cells[(high - 1 - z) * wide + x] = 255;
            }
            lanes = new Texture2D(wide, high, TextureFormat.Alpha8, false) { wrapMode = TextureWrapMode.Clamp };
            lanes.LoadRawTextureData(cells);
            lanes.Apply(false, true);
            roads.texture = lanes;
        }

        void OnDestroy() { Destroy(art); Destroy(lanes); }

        void Label(string text, Vector2 at, float px, int color) => words.Write(text, at.x - 300, at.y - 20, 600, 40, Mathf.RoundToInt(px * grain), color, 0x040e24, 0, thick: 1.5f);

        public void Frame()
        {
            if (!centred) Centre();
            if (!lanes && city.Navigator.Nav is { } nav) Lanes(nav);
            var (left, top) = Place(Vector2.zero);
            var (right, bottom) = Place(size);
            var (from, to) = (CityMapView.Pixel(left, top), CityMapView.Pixel(right, bottom));
            picture.uvRect = new Rect(from.x / Image, 1 - to.y / Image, (to.x - from.x) / Image, (to.y - from.y) / Image);
            roads.enabled = lanes && zoom >= RoadsFrom;
            roads.color = WebUi.Hex(0xdcdcc9, Mathf.Min(1, (zoom - RoadsFrom) / 1.5f));
            roads.uvRect = new Rect(((float)left - X0) / (X1 - X0), 1 - ((float)bottom - Z0) / (Z1 - Z0), (float)(right - left) / (X1 - X0), (float)(bottom - top) / (Z1 - Z0));
            ink.Begin();
            words.Begin();
            var way = city.Navigator.Route;
            if (way.Count > 1)
                foreach (var (color, width) in new[] { (0x0b5d1e, 8f), (0x5cf26a, 4.5f) })
                {
                    foreach (var point in way) { var at = At(point.x, point.z); ink.To(at.x, at.y); }
                    ink.Stroke(WebUi.Hex(color), width * grain, false, true);
                }
            foreach (var peer in city.Fleet.All)
            {
                if (!peer.placed) continue;
                var (x, z) = CityData.Design(peer.Position);
                var at = At(x, z);
                ink.Arc(at.x, at.y, 4 * grain).Fill(WebUi.Hex(0xffd23f), keep: true).Stroke(CityInk.Dark, 1.5f * grain);
            }
            var hovered = over is { } mouse ? StationUnder(mouse) : null;
            foreach (var station in CityData.Places)
            {
                if (station.kind != "fuel") continue;
                var at = At(station.x, station.z);
                bool big = station == hovered;
                ink.Pump(at.x - (big ? 8 : 6) * grain, at.y - (big ? 11 : 8) * grain, (big ? 18 : 14) * grain, WebUi.Hex(big ? 0xffc06a : 0xff9a3c));
                if (big || zoom >= 3) Label(station.name, at + Vector2.down * (18 * grain), 12, 0xffe0b0);
            }
            if (city.Mine is { } mine)
            {
                bool driven = mine.driver != 0 && mine.driver != city.Me;
                var pose = city.MinePose.Value;
                var at = At(pose.x, pose.z);
                ink.Box(at.x - 9 * grain, at.y - 6 * grain, 18 * grain, 12 * grain, 3 * grain).Fill(WebUi.Hex(0xff5c5c), keep: true).Stroke(Color.white, 2 * grain);
                Label(driven ? "我的车（有人在开）" : mine.locked ? "我的车 · 已上锁" : "我的车", at + Vector2.down * (16 * grain), 13, 0xffb0b0);
            }
            if (city.QuestArea is { } area)
            {
                var at = At(area.x, area.z);
                float radius = Mathf.Max((float)area.radius * Scale, 8);
                ink.Arc(at.x, at.y, radius).Fill(WebUi.Hex(0xffd21f, 0.18f), keep: true).Stroke(WebUi.Hex(0xffd21f), 2.5f * grain, dash: 8 * grain, gap: 6 * grain);
                Label(area.name, at + Vector2.down * (radius + 10 * grain), 13, 0xffe9a8);
            }
            foreach (var mark in city.QuestMarks) Target(mark, At(mark.x, mark.z));
            if (city.Navigator.Goal is { } goal)
            {
                var at = At(goal.x, goal.z);
                ink.Pin(at.x, at.y - 12 * grain, 11 * grain);
                Label(goal.label, at + Vector2.down * (34 * grain), 13, 0xb8ffc0);
            }
            if (city.Here is { } me) { var at = At(me.x, me.z); ink.Me(at.x, at.y, (float)me.heading, grain); }
            Bar();
            ink.End();
            words.End();
        }

        /// <summary>A pixel of the picture.</summary>
        static Vector2 Pixel(double x, double z) => new((float)(Image / 2 + (x - CityData.MiddleX) * Span / CityData.LongSide), (float)(Image / 2 + (z - CityData.MiddleZ) * Span / CityData.LongSide));

        /// <summary>A place of the quest; outside of the picture it lies at the edge with an arrow.</summary>
        void Target(in CityMark mark, Vector2 at)
        {
            float left = 26 * grain, right = size.x - 26 * grain, top = 30 * grain, bottom = size.y - 46 * grain;
            Color gold = WebUi.Hex(0xffd21f), brown = WebUi.Hex(0x5a2a00);
            bool star = mark.sign == '★';
            if (at.x >= left && at.x <= right && at.y >= top && at.y <= bottom + 30 * grain)
            {
                ink.Arc(at.x, at.y, 4 * grain).Fill(gold, keep: true).Stroke(brown, 2 * grain);
                CityArt.Sign(words, mark.sign, at.x, at.y - 5 * grain, (star ? 24 : 30) * grain);
                Label(mark.label, at + Vector2.down * ((star ? 32 : 38) * grain), 13, 0xffe9a8);
                return;
            }
            var middle = new Vector2((left + right) / 2, (top + bottom) / 2);
            var way = at - middle;
            float k = Mathf.Min((right - middle.x) / Mathf.Max(Mathf.Abs(way.x), 1e-6f), (bottom - middle.y) / Mathf.Max(Mathf.Abs(way.y), 1e-6f));
            var edge = middle + way * k;
            (ink.Moved, ink.Turned, ink.Size) = (edge, Mathf.Atan2(way.y, way.x) * Mathf.Rad2Deg, grain);
            ink.To(24, 0).To(13, 8).To(13, -8).Fill(gold, keep: true).Stroke(brown, 2);
            (ink.Moved, ink.Turned, ink.Size) = (Vector2.zero, 0, 1);
            CityArt.Sign(words, mark.sign, edge.x, edge.y + 10 * grain, (star ? 22 : 28) * grain);
        }

        void Bar()
        {
            float target = 90 * grain / Scale, step = Mathf.Pow(10, Mathf.Floor(Mathf.Log10(target))), metres = new[] { 10, 5, 2, 1 }.Select(times => times * step).First(one => one <= target);
            float wide = metres * Scale, x = 14 * grain, y = size.y - 16 * grain;
            ink.To(x, y).To(x + wide, y).Stroke(CityInk.Dark, 5 * grain, false);
            ink.To(x, y).To(x + wide, y).Stroke(Color.white, 2.5f * grain, false);
            Label(CityNavigator.Far(metres), new Vector2(x + wide / 2, y - 11 * grain), 12, 0xffffff);
        }

        CityData.Place StationUnder(Vector2 at) => CityData.Places.FirstOrDefault(one => one.kind == "fuel" && At(one.x, one.z) is var p && Mathf.Abs(at.x - p.x) <= 10 * grain && at.y >= p.y - 12 * grain && at.y <= p.y + 8 * grain);

        // ---- the mouse, a finger, two fingers

        Vector2 Point(PointerEventData data)
        {
            RectTransformUtility.ScreenPointToLocalPointInRectangle((RectTransform)transform, data.position, data.pressEventCamera, out var at);
            var rect = ((RectTransform)transform).rect;
            return new Vector2(at.x - rect.xMin, rect.yMax - at.y);
        }

        public void OnPointerDown(PointerEventData data)
        {
            if (data.button == PointerEventData.InputButton.Right) { city.Navigator.Clear(); return; }
            if (data.button != PointerEventData.InputButton.Left) return;
            fingers[data.pointerId] = Point(data);
            (press, pressedAt, from, moved) = (Point(data), new Vector2(cx, cz), Point(data), fingers.Count > 1);
            if (fingers.Count == 2) pinch = Vector2.Distance(fingers.Values.First(), fingers.Values.Last());
        }

        public void OnDrag(PointerEventData data)
        {
            if (press == null || !fingers.ContainsKey(data.pointerId)) return;
            var at = fingers[data.pointerId] = Point(data);
            if (fingers.Count == 2)
            {
                var (a, b) = (fingers.Values.First(), fingers.Values.Last());
                float apart = Vector2.Distance(a, b);
                if (pinch > 1) Zoom(apart / pinch, (a + b) / 2);
                pinch = apart;
                return;
            }
            if (!moved && (at - from).magnitude < Slop * grain) return;
            moved = true;
            (cx, cz) = (pressedAt.x - (at.x - from.x) / Scale, pressedAt.y - (at.y - from.y) / Scale);
            Clamp();
        }

        public void OnPointerUp(PointerEventData data)
        {
            fingers.Remove(data.pointerId);
            if (fingers.Count > 0) { (from, pressedAt) = (fingers.Values.First(), new Vector2(cx, cz)); return; }
            if (press == null || data.button != PointerEventData.InputButton.Left) return;
            press = null;
            if (moved) return;
            var at = Point(data);
            if (StationUnder(at) is { } station) { Lead(city, station); return; }
            var (x, z) = Place(at);
            city.Navigator.Lead(x, z);
        }

        public static void Lead(City city, CityData.Place station) => city.Navigator.Lead(station.park.Value.x, station.park.Value.z, station.name);

        public void OnPointerMove(PointerEventData data) => over = Point(data);
        public void OnPointerExit(PointerEventData _) => over = null;
        public void OnScroll(PointerEventData data) => Zoom(Mathf.Exp(data.scrollDelta.y * 0.15f), Point(data));
    }
}
