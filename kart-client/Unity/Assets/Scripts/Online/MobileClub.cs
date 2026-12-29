using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>俱乐部 on the phone (Clubs): the own club, its base, the list of all and the making of one.</summary>
    partial class OnlinePages
    {
        const string ClubTitle = "俱乐部";
        Clubs clubs;
        string clubTab, soughtClub = "", soughtMaster = "", newName = "", newIntro = "";
        int facility, clubLeaf, newMark, newFrame;

        void OpenClubs()
        {
            if (NeedsStarter()) return;
            var from = page;
            Clubbing(async () =>
            {
                var book = new Clubs(server);
                await SocialBook.Open();
                await MyRoomBook.Open();
                await book.Load();
                if (page != from) return;
                (clubs, soughtClub, soughtMaster, clubLeaf) = (book, "", "", 0);
                await ToClub(book.Own != null ? "own" : "list");
            });
        }

        /// <summary>A refusal is told in the clubs' words.</summary>
        void Clubbing(Func<Awaitable> work) => Run(async () =>
        {
            try { await work(); }
            catch (ServerException refused) when (!refused.EndsLogin) { Tell(Clubs.Text(refused).Replace("|", "")); }
        });

        /// <summary>Does it, draws the page anew and says so.</summary>
        void ClubDo(Func<Awaitable> work, Func<string> told, string tab = null) => Clubbing(async () =>
        {
            await work();
            if (dialog) Close();
            await ToClub(tab ?? clubTab);
            if (told?.Invoke() is { } words) Tell(words.Replace("|", ""));
        });

        async void ClubAsk(string words, Func<Awaitable> work, Func<string> told, string tab = null) { if (await Answer(ClubTitle, words, "确定", "取消")) ClubDo(work, told, tab); }

        async Awaitable ToClub(string tab)
        {
            if (clubs.Own == null && tab is "own" or "house") tab = "list";
            if (tab == "list") await clubs.Search(soughtClub, soughtMaster, clubLeaf);
            if (tab == "house") await clubs.LoadHouse();
            if (tab == "create" && newMark == 0) (newMark, newFrame) = (clubs.BasicMarks.FirstOrDefault()?.id ?? 0, clubs.BasicFrames.FirstOrDefault()?.id ?? 0);
            ShowClub(tab);
        }

        void ShowClub(string tab)
        {
            clubTab = tab;
            Begin(ClubTitle, home);
            Money(-24);
            menus.Sidebar(clubs.Own != null ? new[] { ("own", "我的俱乐部"), ("house", "俱乐部基地"), ("list", "俱乐部目录") } : new[] { ("list", "俱乐部目录"), ("create", "创建俱乐部") }, tab, to =>
            {
                if (to != "create") { Clubbing(() => ToClub(to)); return; }
                if (clubs.Rules.createLevel > 0 && server.Me.progress.level < clubs.Rules.createLevel) { Tell("七彩色星星手套以上玩家可创建俱乐部。"); return; }
                if (clubs.Me.applied is { } applied) ClubAsk($"已申请加入[{applied.name}]俱乐部，|取消后要创建俱乐部吗？", async () => await Awaitable.NextFrameAsync(), null, to);
                else Clubbing(() => ToClub(to));
            });
            switch (tab)
            {
                case "own": OwnClub(); break;
                case "house": ClubBase(); break;
                case "create": NewClub(); break;
                default: AllClubs(); break;
            }
        }

        /// <summary>One line of a sheet: what it is at the left, how much at the right.</summary>
        static void Fact(RectTransform on, float y, string name, string value, float left = 28)
        {
            float wide = on.sizeDelta.x - 2 * left;
            Label(name, on, TopLeft, new Vector2(left, y), new Vector2(wide * 0.45f, 40), 25, TextAnchor.MiddleLeft, Dim).Fitted();
            Label(value, on, TopRight, new Vector2(-left, y), new Vector2(wide * 0.55f, 40), 26, TextAnchor.MiddleRight, Ink).Fitted().supportRichText = false;
        }

        /// <summary>What everybody may know of a club, down to `y`.</summary>
        static void AboutClub(RectTransform on, ClubInfo club, float y, float sign = 120)
        {
            ClubSign(on, new Vector2(0.5f, 1), new Vector2(0, y - sign * 0.25f), sign, club.mark, club.frame);
            y -= sign * 1.5f;
            Label(club.name, on, new Vector2(0.5f, 1), new Vector2(0, y), new Vector2(on.sizeDelta.x - 40, 48), 33, TextAnchor.MiddleCenter, Ink).Fitted().supportRichText = false;
            foreach (var (name, value) in new[] { ("俱乐部等级", $"Lv.{club.level}"), ("俱乐部会长", club.master), ("俱乐部会员数", $"{club.members} / {club.maxMembers}"), ("俱乐部创建日期", Clubs.Date(club.createdAt)), ("俱乐部周活跃度", $"{club.csWeek} / {Clubs.WeeklyTarget}") }) Fact(on, (y -= 42) - 8, name, value);
            Gauge(on, new Vector2(28, y - 54), on.sizeDelta.x - 56, Mathf.Min(1, club.csWeek / (float)Clubs.WeeklyTarget), 12);
        }

        // ---- 我的俱乐部

        void OwnClub()
        {
            var (club, me) = (clubs.Own, clubs.Me);
            const float wide = 400;
            var sheet = Menus.Sheet(page, null, TopLeft, new Vector2(Inner, -100), new Vector2(wide, page.rect.height - 118));
            AboutClub(sheet, club, -12);
            Label("俱乐部简介", sheet, TopLeft, new Vector2(28, -486), new Vector2(200, 40), 25, TextAnchor.MiddleLeft, Dim);
            if (clubs.Manages) Push(sheet, "修改", TopRight, new Vector2(-28, -482), new Vector2(110, 46), Look.Second, 24, () => AskText("俱乐部简介", club.intro, clubs.Rules.introMax, $"最多可输入{clubs.Rules.introMax}字", text => ClubDo(() => clubs.SetIntro(text), () => "俱乐部简介已变更。")));
            var intro = Label(club.intro == "" && clubs.Manages ? "点击[修改]按钮，\n用文字来展示你的俱乐部吧。" : Lines(club.intro), sheet, TopLeft, new Vector2(28, -532), new Vector2(wide - 56, 106), 23, TextAnchor.UpperLeft, Ink);
            (intro.horizontalOverflow, intro.verticalOverflow, intro.supportRichText) = (HorizontalWrapMode.Wrap, VerticalWrapMode.Truncate, false);
            if (clubs.Manages) Chip(sheet, "自动加入俱乐部", 28, -642, club.autoJoin, () =>
            {
                if (club.autoJoin) ClubDo(() => clubs.SetAutoJoin(false), () => "自动加入状态已变更。");
                else ClubAsk("开启自动加入俱乐部设置时，|所有车手都可自由加入俱乐部。|是否继续开启自动加入俱乐部设置？", () => clubs.SetAutoJoin(true), () => "自动加入状态已变更。");
            }, wide - 56);
            else Label(clubs.Joining(club), sheet, TopLeft, new Vector2(28, -642), new Vector2(wide - 56, 56), 23, TextAnchor.MiddleCenter, Dim);
            bool gone = false;
            var (name, act) = me.grade != Clubs.Master ? ("退出俱乐部", (Action)(() => ClubAsk("确认要退出俱乐部吗？|退出后24小时内无法加入俱乐部。", clubs.Leave, null)))
                : club.breakAt > 0 ? ("取消解散", () => ClubAsk("确认要取消解散俱乐部吗？", clubs.CancelBreak, null))
                : ("解散俱乐部", () => ClubAsk("确认要解散俱乐部吗？|单人俱乐部申请解散后会立即解散。|其他情况在7天后解散。", async () => gone = await clubs.Break(), () => gone ? "俱乐部已解散。" : "已提交俱乐部的解散申请。"));
            Push(sheet, name, Bottom, new Vector2(0, 14), new Vector2(wide - 56, 60), Look.Second, 27, act);

            float left = Inner + wide + 18;
            Label($"俱乐部会员 ({clubs.Members.Length})" + (club.breakAt > 0 ? "　申请解散中" : ""), page, TopLeft, new Vector2(left, -104), new Vector2(420, 54), 28, TextAnchor.MiddleLeft, Color.white).Fitted();
            Push(page, "申请列表", TopRight, new Vector2(-24, -102), new Vector2(180, 58), me.grade <= Clubs.First ? Look.Main : Look.Off, 27, () => { if (me.grade <= Clubs.First) Clubbing(async () => ShowApplicants(await clubs.Applicants())); });
            var all = clubs.Members;
            Grid(all.Length, "", 176, 112, (card, i) =>
            {
                var one = all[i];
                bool own = one == clubs.Self, may = clubs.MayChange(one);
                Framed(card, own ? Yellow : new Color(0.6f, 0.78f, 1), Color.white, new Color(0.89f, 0.93f, 1), 8, 2);
                if (may) Clickable(card.GetComponent<Slant>(), () => ChangeMember(one));
                float room = card.sizeDelta.x - 120;
                Label($"Lv.{one.level}  {one.nickname}", card, TopLeft, new Vector2(20, -8), new Vector2(room, 42), 27, TextAnchor.MiddleLeft, Ink).Literal().Fitted().supportRichText = false;
                Label(one.online ? "在线" : "离线", card, TopRight, new Vector2(-18, -8), new Vector2(80, 42), 24, TextAnchor.MiddleRight, one.online ? Here : Dim);
                Label($"{Clubs.GradeName(one.grade)}　周活跃度 {one.csWeek}　累积活跃度 {one.csTotal}　{Clubs.Date(one.joinedAt)}", card, TopLeft, new Vector2(20, -54), new Vector2(card.sizeDelta.x - (may ? 120 : 38), 34), 22, TextAnchor.MiddleLeft, Dim).Fitted();
                if (may) Label("管理 ›", card, BottomRight, new Vector2(-18, 8), new Vector2(90, 34), 23, TextAnchor.MiddleRight, SkyDeep);
            }, left, 500);
        }

        void ShowApplicants(ClubMember[] all)
        {
            var card = Window("申请加入俱乐部", Over(shade, shade), new Vector2(860, 720));
            Grid(all.Length, "无申请加入人员。", 90, 92, (row, i) =>
            {
                var one = all[i];
                Round(row, new Color(0.3f, 0.5f, 0.9f, 0.12f), new Color(0.3f, 0.5f, 0.9f, 0.12f), 8);
                Label($"Lv.{one.level}  {one.nickname}", row, new Vector2(0, 0.5f), new Vector2(24, 0), new Vector2(row.sizeDelta.x - 330, 60), 28, TextAnchor.MiddleLeft, Ink).Literal().Fitted().supportRichText = false;
                void Decide(bool yes) => Clubbing(async () => { var left = await clubs.Decide(one.accountId, yes); ShowClub("own"); ShowApplicants(left); });
                Push(row, "同意", new Vector2(1, 0.5f), new Vector2(-152, 0), new Vector2(130, 58), Look.Main, 27, () => Decide(true));
                Push(row, "拒绝", new Vector2(1, 0.5f), new Vector2(-12, 0), new Vector2(130, 58), Look.Second, 27, () => Decide(false));
            }, 24, 700, card, 24);
        }

        void ChangeMember(ClubMember one)
        {
            int grade = one.grade;
            var card = Window("俱乐部会员等级变更", Over(shade, shade), new Vector2(860, 520));
            Label($"{one.nickname}　现在是{Clubs.GradeName(one.grade)}", card, TopLeft, new Vector2(40, -88), new Vector2(780, 48), 28, TextAnchor.MiddleLeft, Ink).Fitted().supportRichText = false;
            RectTransform choices = null;
            void Draw()
            {
                if (choices) UnityEngine.Object.Destroy(choices.gameObject);
                choices = Stretch("Grades", card);
                float y = -146;
                foreach (var (to, name) in new[] { (Clubs.Manager, "俱乐部管理层 (同意加入，修改俱乐部简介)"), (Clubs.First, "俱乐部优秀会员"), (Clubs.Member, "俱乐部会员") })
                {
                    Chip(choices, name, 40, y, grade == to, () => { if (clubs.Me.grade == Clubs.Master) { grade = to; Draw(); } }, 780);
                    y -= 68;
                }
            }
            Draw();
            Push(card, "踢除", BottomLeft, new Vector2(40, 30), new Vector2(240, 82), Look.Second, 32, () => ClubAsk($"确认要踢除[{one.nickname}]会员吗？", () => clubs.Kick(one.accountId), null));
            Push(card, "确定", BottomRight, new Vector2(-40, 30), new Vector2(300, 82), Look.Main, 34, () => { if (grade == one.grade) Close(); else ClubDo(() => clubs.Grade(one.accountId, grade), null); });
        }

        /// <summary>Asks for a line of words, with what is there now in it.</summary>
        void AskText(string title, string now, int most, string info, Action<string> take)
        {
            var card = Window(title, Over(shade, shade, false), new Vector2(860, 370));
            var line = Field(card, TopLeft, new Vector2(40, -96), new Vector2(780, 72), title, limit: most);
            line.text = now;
            Label(info, card, TopLeft, new Vector2(44, -176), new Vector2(772, 40), 24, TextAnchor.MiddleLeft, Dim).Fitted();
            void Go() { string text = line.text; Close(); take(text); }
            line.onSubmit.AddListener(_ => Go());
            Push(card, "确定", BottomRight, new Vector2(-40, 30), new Vector2(310, 88), Look.Main, 36, Go);
            Push(card, "取消", BottomLeft, new Vector2(40, 30), new Vector2(310, 88), Look.Second, 36, Close);
        }

        // ---- 俱乐部基地

        void ClubBase()
        {
            var (house, club, cost) = (clubs.House, clubs.House.club, clubs.Cost(facility));
            bool manages = house.grade is Clubs.Master or Clubs.Manager;
            Parts(Clubs.Facilities.Select((name, i) => (i.ToString(), name)).ToList(), facility.ToString(), id => { facility = int.Parse(id); ShowClub("house"); });
            float wide = Mathf.Min(620, (page.rect.width - Inner - 42) * 0.46f), left = Inner + wide + 18, room = page.rect.width - left - 24, high = page.rect.height - 184;
            var sheet = Menus.Sheet(page, null, TopLeft, new Vector2(Inner, -166), new Vector2(wide, high));
            ClubSign(sheet, TopLeft, new Vector2(56, -44), 92, club.mark, club.frame);
            Label(club.name, sheet, TopLeft, new Vector2(184, -34), new Vector2(wide - 200, 52), 33, TextAnchor.MiddleLeft, Ink).Fitted().supportRichText = false;
            Label($"Lv.{club.level}　会员 {club.members} / {club.maxMembers}", sheet, TopLeft, new Vector2(184, -88), new Vector2(wide - 200, 40), 25, TextAnchor.MiddleLeft, Dim).Fitted();
            Fact(sheet, -170, "活跃度", Clubs.Grouped(club.cs));
            Fact(sheet, -212, "预算", Clubs.Grouped(club.budget) + " 金币");
            Label($"{Clubs.Facilities[facility]}　Lv.{club.facilities[facility]}", sheet, TopLeft, new Vector2(28, -278), new Vector2(wide - 56, 46), 30, TextAnchor.MiddleLeft, SkyDeep).Fitted();
            Label(Clubs.About[facility], sheet, TopLeft, new Vector2(28, -324), new Vector2(wide - 56, 36), 24, TextAnchor.MiddleLeft, Ink).Fitted();
            Label(facility % 2 == 0 ? "俱乐部管理层以上职位可使用。" : "俱乐部会员以上职位可使用。", sheet, TopLeft, new Vector2(28, -358), new Vector2(wide - 56, 36), 22, TextAnchor.MiddleLeft, Dim).Fitted();
            if (cost != null)
            {
                Label($"升级至 Lv.{cost.level}", sheet, TopLeft, new Vector2(28, -414), new Vector2(wide - 56, 40), 26, TextAnchor.MiddleLeft, SkyDeep);
                Fact(sheet, -456, "活跃度", $"{club.cs} / {cost.cs}");
                Fact(sheet, -498, "预算", $"{Clubs.Money(club.budget)} / {Clubs.Money(cost.lucci)}");
                if (facility == 0) Fact(sheet, -540, "会员", $"{club.members} / {cost.members}");
            }
            int which = facility, next = clubs.Next(facility);
            bool may = clubs.MayUpgrade(facility);
            Push(sheet, "升级", Bottom, new Vector2(0, 18), new Vector2(wide - 56, 74), may ? Look.Main : Look.Off, 32, () => { if (may) ClubAsk(clubs.UpgradeQuestion(which), () => clubs.Upgrade(which), () => $"升级至LV {next} {Clubs.Facilities[which]}！"); });

            var right = Menus.Sheet(page, null, TopLeft, new Vector2(left, -166), new Vector2(room, high));
            switch (facility)
            {
                case 0:
                    Label("俱乐部信息变更", right, TopLeft, new Vector2(28, -24), new Vector2(room - 56, 46), 30, TextAnchor.MiddleLeft, Ink);
                    var look = manages ? Look.Main : Look.Off;
                    Push(right, "俱乐部名称变更", TopLeft, new Vector2(28, -90), new Vector2(room - 56, 78), look, 31, () => { if (manages) AskText("俱乐部名称变更", club.name, clubs.Rules.nameMax, $"变更时消耗俱乐部预算 {Clubs.Money(clubs.Rules.nameChangeLucci)}金币。最少2字，最多10字。", text => ClubDo(() => clubs.Rename(text), () => "俱乐部名称已变更。")); });
                    Push(right, "俱乐部徽章变更", TopLeft, new Vector2(28, -184), new Vector2(room - 56, 78), look, 31, () => { if (manages) PickMark(club.mark, club.frame); });
                    break;
                case 1:
                    for (int i = 0; i < 4; i++)
                    {
                        int slot = i;
                        var thing = clubs.WelfareOf(slot);
                        var row = At("Welfare", right, TopLeft, new Vector2(28, -24 - i * 122), new Vector2(room - 56, 110));
                        Round(row, new Color(0.3f, 0.5f, 0.9f, 0.12f), new Color(0.3f, 0.5f, 0.9f, 0.12f), 8);
                        Label(thing?.name ?? "活动道具（暂无）", row, TopLeft, new Vector2(22, -14), new Vector2(room - 270, 46), 28, TextAnchor.MiddleLeft, Ink).Fitted();
                        if (thing != null) Label($"赛事中心 Lv.{thing.level}", row, TopLeft, new Vector2(22, -60), new Vector2(room - 270, 36), 23, TextAnchor.MiddleLeft, Dim).Fitted();
                        bool open = clubs.Opened(slot), got = clubs.Got(slot);
                        string name = null;
                        Push(row, !open ? "未开放" : got ? "已领取" : "领取", new Vector2(1, 0.5f), new Vector2(-16, 0), new Vector2(160, 68), open && !got ? Look.Main : Look.Off, 28, () => { if (open && !got) ClubDo(async () => name = await clubs.Welfare(slot), () => $"已获得[{name}]。"); });
                    }
                    break;
                case 2:
                    Label("会员人数上限", right, TopLeft, new Vector2(28, -24), new Vector2(room - 56, 46), 30, TextAnchor.MiddleLeft, Ink);
                    for (int i = 0; i < clubs.Rules.memberCaps.Length && i < 10; i++) Fact(right, -84 - i * 44, $"Lv.{i + 1}" + (club.facilities[2] == i + 1 ? "　现在" : ""), clubs.Rules.memberCaps[i] + "人");
                    break;
                default:
                    Donations(right, house, room);
                    break;
            }
        }

        int donated;

        void Donations(RectTransform on, ClubHouse house, float room)
        {
            Label("进行捐助", on, TopLeft, new Vector2(28, -20), new Vector2(room - 56, 44), 30, TextAnchor.MiddleLeft, Ink);
            var amounts = clubs.Rules.donations;
            float cell = (room - 56) / Mathf.Max(1, Mathf.Min(3, amounts.Length));
            for (int i = 0; i < amounts.Length; i++) { int one = i; Chip(on, Clubs.Money(amounts[i]), 28 + i % 3 * cell, -72 - i / 3 * 64, donated == i, () => { donated = one; ShowClub("house"); }, cell - 10); }
            float y = -84 - (amounts.Length + 2) / 3 * 64;
            long amount = amounts.ElementAtOrDefault(donated);
            bool may = !house.donatedToday && amount > 0;
            Push(on, house.donatedToday ? "每日限捐1次。" : "进行捐助", TopLeft, new Vector2(28, y), new Vector2(room - 56, 70), may ? Look.Main : Look.Off, 30, () => { if (may) ClubAsk($"确认要向俱乐部捐助{Clubs.Money(amount)}金币吗？", () => clubs.Donate(amount), () => $"已向俱乐部捐助{Clubs.Money(amount)}金币。"); });
            Fact(on, y - 88, "捐助排名第一", string.IsNullOrEmpty(house.topDonor) ? "-" : house.topDonor);
            Fact(on, y - 130, "我的累积捐助", Clubs.Grouped(house.myDonations) + " 金币");
            for (int i = 0; i < Mathf.Min(5, house.donations.Length); i++) Fact(on, y - 184 - i * 42, $"{Clubs.Date(house.donations[i].createdAt)[5..]}　{house.donations[i].nickname}", Clubs.Money(house.donations[i].amount));
        }

        /// <summary>Signs to choose from; the picture of the chosen one changes its frame.</summary>
        void PickMark(int mark, int frame)
        {
            var (marks, frames) = (clubs.OpenMarks, clubs.OpenFrames);
            var card = Window("俱乐部徽章变更", Over(shade, shade, false), new Vector2(1120, 760));
            RectTransform live = null;
            void Draw()
            {
                if (live) UnityEngine.Object.Destroy(live.gameObject);
                live = Stretch("Live", card);
                ClubSign(live, TopLeft, new Vector2(890, -130), 120, mark, frame);
            }
            Draw();
            Push(card, "切换标志框", TopLeft, new Vector2(840, -330), new Vector2(230, 66), Look.Second, 27, () => { frame = Clubs.After(frames, frame); Draw(); });
            Label($"变更时消耗俱乐部预算\n{Clubs.Money(clubs.Rules.markChangeLucci)}金币。\n当前预算\n{Clubs.Money(clubs.House.club.budget)}金币。", card, TopLeft, new Vector2(830, -416), new Vector2(250, 150), 23, TextAnchor.UpperCenter, Dim);
            MarkGrid(card, marks, () => mark, one => { mark = one; Draw(); }, 24, 90, 320, 24);
            Push(card, "变更", BottomRight, new Vector2(-40, 104), new Vector2(240, 74), Look.Main, 32, () => ClubDo(() => clubs.SetMark(mark, frame), () => "俱乐部徽章已变更。"));
            Push(card, "取消", BottomRight, new Vector2(-40, 24), new Vector2(240, 66), Look.Second, 28, Close);
        }

        void MarkGrid(RectTransform on, ClubMark[] marks, Func<int> chosen, Action<int> choose, float left, float below, float right, float under, bool levels = true)
        {
            var place = Stretch("Marks", on);
            (place.offsetMin, place.offsetMax) = (new Vector2(left, under), new Vector2(-right, -below));
            Slant ring = null;
            Grid(marks.Length, "", 0, 150, (card, i) =>
            {
                var one = marks[i];
                bool now = one.id == chosen();
                var ground = Round(card, now ? Yellow : Color.white, now ? YellowDeep : PaperDeep, 10);
                if (now) ring = ground;
                ClubSign(card, Center, new Vector2(0, levels ? 10 : 0), 84, one.id, 0);
                if (levels) Label("Lv" + one.level, card, Bottom, new Vector2(0, 2), new Vector2(card.sizeDelta.x, 28), 20, TextAnchor.MiddleCenter, Ink);
                Clickable(ground, () =>
                {
                    void Tint(Slant one, Color top, Color bottom) { if (!one) return; (one.top, one.bottom) = (top, bottom); one.SetVerticesDirty(); }
                    Tint(ring, Color.white, PaperDeep);
                    Tint(ring = ground, Yellow, YellowDeep);
                    choose(one.id);
                });
            }, 0, 150, place);
        }

        // ---- 俱乐部目录

        void AllClubs()
        {
            float half = Mathf.Min(420, (page.rect.width - Inner - 24 - 190) / 2);
            var name = Field(page, TopLeft, new Vector2(Inner, -100), new Vector2(half - 10, 60), "俱乐部名称", limit: 10);
            var master = Field(page, TopLeft, new Vector2(Inner + half, -100), new Vector2(half - 10, 60), "俱乐部会长名", limit: 20);
            (name.text, master.text) = (soughtClub, soughtMaster);
            void Seek() { (soughtClub, soughtMaster, clubLeaf) = (name.text, master.text, 0); Clubbing(() => ToClub("list")); }
            name.onSubmit.AddListener(_ => Seek());
            master.onSubmit.AddListener(_ => Seek());
            Push(page, "搜索", TopLeft, new Vector2(Inner + 2 * half, -100), new Vector2(170, 60), Look.Main, 28, Seek);

            var found = clubs.Found;
            Grid(found.clubs.Length, "无满足搜索条件的俱乐部，请确认搜索条件。", 176, 122, (card, i) =>
            {
                var one = found.clubs[i];
                bool own = one.id == clubs.Own?.id;
                Framed(card, own ? Yellow : new Color(0.6f, 0.78f, 1), Color.white, new Color(0.89f, 0.93f, 1), 8, 2);
                Clickable(card.GetComponent<Slant>(), () => ShowOther(one));
                ClubSign(card, new Vector2(0, 0.5f), new Vector2(26, 0), 60, one.mark, one.frame);
                float room = card.sizeDelta.x - 124;
                Label($"{one.name}　Lv.{one.level}", card, TopLeft, new Vector2(112, -10), new Vector2(room, 42), 28, TextAnchor.MiddleLeft, Ink).Fitted().supportRichText = false;
                Label($"{one.master}　会员 {one.members}/{one.maxMembers}", card, TopLeft, new Vector2(112, -50), new Vector2(room, 30), 22, TextAnchor.MiddleLeft, Dim).Fitted().supportRichText = false;
                Label($"活跃度 {one.cs}　周活跃度 {one.csWeek}", card, TopLeft, new Vector2(112, -78), new Vector2(room, 30), 22, TextAnchor.MiddleLeft, Dim).Fitted();
            }, least: 460, under: 104);

            var foot = At("Foot", page, BottomLeft, new Vector2(Inner, 22), new Vector2(page.rect.width - Inner - 24, 66));
            Round(foot, Dark, Dark, 8);
            float turns = found.Pages > 1 ? 260 : 0;
            string words = clubs.Own != null ? $"我的俱乐部：{clubs.Own.name}" : clubs.Me.applied is { } waits ? $"{waits.name}　审核中" : "尚未加入俱乐部。";
            Label(words, foot, new Vector2(0, 0.5f), new Vector2(24, 0), new Vector2(foot.sizeDelta.x - turns - 230, 60), 27, TextAnchor.MiddleLeft, Color.white).Fitted().supportRichText = false;
            if (clubs.Own == null && clubs.Me.applied != null) Push(foot, "取消加入", new Vector2(1, 0.5f), new Vector2(-turns - 12, 0), new Vector2(170, 52), Look.Second, 25, () => ClubAsk("确认要取消申请吗？", clubs.CancelApplication, null));
            if (turns == 0) return;
            void Leaf(int by) { if (clubLeaf + by < 0 || clubLeaf + by >= found.Pages) return; clubLeaf += by; Clubbing(() => ToClub("list")); }
            Push(foot, "<", new Vector2(1, 0.5f), new Vector2(-190, 0), new Vector2(64, 52), clubLeaf > 0 ? Look.Second : Look.Off, 28, () => Leaf(-1));
            Label($"{found.page + 1} / {found.Pages}", foot, new Vector2(1, 0.5f), new Vector2(-82, 0), new Vector2(104, 52), 26, TextAnchor.MiddleCenter, Color.white);
            Push(foot, ">", new Vector2(1, 0.5f), new Vector2(-12, 0), new Vector2(64, 52), clubLeaf + 1 < found.Pages ? Look.Second : Look.Off, 28, () => Leaf(1));
        }

        void ShowOther(ClubInfo club)
        {
            var card = Window(ClubTitle, Over(shade, shade), new Vector2(1000, 620));
            var left = At("About", card, TopLeft, new Vector2(20, -80), new Vector2(460, 520));
            AboutClub(left, club, -8);
            Label("俱乐部简介", card, TopLeft, new Vector2(520, -100), new Vector2(440, 40), 26, TextAnchor.MiddleLeft, SkyDeep);
            var intro = Label(Lines(club.intro), card, TopLeft, new Vector2(520, -146), new Vector2(440, 270), 26, TextAnchor.UpperLeft, Ink);
            (intro.horizontalOverflow, intro.verticalOverflow, intro.supportRichText) = (HorizontalWrapMode.Wrap, VerticalWrapMode.Truncate, false);
            Label(clubs.Joining(club), card, BottomRight, new Vector2(-40, 124), new Vector2(440, 40), 24, TextAnchor.MiddleRight, Dim).Fitted();
            bool may = clubs.MayApply(club);
            void Join() => Clubbing(async () =>
            {
                bool joined = await clubs.Apply(club.id);
                await ToClub(joined ? "own" : "list");
                Tell(joined ? $"恭喜您，成功加入[{club.name}]俱乐部。" : "申请加入俱乐部成功。请耐心等待批准。");
            });
            Push(card, "加入俱乐部", BottomRight, new Vector2(-40, 28), new Vector2(440, 88), may ? Look.Main : Look.Off, 36, async () =>
            {
                if (!may || clubs.Me.applied is { } applied && applied.id != club.id && !await Answer(ClubTitle, $"已申请加入[{applied.name}]俱乐部，|取消后要重新申请加入吗？", "确定", "取消")) return;
                Join();
            });
        }

        // ---- 创建俱乐部

        void NewClub()
        {
            const float wide = 480;
            var signs = Menus.Sheet(page, "俱乐部徽章", TopLeft, new Vector2(Inner, -100), new Vector2(page.rect.width - Inner - wide - 42, page.rect.height - 118));
            var sheet = Menus.Sheet(page, null, TopRight, new Vector2(-24, -100), new Vector2(wide, page.rect.height - 118));
            RectTransform live = null;
            void Draw()
            {
                if (live) UnityEngine.Object.Destroy(live.gameObject);
                live = At("Live", sheet, new Vector2(0.5f, 1), new Vector2(0, -56), new Vector2(130, 130));
                ClubSign(live, Center, Vector2.zero, 120, newMark, newFrame);
            }
            Draw();
            Push(sheet, "切换标志框", new Vector2(0.5f, 1), new Vector2(0, -232), new Vector2(230, 58), Look.Second, 26, () => { newFrame = Clubs.After(clubs.BasicFrames, newFrame); Draw(); });
            MarkGrid(signs, clubs.BasicMarks, () => newMark, one => { newMark = one; Draw(); }, 20, 84, 4, 16, false);
            Label("俱乐部名", sheet, TopLeft, new Vector2(28, -308), new Vector2(300, 40), 26, TextAnchor.MiddleLeft, SkyDeep);
            var name = Field(sheet, TopLeft, new Vector2(28, -350), new Vector2(wide - 56, 66), $"最少{clubs.Rules.nameMin}字，最多{clubs.Rules.nameMax}字", limit: clubs.Rules.nameMax);
            Label("俱乐部简介", sheet, TopLeft, new Vector2(28, -432), new Vector2(300, 40), 26, TextAnchor.MiddleLeft, SkyDeep);
            var intro = Field(sheet, TopLeft, new Vector2(28, -474), new Vector2(wide - 56, 120), "请输入俱乐部简介。", limit: clubs.Rules.introMax);
            (name.text, intro.text) = (newName, newIntro);
            name.onValueChanged.AddListener(to => newName = to);
            intro.onValueChanged.AddListener(to => newIntro = to);
            Push(sheet, "创建俱乐部", Bottom, new Vector2(0, 22), new Vector2(wide - 56, 90), Look.Main, 36, () =>
            {
                string called = newName.Trim();
                if (called == "") { Tell("需要输入俱乐部名称才能进行创建。"); return; }
                if (newIntro.Trim() == "") { Tell("需要输入俱乐部简介才能进行创建。"); return; }
                ClubAsk($"创建俱乐部需要{Clubs.Grouped(clubs.Rules.createLucci)}金币。|确认要创建[{called}]俱乐部吗？", async () =>
                {
                    await clubs.Create(newName, newIntro, newMark, newFrame);
                    (newName, newIntro, newMark, newFrame) = ("", "", 0, 0);
                }, () => "俱乐部创建成功！", "own");
            });
        }
    }
}
