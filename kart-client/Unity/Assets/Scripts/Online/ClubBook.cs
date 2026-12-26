using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in by the server
    public sealed class ClubInfo
    {
        public int id, mark, frame, level = 1, members, maxMembers, cs, csWeek;
        public string name = "", intro = "", master = "";
        public int[] facilities = { 1, 1, 1, 1 };
        public long budget, breakAt, createdAt;
        public bool autoJoin;
    }
    public sealed class ClubMember { public string accountId, nickname, glove = ""; public int grade, csWeek, csTotal, level; public long joinedAt; public bool online; }
    public sealed class ClubUpgrade { public int level, cs, members; public long lucci; }
    public sealed class ClubWelfare { public int slot, level; public string name, currency; public int amount; }
    public sealed class ClubMark { public int id, level, rank, order; public bool basic; }
    public sealed class ClubRules
    {
        public int createLevel, nameMin = 2, nameMax = 10, introMax = 150;
        public long createLucci = 100_000, nameChangeLucci, markChangeLucci;
        public int[] memberCaps = Array.Empty<int>();
        public long[] budgetCaps = Array.Empty<long>(), donations = Array.Empty<long>();
        public ClubUpgrade[] upgrades = Array.Empty<ClubUpgrade>();
        public ClubWelfare[] welfares = Array.Empty<ClubWelfare>();
        public ClubMark[] marks = Array.Empty<ClubMark>(), frames = Array.Empty<ClubMark>();
    }
    public sealed class ClubApplied { public int id; public string name; }
    public sealed class ClubMe { public int clubId, grade; public ClubApplied applied; public long cooldownUntil; }
    public sealed class ClubDonation { public string nickname; public long amount, createdAt; }
    public sealed class ClubHouse { public ClubInfo club; public int grade; public ClubDonation[] donations = Array.Empty<ClubDonation>(); public string topDonor = ""; public long myDonations; public bool donatedToday; public int[] welfareToday = Array.Empty<int>(); }
    public sealed class ClubPage { public ClubInfo[] clubs = Array.Empty<ClubInfo>(); public int total, page, perPage = 15; public int Pages => Math.Max(1, (total + Math.Max(1, perPage) - 1) / Math.Max(1, perPage)); }
