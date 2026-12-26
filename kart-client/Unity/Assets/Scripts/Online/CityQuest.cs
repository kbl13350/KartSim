using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;

namespace KartClient
{
#pragma warning disable 0649  // filled in from the "quests" of items/city.kpk, the node's own list
    sealed class CityQuestSpot { public string name; public double x, z, radius; public double? y; }
    sealed class CityQuestLine { public string who, text; }
    sealed class CityQuestKind { public string label; public double multiplier; }
    sealed class CityQuestRules { public double arriveRadius, talkRadius, speedGraceMs; public Dictionary<string, CityQuestKind> types, kinds; }

    /// <summary>Somebody who gives quests or waits for what they bring.</summary>
    sealed class CityQuestPerson
    {
        public string name, sprite, background, story;
        public int character, dye;
        public double x, z;
        /// <summary>Without his calling.</summary>
        public string Short => name[(name.LastIndexOf('·') + 1)..].Trim();
    }

    /// <summary>What the node tells of a quest under way.</summary>
    sealed class CityQuestRun
    {
        public CityQuest quest;
        public double deadline;
        public int collisions;
        public bool[] collected;
        public bool? found;
        public double? signal, satisfaction;
        public bool delivering;
        /// <summary>When it was last tried to hand it over.</summary>
        public double triedAt;

        public int Got => collected?.Count(one => one) ?? 0;
        /// <summary>It can be handed over.</summary>
        public bool Ready => quest.type switch { "collect" => collected is { Length: > 0 } && collected.All(one => one), "search" => found == true, _ => true };
    }

    /// <summary>A quest and all that is said about it (city-quest-data.ts, city-quests.ts).</summary>
    sealed class CityQuest
    {
        const int Gold = 0xd67800, Blue = 0x1e6ed2, Red = 0xce2828, Plain = 0x2a3750;

        public string id, type, giver, receiver, item, title, kind, synopsis, thanks;
        public double distanceM;
        public int lucci, exp, maxKmh, maxCollisions;
        public double timeLimitMs;
        public CityQuestSpot[] stops = Array.Empty<CityQuestSpot>();
        public CityQuestSpot area;
        public CityQuestLine[] offer;
#pragma warning restore 0649

        public CityQuestPerson From => CityQuests.People[giver];
        public CityQuestPerson To => CityQuests.People[receiver];

        static string Figure(double value) => value.ToString("0.##", CultureInfo.InvariantCulture);
        /// <summary>One digit after the point, a half to the side on which the number itself lies: 1.35 is a little more than that, 1.65 a little less.</summary>
        internal static string Tenth(double value)
        {
            long bits = BitConverter.DoubleToInt64Bits(value), whole = (long)Math.Floor(value * 10);
            int down = 1075 - (int)(bits >> 52 & 0x7ff);
            bool up = down is > 0 and < 58 ? 20 * (bits & (1L << 52) - 1 | 1L << 52) >= 2 * whole + 1 << down : value * 10 - whole >= 0.5;
            if (up) whole++;
            return $"{whole / 10}.{whole % 10}";
        }
        string Km => $"约 {Tenth(distanceM / 1000)} km";

        public static string Time(double ms)
        {
            int seconds = (int)Math.Max(0, Math.Ceiling(ms / 1000));
            return seconds >= 60 ? $"{seconds / 60} 分 {seconds % 60:00} 秒" : $"{seconds} 秒";
        }

        /// <summary>Its type and, when it has one, its limit.</summary>
        public string Kind => CityQuests.Rules.types[type].label + (kind == "normal" ? "" : " · " + CityQuests.Rules.kinds[kind].label);

        public string Goal
        {
            get
            {
                string back = receiver == giver ? "带回来" : $"交给{To.Short}";
                return type switch
                {
                    "passenger" => $"载{From.Short}去找{To.Short}（{Km}）",
                    "collect" => $"收集 {stops.Length} 处{item}，{back}（{Km}）",
                    "search" => $"在{area?.name ?? "附近"}找到{item}，{back}",
                    _ => $"{item} → {To.Short}（{Km}）",
                };
            }
        }

        string Limit => kind switch
        {
            "speed" => $"全程车速不超过 {maxKmh} km/h（超速超过 {Figure(CityQuests.Rules.speedGraceMs / 1000)} 秒即失败）",
            "collision" => $"碰撞不超过 {maxCollisions} 次",
            "time" => $"{Time(timeLimitMs)} 内完成",
            _ => type == "passenger" ? "开得平稳，乘客满意会给小费" : "没有特别要求",
        };

        /// <summary>The same for the mission's card.</summary>
        public string ShortLimit => kind switch
        {
            "speed" => $"限速 {maxKmh} km/h",
            "collision" => $"碰撞不超过 {maxCollisions} 次",
            "time" => $"限时 {Time(timeLimitMs)}",
            _ => type == "passenger" ? "平稳驾驶有小费" : "没有特别要求",
        };

