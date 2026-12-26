using System;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>The quests and the radio of 卡丁城 on the phone.</summary>
    sealed partial class MobileCity
    {
        static RawImage Seen(Transform on, Texture2D picture, float x, float y, float width, float height, bool turned = false)
        {
            var image = At("Picture", on, TopLeft, new Vector2(x, -y), new Vector2(width, height)).gameObject.AddComponent<RawImage>();
            (image.texture, image.raycastTarget, image.uvRect) = (picture, false, turned ? new Rect(1, 0, -1, 1) : new Rect(0, 0, 1, 1));
            image.enabled = picture;
            return image;
        }

        void OpenMore()
        {
            switch (open)
            {
                case "talk": OpenTalk(); break;
                case "mission": OpenMission(); break;
                case "abandon": OpenAbandon(); break;
                case "reward" or "failure": OpenVerdict(); break;
                case "radio": OpenRadio(); break;
            }
        }

        // ---- the talk

        void OpenTalk()
        {
            const float grown = 1.36f;  // the original's picture is 750 x 360
            var quests = city.Quests;
            var card = Window("卡丁城任务", 1100, 850, false);
            var place = At("Place", card, TopLeft, new Vector2(40, -90), new Vector2(750, 360) * grown);
            place.gameObject.AddComponent<RectMask2D>();
            Clickable(Shape(place, Color.black, Color.black), () => quests.Answer(true));
            var people = Stretch("People", place);
            var plate = At("Name", card, TopLeft, new Vector2(40, -592), new Vector2(330, 50));
            Round(plate, new Color(0.2f, 0.3f, 0.6f), Navy, 8);
            var name = Label("", plate, Center, Vector2.zero, plate.sizeDelta, 28, TextAnchor.MiddleCenter, Color.white);
            var words = Say(card, "", 44, 650, 1012, 106, 28, Ink, TextAnchor.UpperLeft);
            words.horizontalOverflow = HorizontalWrapMode.Wrap;
            var foot = At("Buttons", card, Bottom, new Vector2(0, 20), new Vector2(1020, 72));
            CityQuests.Page shown = null;
            refresh = () =>
            {
                var now = quests.Now;
                if (now == shown) return;
                shown = now;
                foreach (Transform old in people) UnityEngine.Object.Destroy(old.gameObject);
                foreach (Transform old in foot) UnityEngine.Object.Destroy(old.gameObject);
                Seen(people, CityArt.Picture($"ground-{now.ground}_1"), 0, 0, 512 * grown, 360 * grown);
                Seen(people, CityArt.Picture($"ground-{now.ground}_2"), 512 * grown, 0, 238 * grown, 360 * grown);
                foreach (var (figure, x, turned) in now.cast)
                {
                    if (CityArt.Picture($"figure-{figure}") is not { } picture) continue;
                    float size = Mathf.Min(1, 360f / picture.height) * grown, wide = picture.width * size, high = picture.height * size;
                    Seen(people, picture, x * 50 * grown - wide / 2, 360 * grown - high, wide, high, turned);
                }
                (name.text, words.text) = (now.speaker, now.text);
                if (quests.SkipWord != quests.NextWord) Push(foot, quests.SkipWord, TopLeft, Vector2.zero, new Vector2(300, 72), Look.Second, 29, () => quests.Answer(false));
                Push(foot, quests.NextWord, TopRight, Vector2.zero, new Vector2(300, 72), Look.Main, 29, () => quests.Answer(true));
            };
            refresh();
        }

        // ---- the mission's card

        void OpenMission()
        {
            var quests = city.Quests;
            var quest = quests.Offered;
            var card = Window("卡丁城任务", 1240, 730);
            Seen(card, CityArt.Picture("mission-" + quest.type), 40, 96, 507, 243);
            var kind = At("Kind", card, TopLeft, new Vector2(52, -108), new Vector2(quest.kind == "normal" ? 110 : 250, 48));
            Round(kind, new Color(0.06f, 0.15f, 0.41f, 0.88f), new Color(0.06f, 0.15f, 0.41f, 0.88f), 8);
            Label(quest.Kind, kind, Center, Vector2.zero, kind.sizeDelta, 27, TextAnchor.MiddleCenter, Color.white);
            var to = At("To", card, TopLeft, new Vector2(40, -355), new Vector2(507, 243));
            to.gameObject.AddComponent<RectMask2D>();
            Seen(to, CityArt.Picture($"ground-{quest.To.background}_1"), 0, -57, 507, 356);
            if (CityArt.Picture($"figure-{quest.To.sprite}") is { } figure) { float wide = 224f * figure.width / figure.height; Seen(to, figure, (507 - wide) / 2, 19, wide, 224); }
            Label(quest.To.name, to, BottomLeft, new Vector2(16, 8), new Vector2(480, 40), 26, TextAnchor.MiddleLeft, Color.white).Outlined(Color.black, 2);
            Say(card, quest.title, 580, 92, 610, 56, 40, Ink).Fitted();
            Say(card, quest.synopsis, 580, 154, 620, 124, 25, Slate, TextAnchor.UpperLeft).horizontalOverflow = HorizontalWrapMode.Wrap;
            void Row(string head, string text, float y)
            {
                var bar = At("Head", card, TopLeft, new Vector2(580, -y), new Vector2(620, 40));
                Round(bar, new Color(0.2f, 0.3f, 0.6f), Navy, 6);
                Label(head, bar, TopLeft, new Vector2(16, 0), new Vector2(580, 40), 24, TextAnchor.MiddleLeft, Color.white);
                Say(card, text, 596, y + 46, 600, 52, 26, Ink).Fitted();
            }
            Row("执行条件", quest.Goal, 290);
            Say(card, quest.ShortLimit, 596, 384, 600, 44, 26, Tint(0x1a5fd0)).Fitted();
            Row("任务报酬", quest.Reward, 446);
            Push(card, "再想想", BottomRight, new Vector2(-360, 30), new Vector2(260, 78), Look.Second, 31, () => quests.Answer(false));
            Push(card, "接受任务", BottomRight, new Vector2(-40, 30), new Vector2(300, 78), Look.Main, 32, () => quests.Answer(true));
        }

        // ---- the question, the result

        void OpenAbandon()
        {
            var card = Window("放弃任务", 800, 330, false);
            Say(card, $"要放弃「{city.Quests.Run?.quest.title}」吗？放弃后没有报酬。", 40, 90, 720, 110, 30, Ink, TextAnchor.MiddleCenter).horizontalOverflow = HorizontalWrapMode.Wrap;
            Push(card, "放弃任务", Bottom, new Vector2(-165, 28), new Vector2(310, 74), Look.Main, 31, () => city.Quests.Answer(true));
            Push(card, "继续任务", Bottom, new Vector2(165, 28), new Vector2(310, 74), Look.Second, 31, () => city.Quests.Answer(false));
        }

        void OpenVerdict()
        {
            const float step = 48;
            var verdict = city.Quests.Verdict;
            float high = 240 + verdict.rows.Count * step + (verdict.note == null ? 0 : 84);
            var card = Window(verdict.good ? "任务成功" : "任务失败", 780, high, false);
            Say(card, verdict.heading, 30, 84, 720, 56, 36, Tint(verdict.good ? 0xd67800 : 0xce2828), TextAnchor.MiddleCenter).Fitted();
            float y = 146;
            for (int i = 0; i < verdict.rows.Count; i++, y += step)
            {
                var (label, value, color) = verdict.rows[i];
                if (i % 2 == 0) Round(At("Row", card, TopLeft, new Vector2(40, -y), new Vector2(700, step)), new Color(0.1f, 0.23f, 0.5f, 0.08f), new Color(0.1f, 0.23f, 0.5f, 0.08f), 6);
                Say(card, label, 60, y, 260, step, 26, Slate);
                Say(card, value, 300, y, 420, step, 29, Tint(color), TextAnchor.MiddleRight).Fitted();
            }
            if (verdict.note != null) Say(card, verdict.note, 44, y + 8, 692, 72, 23, Slate, TextAnchor.UpperLeft).horizontalOverflow = HorizontalWrapMode.Wrap;
            Push(card, "确定", Bottom, new Vector2(0, 18), new Vector2(300, 68), Look.Main, 30, () => city.Quests.Answer(true));
        }

        // ---- the radio

        void OpenRadio()
        {
            var radio = city.Radio;
            var songs = radio.Songs;
            var card = Window("卡丁城收音机", 1240, 850);
            var plate = At("Now", card, TopLeft, new Vector2(30, -86), new Vector2(1180, 112));
            Text status = null, title = null, singer = null, count = null;
            void Texts()
            {
                status = Say(plate, "", 28, 10, 700, 36, 23, new Color(1, 0.86f, 0.47f));
                title = Say(plate, "", 28, 44, 760, 58, 38, Color.white).Fitted();
                singer = Say(plate, "", 792, 48, 360, 50, 27, new Color(1, 1, 1, 0.85f), TextAnchor.MiddleRight).Fitted();
                count = Say(plate, "", 792, 10, 360, 36, 23, new Color(1, 1, 1, 0.7f), TextAnchor.MiddleRight);
            }
            var buttons = At("Buttons", card, TopLeft, new Vector2(30, -210), new Vector2(1180, 66));
            var list = At("Songs", card, TopLeft, new Vector2(30, -290), new Vector2(1180, 540));
            (bool, int, bool, bool)? shown = null;
            refresh = () =>
            {
                var now = (radio.On, radio.Index, radio.Shuffled, radio.Loading);
                if (now == shown) return;
                shown = now;
                foreach (var part in new[] { plate, buttons, list }) foreach (Transform old in part) UnityEngine.Object.Destroy(old.gameObject);
                Round(Stretch("Board", plate), Tint(radio.On ? 0x2870e6 : 0x788294), Tint(radio.On ? 0x123ea0 : 0x4e5666), 10);
                Texts();
                var song = songs[radio.Index];
                (status.text, title.text, singer.text, count.text) = ("光线飞车电台 · " + radio.Words, song.title, song.singer, $"{radio.Index + 1} / {songs.Length}{(radio.Shuffled ? " · 随机" : " · 顺序")}");
                void Tap(int i, string text, Action act) => Push(buttons, text, TopLeft, new Vector2(i * 298, 0), new Vector2(286, 66), Look.Second, 27, () => { act(); refresh(); });
                Tap(0, "上一首", radio.Previous);
                Tap(1, radio.On ? "关闭收音机" : "打开收音机", radio.Toggle);
                Tap(2, "下一首", radio.Next);
                Tap(3, radio.Shuffled ? "随机播放：开" : "随机播放：关", () => radio.Shuffle(!radio.Shuffled));
                const int rows = 11;
                for (int i = 0; i < songs.Length; i++)
                {
                    int its = i;
                    bool on = i == radio.Index && radio.On;
                    var row = At(songs[i].title, list, TopLeft, new Vector2(i / rows * 596, -(i % rows) * 49), new Vector2(584, 45));
                    var (above, below) = on ? (Tint(0x4096ff), Tint(0x185cd2)) : (new Color(0.1f, 0.23f, 0.5f, 0.08f), new Color(0.1f, 0.23f, 0.5f, 0.08f));
                    Clickable(Round(row, above, below, 7), () => { radio.Select(its); refresh(); });
                    Label(on ? "♪" : $"{i + 1}", row, TopLeft, Vector2.zero, new Vector2(56, 45), 23, TextAnchor.MiddleCenter, on ? Gold : Slate);
                    Label(songs[i].title, row, TopLeft, new Vector2(60, 0), new Vector2(330, 45), 25, TextAnchor.MiddleLeft, on ? Color.white : Ink).Fitted();
                    Label(songs[i].singer, row, TopRight, new Vector2(-16, 0), new Vector2(180, 45), 22, TextAnchor.MiddleRight, on ? Color.white : Slate).Fitted();
                }
            };
            refresh();
        }

        // ---- over the picture

        CoverPlayer film;
        RectTransform questPlate, toast;
        Text questLine;
        string lined;

        void BuildQuests()
        {
            questPlate = At("Quest", root, new Vector2(0.5f, 1), new Vector2(0, -56), new Vector2(100, 40));
            Round(questPlate, new Color(0.16f, 0.09f, 0.02f, 0.68f), new Color(0.16f, 0.09f, 0.02f, 0.68f), 20).raycastTarget = false;
            questLine = Label("", questPlate, Center, Vector2.zero, new Vector2(100, 40), 23, TextAnchor.MiddleCenter, new Color(1, 0.91f, 0.66f));
            questLine.horizontalOverflow = HorizontalWrapMode.Wrap;
        }

        void DrawQuests(double now)
        {
            string text = Covered ? null : city.Quests.Line;
            Show(questPlate, text != null);
            // Between the talk and the buttons, in two lines where one does not fit; under the clock, and where the upper buttons leave no room.
            float half = root.rect.width / 2;
            if (text != null && lined != text)
            {
                questLine.text = lined = text;
                float wide = questLine.preferredWidth + 2, most = 2 * (half - 420) - 40;
                if (wide > most)
                {
                    // Where a part ends that is nearest to the middle.
                    int cut = -1;
                    for (int at = text.IndexOf(" · ", StringComparison.Ordinal); at >= 0; at = text.IndexOf(" · ", at + 1, StringComparison.Ordinal))
                        if (cut < 0 || Mathf.Abs(at - text.Length / 2) < Mathf.Abs(cut - text.Length / 2)) cut = at;
                    if (cut > 0) questLine.text = text[..cut] + "\n" + text[(cut + 3)..];
                }
                questLine.rectTransform.sizeDelta = new Vector2(Mathf.Min(questLine.preferredWidth + 2, most), wide > most ? 66 : 40);
                questPlate.sizeDelta = questLine.rectTransform.sizeDelta + new Vector2(38, 0);
            }
            bool lower = city.Quests.Left != null || text != null && questPlate.sizeDelta.x / 2 > half - 554;
            questPlate.anchoredPosition = new Vector2(0, lower ? -138 : -56);
            offer.anchoredPosition = new Vector2(0, lower ? -150 - questPlate.sizeDelta.y : -150);
            var size = signs.Root.rect.size;
            if (Covered) return;
            foreach (var (sign, at, large, person) in city.Quests.Marks(now))
            {
                string words = person == null ? null : city.Balloon(CityPeople.Label(person));
                float over = person == null ? 0 : 48 + (words == null ? 0 : 30 + RoomModes.Wrapped(words).Split('\n').Length * 28);
                CityArt.Sign(signs, sign, at.x * size.x, at.y * size.y - over, large);
            }
            if (city.Quests.Left is { } left) CityArt.Clock(sheet, left, half - 800, 30);
        }

        void ShowResult()
        {
            if (film == null) { film = new CoverPlayer("Result", root); var all = root.rect.size; film.Fit(all.x, all.y, true); }
            if (city.Quests.Result is { } result) film.Show(CityArt.Result(result.good), Math.Min(result.ms, 1099), 1); else film.Hide();
        }

        (string text, string word, Action act) OfferMore()
        {
            var quests = city.Quests;
            if (quests.Nearest is not { } person || !quests.Talks) return default;
            return (CityQuests.People[person].name, "对话", quests.Greet);
        }

        public override async void Toast(string text)
        {
            if (toast) UnityEngine.Object.Destroy(toast.gameObject);
            var mine = toast = At("Toast", root, new Vector2(0.5f, 1), new Vector2(0, offer.anchoredPosition.y - 86), new Vector2(text.Length * 20 + 70, 50));
            Round(mine, new Color(0.08f, 0.12f, 0.26f, 0.92f), new Color(0.08f, 0.12f, 0.26f, 0.92f), 12).raycastTarget = false;
            var words = Label(text, mine, Center, Vector2.zero, mine.sizeDelta, 24, TextAnchor.MiddleCenter, Color.white);
            mine.sizeDelta = words.rectTransform.sizeDelta = new Vector2(words.preferredWidth + 60, 50);
            await Awaitable.WaitForSecondsAsync(3.5f);
            if (mine) UnityEngine.Object.Destroy(mine.gameObject);
        }
    }
}
