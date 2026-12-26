using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    sealed partial class DesktopPages
    {
        ContestWindow contest;

        /// <summary>竞争排位赛 opens over the page; `slot` is the track of the week that is chosen, `told` what there is to say about the last race.</summary>
        void OpenContest() => OpenContest(0, null);

        void OpenContest(int slot, string told) => Run(async () =>
        {
            if (!server.LoggedIn) { Tell("请登录后参加竞争排位赛"); return; }
            var under = page;
            ContestView view;
            try { view = await server.Contest(); }
            catch (ServerException refused) when (!refused.EndsLogin) { Tell("竞争排位赛载入失败，请稍后再试。"); return; }
            if (page != under) return;
            contest = new ContestWindow(this, view, slot);
            if (told != null) Tell(told);
        });

        /// <summary>The window of 竞争排位赛 and those over it (timeattack/competitive-windows.ts of the web client).</summary>
        sealed class ContestWindow
        {
            static readonly string[] signs = { "레전드", "마스터", "프로", "아마추어", "시니어", "주니어" };

            readonly DesktopPages of;
            readonly RectTransform root;
            readonly Easel board;
            readonly KartStage rider;
            readonly Stack<string> open = new();
            readonly Dictionary<int, ContestPosition> past = new();
            List<ContestPrize> notices;
            ContestView view;
            InputField finder;
            RectTransform question;
            string guide, ghostOn, tip;
            (ContestRider rider, ContestRecord data)? other;
            int slot, detail, leaf;
            bool busy, weekly = true;
            float renew;

            ContestSeason Season => view.Season;
            ContestSlot Slot => view.Week.slots[slot];
            string Panel => open.Count > 0 ? open.Peek() : null;
            ContestBest Best => view.board.Of(view.board.week, Slot.track);
            bool Ghost => ghostOn == Slot.track && Best != null;
            bool Fits => of.Worn(Server.KartSlot) is > 0 and int kart && Garage.Kart(kart)?.Grade == Slot.engine;
            static string Week(int number) => $"第{number}周";

            public ContestWindow(DesktopPages of, ContestView view, int slot)
            {
                (this.of, this.view, this.slot) = (of, view, Mathf.Clamp(slot, 0, view.Week.slots.Length - 1));
                root = of.OpenWindow(Cancel);
                root.gameObject.AddComponent<WebKeys>().Set(Key);
                board = Easel.On(root, "Contest", Paint);
                board.wheel = (_, way) => Turn(way);
                rider = KartStage.Show(root, 580, 209, 490, 340, 28.65f, 18.33f, 3.039f, 1.3f, true, 14f);
                rider.Loosen();
                notices = (view.board.awards ?? Array.Empty<ContestPrize>()).Where(prize => PlayerPrefs.GetInt(NoticeKey(prize)) == 0).ToList();
                if (notices.Count > 0) open.Push("contestAward");
                renew = Time.unscaledTime + 30;
                board.gameObject.AddComponent<Ticking>().each = Refresh;
                Again();
            }

            sealed class Ticking : MonoBehaviour { public Action each; void Update() => each(); }

            string NoticeKey(ContestPrize prize) => of.ContestNotice(prize);

            void Again()
            {
                if (!root) return;
                rider.gameObject.SetActive(Panel == null);
                if (finder) finder.gameObject.SetActive(Panel == "contestRanks");
                board.Now();
            }

            /// <summary>What others drove meanwhile, every half minute.</summary>
            async void Refresh()
            {
                if (busy || Time.unscaledTime < renew) return;
                renew = Time.unscaledTime + 30;
                var before = view;
                ContestView next;
                try { next = await of.server.Contest(0, view.board.period); }
                catch (ServerException) { return; }
                if (!root || busy || view != before) return;
                if (next.board.week != view.board.week || next.board.season != view.board.season) { of.Shut(); of.OpenContest(); return; }
                view = next;
                Again();
            }

            /// <summary>Asks the server for something; meanwhile nothing else can be pressed.</summary>
            async void Ask(Func<Awaitable> work)
            {
                if (busy) return;
                busy = true;
                try { await work(); }
                catch (ServerException refused)
                {
                    if (refused.EndsLogin) of.home();
                    of.Tell(ContestRefusal(refused));
                }
                finally { busy = false; Again(); }
            }

            void Question(string title, string words, Action yes)
            {
                question = WebUi.Box("Question", root, 0, 0, 1600, 900);
                void Leave() => UnityEngine.Object.Destroy(question.gameObject);
                Workshop.Box(question, title, words, 12, 27, "information", 0.4f, 900, "确定", "取消", () => { Leave(); yes(); }, Leave);
            }

            void Cancel()
            {
                if (busy) return;
                if (guide != null) guide = null;
                else if (Panel == null) { of.Shut(); return; }
                else
                {
                    if (Panel == "contestAward")
                    {
                        var first = notices[0];
                        foreach (var prize in notices.Where(one => one.week == first.week || first.week == 4 && one.week == 0)) PlayerPrefs.SetInt(NoticeKey(prize), 1);
                        notices = notices.Where(one => one.week != first.week && !(first.week == 4 && one.week == 0)).ToList();
                        if (notices.Count > 0) { Again(); return; }
                    }
                    open.Pop();
                }
                Again();
            }

            void Key(int code)
            {
                const int Enter = 28, PadEnter = 156, F5 = 63, Up = 200, Down = 208, PageUp = 201, PageDown = 209;
                if (busy || question || finder && finder.isFocused) return;
                if (Panel == "contestRanks" && code is PageUp or PageDown) Turn(code == PageUp ? -1 : 1);
                if (Panel != null) return;
                if (code is Up or Down) { slot = (slot + (code == Down ? 1 : 2)) % 3; Again(); }
                else if (code is Enter or PadEnter or F5) Start();
            }

            void Turn(int way)
            {
                if (Panel != "contestRanks" || busy) return;
                leaf = Mathf.Clamp(leaf + way, 0, Leaves - 1);
                Again();
            }

            void Open(string panel) { guide = null; open.Push(panel); Again(); }

            // ---- a race

            void Start()
            {
                if (busy) return;
                if (!view.board.open) { of.Tell(view.Closed.Replace("|", "")); return; }
                if (!Fits) { of.Tell("请在我的道具中选择符合引擎要求的赛车。"); return; }
                var (track, at) = (Slot.track, slot);
                if (Content.Track(track) == null) { of.Tell("这条赛道还没有开放"); return; }
                Question(ContestTitle, view.Question(track), () => Ask(async () =>
                {
                    try
                    {
                        await of.StartContest(view, track, Ghost, told => of.OpenContest(at, told));
                        (of.view, of.desk.ToRace, of.tipsOpen) = ("timeattack", true, false);
                    }
                    catch (ServerException refused) when (!refused.EndsLogin)
                    {
                        of.Tell(ContestRefusal(refused));
                        var next = await of.server.Contest();
                        if (next.board.week == view.board.week && next.board.season == view.board.season) { view = next; return; }
                        of.Shut();
                        of.OpenContest();
                    }
                }));
            }

            // ---- parts of the pictures

            static string Medal(int grade) => ContestView.Class(grade) is >= 0 and int of ? signs[of] + ContestView.Step(grade) : "미참여";

            /// <summary>The two signs of a grade in the small size of the lists, the large one or that of the window of prizes.</summary>
            static string Badge(string name, int grade, char size = 'M', bool ahead = false) => name switch
            {
                "gradeIcon" => TimeArt.Named((size == 'M' ? "s_경쟁전_등급_" : size == 'P' ? "경쟁전_팝_" : "경쟁전_등급_") + Medal(grade)),
                "gradeTextIcon" => TimeArt.Named($"경쟁전_등급텍스트{(size == 'M' ? 'M' : 'L')}_{(ahead ? "진행예정" : Medal(grade))}@zz"),
                _ => null,
            };

            static TrackEntry Track(string id) => Content.Track(id) ?? Array.Find(Content.Everything, one => one.id == id);
            static string Title(string id) => Track(id) is { } track ? (track.reverse ? "[反]" : "") + track.title : id;

            Dictionary<string, string> Facts(ContestBest best) => new()
            {
                ["trackPoint"] = best != null ? best.points + "分" : "-", ["bestRacingTime"] = best != null ? ContestView.Clock(best.time) : "??'??'??", ["racingPoint"] = best != null ? best.record + "分" : "-",
                ["crashCount"] = best != null ? best.crashes + " 次" : "-", ["crashPoint"] = best != null ? best.crash + "分" : "-", ["boosterCount"] = best != null ? best.boosters + " 次" : "-",
                ["boosterPoint"] = best != null ? best.booster + "分" : "-", ["kartBody"] = best != null ? Content.Kart(best.kart)?.title ?? best.kart.ToString() : "-",
            };

            static void Difficulty(Easel b, Rect at, string id, bool large = false)
            {
                if (Track(id) is not { difficulty: > 0 and int level }) return;
                float x = at.x + (large ? 0 : at.width - 80), y = at.y + (large ? 0 : at.height - 17);
                b.Art("ta/trackSelect_img_levelBG", x - 4, y - 2, 68, 14);
                for (int i = 0; i < 5; i++) b.Art("ta/trackSelect_btn_level_0", x + i * 12, y, 10, 9, new Rect(i < level ? 12 : 0, 0, 10, 9));
            }

            bool Over(Rect at) => Mouse.current != null && at.Contains(board.Mouse);
            void Tip(Rect at, string words) { if (question == null && Over(at)) tip = words; }

            void Gift(Easel b, string name, Rect at, int[] stocks)
            {
                if (name[^1] - '1' is var which && (which >= stocks.Length || !view.catalog.rewards.TryGetValue(stocks[which], out var gift) || gift.items is not { Length: > 0 })) return;
                var item = view.catalog.rewards[stocks[which]].items[0];
                if (Garage.Art($"ta/gift-{item.category}-{item.itemId}") is { } picture) b.Fit(picture, at.x, at.y, at.width, at.height, 1.8f);
                else b.Sign(item.category, item.itemId, at.x, at.y, at.width, at.height, 1.8f);
                Tip(at, view.catalog.rewards[stocks[which]].name);
            }

            // ---- the pages

            void Paint(Easel b)
            {
                tip = null;
                PaintReady(b);
                if (Panel != null)
                {
                    b.Press("Shade", 0, 0, 1600, 900, null);
                    tip = null;
                    if (Panel == "contestRanks") PaintRanks(b);
                    else if (Panel == "contestRewards") PaintRewards(b);
                    else if (Panel == "contestHistory") PaintHistory(b);
                    else if (Panel == "contestAward") PaintAward(b);
                    else PaintInfo(b, Panel);
                }
                b.beat = 0.05f;  // the words at the mouse follow it
                if (tip == null) return;
                var lines = b.Lines(tip, 14, 340);
                float wide = Mathf.Ceil(lines.Max(line => b.Wide(line, 14))) + 24, high = 18 + lines.Count * 20;
                float x = Mathf.Min(1595 - wide, b.Mouse.x + 14), y = Mathf.Min(895 - high, b.Mouse.y + 16);
                b.Frame("DefaultTooltip", 0, x, y, wide, high);
                b.Rich(string.Join("|", lines), x + 12, y, wide - 24, high, 14, 0xffffff, -1, true);
            }

            void PaintReady(Easel b)
            {
                var (about, best, track, id) = (view.board, Best, Track(Slot.track), Slot.track);
                var total = about.positions[0];
                bool can = about.open && Fits;
                int done = about.Week(about.week).Length;
                var words = Facts(best);
                (words["curInfo"], words["openPeriod"]) = ($"[{Season.Title}] {Week(about.week)}", Season.Dates);
                (words["rankInfo"], words["accumulatedScore"]) = (total.Place(), total.points + "分");
                (words["weekPointTitle"], words["weekPoint"], words["joinBonus"]) = (Week(about.week) + "分数", $"[color:255 255 228 79]{view.Points}[/color]分", Season.bonus + "分");
                (words["joinable"], words["name"], words["charge"]) = (can ? "可参与" : "不可参与", Title(id), view.Price(id));
                words["restriction"] = $"驾驶{ContestView.Engines[Slot.engine]}卡丁车";
                WebNode at = null;
                b.Tree(TimeArt.Tree("contest"), new Easel.Hooks
                {
                    visible = (name, node) => name is "rankGuidePanel" or "trackGuidePanel" ? guide == name || b.Near(name[..^10] + "InfoBtn")
                        : name.StartsWith("bonusBar_") ? name[^1] - '0' <= done : name == "noRecord" ? best == null : name == "shadowBtnPanel" ? best != null
                        : name == "crz" ? false : name == "rvs" ? id.EndsWith("_rvs") : node.picture?.StartsWith("ta/timeAttack_main_iconGhost_") == true ? node.picture.EndsWith(Ghost ? "2" : "1") : null,
                    draw = (name, node, r) =>
                    {
                        at = node;
                        if (name is "conditionPanel" or "시작") Tip(r, !about.open ? view.Closed : !Fits ? words["restriction"] : words["charge"]);
                        if (name == "weeks") Weeks(b, r);
                        else if (name == "tracks") Tracks(b);
                        else if (name == "trackDifficulty") Difficulty(b, r, id, true);
                        else if (name == "thumb") { if (track != null) b.Card(track.card, r.x, r.y, r.width, r.height); return node.parts == null; }
                        else if (name == "icon")
                        {
                            int theme = track == null ? -1 : Array.FindIndex(Solo.Data.themes, one => one.id == track.theme);
                            if (theme >= 0 && WebUi.Picture("solo/picker-icon" + theme) is { } sign) b.Draw(sign, r.x, r.y, r.width, r.height);
                        }
                        else return false;
                        return true;
                    },
                    label = name => at.kind == "ImageButton" && name == "rankInfo" ? "" : name is "onBtn" or "offBtn" ? at.text : words.TryGetValue(name, out string text) ? text : null,
                    picture = name => Badge(name, total.grade, 'L'),
                    button = name => at.kind != "ImageButton" ? null : name switch
                    {
                        "rankInfo" => (() => Rank(about.week), busy, false, "查看排名"),
                        "myRankInfo" => (() => Open("contestMy"), busy, false, "我的排名信息"),
                        "rewardInfo" => (() => Open("contestRewards"), busy, false, "奖励信息"),
                        "rankInfoBtn" or "trackInfoBtn" => (() => { string panel = name.Replace("InfoBtn", "GuidePanel"); guide = guide == panel ? null : panel; }, false, false, null),
                        "onBtn" or "offBtn" => (() => ghostOn = name == "onBtn" ? id : null, best == null, name == "onBtn" == Ghost, null),
                        "myItemBtn" => (() => { if (!busy) of.OpenInventory(); }, busy, false, "我的道具"),
                        "시작" => (Start, busy, false, "开始"),
                        "exit" => (Cancel, false, false, "Close"),
                        _ => null,
                    },
                });
            }

            void Weeks(Easel b, Rect area)
            {
                foreach (var week in Season.weeks)
                {
                    int now = view.board.week;
                    bool ahead = week.id > now;
                    var position = view.board.positions[week.id];
                    float y = area.y + (week.id - 1) * 77;
                    b.Art("ta/contest_img_weekRankBG_" + (week.id == now ? "current" : ahead ? "future" : "past"), area.x, y, 374, 77);
                    b.Tree(TimeArt.Tree("contestWeek"), new Easel.Hooks
                    {
                        visible = (name, _) => name == "bg_cur" ? false : name == "curInfo" ? !ahead : null,
                        label = name => name == "week" ? Week(week.id) : name == "rankPercentage" ? position.Place("|") : null,
                        picture = name => Badge(name, position.grade, 'M', ahead),
                    }, area.x, y);
                    if (!ahead) b.Press(Week(week.id), area.x, y, 374, 77, () => Detail(week.id));
                }
            }

            void Tracks(Easel b)
            {
                for (int i = 0; i < view.Week.slots.Length; i++)
                {
                    int which = i;
                    string id = view.Week.slots[i].track;
                    var best = view.board.Of(view.board.week, id);
                    var at = TimeArt.Find("contest", "trackBtn_" + (i + 1)).at;
                    b.Tree(TimeArt.Tree("contestTrack"), new Easel.Hooks
                    {
                        visible = (name, _) => name == "rvs" ? id.EndsWith("_rvs") : null,
                        label = name => name == "trackPoint" ? best != null ? best.points + "分" : "-" : name == "currentRacingCount" ? $"{view.Used(id)}/{view.Week.daily}" : null,
                        draw = (name, node, r) =>
                        {
                            if (name == "thumb" && Track(id) is { } track) b.Card(track.card, r.x, r.y, r.width, r.height);
                            if (name == "trackThumbDifficulty") Difficulty(b, r, id);
                            else if (name == "trackName") b.Words(node, string.Join("|", b.Lines(Title(id), node.size ?? 14, 176)), new Rect(r.x, r.y, 176, 40));
                            else return false;
                            return true;
                        },
                        button = name => name == "trackCard" ? (() => slot = which, busy, which == slot, Title(id)) : null,
                    }, at[0], at[1]);
                }
            }

            // ---- 查看排名

            ContestRider[] Rows => finder && finder.text.Trim() is { Length: > 0 } sought ? view.board.ranks.Where(one => one.name.Contains(sought, StringComparison.OrdinalIgnoreCase)).ToArray() : view.board.ranks ?? Array.Empty<ContestRider>();
            int Leaves => Mathf.Max(1, Mathf.CeilToInt(Rows.Length / 10f));

            void Rank(int week) => Ask(async () =>
            {
                var next = await of.server.Contest(Season.id, week);
                if (!root) return;
                if (view.board.week != next.board.week) { of.Tell("每周竞争排位赛已更新，请重新进入。"); of.Shut(); return; }
                (view, leaf) = (next, 0);
                if (!finder)
                {
                    var at = TimeArt.Find("contestRanks", "ridEdit").at;
                    finder = WebUi.Type(root, "请输入车手名称", at[0], at[1], at[2], at[3], 14, 0xffffff, limit: 24);
                    finder.textComponent.rectTransform.anchoredPosition -= new Vector2(6, 0);
                    finder.onValueChanged.AddListener(_ => { leaf = 0; board.Again(); });
                    finder.onEndEdit.AddListener(_ => { if (Keyboard.current?.enterKey.isPressed == true && Rows.Length == 0) of.Tell(TimeArt.Tree("contestRanks").strings["rankListEmpty"].Replace("|", "")); });
                }
                finder.text = "";
                if (Panel != "contestRanks") Open("contestRanks");
            });

            (Action act, bool off, bool chosen, string key)? Tab(string name, bool week, Action<bool> turn) =>
                name is "weekBtn" or "seasonBtn" ? (() => turn(name == "weekBtn"), busy, name == "weekBtn" == week, name == "weekBtn" ? "周" : "赛季") : name == "ok" ? (Cancel, false, false, "Close") : null;

            void PaintRanks(Easel b)
            {
                var mine = view.board.positions[view.board.period];
                b.Tree(TimeArt.Tree("contestRanks"), new Easel.Hooks
                {
                    label = name => name switch { "curInfo" => $"[{Season.Title}] {Season.Dates}", "rankInfo" => mine.Place(), "point" => mine.points + " 分", "page" => $"{leaf + 1} / {Leaves}", _ => null },
                    visible = (name, _) => name == "helpString" ? finder && finder.text == "" && !finder.isFocused : name == "ridEdit" ? false : null,
                    picture = name => Badge(name, mine.grade),
                    button = name => name switch
                    {
                        "prevPage" => (() => Turn(-1), leaf <= 0, false, "上一页"),
                        "nextPage" => (() => Turn(1), leaf >= Leaves - 1, false, "下一页"),
                        _ => Tab(name, view.board.period > 0, week => Rank(week ? view.board.week : 0)),
                    },
                    draw = (name, _, r) =>
                    {
                        if (name != "rankGrid") return false;
                        var rows = Rows.Skip(leaf * 10).Take(10).ToArray();
                        for (int i = 0; i < rows.Length; i++) Row(rows[i], r.x, r.y + 46 * i);
                        return true;
                    },
                });
                void Row(ContestRider one, float x, float y)
                {
                    b.Tree(TimeArt.Tree("contestRankRow"), new Easel.Hooks
                    {
                        plain = true,
                        label = name => name switch { "rid" => one.name, "rank" => one.rank > 3 ? one.rank.ToString() : "", "point" => one.points + " 分", "grade" => ContestView.Level(one.grade), _ => null },
                        visible = (name, _) => name == "medal" ? one.rank <= 3 : name == "infoBtn" ? true : null,
                        picture = name => name == "medal" ? "ta/medal_" + one.rank : Badge(name, one.grade),
                        button = name => name == "infoBtn" ? (() => Profile(one), busy, false, one.name + " 详细信息") : null,
                        after = (name, r) => { if (name == "rid" && !string.IsNullOrEmpty(one.club)) Tip(r, one.club); },
                    }, x, y);
                    if (one.me) return;
                    string key = "举报 " + one.name;
                    b.Art($"ta/contest_btn_riderReport_{b.StateOf(key, one.reported) + 1}", x + 914, y + 11, 34, 36);
                    b.Press(key, x + 914, y + 11, 34, 36, () => Question("举报", $"确认举报车手“{one.name}”的竞争排位赛成绩？", () => Ask(async () =>
                    {
                        await of.server.Report(Season.id, view.board.period, one.name);
                        one.reported = true;
                        of.Tell("已提交举报");
                    })), one.reported || busy);
                    Tip(new Rect(x + 914, y + 11, 34, 36), one.reported ? "已举报" : "举报");
                }
            }

            void Profile(ContestRider one) => Ask(async () =>
            {
                other = (one, one.me ? view.board : await of.server.ContestOf(Season.id, view.board.period, one.name));
                if (!root) return;
                if (view.board.period > 0) Detail(view.board.period); else Open("contestInfo");
            });

            // ---- the details of a season and of a week

            void Detail(int week)
            {
                if (Panel is not ("contestRanks" or "contestInfo")) other = null;
                detail = week;
                Open("contestDetail");
            }

            void PaintInfo(Easel b, string panel)
            {
                ContestRecord data = panel == "contestMy" ? view.board : other?.data ?? view.board;
                int week = panel == "contestDetail" ? detail : 0;
                var position = data.positions[week];
                string whose = other?.rider.name ?? of.server.Me.account.nickname;
                string[] percent = position.Percent.Split('.');
                b.Tree(TimeArt.Tree(panel), new Easel.Hooks
                {
                    plain = true,
                    label = name => name switch { "curInfo" => $"[{Season.Title}] {Season.Dates}", "rid" => whose + (week > 0 ? "  " + Week(week) : ""), _ => null },
                    visible = (name, _) => name is "rank" or "percentage" ? position.rank > 0 : name is "rankNone" or "percentageNone" ? position.rank == 0 : null,
                    picture = name => Badge(name, position.grade, 'L'),
                    button = name => name == "pastRecordBtn" ? (History, busy, false, "历届赛季记录") : name == "ok" ? (Cancel, false, false, "Close") : null,
                    draw = (name, node, r) =>
                    {
                        if (node.kind == "CharPanel")
                            b.Digits(node, name switch { "rank" => position.rank > 0 ? position.rank.ToString() : "", "percentage1" => position.rank > 0 ? percent[0] : "", "percentage2" => percent.Length > 1 ? percent[1] : "", _ => position.points.ToString() }, r);
                        else if (name == "weekList") foreach (var one in Season.weeks) WeekRow(one, r.x, r.y + 112 * (one.id - 1));
                        else if (name == "trackGrid") for (int i = 0; i < Season.weeks[week - 1].slots.Length; i++) TrackRow(Season.weeks[week - 1].slots[i].track, r.x, r.y + 180 * i);
                        else return false;
                        return true;
                    },
                });
                void WeekRow(ContestWeek one, float x, float y)
                {
                    var at = data.positions[one.id];
                    bool ahead = one.id > view.board.week;
                    b.Tree(TimeArt.Tree("contestDetailWeek"), new Easel.Hooks
                    {
                        plain = true,
                        label = name => name switch
                        {
                            "week" => Week(one.id), "gradeText" => ahead ? "敬请期待" : ContestView.Level(at.grade), "rankPercentage" => at.Place("|"), "point" => at.points + "分",
                            "joinBonus" => at.points > 0 ? Season.bonus.ToString() : "-",
                            _ when name.StartsWith("trackName") => Title(one.slots[name[^1] - '1'].track),
                            _ when name.StartsWith("trackPoint") => (data.Of(one.id, one.slots[name[^1] - '1'].track)?.points ?? 0).ToString(),
                            _ => null,
                        },
                        picture = name => Badge(name, at.grade),
                        visible = (name, _) => name == "notReflected" ? !ahead && at.rank == 0 : name == "pointDetailInfo" ? !ahead
                            : name.StartsWith("bg_") ? name == (ahead ? "bg_off" : view.board.week == one.id ? "bg_cur" : "bg_on") : null,
                    }, x, y);
                    if (!ahead) b.Press(Week(one.id) + " 分数详细信息", x, y, 942, 112, () => Detail(one.id));
                }
                void TrackRow(string id, float x, float y)
                {
                    var facts = Facts(data.Of(week, id));
                    facts["trackName"] = Title(id);
                    b.Tree(TimeArt.Tree("contestDetailTrack"), new Easel.Hooks
                    {
                        plain = true,
                        label = name => facts.TryGetValue(name, out string text) ? text : null,
                        visible = (name, _) => name == "rvs" ? id.EndsWith("_rvs") : null,
                        draw = (name, _, r) =>
                        {
                            if (name == "thumb" && Track(id) is { } track) b.Card(track.card, r.x, r.y, r.width, r.height);
                            if (name != "trackThumbDifficulty") return false;
                            Difficulty(b, r, id);
                            return true;
                        },
                    }, x, y);
                }
            }

            ContestSeason[] Earlier => view.catalog.seasons.Where(one => one.until <= Season.from).Reverse().ToArray();

            void History() => Ask(async () =>
            {
                foreach (var one in Earlier) if (!past.ContainsKey(one.id)) past[one.id] = (await of.server.Contest(one.id)).board.positions[0];
                if (root) Open("contestHistory");
            });

            void PaintHistory(Easel b) => b.Tree(TimeArt.Tree("contestHistory"), new Easel.Hooks
            {
                label = name => name == "page" ? "1 / 1" : null,
                button = name => name is "prevPage" or "nextPage" ? (null, true, false, name == "prevPage" ? "上一页" : "下一页") : name == "ok" ? (Cancel, false, false, "Close") : null,
                draw = (name, _, r) =>
                {
                    if (name != "rankGrid") return false;
                    var seasons = Earlier;
                    for (int i = 0; i < seasons.Length; i++)
                    {
                        var (one, position) = (seasons[i], past[seasons[i].id]);
                        b.Tree(TimeArt.Tree("contestPastRow"), new Easel.Hooks
                        {
                            plain = true,
                            label = what => what switch { "chapterSeason" => one.Title, "gradeText" => ContestView.Level(position.grade), "rankPercentage" => position.Place(), _ => null },
                            picture = what => Badge(what, position.grade),
                        }, r.x, r.y + 68 * i);
                    }
                    return true;
                },
            });

            // ---- 奖励信息, and what the week before brought

            void PaintRewards(Easel b) => b.Tree(TimeArt.Tree("contestRewards"), new Easel.Hooks
            {
                button = name => Tab(name, weekly, on => weekly = on),
                label = name => name == "curInfo" ? $"[{Season.Title}] {Season.Dates}" : null,
                draw = (name, _, r) =>
                {
                    if (name != "rewardGrid") return false;
                    var prizes = Season.prizes[weekly ? view.board.week : 0];
                    for (int i = 0; i < prizes.Length; i++)
                    {
                        var (bar, stocks) = (view.catalog.grades[i * 5], prizes[i].stocks);
                        string who = i > 0 ? $"~前{(bar.percent / 100f).ToString("0.##", System.Globalization.CultureInfo.InvariantCulture)}%" : $"第1~{bar.rank}名";
                        b.Tree(TimeArt.Tree("contestRewardRow"), new Easel.Hooks
                        {
                            plain = true,
                            label = what => what == "criterion" ? who : null,
                            draw = (what, _, at) => { if (!what.StartsWith("rewardPanel")) return false; Gift(b, what, at, stocks); return true; },
                        }, r.x, r.y + 101 * i);
                    }
                    return true;
                },
            });

            void PaintAward(Easel b)
            {
                var (first, season) = (notices[0], notices.Find(one => one.week == 0));
                bool both = first.week == 4 && season != null;
                b.Tree(TimeArt.Tree("contestAward"), new Easel.Hooks
                {
                    visible = (name, _) => name == "weekDialog" ? !both : name == "lastWeekDialog" ? both : null,
                    button = name => name == "okButton" ? (Cancel, false, false, "确定") : null,
                    draw = (name, node, _) =>
                    {
                        if (name is not ("week" or "season")) return false;
                        var prize = name == "week" ? first : season;
                        bool inside = false;
                        b.Tree(node, new Easel.Hooks
                        {
                            plain = true,
                            label = what => what == "rankPercentage" ? prize.Place("|") : what == name + "CurInfo" ? $"[{Season.Title}]{(prize.week > 0 ? Week(prize.week) : "赛季")}排名" : null,
                            picture = what => Badge(what, prize.grade, 'P'),
                            draw = (what, _, at) =>
                            {
                                if (!inside) { inside = true; return false; }
                                if (!what.StartsWith("rewardPanel")) return false;
                                Gift(b, what, at, prize.stocks);
                                return true;
                            },
                        });
                        return true;
                    },
                });
            }
        }
    }

    /// <summary>The result of a race of 竞争排位赛 (timeattack/competitive-result.ts).</summary>
    static class ContestResultPanel
    {
        public static void Show(RectTransform page, ContestResult result, int ms, int crashes, int boosters)
        {
            var board = Easel.On(page, "ContestResult", b =>
            {
                var score = result.score;
                string within = "";
                b.Tree(TimeArt.Find("contestResult", "competitiveResultPanel"), new Easel.Hooks
                {
                    visible = (name, _) => name switch { "competitiveResultPanel" => true, "newCompetitiveRecord" => result.record, "grade" => score != null, _ => null },
                    picture = name => name == "grade" ? "ta/resultGrade_" + score.grade : null,
                    draw = (name, node, r) =>
                    {
                        if (name is "timeinfo" or "bestinfo" or "recordInfo" or "crashInfo" or "boosterInfo") within = name;
                        if (node.kind != "CharPanel") return false;
                        int time = within == "bestinfo" && result.bestMs > 0 ? result.bestMs : ms;
                        b.Digits(node, name switch
                        {
                            "min" => $"{time / 60000:00}", "sec" => $"{time / 1000 % 60:00}", "mil" => $"{time / 10 % 100:00}", "trackPoint" => $"{score?.points ?? 0}",
                            "count" => $"{(within == "crashInfo" ? crashes : boosters)}",
                            _ => $"{(score == null ? 0 : within == "recordInfo" ? score.record : within == "crashInfo" ? score.crash : score.booster)}",
                        }, r);
                        return true;
                    },
                });
            });
            result.Told = () => { if (board) board.Again(); };
        }
    }
}