        double Multiplier => Math.Floor(CityQuests.Rules.types[type].multiplier * CityQuests.Rules.kinds[kind].multiplier * 100 + 0.5) / 100;

        public string Reward => $"金币 {lucci} · 经验 {exp}" + (Multiplier > 1 ? $"（{Kind} ×{Figure(Multiplier)}）" : "") + (type == "passenger" ? "，另有小费" : "");

        /// <summary>What is told when it is taken.</summary>
        public string Accepted
        {
            get
            {
                string limit = kind == "normal" ? "" : Limit + "。", to = To.name;
                return type switch
                {
                    "passenger" => $"接受载客任务「{title}」：{item}上车了，送到{to}那里。{limit}开得平稳，乘客满意会给小费。",
                    "collect" => $"接受收集任务「{title}」：到地图上标“★”的 {stops.Length} 个地方收集{item}，再交给{to}。{limit}",
                    "search" => $"接受寻物任务「{title}」：{item}在{area?.name ?? "附近"}，靠得越近信号越强（M 地图上的圆圈是搜索范围）。{limit}",
                    _ => $"接受送货任务「{title}」：把{item}送到{to}。{limit}",
                };
            }
        }

        public static string Failure(CityQuest quest, string reason)
        {
            string what = quest?.item ?? "货物", speed = quest == null || quest.maxKmh == 0 ? "" : $"{quest.maxKmh}", times = quest == null || quest.maxCollisions == 0 && quest.kind != "collision" ? "" : $"{quest.maxCollisions}";
            if (quest is { type: "passenger" })
                switch (reason)
                {
                    case "SPEED": return $"车速超过了 {quest.maxKmh} km/h，{what}吓得要下车。";
                    case "COLLISION": return $"碰撞超过了 {quest.maxCollisions} 次，{what}受不了了。";
                    case "TIMEOUT": return $"没能在规定时间内赶到，{what}已经来不及了。";
                    case "UNHAPPY": return $"{what}被颠得受不了，半路下车了。";
                    case "EXITED": return $"你下了车，{what}只好自己走了。";
                    case "TELEPORT": return $"离开了路线（传送或拖车），{what}没能跟着过去。";
                }
            return reason switch
            {
                "SPEED" => $"车速超过了 {speed} km/h，{what}受损了。",
                "COLLISION" => $"碰撞超过了 {times} 次，{what}摔坏了。",
                "TIMEOUT" => $"没能在规定时间内完成，{what}来不及了。",
                "TELEPORT" => $"离开了路线（传送或拖车），{what}没能跟着过去。",
                _ => "任务失败了。",
            };
        }

        // ---- the windows after it

        /// <summary>What the node pays for it.</summary>
        public sealed class Pay
        {
            public double elapsedMs, walletLucci;
            public int collisions, exp, lucci;
            public bool capped;
            public double? satisfaction, tip;
            public LevelUp[] levelUps = Array.Empty<LevelUp>();
            public sealed class LevelUp { public int level; public double lucci, koin, coupon; }
        }

        public CityVerdict Success(Pay pay)
        {
            var made = new CityVerdict { good = true, heading = $"「{title}」完成！", note = pay.capped ? "今天的任务报酬已经领满了，这次没有金币和经验。明天 0 点后再来吧。" : null };
            void Row(string label, string value, int color = Plain) => made.rows.Add((label, value, color));
            Row(type == "passenger" ? "送到" : "交给", To.name);
            Row("用时", Time(pay.elapsedMs));
            Row("路程", Km);
            if (type == "collect") Row("收集", $"{stops.Length} / {stops.Length} 处");
            if (kind == "collision") Row("碰撞", $"{pay.collisions} / {maxCollisions} 次");
            if (type == "passenger" && pay.satisfaction is { } mood) Row("乘客满意度", $"{Figure(mood)}%", mood >= 70 ? 0x28963c : mood >= 40 ? 0xd69600 : Red);
            if (Multiplier > 1) Row("报酬倍率", $"{Kind} ×{Figure(Multiplier)}");
            if (pay.tip is { } tip and not 0) Row("小费", $"+{Figure(tip)}（含在金币里）", Gold);
            Row("获得金币", $"+{pay.lucci}", Gold);
            Row("获得经验", $"+{pay.exp}", Blue);
            foreach (var up in pay.levelUps)
            {
                string extra = string.Join("、", new[] { ("金币", up.lucci), ("K币", up.koin), ("点券", up.coupon) }.Where(one => one.Item2 != 0).Select(one => $"{one.Item1} {Figure(one.Item2)}"));
                Row($"升到 {up.level} 级", extra == "" ? "恭喜升级！" : $"奖励 {extra}", Gold);
            }
            Row("现有金币", Figure(pay.walletLucci));
            return made;
        }

