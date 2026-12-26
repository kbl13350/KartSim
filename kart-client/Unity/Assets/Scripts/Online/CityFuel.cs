using System;
using System.Globalization;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>The tank of the kart one drives (city-fuel.ts, city-fuel-controller.ts): the node measures it, in between what the kart has driven is taken off.</summary>
    sealed class CityFuel
    {
        public enum Offer { None, Refuel, Full, SlowDown, Rescue }
        const double Stopped = 6, FullSlack = 100;

        readonly City city;
        double burnt;
        CityPose? last;
        bool locked, busy;

        public CityTank Tank { get; private set; }
        /// <summary>False while one walks or rides along: no gauge, no stall, nothing to press.</summary>
        public bool Active { get; private set; } = true;
        public Offer Now { get; private set; }
        public string OfferText { get; private set; }
        public CityData.Place Station { get; private set; }
        public (string name, double distance, float bearing)? Nearest { get; private set; }
        /// <summary>What the open window would add.</summary>
        public double Add { get; private set; }
        public bool Busy => busy;

        public CityFuel(City city, CityTank tank) { (this.city, Tank) = (city, tank); }

        public double Level => Math.Max(0, Tank.fuel - burnt);
        public double Ratio => Math.Min(1, Level / Tank.capacity);
        public double Range => Tank.usePerKm > 0 ? Level / Tank.usePerKm * 1000 : 0;
        /// <summary>empty, critical (below a tenth), low (below a fifth) or none.</summary>
        public string Warning => Tank.empty ? "empty" : Ratio < 0.1 ? "critical" : Ratio < 0.2 ? "low" : null;

        // ---- words and sums

        public static string Liters(double ml) => (Math.Max(0, Math.Floor(ml / 100 + 0.5)) / 10).ToString("0.0", CultureInfo.InvariantCulture);
        public static string Far(double metres) => metres < 1000 ? $"{Math.Max(0, Math.Floor(metres + 0.5))} m" : (metres / 1000).ToString("0.0", CultureInfo.InvariantCulture) + " km";
        public static string Class(string size) => size switch { "small" => "小型", "large" => "大型", "huge" => "巨型", _ => "中型" };
        public double Cost(double ml) => ml > 0 && Tank.price > 0 ? Math.Ceiling(ml * Tank.price / 1000) : 0;
        double Affordable => Tank.price > 0 ? Math.Floor(Tank.lucci * 1000 / Tank.price) : double.PositiveInfinity;
        public double Most => Math.Min(Math.Max(0, Tank.capacity - Tank.fuel), Affordable);
        public bool Full => Tank.capacity - Tank.fuel < FullSlack;
        public bool CanBuy => !busy && Add > 0 && !Full && Cost(Add) <= Tank.lucci;

        // ---- stations

        /// <summary>A little less around its ground than the node allows.</summary>
        static bool At(CityData.Place station, double x, double z)
        {
            if (station.zone == null) return false;
            if (CityData.Inside(x, z, station.zone)) return true;
            for (int i = 0; i < station.zone.Length; i++)
            {
                double[] a = station.zone[(i + station.zone.Length - 1) % station.zone.Length], b = station.zone[i];
                double dx = b[0] - a[0], dz = b[1] - a[1], length = dx * dx + dz * dz, t = length > 0 ? Math.Clamp(((x - a[0]) * dx + (z - a[1]) * dz) / length, 0, 1) : 0;
                if (CityData.Apart(a[0] + t * dx, a[1] + t * dz, x, z) <= 1) return true;
            }
            return false;
        }

        public static CityData.Place StationAt(double x, double z) => CityData.Places.FirstOrDefault(one => one.kind == "fuel" && At(one, x, z));
        public static CityData.Place Next(double x, double z) => CityData.Places.Where(one => one.kind == "fuel").OrderBy(one => CityData.Apart(one.x, one.z, x, z)).First();

        // ---- news

        public void Apply(CityTank tank, string reason = "")
        {
            if (tank == null) return;
            bool was = Tank.empty;
            (Tank, burnt) = (tank, 0);
            if (tank.empty && !was && reason == "empty") city.Notice("油箱空了，车已熄火！按 F 呼叫道路救援。");
        }

        /// <summary>A jump is not driven.</summary>
        public void Jump() => last = null;

        /// <summary>The tank of the kart one drives now, or none: one walks or rides along.</summary>
        public void Take(CityTank tank)
        {
            Active = tank != null;
            if (Active) { (Tank, burnt, last) = (tank, 0, null); return; }
            (locked, Now) = (false, Offer.None);
        }

        public void Greet()
        {
            var at = city.KartPose;
            if (Tank.empty) city.Notice(StationAt(at.x, at.z) is { } station ? $"油箱是空的，车停在{station.name}，按 F 加油。" : "油箱是空的，按 F 呼叫道路救援。");
            else if (Ratio < 0.2) city.Notice($"油量只剩 {Liters(Tank.fuel)} L，记得去加油站加油。");
        }

        bool Asks => city.Has("refuel") || city.Has("rescue");

        /// <summary>The engine is off, or a window holds the kart at the pumps. null: as it was.</summary>
        public bool? Lock()
        {
            if (!Active) return null;
            bool now = Tank.empty || Asks, was = locked;
            locked = now;
            return now || was ? now : null;
        }

        public void Frame(in CityPose at, double speedKmh)
        {
            if (!Active) return;
            if (last is { } from && !Tank.empty)
            {
                double metres = Math.Sqrt((at.x - from.x) * (at.x - from.x) + (at.y - from.y) * (at.y - from.y) + (at.z - from.z) * (at.z - from.z));
                if (metres <= 30) burnt += metres * Tank.usePerKm / 1000;
            }
            last = at;
            var next = Next(at.x, at.z);
            double apart = CityData.Apart(next.x, next.z, at.x, at.z);
            Nearest = apart > 15 ? (next.name, apart, (float)(Math.Atan2(next.x - at.x, -(next.z - at.z)) * 180 / Math.PI - at.heading)) : null;
            Station = StationAt(at.x, at.z);
            (Now, OfferText) = Asks ? (Offer.None, null)
                : Station != null ? Tank.capacity - Level < FullSlack ? (Offer.Full, $"{Station.name} · 油箱已满")
                    : speedKmh > Stopped ? (Offer.SlowDown, $"{Station.name} · 停车后按 F 加油") : (Offer.Refuel, $"{Station.name} · 按 F 加油")
                : Tank.empty ? (Offer.Rescue, $"油箱空了，车已熄火 · 按 F 呼叫道路救援（{(Tank.rescueFee > 0 ? $"{Tank.rescueFee} 金币" : "免费")}）") : (Offer.None, null);
        }

        /// <summary>F, or the button on the phone.</summary>
        public void Press()
        {
            if (!Active) return;
            switch (Now)
            {
                case Offer.Refuel: Add = Most; city.Open("refuel"); break;
                case Offer.Rescue: city.Open("rescue"); break;
                case Offer.SlowDown: city.Notice("请先停车再加油。"); break;
                case Offer.Full: city.Notice("油箱已经加满了。"); break;
            }
        }

        // ---- the windows

        public void Step(int liters)
        {
            if (busy) return;
            double step = Math.Abs(liters) * 1000;
            Add = Math.Clamp(liters > 0 ? (Math.Floor(Add / step) + 1) * step : (Math.Ceiling(Add / step) - 1) * step, 0, Most);
        }
        public void Fill() { if (!busy) Add = Most; }

        static string Request(string kind) => $"{kind}-{DateTimeOffset.UtcNow.ToUnixTimeMilliseconds():x}-{Guid.NewGuid():N}"[..40];

        public async void Buy()
        {
            if (!CanBuy) return;
            busy = true;
            try
            {
                var reply = await city.Link.Ask("city-refuel", new JObject { ["requestId"] = Request("fuel"), ["addMl"] = (long)Math.Floor(Add) });
                Apply(CityRead.Tank(reply["fuel"]));
                if ((bool?)reply["stale"] == true) { city.Notice("油量已同步，请再确认一次加油量。"); Add = Math.Min(Add, Most); return; }
                city.Shut("refuel");
                city.Notice($"加油成功：+{Liters((double)reply["addedMl"])} L，花费 {reply["cost"]} 金币，余额 {Tank.lucci} 金币。");
            }
            catch (LobbyException refused) { city.Notice(Trouble(refused.Message)); Add = Math.Min(Add, Most); }
            finally { busy = false; }
        }

        /// <summary>
        /// The rescue is asked for: the node may have moved the kart already. A frame from the old place would use up the one that it takes
        /// unchecked after a move; all from the station would then count as cheating, and twenty of them end the visit.
        /// </summary>
        public bool Towed { get; private set; }

        public async void Call()
        {
            if (busy) return;
            busy = Towed = true;
            try
            {
                var reply = await city.Link.Ask("city-rescue", new JObject { ["requestId"] = Request("tow") });
                Apply(CityRead.Tank(reply["fuel"]));
                city.Shut("rescue");
                if ((bool?)reply["stale"] == true || CityRead.Pose(reply["pose"]) is not { } pose) { city.Notice(Tank.empty ? "救援没有完成，请再试一次。" : "油箱还有油，不需要救援。"); return; }
                city.Teleport(pose, false);
                Jump();
                double cost = (double?)reply["cost"] ?? 0;
                string paid = (bool?)reply["free"] == true ? "金币不足，本次免费救援" : cost > 0 ? $"花费 {cost} 金币" : "本次免费";
                city.Notice($"救援车已把你拖到{(string)reply["stationName"] ?? "加油站"}（{paid}），按 F 加油。");
            }
            catch (LobbyException refused) { city.Notice(Trouble(refused.Message)); }
            finally { busy = Towed = false; }
        }

        static string Trouble(string code) => code switch
        {
            "NOT_AT_STATION" => "请把车开进加油站再加油。",
            "KART_MOVING" => "请先停车再加油。",
            "TANK_FULL" => "油箱已经加满了。",
            "INSUFFICIENT_FUNDS" => "金币不足。",
            "CITY_FUEL_OFF" => "加油功能暂未开放。",
            "TANK_NOT_EMPTY" => "油箱还有油，不需要救援。",
            "NO_STATION" => "附近没有加油站。",
            "FUEL_BUSY" => "正在处理上一笔加油，请稍候。",
            "FUEL_EMPTY" => "油箱空了，车已熄火，请呼叫道路救援。",
            "RATE_LIMITED" => "操作太频繁，请稍后再试。",
            "DATA_SERVICE_UNAVAILABLE" => "数据服务暂时不可用，请稍后再试。",
            _ => $"操作失败：{code}",
        };
    }
}
