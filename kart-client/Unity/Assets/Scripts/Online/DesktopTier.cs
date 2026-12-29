using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>The 等级赛 in the web client's look (multiplayer/tier-windows.ts): the season in the place of the list of rooms, the queue, the tracks to practise on, and the original's windows of ranks, rewards and the result.</summary>
    sealed partial class DesktopPages
    {
        const float TierLeft = 422, TierRight = 1544, TierMiddle = 983;
        const int Whitest = 0xffffff, TierPale = 0xdbeaff, TierSky = 0xa6efff;

#pragma warning disable 0649
        sealed class TierBook { public Dictionary<string, WebNode> trees; public Dictionary<string, JArray[]> frames; }
#pragma warning restore 0649
        static TierBook tierBook;
        static WebNode TierTree(string name)
        {
            if (tierBook == null)
            {
                tierBook = JsonConvert.DeserializeObject<TierBook>(File.ReadAllText(WebUi.PathOf("garage/tier/tier.json")));
                foreach (var (frame, states) in tierBook.frames) Garage.Book.frames.TryAdd(frame, states);
            }
            return tierBook.trees[name];
        }

        Easel tierBoard;

        /// <summary>F5.</summary>
        void TierKey()
        {
            if (tier.Matching || tier.busy || tier.pool != null) return;
            if (tier.view?.board.eligible == true) ClaimTier(); else if (tier.view?.board.open == true) JoinTier(); else ReadTier();
        }

        private protected override void DrawTier()
        {
            tierBoard = Easel.On(live, "Tier", PaintTier, false, 0, 0, 1600, 834).Now();
            // The bar below answers nothing while a match is looked for.
            if (TierBlocked) WebUi.Fill(live, 0, 834, 1600, 66, Color.clear, true);
            if (TierBlocked) WebUi.Fill(live, 0, 0, 1600, 834, Color.clear, true).transform.SetSiblingIndex(tierBoard.transform.GetSiblingIndex());
        }

        static float RowY(int row) => RowTop + row * RowStep;
        static void Band(Easel b, int first, int count = 1) => b.Fill(TierLeft, RowY(first), TierRight - TierLeft, 44 + (count - 1) * RowStep, 0xffffff, 0.07f);
        static void Heads(Easel b, params (string text, float x, float width)[] titles)
        {
            b.Fill(TierLeft, 204, TierRight - TierLeft, 32, 0x0c2052, 0.72f);
            for (int i = 0; i < titles.Length; i++)
            {
                b.Mid(titles[i].text, titles[i].x + titles[i].width / 2, 220, 16, 0xe2ecff, alpha: 0.92f);
                if (i > 0) b.Fill(titles[i].x, 212, 1, 16, 0xaac4f0, 0.4f);
            }
        }

        static void Soft(Easel b, string text, float x, float y, int px, int color, int align = 0, float alpha = 0.88f)
        {
            if (color != TierPale) alpha = 1;
            float left = align < 0 ? x : align == 0 ? x - 400 : x - 900, wide = align == 0 ? 800 : 900;
            foreach (var (dx, dy, dark) in new[] { (0f, 2.4f, 0.16f), (1.2f, 1, 0.13f), (-1.2f, 1, 0.13f), (0, 1, 0.2f) }) b.Say(text, left + dx, y - 20 + dy + px * 0.056f, wide, 40, px, 0x000c28, align, alpha: dark);
            b.Say(text, left, y - 20 + px * 0.056f, wide, 40, px, color, align, alpha: alpha);
        }

        void LobbyButton(Easel b, string name, string text, float x, float width, Action pressed)
        {
            bool off = tier.busy;
            int state = b.StateOf(name, off);
            var (texture, at) = ("tier-button-" + (state == 1 ? "over" : state == 2 ? "down" : off ? "off" : "up"), new Vector2(x - 2, 746));
            b.Draw(Plain(texture, (int)width + 4, 82, state, off), at.x, at.y, width + 4, 82);
            b.Mid(text, x + width / 2, 787, 18, 0x3b4a66, alpha: off ? 0.5f : 1);
            b.Press(name, x, 748, width, 78, pressed, off);
        }

        static readonly Dictionary<(int, int), Texture2D> plains = new();
        /// <summary>The list's button without a sign: a round corner of 4 and a line about it.</summary>
        static Texture2D Plain(string name, int width, int height, int state, bool off)
        {
            if (plains.TryGetValue((width, off ? 3 : state), out var known) && known) return known;
            const int Fine = 4;
            var fill = WebUi.Hex(state == 2 ? 0xdfe8f6 : state == 1 ? 0xffffff : 0xf6f9fd, state is 1 or 2 ? 1 : 0.95f);
            var line = state == 1 ? WebUi.Hex(0x2a9df4) : WebUi.Hex(0xaabede, 0.9f);
            float half = state == 1 ? 1 : 0.5f;
            var picture = new Texture2D(width, height, TextureFormat.RGBA32, false) { name = name, wrapMode = TextureWrapMode.Clamp };
            var all = new Color[width * height];
            for (int y = 0; y < height; y++) for (int x = 0; x < width; x++)
            {
                Color sum = Color.clear;
                for (int i = 0; i < Fine * Fine; i++)
                {
                    float px = x + (i % Fine + 0.5f) / Fine, py = y + (i / Fine + 0.5f) / Fine;
                    var from = new Vector2(Mathf.Abs(px - width / 2f) - (width / 2f - 6), Mathf.Abs(py - height / 2f) - (height / 2f - 6));
                    float away = Vector2.Max(from, Vector2.zero).magnitude + Mathf.Min(Mathf.Max(from.x, from.y), 0) - 4;
                    var one = Mathf.Abs(away) <= half ? line : away < 0 ? fill : Color.clear;
                    sum += new Color(one.r * one.a, one.g * one.a, one.b * one.a, one.a);
                }
                sum /= Fine * Fine;
                all[y * width + x] = sum.a > 0 ? new Color(sum.r / sum.a, sum.g / sum.a, sum.b / sum.a, sum.a) : fill;
            }
            picture.SetPixels(all);
            picture.Apply(false, true);
            return plains[(width, off ? 3 : state)] = picture;
        }

        void MainButton(Easel b, string text, string key, bool off, Action pressed)
        {
            int state = b.StateOf(text, off);
            b.Draw(WebUi.Picture($"ui/room-quick-{(state == 2 ? "down" : state == 1 ? "over" : "up")}"), 1248, 746, 314, 82, alpha: off ? 0.55f : 1);
            Soft(b, text, 1336, 787, 28, Whitest, -1);
            b.Mid(key, 1514, 788, 17, Whitest);
            b.Press(text, 1250, 748, 310, 78, pressed, off);
        }

        void PaintTier(Easel b)
        {
            if (tier.view is not { } view) return;
            var season = TierRules.Of(view.board.id);
            var score = view.board.score;
            if (tier.Matching) { PaintQueue(b, view); return; }
            bool end = view.board.now >= season.until;
            b.Upto(end ? "赛季已结束" : view.board.open ? "开放中" : "暂未开放", TierRight, 174, 18, view.board.open ? TierSky : TierPale, alpha: view.board.open ? 1 : 0.88f);
            if (tier.pool is { } level) { PaintPool(b, level); return; }

            Standing(b, view, "我的等级", "赛季成绩", "赛季排名");
            float x = TierRight - 215;
            Soft(b, end ? "最终排名" : "预计排名", x, RowTop + 64, 20, TierPale);
            Soft(b, score.rank > 0 ? "#" + score.rank : "—", x, RowTop + 112, 42, Whitest);
            Soft(b, score.rank > 0 ? $"前 {view.Percent}%" : "暂无排名", x, RowTop + 172, 20, TierPale);

            Band(b, 5, 3);
            var prizes = TierRules.Prizes(view);
            for (int i = 0; i < prizes.Length; i++)
            {
                float middle = TierLeft + (TierRight - TierLeft) * (i + 0.5f) / 3, top = RowY(5);
                var goods = view.Goods(prizes[i].stock);
                Soft(b, prizes[i].label, middle, top + 24, 17, TierPale);
                Soft(b, prizes[i].level is { } one ? TierRules.Label(one.grade) : "—", middle, top + 58, 21, Whitest);
                float step = Mathf.Min(80, 335f / Mathf.Max(goods.Length, 1));
                for (int j = 0; j < goods.Length; j++)
                {
                    float at = middle + (j - (goods.Length - 1) / 2f) * step;
                    Present(b, goods[j], at - 32, top + 76, 64, 54);
                    if (goods[j].count > 1) Soft(b, "×" + goods[j].count, at + 18, top + 120, 14, Whitest);
                }
            }
            Band(b, 8);
            b.From($"赛季时间    {TierRules.Period(season)}", TierLeft + 24, RowY(8) + 22, 17, Whitest);
            b.Upto($"每日开放    {season.dailyHour}:00 ~ 23:59", TierRight - 24, RowY(8) + 22, 17, TierPale, alpha: 0.88f);
            Band(b, 9);
            b.From($"奖励领取时间    {TierRules.China(season.reward.from)} ~ {TierRules.China(season.reward.until - 1)}", TierLeft + 24, RowY(9) + 22, 17, Whitest);
            if (HasOtherSeason)
            {
                b.Upto(OtherSeasonName + " »", TierRight - 24, RowY(9) + 22, 18, b.StateOf("切换赛季", tier.busy) == 1 ? Whitest : 0xcce6ff);
                b.Press("切换赛季", TierRight - 204, RowY(9), 180, 44, OtherSeason, tier.busy);
            }
            var controls = new (string, Action)[] { ("前100名", ShowTierRanks), ("赛道练习", () => Pool(TierRules.TrackLevel(score.mp))), ("我的道具", () => Change(OpenInventory)), ("等级赛奖励一览", ShowTierPrizes) };
            for (int i = 0; i < controls.Length; i++) LobbyButton(b, controls[i].Item1, controls[i].Item1, TierLeft + i * 181, 169, controls[i].Item2);
            MainButton(b, view.board.eligible ? "领取奖励" : "开始匹配", "F5", tier.busy || !view.board.open && !view.board.eligible, view.board.eligible ? ClaimTier : JoinTier);
        }

        static void Standing(Easel b, TierView view, string first, string second, string third)
        {
            const float Width = 346, Middle = TierLeft + Width / 2;
            Heads(b, (first, TierLeft, Width), (second, TierLeft + Width, Width), (third, TierLeft + 2 * Width, TierRight - TierLeft - 2 * Width));
            Band(b, 0, 5);
            var (grade, title, value) = TierRules.Placement(view.board.score);
            var me = view.board.score;
            if (grade > 0) b.Fit(Garage.Art($"tier/big{TierRules.Class(grade)}{TierRules.Step(grade)}"), Middle - 61, RowTop + 12, 122, 124, 9);
            else if (me.games == 0) b.Fit(Garage.Art("tier/none"), Middle - 98, RowTop + 59, 196, 60, 9);
            else Soft(b, title, Middle, RowTop + 86, 31, Whitest);
            Soft(b, grade > 0 ? title : "定级赛", Middle, RowTop + 153, 22, TierPale);
            Soft(b, value, Middle, RowTop + 194, 31, Whitest);
            var rows = new[] { ("参赛次数", me.games.ToString()), ("完赛次数", me.finishes.ToString()), ("胜利次数", me.wins.ToString()), ("最高分数", me.peak > 0 ? me.peak + " MP" : "—") };
            for (int i = 0; i < rows.Length; i++)
            {
                b.From(rows[i].Item1, TierMiddle - 171, RowTop + 41 + i * 52, 18, TierPale, alpha: 0.88f);
                b.Upto(b.Short(rows[i].Item2, 23, 122), TierMiddle + 72, RowTop + 41 + i * 52, 23, Whitest);
            }
        }

        void PaintQueue(Easel b, TierView view)
        {
            Standing(b, view, "我的等级", "赛季成绩", "匹配人数");
            float x = TierRight - 215, top = RowY(5);
            Soft(b, mode.title, x, RowTop + 58, 19, TierPale);
            Soft(b, tier.recovering ? "…" : $"{InQueue} / 8", x, RowTop + 112, 40, Whitest);
            Soft(b, "随机赛道", x, RowTop + 176, 18, TierPale);
            Band(b, 5, 5);
            Soft(b, tier.recovering ? "正在恢复匹配状态…" : "正在匹配", TierMiddle, top + 87, 30, Whitest);
            Soft(b, Waited, TierMiddle, top + 151, 32, TierSky);
            MainButton(b, "取消匹配", "Esc", tier.busy, CancelTier);
        }

        void Present(Easel b, TierGoods goods, float x, float y, float width, float height)
        {
            if (WebUi.Has($"garage/tier/goods_{goods.category}_{goods.itemId}")) b.Fit(Garage.Art($"tier/goods_{goods.category}_{goods.itemId}"), x, y, width, height, 1.8f);
            else if (!b.Thing(goods.category, goods.itemId, x, y, width, height)) b.Sign(goods.category, goods.itemId, x, y, width, height, 1);
        }

        // ---- the tracks to practise on

        static readonly Dictionary<int, Texture2D> tierCards = new();
        static Texture2D TierCard(int card) => tierCards.TryGetValue(card, out var known) && known ? known : tierCards[card] = ItemPicture.Card(card);

        void Pool(int? level)
        {
            foreach (var card in tierCards.Values) if (card) UnityEngine.Object.Destroy(card);
            tierCards.Clear();
            (tier.pool, tier.top) = (level, 0);
            tierBoard.Again();
        }

        void PaintPool(Easel b, int level)
        {
            LobbyButton(b, "返回", "返回", TierLeft, 144, () => Pool(null));
            float wide = (TierRight - TierLeft) / TierRules.Classes.Length;
            Heads(b, TierRules.Classes.Select((name, i) => (name, TierLeft + i * wide, wide)).ToArray());
            for (int i = 0; i < TierRules.Classes.Length; i++)
            {
                int own = i;
                string name = TierRules.Classes[i];
                if (level == i || b.StateOf(name) is 1 or 2)
                {
                    b.Fill(TierLeft + i * wide, 204, wide, 32, level == i ? 0x218cef : 0xffffff, level == i ? 1 : 0.18f);
                    Soft(b, name, TierLeft + (i + 0.5f) * wide, 220, 16, Whitest);
                }
                b.Press(name, TierLeft + i * wide, 204, wide, 32, () => Pool(own));
            }
            var ids = TierRules.Tracks(mode.gameplay, level);
            int most = Mathf.Max(0, (ids.Length + 3) / 4 - 2);
            Band(b, 0);
            Soft(b, $"赛道练习   ·   {ids.Length}", TierMiddle, RowTop + 22, 19, Whitest);
            Band(b, 1, 9);
            void Go(int top) { tier.top = Mathf.Clamp(top, 0, most); b.Again(); }
            b.wheel = (_, by) => { if (tier.pool != null) Go(tier.top + by); };
            if (most > 0) b.Bar("Bar", TierRight + 3, RowY(1), 16, 44 + 8 * RowStep, (ids.Length + 3) / 4, 2, tier.top, Go);
            for (int i = 0; i < 8 && 4 * tier.top + i < ids.Length; i++)
            {
                string id = ids[4 * tier.top + i];
                var known = Content.Known(id);
                float x = TierMiddle - 540 + 19 + i % 4 * 270, y = RowY(1) + 36 + i / 4 * 197;
                bool over = b.Near("Track " + id);
                b.Tree(TierTree("track"), new Easel.Hooks
                {
                    reckoned = true,
                    visible = (name, _) => name == "tracklist_over" ? over : name == "tracklist_press" ? false : null,
                    label = name => name == "trackName" ? known?.title ?? id : null,
                    draw = (name, node, at) =>
                    {
                        if (name != "difficultyChar") return false;
                        for (int j = 0; j < 5; j++) b.Art(node.picture, at.x + j * node.font[0], at.y, node.font[0], node.font[1], new Rect(node.letters.IndexOf(j < (known?.difficulty ?? 0) ? '1' : '0') * node.font[0], 0, node.font[0], node.font[1]));
                        return true;
                    },
                    after = (name, _) =>
                    {
                        if (name != "thumb" || known == null) return;
                        if (TierCard(known.card) is { } card) b.Draw(card, x + 6, y + 25, 222, 109);
                        if (Array.FindIndex(Solo.Data.themes, theme => theme.id == known.theme) is >= 0 and var icon) b.Fit(WebUi.Picture("solo/picker-icon" + icon), x + 8, y + 102, 32, 32, 9);
                        if (id.EndsWith("_rvs", StringComparison.OrdinalIgnoreCase)) b.Fit(Garage.Art("tier/reverse"), x + 184, y + 96, 38, 38, 9);
                    },
                }, x, y);
                b.Press("Track " + id, x, y, 232, 168, () => PractiseTier(id), known == null);
            }
        }

        // ---- the original's windows

        private protected override void ShowTierPrizes()
        {
            var view = tier.view;
            var (levels, ranks) = (view.Table.levels, view.Table.ranks);
            TierGoods[] Goods(int i, bool reach) => view.Goods(reach ? levels[i].reach : levels[i].stock);
            string Many(TierGoods one) => one.count + "个";
            string places = string.Join("|", ranks.Select(place => $"前{place.rank}名  {TierRules.Words(view.Goods(place.stock))}"));
            TierWindow("TierRewards", "rewards", (b, close) => new Easel.Hooks
            {
                reckoned = true,
                label = name =>
                {
                    if (name is "achieveReward" or "resultReward") { var first = Goods(0, name == "achieveReward")[0]; return $"{GameLanguage.Translate(first.name)} ({GameLanguage.Translate(Many(first))})"; }
                    var found = System.Text.RegularExpressions.Regex.Match(name, @"^(achieveReward|reward)Num(\d+)$");
                    return found.Success ? Many(Goods(int.Parse(found.Groups[2].Value), found.Groups[1].Value == "achieveReward")[0]) : null;
                },
                visible = (name, _) => System.Text.RegularExpressions.Regex.Match(name, @"^reward(Small)?(\d+)$") is { Success: true } found ? Goods(int.Parse(found.Groups[2].Value), false).Length == (found.Groups[1].Success ? 3 : 2) : null,
                draw = (name, node, at) =>
                {
                    if (name.StartsWith("itembg")) { int i = int.Parse(name[6..]); Present(b, Goods(5 * (i % 6), i < 6)[0], at.x, at.y, at.width, at.height); return true; }
                    if (System.Text.RegularExpressions.Regex.Match(name, @"^reward(\d+)(?:_(\d))?$") is { Success: true } extra)
                    {
                        var item = Goods(int.Parse(extra.Groups[1].Value), false).ElementAtOrDefault((extra.Groups[2].Success ? int.Parse(extra.Groups[2].Value) : 0) + 1);
                        if (item != null) b.Tree(node, new Easel.Hooks
                        {
                            reckoned = true,
                            visible = (_, _) => true, after = (child, place) => { if (child == name) Present(b, item, place.x, place.y, place.width, place.height); },
                            label = child => child == "itemName" ? $"{GameLanguage.Translate(item.name)}|{GameLanguage.Translate(Many(item))}" : null,
                        });
                        return true;
                    }
                    if (name == "resultRewardInfo") b.Press("Places", at.x, at.y, at.width, at.height, null).title = places;
                    return false;
                },
            });
        }

        private protected override void ShowTierResult()
        {
            var view = tier.view;
            var score = view.board.score;
            bool speed = mode.gameplay == "tierSpeed";
            int peak = TierRules.Grade(score.peak), grade = TierRules.Grade(score.mp);
            var gifts = TierRules.Won(view);
            var words = TierTree("result").strings ?? new Dictionary<string, string>();
            string Word(string key) => words.TryGetValue(key, out string text) ? text : "";
            string Detail(int of) => Word($"grade_{TierRules.Class(of)}").Replace("%d", TierRules.Step(of)) is { Length: > 0 } told ? told : TierRules.Label(of);
            string guide = Word("guideText");
            foreach (string said in new[] { server.Me.account.nickname, speed ? "竞速" : "道具" }) if (guide.IndexOf("%s", StringComparison.Ordinal) is var at && at >= 0) guide = guide.Remove(at, 2).Insert(at, said);
            TierWindow("TierResult", "result", (b, close) => new Easel.Hooks
            {
                reckoned = true,
                visible = (name, _) => name is "speedIcon" or "itemIcon" ? name == "speedIcon" == speed : name is "guideText" or "guideTextDefault" ? name == "guideText" : null,
                label = name => name switch
                {
                    "caption" => Word(speed ? "tierMatchingRewardSpeed" : "tierMatchingRewardItem"), "guideText" => guide, "gradeDetail" => Detail(grade), "higestDetail" => Detail(peak),
                    "curMp" => "分数" + score.mp, "highestMp" => "分数" + score.peak, "curRank" => $"{score.rank}名|(前{view.Percent}%)", _ => null,
                },
                button = name => name == "ok" ? (close, false, false, "确定") : null,
                picture = name => name is "gradeIcon" or "higestIcon" ? $"tier/grade_{TierRules.Class(name == "gradeIcon" ? grade : peak)}" : null,
                draw = (name, node, at) =>
                {
                    if (name is "gradeNum" or "higestNum") { Figures(b, node, TierRules.Step(name == "gradeNum" ? grade : peak)); return true; }
                    if (name != "rewardBox") return false;
                    float left = -(gifts.Length - 1) * 59 / 2f;
                    for (int i = 0; i < Mathf.Min(gifts.Length, node.parts.Length); i++)
                    {
                        var (item, own) = (gifts[i], "reward" + i);
                        b.Tree(node.parts.First(part => part.name == own), new Easel.Hooks
                        {
                            reckoned = true,
                            visible = (_, _) => true, after = (child, place) => { if (child == own) Present(b, item, place.x, place.y, place.width, place.height); },
                            label = child => child.StartsWith("rewardNum") ? item.count.ToString() : null,
                        }, left);
                    }
                    return true;
                },
            });
        }

        static void Figures(Easel b, WebNode node, string text)
        {
            for (int i = 0; i < text.Length; i++) b.Art(node.picture, node.at[0] + i * node.font[0], node.at[1], node.font[0], node.font[1], new Rect(node.letters.IndexOf(text[i]) * node.font[0], 0, node.font[0], node.font[1]));
        }

        (Easel board, RectTransform over) TierWindow(string name, string tree, Func<Easel, Action, Easel.Hooks> hooks, bool closes = true)
        {
            var node = TierTree(tree);
            var over = OpenWindow(Shut);
            WebUi.Fill(over, 0, 0, 1600, 900, new Color(0, 0, 0, 0.392f), true);
            return (Easel.On(over, name, b =>
            {
                var own = hooks(b, Shut);
                var more = own.button;
                own.button = control => control == "cancelButton" ? (Shut, false, false, "关闭") : more?.Invoke(control);
                b.Tree(node, own);
            }).Now(), over);
        }

        /// <summary>A notice over the ranks, which stay.</summary>
        async void Told(string title, string words) { Spare(); await Message(title, words); }

        private protected override void ShowTierRanks()
        {
            int sheet = 0;
            string sought = "";
            InputField field = null;
            Easel board = null;
            (board, _) = TierWindow("TierRanks", "ranks", (b, close) =>
            {
                var view = tier.view;
                var me = view.board.score;
                int own = TierRules.Grade(me.mp);
                bool speed = mode.gameplay == "tierSpeed", placed = me.peak > 0;
                var rows = view.board.rows.Where(row => sought == "" || row.name.ToLowerInvariant().Contains(sought)).ToArray();
                int pages = Mathf.Max(1, (rows.Length + 9) / 10);
                sheet = Mathf.Clamp(sheet, 0, pages - 1);
                void Step(int by) { sheet = Mathf.Clamp(sheet + by, 0, pages - 1); b.Again(); }
                b.wheel = (_, by) => Step(by);
                void To(string gameplay)
                {
                    if (tier.busy) return;
                    mode = RoomModes.Of(gameplay);
                    EnterOtherTier(() => { if (board) { sheet = 0; field.text = ""; board.Again(); } });
                }
                return new Easel.Hooks
                {
                    reckoned = true,
                    label = name => name switch
                    {
                        "seasonText" => TierRules.Period(TierRules.Of(view.board.id)), "grade" => placed ? TierRules.Label(own) : "-", "mp" => placed ? me.mp.ToString() : "-",
                        "rank" => me.rank > 0 ? $"{me.rank}名|前 {view.Percent}%" : "-名|前 -%", "page" => $"{sheet + 1} / {pages}", _ => null,
                    },
                    visible = (name, node) => node.kind == "TabPage" ? name == "speedPage" == speed : name == "helpText" ? sought == "" && !(field && field.isFocused) : name is "gradeIcon" or "gradeNum" ? placed : null,
                    picture = name => name == "gradeIcon" ? $"tier/grade_{TierRules.Class(own)}" : null,
                    button = name => name switch
                    {
                        "leftButton" => (() => Step(-1), sheet == 0, false, "上一页"), "rightButton" => (() => Step(1), sheet >= pages - 1, false, "下一页"),
                        "speedPage" => (() => To("tierSpeed"), tier.busy, speed, "竞速"), "itemPage" => (() => To("tierItem"), tier.busy, !speed, "道具"), _ => null,
                    },
                    draw = (name, node, at) =>
                    {
                        if (name is "speedPage" or "itemPage" && node.kind == "TabPage") return true;
                        if (name == "ridEdit") return true;
                        if (name == "gradeNum") { if (placed) Figures(b, node, TierRules.Step(own)); return true; }
                        if (!System.Text.RegularExpressions.Regex.IsMatch(name, @"^ranking\d$")) return false;
                        int i = int.Parse(name[7..]);
                        if (sheet * 10 + i < rows.Length) Row(b, node, rows[sheet * 10 + i], Array.IndexOf(view.board.rows, rows[sheet * 10 + i]) + 1);
                        else if (rows.Length == 0 && i == 0) b.Rich(sought != "" ? "未找到该车手" : TierTree("ranks").strings["rankListEmpty"], at.x, at.y, at.width, at.height, 16, 0x546481, -1, true);
                        return true;
                    },
                };
            });
            var edit = Find(TierTree("ranks"), "ridEdit");
            field = WebUi.Type(board.transform, "请输入车手名称", edit.at[0], edit.at[1], edit.at[2], edit.at[3], 16, 0xffffff, limit: 24);
            field.onValueChanged.AddListener(text => { sought = text.Trim().ToLowerInvariant(); sheet = 0; board.Again(); });
            board.beat = 0.25f;  // the hint goes when one types

            void Row(Easel b, WebNode node, TierRider rider, int rank)
            {
                int grade = TierRules.Grade(rider.mp);
                string kart = rider.kart > 0 ? Content.Kart(rider.kart)?.title ?? "-" : "-", club = string.IsNullOrEmpty(rider.club) ? "-" : rider.club;
                foreach (var part in node.parts) b.Tree(part, new Easel.Hooks
                {
                    reckoned = true,
                    visible = (name, _) => name == "rank_bg" ? rank <= 3 : name == "kartInfoButton" ? rider.kart > 0 : null,
                    picture = name => name == "rank_bg" ? $"tier/grade_popup_top100_grade{rank}" : null,
                    label = name => name switch { "ranking" => rank.ToString(), "rid" => rider.name, "gradeName" => TierRules.Label(grade), "mpNum" => rider.mp.ToString(), "kartName" => b.Short(kart, 16, 190), "clubName" => b.Short(club, 16, 200), _ => null },
                    draw = (name, _, at) =>
                    {
                        if (name == "icon") { b.Fit(Garage.Art($"tier/grade_{TierRules.Class(grade)}"), at.x, at.y, at.width, at.height, 9); return true; }
                        if (name == "clubIcon" && club != "-") foreach (string mark in new[] { $"clubMark_{rider.mark}_s", $"clubFrame_{rider.frame}_s" }) if (Garage.Art("tier/" + mark) is { } picture) b.Draw(picture, at.x, at.y, at.width, at.height);
                        if (name == "kartName") b.Press("Kart " + rank, at.x, at.y, 190, at.height, null).title = kart;
                        return name == "clubIcon";
                    },
                    button = name => name switch
                    {
                        "infoButton" => (() => Quietly(async () =>
                        {
                            RiderCard card;
                            try { card = await server.Rider(rider.name); }
                            catch (ServerException refused) when (!refused.EndsLogin) { Told("车手信息", SocialBook.Refusal(refused)); return; }
                            Spare();
                            ShowRider(card);
                        }), tier.busy, false, "车手信息 " + rider.name),
                        "kartInfoButton" => (() => Told("赛车信息", TierRules.RiderKart(rider.name, kart)), tier.busy, false, "赛车信息 " + rider.name), _ => null,
                    },
                });
            }
        }

        static WebNode Find(WebNode node, string name) => node.name == name ? node : node.parts?.Select(part => Find(part, name)).FirstOrDefault(found => found != null);

        /// <summary>The other of the two races in the window of the ranks; the board of the first stays until the new one is there.</summary>
        async void EnterOtherTier(Action done)
        {
            var shown = tier.view;
            EnterTier();
            tier.view ??= shown;
            Fresh();
            while (tier.busy) await Awaitable.NextFrameAsync();
            done();
        }
    }

    public sealed partial class Server
    {
        internal async Awaitable<TierView> Tier(int season) => JsonConvert.DeserializeObject<TierView>(await Ask($"/api/tier?season={season}")) ?? throw new ServerException("INVALID_RESPONSE");
        internal async Awaitable ClaimTier(int season) => await Ask("/api/tier/claim", $"{{\"season\":{season}}}");
    }
}