#pragma warning restore 0649

    public sealed partial class Server
    {
        /// <summary>Asks something about clubs; what it changes of the own account is taken over.</summary>
        internal async Awaitable<JObject> Club(string what, JObject body = null, string method = null)
        {
            var answer = JObject.Parse(await Ask("/api/club" + what, body?.ToString(Newtonsoft.Json.Formatting.None), method));
            if (Me != null && answer["account"]?["wallet"] is JObject wallet) Me.wallet = wallet.ToObject<Wallet>();
            return answer;
        }
    }

    /// <summary>俱乐部 as both interfaces need it: the own club, the list of all, and the club's base (club-api.ts, club-screen.ts).</summary>
    sealed class Clubs
    {
        public const int Master = 1, Manager = 2, First = 3, Member = 4, WeeklyTarget = 1000;
        public static readonly string[] Facilities = { "俱乐部总部", "赛事中心", "车手中心", "俱乐部银行" }, About = { "管理俱乐部名称，等级，徽章设施", "管理俱乐部福利道具的设施", "管理俱乐部会员的设施", "管理俱乐部预算的设施" };

        readonly Server server;
        public ClubMe Me { get; private set; } = new();
        public ClubInfo Own { get; private set; }
        public ClubMember[] Members { get; private set; } = Array.Empty<ClubMember>();
        public ClubRules Rules { get; private set; } = new();
        public ClubPage Found { get; private set; } = new();
        public ClubHouse House { get; private set; }

        public Clubs(Server server) => this.server = server;
        public bool Manages => Me.grade is Master or Manager;
        public ClubMember Self => Members.FirstOrDefault(one => one.nickname == server.Me?.account.nickname);
        public bool MayChange(ClubMember one) => Me.grade == Master ? one.grade != Master : Me.grade == Manager && one.grade > Manager;

        void Take(JObject answer)
        {
            if (answer["rules"] is JObject rules) Rules = rules.ToObject<ClubRules>();
            if (answer["me"] is not JObject me) return;
            (Me, Own, Members) = (me.ToObject<ClubMe>(), (answer["club"] as JObject)?.ToObject<ClubInfo>(), (answer["members"] as JArray)?.ToObject<ClubMember[]>() ?? Array.Empty<ClubMember>());
        }

        async Awaitable<JObject> Do(string what, JObject body = null, string method = null)
        {
            var answer = await server.Club(what, body, method);
            Take(answer);
            return answer;
        }

        static JObject Of(params (string name, JToken value)[] fields) => new(fields.Select(one => new JProperty(one.name, one.value)));

        public async Awaitable Load() => await Do("");
        public async Awaitable Search(string name, string master, int page) => Found = (await server.Club($"/list?page={page}" + Word("name", name) + Word("master", master))).ToObject<ClubPage>();
        static string Word(string name, string text) => text.Trim() == "" ? "" : $"&{name}={Uri.EscapeDataString(text.Trim())}";
        public async Awaitable Create(string name, string intro, int mark, int frame) => await Do("/create", Of(("name", name), ("intro", intro), ("mark", mark), ("frame", frame)));
        /// <summary>True when that made one a member at once.</summary>
        public async Awaitable<bool> Apply(int id) => (bool?)(await Do("/apply", Of(("clubId", id))))["joined"] == true;
        public async Awaitable CancelApplication() => await Do("/apply/cancel", new JObject());
        public async Awaitable<ClubMember[]> Applicants() => (await Do("/applicants"))["applicants"]?.ToObject<ClubMember[]>() ?? Array.Empty<ClubMember>();
        public async Awaitable<ClubMember[]> Decide(string id, bool accept) => (await Do("/applicants/decide", Of(("accountId", id), ("accept", accept))))["applicants"]?.ToObject<ClubMember[]>() ?? Array.Empty<ClubMember>();
        public async Awaitable Leave() => await Do("/leave", new JObject());
        public async Awaitable Kick(string id) => await Do("/members", Of(("accountId", id), ("kick", true)));
        public async Awaitable Grade(string id, int grade) => await Do("/members", Of(("accountId", id), ("grade", grade)));
        public async Awaitable SetIntro(string intro) => await Do("", Of(("intro", intro)), "PUT");
        public async Awaitable SetAutoJoin(bool on) => await Do("", Of(("autoJoin", on)), "PUT");
        /// <summary>True when the club is gone at once.</summary>
        public async Awaitable<bool> Break() => (bool?)(await Do("/break", new JObject()))["immediate"] == true;
        public async Awaitable CancelBreak() => await Do("/break/cancel", new JObject());

        async Awaitable<JObject> Within(string what, JObject body = null)
        {
            var answer = await Do(what, body);
            House = answer["house"].ToObject<ClubHouse>();
            if (Own != null) Own = House.club;
            return answer;
        }

        public async Awaitable LoadHouse() => await Within("/house");
        public async Awaitable Donate(long amount) => await Within("/donate", Of(("amount", amount)));
        public async Awaitable Upgrade(int facility) => await Within("/upgrade", Of(("facility", facility)));
        public async Awaitable Rename(string name) => await Within("/name", Of(("name", name)));
        public async Awaitable SetMark(int mark, int frame) => await Within("/mark", Of(("mark", mark), ("frame", frame)));
        public async Awaitable<string> Welfare(int slot) => (string)(await Within("/welfare", Of(("slot", slot))))["welfare"]["name"];

        // ---- what a page shows of it

        public ClubMark[] BasicMarks => Rules.marks.Where(one => one.basic).OrderByDescending(one => one.order).ToArray();
        public ClubMark[] BasicFrames => Rules.frames.Where(one => one.basic).OrderByDescending(one => one.order).ToArray();
        public ClubMark[] OpenMarks => Rules.marks.Where(one => one.level > 0 && one.level <= House.club.level).OrderByDescending(one => one.level).ThenByDescending(one => one.order).ToArray();
        public ClubMark[] OpenFrames => Rules.frames.Where(one => one.level > 0 && one.level <= House.club.level).ToArray();
        public static int After(ClubMark[] frames, int frame) => frames.Length == 0 ? frame : frames[(Array.FindIndex(frames, one => one.id == frame) + 1) % frames.Length].id;

        public int Next(int facility) => House.club.facilities[facility] + 1;
        public ClubUpgrade Cost(int facility) => Rules.upgrades.FirstOrDefault(one => one.level == Next(facility));
        public bool MayUpgrade(int facility) => House.grade is Master or Manager && Cost(facility) != null && (facility == 0 || Next(facility) <= House.club.level);
        public ClubWelfare WelfareOf(int slot) => Rules.welfares.FirstOrDefault(one => one.slot == slot);
        public bool Opened(int slot) => WelfareOf(slot) is { } one && House.club.facilities[1] >= one.level;
        public bool Got(int slot) => House.welfareToday.Contains(slot);

        public string UpgradeQuestion(int facility)
        {
            int next = Next(facility);
            string effect = facility switch
            {
                0 => $"可以使用Lv{next}俱乐部徽章。", 1 => $"Lv{next} 赛事中心将会添加福利道具。", 2 => $"会员人数上限增加到{Rules.memberCaps.ElementAtOrDefault(next - 1)}人。", _ => $"俱乐部预算上限增加到{Money(Rules.budgetCaps.ElementAtOrDefault(next - 1))}金币。",
            };
            return $"{Facilities[facility]} 升级|LV{next} 升级费用：活跃度 {Cost(facility).cs}，预算 {Money(Cost(facility).lucci)}金币|* {effect}|确认要进行升级吗？";
        }

        public string Joining(ClubInfo club) => club == null ? "" : club.breakAt > 0 ? "申请解散中" : club.autoJoin ? "俱乐部会员招募中（自动加入）" : "俱乐部会员招募中";
        public bool MayApply(ClubInfo club) => club != null && Own == null && club.id != Me.applied?.id && club.breakAt == 0;

        public static string GradeName(int grade) => grade switch { 1 => "俱乐部会长", 2 => "俱乐部管理层", 3 => "俱乐部优秀会员", 4 => "俱乐部会员", _ => "" };
        public static string Date(long at) => at == 0 ? "" : DateTimeOffset.FromUnixTimeMilliseconds(at).LocalDateTime.ToString("yyyy.MM.dd");
        public static string Grouped(long amount) => amount.ToString("#,0", System.Globalization.CultureInfo.InvariantCulture);
        public static string Money(long amount) => amount >= 10_000 && amount % 10_000 == 0 ? amount / 10_000 + "万" : Grouped(amount);

        public static string Text(ServerException refused) => refused.Code switch
        {
            "LOGIN_REQUIRED" => "请先登录。", "CLUB_NOT_FOUND" => "申请的俱乐部已解散。", "NOT_IN_CLUB" => "尚未加入俱乐部。", "ALREADY_IN_CLUB" => "已有加入的俱乐部。", "CLUB_NAME_TAKEN" => "该俱乐部名已存在，无法使用。",
            "INVALID_CLUB_NAME" => "无法使用该名称。需最少输入2字，最多可输入10字。", "INVALID_CLUB_INTRO" => "无法使用该俱乐部简介。", "INVALID_CLUB_MARK" => "无法使用该俱乐部徽章。", "CLUB_COOLDOWN" => "退出24小时后才可以重新加入或创建俱乐部。",
            "CLUB_FULL" => "申请加入俱乐部失败。已超过俱乐部人数上限。", "CLUB_APPLICANTS_FULL" => "申请加入俱乐部失败。已超过申请人数上限。", "CLUB_BREAKING" => "该俱乐部处于申请解散期间。", "NO_CLUB_APPLICATION" => "没有申请记录。",
            "CLUB_PERMISSION" => "没有权限进行此操作。", "CLUB_MASTER_CANNOT_LEAVE" => "会长不能退出俱乐部，请解散俱乐部。", "CLUB_BUDGET_LOW" => "俱乐部预算不足。", "CLUB_BUDGET_FULL" => "已超出俱乐部预算上限。请下次再进行捐助。",
            "CLUB_DONATED_TODAY" => "每日限捐1次。", "INVALID_DONATION" => "捐助金额无效。", "CLUB_MAX_LEVEL" => "已达到最高等级。", "CLUB_HQ_LEVEL" => "请先升级俱乐部总部。", "CLUB_CS_LOW" => "俱乐部活跃度不足。",
            "CLUB_MEMBERS_LOW" => "俱乐部会员人数不足。", "CLUB_WELFARE_LOCKED" => "赛事中心等级不足。", "CLUB_WELFARE_CLAIMED" => "已发放今天的福利道具。", "CLUB_SAME_NAME" => "该俱乐部名称与变更前俱乐部名称相同，请重新输入。",
            "CLUB_SAME_MARK" => "该俱乐部徽章与变更前的俱乐部徽章相同，请重新选择。", "CLUB_LEVEL_REQUIRED" => "七彩色星星手套以上玩家可创建俱乐部。", "INSUFFICIENT_FUNDS" => "您的金币不足。", "CLUB_MEMBER_NOT_FOUND" => "该车手已不在俱乐部中。",
            "RATE_LIMITED" => "操作过于频繁，请稍后再试。", "DATA_SERVICE_UNAVAILABLE" or "NETWORK_ERROR" => "服务暂时不可用，请稍后再试。", _ => $"操作失败（{refused.Code}），请稍后再试。",
        };
    }
}
