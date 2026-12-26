using System;
using System.Collections.Generic;
using System.Globalization;
using UnityEngine;

namespace KartClient
{
    /// <summary>The windows of 卡丁城 on the computer (city-help-window.ts, city-map-window.ts, city-fuel-window.ts), drawn as the web client's: a window of the original with painted fields.</summary>
    sealed partial class DesktopCity
    {
        const int Navy = 0x2a3750, Blue = 0x1a5fd0, Red = 0xd0352b, Grey = 0x5a667d;

        string open;
        RectTransform window;
        /// <summary>Under and over the painted fields.</summary>
        Easel back, front;
        CityInk ink;
        CityMapView map;
        int page;
        /// <summary>The window's place, and that of what it holds.</summary>
        float left, top, width, height;
        float X => left + 18;
        float Y => top + 41;
        float Foot => top + height - 13;

        /// <summary>What a window is called and how large it is; its painter draws the rest.</summary>
        (string title, float width, float height, Action paint)? WindowOf(string name) => name switch
        {
            "help" => ("卡丁城操作说明", 780, 640, PaintHelp),
            "map" => ("卡丁城地图", 900, 852, PaintMap),
            "refuel" => (city.Fuel.Station?.name ?? "加油站", 520, 420, PaintRefuel),
            "rescue" => ("道路救援", 520, 370, PaintRescue),
            _ => MoreWindows(name),
        };

        void ShowWindow()
        {
            if (open == city.Window)
            {
                if (open == "talk" && told != city.Quests.Now) back.Again();
                return;
            }
            if (window) UnityEngine.Object.Destroy(window.gameObject);
            (window, map, open, page) = (null, null, city.Window, 0);
            if (open is null or "garage") return;
            window = UiKit.Stretch("Window", root);
            if (city.Has("garage"))
            {
                // Over its pages.
                var above = window.gameObject.AddComponent<Canvas>();
                (above.overrideSorting, above.sortingOrder) = (true, 4);
                window.gameObject.AddComponent<UnityEngine.UI.GraphicRaycaster>();
            }
            var cover = window.gameObject.AddComponent<UnityEngine.UI.Image>();
            cover.color = Color.clear;
            if (OpenStory() || WindowOf(open) is not { } its) return;
            back = Easel.On(window, "Back", b =>
            {
                b.Frame("CaptionDialog", 0, left, top, width, height);
                b.Mid(WindowOf(open)?.title, 800, top + 23, 20, 0xffffff);
            });
            RectTransform sea = open == "map" ? WebUi.Box("Map", window, 390, 75, 600, 760) : null;
            ink = CityInk.On(window, "Ink");
            front = Easel.On(window, "Front", _ => { ink.Begin(); its.paint(); ink.End(); });
            front.beat = 0.25f;
            (left, top, width, height) = (800 - its.width / 2, 450 - its.height / 2, its.width, its.height);
            back.Now();
            if (sea) (map = CityMapView.On(sea, city)).Frame();
            front.Now();
        }

        void Turn(int to) { page = to; front.Again(); }

        // ---- parts

        static readonly int[] white = { 0xffffff, 0xffffff, 0x183768, 0xdcdcdc }, dark = { 0x404b5f, 0x6a7893, 0x232934, 0x838383 };
        static readonly string[] states = { "Normal", "MouseOn", "Clicked", "Disabled" };

        void Button(string name, string label, float x, float y, float wide, float high, Action act, bool off = false, bool main = false)
        {
            int state = front.StateOf(name, off);
            if (main && state == 0) state = 1;  // the web client gives it the focus
            if (main) front.Frame(Garage.Book.buttons["action" + states[state]], x, y, wide, high); else front.Frame("TextButton", state, x, y, wide, high);
            front.Mid(label, x + wide / 2, y + high / 2, 16, (main ? white : dark)[state]);
            front.Press(name, x, y, wide, high, act, off);
        }

        /// <summary>The name of a key, painted on a button. It is drawn with pictures, for a button lies over the ink.</summary>
        void Badge(string key, float x, float y, float wide)
        {
            foreach (var (inset, color) in new[] { (0, 0x5a6478), (1, 0x15213a) })
                for (int cut = 0; cut < 4; cut++) front.Fill(x + inset + cut, y + inset + 3 - cut, wide - 2 * (inset + cut), 20 - 2 * (inset + 3 - cut), color);
            front.Mid(key, x + wide / 2, y + 10, 11, 0xffffff);
        }

        void Rule(float wide) => front.Fill(800 - wide / 2, Foot - 65, wide, 1, 0xaab0be);

        internal static string Sum(double value) => value.ToString("#,0", CultureInfo.InvariantCulture);

