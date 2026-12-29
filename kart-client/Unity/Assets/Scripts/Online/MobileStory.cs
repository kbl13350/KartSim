using System;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>故事模式 on a phone: a part of the page 计时赛 with the chapters, and pages of their own for a chapter's map, its steps and its scenes.</summary>
    public partial class OnlinePages
    {
        (string of, Story story) tale;
        /// <summary>故事模式 of the account that is logged in.</summary>
        private protected Story Tale
        {
            get
            {
                string of = server.Me?.account?.username;
                if (tale.story == null || tale.of != of) tale = (of, new Story(server, () => Outfit));
                return tale.story;
            }
        }

        /// <summary>Who drives a step, for the picture of its window; null when it cannot be had.</summary>
        private protected async Awaitable<KartView> StoryRider(StoryStep step)
        {
            var who = Tale.Outfit(step);
            var player = new Ksv.Player { kart = who.kart, character = who.character, paint = who.paint, dye = who.dye };
            foreach (var one in who.worn ?? new System.Collections.Generic.Dictionary<int, int>()) player.worn[one.Key] = one.Value;
            try { return await SoloGhost.Build(player, server.Address, true); }
            catch (Exception error) when (error is IOException or InvalidDataException) { Debug.LogWarning($"rider of step {step.id}: {error.Message}"); return null; }
        }

        static string StoryTrouble(Exception error) => error is ServerException refused ? Story.Told(refused) : error.Message;

        /// <summary>From 任务 and 活动: the page with this chapter in view.</summary>
        private protected virtual void OpenStory(int? chapter = null) { Tale.Wanted = chapter; ShowSolo(soloTrack ?? Content.Track("village_R01"), "story"); }

        async void ShowStories()
        {
            if (!server.LoggedIn) { SoloNote(SoloPanel(96, 20), "请先登录。"); return; }
            if (!await Fetched(Tale.Load, false, "读取中…", StoryTrouble)) return;
            var chapters = Tale.Chapters;
            Grid(chapters.Length, "", 96, 262, (card, i) => StoryCard(card, chapters[i]), least: 340);
            int row = Array.IndexOf(chapters, Tale.Shown) / Mathf.Max(1, Mathf.FloorToInt((grid.viewport.rect.width + 6) / 340));
            grid.content.anchoredPosition = new Vector2(0, Mathf.Clamp(row * 262, 0, Mathf.Max(0, grid.content.rect.height - grid.viewport.rect.height)));
            showRows();
        }

        void StoryCard(RectTransform card, StoryChapter chapter)
        {
            bool open = Tale.CanOpen(chapter), done = Tale.Cleared(chapter);
            var size = card.sizeDelta;
            float high = size.y - 78, wide = Mathf.Min(size.x - 8, high * 272 / 134);
            var ground = Round(card, open ? Color.white : new Color(0.6f, 0.64f, 0.72f), open ? new Color(0.84f, 0.9f, 1) : new Color(0.52f, 0.56f, 0.64f), 8);
            SchoolImage(card, Story.Card(chapter, open ? 0 : 3), new Vector2(0.5f, 1), new Vector2(0, -4), new Vector2(wide, high - 4));
            Label($"{GameLanguage.Translate(chapter.subTitle)}　{GameLanguage.Translate(chapter.title)}".Trim('　'), card, BottomLeft, new Vector2(12, 38), new Vector2(size.x - 24, 38), 27, TextAnchor.MiddleLeft, Ink).Fitted();
            Label(open ? Tale.Done(chapter) : "未开放", card, BottomLeft, new Vector2(12, 4), new Vector2(size.x - 130, 34), 23, TextAnchor.MiddleLeft, open ? Quiet : QuietOff).Fitted();
            if (done) Label("通关", card, BottomRight, new Vector2(-12, 4), new Vector2(110, 36), 28, TextAnchor.MiddleRight, new Color(0.9f, 0.3f, 0.1f), true);
            else if (chapter.showNew)
            {
                var sign = At("New", card, TopRight, new Vector2(-6, 4), new Vector2(92, 36));
                Round(sign, new Color(0.96f, 0.3f, 0.2f), new Color(0.85f, 0.14f, 0.1f), 6);
                Label("NEW", sign, Center, Vector2.zero, sign.sizeDelta, 24, TextAnchor.MiddleCenter, Color.white, true);
            }
            Clickable(ground, () =>
            {
                Tale.Chosen = chapter.name;
                if (open) StoryOpen(chapter); else SoloSay(chapter.title, chapter.desc + "\n" + Tale.Done(chapter));
            });
        }

        // ---- the map of a chapter

        async void StoryOpen(StoryChapter chapter, string say = null, StoryPage[] ending = null)
        {
            Begin(chapter.title, () => ShowSolo(soloTrack, "story"));
            if (!await Fetched(() => Tale.Enter(chapter), false, "读取中…", StoryTrouble)) return;
            StoryMapParts(chapter);
            if (ending is { Length: > 0 }) StoryScene(ending, "关闭", () => { });
            else if (say != null) SoloSay(Story.Title, say);
        }

        void StoryMapParts(StoryChapter chapter)
        {
            var (tale, pack) = (Tale, Story.Pack(chapter));
            var map = tale.Map;
            Canvas.ForceUpdateCanvases();
            float side = Mathf.Min(420, page.rect.width * 0.27f), high = page.rect.height - 96 - 20, scale = high / StoryMap.High;
            var told = At("Chapter", page, TopLeft, new Vector2(18, -96), new Vector2(side, high));
            Round(told, Dark, DarkBelow, 10);
            SchoolImage(told, SchoolPack.Of(Story.Book).Picture("sub-" + chapter.name), TopLeft, new Vector2(10, -10), new Vector2(side - 20, (side - 20) * 103 / 420));
            float under = (side - 20) * 103 / 420 + 22;
            Label(chapter.Label, told, TopLeft, new Vector2(16, -under), new Vector2(side - 32, 36), 25, TextAnchor.MiddleLeft, Gold).Fitted();
            Label(chapter.title, told, TopLeft, new Vector2(16, -under - 36), new Vector2(side - 32, 44), 32, TextAnchor.MiddleLeft, Color.white, true).Fitted();
            Label(chapter.desc, told, TopLeft, new Vector2(16, -under - 88), new Vector2(side - 32, high - under - 190), 25, TextAnchor.UpperLeft, Soft).Wrapped();
            Label(tale.Done(chapter), told, BottomLeft, new Vector2(16, 56), new Vector2(side - 32, 36), 25, TextAnchor.MiddleLeft, Color.white).Fitted();
            if (tale.Cleared(chapter)) Label("本章通关", told, BottomLeft, new Vector2(16, 14), new Vector2(side - 32, 42), 32, TextAnchor.MiddleLeft, Gold, true);

            var view = Stretch("Map", page);
            (view.offsetMin, view.offsetMax) = (new Vector2(side + 32, 20), new Vector2(-18, -96));
            view.gameObject.AddComponent<RectMask2D>();
            Shape(view, new Color(0.6f, 0.9f, 1), new Color(0.6f, 0.9f, 1)).raycastTarget = true;
            float wide = map.pieces.Max(piece => piece.at[0] + piece.at[2]) * scale, room = page.rect.width - side - 50;
            var ground = At("Ground", view, new Vector2(0, 1), Vector2.zero, new Vector2(Mathf.Max(wide, room), high));
            var scroll = view.gameObject.AddComponent<ScrollRect>();
            (scroll.content, scroll.viewport, scroll.vertical, scroll.movementType) = (ground, view, false, ScrollRect.MovementType.Clamped);
            Vector2 Spot(float x, float y) => new(x * scale, -(y + map.ground[1]) * scale);
            for (int i = 0; i < map.pieces.Length; i++)
            {
                var piece = map.pieces[i];
                if (pack.Picture($"map-{i}") is not { } picture) continue;
                var image = At("Piece", ground, TopLeft, Spot(piece.at[0], piece.at[1]), new Vector2(piece.at[2], piece.at[3]) * scale).gameObject.AddComponent<RawImage>();
                (image.texture, image.raycastTarget) = (picture, false);
                image.uvRect = new Rect(piece.uv[0] / picture.width, 1 - piece.uv[3] / picture.height, (piece.uv[2] - piece.uv[0]) / picture.width, (piece.uv[3] - piece.uv[1]) / picture.height);
            }
            StorySign(ground, Spot(map.start[0], map.start[1]), map.start[2] * scale, "开始", new Color(0.1f, 0.62f, 0.9f), null);
            var current = tale.Current;
            foreach (var step in chapter.steps)
            {
                if (tale.Place(step) is not { } at) continue;
                bool open = tale.CanPlay(chapter, step), done = tale.Cleared(chapter, step.id);
                StorySign(ground, Spot(at.x, at.y), at.width * scale, done ? "✓" : step.id.ToString(), done ? new Color(0.2f, 0.66f, 0.3f) : open ? new Color(1, 0.66f, 0.1f) : new Color(0.55f, 0.57f, 0.62f),
                    open ? () => StoryStepWindow(step) : null, step == current);
            }
            if (tale.Place(current) is { } here) ground.anchoredPosition = new Vector2(-Mathf.Clamp(here.center.x * scale - room / 2, 0, Mathf.Max(0, ground.sizeDelta.x - room)), 0);
        }

        static void StorySign(RectTransform ground, Vector2 at, float size, string text, Color color, Action press, bool here = false)
        {
            if (here) { var ring = At("Here", ground, TopLeft, at + new Vector2(-9, 9), new Vector2(size + 18, size + 18)); Round(ring, Yellow, YellowDeep, size / 2 + 9); }
            var sign = At("Step " + text, ground, TopLeft, at, new Vector2(size, size));
            var shape = Round(sign, Color.white, Color.white, size / 2);
            var inside = At("Inside", sign, Center, Vector2.zero, new Vector2(size - 10, size - 10));
            Round(inside, color, color * new Color(0.82f, 0.82f, 0.82f), size / 2 - 5);
            Label(text, inside, Center, Vector2.zero, new Vector2(size - 16, size - 16), (int)(size * 0.42f), TextAnchor.MiddleCenter, Color.white, true).Fitted();
            if (press != null) Clickable(shape, press);
        }

        // ---- a step

        void StoryStepWindow(StoryStep step)
        {
            var (tale, book) = (Tale, SchoolPack.Of(Story.Book));
            var track = Story.Track(step);
            string refused = tale.Refused(step);
            var card = Window($"第 {step.id} 关　{GameLanguage.Translate(step.title)}", Over(shade, shade), new Vector2(1240, 680));
            SchoolImage(card, book.Picture(step.picture), TopLeft, new Vector2(30, -92), new Vector2(338, 162));
            var place = At("Track", card, TopLeft, new Vector2(30, -270), new Vector2(338, 208));
            Framed(place, Pale, new Color(0.35f, 0.58f, 0.98f), new Color(0.18f, 0.26f, 0.6f), 8);
            if (track != null) ItemPicture.ShowCard(place, new Vector2(0.5f, 1), new Vector2(0, -5), new Vector2(328, 156), track.card);
            Label(track != null ? TitleOf(track) : "多人赛道", place, Bottom, new Vector2(0, 3), new Vector2(320, 42), 26, TextAnchor.MiddleCenter, Color.white).Fitted();
            Label("故事介绍", card, TopLeft, new Vector2(400, -90), new Vector2(300, 36), 24, TextAnchor.MiddleLeft, Quiet);
            Label(step.synopsis, card, TopLeft, new Vector2(400, -128), new Vector2(806, 190), 27, TextAnchor.UpperLeft, Ink).Wrapped();
            Label("执行条件", card, TopLeft, new Vector2(400, -328), new Vector2(300, 36), 24, TextAnchor.MiddleLeft, Quiet);
            Label(step.howToClear, card, TopLeft, new Vector2(400, -366), new Vector2(806, 72), 28, TextAnchor.UpperLeft, Ink).Wrapped();
            Label(tale.Mission(step), card, TopLeft, new Vector2(400, -442), new Vector2(806, 40), 28, TextAnchor.MiddleLeft, new Color(0.9f, 0.35f, 0.1f)).Fitted();
            Label("挑战阶段完成奖励", card, BottomLeft, new Vector2(30, 128), new Vector2(360, 36), 24, TextAnchor.MiddleLeft, Quiet);
            bool sign = tale.Emblem(step) is > 0 and var emblem && book.Picture("emblem-" + emblem);
            if (sign) SchoolImage(card, book.Picture("emblem-" + tale.Emblem(step)), BottomLeft, new Vector2(30, 68), new Vector2(56, 56));
            Label(GameLanguage.Translate(tale.Prize(step)) + (tale.Cleared(tale.Open, step.id) ? "　（已通关）" : ""), card, BottomLeft, new Vector2(sign ? 98 : 30, 76), new Vector2(520, 44), 29, TextAnchor.MiddleLeft, Ink).Fitted();
            if (refused != null) Label(refused, card, BottomLeft, new Vector2(30, 28), new Vector2(600, 40), 26, TextAnchor.MiddleLeft, new Color(0.85f, 0.2f, 0.15f)).Fitted();
            Push(card, "关闭", BottomRight, new Vector2(-330, 30), new Vector2(200, 94), Look.Second, 34, Close);
            Push(card, "开始", BottomRight, new Vector2(-30, 30), new Vector2(284, 94), refused == null ? Look.Main : Look.Off, 42, () =>
            {
                if (refused != null) { Tell(refused); return; }
                Close();
                var pages = tale.Scene(step.visualScene);
                if (pages.Length > 0) StoryScene(pages, "开始比赛", () => StoryRace(step)); else StoryRace(step);
            }, true);
        }

        void StoryRace(StoryStep step)
        {
            if (step.Multi) { OpenRooms("speedIndi"); return; }
            var chapter = Tale.Open;
            Run(async () =>
            {
                SoloTask task;
                try
                {
                    task = await Tale.Race(step, (said, cleared) =>
                    {
                        var ending = cleared ? Tale.Scene(step.extraScene) : null;
                        if (ending is { Length: > 0 } && said != null) Tell(said);
                        StoryOpen(chapter, said, ending);
                    });
                }
                catch (Exception error) when (error is ServerException { EndsLogin: false } or IOException or InvalidDataException) { SoloSay(Story.Title, StoryTrouble(error)); return; }
                menus.RaceTask(task);
            });
        }

        // ---- the scenes

        /// <summary>The pages of a scene over the whole screen; a tap anywhere goes on.</summary>
        async void StoryScene(StoryPage[] pages, string last, Action done)
        {
            var tale = Tale;
            for (int i = 0; i < pages.Length; i++)
            {
                var from = page;
                try { await tale.Prepare(pages[i]); }
                catch (Exception error) when (error is IOException or InvalidDataException) { Debug.LogWarning($"figures of a scene: {error.Message}"); }
                if (page != from) return;
                int answer = 0;
                StoryPicture(pages[i], i == pages.Length - 1 ? last : "下一句", way => answer = way);
                var window = dialog;
                while (window && window == dialog && answer == 0) await Awaitable.NextFrameAsync();
                if (page != from || answer == 0) return;
                if (answer < 0) break;
            }
            Close();
            done();
        }

        void StoryPicture(StoryPage shown, string next, Action<int> answer)
        {
            var tale = Tale;
            var over = Over(new Color(0.02f, 0.03f, 0.08f, 0.94f), new Color(0.02f, 0.03f, 0.08f, 0.94f), false);
            // `Over` reaches past the page on all sides.
            float high = page.rect.height - 8, wide = Mathf.Min(page.rect.width, high * 750 / 360), scale = wide / 750;
            var stage = At("Stage", over, Center, Vector2.zero, new Vector2(wide, 360 * scale));
            stage.gameObject.AddComponent<RectMask2D>();
            SchoolImage(stage, tale.Ground(shown, 1), TopLeft, Vector2.zero, new Vector2(512, 360) * scale);
            SchoolImage(stage, tale.Ground(shown, 2), TopLeft, new Vector2(512 * scale, 0), new Vector2(238, 360) * scale);
            foreach (var figure in shown.characters)
            {
                if (Story.Picture(figure) is not { } picture) continue;
                float fit = Mathf.Min(1, 360f / picture.height) * scale;
                var one = At("Figure", stage, BottomLeft, new Vector2(figure.x * 50 * scale, 0), new Vector2(picture.width, picture.height) * fit).gameObject.AddComponent<RawImage>();
                one.rectTransform.pivot = new Vector2(0.5f, 0);
                (one.texture, one.raycastTarget) = (picture, false);
                if (figure.flip) one.uvRect = new Rect(1, 0, -1, 1);
            }
            var ground = Shape(Stretch("Next", over), Color.clear, Color.clear);
            Clickable(ground, () => answer(1));
            var box = At("Words", over, Center, new Vector2(0, -page.rect.height / 2 + 122), new Vector2(Mathf.Min(page.rect.width - 36, 1500), 216));
            Framed(box, new Color(1, 1, 1, 0.5f), new Color(0.05f, 0.09f, 0.24f, 0.9f), new Color(0.05f, 0.12f, 0.3f, 0.92f), 12);
            float side = box.sizeDelta.x;
            Label(shown.speaker ?? "", box, TopLeft, new Vector2(30, -10), new Vector2(500, 44), 30, TextAnchor.MiddleLeft, Gold, true).Fitted();
            Label(shown.text ?? "", box, TopLeft, new Vector2(30, -58), new Vector2(side - 340, 146), 30, TextAnchor.UpperLeft, Color.white).Wrapped();
            Push(box, next, BottomRight, new Vector2(-20, 18), new Vector2(260, 84), Look.Main, 34, () => answer(1), true);
            Push(box, "跳过剧情", TopRight, new Vector2(-20, -18), new Vector2(260, 72), Look.Second, 28, () => answer(-1));
        }

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        internal async Awaitable DevMission(string name, int id)
        {
            await Tale.Load();
            var chapter = Array.Find(Tale.Chapters, one => one.name == name);
            DevChapter(chapter);
            while (Tale.Open != chapter) await Awaitable.NextFrameAsync();
            await Awaitable.WaitForSecondsAsync(0.5f);
            DevStep(Array.Find(chapter.steps, one => one.id == id));
        }

        private protected virtual void DevChapter(StoryChapter chapter) => StoryOpen(chapter);
        private protected virtual void DevStep(StoryStep step) => StoryRace(step);
#endif
    }
}
