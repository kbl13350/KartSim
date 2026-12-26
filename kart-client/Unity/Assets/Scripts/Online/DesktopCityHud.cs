using UnityEngine;

namespace KartClient
{
    /// <summary>What lies over the picture of 卡丁城 on the computer: the way on the small map, the marks of the others, the fuel (city-fuel-hud.ts, city-route-minimap.ts).</summary>
    sealed partial class DesktopCity
    {
        const int Cyan = 0x5fe3ff, Pale = 0xff8080;
        const float K = 1.5f;  // the gauge is made for a picture 600 high

        CityWay way;
        CityInk lines;
        Easel art, words;
        Texture2D tank, minimap;
        Texture2D[] bars;
        double now;

        partial void Build()
        {
            way = CityWay.On(hud.Road, city.Navigator);
            tank = CityData.Picture(CityData.Parts.tank);
            bars = new[] { CityData.Picture(CityData.Parts.low), CityData.Picture(CityData.Parts.half), CityData.Picture(CityData.Parts.full) };
            art = Easel.On(upper.transform, "Art", DrawArt);
            lines = CityInk.On(upper.transform, "Lines");
            words = Easel.On(upper.transform, "Words", b => { lines.Begin(); if (!Covered) DrawWords(b); lines.End(); });
        }

        partial void Draw(double now, float seconds)
        {
            this.now = now;
            hud.Wheel = city.Seated;
            hud.Others.Begin();
            foreach (var peer in city.Fleet.All)
            {
                if (!peer.placed) continue;
                Vector3 at = peer.shown, ahead = peer.turnShown * Vector3.forward;
                hud.Others.Add(new Vector2(-at.x, -at.z), new Vector2(-ahead.x, -ahead.z), CityKart.Color(city.Instance, peer.Seat));
            }
            hud.Others.End();
            way.Again();
            art.Again();
            words.Again();
            ShowWindow();
        }

        // ---- the fuel

        bool Fuelled => !Covered && city.Fuel is { Active: true };
        bool Blink => (long)(now / 400) % 2 == 0;
        const float GaugeX = 1600 - (232 + 16) * K, GaugeY = 900 - (45 + 16) * K;

        void DrawArt(Easel b)
        {
            if (!Fuelled) return;
            var fuel = city.Fuel;
            float ratio = (float)fuel.Ratio;
            b.Draw(tank, GaugeX, GaugeY, 232 * K, 45 * K);
            if (ratio > 0 && !(fuel.Warning == "critical" && !Blink))
                b.Draw(bars[ratio < 0.2f ? 0 : ratio < 0.6f ? 1 : 2], GaugeX + 76 * K, GaugeY + 18 * K, 151 * K * ratio, 9 * K, new Rect(0, 0, 151 * ratio, 9));
        }

        void DrawWords(Easel b)
        {
            if (city.Navigator.Goal != null) DrawGoal(b);
            if (Fuelled) DrawFuel(b);
        }

        /// <summary>White words with the dark edge of the race's figures.</summary>
        static void Label(Easel b, string text, float x, float y, float size, int color = 0xffffff, int align = -1)
        {
            int px = Mathf.RoundToInt(size);
            float rim = Mathf.Max(2, size / 5) / 2;
            if (align < 0) b.From(text, x, y, px, color, 0x040e24, rim); else if (align == 0) b.Mid(text, x, y, px, color, 0x040e24, rim); else b.Upto(text, x, y, px, color, 0x040e24, rim);
        }

        void Board(float x, float y, float width, float height, int edge = 0x96d6ff) =>
            lines.Box(x, y, width, height, 8 * K).Fill(WebUi.Hex(0x163470, 0.86f), WebUi.Hex(0x0a1c42, 0.86f), true).Stroke(WebUi.Hex(edge, edge == 0x96d6ff ? 0.85f : 1), 2 * K);