        // ---- help

        void PaintHelp()
        {
            var pages = CityHelp.Pages(GameOptions.CapOf);
            for (int i = 0; i < pages.Length; i++)
            {
                int its = i;
                float x = X + 22 + i * 150, y = Y + 10;
                bool now = i == page;
                ink.Box(x, y, 144, 38, 8, 0).Fill(WebUi.Hex(now ? 0x4096ff : 0xe2e7f0), WebUi.Hex(now ? 0x185cd2 : 0xc8d0de), true).Stroke(WebUi.Hex(now ? 0x1246aa : 0xaab4c6), 1);
                front.Mid(pages[i].title, x + 72, y + 20, 16, now ? 0xffffff : 0x404b5f);
                front.Press(pages[i].title, x, y, 144, 38, () => Turn(its));
            }
            HelpPage(pages[page], X + 22, Y + 48, 736, 480);
            Rule(736);
            Button("知道了", "知道了", 800 - 77.5f, Foot - 54, 155, 42, () => city.Open(null), main: true);
        }

        void HelpPage(CityHelp.Page of, float x, float y, float wide, float high)
        {
            const float Gap = 8, Keys = 180;
            ink.Box(x, y, wide, high).Fill(WebUi.Hex(0x183a80, 0.06f));
            y += 10;
            for (int i = 0; i < of.rows.Length; i++)
            {
                var row = of.rows[i];
                var lines = front.Lines(row.text, 15, wide - Keys - 24);
                float tall = Mathf.Max(30, lines.Count * 21 + 6), at = x + 12, cap = y + (tall - 26) / 2;
                if (i > 0) ink.To(x + 10, y - Gap / 2).To(x + wide - 10, y - Gap / 2).Stroke(WebUi.Hex(0x183a80, 0.12f), 1, false);
                for (int j = 0; j < row.keys.Length; j++)
                {
                    if (j > 0) { if (row.keys.Length == 4) at += 3; else { front.Mid("/", at + 6, cap + 13, 13, Grey); at += 12; } }
                    at += Cap(row.keys[j], at, cap, row.topic);
                }
                for (int j = 0; j < lines.Count; j++) front.From(lines[j], x + Keys + 12, y + (tall - lines.Count * 21) / 2 + 21 * j + 10.5f, 15, Navy);
                y += tall + Gap;
            }
            y += 4;
            // Unity counts the letters of NPC as a little narrower than the browser.
            foreach (string line in front.Lines(of.note, 14, wide - 25)) { front.From(line, x + 12, y + 10, 14, 0x6e788c); y += 20; }
        }

        float Cap(string text, float x, float y, bool topic)
        {
            float wide = Mathf.Max(30, front.Wide(text, 13) + (topic ? 24 : 16));
            if (topic) ink.Box(x, y, wide, 26, 13).Fill(WebUi.Hex(0xffd84a), WebUi.Hex(0xf09a00));
            else
            {
                ink.Box(x, y, wide, 26, 5).Fill(WebUi.Hex(0x15213a), keep: true).Stroke(new Color(1, 1, 1, 0.55f), 1);
                ink.To(x + 4, y + 1.5f).To(x + wide - 4, y + 1.5f).Stroke(new Color(1, 1, 1, 0.25f), 1, false);
            }
            front.Mid(text, x + wide / 2, y + 14, 13, topic ? 0x4a2400 : 0xffffff);
            return wide;
        }

        // ---- the map

        void PaintMap()
        {
            var way = city.Navigator;
            Button("放大地图", "＋", X + 572, Y + 22, 40, 40, () => map.Zoom(CityMapView.Step), map.Largest);
            Button("缩小地图", "－", X + 572, Y + 68, 40, 40, () => map.Zoom(1 / CityMapView.Step), map.Smallest);
            Button("定位", "定位", X + 552, Y + 114, 60, 36, map.Locate);
            float x = X + 636, y = Y + 10;
            ink.Box(x, y, 236, 140, 6).Fill(WebUi.Hex(0x183a80));
            front.From("导航", x + 14, y + 19, 17, 0xffffff);
            if (way.Goal is not { } goal)
            {
                front.From("点击地图上的一点，", x + 14, y + 54, 15, 0xc8dcff);
                front.From("小地图会显示绿色路线。", x + 14, y + 78, 15, 0xc8dcff);
            }
            else
            {
                ink.Pin(x + 22, y + 58, 9);
                front.From(goal.label, x + 38, y + 53, 15, 0xb8ffc0);
                front.From(way.Now switch { CityNavigator.Way.Routing => "规划中…", CityNavigator.Way.OffRoad => "离道路太远", _ => CityNavigator.Far(way.Left) }, x + 14, y + 90, 22, 0xffffff);
                front.From(way.Now == CityNavigator.Way.OffRoad ? "开回路上就会显示路线" : "按小地图上的绿线开", x + 14, y + 119, 13, 0xc8dcff);
            }
            Button("去我的车", "去我的车", x, Y + 162, 236, 42, () => { if (city.MinePose is { } kart) way.Lead(kart.x, kart.z, "我的车"); }, city.MinePose == null);
            Button("去最近的加油站", "去最近的加油站", x, Y + 214, 236, 42, () => { if (city.Here is { } me) CityMapView.Lead(city, CityFuel.Next(me.x, me.z)); });
            Button("清除导航", "清除导航", x, Y + 266, 236, 42, way.Clear, way.Goal == null);
            Legend(x, Y + 326);
            Button("关闭", "关闭", x, Y + 728, 236, 42, () => city.Open(null), main: true);
            Badge("M", X + 800, Y + 739, 44);
        }

