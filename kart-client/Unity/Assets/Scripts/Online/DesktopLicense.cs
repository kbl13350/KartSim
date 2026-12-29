using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;

namespace KartClient
{
    /// <summary>驾照考试 of the 单人游戏 page (drawRiderSchool of ui/main-menu-view.ts) with its windows (timeattack/ready-license.ts).</summary>
    sealed partial class DesktopPages
    {
        const int Locked = 0x676767, Lit = 0x1088c7, Fact = 0x486aa3;
        static readonly int[] cardInks = { Ink, Lit, 0x304951, Locked };
        static WebWindows SchoolArt => WebWindows.Of("school");
        Easel licenseBoard;

        /// <summary>One of the pages of 单人游戏 with the row of categories over it. They were all written down with 计时赛 chosen, so its button and that of the replays come from the original's own tree.</summary>
        Easel CategoryPage(string category, string title, string name, Action<Easel> paint)
        {
            Open(() => { }, "single");
            Categories(category);
            WebParts.Word(page, "单人游戏", 143, 157, 24, 0xffffff);
            WebParts.Word(page, title, 1084, 156, 20, 0xffffff, TextAnchor.MiddleCenter);
            var board = Easel.On(page, name, paint);
            board.from = SchoolArt;
            board.Now();
            PageFocus(() => BarStops().Concat(Named(page, Row.Select(button => "›" + button.label).ToArray())));
            if (toast) toast.SetAsLastSibling();
            return board;
        }

        static IEnumerable<SoloButton> Row => Solo.Data.menus["timeattack"].Where(one => !one.key.StartsWith("cats:"));

        void Categories(string chosen)
        {
            var looks = new[] { "cat_timeAttack", "cat_replay" }.ToDictionary(name => name, ReplayArt);
            Solo.Page(page, "replays", false, "garage/ta/replays");
            foreach (var button in Row)
            {
                string name = button.key[(button.key.IndexOf(':') + 1)..];
                WebParts.Button(page, "›" + button.label, state =>
                {
                    if (name == chosen) state = 2;
                    return looks.TryGetValue(name, out var own) ? "garage/" + own[state] : WebParts.Looks(Solo.Menu(page, button.picture))(state);
                }, button.at[0], button.at[1], button.at[2], button.at[3], MenuPress(button));
            }
        }

        // ---- the page

        private protected override void OpenSchool(int? level = null) { if (level is >= 1 and <= License.Pro) School.Wanted = level; Go("license"); }

        void ShowLicense()
        {
            licenseBoard = CategoryPage("cat_riderSchool", License.Title, "License", DrawLicense);
            AskLicense();
        }

        async void AskLicense()
        {
            var board = licenseBoard;
            bool wanted = School.Wanted != null;
            try { await School.Load(); }
            catch (ServerException refused) when (!refused.EndsLogin) { Tell("驾照考试读取失败：" + License.Told(refused)); }
            catch (ServerException) { }
            catch (Exception error) when (error is IOException or InvalidDataException) { Tell("驾照考试读取失败：" + error.Message); }
            if (!board) return;
            board.Again();
            if (wanted && School.State != null && School.Lock(School.Level) is { } locked) Tell(locked);
        }

        /// <summary>After a race and after what was earned: the page as it is now, and what is to be said.</summary>
        void LicenseSaid(string text)
        {
            if (licenseBoard) licenseBoard.Again();
            if (!string.IsNullOrEmpty(text)) Inform(License.Title, text);
        }

        void DrawLicense(Easel b)
        {
            var school = School;
            int level = school.State == null ? 1 : school.Level;
            b.Tree(LicenseCards, new Easel.Hooks
            {
                visible = (name, _) => name.StartsWith("clearLevel") ? school.State != null && school.Taken(name[^1] - '0') : null,
                button = name =>
                {
                    if (!name.StartsWith("riderSchool_Level")) return null;
                    int of = name[^1] - '0';
                    return (() =>
                    {
                        if (school.State == null) return;
                        school.Level = of;
                        if (school.Lock(of) is { } why) Tell(why);
                        b.Again();
                    }, false, of == level, null);
                },
            });
            if (school.State == null) { b.Mid("正在读取驾照信息…", 1084, 464, 18, Ink); return; }
            string locked = school.Lock(level);
            if (level < License.Pro || locked != null)
            {
                b.Tree(SchoolArt["page"], new Easel.Hooks
                {
                    label = name => name == "licenseInfo1" && level < License.Pro ? "* 完成所有任务后，点击下方的“获得驾照”按钮。" : null,
                    button = name => name == "updateLevel" ? (() => TakeLicense(level), !school.CanTake(level), false, null) : null,
                    after = (name, at) => { if (name == "grid" && level < License.Pro) DrawLessons(b, at, school.Steps(level), locked); },
                });
                if (level == License.Pro) b.Mid(locked, 1084, 351, 18, Ink);
                return;
            }
            DrawPro(b);
        }