        void DrawFuel(Easel b)
        {
            var fuel = city.Fuel;
            string warning = fuel.Warning;
            const float right = GaugeX + 232 * K, pump = 35 * K * 0.86f;
            int level = DesktopCity.GaugeColor(fuel.Ratio), plain = warning == null ? 0xffffff : level;
            lines.Pump(GaugeX + 5 * K + (69 * K - pump * 0.86f) / 2, GaugeY + 5 * K + (35 * K - pump) / 2, pump, WebUi.Hex(warning is "empty" or "critical" ? Blink ? 0xff5c5c : 0xffd23f : warning == "low" ? 0xffd23f : 0xffffff));
            Label(b, $"{CityFuel.Liters(fuel.Level)} / {CityFuel.Liters(fuel.Tank.capacity)} L", GaugeX + 76 * K, GaugeY + 8 * K, 12 * K, plain);
            Label(b, CityFuel.Class(fuel.Tank.size) + "油箱", GaugeX + 227 * K, GaugeY + 8 * K, 11 * K, Cyan, 1);
            Label(b, fuel.Tank.empty ? "油箱空了 · 已熄火" : $"可行驶 {CityFuel.Far(fuel.Range)}", right, GaugeY - 10 * K, 12 * K, fuel.Tank.empty ? Pale : plain, 1);
            if (fuel.Nearest is { } next)
            {
                string text = $"{next.name} {CityFuel.Far(next.distance)}";
                Label(b, text, right, GaugeY - 28 * K, 12 * K, 0xffffff, 1);
                Arrow(right - b.Wide(text, Mathf.RoundToInt(12 * K)) - 12 * K, GaugeY - 28 * K, 7 * K, next.bearing);
            }
            Banner(b, fuel, warning);
            if (fuel.Tank.empty && Blink) Label(b, "油箱空了！", 800, 900 * 0.32f, 34 * K, 0xff5c5c, 0);
        }

        void Arrow(float x, float y, float size, float turned)
        {
            (lines.Moved, lines.Turned) = (new Vector2(x, y), turned);
            lines.To(0, -size).To(size * 0.72f, size * 0.7f).To(0, size * 0.32f).To(-size * 0.72f, size * 0.7f).Fill(WebUi.Hex(Cyan), keep: true).Stroke(CityInk.Dark, Mathf.Max(1.5f, size / 5));
            (lines.Moved, lines.Turned) = (Vector2.zero, 0);
        }

        void Banner(Easel b, CityFuel fuel, string warning)
        {
            var (text, color, key) = fuel.Now switch
            {
                CityFuel.Offer.Refuel => (fuel.OfferText, Cyan, true),
                CityFuel.Offer.Rescue => (fuel.OfferText, Pale, true),
                CityFuel.Offer.SlowDown or CityFuel.Offer.Full => (fuel.OfferText, 0xffffff, false),
                _ => warning switch { "critical" => ("油量严重不足，请尽快到加油站加油！", Pale, false), "low" => ("油量不足，请留意附近的加油站", 0xffd23f, false), _ => (null, 0, false) },
            };
            if (text != null) KeyBanner(b, key ? "F" : null, text, color, 180);
        }

        /// <summary>A dark blue board in the middle, with the key that answers it if there is one.</summary>
        void KeyBanner(Easel b, string key, string text, int color, float y)
        {
            float space = key == null ? 0 : 30 * K, width = b.Wide(text, 22) * 22.5f / 22 + space + 36 * K, x = 800 - width / 2;
            Board(x, y, width, 36 * K, color == Cyan ? 0x96d6ff : color);
            x += 18 * K;
            if (key != null)
            {
                lines.Box(x, y + 7 * K, 22 * K, 22 * K, 4 * K).Fill(WebUi.Hex(0x15213a), keep: true).Stroke(new Color(1, 1, 1, 0.85f), 1.5f * K);
                Label(b, key, x + 11 * K, y + 18.5f * K, 13 * K, 0xffffff, 0);
                x += space;
            }
            Label(b, text, x, y + 18 * K + 1, 15 * K, color);
        }

        // ---- the goal

        /// <summary>The plate over the small map with the goal and how far it is.</summary>
        void DrawGoal(Easel b)
        {
            string text = city.Navigator.Text;
            float width = Mathf.Min(310, b.Wide(text, 15) + 44), x = 1583 - width, y = 340 - 34;
            lines.Box(x, y, width, 28, 8).Fill(WebUi.Hex(0x061228, 0.78f), keep: true).Stroke(WebUi.Hex(0x5cf26a, 0.85f), 1.5f);
            lines.Pin(x + 16, y + 14, 7);
            b.From(b.Short(text, 15, width - 40), x + 30, y + 15, 15, 0xffffff);
        }

        void CloseHud()
        {
            if (way) Object.Destroy(way.gameObject);
            foreach (var one in new[] { tank, bars[0], bars[1], bars[2] }) Object.Destroy(one);
            hud.Others.Begin();
            hud.Others.End();
            hud.Wheel = true;
        }
    }
}
