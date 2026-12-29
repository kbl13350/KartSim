using System;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>驾照考试 on a phone: a part of the page 计时赛 with the lessons of each licence, and the lesson's own window.</summary>
    public partial class OnlinePages
    {
        (string of, License license) school;
        /// <summary>驾照考试 of the account that is logged in.</summary>
        private protected License School
        {
            get
            {
                string of = server.Me?.account?.username;
                if (school.license == null || school.of != of) school = (of, new License(server, () => Outfit));
                return school.license;
            }
        }

        static readonly Color[] levelInks = { new(1, 0.62f, 0.1f), new(0.12f, 0.72f, 0.24f), new(0.15f, 0.62f, 0.98f), new(0.94f, 0.24f, 0.14f), new(0.42f, 0.2f, 0.72f), new(0.86f, 0.2f, 0.5f) };

        /// <summary>Waits for what a part of the page needs; true while it is still the page. `fetch` twice: what is known already is shown meanwhile.</summary>
        async Awaitable<bool> Fetched(Func<Awaitable> fetch, bool known, string waiting, Func<Exception, string> trouble)
        {
            var from = page;
            var waits = known ? null : Label(waiting, page, Center, new Vector2(Inner / 2, 0), new Vector2(SoloRight + SoloWide, 60), 27, TextAnchor.MiddleCenter, Soft);
            try { await fetch(); }
            catch (Exception error) when (error is ServerException or IOException or InvalidDataException)
            {
                if (page == from && error is not ServerException { EndsLogin: true }) { if (waits) waits.text = trouble(error); else Tell(trouble(error)); }
                return false;
            }
            if (page != from) return false;
            if (waits) UnityEngine.Object.Destroy(waits.gameObject);
            return true;
        }

        /// <summary>From 任务 and 活动: the page of this licence.</summary>
        private protected virtual void OpenSchool(int? level = null) { if (level is >= 1 and <= License.Pro) School.Wanted = level; ShowSolo(soloTrack ?? Content.Track("village_R01"), "license"); }

        async void ShowSchool()
        {
            if (!server.LoggedIn) { SoloNote(SoloPanel(96, 20), "请先登录。"); return; }
            bool known = School.State != null, wanted = School.Wanted != null;
            if (known) SchoolParts();
            if (!await Fetched(School.Load, known, "正在读取驾照信息…", error => "驾照考试读取失败：" + (error is ServerException refused ? License.Told(refused) : error.Message))) return;
            if (known && !dialog) SoloAgainOnce(); else if (!known) SchoolParts();
            if (wanted && School.Lock(School.Level) is { } locked) Tell(locked);
        }

        /// <summary>The page once more with what has come, unless a window is open over it.</summary>
        void SoloAgainOnce()
        {
            var body = page.Find("School");
            if (body) UnityEngine.Object.DestroyImmediate(body.gameObject);
            SchoolParts();
        }

        static readonly Color QuietOff = new(0.25f, 0.28f, 0.36f);

        void SchoolParts()
        {
            var school = School;
            var body = Stretch("School", page);
            float wide = page.rect.width - Inner - 18, step = wide / License.Pro, fit = Mathf.Min(1, step / 200);
            for (int i = 1; i <= License.Pro; i++)
            {
                int level = i;
                bool on = level == school.Level, open = school.Lock(level) == null;
                if (on) Round(At("On", body, TopLeft, new Vector2(Inner + (level - 1) * step - 5, -89), new Vector2(step, 94)), Yellow, YellowDeep, 14);
                var tab = At("Level", body, TopLeft, new Vector2(Inner + (level - 1) * step, -94), new Vector2(step - 10, 84));
                var ink = open ? levelInks[level - 1] : new Color(0.42f, 0.46f, 0.55f);
                var shape = Round(tab, on ? ink : ink * new Color(0.72f, 0.72f, 0.78f), ink * (on ? new Color(0.8f, 0.8f, 0.85f) : new Color(0.52f, 0.52f, 0.6f)), 10);
                Label(License.Name(level), tab, new Vector2(0, 0.5f), new Vector2(18, 0) * fit, new Vector2(step - 10 - 90 * fit, 70), (int)(40 * fit), TextAnchor.MiddleLeft, Color.white, true).Fitted();
                Label(school.Taken(level) ? "✓" : "驾照", tab, new Vector2(1, 0.5f), new Vector2(-16, 0) * fit, new Vector2(70, 60), (int)((school.Taken(level) ? 44 : 24) * fit), TextAnchor.MiddleRight, school.Taken(level) ? Gold : Color.white);
                Clickable(shape, () =>
                {
                    school.Level = level;
                    if (school.Lock(level) is { } why) Tell(why);
                    SoloAgainOnce();
                });
            }

            int shown = school.Level;
            string locked = school.Lock(shown);
            bool pro = shown == License.Pro, qualify = pro && locked == null && !school.State.qualified;
            var panel = Stretch("Lessons", body);
            (panel.anchorMin, panel.offsetMin, panel.offsetMax) = (Vector2.zero, new Vector2(Inner, 124), new Vector2(-18, -192));
            Round(panel, Dark, DarkBelow, 10).raycastTarget = true;
            Canvas.ForceUpdateCanvases();
            float high = panel.rect.height, room = panel.rect.width;
            if (locked != null) Label(locked, panel, Bottom, new Vector2(0, 8), new Vector2(room - 40, 40), 26, TextAnchor.MiddleCenter, Gold);
            if (qualify) SchoolQualify(panel, room, high);
            else if (!pro || locked == null)
            {
                var steps = school.Steps(shown);
                int rows = pro ? 2 : 3;
                float line = (high - 16 - (locked != null ? 44 : 0)) / rows, half = pro ? room - 24 : (room - 36) / 2;
                foreach (var lesson in steps)
                    SchoolRow(At("Lesson", panel, TopLeft, new Vector2(12 + lesson.index / rows * (half + 12), -10 - lesson.index % rows * line), new Vector2(half, line - 10)), lesson, shown);
            }

            Label(qualify ? "* 点击完成条件，即可用标准速度进行资格审核计时赛。\n* 完成所有任务后，点击“获得徽章”按钮。" : pro ? "* 获得PRO驾照后可维持90天。\n* 单数月的每月1号任务会进行重置，可更新驾照。" + (school.Until is { } until ? "\n" + until : "")
                : "* 完成任务后可挑战下一阶段任务。\n* 完成所有任务后，点击“获得驾照”按钮。", body, BottomLeft, new Vector2(Inner + 6, 18), new Vector2(wide - 320, 94), 24, TextAnchor.MiddleLeft, Soft).Fitted();
            bool can = qualify ? school.CanClaim : school.CanTake(shown);
            Push(body, qualify ? "获得徽章" : "获得驾照", BottomRight, new Vector2(-18, 20), new Vector2(290, 86), can ? Look.Main : Look.Off, 38, () =>
            {
                if (!can) { Tell("完成所有任务后才能获得" + (qualify ? "徽章。" : "驾照。")); return; }
                if (qualify) Run(async () => { string said = await school.ClaimEmblem(); SoloAgainOnce(); SoloSay(License.Title, said); });
                else Run(async () =>
                {
                    var (last, refused) = await school.Take(shown);
                    SoloAgainOnce();
                    if (refused != null) SoloSay(License.Title, refused); else SchoolCard(shown, last);
                });
            }, can);
        }

        static Texture2D SchoolPicture(string name) => SchoolPack.Of(SchoolBook.Name).Picture(name);

        static void SchoolImage(Transform parent, Texture2D picture, Vector2 corner, Vector2 at, Vector2 size)
        {
            if (!picture) return;
            var image = At("Picture", parent, corner, at, size).gameObject.AddComponent<RawImage>();
            (image.texture, image.raycastTarget) = (picture, false);
        }

        void SchoolRow(RectTransform row, LicenseView lesson, int level)
        {
            var size = row.sizeDelta;
            var ground = Round(row, lesson.open ? Color.white : new Color(0.6f, 0.64f, 0.72f), lesson.open ? new Color(0.84f, 0.9f, 1) : new Color(0.52f, 0.56f, 0.64f), 8);
            float side = Mathf.Min(size.y - 20, 120);
            SchoolImage(row, SchoolPicture($"{License.Icon(lesson.step, level)}_{(lesson.open ? 1 : 4)}"), new Vector2(0, 0.5f), new Vector2(12, 0), new Vector2(side, side));
            Label($"{lesson.index + 1}. {GameLanguage.Translate(lesson.step.name)}", row, new Vector2(0, 0.5f), new Vector2(side + 28, 24), new Vector2(size.x - side - 150, 46), 32, TextAnchor.MiddleLeft, Ink, true).Fitted();
            string detail = License.Detail(lesson, level);
            if (InLines(detail, 25, size.x - side - 150).Count > 1) detail = detail.Replace("  最佳", "\n最佳");
            Label(detail, row, new Vector2(0, 0.5f), new Vector2(side + 28, -39), new Vector2(size.x - side - 150, 66), 25, TextAnchor.UpperLeft, lesson.open ? Quiet : QuietOff).Fitted();
            if (lesson.cleared) Label("过关", row, new Vector2(1, 0.5f), new Vector2(-14, 0), new Vector2(100, 50), 32, TextAnchor.MiddleRight, new Color(0.9f, 0.3f, 0.1f), true);
            else Label(lesson.open ? "›" : "未开放", row, new Vector2(1, 0.5f), new Vector2(-16, 0), new Vector2(100, 60), lesson.open ? 60 : 24, TextAnchor.MiddleRight, Ink);
            if (lesson.open) Clickable(ground, () => SchoolLesson(lesson, level));
        }

        /// <summary>The three runs that open the PRO lessons.</summary>
        void SchoolQualify(RectTransform panel, float room, float high)
        {
            var school = School;
            SchoolImage(panel, SchoolPicture("emblem"), TopLeft, new Vector2(18, -12), new Vector2(96, 96));
            Label(school.EmblemText.Replace('|', '\n'), panel, TopLeft, new Vector2(132, -8), new Vector2(room - 150, 104), 25, TextAnchor.MiddleLeft, Color.white).Fitted();
            float line = (high - 128) / school.Table.pro.qualify.Length;
            for (int i = 0; i < school.Table.pro.qualify.Length; i++)
            {
                var what = school.Table.pro.qualify[i];
                var row = At("Condition", panel, TopLeft, new Vector2(12, -120 - i * line), new Vector2(room - 24, line - 10));
                var ground = Round(row, Color.white, new Color(0.84f, 0.9f, 1), 8);
                Label($"完成条件 {i + 1}", row, TopLeft, new Vector2(18, -4), new Vector2(300, 36), 24, TextAnchor.MiddleLeft, Quiet);
                Label(License.QualifyTitle(what), row, BottomLeft, new Vector2(18, 6), new Vector2(room - 420, line - 50), 28, TextAnchor.MiddleLeft, Ink).Fitted();
                Label("我目前的记录　" + school.QualifyRecord(what), row, new Vector2(1, 0.5f), new Vector2(-18, 0), new Vector2(350, 50), 26, TextAnchor.MiddleRight, school.Reached(what) ? new Color(0.1f, 0.55f, 0.2f) : Ink).Fitted();
                Clickable(ground, () => SchoolRace(() => school.Qualify(what, SchoolSaid)));
            }
        }

        // A phone has buttons where the lessons name keys, and where their pictures (376 by 150) show some.
        static readonly (string key, string button)[] schoolWords =
        {
            (" Ctrl ", "道具键"), (" Ctrl", "道具键"), (" Shift ", "漂移键"), ("按 Alt 键的话", "点一下第二格道具的话"), ("按z键变更", "点带问号的按钮变更"), ("调整前进键降低速度", "按刹车键降低速度"),
        };
        static readonly (string button, Rect at, string pictures)[] schoolKeys =
        {
            ("道具", new(308, 107, 58, 31), "2_2 8_2 19_2 20_2"), ("加速", new(308, 107, 58, 31), "6_2 10_2 17_2"), ("道具", new(25, 57, 58, 31), "4_1 4_2"), ("道具", new(10, 107, 58, 31), "5_1 9_2 11_1"),
            ("DRIFT", new(213, 114, 51, 25), "6_1 10_1 17_1"), ("换位", new(160, 56, 56, 36), "8_1"), ("变更", new(166, 56, 44, 36), "19_1"),
        };

        void SchoolLesson(LicenseView lesson, int level)
        {
            var step = lesson.step;
            var shade = new Color(0.04f, 0.07f, 0.18f, 0.82f);
            var card = Window(License.Subject(lesson, level), Over(shade, shade), new Vector2(1180, 660));
            for (int half = 1; half <= 2; half++)
            {
                float x = 34 + (half - 1) * 564;
                string name = $"{step.step}_{half}";
                SchoolImage(card, SchoolPicture(name), TopLeft, new Vector2(x, -96), new Vector2(548, 219));
                foreach (var (button, at, pictures) in schoolKeys.Where(one => one.pictures.Split(' ').Contains(name)))
                {
                    var key = At("Key", card, TopLeft, new Vector2(x + at.x * 548 / 376, -96 - at.y * 219 / 150), at.size * 548 / 376);
                    Label(button, Framed(key, new Color(0.04f, 0.05f, 0.08f), new Color(1, 0.83f, 0), new Color(1, 0.72f, 0), 2, 2), Center, Vector2.zero, key.sizeDelta, button.Length > 2 ? 21 : 26, TextAnchor.MiddleCenter, new Color(0.09f, 0.07f, 0.01f));
                }
                Label(schoolWords.Aggregate(License.Briefing(step, half), (words, one) => words.Replace(one.key, one.button)), card, TopLeft, new Vector2(x, -324), new Vector2(548, 120), 26, TextAnchor.UpperLeft, Ink).Wrapped();
            }
            Label("挑战阶段完成奖励", card, BottomLeft, new Vector2(34, 128), new Vector2(360, 38), 24, TextAnchor.MiddleLeft, Quiet);
            Label(GameLanguage.Translate(School.Reward(step)) + (lesson.cleared ? "　（已领取）" : ""), card, BottomLeft, new Vector2(34, 84), new Vector2(560, 44), 29, TextAnchor.MiddleLeft, Ink).Fitted();
            if (License.SubjectTime(step) is { } time) Label(time, card, BottomLeft, new Vector2(34, 38), new Vector2(560, 44), 29, TextAnchor.MiddleLeft, new Color(0.9f, 0.35f, 0.1f)).Fitted();
            Push(card, "关闭", BottomRight, new Vector2(-330, 30), new Vector2(200, 94), Look.Second, 34, Close);
            Push(card, "开始", BottomRight, new Vector2(-30, 30), new Vector2(284, 94), Look.Main, 42, () => { Close(); SchoolRace(() => School.Race(step, level, SchoolSaid)); }, true);
        }

        void SchoolRace(Func<SoloTask> task)
        {
            if (School.State.qualified || School.QualifyLock == null || School.Level < License.Pro)
                try { menus.RaceTask(task()); }
                catch (InvalidDataException error) { SoloSay(License.Title, $"{License.Title}：{error.Message}"); }
            else SoloSay(License.Title, School.QualifyLock);
        }

        void SchoolSaid(string text)
        {
            ShowSolo(soloTrack, "license");
            if (!string.IsNullOrEmpty(text)) SoloSay(License.Title, text);
        }

        void SchoolCard(int level, long until)
        {
            var shade = new Color(0.04f, 0.07f, 0.18f, 0.82f);
            var me = server.Me.account;
            var card = Window(SchoolPack.Of(SchoolBook.Name).Text("updateLevelCaption"), Over(shade, shade), new Vector2(760, 640));
            const float scale = 1.5f;
            var picture = At("Card", card, new Vector2(0.5f, 1), new Vector2(0, -92), new Vector2(291, 194) * scale);
            SchoolImage(picture, SchoolPicture("card" + level), Center, Vector2.zero, picture.sizeDelta);
            void Line(string text, float x, float y, Color color, bool literal = false) => Label(text, picture, TopLeft, new Vector2(x, -y) * scale, new Vector2(140, 16) * scale, 21, TextAnchor.MiddleLeft, color).Literal(literal).Fitted();
            Line(me.nickname, 103, 70, Color.black, literal: true);
            Line(License.Date(me.createdAt)[..10], 103, 95, Color.black);
            if (level < License.Pro) Line(License.Name(level) + "驾照", 103, 120, Color.black);
            else { Line(SchoolPack.Of(SchoolBook.Name).Text("proLevelExpire"), 104, 123, new Color(0.28f, 0.42f, 0.64f)); Line(License.Date(until), 104, 141, Color.white); }
            Label(License.CardText(level).Replace('|', '\n'), card, Bottom, new Vector2(0, 130), new Vector2(680, 90), 28, TextAnchor.MiddleCenter, Ink);
            Push(card, "确定", Bottom, new Vector2(0, 28), new Vector2(280, 90), Look.Main, 36, Close);
        }
    }
}