        /// <summary>The licences at the left.</summary>
        static WebNode LicenseCards => WebWindows.Find(WebWindows.Find(SchoolArt["menu"], "riderSchoolPop"), "cats");

        void DrawLessons(Easel b, Rect grid, LicenseView[] lessons, string locked)
        {
            foreach (var lesson in lessons)
            {
                string name = $"{lesson.index + 1}. {lesson.step.name}";
                float x = grid.x, y = grid.y + lesson.index * 78;
                int state = b.StateOf(name, !lesson.open);
                b.Frame("RiderSchoolButton", state, x, y, 750, 74);
                if (SchoolPack.Of(SchoolBook.Name).Picture($"{lesson.step.icon}_{state + 1}") is { } icon) b.Draw(icon, x + 41 - icon.width / 2f, y + 39 - icon.height / 2f, icon.width, icon.height);
                b.From($"{lesson.index + 1}. {GameLanguage.Translate(lesson.step.name)}", x + 83, y + 37, 20, cardInks[state]);
                b.Upto(License.Detail(lesson), x + 620, y + 37, 14, lesson.open ? Fact : 0x828282);
                if (lesson.cleared) b.Art("img_clearIcon_list", x + 674, y + 1);
                b.Press(name, x, y, 750, 74, () => ShowLesson(lesson, School.Level), !lesson.open);
            }
            if (locked != null) b.Mid(locked, grid.center.x, grid.y + 450, 16, 0xc83c3c);
        }

        void DrawPro(Easel b)
        {
            var school = School;
            bool qualified = school.State.qualified;
            var lessons = school.Steps(License.Pro);
            LicenseQualify Row(string name, string what) => name.StartsWith(what) ? school.Table.pro.qualify.ElementAtOrDefault(name[^1] - '0') : null;
            LicenseView Board(string name) => name is "button0" or "button1" ? lessons.ElementAtOrDefault(name[^1] - '0') : null;
            b.Tree(SchoolArt[qualified ? "pro2" : "pro1"], new Easel.Hooks
            {
                label = name => Row(name, "proTrackName") is { } what ? License.QualifyTitle(what) : Row(name, "proTrackRecord") is { } run ? school.QualifyRecord(run) : name == "mainEmblemText" ? "" : null,
                button = name => name switch
                {
                    "updateLevel" => (() => TakeLicense(License.Pro), !school.CanTake(License.Pro), false, null),
                    "rewardEmblem" => (ClaimEmblem, !school.CanClaim, false, null),
                    _ => Board(name) is { } lesson ? (() => ShowLesson(lesson, License.Pro), !lesson.open, false, null) : null,
                },
                after = (name, at) =>
                {
                    if (name == "mainEmblem0" && SchoolPack.Of(SchoolBook.Name).Picture("emblem") is { } picture) b.Draw(picture, at.x, at.y, at.width, at.height);
                    if (name == "mainEmblemText")
                    {
                        var lines = school.EmblemText.Split('|');
                        for (int i = 0; i < lines.Length; i++) b.From(lines[i], at.x, at.y + i * 24 + 11, 16, Ink);
                    }
                    // The picture that a row lies on is what one presses.
                    if (Row(name, "proTrackName") is { } what)
                    {
                        string title = "资格审核：" + License.QualifyTitle(what);
                        float y = at.y - 40;
                        if (b.StateOf(title) != 0) foreach (var (rx, ry, wide, high) in new[] { (722, y, 724, 2), (722, y + 28, 724, 2), (722, y + 2, 2, 26), (1444, y + 2, 2, 26) }) b.Fill(rx, ry, wide, high, Lit, 0.9f);
                        b.Press(title, 722, y, 724, 30, () => StartQualify(what));
                    }
                    if (Board(name) is not { } lesson) return;
                    if (lesson.cleared) b.Art("img_clearIcon", at.x + 529, at.y + 61);
                    string text = $"{GameLanguage.Translate(lesson.step.name)}    {GameLanguage.Translate(License.Detail(lesson, License.Pro))}";
                    b.From(text, at.x + 24, at.yMax - 30, 18, 0, alpha: 0.8f);
                    b.From(text, at.x + 24, at.yMax - 31, 18, 0xffffff);
                    if (!lesson.open) b.Fill(at.x, at.y, at.width, at.height, 0xffffff, 0.45f);
                },
            });
            if (!qualified) b.From("* 点击完成条件，即可用标准速度进行资格审核计时赛。", 713, 676, 16, Ink);
            if (school.Until is { } until) b.From(until, 713, 638, 16, Lit);
        }

        // ---- a lesson

        /// <summary>Enter and F5, which start what a window is about.</summary>
        sealed class StartKeys : MonoBehaviour
        {
            public Action start;
            void Update()
            {
                if (Keyboard.current is not { } keys || !keys.f5Key.wasPressedThisFrame && !keys.enterKey.wasPressedThisFrame && !keys.numpadEnterKey.wasPressedThisFrame) return;
                enabled = false;
                start();
            }
        }

