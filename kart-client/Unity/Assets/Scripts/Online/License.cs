using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in from the server's JSON (server-go/RIDER_SCHOOL.md)
    /// <summary>How a lesson sets its race up.</summary>
    sealed class LicenseSetup
    {
        public int slotCount = 2;
        public string[] slots = Array.Empty<string>();
        public string cubeItem, targetName, startTutoScene;
        public bool targetArrow, goalArrow, nonLimitItem, oneTime, wrongWayOff, hideMiniMap, showTimeUI = true;
    }
    sealed class LicenseRival { public int kartId, characterId; public string ksv; }
    sealed class LicenseStep
    {
        public int step, mission, laps, speed, timeMs, stockId, rivalMs;
        /// <summary>drill, time, rival, item or finish.</summary>
        public string rule, name, icon, track;
        public LicenseRival rival;
        public LicenseSetup setup = new();
    }
    sealed class LicenseDefinition { public int level; public string name; public LicenseStep[] steps; }
    sealed class LicenseQualify { public string track; public int speed, timeMs; }
    sealed class LicensePro { public int emblemId; public LicenseQualify[] qualify; }
    sealed class LicenseTable { public LicenseDefinition[] licenses; public LicensePro pro; public int proDays; public Dictionary<int, string> rewards = new(); }
    sealed class LicenseClear { public int step, bestMs; public long clearedAt; }
    sealed class LicenseRecord { public string track; public int bestMs; }
    sealed class LicenseState
    {
        public int level, baseLevel, tryLevel, proCount;
        public long proUntil, periodEnd;
        public string proPeriod, period;
        public bool qualified;
        public int[] proSteps = Array.Empty<int>();
        public LicenseClear[] cleared = Array.Empty<LicenseClear>();
        public LicenseRecord[] records = Array.Empty<LicenseRecord>();
    }
    sealed class LicenseReward { public string name; }
    sealed class LicenseRun { public bool first, newBest; public int bestMs; public LicenseReward reward; }
    sealed class LicenseTaken { public int level; public long proUntil; }
    /// <summary>What every request of 驾照考试 comes back with, as far as it applies.</summary>
    sealed class LicenseAnswer { public LicenseTable table; public LicenseState state; public LicenseRun run; public LicenseTaken license; }
