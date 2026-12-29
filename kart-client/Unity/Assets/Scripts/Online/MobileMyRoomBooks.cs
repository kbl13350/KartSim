using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>成就, 道具图鉴 and 赛车探险队 on the phone, opened from the room.</summary>
    partial class OnlinePages
    {
        static readonly Color GroundDeep = new(0.17f, 0.24f, 0.55f), Shade = new(0.05f, 0.09f, 0.22f, 0.62f);

        static void Gauge(RectTransform on, Vector2 at, float width, float share, float high = 14)
        {
            var track = At("Gauge", on, TopLeft, at, new Vector2(width, high));
            Round(track, new Color(0.1f, 0.15f, 0.34f, 0.5f), new Color(0.1f, 0.15f, 0.34f, 0.5f), high / 2);
            if (share > 0) Round(At("Part", track, TopLeft, Vector2.zero, new Vector2(Mathf.Max(high, width * Mathf.Min(1, share)), high)), Sky, SkyDeep, high / 2);
        }

        // ---- 成就

        async Awaitable OpenCareers()
        {
            var list = await house.Look(server.Careers);
            if (list != null && HouseShown) ShowCareers(list, 0, "");
        }

        void ShowCareers(CareerList list, int tab, string filter)
        {
            Begin(list.owner ? "成就" : list.nickname + " 的成就", ShowHouse);
            var side = MyRoomBook.CareerTabs.SelectMany(one => one.tabs).Select(one => (one.sub.ToString(), one.name + (MyRoomBook.Waiting(list, one.sub) ? " ●" : ""))).Prepend(("0", "成就概要")).ToList();
            menus.Sidebar(side, tab.ToString(), id => ShowCareers(list, int.Parse(id), ""));
            var points = At("Points", page, TopRight, new Vector2(-24, -18), new Vector2(420, 48));
            Label($"Lv.{list.progress.level}   成就积分 {list.points:N0}", points, Center, Vector2.zero, points.sizeDelta, 28, TextAnchor.MiddleRight, Color.white).Outlined(new Color(0.08f, 0.14f, 0.32f, 0.9f));
            if (tab > 0)
            {
                Parts(MyRoomBook.Filters.ToList(), filter, id => ShowCareers(list, tab, id));
                var all = MyRoomBook.CareersOf(list, tab, filter);
                Grid(all.Length, "没有这样的成就", 164, 166, (card, i) => Career(card, list, all[i].info, all[i].state, () => ShowCareers(list, tab, filter)), least: 640);
                return;
            }
            var totals = MyRoomBook.Totals(list);
            float wide = (page.rect.width - Inner - 18 - 3 * 14) / 4;
            for (int i = 0; i < 4; i++)
            {
                var card = At("Kind", page, TopLeft, new Vector2(Inner + i * (wide + 14), -104), new Vector2(wide, 170));
                int first = MyRoomBook.CareerTabs[i].tabs[0].sub;
                Clickable(Body(card, Pale, new Color(0.26f, 0.5f, 0.95f)), () => ShowCareers(list, first, ""));
                Label(MyRoomBook.CareerTabs[i].title, card, new Vector2(0.5f, 1), new Vector2(0, -3), new Vector2(wide - 12, 40), 26, TextAnchor.MiddleCenter, Color.white);
                Label($"{totals[i].done} / {totals[i].all}", card, Center, new Vector2(0, -6), new Vector2(wide - 20, 60), 38, TextAnchor.MiddleCenter, Color.white);
                Gauge(card, new Vector2(20, -132), wide - 40, totals[i].all == 0 ? 0 : (float)totals[i].done / totals[i].all);
            }
            Label("近期获得成就", page, TopLeft, new Vector2(Inner, -288), new Vector2(500, 44), 28, TextAnchor.MiddleLeft, Color.white);
            var recent = list.recent.Where(one => MyRoomBook.Careers.ContainsKey(one.id)).Take(6).ToArray();
            Grid(recent.Length, "还没有完成的成就", 340, 130, (card, i) =>
            {
                var info = MyRoomBook.Careers[recent[i].id];
                Framed(card, new Color(0.6f, 0.78f, 1), Color.white, new Color(0.89f, 0.93f, 1), 8, 2);
                Sign(card, new Vector2(0, 0.5f), new Vector2(14, 0), new Vector2(90, 90), "c-s_" + info.texture);
                Label(info.title, card, TopLeft, new Vector2(120, -14), new Vector2(card.sizeDelta.x - 136, 46), 28, TextAnchor.MiddleLeft, Ink).Fitted();
                Label(MyRoomBook.Date(recent[i].completedAt), card, TopLeft, new Vector2(120, -62), new Vector2(card.sizeDelta.x - 136, 36), 23, TextAnchor.MiddleLeft, Dim);
            }, least: 480);
        }

        void Career(RectTransform card, CareerList list, CareerInfo info, CareerState state, Action show)
        {
            float wide = card.sizeDelta.x;
            Framed(card, state.Ready ? Gold : new Color(0.6f, 0.78f, 1), state.Done ? new Color(0.87f, 0.94f, 1) : Color.white, state.Done ? new Color(0.74f, 0.87f, 1) : new Color(0.89f, 0.93f, 1), 8, state.Ready ? 4 : 2);
            Sign(card, new Vector2(0, 0.5f), new Vector2(14, 0), new Vector2(112, 112), "c-" + info.texture, state.state == "playing" ? 0.45f : 1);
            Label(info.title, card, TopLeft, new Vector2(140, -8), new Vector2(wide - 400, 40), 28, TextAnchor.MiddleLeft, Ink).Fitted();
            var needs = MyRoomBook.Conditions(info, state, list);
            string help = string.IsNullOrEmpty(info.help) ? "" : state.untracked ? info.help + "（当前版本暂不统计）" : info.help;
            string text = string.Join("\n", needs.Select(one => (one.done ? "★ " : "☆ ") + one.text));
            Label(text, card, TopLeft, new Vector2(140, -48), new Vector2(wide - 330, needs.Length > 1 ? 96 : 40), 22, TextAnchor.MiddleLeft, Dim).Fitted();
            if (help != "" && needs.Length == 1) Label(help, card, TopLeft, new Vector2(140, -92), new Vector2(wide - 330, 50), 20, TextAnchor.UpperLeft, Dim).Fitted();
            Label($"积分 +{info.rewardPoint}", card, TopRight, new Vector2(info.rewardEmblemId > 0 ? -82 : -18, -8), new Vector2(150, 40), 24, TextAnchor.MiddleRight, SkyDeep);
            if (info.rewardEmblemId > 0) Sign(card, TopRight, new Vector2(-14, -6), new Vector2(56, 56), "e-" + info.rewardEmblemId);
            if (state.Done) Label(MyRoomBook.Date(state.completedAt) + "\n完成", card, BottomRight, new Vector2(-18, 12), new Vector2(170, 64), 22, TextAnchor.LowerRight, SkyDeep);
            else if (state.Ready && list.owner) Push(card, "点击完成", BottomRight, new Vector2(-14, 14), new Vector2(164, 62), Look.Main, 26, () => Run(async () =>
            {
                string words;
                try { words = MyRoomBook.Gained(info, await server.CompleteCareer(info.id)); }
                catch (ServerException refused) when (refused.Code == "CAREER_ALREADY_COMPLETED") { words = "成就已完成"; }
                var fresh = await server.Careers();
                (list.careers, list.recent, list.points, list.progress) = (fresh.careers, fresh.recent, fresh.points, fresh.progress);
                Again(show);
                Ask("完成成就", words, "确定", null);
            }));
        }

        // ---- 道具图鉴

        async Awaitable OpenDictionary()
        {
            var list = await house.Look(server.Dictionary);
            if (list != null && HouseShown) ShowDictionary(list, new MyRoomDictionary(server, list, one => one.name), -1, 0, "");
        }

        void ShowDictionary(DictionaryList list, MyRoomDictionary held, int part, int grade, string words)
        {
            Begin(list.owner ? "道具图鉴" : list.nickname + " 的道具图鉴", ShowHouse);
            void To(int one, int its = 0, string wanted = "") => ShowDictionary(list, held, one, its, wanted);
            var parts = MyRoomBook.Shelves.SelectMany(shelf => shelf.parts).ToArray();
            menus.Sidebar(parts.Select((one, i) => (i.ToString(), one.name)).Prepend(("-1", "图鉴概要")).ToList(), part.ToString(), id => To(int.Parse(id)));
            Label($"道具收藏总数量  {list.collected} / {list.total}", page, TopRight, new Vector2(-24, -18), new Vector2(520, 48), 28, TextAnchor.MiddleRight, Color.white).Outlined(new Color(0.08f, 0.14f, 0.32f, 0.9f));
            string Count(int i) => $"{held.all[i].Count(one => one.here)} / {held.all[i].Length}";
            if (part >= 0)
            {
                Label($"收藏数量  {Count(part)}", page, TopLeft, new Vector2(Inner, -96), new Vector2(300, 54), 26, TextAnchor.MiddleLeft, Color.white);
                if (part < 3) Push(page, MyRoomDictionary.Grade(grade), TopRight, new Vector2(-276, -92), new Vector2(210, 58), Look.Second, 26, () =>
                    Choose("选择引擎", Enumerable.Range(0, MyRoomDictionary.Grades).Select(MyRoomDictionary.Grade).ToArray(), grade, one => To(part, one, words)));
                Find(words, wanted => To(part, grade, wanted));
                var shown = held.Of(part, grade, words);
                Grid(shown.Length, "没有这样的道具", 164, 230, (card, i) =>
                {
                    var one = shown[i];
                    Body(card, one.here ? Pale : new Color(0.45f, 0.52f, 0.68f), one.here ? new Color(0.26f, 0.5f, 0.95f) : new Color(0.32f, 0.38f, 0.54f));
                    Label(one.name, card, new Vector2(0.5f, 1), new Vector2(0, -3), new Vector2(card.sizeDelta.x - 18, 40), 24, TextAnchor.MiddleCenter, one.here ? Color.white : Soft).Fitted();
                    ItemPicture.Show(card, new Vector2(0.5f, 1), new Vector2(0, -50), new Vector2(card.sizeDelta.x - 24, card.sizeDelta.y - 66), one.category, one.id, one.category == Server.KartSlot ? "kart" : "etc");
                    if (!one.here) Shape(Stretch("Missing", card), new Color(0.12f, 0.17f, 0.36f, 0.62f), new Color(0.12f, 0.17f, 0.36f, 0.62f));
                });
                return;
            }
            float wide = (page.rect.width - Inner - 18 - 14) / 2, high = 300;
            for (int i = 0; i < 4; i++)
            {
                var shelf = At("Shelf", page, TopLeft, new Vector2(Inner + i % 2 * (wide + 14), -104 - i / 2 * (high + 14)), new Vector2(wide, high));
                Body(shelf, Pale, new Color(0.26f, 0.5f, 0.95f));
                Label(MyRoomBook.Shelves[i].name, shelf, TopLeft, new Vector2(18, -3), new Vector2(wide - 30, 40), 26, TextAnchor.MiddleLeft, Color.white);
                for (int k = 0; k < 3; k++)
                {
                    int one = i * 3 + k;
                    float cell = (wide - 16) / 3;
                    var place = At("Part", shelf, TopLeft, new Vector2(8 + k * cell, -50), new Vector2(cell - 6, high - 60));
                    Clickable(Round(place, new Color(1, 1, 1, 0.1f), new Color(1, 1, 1, 0.1f), 6), () => To(one));
                    Label(parts[one].name, place, new Vector2(0.5f, 1), new Vector2(0, -4), new Vector2(cell - 14, 36), 24, TextAnchor.MiddleCenter, Color.white).Fitted();
                    if (held.all[one].FirstOrDefault(item => item.here) is { } first) ItemPicture.Show(place, new Vector2(0.5f, 1), new Vector2(0, -42), new Vector2(cell - 20, 96), first.category, first.id, first.category == Server.KartSlot ? "kart" : "etc");
                    Label($"{(int)(held.shares[one] * 100 + 0.0001f)}%", place, Bottom, new Vector2(0, 58), new Vector2(cell - 14, 40), 32, TextAnchor.MiddleCenter, Gold);
                    Label(Count(one), place, Bottom, new Vector2(0, 28), new Vector2(cell - 14, 30), 21, TextAnchor.MiddleCenter, Soft).Fitted();
                    Gauge(place, new Vector2(12, -(high - 60) + 22), cell - 30, held.shares[one], 10);
                }
            }
            if (!list.owner) return;
            Label("可根据图鉴中收藏的道具数量领取相应的奖励。", page, BottomLeft, new Vector2(Inner, 26), new Vector2(page.rect.width - Inner - 330, 80), 23, TextAnchor.MiddleLeft, Soft).Fitted();
            Push(page, "领取奖励", BottomRight, new Vector2(-24, 24), new Vector2(280, 84), list.claimable > 0 ? Look.Main : Look.Second, 34, () =>
            {
                if (list.claimable <= 0) { Tell(Lines(MyRoomBook.Word("newDictionaryItemZero")).Replace("\n", " ")); return; }
                Ask("图鉴收藏奖励", $"图鉴中新添道具数量为 {list.claimable}个，\n可领取[K币] {list.claimable * list.reward.count}个奖励。\n确认要领取奖励吗？", "领取奖励", () => Run(async () =>
                {
                    string told;
                    var now = list;
                    try { var gain = await server.ClaimDictionary(); now = gain.dictionary; told = MyRoomBook.Word("getRewardSuccess").Replace("%s", "K币").Replace("%d", gain.koin.ToString()); }
                    catch (ServerException refused) { told = MyRoomBook.Word(refused.Code == "NOTHING_TO_CLAIM" ? "noMoreGetRewardItem" : "addRewardError"); }
                    ShowDictionary(now, new MyRoomDictionary(server, now, one => one.name), -1, 0, "");
                    Ask("道具图鉴", Lines(told), "确定", null);
                }), "取消");
            });
        }

        // ---- 赛车探险队

        static readonly (string name, Color color)[] themes =
        {
            ("都市", new Color(0.95f, 0.72f, 0.1f)), ("世界", new Color(0.25f, 0.65f, 0.12f)), ("大地", new Color(0.92f, 0.55f, 0.12f)), ("森林", new Color(0.45f, 0.72f, 0.05f)),
            ("海洋", new Color(0.05f, 0.55f, 0.95f)), ("传说", new Color(0.92f, 0.28f, 0.15f)), ("神秘", new Color(0.15f, 0.7f, 0.72f)), ("特殊", new Color(0.72f, 0.3f, 0.85f)),
        };

        async Awaitable OpenExpedition()
        {
            var team = new Expeditions(server);
            await team.Load();
            if (!HouseShown) return;
            team.Notice = async (title, words) => { if (page) await Answer(title, words, "确定", null); };
            team.Changed = () => { if (page && page == expeditionPage) Again(() => ShowExpedition(team)); };
            ShowExpedition(team);
        }

        RectTransform expeditionPage;

        static void Theme(RectTransform on, int specific, float x, float y)
        {
            var (name, color) = themes[Mathf.Clamp(specific, 0, themes.Length - 1)];
            var tag = At("Theme", on, TopLeft, new Vector2(x, y), new Vector2(66, 30));
            Shape(tag, color, color, 8);
            Label(name, tag, Center, new Vector2(-3, 0), tag.sizeDelta, 20, TextAnchor.MiddleCenter, Color.white);
        }

        static string TrackOf(ExpeditionMission mission) => Content.Known(mission.trackId)?.title ?? mission.trackId;
        string Called(int category, int id, string system = null) => Named(new OwnedItem { category = category, itemId = id, systemKey = system }).name;
        static string Prize(ExpeditionMission mission, int exp, int lucci) =>
            string.Join("   ", new[] { exp > 0 ? "经验 " + exp : null, lucci > 0 ? "金币 " + lucci : null, mission.reward.items.Length > 0 ? Expeditions.NameOf(mission.reward.items[0]) : null }.Where(one => one != null));

        void ShowExpedition(Expeditions team)
        {
            expeditionPage = Begin("赛车探险队", ShowHouse);
            var clock = page.gameObject.AddComponent<RoomClock>();
            Label($"探险币 {team.View.tokens}     每周限制次数 {team.View.started}/{team.View.limit}", page, TopRight, new Vector2(-24, -18), new Vector2(700, 48), 28, TextAnchor.MiddleRight, Color.white).Outlined(new Color(0.08f, 0.14f, 0.32f, 0.9f));
            float wide = Mathf.Min(700, (page.rect.width - Left - 24 - 24) * 0.47f), left = Left + wide + 24, room = page.rect.width - left - 24;

            // The missions, and what can be added below them.
            var missions = team.View.missions;
            bool adds = team.Addable > 0 || missions.Length > 0;
            var side = At("Missions", page, TopLeft, new Vector2(Left - 24, 0), new Vector2(wide + 24, 0));
            (side.anchorMin, side.offsetMin) = (Vector2.zero, new Vector2(Left - 24, 0));
            Grid(missions.Length + (adds ? 1 : 0), "", 100, 178, (card, i) => { if (i < missions.Length) Mission(card, team, missions[i], clock); else Add(card, team); }, 24, 5000, side);

            var sheet = Menus.Sheet(page, null, TopLeft, new Vector2(left, -106), new Vector2(room, page.rect.height - 130));
            var mission = team.Mission;
            if (mission == null)
            {
                Label(Lines(team.AllDone ? $"{MyRoomBook.Word("expeditionComplete")}\n{MyRoomBook.Word("expeditionCompleteDesc")}" : $"{MyRoomBook.Word("expeditionNoMission")}\n{MyRoomBook.Word("expeditionNoMissionDesc")}"), sheet, Center, Vector2.zero, new Vector2(room - 60, 300), 28, TextAnchor.MiddleCenter, Dim).horizontalOverflow = HorizontalWrapMode.Wrap;
                return;
            }
            Theme(sheet, mission.specific, 22, -20);
            Label(TrackOf(mission), sheet, TopLeft, new Vector2(100, -10), new Vector2(room - 130, 50), 30, TextAnchor.MiddleLeft, Ink).Fitted();
            string state = team.State(mission);
            float high = sheet.sizeDelta.y;
            if (team.Waits(mission)) { Crew(sheet, team, mission, room, high); return; }

            bool done = state == "done";
            var (exp, lucci) = team.Payout(mission);
            Label(done ? Lines(MyRoomBook.Word("racingExpeditionSuccess")) : Lines(MyRoomBook.Word("racingExpeditionInProgress")), sheet, TopLeft, new Vector2(30, -80), new Vector2(room - 60, 90), 30, TextAnchor.MiddleCenter, Ink).horizontalOverflow = HorizontalWrapMode.Wrap;
            float cell = (room - 60) / 3;
            for (int i = 0; i < mission.crew.Length && i < 3; i++) Pair(At("Pair", sheet, TopLeft, new Vector2(30 + i * cell, -180), new Vector2(cell - 12, 230)), mission.crew[i].character, mission.crew[i].kart, null);
            Label("奖励  " + Prize(mission, exp, lucci), sheet, TopLeft, new Vector2(30, -424), new Vector2(room - 60, 46), 27, TextAnchor.MiddleCenter, SkyDeep).Fitted();
            if (done)
            {
                Push(sheet, "领取奖励", Bottom, new Vector2(0, 30), new Vector2(360, 90), Look.Main, 36, () => Go(team.Claim(mission)));
                return;
            }
            Gauge(sheet, new Vector2(30, -486), room - 60, team.Done(mission, team.Left(mission)), 18);
            clock.Tell(Label("", sheet, TopLeft, new Vector2(30, -508), new Vector2(room - 60, 44), 28, TextAnchor.MiddleCenter, Ink), () => team.Span(team.Left(mission)));
            Push(sheet, $"缩短时间  {team.View.rules.basic.reduceTimeTokens}", BottomLeft, new Vector2(30, 30), new Vector2(room / 2 - 40, 88), Look.Second, 30, () => Tokens(team, mission, "reduce"));
            Push(sheet, $"立即完成  {team.CompleteCost(mission)}", BottomRight, new Vector2(-30, 30), new Vector2(room / 2 - 40, 88), Look.Main, 30, () => Tokens(team, mission, "complete"));
        }

        static async void Go(Awaitable<bool> what) => await what;

        void Mission(RectTransform card, Expeditions team, ExpeditionMission mission, RoomClock clock)
        {
            string state = team.State(mission);
            bool chosen = mission.slot == team.Selected;
            float wide = card.sizeDelta.x;
            Framed(card, chosen ? Gold : new Color(0.6f, 0.78f, 1), chosen ? new Color(1, 0.98f, 0.86f) : Color.white, chosen ? new Color(1, 0.94f, 0.7f) : new Color(0.89f, 0.93f, 1), 8, chosen ? 4 : 2);
            Clickable(card.GetComponent<Slant>(), () => team.Select(mission.slot));
            if (Content.Known(mission.trackId) is { } track) ItemPicture.ShowCard(card, TopLeft, new Vector2(12, -12), new Vector2(176, 116), track.card);
            Theme(card, mission.specific, 12, -130);
            Label(TrackOf(mission), card, TopLeft, new Vector2(204, -8), new Vector2(wide - 220, 42), 26, TextAnchor.MiddleLeft, Ink).Fitted();
            var (words, color) = state switch
            {
                "running" => ("inProgress", new Color(0.93f, 0.6f, 0.08f)), "done" => ("complete", SkyDeep), "blocked" => ("cannotProgress", new Color(0.5f, 0.55f, 0.65f)), _ => ("beforeStart", new Color(0.3f, 0.62f, 0.15f)),
            };
            var tag = At("State", card, TopLeft, new Vector2(204, -56), new Vector2(110, 36));
            Shape(tag, color, color, 10, 10);
            Label(MyRoomBook.Word(words), tag, Center, Vector2.zero, tag.sizeDelta, 21, TextAnchor.MiddleCenter, Color.white);
            var time = Label(state == "running" ? "" : state == "done" ? "" : mission.hours + "小时", card, TopLeft, new Vector2(330, -54), new Vector2(wide - 340, 40), 25, TextAnchor.MiddleLeft, Dim);
            if (state == "running") clock.Tell(time, () => { if (team.State(mission) == "done") team.Changed(); return team.Span(team.Left(mission)); });
            var (exp, lucci) = team.Payout(mission);
            bool waits = team.Waits(mission);
            Label("奖励  " + Prize(mission, exp, lucci), card, TopLeft, new Vector2(204, -104), new Vector2(wide - (waits ? 390 : 220), 46), 23, TextAnchor.MiddleLeft, SkyDeep).Fitted();
            if (waits) Push(card, $"更换任务 {team.View.rules.basic.changeMissionTokens}", BottomRight, new Vector2(-12, 12), new Vector2(166, 52), Look.Second, 23, () => Tokens(team, mission, "change"));
        }

        void Add(RectTransform card, Expeditions team)
        {
            Round(card, Shade, Shade, 8);
            string words = team.Addable <= 0 ? MyRoomBook.Word("addMissionDesc_3") : team.AnyWaits ? MyRoomBook.Word("addMissionDesc_1") : MyRoomBook.Word("addMissionDesc_2");
            bool offers = team.Addable > 0 && !team.AnyWaits;
            var text = Label(Lines(words.Replace("%d", team.Addable.ToString()), true), card, TopLeft, new Vector2(20, -8), new Vector2(card.sizeDelta.x - 40, offers ? 80 : card.sizeDelta.y - 16), 23, TextAnchor.MiddleCenter, Soft);
            text.horizontalOverflow = HorizontalWrapMode.Wrap;
            if (offers) Push(card, $"添加任务 {team.View.rules.basic.addMissionTokens}", Bottom, new Vector2(0, 10), new Vector2(260, 62), team.View.canAdd ? Look.Main : Look.Off, 26, () => { if (team.View.canAdd) Tokens(team, null, "add"); });
        }

        /// <summary>A driver over a kart.</summary>
        void Pair(RectTransform card, int character, int kart, string kartKey)
        {
            Framed(card, Pale, new Color(0.3f, 0.46f, 0.86f), GroundDeep, 8);
            var size = card.sizeDelta;
            ItemPicture.Show(card, new Vector2(0.5f, 1), new Vector2(0, -6), new Vector2(size.x - 16, size.y * 0.52f - 6), 1, character, "person");
            ItemPicture.Show(card, Bottom, new Vector2(0, 6), new Vector2(size.x - 16, size.y * 0.46f - 6), Server.KartSlot, kart, "kart");
        }

        void Crew(RectTransform sheet, Expeditions team, ExpeditionMission mission, float room, float high)
        {
            var draft = team.DraftOf(mission);
            float cell = (room - 48) / 4, tall = Mathf.Min(330, high - 330);
            for (int i = 0; i < 4; i++)
            {
                int which = i;
                float x = 24 + i * cell;
                bool friend = i == 3;
                var member = friend ? null : draft.members[i];
                bool full = friend ? draft.friend != null : member.Full;
                Label(friend ? "好友" : MyRoomBook.Word("expeditionCrewMember" + (i + 1)), sheet, TopLeft, new Vector2(x, -70), new Vector2(cell - 8, 40), 25, TextAnchor.MiddleCenter, Dim);
                var card = At(friend ? "Friend" : "Member", sheet, TopLeft, new Vector2(x, -112), new Vector2(cell - 8, tall));
                Action pick = friend ? () => PickFriend(team, mission) : () => PickCrew(team, mission, which, draft.members[which].character, draft.members[which].kart, false);
                if (!full)
                {
                    Clickable(Round(card, new Color(0.3f, 0.45f, 0.8f, 0.18f), new Color(0.3f, 0.45f, 0.8f, 0.28f), 8), pick);
                    Label("+", card, Center, Vector2.zero, card.sizeDelta, 80, TextAnchor.MiddleCenter, SkyDeep);
                    continue;
                }
                if (friend)
                {
                    Framed(card, Pale, new Color(0.3f, 0.46f, 0.86f), GroundDeep, 8);
                    ItemPicture.Show(card, Center, new Vector2(0, 10), new Vector2(cell - 24, tall * 0.7f), 1, draft.friend.character, "person");
                    Label(draft.friend.nickname, card, new Vector2(0.5f, 1), new Vector2(0, -4), new Vector2(cell - 20, 36), 23, TextAnchor.MiddleCenter, Color.white).Literal().Fitted().supportRichText = false;
                }
                else Pair(card, member.character.itemId, member.kart.itemId, member.kart.kartKey);
                Clickable(card.GetComponent<Slant>(), pick);
                var off = At("Off", card, TopRight, new Vector2(6, 6), new Vector2(46, 46));
                Clickable(Round(off, Red, Red, 23), () => { if (friend) draft.friend = null; else draft.members[which] = new(); team.Changed(); });
                Label("×", off, Center, new Vector2(0, 2), off.sizeDelta, 38, TextAnchor.MiddleCenter, Color.white);
                string gains = friend ? team.RewardWords(team.ByFriend(mission, draft.friend.specific)) : $"{team.RewardWords(team.ByCharacter(mission, member.character.specific))}\n{team.TimeWords(team.ByKart(mission, member.kart).time)}";
                var note = At("Gains", sheet, TopLeft, new Vector2(x, -116 - tall), new Vector2(cell - 8, 62));
                Round(note, Navy, Navy, 6);
                Label(Lines(gains, true), note, Center, Vector2.zero, note.sizeDelta, 20, TextAnchor.MiddleCenter, Color.white).Fitted();
            }
            var bonus = team.Bonus(mission);
            var sum = At("Sum", sheet, BottomLeft, new Vector2(24, 128), new Vector2(room - 56, 48));
            Round(sum, Navy, Navy, 6);
            Label($"{Lines(team.TimeWords(bonus.time), true)}      {Lines(team.RewardWords(bonus.reward), true)}", sum, Center, Vector2.zero, sum.sizeDelta, 26, TextAnchor.MiddleCenter, Color.white);
            bool any = draft.members.Any(one => one.Full);
            Push(sheet, any ? "全部解除" : "自动填充", BottomLeft, new Vector2(24, 26), new Vector2(room / 2 - 40, 88), Look.Second, 32, () => { if (any) team.Clear(mission); else team.AutoFill(mission); });
            Push(sheet, "探险队出发", BottomRight, new Vector2(-24, 26), new Vector2(room / 2 - 40, 88), team.Departs(mission) ? Look.Main : Look.Off, 32, () => { if (team.Departs(mission)) Go(team.Start(mission)); });
        }

        /// <summary>A driver, then a kart, for one of the three places.</summary>
        void PickCrew(Expeditions team, ExpeditionMission mission, int member, ExpeditionCharacter rider, ExpeditionKart kart, bool karts)
        {
            Begin("选择探险队编队", () => ShowExpedition(team));
            var (takenRiders, takenKarts) = team.Taken(mission, member);
            void To(ExpeditionCharacter one, ExpeditionKart other, bool side) => PickCrew(team, mission, member, one, other, side);
            menus.Sidebar(new[] { ("rider", "角色"), ("kart", "卡丁车") }, karts ? "kart" : "rider", id => To(rider, kart, id == "kart"));
            Label("根据角色的属性、车辆的部件与车辆强化，探险队的增益效果将会有所差异。", page, TopLeft, new Vector2(Inner, -96), new Vector2(page.rect.width - Inner - 280, 54), 22, TextAnchor.MiddleLeft, Soft).Fitted();
            bool both = rider != null && kart != null;
            Push(page, "确定", TopRight, new Vector2(-24, -92), new Vector2(210, 62), both ? Look.Main : Look.Off, 30, () => { if (!both) return; team.DraftOf(mission).members[member] = new() { character = rider, kart = kart }; ShowExpedition(team); });
            int count = karts ? team.Karts.Length : team.Crew.characters.Length;
            Grid(count, MyRoomBook.Word(karts ? "noAvailableKarts" : "noAvailableCharacters"), 164, 262, (card, i) =>
            {
                var one = karts ? null : team.Crew.characters[i];
                var other = karts ? team.Karts[i] : null;
                bool taken = karts ? takenKarts.Contains(other.Id) : takenRiders.Contains(one.itemId), on = karts ? kart?.Id == other.Id : rider?.itemId == one.itemId;
                string bonus = karts ? team.TimeWords(team.ByKart(mission, other).time) : team.RewardWords(team.ByCharacter(mission, one.specific));
                Choice(card, karts ? Server.KartSlot : 1, karts ? other.itemId : one.itemId, karts ? Called(Server.KartSlot, other.itemId, other.kartKey) : Called(1, one.itemId), karts ? other.specific : one.specific, bonus, on, taken,
                    () => Again(() => { if (karts) To(rider, other, true); else To(one, kart, kart == null); }));
                if (karts && other.level > 0) Tag(card, "+" + other.level);
            });
        }

        void PickFriend(Expeditions team, ExpeditionMission mission)
        {
            Begin("选择探险队好友", () => ShowExpedition(team));
            Label("赛车探险队好友加成值及新好友列表将在每天06:00更新。", page, TopLeft, new Vector2(Left, -96), new Vector2(page.rect.width - 2 * Left, 54), 22, TextAnchor.MiddleLeft, Soft);
            var draft = team.DraftOf(mission);
            Grid(team.Crew.friends.Length, MyRoomBook.Word("noAvailableFriends"), 164, 262, (card, i) =>
            {
                var one = team.Crew.friends[i];
                Choice(card, 1, one.character, one.nickname, one.specific, team.RewardWords(team.ByFriend(mission, one.specific)), draft.friend == one, one.usedToday, () => { draft.friend = one; ShowExpedition(team); });
            }, Left);
        }

        void Choice(RectTransform card, int category, int id, string name, int specific, string bonus, bool on, bool taken, Action pressed)
        {
            Clickable(Body(card, on ? Gold : Pale, new Color(0.26f, 0.5f, 0.95f)), () => { if (!taken) pressed(); });
            Label(name, card, new Vector2(0.5f, 1), new Vector2(0, -3), new Vector2(card.sizeDelta.x - 18, 40), 24, TextAnchor.MiddleCenter, Color.white).Fitted().supportRichText = false;
            ItemPicture.Show(card, new Vector2(0.5f, 1), new Vector2(0, -50), new Vector2(card.sizeDelta.x - 24, card.sizeDelta.y - 96), category, id, category == Server.KartSlot ? "kart" : "person");
            Theme(card, specific, 6, -50);
            Label(Lines(bonus, true), card, Bottom, new Vector2(0, 4), new Vector2(card.sizeDelta.x - 16, 36), 22, TextAnchor.MiddleCenter, Color.white).Fitted();
            if (on) InUse(card);
            if (taken) Shape(Stretch("Taken", card), new Color(0.08f, 0.11f, 0.17f, 0.6f), new Color(0.08f, 0.11f, 0.17f, 0.6f));
        }

        void Tokens(Expeditions team, ExpeditionMission mission, string action)
        {
            bool reduce = action == "reduce", timed = reduce || action == "complete";
            var (words, count) = team.Tokens(action, mission);
            var card = Window("使用探险币", Over(shade, shade, false), new Vector2(820, 560));
            var text = Label(Lines(words, true), card, TopLeft, new Vector2(40, -90), new Vector2(740, 100), 28, TextAnchor.MiddleCenter, Ink);
            text.horizontalOverflow = HorizontalWrapMode.Wrap;
            var live = Stretch("Live", card);
            int Cost() => reduce ? count * team.View.rules.basic.reduceTimeTokens : count;
            var clock = card.gameObject.AddComponent<RoomClock>();
            void Show()
            {
                foreach (Transform old in live) UnityEngine.Object.Destroy(old.gameObject);
                clock.Forget();
                if (timed) clock.Tell(Label("", live, TopLeft, new Vector2(40, -196), new Vector2(740, 44), 26, TextAnchor.MiddleCenter, SkyDeep), () =>
                {
                    long left = team.Left(mission);
                    return $"{team.Span(left)}  →  {team.Span(reduce ? Math.Max(0, left - count * team.Unit) : 0)}";
                });
                Label("使用数量", live, TopLeft, new Vector2(140, -256), new Vector2(200, 70), 28, TextAnchor.MiddleLeft, Dim);
                Label(Cost().ToString(), live, new Vector2(0.5f, 1), new Vector2(110, -256), new Vector2(120, 70), 40, TextAnchor.MiddleCenter, Ink);
                int most = reduce ? Mathf.Max(1, team.Steps(mission)) : 0;
                if (reduce)
                {
                    Push(live, "−", new Vector2(0.5f, 1), new Vector2(0, -256), new Vector2(80, 70), count > 1 ? Look.Second : Look.Off, 40, () => { count = Mathf.Max(1, count - 1); Show(); });
                    Push(live, "+", new Vector2(0.5f, 1), new Vector2(220, -256), new Vector2(80, 70), count < most ? Look.Second : Look.Off, 40, () => { count = Mathf.Min(most, count + 1); Show(); });
                }
                Label($"持有数量 {team.View.tokens}      剩余数量 {team.View.tokens - Cost()}", live, TopLeft, new Vector2(40, -346), new Vector2(740, 44), 26, TextAnchor.MiddleCenter, Ink);
            }
            Show();
            Push(card, "使用", BottomRight, new Vector2(-60, 30), new Vector2(310, 88), Look.Main, 36, () => { Close(); Go(team.Spend(action, mission?.slot ?? 0, count, Cost())); });
            Push(card, "取消", BottomLeft, new Vector2(60, 30), new Vector2(310, 88), Look.Second, 36, Close);
        }
    }

    /// <summary>Words that change with the time, once a second.</summary>
    sealed class RoomClock : MonoBehaviour
    {
        readonly List<(Text text, Func<string> words)> all = new();
        float next;

        public void Tell(Text text, Func<string> words) { all.Add((text, words)); next = 0; }
        public void Forget() => all.Clear();

        void Update()
        {
            if (Time.unscaledTime < next) return;
            next = Time.unscaledTime + 1;
            foreach (var (text, words) in all.ToArray()) if (text) text.text = words();
        }
    }
}
