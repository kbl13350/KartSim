using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>故事模式 of the 单人游戏 page (drawStoryList of ui/main-menu-view.ts) with its windows (ui/story-windows.ts).</summary>
    sealed partial class DesktopPages
    {
        const int CardWide = 272, CardHigh = 134, CardsShown = 8;
        Easel storyBoard, storyMap;
        int storyRow;
        bool storyBusy;
        RectTransform storyWords;

        private protected override void OpenStory(int? chapter = null) { Tale.Wanted = chapter; Go("story"); }

        void ShowStory()
        {
            storyBoard = CategoryPage("cat_scenario", Story.Title, "Story", DrawStories);
            storyBoard.wheel = (_, way) => StoryTurn(storyRow + way);
            page.gameObject.AddComponent<WebWheel>().turned = way => { if (!dialog) StoryTurn(storyRow + way); };
            storyMap = null;
            AskStory();
        }

        async void AskStory()
        {
            var board = storyBoard;
            bool wanted = Tale.Wanted != null;
            if (await StoryTry(Tale.Load()) && wanted) StoryTurn(Array.IndexOf(Tale.Chapters, Tale.Shown) / 2);
            if (board) board.Again();
        }

        /// <summary>true: it went well, and one is still on the page; else the page has told why.</summary>
        async Awaitable<bool> StoryTry(Awaitable work)
        {
            var board = storyBoard;
            try { await work; return board; }
            catch (ServerException refused) { if (board && !refused.EndsLogin) StorySays(Story.Told(refused)); }
            catch (Exception error) when (error is IOException or InvalidDataException) { if (board) StorySays(error.Message); }
            return false;
        }

        /// <summary>A message takes the place of the one before it.</summary>
        void StorySays(string words)
        {
            Lower(storyWords);
            Inform(Story.Title, words);
            storyWords = stack[^1];
        }

        void StoryTurn(int row)
        {
            row = Mathf.Clamp(row, 0, Mathf.Max(0, (Tale.Chapters.Length + 1) / 2 - CardsShown / 2));
            if (row == storyRow) return;
            storyRow = row;
            storyBoard.Again();
        }

        void DrawStories(Easel b)
        {
            var tale = Tale;
            var (list, info, bar) = (StoryPlace("scenario_bnt_list"), StoryPlace("scenario_grid"), StoryPlace("scenario_bnt_listBar"));
            if (!tale.Loaded) { b.Mid("读取中…", list.x + 276, list.y + 30, 16, Fact); return; }
            StoryChapter over = null;
            b.beat = 0;
            for (int i = 0; i < CardsShown && storyRow * 2 + i < tale.Chapters.Length; i++)
            {
                var chapter = tale.Chapters[storyRow * 2 + i];
                float x = list.x + i % 2 * (CardWide + 8), y = list.y + i / 2 * (CardHigh + 4);
                bool open = tale.CanOpen(chapter), done = tale.Cleared(chapter);
                string name = chapter.subTitle + chapter.title;
                int state = b.StateOf(name);
                if (state > 0) over = chapter;
                if (Story.Card(chapter, open ? state : 3) is { } face) b.Draw(face, x + (CardWide - face.width) / 2f, y + (CardHigh - face.height) / 2f, face.width, face.height);
                if (done) b.Art("~d074~b9ac~c5b4~b77c~bca8", x, y);
                else if (chapter.showNew) NewSign(b, x + CardWide, y - 2);
                b.Press(name, x, y, CardWide, CardHigh, () => { tale.Chosen = chapter.name; if (open) OpenChapter(chapter); else b.Again(); });
            }
            int rows = (tale.Chapters.Length + 1) / 2;
            b.Bar("stories", bar.x, bar.y, bar.width, bar.height, rows, CardsShown / 2, storyRow, StoryTurn);
            if ((over ?? tale.Shown) is { } shown) DrawChapter(b, info, shown);
        }

        /// <summary>It blinks; `right`: where it ends.</summary>
        void NewSign(Easel b, float right, float y)
        {
            b.beat = 0.5f;
            if (SchoolArt.Art(Time.unscaledTime % 1 < 0.5f ? "scenario_new_01" : "scenario_new_05") is { } sign) b.Draw(sign, right - sign.width, y, sign.width, sign.height);
        }

        static Rect StoryPlace(string name) { var at = WebWindows.Find(SchoolArt["menu"], name).at; return new Rect(at[0], at[1], at[2], at[3]); }

        /// <summary>The board of a chapter at the right.</summary>
        void DrawChapter(Easel b, Rect at, StoryChapter chapter)
        {
            var (tale, book) = (Tale, SchoolPack.Of(Story.Book));
            b.Art("scenario_select_chapter_btn_01", at.x, at.y, 750, 140);
            if (book.Picture("sub-" + chapter.name) is { } sub) b.Draw(sub, at.x + 328, at.y + 32, 420, 103);
            b.Mid(chapter.title, at.x + 375, at.y + 16.5f, 16, 0xffffff);
            var lines = b.Cut(chapter.desc, 14, 700);
            for (int i = 0; i < Mathf.Min(4, lines.Count); i++)
            {
                b.From(lines[i], at.x + 25, at.y + 51 + i * 21, 14, 0xffffff);
                b.From(lines[i], at.x + 25, at.y + 50 + i * 21, 14, Ink);
            }
            if (!tale.CanOpen(chapter)) b.Art("scenario_select_chapter_btn_lock", at.x, at.y);
            if (tale.Cleared(chapter) && SchoolArt.Art("img_clearIcon") is { } mark) b.Draw(mark, at.x + 750 - mark.width, at.y + 140 - mark.height, mark.width, mark.height);
            else if (chapter.showNew) NewSign(b, at.x + 744, at.y + 7);
        }

        // ---- the map of a chapter

        async void OpenChapter(StoryChapter chapter, string say = null, StoryPage[] ending = null)
        {
            if (storyBusy) return;
            storyBusy = true;
            try { if (!await StoryTry(Tale.Enter(chapter))) return; }
            finally { storyBusy = false; }
            Lower(storyWords);
            ShowMap();
            if (ending is { Length: > 0 }) ShowScene(ending, "开始比赛", () => { });
            else if (say != null) StorySays(say);
        }

        /// <summary>The line over a chapter's window: which one it is, a stroke, and its title.</summary>
        static void DrawHeader(Easel b, StoryChapter chapter, string name, Rect at)
        {
            float shift = Mathf.Max(0, Mathf.Ceil(430 + b.Wide(chapter.Label, 20) + 12 - 484));
            if (name == "divide") b.Art("img_scenario_main_TitleDivide", at.x + shift, at.y, at.width, at.height);
            else if (name == "title") b.From(chapter.title, at.x + shift, at.center.y, 20, 0xffffff);
            else b.From(chapter.Label, at.x, at.center.y, 20, 0xd1b791);
        }

        void ShowMap()
        {
            var (tale, chapter) = (Tale, Tale.Open);
            var pack = Story.Pack(chapter);
            var pages = tale.Pages();
            int page = tale.Place(tale.Current) is { } now ? Story.PageOf(pages, now) : 0;
            RectTransform window = null;
            void Leave() => Lower(window);
            void Turn(int way) { page = Mathf.Clamp(page + way, 0, pages.Length - 1); storyMap.Again(); }
            void Ground(Easel b, Rect holder, float left, float top)
            {
                // The pictures of the map end at its frame.
                for (int i = 0; i < tale.Map.pieces.Length; i++)
                {
                    var (at, uv) = (tale.Map.pieces[i].at, tale.Map.pieces[i].uv);
                    if (pack.Picture($"map-{i}") is not { } picture) continue;
                    var whole = new Rect(left + at[0], top + at[1], at[2], at[3]);
                    b.Slice(picture, whole.x, whole.y, whole.width, whole.height, Rect.MinMaxRect(uv[0], uv[1], uv[2], uv[3]), holder);
                }
            }
            void Steps(Easel b, Rect holder)
            {
                float from = pages[page], left = holder.x + tale.Map.ground[0] - from, top = holder.y + tale.Map.ground[1];
                Ground(b, holder, left, top);
                var start = tale.Map.start;
                if (Story.Whole(from, new Rect(start[0], start[1], start[2], start[3]))) b.Art("startPoint", left + start[0], top + start[1]);
                (string title, Rect at)? hint = null;
                foreach (var step in chapter.steps)
                {
                    if (tale.Place(step) is not { } at || Story.PageOf(pages, at) != page && !Story.Whole(from, at)) continue;
                    bool open = tale.CanPlay(chapter, step);
                    string name = $"{step.id} {step.title}";
                    at.position += new Vector2(left, top);
                    if (b.Near(name)) hint = (step.title, at);
                    b.Art("chapter_button_" + (b.StateOf(name, !open) + 1), at.x, at.y, at.width, at.height);
                    if (tale.Cleared(chapter, step.id)) b.Art("button_clear", at.x - 2, at.y + 8);
                    b.Press(name, at.x, at.y, at.width, at.height, () => ShowStep(step), !open);
                }
                if (tale.Map.dao && tale.Place(tale.Current) is { } stand && Story.Whole(from, stand)) b.Art("dao02", left + stand.x - 7, top + stand.y - 52, 80, 82);
                if (hint is not { } told || !tale.Map.tip) return;
                float wide = Mathf.Ceil(b.Wide(told.title, 14)) + 20, x = Mathf.Floor(told.at.center.x - wide / 2), y = told.at.y - 24;
                b.Frame("DefaultTooltipNew", 0, x, y, wide, 19);
                b.Mid(told.title, x + wide / 2, y + 9.5f, 14, 0xffffff);
            }
            window = Raise("Map", Leave);
            storyMap = Easel.On(window, "Map", b => b.Tree(SchoolArt["map"], new Easel.Hooks
            {
                visible = (name, _) => name switch { "scrLeft" => page > 0, "scrRight" => page < pages.Length - 1, "chapterClear" => tale.Cleared(chapter), _ => null },
                button = name => name switch { "goBackButton" => (Leave, false, false, "关闭"), "scrLeft" => (() => Turn(-1), false, false, "上一页"), "scrRight" => (() => Turn(1), false, false, "下一页"), _ => null },
                draw = (name, node, at) =>
                {
                    if (name is "chapter" or "divide" or "title") DrawHeader(b, chapter, name, at);
                    else if (name == "mapHolder") Steps(b, at);
                    else if (name == "story") Told(b, node, chapter.desc, at);
                    else return false;
                    return true;
                },
            }));
            storyMap.from = SchoolArt;
            storyMap.Now();
        }

        /// <summary>The lines of words that the web client breaks at any letter itself (wrapStoryText); a rim takes room, too.</summary>
        static List<string> Turned(Easel b, WebNode node, string text, float width) => b.Cut(text, node.size ?? 16, width, 2 * (node.stroke ?? 0));

        static int LineHigh(WebNode node) => (int)(1.448f * (node.size ?? 16)) + 2 * (int)(node.stroke ?? 0) + (node.space ?? 0);
        static int LinesIn(WebNode node, float height) => Mathf.Max(1, (int)((height + (node.space ?? 0)) / LineHigh(node)));

        /// <summary>Such words in their place (paintStoryLabel): letter by letter, as many lines as it holds.</summary>
        static void Told(Easel b, WebNode node, string text, Rect at)
        {
            int px = node.size ?? 16, rim = (int)(node.stroke ?? 0), high = LineHigh(node);
            string align = node.align ?? "";
            var (ink, alpha) = Easel.Ink(node.colors?[0]);
            var lines = Turned(b, node, text, at.width).Take(LinesIn(node, at.height)).ToArray();
            float y = at.y + (align.Contains("vcenter") ? Mathf.Max(0, (at.height - lines.Length * high + (node.space ?? 0)) / 2) : 0) + rim;
            foreach (string line in lines)
            {
                float wide = b.Wide(line, px) + 2 * rim * line.Length, x = Mathf.Floor(at.x + (at.width - wide) * (align.Contains("right") ? 1 : align.Contains("hcenter") ? 0.5f : 0)) + rim;
                b.Say(line, x, y + px * 0.056f, wide + 4, px + 6, px, ink, -1, rim > 0 ? Easel.Ink(node.rim ?? "black").rgb : Sheet.NoRim, 0.55f, alpha, 2 * rim);
                y += high;
            }
        }

        // ---- a step

        void ShowStep(StoryStep step)
        {
            var (tale, book, chapter) = (Tale, SchoolPack.Of(Story.Book), Tale.Open);
            var track = Story.Track(step);
            string refused = tale.Refused(step);
            bool cleared = tale.Cleared(chapter, step.id);
            int emblem = tale.Emblem(step);
            RectTransform window = null;
            void Leave() => Lower(window);
            void Start() { if (refused != null) return; Lower(window); PlayStep(step); }
            window = Raise("Step", Leave, Start);
            window.gameObject.AddComponent<WebKeys>().Set(code => { if (code == 63) Start(); });
            var board = Easel.On(window, "Step", b => b.Tree(SchoolArt["ready"], new Easel.Hooks
            {
                visible = (name, _) => name switch { "아이템배틀" => false, "clearStep" => cleared, "emblem" => emblem > 0, "trackTheme" => false, _ => null },
                label = name => name switch { "scenarioChapterTitle" => chapter.title, "scenarioTitle" => step.title, "out_trackName" => track == null ? "" : (track.reverse ? "[反]" : "") + track.title, _ => null },
                button = name => name switch { "시작" => (Start, refused != null, false, "开始"), "goBackButton" => (Leave, false, false, "关闭"), _ => null },
                picture = name => name == "emblem" ? "" : null,
                draw = (name, node, at) =>
                {
                    string words = name switch { "synopsis" => step.synopsis, "howtoClear" => step.howToClear, "missionText" => tale.Mission(step), "lblPrize" => tale.Prize(step), _ => null };
                    if (words != null) { Told(b, node, words, at); return true; }
                    var picture = name switch { "step" => book.Picture("step-" + step.stepTitleId), "missionImage" => book.Picture(step.picture), "emblem" => book.Picture("emblem-" + emblem), _ => null };
                    if (picture) { if (name == "step") b.Draw(picture, at.x, at.y, 50, 50); else b.Draw(picture, at.x, at.y, at.width, at.height); return true; }
                    if (name == "step")
                    {
                        b.Fill(at.x, at.y, at.width, at.height, 0x102668, 0.85f);
                        b.Mid($"第 {step.id} 关", at.center.x, at.center.y, 20, 0xffffff);
                    }
                    else if (name == "trackInfoCard")
                    {
                        if (step.Multi) b.Art("~ba40~d2f0~d2b8~b799@zz", at.x, at.y, at.width, at.height); else if (track != null) b.Card(track.card, at.x, at.y, at.width, at.height);
                        if (track is { reverse: true } && WebUi.Picture("solo/reverse") is { } stamp) b.Draw(stamp, at.x, at.y, at.width, at.height);
                    }
                    else if (name == "itemPanel") StoryPrize(b, step, emblem, at);
                    else return false;
                    return true;
                },
            }));
            board.from = SchoolArt;
            board.Now();
            if (track != null) ThemeIcon(window, track.theme, 161, 780, 30);
            SeatStory(KartStage.Beside(window, 500, 93, 600, 500, 29.05f, 5.55f, 4.373f, 0.8f, 45.83f, -0.2f), step);
            if (refused != null) StorySays(refused);
        }

        static void StoryPrize(Easel b, StoryStep step, int emblem, Rect at)
        {
            if (emblem > 0) return;
            if (step.currency != null) { if (SchoolArt.Art(step.currency == "rp" ? "RP" : "common_icon_" + step.currency) is { } sign) b.Fit(sign, at.x, at.y, at.width, at.height, 99); }
            else if (step.category is { } category) b.Thing(category, step.itemId ?? 0, at.x, at.y, at.width, at.height, side: at.width);
        }

        async void SeatStory(KartStage place, StoryStep step)
        {
            var kart = await StoryRider(step);
            if (!kart) return;
            if (place) place.Seat(kart); else UnityEngine.Object.Destroy(kart.gameObject);
        }

        // ---- the scenes

        void PlayStep(StoryStep step)
        {
            var pages = Tale.Scene(step.visualScene);
            if (pages.Length > 0) ShowScene(pages, "开始比赛", () => RaceStep(step)); else RaceStep(step);
        }

        async void RaceStep(StoryStep step)
        {
            if (step.Multi)
            {
                foreach (var window in stack.ToArray()) Lower(window);
                OpenRooms("speedIndi");
                return;
            }
            var chapter = Tale.Open;
            SoloTask task = null;
            if (await StoryTry(Began())) LeaveForTask("story", task);
            async Awaitable Began() => task = await Tale.Race(step, (said, cleared) =>
            {
                var ending = cleared ? Tale.Scene(step.extraScene) : null;
                if (ending is { Length: > 0 } && said != null) Tell(said);
                OpenChapter(chapter, said, ending);
            });
        }

        /// <summary>The pages of a scene over the hidden map; `done` when the last one is read, or they are skipped.</summary>
        void ShowScene(StoryPage[] pages, string last, Action done)
        {
            var (tale, chapter) = (Tale, Tale.Open);
            var message = WebWindows.Find(SchoolArt["scene"], "msg");
            var (map, box) = (storyMap ? storyMap.gameObject : null, new Rect(message.at[0], message.at[1], message.at[2], message.at[3]));
            int page = 0, turn = 0, most = LinesIn(message, box.height);
            RectTransform window = null;
            Easel board = null;
            string[] turns = null;
            void Leave() { Lower(window); if (map) map.SetActive(true); done(); }
            async void Load(int at)
            {
                if (at < pages.Length && await StoryTry(tale.Prepare(pages[at])) && board) board.Again();
            }
            void Next()
            {
                if (turn < turns.Length - 1) turn++;
                else if (page == pages.Length - 1) { Leave(); return; }
                else { (page, turn, turns) = (page + 1, 0, null); Load(page + 1); }
                board.Again();
            }
            if (map) map.SetActive(false);
            window = Raise("Scene", Leave, Next);
            board = Easel.On(window, "Scene", b =>
            {
                var shown = pages[page];
                turns ??= Story.Turns(Turned(b, message, shown.text ?? "", box.width), most);
                string next = page == pages.Length - 1 && turn == turns.Length - 1 ? last : "下一句";
                b.Tree(SchoolArt["scene"], new Easel.Hooks
                {
                    label = name => name == "msgName" ? shown.speaker ?? "" : null,
                    button = name => name switch { "next" => (Next, false, false, next), "goBackButton" => (Leave, false, false, "跳过剧情"), _ => null },
                    draw = (name, node, at) =>
                    {
                        if (name is "chapter" or "divide" or "title") DrawHeader(b, chapter, name, at);
                        else if (name is "Background1" or "Background2") { if (tale.Ground(shown, name[^1] - '0') is { } ground) b.Draw(ground, at.x, at.y, at.width, at.height); }
                        else if (name == "msg") Told(b, node, turns[turn], at);
                        else if (name == "sceneContainer")
                        {
                            foreach (var figure in shown.characters)
                            {
                                if (Story.Picture(figure) is not { } picture) continue;
                                float scale = Mathf.Min(1, at.height / picture.height), wide = picture.width * scale, high = picture.height * scale;
                                b.Draw(picture, at.x + figure.x * 50 - wide / 2, at.yMax - high, wide, high, figure.flip ? new Rect(picture.width, 0, -picture.width, picture.height) : null);
                            }
                            b.Press("场景", at.x, at.y, at.width, at.height, Next);
                        }
                        else return false;
                        return true;
                    },
                });
            });
            board.from = SchoolArt;
            board.Now();
            Load(0);
            Load(1);
        }

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        private protected override void DevChapter(StoryChapter chapter) { Go("story"); OpenChapter(chapter); }
        private protected override void DevStep(StoryStep step) => RaceStep(step);
#endif
    }
}
