using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>The windows of the quests and of the radio on the computer (city-quests.ts, story-windows.ts, city-radio-window.ts).</summary>
    sealed partial class DesktopCity
    {
        CityQuests.Page told;

        /// <summary>The talk and the mission's card fill the stage with a window of 故事模式; false for any other.</summary>
        bool OpenStory()
        {
            Action<Easel> paint = open switch { "talk" => PaintTalk, "mission" => PaintMission, _ => null };
            if (paint == null) return false;
            back = Easel.On(window, "Back", paint);
            back.from = WebWindows.Of("city");
            ink = CityInk.On(window, "Ink");
            front = Easel.On(window, "Front", b => { ink.Begin(); if (open == "mission") PaintBadge(b); ink.End(); });
            back.Now();
            front.Now();
            return true;
        }

        /// <summary>Words by the place of their foot, letter by letter.</summary>
        static void Letters(Easel b, string text, float x, float foot, int px, int color, int rim, float apart = 2) =>
            b.Say(text, x, foot - 0.436f * px - 12, 1200, 24, px, color, -1, rim, 0.55f, 1, apart);

        /// <summary>Lines that may end after any letter.</summary>
        static IEnumerable<string> Cut(Easel b, string text, int px, float width, float apart = 2)
        {
            string line = "";
            float wide = 0;
            foreach (char one in text)
            {
                float more = b.Wide(one.ToString(), px) + apart;
                if (wide + more > width) { yield return line; (line, wide) = ("", 0); }
                line += one;
                wide += more;
            }
            if (line != "") yield return line;
        }

        // ---- the talk

        void PaintTalk(Easel b)
        {
            var quests = city.Quests;
            var its = told = quests.Now;
            void Next() => quests.Answer(true);
            b.Tree(b.from["scene"], new Easel.Hooks
            {
                label = name => name switch { "chapter" => "卡丁城", "msgName" => its.speaker, _ => null },
                draw = (name, node, at) =>
                {
                    switch (name)
                    {
                        case "divide": b.Art(node.picture, 502, 150); return true;
                        case "title": b.Words(node, "卡丁城任务", new Rect(518, at.y, at.width, at.height)); return true;
                        case "Background1": b.Draw(CityArt.Picture($"ground-{its.ground}_1"), at.x, at.y, at.width, at.height); return true;
                        case "Background2": b.Draw(CityArt.Picture($"ground-{its.ground}_2"), at.x, at.y, at.width, at.height); return true;
                        case "sceneContainer":
                            foreach (var (figure, x, turned) in its.cast) Figure(b, figure, at.x + x * 50, at.yMax, at.height, turned);
                            b.Press("Picture", at.x, at.y, at.width, at.height, Next);
                            return true;
                        case "msg":
                        {
                            float foot = 637;
                            foreach (string line in Cut(b, its.text, 14, 730)) { Letters(b, line, 436, foot, 14, 0x323030, 0xffffff); foot += 28; }
                            return true;
                        }
                    }
                    return false;
                },
                button = name => name switch { "next" => (Next, false, false, null), "goBackButton" => (() => quests.Answer(false), false, false, null), _ => null },
            });
        }

        static void Figure(Easel b, string name, float middle, float foot, float most, bool turned)
        {
            if (CityArt.Picture($"figure-{name}") is not { } figure) return;
            float scale = Mathf.Min(1, most / figure.height), wide = figure.width * scale, high = figure.height * scale;
            b.Draw(figure, middle - wide / 2, foot - high, wide, high, turned ? new Rect(figure.width, 0, -figure.width, figure.height) : null);
        }

        // ---- the mission's card

        void PaintMission(Easel b)
        {
            var quests = city.Quests;
            var quest = quests.Offered;
            b.Tree(b.from["ready"], new Easel.Hooks
            {
                visible = (name, _) => name is "아이템배틀" or "clearStep" or "itemPanel" or "emblem" or "trackTheme" or "step" ? false : null,
                label = name => name switch { "scenarioChapterTitle" => "卡丁城任务", "scenarioTitle" => quest.title, "out_trackName" => quest.To.name, "howtoClear" => quest.Goal, "missionText" => quest.ShortLimit, "lblPrize" => quest.Reward, _ => null },
                draw = (name, _, at) =>
                {
                    switch (name)
                    {
                        case "goBackButton":
                            b.Art($"kick_{b.StateOf(name) + 1}", 1427, 56, 26, 26);
                            b.Press(name, 1427, 56, 26, 26, () => quests.Answer(false));
                            return true;
                        case "missionImage": b.Draw(CityArt.Picture("mission-" + quest.type), at.x, at.y, at.width, at.height); return true;
                        case "synopsis":
                        {
                            float foot = 377;
                            foreach (string line in Cut(b, quest.synopsis, 14, 338)) { Letters(b, line, 1104, foot, 14, 0xffffff, 0); foot += 22; }
                            return true;
                        }
                        case "trackInfoCard":
                            if (CityArt.Picture($"ground-{quest.To.background}_1") is { } ground)
                            {
                                // As wide as its place, and its lower parts first.
                                float high = ground.width * at.height / at.width;
                                b.Draw(ground, at.x, at.y, at.width, at.height, new Rect(0, (ground.height - high) * 0.5f, ground.width, high));
                            }
                            if (CityArt.Picture($"figure-{quest.To.sprite}") is { } figure) { float high = at.height * 0.92f, wide = high * figure.width / figure.height; b.Draw(figure, at.x + (at.width - wide) / 2, at.yMax - high, wide, high); }
                            return true;
                    }
                    return false;
                },
                button = name => name switch { "시작" => (() => quests.Answer(true), false, false, null), "goBackButton" => (() => quests.Answer(false), false, false, null), _ => null },
            });
        }

        /// <summary>What kind of quest it is, where the chapters have their number.</summary>
        void PaintBadge(Easel b)
        {
            ink.Box(153, 96, 96, 52, 8).Fill(WebUi.Hex(0x102668, 0.85f));
            var lines = city.Quests.Offered.Kind.Split(" · ");
            for (int i = 0; i < lines.Length; i++) b.Mid(lines[i], 201, 122 + (i - (lines.Length - 1) / 2f) * 22, 20, 0xffffff);
        }

        // ---- the question, the result

        void PaintAbandon()
        {
            front.Mid($"要放弃「{city.Quests.Run?.quest.title}」吗？放弃后没有报酬。", 800, 455, 16, Navy);
            front.Fill(596, 482, 408, 1, 0xaab0be);
            Button("放弃任务", "放弃任务", 663, 498, 132, 42, () => city.Quests.Answer(true), main: true);
            Button("继续任务", "继续任务", 805, 498, 132, 42, () => city.Quests.Answer(false));
        }

        const float VerdictHead = 46, VerdictRow = 34, VerdictLine = 20;
        List<string> NoteOf(CityVerdict verdict, float width) => verdict.note == null ? new List<string>() : names.Lines(verdict.note, 14, width);

        (string, float, float, Action) VerdictWindow()
        {
            var verdict = city.Quests.Verdict;
            int lines = NoteOf(verdict, 340).Count;  // the web client measures them narrower than it paints them
            return (verdict.good ? "任务成功" : "任务失败", 440, VerdictHead + verdict.rows.Count * VerdictRow + (lines > 0 ? 12 + VerdictLine * lines : 0) + 8 + 120, PaintVerdict);
        }

        void PaintVerdict()
        {
            const float x = 610, wide = 380;
            var verdict = city.Quests.Verdict;
            front.Mid(verdict.heading, 800, top + 72, 20, verdict.good ? 0xd67800 : Red2, 0xffffff, 1.3f);
            float y = top + 53 + VerdictHead;
            for (int i = 0; i < verdict.rows.Count; i++, y += VerdictRow)
            {
                var (label, value, color) = verdict.rows[i];
                if (i % 2 == 0) ink.Box(x, y, wide, VerdictRow).Fill(WebUi.Hex(0x183a80, 0.07f));
                front.From(label, x + 14, y + 18, 15, Grey);
                front.Upto(value, x + wide - 14, y + 18, 17, color);
            }
            y += 12;
            foreach (string line in NoteOf(verdict, 380)) { front.From(line, x, y + 10, 14, 0x6e788c); y += VerdictLine; }
            Button("确定", "确定", 722.5f, top + height - 67, 155, 42, () => city.Quests.Answer(true), main: true);
        }
        const int Red2 = 0xce2828;

        // ---- the radio

        void PaintRadio()
        {
            var radio = city.Radio;
            var songs = radio.Songs;
            var song = songs[radio.Index];
            float x = X + 22, y = Y + 10;
            ink.Box(x, y, 736, 88, 8).Fill(WebUi.Hex(radio.On ? 0x2870e6 : 0x788294), WebUi.Hex(radio.On ? 0x123ea0 : 0x4e5666));
            foreach (float line in new[] { y + 8, y + 80 }) ink.To(x + 14, line).To(x + 722, line).Stroke(WebUi.Hex(0xffd25a, 0.85f), 2, false);
            front.From("光线飞车电台 · " + radio.Words, x + 22, y + 24, 14, 0xffdc78);
            front.From(front.Short(song.title, 24, 536), x + 22, y + 54, 24, 0xffffff);
            front.Upto(song.singer, x + 714, y + 54, 16, 0xffffff, alpha: 0.85f);
            front.Upto($"{radio.Index + 1} / {songs.Length}{(radio.Shuffled ? " · 随机" : " · 顺序")}", x + 714, y + 24, 13, 0xffffff, alpha: 0.7f);
            y += 98;
            Button("上一首", "上一首（B）", x, y, 176, 42, radio.Previous);
            Button("开关收音机", radio.On ? "关闭收音机" : "打开收音机", x + 186, y, 176, 42, radio.Toggle);
            Button("下一首", "下一首（N）", x + 372, y, 176, 42, radio.Next);
            Button("随机播放", radio.Shuffled ? "随机播放：开" : "随机播放：关", x + 558, y, 178, 42, () => radio.Shuffle(!radio.Shuffled));
            y += 52;
            const int rows = 11;
            for (int i = 0; i < songs.Length; i++)
            {
                int its = i;
                float left = x + i / rows * 376, high = y + i % rows * 34, middle = high + 17;
                bool now = i == radio.Index && radio.On;
                string name = $"播放 {songs[i].title}";
                var plate = ink.Box(left, high + 2, 360, 30, 5);
                if (now) plate.Fill(WebUi.Hex(0x4096ff), WebUi.Hex(0x185cd2));
                else plate.Fill(front.StateOf(name) > 0 ? WebUi.Hex(0x4096ff, 0.18f) : WebUi.Hex(0x183a80, i % 2 == 0 ? 0.07f : 0.03f));
                if (now) for (int j = 0; j < 3; j++) { float tall = radio.Loading ? 4 : new[] { 8, 14, 10 }[j]; front.Fill(left + 9 + j * 5, middle + 7 - tall, 3, tall, 0xffdc78); }
                else front.Mid($"{i + 1}", left + 16, middle + 1, 13, 0x6e788c);
                front.Upto(front.Short(songs[i].singer, 14, 130), left + 350, middle + 1, 14, now ? 0xffffff : 0x6e788c, alpha: now ? 0.85f : 1);
                front.From(front.Short(songs[i].title, 15, 308 - Mathf.Min(130, front.Wide(songs[i].singer, 14))), left + 34, middle + 1, 15, now ? 0xffffff : Navy);
                front.Press(name, left, high, 360, 34, () => radio.Select(its));
            }
            Rule(736);
            Button("关闭", "关闭（P）", 800 - 77.5f, Foot - 54, 155, 42, () => city.Open(null), main: true);
        }

        (string, float, float, Action)? MoreWindows(string name) => name switch
        {
            "abandon" => ("放弃任务", 464, 220, PaintAbandon),
            "reward" or "failure" => VerdictWindow(),
            "radio" => ("卡丁城收音机", 780, 664, PaintRadio),
            _ => null,
        };

        public override void Pressed(UnityEngine.InputSystem.Keyboard keys)
        {
            if (open == "radio")
            {
                if (keys.nKey.wasPressedThisFrame) city.Radio.Next(); else if (keys.bKey.wasPressedThisFrame) city.Radio.Previous(); else return;
                front.Again();
            }
            if (open != "help") return;
            int turned = keys.leftArrowKey.wasPressedThisFrame ? page + 2 : keys.rightArrowKey.wasPressedThisFrame ? page + 1
                : keys.digit1Key.wasPressedThisFrame ? 0 : keys.digit2Key.wasPressedThisFrame ? 1 : keys.digit3Key.wasPressedThisFrame ? 2 : -1;
            if (turned >= 0) Turn(turned % 3);
        }

        // ---- over the picture

        /// <summary>The marks over heads and stops; the names lie over them.</summary>
        void DrawMarks(Easel b, double now)
        {
            if (Covered) return;
            foreach (var (sign, at, size, person) in city.Quests.Marks(now))
            {
                float y = at.y * 900 - (person == null ? 0 : 37 + WordsHigh(person));
                CityArt.Sign(b.Sheet, sign, at.x * 1600, y, size);
            }
        }

        float WordsHigh(string person)
        {
            string words = city.Balloon(CityPeople.Label(person));
            return words == null ? 0 : 42 + RoomModes.Wrapped(words).Split('\n').Length * 19;
        }

        CoverPlayer film;
        RectTransform toast;

        /// <summary>The clock of a timed quest, and the sign after it.</summary>
        void DrawQuest(Easel b)
        {
            if (city.Quests.Left is { } left) CityArt.Clock(b.Sheet, left, 0, 0);
        }

        void ShowResult()
        {
            film ??= new CoverPlayer("Result", root);
            // Its last picture stands for the rest of the time.
            if (city.Quests.Result is { } result) film.Show(CityArt.Result(result.good), Math.Min(result.ms, 1099), 1); else film.Hide();
        }

        /// <summary>The game's own notice (showGameToast).</summary>
        public override async void Toast(string text)
        {
            if (toast) UnityEngine.Object.Destroy(toast.gameObject);
            var mine = toast = WebUi.Draw(root, "ui/shop-banner", 476, 116, 648, 70).rectTransform;
            var words = WebUi.Say(mine, text, 24, 28, 620, 24, 18, 0xffffff, TextAnchor.MiddleCenter);
            var edge = words.gameObject.AddComponent<Lettering>();
            (edge.edge, edge.width) = (new Color(0, 0, 0, 0.8f), 1.5f);
            mine.Sharpen(true);
            await Awaitable.WaitForSecondsAsync(3.5f);
            if (mine) UnityEngine.Object.Destroy(mine.gameObject);
        }
    }
}