        void Legend(float x, float y)
        {
            y += 12;
            float at = x + 16;
            void Row(string text) { front.From(text, x + 36, y, 14, 0x404b5f); y += 26; }
            ink.Me(at, y, 0, 0.8f); Row("我");
            ink.Box(at - 8, y - 5, 16, 10, 3).Fill(WebUi.Hex(0xff5c5c)); Row("我的车");
            ink.Pump(at - 6, y - 7, 14, WebUi.Hex(0xe07a1c)); Row("加油站（可点击）");
            ink.Arc(at, y, 4).Fill(WebUi.Hex(0xffd23f)); Row("其他玩家");
            ink.Pin(at, y - 3, 8); Row("目的地");
            CityArt.Sign(front.Sheet, '?', at, y + 8, 22); Row("任务目标");
            CityArt.Sign(front.Sheet, '★', at, y + 7, 18); Row("收集点");
            ink.Arc(at, y, 7).Fill(WebUi.Hex(0xffd21f, 0.25f), keep: true).Stroke(WebUi.Hex(0xd9a400), 2, dash: 3, gap: 3); Row("寻物范围");
            foreach (var (color, wide) in new[] { (0x0b5d1e, 7f), (0x5cf26a, 4f) }) ink.To(at - 8, y).To(at + 8, y).Stroke(WebUi.Hex(color), wide, false, true);
            Row("行驶路线");
            y += 8;
            foreach (string line in new[] { "＋ － 或滚轮缩放，拖动平移", "点击地图自动导航到那里", "右键清除导航" }) { front.From(line, x + 16, y, 13, 0x6e788c); y += 22; }
        }

        // ---- fuel

        void BlueField(float x, float y, float wide, float high) => ink.Box(x, y, wide, high, 4).Fill(WebUi.Hex(0x2a66c7), WebUi.Hex(0x1a4aa0));

        internal static int GaugeColor(double ratio) => ratio < 0.2 ? 0xff4d4d : ratio < 0.6 ? 0xffd23f : 0x4cff7a;

        void PaintRefuel()
        {
            var fuel = city.Fuel;
            var tank = fuel.Tank;
            double add = Math.Min(fuel.Add, Math.Max(0, tank.capacity - tank.fuel)), cost = fuel.Cost(add);
            const float x = 565;
            float y = Y + 14;
            BlueField(x, y, 470, 110);
            ink.Pump(x + 14, y + 12, 34, WebUi.Hex(0x5fe3ff));
            front.From(tank.kart, x + 58, y + 22, 16, 0xffffff);
            front.Upto($"{CityFuel.Class(tank.size)}油箱 · {CityFuel.Liters(tank.capacity)} L", x + 456, y + 22, 13, 0xbfe6ff);
            ink.Box(x + 14, y + 52, 442, 22, 4).Fill(WebUi.Hex(0x0b2554));
            float now = (float)Math.Min(1, tank.fuel / tank.capacity), after = (float)Math.Min(1, (tank.fuel + add) / tank.capacity);
            ink.Box(x + 16, y + 54, 438 * now, 18).Fill(WebUi.Hex(GaugeColor(now)));
            ink.Box(x + 16 + 438 * now, y + 54, 438 * (after - now), 18).Fill(WebUi.Hex(0x5fe3ff, 0.85f));
            front.From($"当前 {CityFuel.Liters(tank.fuel)} L", x + 14, y + 92, 14, 0xffffff);
            front.Upto($"加油后 {CityFuel.Liters(tank.fuel + add)} L", x + 456, y + 92, 14, 0x5fe3ff);
            y = Y + 136;
            void Change(Action how) { how(); front.Again(); }
            Button("少加 5 升", "－5 L", x, y, 150, 42, () => Change(() => fuel.Step(-5)), fuel.Busy || add <= 0);
            Button("多加 5 升", "＋5 L", x + 160, y, 150, 42, () => Change(() => fuel.Step(5)), fuel.Busy || add >= fuel.Most);
            Button("加满", "加满", x + 320, y, 150, 42, () => Change(fuel.Fill), fuel.Busy || add >= fuel.Most);
            y = Y + 190 + 33;
            bool dear = cost > tank.lucci;
            front.From("加油量", x + 6, y - 13, 14, Navy);
            front.From($"{CityFuel.Liters(add)} L", x + 6, y + 13, 20, Blue);
            front.Mid($"单价 {tank.price} 金币/L", 800, y - 13, 13, Navy);
            front.Mid($"费用 {Sum(cost)} 金币", 800, y + 13, 16, dear ? Red : Navy);
            front.Upto("余额", x + 464, y - 13, 14, Navy);
            front.Upto($"{Sum(tank.lucci)} 金币", x + 464, y + 13, 16, dear ? Red : Navy);
            Rule(470);
            Button("加油", "加油", 635, Foot - 54, 155, 42, fuel.Buy, !fuel.CanBuy, true);
            Button("取消", "取消", 810, Foot - 54, 155, 42, () => city.Open(null), fuel.Busy);
            Badge("ENTER", 736, Foot - 43, 48);
            Badge("ESC", 919, Foot - 43, 38);
        }