#pragma warning restore 0649

    public sealed partial class Server
    {
        /// <summary>One of the requests of the season, the school or the story. What it tells of the account is kept.</summary>
        internal async Awaitable<T> Request<T>(string path, JObject body = null) where T : class
        {
            string text = await Ask(path, body?.ToString(Formatting.None));
            var answer = Parsed<T>(text);
            if (body != null && JObject.Parse(text)["account"] is JObject told && Read<Account>(told.ToString(Formatting.None), false) is { account: not null } account) Me = account;
            return answer;
        }
    }

    /// <summary>A lesson as its page lists it.</summary>
    sealed class LicenseView { public LicenseStep step; public int index, bestMs; public bool cleared, open; }

    /// <summary>
    /// 驾照考试 as both the page of the computer and that of the phone need it: what may be tried, its races, and what the server says
    /// to their results (license/license-model.ts and timeattack/ready-license.ts of the web client).
    /// </summary>
    sealed class License
    {
        public const int Pro = 6;
        public const string Title = "驾照考试";
        static readonly string[] names = { "新手", "初级", "L3", "L2", "L1", "PRO" }, gloves = { "", "", "绿色手套", "蓝色手套", "红色手套", "黑色手套" };
        public static string Name(int level) => names[level - 1];

        readonly Server server;
        readonly Func<Outfit> dressed;
        public LicenseTable Table { get; private set; }
        public LicenseState State { get; private set; }
        /// <summary>The page that is shown when one comes back from a race.</summary>
        public int Level;
        /// <summary>The page that a wish of 回归任务 leads to, once the licences are read.</summary>
        public int? Wanted;
        bool busy;

        /// <summary>`dressed`: what the player wears now.</summary>
        public License(Server server, Func<Outfit> dressed) => (this.server, this.dressed) = (server, dressed);

        public async Awaitable Load()
        {
            await SchoolBook.Open(server.Address);
            await MyRoomBook.Open();
            var told = await server.Request<LicenseAnswer>("/api/license");
            (Table, State) = (told.table, told.state);
            if (Level == 0) Level = Current;
            if (Wanted is { } level) (Level, Wanted) = (level, null);
        }

        // ---- what may be tried

        /// <summary>Why a page cannot be played yet; null when it can.</summary>
        public string Lock(int level)
        {
            if (level == Pro) return State.baseLevel < Pro - 1 ? "获得L1驾照后才能挑战PRO驾照。" : null;
            if (level > State.baseLevel + 1) return $"请先获得{GameLanguage.Translate(Name(level - 1))}驾照。";
            return level > State.tryLevel ? $"等级达到{GameLanguage.Translate(gloves[level])}后才能挑战{GameLanguage.Translate(Name(level))}驾照。" : null;
        }

        public LicenseView[] Steps(int level)
        {
            var steps = Table.licenses.First(one => one.level == level).steps.Where(step => level != Pro || State.proSteps.Contains(step.step)).ToArray();
            bool locked = Lock(level) != null || level == Pro && !State.qualified;
            LicenseClear Clear(int i) => Array.Find(State.cleared, one => one.step == steps[i].step);
            return steps.Select((step, i) => new LicenseView { step = step, index = i, cleared = Clear(i) != null, bestMs = Clear(i)?.bestMs ?? 0, open = !locked && (level == Pro || i == 0 || Clear(i - 1) != null) }).ToArray();
        }

        public bool Complete(int level) => Steps(level).All(step => step.cleared);
        public bool CanTake(int level) => Lock(level) == null && Complete(level) && (level == Pro ? State.qualified && State.proPeriod != State.period : level == State.baseLevel + 1);
        public bool Taken(int level) => level == Pro ? State.level == Pro : State.baseLevel >= level;
        public int Current => State.baseLevel >= Pro - 1 ? Pro : Math.Max(1, Math.Min(State.baseLevel + 1, State.tryLevel));

        // ---- how it is told

        public static string Time(int ms)
        {
            int hundredths = Math.Max(0, (int)Math.Floor(ms / 10.0 + 0.5));
            return $"{hundredths / 6000}:{hundredths / 100 % 60:00}.{hundredths % 100:00}";
        }
        /// <summary>"13秒" and "18.7秒", or "2:11.00" from a minute up.</summary>
        public static string Seconds(int ms) => ms >= 60_000 ? Time(ms) : (ms / 1000.0).ToString("0.##") + "秒";
        public static string Date(long ms) => DateTimeOffset.FromUnixTimeMilliseconds(ms).LocalDateTime.ToString("yyyy-MM-dd HH:mm");

        /// <summary>What a lesson asks for, and the best time once it is cleared.</summary>
        public static string Detail(LicenseView view)
        {
            var step = view.step;
            string rule = step.rule switch
            {
                "rival" => $"战胜对手（{Time(step.rivalMs)}）", "drill" => "按提示完成驾驶练习", "finish" => "完成比赛（无 AI 车手）",
                _ => step.timeMs > 0 ? $"限时 {GameLanguage.Translate(Seconds(step.timeMs))}" : "完成比赛",
            };
            return view.cleared ? $"{GameLanguage.Translate(rule)}  最佳 {Time(view.bestMs)}" : rule;
        }

        /// <summary>The right side of its card. The boards of PRO are the same every period, so they name the course.</summary>
        public static string Detail(LicenseView view, int level) => level == Pro ? $"{GameLanguage.Translate(TrackTitle(view.step.track))}  {Detail(view)}" : Detail(view);
        public static string TrackTitle(string track) => Content.Track(track)?.title ?? track;
        /// <summary>The PRO lessons name their boards instead of an icon.</summary>
        public static string Icon(LicenseStep step, int level) => level != Pro ? step.icon : step.rule == "rival" ? "missionIcon_L2_3_shadow" : "missionIcon_L3_6_timeattack";
        public static int Limit(LicenseStep step) => step.rule is "time" or "item" ? step.timeMs : 0;

        public static string Subject(LicenseView view, int level) => $"{GameLanguage.Translate(Name(level))}驾照  {view.index + 1}. {GameLanguage.Translate(view.step.name)}{(Limit(view.step) > 0 ? $"（限时 {GameLanguage.Translate(Seconds(Limit(view.step)))}）" : "")}";
        /// <summary>The time of its window, or null.</summary>
        public static string SubjectTime(LicenseStep step) => Limit(step) > 0 ? $"限时 {GameLanguage.Translate(Seconds(Limit(step)))}" : step.rule == "rival" ? $"对手 {Time(step.rivalMs)}" : null;
        /// <summary>The two halves of its briefing; "|" breaks lines.</summary>
        public static string Briefing(LicenseStep step, int half) =>
            SchoolPack.Of(SchoolBook.Name).Text($"{step.step}_{half}") + (half == 2 && step.rule == "finish" ? "|（网页版暂无 AI 车手，到达终点即可通过）" : "");
        public string Reward(LicenseStep step) => Table.rewards.GetValueOrDefault(step.stockId, "");

        public int Record(string track) => Array.Find(State.records, one => one.track == track)?.bestMs ?? 0;
        public bool Reached(LicenseQualify what) => Record(what.track) is > 0 and var best && best <= what.timeMs;
        public static string QualifyTitle(LicenseQualify what) => $"排位计时赛以标准为基准，在{Time(what.timeMs)}内完成{GameLanguage.Translate(TrackTitle(what.track))}赛道";
        public string QualifyRecord(LicenseQualify what) => Record(what.track) is > 0 and var best ? Time(best) + (best <= what.timeMs ? " ✓" : "") : "-";
        public bool CanClaim => !State.qualified && State.baseLevel >= Pro - 1 && Table.pro.qualify.All(Reached);
        /// <summary>What the emblem is for; "|" breaks lines.</summary>
        public string EmblemText => SchoolPack.Of(SchoolBook.Name).Text("licenseProInfo2").Replace("%s", MyRoomBook.Emblems.TryGetValue(Table.pro.emblemId, out var emblem) ? GameLanguage.Translate(emblem.name) : GameLanguage.Translate("PRO挑战资格"));
        /// <summary>How long PRO lasts, or null.</summary>
        public string Until => State.level == Pro ? $"PRO驾照有效期至 {Date(State.proUntil)}" : null;

        // ---- its races

        /// <summary>`told`: back on the page, with what is to be said.</summary>
        public SoloTask Race(LicenseStep step, int level, Action<string> told)
        {
            Level = level;
            var lesson = new LessonRace(step, dressed().With(Server.KartSlot, 0));
            return new SoloTask
            {
                track = Content.Track(step.track) ?? throw new System.IO.InvalidDataException($"赛道 {step.track} 不在本地资源中"), mode = new SoloMode(step.speed > 0 ? step.speed : SoloMode.Standard, false),
                mission = lesson,
                Back = async outcome => told(await Settle(step, lesson, outcome)),
            };
        }

        async Awaitable<string> Settle(LicenseStep step, LessonRace lesson, SoloOutcome outcome)
        {
            if (!outcome.cleared) return Failure(step, lesson, outcome);
            try
            {
                var answer = await server.Request<LicenseAnswer>("/api/license/run", new JObject { ["requestId"] = Guid.NewGuid().ToString(), ["step"] = step.step, ["elapsedMs"] = outcome.ms });
                State = answer.state;
                string text = GameLanguage.Translate($"任务成功！记录 {Time(outcome.ms)}");
                if (answer.run.reward is { } reward) text += "\n" + GameLanguage.Translate($"恭喜获得驾照任务奖励{GameLanguage.Translate(reward.name)}。");
                else if (answer.run.newBest) text += "\n刷新了这一关的最佳记录。";
                if (Table.licenses.FirstOrDefault(one => one.steps.Any(other => other.step == step.step)) is { } license && CanTake(license.level)) text += "\n所有任务都已完成，点击“获得驾照”按钮领取驾照吧！";
                return text;
            }
            catch (ServerException error) { return Told(error); }
        }

        static string Failure(LicenseStep step, LessonRace lesson, SoloOutcome outcome)
        {
            bool late = Limit(step) > 0 && outcome.ms >= Limit(step);
            if (step.rule == "drill") return "任务失败：没有按照提示完成全部驾驶练习（向前、向后、右转、左转）。";
            if (step.rule == "item" && !lesson.Objective && lesson.Failure != null && !late) return lesson.Failure;
            if (!outcome.finished) return late ? "任务失败：没有在规定时间内完成。" : "任务失败：没有完成比赛。";
            return step.rule == "rival" ? "任务失败：没有赢过对手。" : late ? "任务失败：没有在规定时间内完成。" : "任务失败：没有完成比赛。";
        }

        /// <summary>One of the three runs for the PRO emblem, with the own kart.</summary>
        public SoloTask Qualify(LicenseQualify what, Action<string> told)
        {
            Level = Pro;
            return new SoloTask
            {
                track = Content.Track(what.track) ?? throw new System.IO.InvalidDataException($"赛道 {what.track} 不在本地资源中"), mode = new SoloMode(what.speed > 0 ? what.speed : SoloMode.Standard, false),
                mission = new QualifyRace(what.timeMs),
                Back = async outcome => told(await Settle(what, outcome)),
            };
        }

        /// <summary>Why it cannot be driven now, or null.</summary>
        public string QualifyLock => State.baseLevel < Pro - 1 ? "获得L1驾照后才能进行PRO等级挑战资格审核。" : null;

        async Awaitable<string> Settle(LicenseQualify what, SoloOutcome outcome)
        {
            if (!outcome.finished) return "没有完成比赛，记录未更新。";
            try
            {
                var answer = await server.Request<LicenseAnswer>("/api/license/qualify", new JObject { ["requestId"] = Guid.NewGuid().ToString(), ["track"] = what.track, ["elapsedMs"] = outcome.ms });
                State = answer.state;
                string text = $"记录 {Time(outcome.ms)}（要求 {Time(what.timeMs)} 以内）\n" + (outcome.ms <= what.timeMs ? "达成了这项条件！" : "还没有达成这项条件，再试一次吧。");
                return !State.qualified && Table.pro.qualify.All(Reached) ? text + "\n三项条件都已达成，点击“获得徽章”领取PRO等级挑战资格。" : text;
            }
            catch (ServerException error) { return Told(error); }
        }

        // ---- what is earned

        /// <summary>Takes a license: until when the PRO license lasts, or what the server said against it.</summary>
        public async Awaitable<(long until, string refused)> Take(int level)
        {
            if (busy) return (0, "");
            busy = true;
            try
            {
                var answer = await server.Request<LicenseAnswer>("/api/license/take", new JObject { ["level"] = level });
                State = answer.state;
                return (answer.license.proUntil, null);
            }
            catch (ServerException error) { return (0, Told(error)); }
            finally { busy = false; }
        }

        public async Awaitable<string> ClaimEmblem()
        {
            if (busy) return null;
            busy = true;
            try
            {
                State = (await server.Request<LicenseAnswer>("/api/license/emblem", new JObject())).state;
                return "获得了PRO等级挑战资格徽章！\nPRO等级挑战任务已开放。";
            }
            catch (ServerException error) { return Told(error); }
            finally { busy = false; }
        }

        /// <summary>The words of its card for the licence of this level, "|" breaks lines.</summary>
        public static string CardText(int level) => SchoolPack.Of(SchoolBook.Name).Text(level == Pro ? "updateLevelText6" : "updateLevelText").Replace("%s", Name(level));

        public static string Told(ServerException error) => error.Code switch
        {
            "LOGIN_REQUIRED" => "请先登录。",
            "LICENSE_LOCKED" => "还不能挑战这一项。请先完成前面的任务或驾照，并达到所需的等级手套。",
            "MISSION_FAILED" => "没有达成任务条件，任务失败。",
            "TOO_MANY_ATTEMPTS" => "提交过于频繁，请稍后再试。",
            "LICENSE_INCOMPLETE" => "完成所有任务后才能获得驾照。",
            "LICENSE_HELD" => "已经获得了这个驾照。",
            "PRO_NOT_QUALIFIED" => "还没有获得PRO等级挑战资格。",
            "INVALID_STEP" => "任务不存在。",
            "INVALID_LEVEL" => "驾照不存在。",
            "INVALID_TRACK" => "赛道不在资格审核范围内。",
            "INVALID_ELAPSED_MS" => "比赛时间无效。",
            "RATE_LIMITED" => "操作过于频繁，请稍后再试。",
            "DATA_SERVICE_UNAVAILABLE" or "NETWORK_ERROR" => "服务暂时不可用，请稍后再试。",
            _ => $"操作失败（{error.Code}），请稍后再试。",
        };
    }

    /// <summary>A run for the PRO emblem: an ordinary race whose time is judged.</summary>
    sealed class QualifyRace : SoloMission
    {
        readonly int most;
        public QualifyRace(int most) => this.most = most;
        public override string Title => License.Title;
        public override bool Met(int elapsedMs) => elapsedMs <= most;
    }
}
