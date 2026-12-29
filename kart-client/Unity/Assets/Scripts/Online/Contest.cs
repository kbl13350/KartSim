using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.Networking;

namespace KartClient
{
#pragma warning disable 0649 // filled from JSON
    class ContestPosition
    {
        public int points, rank, total, grade;
        /// <summary>How many of a hundred are not behind it.</summary>
        public string Percent => rank > 0 ? (100.0 * rank / total).ToString("0.00", System.Globalization.CultureInfo.InvariantCulture) : "-";
        public string Place(string between = " / ") => rank > 0 ? $"第{rank}名{between}前{Percent}%" : $"第-名{between}前-%";
    }
    sealed class ContestRider : ContestPosition { public string name, club; public bool me, reported; }
    [Serializable] public class ContestScore { public int points, grade, record, booster, crash, boosters, crashes; }
    sealed class ContestBest { public string track; public int time, kart, points, record, booster, crash, boosters, crashes; }
    class ContestRecord
    {
        public ContestPosition[] positions;
        public Dictionary<int, ContestBest[]> best;
        public ContestBest[] Week(int week) => best != null && best.TryGetValue(week, out var found) && found != null ? found : Array.Empty<ContestBest>();
        public ContestBest Of(int week, string track) => Array.Find(Week(week), one => one.track == track);
    }
    sealed class ContestPrize : ContestPosition { public long at; public int week, season; public int[] stocks; }
    sealed class ContestBoard : ContestRecord
    {
        public long now;
        public int season, week, period, tickets;
        public bool open;
        public Dictionary<string, int> used;
        public ContestRider[] ranks;
        public ContestPrize[] awards;
    }
    sealed class ContestSlot { public string track; public int engine; }
    sealed class ContestWeek { public int id, daily; public ContestSlot[] slots; }
    sealed class ContestTicket { public int count; }
    sealed class ContestPrizes { public int grade; public int[] stocks; }
    sealed class ContestSeason
    {
        public long from, until;
        public int id, chapter, number, fee, bonus;
        public ContestWeek[] weeks;
        public ContestTicket ticket;
        public ContestPrizes[][] prizes;
        public string Title => $"第{chapter}章 第{number}赛季";
        public string Dates => $"{Day(from)} ~ {Day(until - 1)}";
        static string Day(long ms) => ContestView.Time(ms).ToString("yyyy.MM.dd", System.Globalization.CultureInfo.InvariantCulture);
    }
    sealed class ContestGrade { public int grade, rank, percent; }
    sealed class ContestItem { public int category, itemId, count, days; public string name; }
    sealed class ContestGift { public string name; public ContestItem[] items; }
    sealed class ContestCatalog { public ContestSeason[] seasons; public int speed; public ContestGrade[] grades; public Dictionary<int, ContestGift> rewards; }
    /// <summary>竞争排位赛 as the server tells it (timeattack/competitive-api.ts of the web client).</summary>
    sealed class ContestView
    {
        public ContestBoard board;
        public ContestCatalog catalog;
        public ContestSeason Season => Array.Find(catalog.seasons, one => one.id == board.season);
        public ContestWeek Week => Season.weeks[board.week - 1];
        public bool Paid(string track) => board.used != null && board.used.TryGetValue(track, out int used) && used >= Week.daily;
        public string Price(string track) => Paid(track) ? $"竞争排位赛门票 ×{Season.ticket.count}" : $"{Season.fee}金币";
        public int Used(string track) => Math.Min(board.used != null && board.used.TryGetValue(track, out int used) ? used : 0, Week.daily);
        public int Points => board.positions[board.week].points is > 0 and int known ? known : board.Week(board.week).Sum(one => one.points);
        public static DateTimeOffset Time(long ms) => DateTimeOffset.FromUnixTimeMilliseconds(ms).ToOffset(TimeSpan.FromHours(8));
        static string Minute(long ms) => Time(ms).ToString("yyyy-MM-dd HH:mm", System.Globalization.CultureInfo.InvariantCulture);
        /// <summary>Why nobody may race now.</summary>
        public string Closed => board.now < Season.from ? $"赛季尚未开启，{Minute(Season.from)} 开始" : board.now >= Season.until ? "本赛季已结束" : "为统计排名，如下时间不可参与竞争排位赛。|每周三22:00 ~ 23:59";
        /// <summary>What is asked before the price is taken.</summary>
        public string Question(string track) => Paid(track) ? $"已消耗完该赛道的每日参与次数。|使用{GameLanguage.Translate(Price(track))}，可继续进行竞争排位赛。|是否确定进行？" : $"参与竞争排位赛需消耗{GameLanguage.Translate(Price(track))}。|是否确定进行？";

        public static readonly string[] Engines = { "", "PRO引擎以下", "SR引擎", "Z7引擎", "HT引擎", "HT+引擎", "JIU引擎", "X引擎", "V1引擎", "迅引擎" };
        public static readonly string[] Classes = { "王者", "大师", "钻石", "黄金", "白银", "青铜" };
        public static string Level(int grade) => grade < 0 ? "未定级" : Classes[Class(grade)] + Step(grade);
        /// <summary>The five steps of each class: 0 is the highest, below 0 there is none yet.</summary>
        public static int Class(int grade) => grade < 0 ? -1 : (grade + 4) / 5;
        public static string Step(int grade) => grade > 0 ? ((grade - 1) % 5 + 1).ToString() : "";
        public static string Clock(int ms) => $"{ms / 60000:00}'{ms / 1000 % 60:00}'{ms / 10 % 100:00}";
    }
#pragma warning restore 0649