        void ShowLesson(LicenseView lesson, int level)
        {
            var (step, pack) = (lesson.step, SchoolPack.Of(SchoolBook.Name));
            var window = OpenWindow(Shut);
            WebUi.Fill(window, 0, 0, 1600, 900, Color.clear, true);
            void Start() { Shut(); StartLicense(() => School.Race(step, level, LicenseSaid)); }
            window.gameObject.AddComponent<StartKeys>().start = Start;
            var board = Easel.On(window, "Lesson", b => b.Tree(SchoolArt["lesson"], new Easel.Hooks
            {
                visible = (name, node) => name switch { "subjectTime" => License.SubjectTime(step) != null, "clearMark" => lesson.cleared, _ => null },
                label = name => name switch
                {
                    "subjectName" => License.Subject(lesson, level), "subjectTime" => License.SubjectTime(step), "rewardStockName" => School.Reward(step), "missionTitle" => step.name,
                    "subjectDesc1" or "subjectDesc2" => "", _ => null,
                },
                button = name => name switch { "시작" => (Start, false, false, "开始"), "goBackButton" => (Shut, false, false, "关闭"), _ => null },
                draw = (name, node, at) =>
                {
                    if (name.StartsWith("subjectTexture") || name == "missionIcon")
                    {
                        string file = name == "missionIcon" ? License.Icon(step, level) + "_1" : $"{step.step}_{name[^1]}";
                        if (pack.Picture(file) is { } picture) b.Draw(picture, at.x, at.y, at.width, at.height);
                        return true;
                    }
                    if (!name.StartsWith("subjectDesc") || name.Length == 11) return false;
                    var lines = b.Broken(License.Briefing(step, name[^1] - '0'), 14, at.width).Split('|');
                    for (int i = 0; i < lines.Length; i++) b.From(lines[i], at.x, at.y + i * 18 + 7, 14, 0xffffff, 0, 0.85f);
                    return true;
                },
            }));
            board.from = SchoolArt;
            board.Now();
        }

        /// <summary>Leaves the page for a race of the school or the story.</summary>
        void StartLicense(Func<SoloTask> task)
        {
            try { LeaveForTask("license", task()); }
            catch (InvalidDataException error) { Inform(License.Title, $"{License.Title}：{error.Message}"); }
        }

        void LeaveForTask(string back, SoloTask task)
        {
            (view, desk.ToRace, tipsOpen) = (back, true, false);
            menus.RaceTask(task);
        }

        void StartQualify(LicenseQualify what)
        {
            if (School.QualifyLock is { } why) Inform(License.Title, why);
            else if (!School.State.qualified) StartLicense(() => School.Qualify(what, LicenseSaid));
        }

        // ---- what is earned

        async void TakeLicense(int level)
        {
            var board = licenseBoard;
            var (until, refused) = await School.Take(level);
            if (!board || board != licenseBoard) return;
            board.Again();
            if (refused != null) LicenseSaid(refused); else ShowLicenseCard(level, until);
        }

        async void ClaimEmblem()
        {
            var board = licenseBoard;
            string said = await School.ClaimEmblem();
            if (board && board == licenseBoard) LicenseSaid(said);
        }

        void ShowLicenseCard(int level, long until)
        {
            var me = server.Me.account;
            var window = OpenWindow(Shut);
            WebUi.Fill(window, 0, 0, 1600, 900, Color.clear, true);
            window.gameObject.AddComponent<StartKeys>().start = Shut;
            var board = Easel.On(window, "Card", b => b.Tree(SchoolArt["licence"], new Easel.Hooks
            {
                visible = (name, _) => name switch { "level" => level != License.Pro, "pro" => level == License.Pro, "updateLevelText" => true, _ => null },
                label = name => name switch
                {
                    "capWnd" => SchoolPack.Of(SchoolBook.Name).Text("updateLevelCaption"), "name" => "", "createTime" => License.Date(me.createdAt)[..10],
                    "level" => License.Name(level) + "驾照", "proLevelExpire" => until > 0 ? License.Date(until) : "", "updateLevelText" => "", _ => null,
                },
                button = name => name == "OK" ? (Shut, false, false, "确定") : null,
                draw = (name, _, at) =>
                {
                    if (name == "name") { b.From(me.nickname, at.x, at.center.y, 14, 0, literal: true); return true; }
                    if (name == "bg" && SchoolPack.Of(SchoolBook.Name).Picture("card" + level) is { } card) b.Draw(card, at.x, at.y, at.width, at.height);
                    if (name != "updateLevelText") return false;
                    var lines = License.CardText(level).Split('|');
                    for (int i = 0; i < lines.Length; i++) b.Mid(lines[i], at.center.x, at.center.y + (i - (lines.Length - 1) / 2f) * 16, 14, 0);
                    return true;
                },
                picture = name => name == "bg" ? "" : null,
            }));
            board.from = SchoolArt;
            board.Now();
        }
    }
}
