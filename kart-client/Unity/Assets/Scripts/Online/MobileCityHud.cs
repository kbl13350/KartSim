using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>What lies over the picture of 卡丁城 on the phone: the small map, which opens the large one, the fuel under it, and the buttons for what the web client has keys for.</summary>
    sealed partial class MobileCity
    {
        const float Near = 0.62f;  // units of the small map for a metre

        RectTransform turner, foot, parkButton, changeButton, lockButton, offer;
        RawImage ground;
        Texture2D picture;
        CityInk marks, gauge;
        Sheet figures;
        Text park, change, bolt, offerText, offerWord;
        CanvasGroup wheel;
        System.Action offered;

        partial void Build()
        {
            hud.MapBox.gameObject.SetActive(false);
            var box = At("CityMap", root, TopRight, new Vector2(-16, -72), new Vector2(250, 222));
            Round(box, Color.white, Color.white, 14);
            box.gameObject.AddComponent<Mask>().showMaskGraphic = true;
            Shape(Stretch("Sea", box), WebUi.Hex(0x22526c), WebUi.Hex(0x22526c));
            turner = At("Turner", box, new Vector2(0.5f, 0.36f), Vector2.zero, Vector2.zero);
            picture = CityData.Picture(CityData.Parts.minimap);
            float side = (float)(1024 / 944.0 * CityData.LongSide) * Near;
            ground = At("Ground", turner, Center, Vector2.zero, new Vector2(side, side)).gameObject.AddComponent<RawImage>();
            (ground.texture, ground.raycastTarget) = (picture, false);
            marks = CityInk.On(At("Marks", turner, Center, Vector2.zero, new Vector2(2, 2)), "Ink");
            var arrow = CityInk.On(At("Me", box, new Vector2(0.5f, 0.36f), Vector2.zero, new Vector2(2, 2)), "Ink");
            arrow.Begin(); arrow.Me(1, 1, 0, 1.6f); arrow.End();
            var press = Stretch("Press", box);
            Clickable(Shape(press, Color.clear, Color.clear), () => city.Open("map"));

            var under = At("Fuel", root, TopRight, new Vector2(-16, -300), new Vector2(250, 60));
            gauge = CityInk.On(under, "Gauge");
            figures = new Sheet(Stretch("Figures", under));
            parkButton = Push(root, "起步", TopRight, new Vector2(-418, -72), new Vector2(124, 62), Look.Main, 26, city.Halt);
            park = parkButton.GetComponentInChildren<Text>();
            changeButton = Push(root, "下车", TopRight, new Vector2(-284, -72), new Vector2(124, 62), Look.Second, 26, city.Change);
            change = changeButton.GetComponentInChildren<Text>();
            lockButton = Push(root, "上锁", TopRight, new Vector2(-284, -144), new Vector2(124, 62), Look.Second, 26, city.Lock);
            bolt = lockButton.GetComponentInChildren<Text>();

            foot = Stretch("Foot", root);
            RoomStick.On(foot, new Vector2(70, 60), to => city.Stick = to);
            Push(foot, "回到路上", BottomRight, new Vector2(-60, 60), new Vector2(190, 74), Look.Second, 28, city.StepToRoad);

            BuildQuests();
            offer = At("Offer", root, new Vector2(0.5f, 1), new Vector2(0, -150), new Vector2(760, 72));
            Round(offer, new Color(0.09f, 0.2f, 0.44f, 0.88f), new Color(0.04f, 0.11f, 0.26f, 0.88f), 12);
            offerText = Label("", offer, TopLeft, new Vector2(24, 0), new Vector2(520, 72), 27, TextAnchor.MiddleLeft, Color.white).Fitted();
            offerWord = Push(offer, "", TopRight, new Vector2(-8, -8), new Vector2(190, 56), Look.Main, 27, () => offered?.Invoke()).GetComponentInChildren<Text>();
        }

        partial void Draw(double now, float seconds)
        {
            ShowWindow(now);
            bool walks = city.OnTwoFeet, drives = city.Seated;
            if (hud.Touch && hud.Touch.gameObject.activeSelf != drives) hud.Touch.gameObject.SetActive(drives);
            if (hud.Touch) hud.Touch.Listening = drives && city.Window == null;
            Show(hud.Dash, drives);
            Show(foot, walks && city.Window == null);
            change.text = walks ? city.Next() is { how: "ride" } ? "坐后座" : "上车" : "下车";
            Show(parkButton, !Covered && drives);
            park.text = city.Halted ? "起步" : "停车";
            Show(changeButton, !Covered && (!walks || city.Next() != null));
            Show(lockButton, !Covered && city.Mine != null);
            bolt.text = city.Mine is { locked: true } ? "解锁" : "上锁";
            DrawMap();
            DrawFuel(now);
            DrawOffer();
            DrawQuests(now);
        }

        void DrawMap()
        {
            if (city.Here is not { } me) return;
            turner.localRotation = Quaternion.Euler(0, 0, (float)me.heading);
            ground.rectTransform.anchoredPosition = new Vector2((float)(CityData.MiddleX - me.x), (float)(me.z - CityData.MiddleZ)) * Near;
            Vector2 At(double x, double z) => new Vector2((float)(x - me.x), (float)(z - me.z)) * Near + Vector2.one;
            marks.Begin();
            var way = city.Navigator.Route;
            if (way.Count > 1)
                foreach (var (color, width) in new[] { (0x0b5d1e, 13f), (0x5cf26a, 7.5f) })
                {
                    foreach (var point in way) { var at = At(point.x, point.z); marks.To(at.x, at.y); }
                    marks.Stroke(WebUi.Hex(color), width * Near, false, true);
                }
            foreach (var station in CityData.Places)
            {
                if (station.kind != "fuel" || CityData.Apart(station.x, station.z, me.x, me.z) > 320) continue;
                Upright(At(station.x, station.z), me.heading);
                marks.Pump(-9, -11, 20, WebUi.Hex(0xff9a3c));
                Upright(Vector2.zero, 0);
            }
            foreach (var peer in city.Fleet.All)
            {
                if (!peer.placed) continue;
                var (x, z) = CityData.Design(peer.shown);
                var at = At(x, z);
                marks.Arc(at.x, at.y, 6).Fill(WebUi.Hex(CityKart.Color(city.Instance, peer.Seat)), keep: true).Stroke(CityInk.Dark, 2);
            }
            foreach (var mark in city.QuestMarks) { var at = At(mark.x, mark.z); marks.Arc(at.x, at.y, 7).Fill(WebUi.Hex(0xffd21f), keep: true).Stroke(WebUi.Hex(0x5a2a00), 2.5f); }
            if (city.Navigator.Goal is { } goal) { Upright(At(goal.x, goal.z), me.heading); marks.Pin(0, -14, 14); Upright(Vector2.zero, 0); }
            marks.End();
        }

        /// <summary>Signs stand upright on the map that turns.</summary>
        void Upright(Vector2 at, double heading) => (marks.Moved, marks.Turned) = (at, (float)heading);

        void DrawFuel(double now)
        {
            gauge.Begin();
            figures.Begin();
            if (city.Navigator.Goal != null && !Covered) figures.Write(city.Navigator.Text, -150, -36, 396, 28, 21, 0xb8ffc0, 0x040e24, 1, thick: 1.5f);
            if (!Covered && city.Fuel is { Active: true } fuel)
            {
                string warning = fuel.Warning;
                bool blink = (long)(now / 400) % 2 == 0;
                float ratio = (float)fuel.Ratio;
                int level = DesktopCity.GaugeColor(ratio);
                gauge.Pump(0, 2, 30, WebUi.Hex(warning is "empty" or "critical" ? blink ? 0xff5c5c : 0xffd23f : warning == "low" ? 0xffd23f : 0xffffff));
                gauge.Box(34, 4, 216, 24, 6).Fill(new Color(0.02f, 0.06f, 0.16f, 0.8f), keep: true).Stroke(new Color(1, 1, 1, 0.7f), 1.5f);
                if (ratio > 0 && !(warning == "critical" && !blink)) gauge.Box(37, 7, Mathf.Max(8, 210 * ratio), 18, 4).Fill(WebUi.Hex(level));
                figures.Write($"{CityFuel.Liters(fuel.Level)} / {CityFuel.Liters(fuel.Tank.capacity)} L", 34, 3, 216, 25, 19, 0xffffff, 0x040e24, 0, thick: 1.5f);
                string range = fuel.Tank.empty ? "油箱空了 · 已熄火" : $"可行驶 {CityFuel.Far(fuel.Range)}";
                figures.Write(range, 0, 32, 160, 26, 19, fuel.Tank.empty ? 0xff8080 : warning == null ? 0xffffff : level, 0x040e24, thick: 1.5f);
                if (fuel.Nearest is { } next)
                {
                    string far = CityFuel.Far(next.distance);
                    figures.Write(far, 130, 32, 120, 26, 19, 0xffffff, 0x040e24, 1, thick: 1.5f);
                    (gauge.Moved, gauge.Turned) = (new Vector2(250 - figures.Wide(far, 19) - 16, 45), next.bearing);
                    gauge.To(0, -10).To(7.2f, 7).To(0, 3.2f).To(-7.2f, 7).Fill(WebUi.Hex(0x5fe3ff), keep: true).Stroke(CityInk.Dark, 2);
                    (gauge.Moved, gauge.Turned) = (Vector2.zero, 0);
                }
            }
            gauge.End();
            figures.End();
        }

        /// <summary>What can be done here, with a button for it.</summary>
        void DrawOffer()
        {
            var (text, word, act) = Offer();
            Show(offer, text != null && city.Window == null);
            if (text == null) return;
            offerText.text = text;
            float room = word == null ? 40 : 240, wide = Mathf.Min(offerText.preferredWidth, 700);
            offer.sizeDelta = new Vector2(wide + room, 72);
            offerText.rectTransform.sizeDelta = new Vector2(wide + 4, 72);
            Show((RectTransform)offerWord.transform.parent, word != null);
            (offerWord.text, offered) = (word ?? "", act);
        }

        (string text, string word, System.Action act) Offer()
        {
            if (OfferMore() is { text: not null } more) return more;
            if (city.Fuel is not { Active: true } fuel) return default;
            switch (fuel.Now)
            {
                case CityFuel.Offer.Refuel: return (fuel.Station.name, "加油", fuel.Press);
                case CityFuel.Offer.Rescue: return ($"油箱空了，车已熄火（{(fuel.Tank.rescueFee > 0 ? $"{fuel.Tank.rescueFee} 金币" : "免费")}）", "道路救援", fuel.Press);
                case CityFuel.Offer.SlowDown: return ($"{fuel.Station.name} · 停车后加油", null, null);
                case CityFuel.Offer.Full: return (fuel.OfferText, null, null);
            }
            return fuel.Warning switch { "critical" => ("油量严重不足，请尽快到加油站加油！", null, null), "low" => ("油量不足，请留意附近的加油站", null, null), _ => default };
        }

        void CloseHud()
        {
            Object.Destroy(picture);
            if (window) Object.Destroy(window.gameObject);
            hud.MapBox.gameObject.SetActive(true);
            hud.Dash.gameObject.SetActive(true);
            if (!hud.Touch) return;
            hud.Touch.Listening = true;
            hud.Touch.gameObject.SetActive(true);
        }
    }
}