        void PaintRescue()
        {
            var fuel = city.Fuel;
            var tank = fuel.Tank;
            TowTruck(725, Y + 12, 150, 62);
            var at = city.KartPose;
            var next = CityFuel.Next(at.x, at.z);
            float y = Y + 84;
            front.Mid("油箱空了，车已熄火。", 800, y + 14, 16, Navy);
            front.Mid("救援车会把你的车拖到最近的加油站：", 800, y + 40, 15, Navy);
            front.Mid($"{next.name}（约 {CityFuel.Far(CityData.Apart(next.x, next.z, at.x, at.z))}）", 800, y + 64, 16, Blue);
            y = Y + 168;
            BlueField(580, y, 440, 58);
            y += 29;
            if (tank.rescueFee <= 0) front.Mid("本次救援免费", 800, y, 18, 0xffffff);
            else if (tank.lucci < tank.rescueFee)
            {
                front.Mid($"救援费用 {Sum(tank.rescueFee)} 金币", 800, y - 12, 16, 0xffffff);
                front.Mid("金币不足，本次免费救援", 800, y + 12, 14, 0xffd23f);
            }
            else
            {
                front.From($"救援费用 {Sum(tank.rescueFee)} 金币", 598, y, 18, 0xffffff);
                front.Upto($"余额 {Sum(tank.lucci)} 金币", 1002, y, 14, 0xbfe6ff);
            }
            Rule(470);
            Button("呼叫救援", "呼叫救援", 617.5f, Foot - 54, 190, 42, fuel.Call, fuel.Busy, true);
            Button("取消", "取消", 827.5f, Foot - 54, 155, 42, () => city.Open(null), fuel.Busy);
            Badge("ENTER", 753.5f, Foot - 43, 48);
            Badge("ESC", 936.5f, Foot - 43, 38);
        }

        void TowTruck(float x, float y, float wide, float high)
        {
            float size = Mathf.Min(wide / 1.6f, high);
            (ink.Moved, ink.Size) = (new Vector2(x + (wide - size * 1.6f) / 2, y + (high - size) / 2), size);
            ink.Box(0, 0.36f, 1.1f, 0.4f, 5 / size).Fill(WebUi.Hex(0xf2a23a));
            ink.Box(1.02f, 0.16f, 0.5f, 0.6f, 6 / size).Fill(WebUi.Hex(0xe0822a));
            ink.Box(1.12f, 0.24f, 0.3f, 0.2f, 3 / size).Fill(WebUi.Hex(0xcfe9ff));
            ink.To(0.7f, 0.36f).To(0.1f, 0.04f).To(-0.02f, 0.3f).Stroke(WebUi.Hex(0x5a6478), 0.06f, false, true);
            foreach (float wheel in new[] { 0.28f, 1.2f }) ink.Arc(wheel, 0.8f, 0.16f).Fill(WebUi.Hex(0x2c3446));
            ink.Box(1.3f, 0.08f, 0.12f, 0.08f).Fill(WebUi.Hex(0xffd23f));
            (ink.Moved, ink.Size) = (Vector2.zero, 1);
        }
    }
}