        public static CityVerdict Failed(CityQuest quest, string reason, int collisions)
        {
            var made = new CityVerdict { heading = quest == null ? "任务失败" : $"「{quest.title}」失败", note = $"{Failure(quest, reason)}可以回到{quest?.From.Short ?? "委托人"}那里重新接这个任务。" };
            made.rows.Add(("失败原因", reason switch { "SPEED" => "超速", "COLLISION" => "碰撞过多", "TIMEOUT" => "超时", "TELEPORT" => "离开了路线", "UNHAPPY" => "乘客不满意", "EXITED" => "中途下车", _ => "任务失败" }, Red));
            if (quest?.kind == "speed") made.rows.Add(("限速", $"{quest.maxKmh} km/h", Plain));
            if (quest?.kind == "collision") made.rows.Add(("碰撞", $"{collisions} / {quest.maxCollisions} 次", Plain));
            if (quest?.kind == "time") made.rows.Add(("时限", Time(quest.timeLimitMs), Plain));
            made.rows.Add(("报酬", "无", Plain));
            return made;
        }

        // ---- the line on the way

        /// <summary>What has been done, beyond where it goes.</summary>
        string Progress(CityQuestRun run) => type switch
        {
            "passenger" => $"乘客满意度 {Figure(run.satisfaction ?? 100)}%",
            "collect" => $"{item} {run.Got}/{stops.Length}",
            "search" => run.found == true ? $"已找到{item}" : $"信号 {Bars(run.signal ?? 1)}",
            _ => "",
        };

        static string Bars(double signal) { int bars = (int)Math.Clamp(Math.Floor(signal + 0.5), 0, 5); return new string('▮', bars) + new string('▯', 5 - bars); }

        string Head(CityQuestRun run) => type switch
        {
            "passenger" => $"载客：{item} → {To.name}",
            "collect" => run.Ready ? $"收集：{item} → {To.name}" : $"收集：{item}",
            "search" => run.found == true ? $"寻物：{item} → {To.name}" : $"寻物：{item} · {area?.name}",
            _ => $"送货：{item} → {To.name}",
        };

        /// <summary>The nearest stop still to reach, the ground of a search until something is found there, else who waits.</summary>
        (double x, double z)? Ahead(CityQuestRun run, double x, double z)
        {
            if (type == "collect" && !run.Ready)
                return stops.Where((_, i) => run.collected == null || i >= run.collected.Length || !run.collected[i]).OrderBy(stop => CityData.Apart(stop.x, stop.z, x, z)).Select(stop => ((double, double)?)(stop.x, stop.z)).FirstOrDefault();
            // On that ground the signal leads.
            if (type == "search" && run.found != true && area != null) return CityData.Apart(area.x, area.z, x, z) > area.radius ? (area.x, area.z) : null;
            return (To.x, To.z);
        }

        static readonly string[] directions = { "北", "东北", "东", "东南", "南", "西南", "西", "西北" };
        static string Direction(double x, double z, double toX, double toZ) =>
            directions[(int)Math.Floor(((Math.Atan2(toX - x, -(toZ - z)) * 180 / Math.PI % 360 + 360) % 360) / 45 + 0.5) % 8];

        /// <summary>`left`: of the time, in milliseconds.</summary>
        public string Line(CityQuestRun run, (double x, double z)? here, double speed, double left)
        {
            var parts = new List<string> { Head(run) };
            if (here is { } at && Ahead(run, at.x, at.z) is { } goal) parts.Add($"{Direction(at.x, at.z, goal.x, goal.z)} {Math.Floor(CityData.Apart(goal.x, goal.z, at.x, at.z) + 0.5)} m");
            if (Progress(run) is { Length: > 0 } status) parts.Add(status);
            if (kind == "speed") { double kmh = Math.Floor(speed + 0.5); parts.Add(kmh > maxKmh ? $"⚠ 超速！{kmh}/{maxKmh} km/h" : $"车速 {kmh}/{maxKmh} km/h"); }
            if (kind == "collision") parts.Add($"碰撞 {run.collisions}/{maxCollisions}");
            if (kind == "time") parts.Add($"剩余 {Time(left)}");
            return string.Join(" · ", parts);
        }

        /// <summary>Where it leads: who waits, once it can be handed over, and the stops still to reach.</summary>
        public IEnumerable<CityMark> Marks(CityQuestRun run)
        {
            for (int i = 0; type == "collect" && i < stops.Length; i++)
                if (run.collected == null || i >= run.collected.Length || !run.collected[i]) yield return new CityMark { sign = '★', x = stops[i].x, y = stops[i].y, z = stops[i].z, label = stops[i].name };
            if (run.Ready) yield return new CityMark { sign = '?', x = To.x, z = To.z, label = $"{(type switch { "passenger" => "目的地", "delivery" => "送货目标", _ => "交付" })} · {To.name}", person = receiver };
        }
    }

    /// <summary>What the window after a quest says.</summary>
    sealed class CityVerdict
    {
        public bool good;
        public string heading, note;
        public readonly List<(string label, string value, int color)> rows = new();
    }
}
