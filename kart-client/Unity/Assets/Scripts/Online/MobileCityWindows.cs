using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>The windows of 卡丁城 on the phone: the same as the web's, in the look of the mobile game, with buttons in the place of the keys.</summary>
    sealed partial class MobileCity
    {
        static readonly Color Slate = new(0.33f, 0.4f, 0.6f);

        string open;
        RectTransform window;
        /// <summary>Draws what changes in the open window.</summary>
        Action refresh;
        double drawnAt;
        int page;

        void ShowWindow(double now)
        {
            if (open != city.Window)
            {
                if (window) UnityEngine.Object.Destroy(window.gameObject);
                (window, refresh, open, page) = (null, null, city.Window, 0);
                if (open != null) OpenWindow();
            }
            if (refresh == null || now - drawnAt < 250) return;
            drawnAt = now;
            refresh();
        }

        void OpenWindow()
        {
            switch (open)
            {
                case "menu": OpenMenu(); break;
                case "help": OpenHelp(); break;
                case "map": OpenMap(); break;
                case "refuel": OpenRefuel(); break;
                case "rescue": OpenRescue(); break;
                default: OpenMore(); break;
            }
        }

        /// <summary>A light card with a dark head and a cross over the darkened city.</summary>
        RectTransform Window(string title, float width, float height, bool closes = true)
        {
            window = Stretch("Window", hud.transform);
            window.SetAsLastSibling();
            var shade = Shape(window, new Color(0.04f, 0.07f, 0.18f, 0.5f), new Color(0.04f, 0.07f, 0.18f, 0.5f));
            shade.raycastTarget = true;
            var card = At("Card", window, Center, Vector2.zero, new Vector2(width, height));
            Framed(card, new Color(0.5f, 0.75f, 1), Paper, PaperDeep, 12).GetComponent<Slant>().raycastTarget = true;
            Cover(card, Pattern.Kind.Checker, 110, new Color(0.3f, 0.5f, 0.9f, 0.05f), Pattern.Fade.Up, 0.4f, 4);
            var head = At("Head", card, TopLeft, new Vector2(3, -3), new Vector2(width - 6, 72));
            Shape(head, new Color(0.2f, 0.3f, 0.6f), Navy);
            Cover(head, Pattern.Kind.Checker, 60, new Color(1, 1, 1, 0.05f), Pattern.Fade.ToLeft, 0.4f);
            Label(title, head, TopLeft, new Vector2(30, 0), new Vector2(width - 190, 72), 38, TextAnchor.MiddleLeft, Color.white, true).Fitted();
            if (!closes) return card;
            var cross = At("Close", head, TopRight, Vector2.zero, new Vector2(90, 72));
            Clickable(Shape(cross, Color.clear, Color.clear), Shut);
            Label("×", cross, Center, new Vector2(0, 3), cross.sizeDelta, 60, TextAnchor.MiddleCenter, Color.white);
            return card;
        }

        void Shut() { if (city.Fuel is not { Busy: true }) city.Open(null); }

        static Text Say(RectTransform on, string text, float x, float y, float width, float height, int size, Color color, TextAnchor anchor = TextAnchor.MiddleLeft) =>
            Label(text, on, TopLeft, new Vector2(x, -y), new Vector2(width, height), size, anchor, color);

        // ---- the menu behind the gear

        void OpenMenu()
        {
            var card = Window("卡丁城", 640, 620);
            var things = new (string, Look, Action)[]
            {
                ("继续", Look.Main, Shut), ("地图", Look.Second, () => city.Open("map")), ("车库", Look.Second, () => city.Garage()), ("收音机", Look.Second, () => city.Open("radio")),
                ("操作说明", Look.Second, () => city.Open("help")), ("离开卡丁城", Look.Second, city.Leave),
            };
            for (int i = 0; i < things.Length; i++) Push(card, things[i].Item1, TopLeft, new Vector2(70, -100 - i * 84), new Vector2(500, 70), things[i].Item2, 30, things[i].Item3);
        }

        // ---- help

        void OpenHelp()
        {
            var card = Window("卡丁城操作说明", 1180, 780);
            var pages = CityHelp.Touch;
            for (int i = 0; i < pages.Length; i++)
            {
                int its = i;
                Push(card, pages[i].title, TopLeft, new Vector2(40 + i * 200, -92), new Vector2(184, 58), i == page ? Look.Main : Look.Second, 27, () => { UnityEngine.Object.Destroy(window.gameObject); page = its; OpenHelp(); });
            }
            float y = 172;
            foreach (var row in pages[page].rows)
            {
                bool wide = row.text.Length > 34;
                float high = wide ? 72 : 50;
                var cap = At("Cap", card, TopLeft, new Vector2(40, -y - (high - 44) / 2), new Vector2(130, 44));
                if (row.topic) Round(cap, new Color(1, 0.85f, 0.29f), new Color(0.94f, 0.6f, 0), 22); else Round(cap, NavyDeep, NavyDeep, 8);
                Label(row.keys[0], cap, Center, Vector2.zero, cap.sizeDelta, 24, TextAnchor.MiddleCenter, row.topic ? Brown : Color.white);
                Say(card, row.text, 194, y, 940, high, 24, Ink).Fitted();
                y += high + 8;
            }
            Say(card, pages[page].note, 40, y + 4, 1100, 62, 21, Slate, TextAnchor.UpperLeft).Fitted();
            Push(card, "知道了", Bottom, new Vector2(0, 22), new Vector2(300, 66), Look.Main, 29, Shut);
        }

        // ---- the map

        void OpenMap()
        {
            var card = Window("卡丁城地图", 1420, 850);
            var sea = At("Map", card, TopLeft, new Vector2(20, -90), new Vector2(980, 740));
            Canvas.ForceUpdateCanvases();
            var map = CityMapView.On(sea, city, 1.5f);
            void Tap(string text, float y, Action act) => Push(card, text, TopLeft, new Vector2(912, -y), new Vector2(76, 70), Look.Second, 32, act).SetAsLastSibling();
            Tap("＋", 102, () => map.Zoom(CityMapView.Step));
            Tap("－", 182, () => map.Zoom(1 / CityMapView.Step));
            Push(card, "定位", TopLeft, new Vector2(892, -262), new Vector2(96, 60), Look.Second, 26, map.Locate);
            var board = At("Way", card, TopLeft, new Vector2(1020, -90), new Vector2(380, 200));
            Round(board, new Color(0.1f, 0.24f, 0.52f), new Color(0.08f, 0.18f, 0.42f), 10);
            var name = Say(board, "", 20, 14, 340, 40, 27, new Color(0.72f, 1, 0.75f)).Fitted();
            var far = Say(board, "", 20, 62, 340, 56, 40, Color.white);
            var hint = Say(board, "", 20, 126, 340, 60, 22, Soft, TextAnchor.UpperLeft);
            var buttons = At("Buttons", card, TopLeft, new Vector2(1020, -306), new Vector2(380, 250));
            int state = -1;
            refresh = () =>
            {
                map.Frame();
                var way = city.Navigator;
                if (way.Goal is { } goal)
                {
                    name.text = goal.label;
                    far.text = way.Now switch { CityNavigator.Way.Routing => "规划中…", CityNavigator.Way.OffRoad => "离道路太远", _ => CityNavigator.Far(way.Left) };
                    hint.text = way.Now == CityNavigator.Way.OffRoad ? "开回路上就会显示路线" : "按小地图上的绿线开";
                }
                else (name.text, far.text, hint.text) = ("导航", "", "点击地图上的一点，\n小地图会显示绿色路线。");
                int now = (way.Goal != null ? 1 : 0) + (city.MinePose != null ? 2 : 0);
                if (now == state) return;
                state = now;
                foreach (Transform old in buttons) UnityEngine.Object.Destroy(old.gameObject);
                void Row(int i, string text, bool can, Action act) => Push(buttons, text, TopLeft, new Vector2(0, -i * 78), new Vector2(380, 66), can ? Look.Second : Look.Off, 27, () => { if (can) act(); });
                Row(0, "去我的车", city.MinePose != null, () => { if (city.MinePose is { } kart) way.Lead(kart.x, kart.z, "我的车"); });
                Row(1, "去最近的加油站", true, () => { if (city.Here is { } me) CityMapView.Lead(city, CityFuel.Next(me.x, me.z)); });
                Row(2, "清除导航", way.Goal != null, way.Clear);
            };
            var signs = CityInk.On(At("Signs", card, TopLeft, new Vector2(1020, -548), new Vector2(380, 280)), "Ink");
            signs.Begin();
            float y = 16;
            void Sign(string text) { Say(card, text, 1064, 548 + y - 13, 320, 26, 20, Slate); y += 26; }
            signs.Me(18, y, 0, 1.1f); Sign("我");
            signs.Box(6, y - 7, 24, 15, 4).Fill(WebUi.Hex(0xff5c5c)); Sign("我的车");
            signs.Pump(9, y - 10, 20, WebUi.Hex(0xe07a1c)); Sign("加油站（可点击）");
            signs.Arc(18, y, 6).Fill(WebUi.Hex(0xffd23f)); Sign("其他玩家");
            signs.Pin(18, y - 4, 11); Sign("目的地");
            foreach (var (sign, text) in new[] { ('?', "任务目标"), ('★', "收集点") }) { Seen(card, CityArt.Mark(sign), 1020 + 18 - 22, 548 + y - 22, 44, 44); Sign(text); }
            signs.Arc(18, y, 9).Fill(WebUi.Hex(0xffd21f, 0.25f), keep: true).Stroke(WebUi.Hex(0xd9a400), 2.5f, dash: 4, gap: 4); Sign("寻物范围");
            signs.End();
            Say(card, "双指缩放，拖动平移，点击地图自动导航", 1020, 782, 380, 40, 20, Slate).Fitted();
            refresh();
        }

        // ---- fuel

        static Color Tint(int color) => WebUi.Hex(color);
        static string Sum(double value) => DesktopCity.Sum(value);

        void OpenRefuel()
        {
            var fuel = city.Fuel;
            var card = Window(fuel.Station?.name ?? "加油站", 900, 610);
            var board = At("Tank", card, TopLeft, new Vector2(40, -100), new Vector2(820, 180));
            Round(board, new Color(0.16f, 0.4f, 0.78f), new Color(0.1f, 0.29f, 0.63f), 10);
            var pump = CityInk.On(board, "Pump");
            pump.Begin(); pump.Pump(22, 16, 52, Tint(0x5fe3ff)); pump.End();
            Say(board, fuel.Tank.kart, 96, 16, 420, 50, 29, Color.white).Fitted();
            Say(board, $"{CityFuel.Class(fuel.Tank.size)}油箱 · {CityFuel.Liters(fuel.Tank.capacity)} L", 500, 16, 298, 50, 24, Soft, TextAnchor.MiddleRight);
            var bar = CityInk.On(board, "Bar");
            Text now = Say(board, "", 22, 126, 380, 44, 26, Color.white), after = Say(board, "", 418, 126, 380, 44, 26, Tint(0x5fe3ff), TextAnchor.MiddleRight);
            void Step(string text, int at, Action act) => Push(card, text, TopLeft, new Vector2(40 + at * 280, -300), new Vector2(260, 70), Look.Second, 30, () => { act(); refresh(); });
            Step("－5 L", 0, () => fuel.Step(-5));
            Step("＋5 L", 1, () => fuel.Step(5));
            Step("加满", 2, fuel.Fill);
            Say(card, "加油量", 44, 386, 200, 36, 24, Slate);
            Text add = Say(card, "", 44, 420, 220, 50, 36, Tint(0x1a5fd0)), cost = Say(card, "", 270, 420, 360, 50, 28, Ink, TextAnchor.MiddleCenter), purse = Say(card, "", 600, 420, 256, 50, 28, Ink, TextAnchor.MiddleRight);
            Say(card, $"单价 {fuel.Tank.price} 金币/L", 270, 386, 360, 36, 24, Slate, TextAnchor.MiddleCenter);
            Say(card, "余额", 600, 386, 256, 36, 24, Slate, TextAnchor.MiddleRight);
            var foot = At("Foot", card, Bottom, new Vector2(0, 26), new Vector2(620, 74));
            int state = -1;
            refresh = () =>
            {
                var tank = fuel.Tank;
                double more = Math.Min(fuel.Add, Math.Max(0, tank.capacity - tank.fuel));
                float full = (float)Math.Min(1, tank.fuel / tank.capacity), then = (float)Math.Min(1, (tank.fuel + more) / tank.capacity);
                bar.Begin();
                bar.Box(22, 80, 776, 38, 8).Fill(Tint(0x0b2554));
                bar.Box(26, 84, 768 * full, 30).Fill(Tint(DesktopCity.GaugeColor(full)));
                bar.Box(26 + 768 * full, 84, 768 * (then - full), 30).Fill(Tint(0x5fe3ff));
                bar.End();
                (now.text, after.text) = ($"当前 {CityFuel.Liters(tank.fuel)} L", $"加油后 {CityFuel.Liters(tank.fuel + more)} L");
                bool dear = fuel.Cost(more) > tank.lucci;
                (add.text, cost.text, purse.text) = ($"{CityFuel.Liters(more)} L", $"费用 {Sum(fuel.Cost(more))} 金币", $"{Sum(tank.lucci)} 金币");
                cost.color = purse.color = dear ? Tint(0xd0352b) : Ink;
                if ((fuel.CanBuy ? 1 : 0) == state) return;
                state = fuel.CanBuy ? 1 : 0;
                foreach (Transform old in foot) UnityEngine.Object.Destroy(old.gameObject);
                Push(foot, "加油", TopLeft, Vector2.zero, new Vector2(300, 74), fuel.CanBuy ? Look.Main : Look.Off, 32, fuel.Buy);
                Push(foot, "取消", TopRight, Vector2.zero, new Vector2(300, 74), Look.Second, 32, Shut);
            };
            refresh();
        }

        void OpenRescue()
        {
            var fuel = city.Fuel;
            var tank = fuel.Tank;
            var card = Window("道路救援", 860, 520);
            var at = city.KartPose;
            var next = CityFuel.Next(at.x, at.z);
            Say(card, "油箱空了，车已熄火。", 30, 96, 800, 46, 30, Ink, TextAnchor.MiddleCenter);
            Say(card, "救援车会把你的车拖到最近的加油站：", 30, 146, 800, 46, 28, Ink, TextAnchor.MiddleCenter);
            Say(card, $"{next.name}（约 {CityFuel.Far(CityData.Apart(next.x, next.z, at.x, at.z))}）", 30, 196, 800, 46, 30, Tint(0x1a5fd0), TextAnchor.MiddleCenter);
            var board = At("Fee", card, TopLeft, new Vector2(60, -262), new Vector2(740, 100));
            Round(board, new Color(0.16f, 0.4f, 0.78f), new Color(0.1f, 0.29f, 0.63f), 10);
            if (tank.rescueFee <= 0) Say(board, "本次救援免费", 0, 0, 740, 100, 32, Color.white, TextAnchor.MiddleCenter);
            else if (tank.lucci < tank.rescueFee)
            {
                Say(board, $"救援费用 {Sum(tank.rescueFee)} 金币", 0, 6, 740, 48, 30, Color.white, TextAnchor.MiddleCenter);
                Say(board, "金币不足，本次免费救援", 0, 50, 740, 44, 26, Gold, TextAnchor.MiddleCenter);
            }
            else
            {
                Say(board, $"救援费用 {Sum(tank.rescueFee)} 金币", 30, 0, 400, 100, 32, Color.white);
                Say(board, $"余额 {Sum(tank.lucci)} 金币", 400, 0, 310, 100, 26, Soft, TextAnchor.MiddleRight);
            }
            Push(card, "呼叫救援", Bottom, new Vector2(-165, 28), new Vector2(310, 74), Look.Main, 32, fuel.Call);
            Push(card, "取消", Bottom, new Vector2(165, 28), new Vector2(310, 74), Look.Second, 32, Shut);
        }
    }
}