    /// <summary>What the result of such a race shows; null while none is driven.</summary>
    sealed class ContestResult
    {
        public static ContestResult Now;
        public ContestScore score;
        public int bestMs;
        public bool record;
        public Action Told;
    }

    public sealed partial class Server
    {
        const string Contests = "/api/timeattack/competitive";
        internal async Awaitable<ContestView> Contest(int season = 0, int week = 0) => Parsed<ContestView>(await Ask($"{Contests}?season={season}&week={week}"));
        internal async Awaitable<ContestRecord> ContestOf(int season, int week, string rider) => Parsed<ContestRecord>(await Ask($"{Contests}?season={season}&week={week}&rider={UnityWebRequest.EscapeURL(rider)}"));
        internal async Awaitable<Ksv> ContestRun(int season, int week, string track) => Ksv.Read(await Recording($"{Contests}?season={season}&week={week}&ghost={UnityWebRequest.EscapeURL(track)}"));

        [Serializable] class ReportBody { public int season, week; public string rider; }
        internal async Awaitable Report(int season, int week, string rider) => await Ask(Contests + "/report", new ReportBody { season = season, week = week, rider = rider });

        [Serializable] class ContestBody { public string requestId, trackId; public int season, week, kart; public bool ticket; }
        /// <summary>Pays for one race; the same requestId is charged once.</summary>
        internal async Awaitable EnterContest(string requestId, int season, int week, string track, int kart, bool ticket)
        {
            var body = new ContestBody { requestId = requestId, season = season, week = week, trackId = track, kart = kart, ticket = ticket };
            string answer;
            try { answer = await Ask(Contests + "/enter", body); }
            catch (ServerException refused) when (refused.Code == "DATA_SERVICE_UNAVAILABLE") { answer = await Ask(Contests + "/enter", body); }
            var paid = Read<SettledRace>(answer);
            if (paid.summary?.account != null) Me = paid.summary;
        }
    }

    public partial class OnlinePages
    {
        private protected const string ContestTitle = "竞争排位赛";

        internal string ContestNotice(ContestPrize prize) => $"{Server.Place}.contest.{server.Me.account.nickname}.{prize.season}.{prize.week}.{prize.at}";
        private protected static string ContestRefusal(ServerException refused) => refused.Code switch
        {
            "SEASON_CLOSED" => "本周比赛已关闭，请查看赛程。",
            "COMPETITIVE_KART" => "请装备符合本周引擎要求的赛车。",
            "PRICE_CHANGED" => "每日参与次数已更新，请重新确认费用。",
            "ITEM_NOT_ENOUGH" => "竞争排位赛门票不足。",
            "INSUFFICIENT_FUNDS" => "金币不足。",
            "SEASON_LIMIT" => "本赛季举报次数已用完。",
            "SEASON_LOCKED" => "该车手已不在前100名。",
            _ => refused.Message,
        };

        /// <summary>Pays for a race and starts it; `ghost` is the week's own best run. `back` opens the page again and hears what there is to tell.</summary>
        private protected async Awaitable StartContest(ContestView view, string track, bool ghost, Action<string> back)
        {
            var (board, kart, request) = (view.board, Worn(Server.KartSlot), Guid.NewGuid().ToString());
            var best = ghost ? await server.ContestRun(board.season, board.week, track) : null;
            await server.EnterContest(request, board.season, board.week, track, kart, view.Paid(track));
            var result = ContestResult.Now = new ContestResult();
            bool ended = false;
            string title = Content.Kart(Outfit.kart)?.title;
            var mode = new SoloMode(view.catalog.speed, false);
            menus.RaceTask(new SoloTask
            {
                track = Content.Track(track), mode = mode, limitMs = 600_000,
                Rivals = async address => best == null ? Array.Empty<SoloGhost>() : await SoloGhost.Of(best, address, most: 1),
                Line = async (outcome, run) =>
                {
                    try
                    {
                        var settled = await HandIn(new RankedRun { requestId = request, mode = "competitive", replay = Convert.ToBase64String(run.Write()) }, track, mode, outcome, title);
                        if (settled?.contest is { grade: > 0 } score) (result.score, result.bestMs, result.record) = (score, settled.modeBestMs, settled.modeNewRecord);
                        result.Told?.Invoke();
                        if (!WebUi.Wanted && result.score is { } got) menus.ShowReward($"{(result.record ? "新纪录　" : "")}赛道分数 {got.points}分　纪录 {got.record}　撞击 {got.crash}　加速 {got.booster}");
                    }
                    finally { ended = true; }
                },
                Back = async outcome =>
                {
                    ContestResult.Now = null;
                    while (outcome.finished && !ended) await Awaitable.NextFrameAsync();
                    back(outcome.timedOut ? "竞争排位赛需在10分钟内完成，超过指定时间比赛自动结束。" : outcome.finished && result.score == null ? "未收到排位成绩，请查看本周纪录。" : null);
                },
            });
        }
    }
}
