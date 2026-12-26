using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>俱乐部 (club-screen.ts): 我的俱乐部, 俱乐部目录, 创建俱乐部 and 俱乐部基地 with their dialogs.</summary>
    sealed partial class DesktopPages
    {
        void OpenClub() => Run(async () =>
        {
            var book = new Clubs(server);
            try { await book.Load(); }
            catch (ServerException refused) when (!refused.EndsLogin) { Tell("俱乐部：" + Clubs.Text(refused)); return; }
            new ClubWindow(this, book).Show(book.Own != null ? "main" : "list");
        });

        static readonly Dictionary<string, Texture2D> shapes = new();

        /// <summary>A box with round corners as a canvas fills and strokes it: its line lies half outside, so the picture is that much larger all round.</summary>
        static Texture2D Rounded(int width, int height, float radius, float line, Color rim, Color fill, float dot = 0, Color core = default)
        {
            string key = $"{width} {height} {radius} {line} {rim} {fill} {dot} {core}";
            if (shapes.TryGetValue(key, out var made) && made) return made;
            int more = Mathf.CeilToInt(line / 2), wide = width + 2 * more, high = height + 2 * more;
            var dots = new Color[wide * high];
            for (int i = 0; i < dots.Length; i++)
            {
                Vector2 at = new(i % wide + 0.5f - wide / 2f, i / wide + 0.5f - high / 2f), out_ = new(Mathf.Abs(at.x) - width / 2f + radius, Mathf.Abs(at.y) - height / 2f + radius);
                float away = Mathf.Min(0, Mathf.Max(out_.x, out_.y)) + Vector2.Max(out_, Vector2.zero).magnitude - radius;
                var color = new Color(fill.r, fill.g, fill.b, fill.a * Mathf.Clamp01(0.5f - away));
                void Over(Color ink, float share)
                {
                    float a = ink.a * share, whole = a + color.a * (1 - a);
                    if (whole > 0) color = new Color((ink.r * a + color.r * color.a * (1 - a)) / whole, (ink.g * a + color.g * color.a * (1 - a)) / whole, (ink.b * a + color.b * color.a * (1 - a)) / whole, whole);
                }
                Over(rim, Mathf.Clamp01(line / 2 + 0.5f - Mathf.Abs(away)));
                if (dot > 0) Over(core, Mathf.Clamp01(dot + 0.5f - at.magnitude));
                dots[i] = color;
            }
            made = shapes[key] = new Texture2D(wide, high, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp };
            made.SetPixels(dots);
            made.Apply(false, true);
            return made;
        }

        /// <summary>A round button of which one is chosen, with a line 2 pixels thick.</summary>
        static void Radio(Easel b, Rect at, int size, float dot, int rim, int core, bool on) =>
            b.Draw(Rounded(size, size, size / 2f, 2, WebUi.Hex(rim), Color.clear, on ? dot : 0, WebUi.Hex(core)), at.center.x - size / 2f - 1, at.center.y - size / 2f - 1, size + 2, size + 2);

        sealed class ClubWindow
        {
            const string Title = "俱乐部";
            const int Rows = 10;
            static readonly string[] tabs = { "myClub", "clubList", "clubHouse", "createClub" }, captions = { "我的俱乐部", "俱乐部目录", "俱乐部基地", "创建俱乐部" };
            readonly DesktopPages of;
            readonly Clubs book;
            readonly RectTransform window;
            readonly Easel board;
            readonly WebFocus focus;
            readonly List<InputField> fields = new();
            string page, name = "", intro = "", wanted = "", leader = "";
            bool busy;
            int sheet, found, facility, donation, mark, frame, edits;
            ClubInfo chosen;

            public ClubWindow(DesktopPages of, Clubs book)
            {
                (this.of, this.book) = (of, book);
                window = of.Raise(Title, Close);
                board = Board(window, "Page", Draw);
                focus = of.BesideFocus(window, Close, Stops);
            }

            void Close() => of.Lower(window);

            /// <summary>After one of its own dialogs the window's first button has the focus.</summary>
            void Lower(RectTransform box)
            {
                of.Lower(box);
                if (!window || Stops().FirstOrDefault() is not { } first) return;
                window.GetComponent<Beside>().below = false;
                focus.Give(first.name);
            }

            /// <summary>The page's buttons in the order in which they are drawn, and its fields where they stand between them.</summary>
            IEnumerable<Stop> Stops()
            {
                var all = Places(window, null).ToLookup(one => one.place.GetSiblingIndex() < edits);
                return all[true].Concat(fields.Select(Typed)).Concat(all[false]);
            }

            bool Edit(Easel b, string name)
            {
                if (!name.EndsWith("Edit")) return false;
                edits = b.Pressed;
                return true;
            }

            /// <summary>One request at a time; false when it was refused or the window is gone.</summary>
            async Awaitable<bool> Do(Func<Awaitable> work)
            {
                if (busy || !window) return false;
                busy = true;
                try { await work(); return window; }
                catch (ServerException refused)
                {
                    if (refused.EndsLogin) of.home(); else if (window) Told(Clubs.Text(refused));
                    return false;
                }
                finally { busy = false; }
            }

            async void Told(string words) => await of.Message(Title, words);
            Awaitable<bool> Asked(string words) => of.Message(Title, words, "确定", "取消");

            // ---- the pages

            public async void Show(string to)
            {
                if (to == "list" && book.Found.clubs.Length == 0) await Search(false);
                if (to == "house" && !await Do(book.LoadHouse) || !window) return;
                if (to == "create" && mark == 0) (mark, frame) = (book.BasicMarks.FirstOrDefault()?.id ?? 0, book.BasicFrames.FirstOrDefault()?.id ?? 0);
                page = to;
                foreach (var field in fields) UnityEngine.Object.Destroy(field.gameObject);
                fields.Clear();
                if (page == "list")
                {
                    void Seek() { found = 0; Quietly(Search(true)); }
                    Write("clubNameEdit", "俱乐部名称", 10, wanted, to => wanted = to, Seek);
                    Write("clubMasterEdit", "俱乐部会长名", 20, leader, to => leader = to, Seek);
                }
                else if (page == "create")
                {
                    Write("clubNameEdit", "俱乐部名称", book.Rules.nameMax, name, to => { name = to; board.Again(); });
                    Write("clubInfoEdit", "俱乐部简介", book.Rules.introMax, intro, to => { intro = to; board.Again(); });
                }
                board.Now();
            }

            static async void Quietly(Awaitable<bool> work) => await work;

            WebNode Page => Social[page switch { "main" => "clubMain", "list" => "clubList", "house" => "clubHouse", _ => "clubCreate" }];

            void Write(string node, string title, int most, string text, Action<string> changed, Action enter = null)
            {
                var field = Field(window, WebWindows.Find(Page, node), false, most, text, true, 0xffffff);
                field.name = title;
                field.onValueChanged.AddListener(to => changed(to));
                if (enter != null) field.onSubmit.AddListener(_ => { HomeKeys.Take(); enter(); });
                fields.Add(field);
            }

            async Awaitable<bool> Search(bool shown)
            {
                if (!await Do(() => book.Search(wanted, leader, found))) return false;
                found = book.Found.page;
                if (shown) board.Again();
                return true;
            }

            async void Create()
            {
                int needed = book.Rules.createLevel;
                if (needed > 0 && of.server.Me.progress.level < needed) { Told("七彩色星星手套以上玩家|可创建俱乐部。"); return; }
                if (book.Me.applied is { } applied && !await Asked($"已申请加入[{applied.name}]俱乐部，|取消后要创建俱乐部吗？")) return;
                Show("create");
            }

            void Draw(Easel b)
            {
                if (page == null) return;
                b.Tree(Page, page switch { "main" => Own(b), "list" => List(b), "house" => House(b), _ => Making(b) });
            }

            /// <summary>What the four pages have in common: the tabs, the cross and the club's sign.</summary>
            Easel.Hooks Hooks(Easel b, Func<string, WebNode, bool?> visible, Func<string, string> label, Func<string, (Action act, bool off, bool chosen, string key)?> button, Func<string, WebNode, Rect, bool> draw, Action<string, Rect> after = null) => new()
            {
                common = true,
                visible = (name, node) => name == "clubFrame" ? false : visible(name, node),
                label = name => name == "clubSeason" || tabs.Contains(name) ? "" : label(name),
                draw = draw,
                button = name => name switch
                {
                    "clubClose" => (Close, false, false, "关闭"),
                    "myClub" => page != "main" && book.Own != null ? (() => Show("main"), false, false, captions[0]) : null,
                    "clubList" => page != "list" ? (() => Show("list"), false, false, captions[1]) : null,
                    "clubHouse" => page != "house" && book.Own != null ? (() => Show("house"), false, false, captions[2]) : null,
                    "createClub" => page != "create" && book.Own == null ? (Create, false, false, captions[3]) : null,
                    _ => button(name),
                },
                after = (name, at) =>
                {
                    int tab = Array.IndexOf(tabs, name);
                    if (tab < 0) { after?.Invoke(name, at); return; }
                    bool here = page == (tab switch { 0 => "main", 1 => "list", 2 => "house", _ => "create" });
                    int state = here ? 2 : b.StateOf(captions[tab]);
                    b.From(captions[tab], at.x + 60, at.center.y - 1, 16, state == 2 ? 0xffffff : state == 1 ? 0x06acff : 0x878d92);
                },
            };

            static void Mark(Easel b, int mark, int frame, Rect at, bool small = false)
            {
                string size = small ? "_s" : "";
                b.Fit(SocialBook.Sign($"mark-{mark}{size}"), at.x, at.y, at.width, at.height, 99);
                if (SocialBook.Sign($"frame-{frame}{size}") is not { } round) return;
                float wide = at.width * (small ? 1.2f : 1.5f), high = round.height * wide / round.width;
                b.Draw(round, at.center.x - wide / 2, at.center.y - high / 2, wide, high);
            }

            static void Gauge(Easel b, ClubInfo club, Rect at)
            {
                float share = Mathf.Min(1, club.csWeek / (float)Clubs.WeeklyTarget);
                b.Fill(at.x + at.width * share, at.y, at.width * (1 - share), at.height, 0x141e32, 0.6f);
            }

            void Turn(int by) => sheet += by;

            // ---- 我的俱乐部

            Easel.Hooks Own(Easel b)
            {
                var (club, me, all) = (book.Own, book.Me, book.Members);
                int sheets = Math.Max(1, (all.Length + Rows - 1) / Rows);
                sheet = Mathf.Clamp(sheet, 0, sheets - 1);
                bool master = me.grade == Clubs.Master, first = me.grade <= Clubs.First;
                return Hooks(b,
                    (name, _) => name switch
                    {
                        "clubMark" => true, "editClubIntroBtn" or "autoJoinCont" => book.Manages, "recruitCrewLbl" => !book.Manages, "clubLeave" => !master, "clubBreak" => master && club.breakAt == 0,
                        "clubBreakCancel" => master && club.breakAt > 0, "pauseClubBreakReserve" => club.breakAt > 0, "acceptJoinEnable" => first, "acceptJoinDisable" => !first, _ => null,
                    },
                    name => name switch
                    {
                        "clubName" => club.name, "clubLevel" => $"Lv.{club.level}", "clubMasterName" => club.master, "memberCount" => $"{club.members} / {club.maxMembers}", "clubCreateDate" => Clubs.Date(club.createdAt),
                        "currClubAp" => club.csWeek.ToString(), "maxClubAp" => Clubs.WeeklyTarget.ToString(), "recruitCrewLbl" => club.autoJoin ? "俱乐部会员招募中（自动加入）" : "俱乐部会员招募中",
                        "speedClubRaceScore" or "itemClubRaceScore" => "0场  0胜  0败", "speedClubRaceRate" or "itemClubRaceRate" => "胜率  0%", "page" => (sheet + 1).ToString(), "divPage" => $"/ {sheets}", _ => null,
                    },
                    name => name switch
                    {
                        "editClubIntroBtn" => (SetIntro, false, false, "修改"), "autoJoin" => (SetAutoJoin, false, club.autoJoin, "自动加入俱乐部"), "clubLeave" => (Leave, false, false, "退出俱乐部"),
                        "clubBreak" => (Break, false, false, "解散俱乐部"), "clubBreakCancel" => (Keep, false, false, "取消解散"), "acceptJoin" => first ? (Applicants, false, false, "申请列表") : null,
                        "prevPage" => (() => Turn(-1), sheet == 0, false, "上一页"), "nextPage" => (() => Turn(1), sheet == sheets - 1, false, "下一页"), _ => null,
                    },
                    (name, node, at) =>
                    {
                        if (name.StartsWith("crew_")) { if (all.ElementAtOrDefault(sheet * Rows + int.Parse(name[5..])) is { } one) b.Tree(Social["clubMember"], Rider(b, one, false), at.x, at.y); }
                        else if (name == "myInfo") b.Tree(node, Rider(b, book.Self, true));
                        else if (name == "clubMark") Mark(b, club.mark, club.frame, at);
                        else if (name == "clubIntroStr") Lined(b, club.intro != "" ? club.intro : "点击[修改]按钮，|用文字来展示你的俱乐部吧。", at, 16, Ink);
                        else if (name == "autoJoin") Check(b, "自动加入俱乐部", at, club.autoJoin, SetAutoJoin);
                        else return false;
                        if (name == "autoJoin") b.From("自动加入俱乐部", 260, at.center.y, 14, 0x8792a7);
                        return true;
                    },
                    (name, at) => { if (name == "activityPointGauge") Gauge(b, club, at); });
            }

            Easel.Hooks Rider(Easel b, ClubMember one, bool own) => new()
            {
                common = true, visible = (name, _) => name switch { "oid" => false, "modify" => book.MayChange(one), _ => null },
                draw = (name, _, at) => { if (name != "onlineState") return false; if (one != null) b.Mid(one.online ? "在线" : "离线", at.center.x, at.center.y, 14, one.online ? 0x32aa32 : 0x8792a7); return true; },
                label = name => one == null ? "" : name switch { "level" => $"Lv.{one.level}", "rid" => one.nickname, "crewGrade" => Clubs.GradeName(one.grade), "weekActivityPoint" => one.csWeek.ToString(), "totalActivityPoint" => one.csTotal.ToString(), "joinDate" => Clubs.Date(one.joinedAt), _ => null },
                button = name => name == "modify" && !own ? (() => Change(one), false, false, "管理 " + one.nickname) : null,
            };

            async void SetIntro()
            {
                if (await Prompt("俱乐部简介", book.Own.intro, book.Rules.introMax) is not { } text || !await Do(() => book.SetIntro(text))) return;
                board.Again();
                Told("俱乐部简介已变更。");
            }

            async void SetAutoJoin()
            {
                bool on = !book.Own.autoJoin;
                if (on && !await Asked("开启自动加入俱乐部设置时，|所有车手都可自由加入俱乐部。|是否继续开启自动加入俱乐部设置？") || !await Do(() => book.SetAutoJoin(on))) return;
                board.Again();
                Told("自动加入状态已变更。");
            }

            async void Leave() { if (await Asked("确认要退出俱乐部吗？|退出后24小时内无法加入俱乐部。") && await Do(book.Leave)) Show("list"); }

            async void Break()
            {
                bool gone = false;
                if (!await Asked("确认要解散俱乐部吗？|单人俱乐部申请解散后会立即解散。|其他情况在7天后解散。") || !await Do(async () => gone = await book.Break())) return;
                if (gone) Show("list"); else board.Again();
                Told(gone ? "俱乐部已解散。" : "已提交俱乐部的解散申请。");
            }

            async void Keep() { if (await Asked("确认要取消解散俱乐部吗？") && await Do(book.CancelBreak)) board.Again(); }

            // ---- 俱乐部目录

            Easel.Hooks List(Easel b)
            {
                var (own, applied, clubs) = (book.Own, book.Me.applied, book.Found.clubs);
                var shown = chosen ?? own;
                return Hooks(b,
                    (name, _) => name switch
                    {
                        "menuTab_join" or "myClubInfo_Joined" => own != null, "menuTab_none" => own == null, "clubMark" or "activityPointGauge" or "divClubAp" => shown != null, "myClub_clubMark" => own != null,
                        "myClubInfo_empty" => own == null && applied == null, "myClubInfo_wait" => own == null && applied != null, _ => null,
                    },
                    name => name switch
                    {
                        "clubName" => shown?.name ?? "", "clubLevel" => shown != null ? $"Lv.{shown.level}" : "", "clubMasterName" => shown?.master ?? "", "memberCount" => shown != null ? $"{shown.members} / {shown.maxMembers}" : "",
                        "clubCreateDate" => shown != null ? Clubs.Date(shown.createdAt) : "", "currClubAp" => shown?.csWeek.ToString() ?? "", "maxClubAp" => shown != null ? Clubs.WeeklyTarget.ToString() : "", "clubJoinState" => book.Joining(shown),
                        "page" => (found + 1).ToString(), "divTotalPage" => $"/ {book.Found.Pages}", "myClub_Name" => own?.name ?? applied?.name ?? "", "myClub_Level" => own != null ? $"Lv.{own.level}" : "", "myClub_APTotal" => own?.cs.ToString() ?? "",
                        "myClub_APWeekly" => own?.csWeek.ToString() ?? "", "myClub_MasterRid" => own?.master ?? "", "myClub_RealCrewCount" => own?.members.ToString() ?? "", "myClub_MaxCrewCount" => own?.maxMembers.ToString() ?? "",
                        "myClub_CreateDate" => own != null ? Clubs.Date(own.createdAt) : "", _ => null,
                    },
                    name => name switch
                    {
                        "clubJoin" => book.MayApply(shown) ? (() => Join(shown), false, false, "加入俱乐部") : null, "clubSearch" => (() => Leaf(-found), false, false, "搜索"), "clubJoinCancel" => (Withdraw, false, false, "取消加入"),
                        "prevPage" => (() => Leaf(-1), found == 0, false, "上一页"), "nextPage" => (() => Leaf(1), found + 1 >= book.Found.Pages, false, "下一页"), _ => null,
                    },
                    (name, _, at) =>
                    {
                        if (name.StartsWith("clubInfo_")) { if (clubs.ElementAtOrDefault(int.Parse(name[9..])) is { } one) b.Tree(Social["clubRow"], Row(b, one), at.x, at.y); }
                        else if (name == "clubMark") Mark(b, shown.mark, shown.frame, at);
                        else if (name == "myClub_clubMark") Mark(b, own.mark, own.frame, at, true);
                        else if (name == "clubIntroStr") Lined(b, shown?.intro ?? "选择俱乐部后显示俱乐部简介。", at, 16, Ink);
                        else if (name == "storageGridSelector" && clubs.Length == 0) Lined(b, "无满足搜索条件的俱乐部，|请确认搜索条件。", at, 16, 0x546481, 0, 4, true);
                        else return Edit(b, name);
                        return true;
                    },
                    (name, at) => { if (name == "activityPointGauge") Gauge(b, shown, at); });
            }

            Easel.Hooks Row(Easel b, ClubInfo one) => new()
            {
                common = true, visible = (name, _) => name switch { "clickPanel" => chosen?.id == one.id, "clubMark" => true, _ => null },
                draw = (name, _, at) => { if (name != "clubMark") return false; Mark(b, one.mark, one.frame, at, true); return true; },
                label = name => name switch
                {
                    "clubName" => one.name, "clubLevel" => $"Lv.{one.level}", "clubActivityPointTotal" => one.cs.ToString(), "clubActivityPointWeekly" => one.csWeek.ToString(), "masterRid" => one.master,
                    "realCrewCount" => one.members.ToString(), "maxCrewCount" => one.maxMembers.ToString(), "createDate" => Clubs.Date(one.createdAt), _ => null,
                },
                button = name => name == "invisibleCover" ? (() => chosen = one, false, false, one.name) : null,
            };

            void Leaf(int by) { found += by; Quietly(Search(true)); }

            async void Join(ClubInfo club)
            {
                bool joined = false;
                if (book.Me.applied is { } applied && applied.id != club.id && !await Asked($"已申请加入[{applied.name}]俱乐部，|取消后要重新申请加入吗？") || !await Do(async () => joined = await book.Apply(club.id))) return;
                if (joined) Show("main"); else board.Again();
                Told(joined ? $"恭喜您，成功加入[{club.name}]俱乐部。" : "申请加入俱乐部成功。|请耐心等待批准。");
            }

            async void Withdraw() { if (await Asked("确认要取消申请吗？") && await Do(book.CancelApplication)) board.Again(); }

            // ---- 创建俱乐部

            Easel.Hooks Making(Easel b)
            {
                var marks = book.BasicMarks;
                return Hooks(b,
                    (name, _) => name switch { "clubFrameSlotList" => false, "clubNameGuide" => this.name == "", "clubInfoGuide" => intro == "", "selectedClubMark" => true, _ => null },
                    _ => null,
                    name => name == "createClubBtn" ? (Found, false, false, "创建俱乐部") : null,
                    (name, _, at) =>
                    {
                        if (name.StartsWith("clubMarkSlot_"))
                        {
                            if (marks.ElementAtOrDefault(int.Parse(name[13..])) is not { } one) return true;
                            bool on = one.id == mark;
                            var blue = new Color(36 / 255f, 129 / 255f, 1);
                            int more = on ? 2 : 1;
                            b.Draw(Rounded(176, 176, 12, on ? 4 : 2, on ? blue : new Color(1, 1, 1, 0.3f), on ? new Color(blue.r, blue.g, blue.b, 0.25f) : new Color(1, 1, 1, 0.08f)), at.x + 2 - more, at.y + 2 - more, 176 + 2 * more, 176 + 2 * more);
                            Mark(b, one.id, frame, new Rect(at.x + 40, at.y + 40, at.width - 80, at.height - 80));
                            b.Press($"俱乐部徽章 {one.id}", at.x, at.y, at.width, at.height, () => mark = one.id);
                        }
                        else if (name == "selectedClubMark")
                        {
                            Mark(b, mark, frame, at);
                            b.Press("切换标志框", at.x, at.y, at.width, at.height, () => frame = Clubs.After(book.BasicFrames, frame));
                        }
                        else return Edit(b, name);
                        return true;
                    });
            }

            async void Found()
            {
                string called = name.Trim();
                if (called == "") { Told("需要输入俱乐部名称才能进行创建。"); return; }
                if (intro.Trim() == "") { Told("需要输入俱乐部简介才能进行创建。"); return; }
                if (!await Asked($"创建俱乐部需要{Clubs.Grouped(book.Rules.createLucci)}金币。|确认要创建[{called}]俱乐部吗？") || !await Do(() => book.Create(name, intro, mark, frame))) return;
                (name, intro, mark, frame) = ("", "", 0, 0);
                Show("main");
                Told("俱乐部创建成功！");
            }

            // ---- 俱乐部基地

            Easel.Hooks House(Easel b)
            {
                var (house, club, cost) = (book.House, book.House.club, book.Cost(facility));
                bool manages = house.grade is Clubs.Master or Clubs.Manager;
                return Hooks(b,
                    (name, _) => name switch { "house" or "commonInfo" or "toolTip" or "clubMark" => true, "facilityImg" => false, _ => name.StartsWith("facility") && name.Length == 9 ? name[8] == '0' + facility : name.StartsWith("supportRid") ? true : null },
                    name => name switch
                    {
                        "toolTip_lv" => "", "clubLv" => $"Lv.{club.level}", "clubName" => club.name, "crewCount" => club.members.ToString(), "maxCrewCount" => $"/ {club.maxMembers}",
                        "clubCS" => facility == 3 || cost == null ? club.cs.ToString() : $"{club.cs} / {cost.cs}", "clubCapitalLucci" => Clubs.Grouped(club.budget),
                        "clubCapital" => facility == 3 ? Clubs.Grouped(club.budget) : cost == null ? Clubs.Money(club.budget) : $"{Clubs.Money(club.budget)} / {Clubs.Money(cost.lucci)}",
                        "clubCrew" => cost != null && facility == 0 ? $"{club.members} / {cost.members}" : "-", "clubInfoChangeTitle" => "俱乐部信息变更", "facilityName" => $"{Clubs.Facilities[facility]}  Lv.{club.facilities[facility]}",
                        "facilityInfo" => Clubs.About[facility], "facilityUse" => facility % 2 == 0 ? "俱乐部管理层以上职位可使用。" : "俱乐部会员以上职位可使用。", "supportRankRid" => string.IsNullOrEmpty(house.topDonor) ? "-" : house.topDonor,
                        "totalSupportLucci" => Clubs.Grouped(house.myDonations),
                        _ => name.StartsWith("supportLucci") ? Clubs.Money(book.Rules.donations.ElementAtOrDefault(name[^1] - '0')) : name.StartsWith("supportDate") ? house.donations.ElementAtOrDefault(name[^1] - '0') is { } on ? Clubs.Date(on.createdAt)[5..] : ""
                            : name.StartsWith("supportRid") ? house.donations.ElementAtOrDefault(name[^1] - '0') is { } gave ? $"{gave.nickname}  {Clubs.Money(gave.amount)}" : "" : null,
                    },
                    name => name switch
                    {
                        "btn_clubHQ" => (() => facility = 0, false, false, Clubs.Facilities[0]), "btn_racingCenter" => (() => facility = 1, false, false, Clubs.Facilities[1]), "btn_riderCenter" => (() => facility = 2, false, false, Clubs.Facilities[2]),
                        "btn_clubBank" => (() => facility = 3, false, false, Clubs.Facilities[3]), "upgrade" => (Upgrade, !book.MayUpgrade(facility), false, "升级"), "changeClubName" => (Rename, !manages, false, "俱乐部名称变更"),
                        "changeClubMark" => (SetMark, !manages, false, "俱乐部徽章变更"), "support" => (Donate, house.donatedToday, false, "进行捐助"), _ => null,
                    },
                    (name, node, at) =>
                    {
                        if (name == "clubMark") Mark(b, club.mark, club.frame, at, true);
                        else if (name == "clubMarksub") Mark(b, club.mark, club.frame, at);
                        else if (name.StartsWith("slot")) b.Tree(node, Slot(name[4] - '0'));
                        else if (name.StartsWith("checkBtn"))
                        {
                            int i = name[^1] - '0';
                            Radio(b, at, 16, 5, 0xffffff, 0xffd640, donation == i);
                            b.Press(Clubs.Money(book.Rules.donations.ElementAtOrDefault(i)), at.x, at.y, at.width, at.height, () => donation = i);
                        }
                        else return false;
                        return true;
                    });
            }

            /// <summary>One of the things that the club gives its members every day.</summary>
            Easel.Hooks Slot(int i) => new()
            {
                common = true, visible = (name, _) => name switch { "item" => false, "received" => book.Opened(i) && book.Got(i), "closed" => !book.Opened(i), _ => name.StartsWith("rewardButton") ? book.Opened(i) && !book.Got(i) : null },
                label = name => name == "stockName" ? book.WelfareOf(i)?.name ?? "活动道具（暂无）" : null,
                button = name => name.StartsWith("rewardButton") ? (() => Take(i), false, false, book.WelfareOf(i).name) : null,
            };

            async void Take(int slot)
            {
                string got = null;
                if (!await Do(async () => got = await book.Welfare(slot))) return;
                board.Again();
                Told($"已获得[{got}]。");
            }

            async void Donate()
            {
                long amount = book.Rules.donations.ElementAtOrDefault(donation);
                if (amount == 0 || !await Asked($"确认要向俱乐部捐助{Clubs.Money(amount)}金币吗？") || !await Do(() => book.Donate(amount))) return;
                board.Again();
                Told($"已向俱乐部捐助{Clubs.Money(amount)}金币。");
            }

            async void Upgrade()
            {
                int which = facility, next = book.Next(which);
                if (!await Asked(book.UpgradeQuestion(which)) || !await Do(() => book.Upgrade(which))) return;
                board.Again();
                Told($"升级至LV {next} {Clubs.Facilities[which]}！");
            }

            async void Rename()
            {
                if (await Prompt("俱乐部名称变更", book.House.club.name, book.Rules.nameMax, $"变更时消耗俱乐部预算 {Clubs.Money(book.Rules.nameChangeLucci)}金币。最少2字，最多10字。") is not { } text || !await Do(() => book.Rename(text))) return;
                board.Again();
                Told("俱乐部名称已变更。");
            }

            // ---- the dialogs

            /// <summary>Asks for a line of words; null when it is left.</summary>
            async Awaitable<string> Prompt(string title, string value, int most, string info = null)
            {
                string answer = null;
                bool done = false;
                InputField line = null;
                void Yes() { answer = line.text; done = true; }
                void No() => done = true;
                var box = of.Raise(title, No, Yes);
                var tree = Social["clubPrompt"];
                Board(box, "Window", b => b.Tree(tree, new Easel.Hooks
                {
                    common = true, label = name => name == "" ? title : null,
                    draw = (name, _, at) => { if (name == "edit") b.Frame("DefaultEdit", 0, at.x, at.y, at.width, at.height); else if (name == "info") Lined(b, info ?? $"最多可输入{most}字", at, 14, 0x486aa3); else return false; return true; },
                    button = name => name switch { "ok" => (Yes, false, false, "确定"), "cancel" => (No, false, false, "取消"), _ => null },
                })).Now();
                line = Field(box, WebWindows.Find(tree, "edit"), false, most, value, true, Ink);
                line.ActivateInputField();
                while (box && !done) await Awaitable.NextFrameAsync();
                Lower(box);
                return answer;
            }

            async void Applicants()
            {
                ClubMember[] all = null;
                if (!await Do(async () => all = await book.Applicants())) return;
                int at = 0;
                Easel list = null;
                RectTransform box = null;
                void Leave() => Lower(box);
                async void Decide(ClubMember one, bool yes)
                {
                    if (!await Do(async () => all = await book.Decide(one.accountId, yes)) || !box) return;
                    at = Mathf.Min(at, Math.Max(0, (all.Length - 1) / Rows));
                    list.Again();
                    board.Again();
                }
                box = of.Raise("申请加入俱乐部", Leave, Leave);
                list = Board(box, "Window", b =>
                {
                    int sheets = Math.Max(1, (all.Length + Rows - 1) / Rows);
                    b.Tree(Social["clubWaiting"], new Easel.Hooks
                    {
                        common = true, label = name => name == "page" ? $"{at + 1} / {sheets}" : null,
                        after = (name, place) => { if (name == "waitingCrewLists" && all.Length == 0) Lined(b, "无申请加入人员。", place, 16, Ink, 0, 4, true); },
                        button = name => name switch { "prevPage" => (() => at--, at == 0, false, "上一页"), "nextPage" => (() => at++, at == sheets - 1, false, "下一页"), "ok" => (Leave, false, false, "确定"), _ => null },
                        draw = (name, _, place) =>
                        {
                            if (!name.StartsWith("waitingCrew_")) return false;
                            if (all.ElementAtOrDefault(at * Rows + int.Parse(name[12..])) is { } one) b.Tree(Social["clubWaitingRow"], new Easel.Hooks
                            {
                                common = true, visible = (part, _) => part == "glove" ? false : null, label = part => part switch { "level" => $"Lv.{one.level}", "rid" => one.nickname, _ => null },
                                button = part => part switch { "accept" => (() => Decide(one, true), false, false, "同意 " + one.nickname), "rejection" => (() => Decide(one, false), false, false, "拒绝 " + one.nickname), _ => null },
                            }, place.x, place.y);
                            return true;
                        },
                    });
                });
                list.Now();
            }

            void Change(ClubMember one)
            {
                int grade = one.grade;
                RectTransform box = null;
                void Leave() => Lower(box);
                async void Kick()
                {
                    if (!await Asked($"确认要踢除[{one.nickname}]会员吗？") || !await Do(() => book.Kick(one.accountId))) return;
                    Leave();
                    board.Again();
                }
                async void Yes()
                {
                    if (grade != one.grade && !await Do(() => book.Grade(one.accountId, grade))) return;
                    Leave();
                    board.Again();
                }
                box = of.Raise("俱乐部会员等级变更", Leave, Yes);
                Board(box, "Window", b => b.Tree(Social["clubCrew"], new Easel.Hooks
                {
                    common = true, label = name => name switch { "rid" => one.nickname, "crewGrade" => "现在是" + Clubs.GradeName(one.grade), _ => null },
                    after = (name, at) =>
                    {
                        int to = name switch { "managerGradeBtn" => Clubs.Manager, "firstMemberGradeBtn" => Clubs.First, "memberGradeBtn" => Clubs.Member, _ => 0 };
                        if (to == 0) return;
                        Radio(b, at, 14, 4, 0x546481, 0x2481ff, grade == to);
                        b.Press(Clubs.GradeName(to), at.x, at.y, at.width, at.height, () => grade = to, book.Me.grade != Clubs.Master);
                    },
                    button = name => name switch { "kickOut" => (Kick, false, false, "踢除"), "ok" => (Yes, false, false, "确定"), "cancel" => (Leave, false, false, "取消"), _ => null },
                })).Now();
            }

            void SetMark()
            {
                const int page = 24, across = 6;
                var (club, marks, frames) = (book.House.club, book.OpenMarks, book.OpenFrames);
                int mark = club.mark, frame = club.frame, at = 0, sheets = Math.Max(1, (marks.Length + page - 1) / page);
                RectTransform box = null;
                void Leave() => Lower(box);
                async void Yes()
                {
                    if (!await Do(() => book.SetMark(mark, frame))) return;
                    Leave();
                    board.Again();
                    Told("俱乐部徽章已变更。");
                }
                box = of.Raise("俱乐部徽章变更", Leave, Yes);
                Board(box, "Window", b => b.Tree(Social["clubMarks"], new Easel.Hooks
                {
                    common = true, label = name => name == "page" ? $"{at + 1} / {sheets}" : null,
                    button = name => name switch
                    {
                        "frameNext" => (() => frame = Clubs.After(frames, frame), false, false, "切换标志框"), "prevPage" => (() => at--, at == 0, false, "上一页"), "nextPage" => (() => at++, at == sheets - 1, false, "下一页"),
                        "ok" => (Yes, false, false, "变更"), "cancel" => (Leave, false, false, "取消"), _ => null,
                    },
                    draw = (name, _, place) =>
                    {
                        if (name == "preview") Mark(b, mark, frame, place);
                        else if (name == "info") Lined(b, $"变更时消耗俱乐部预算 {Clubs.Money(book.Rules.markChangeLucci)}金币。|当前预算 {Clubs.Money(club.budget)}金币。", place, 14, Ink);
                        else if (name != "markGrid") return false;
                        else for (int i = 0; i < page && at * page + i < marks.Length; i++)
                        {
                            var one = marks[at * page + i];
                            float x = place.x + i % across * 100, y = place.y + i / across * 125;
                            b.Fill(x, y, 96, 120, one.id == mark ? 0x2481ff : 0x2a3750, one.id == mark ? 0.25f : 0.08f);
                            Mark(b, one.id, frame, new Rect(x + 13, y + 6, 70, 70));
                            Lined(b, "Lv" + one.level, new Rect(x, y + 90, 96, 20), 14, Ink, 0);
                            b.Press($"徽章 {one.id}", x, y, 96, 120, () => mark = one.id);
                        }
                        return true;
                    },
                })).Now();
            }
        }
    }
}
