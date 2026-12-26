using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in from the packs (tools/school_content.py) and from the server's JSON
    sealed class StoryStep
    {
        public int id, type;
        public string title, synopsis, howToClear, missionText, visualScene, extraScene, mode, prize, stepTitleId, picture, currency;
        public int[] preConditionIds = Array.Empty<int>(), otherWayLockIds = Array.Empty<int>();
        public bool isFinalStep;
        public int? category, itemId, emblem;
        public int goal;
        public StoryMission mission;
        public bool Multi => mode == "multi";
    }
    sealed class StoryChapter
    {
        public int id;
        public string name, title, subTitle, desc;
        public bool regular, showNew;
        public int? preClearChapterId;
        public StoryStep[] steps;
        public string Label => string.IsNullOrEmpty(subTitle) ? "章节" : subTitle;
    }
    /// <summary>One in a scene; `x` runs from 0 to 15 over the stage.</summary>
    sealed class StoryFigure { public string id, picture; public float x; public bool flip; }
    sealed class StoryPage { public string background, speaker, text; public StoryFigure[] characters = Array.Empty<StoryFigure>(); }
    sealed class StoryPiece { public float[] at, uv; }
    /// <summary>The map of a chapter in its own pixels, and its scenes.</summary>
    sealed class StoryMap
    {
        public const int Wide = 764, High = 506;
        public float[] ground, start;
        public StoryPiece[] pieces;
        public Dictionary<int, float[]> places;
        public bool dao, tip;
        public Dictionary<string, StoryPage[]> scenes;
    }
    sealed class StoryProgress { public Dictionary<string, int[]> cleared = new(); public Dictionary<string, double> goals = new(); }
    sealed class StoryInfo { public string reward; public int emblem; public double goal; public long minExp; }
    sealed class StorySnapshot { public StoryProgress progress = new(); public Dictionary<int, StoryInfo> steps = new(); }
    sealed class StoryRun { public string key, track; public int chapter, step; }
    sealed class StoryFinish { public string key, track; public int laps, elapsedMs; }
    sealed class StoryReceipt { public string key, reward; public bool first; }
#pragma warning restore 0649

    /// <summary>
    /// 故事模式 as both the page of the computer and that of the phone need it: the chapters, what is open, the races and what the server
    /// says to them (story/story-progress.ts, story/story-api.ts and timeattack/ready-story.ts of the web client).
    /// </summary>
    sealed class Story
    {
        public const string Title = "故事模式", Book = "chapters";

        readonly Server server;
        readonly Func<Outfit> dressed;
        public StoryChapter[] Chapters { get; private set; } = Array.Empty<StoryChapter>();
        StorySnapshot told;
        /// <summary>The chapter whose map is open, and the one chosen last in the list.</summary>
        public StoryChapter Open { get; private set; }
        public string Chosen;
        /// <summary>The chapter that a wish of 回归任务 leads to, once the chapters are read.</summary>
        public int? Wanted;
        public StoryMap Map { get; private set; }
        public bool Loaded => told != null;

        public Story(Server server, Func<Outfit> dressed) => (this.server, this.dressed) = (server, dressed);

        public static SchoolPack Pack(StoryChapter chapter) => SchoolPack.Of("story-" + chapter.name);

        public async Awaitable Load()
        {
            var pack = await SchoolPack.Open(Book, server.Address);
            if (Chapters.Length == 0) Chapters = JsonConvert.DeserializeObject<StoryChapter[]>(pack.Data.Document.story);
            if (Array.Find(Chapters, one => one.id == Wanted) is { } wanted) Chosen = wanted.name;
            Wanted = null;
            await Ask();
        }

        /// <summary>Opens a chapter's map, with what its steps give.</summary>
        public async Awaitable Enter(StoryChapter chapter)
        {
            var pack = await SchoolPack.Open("story-" + chapter.name, server.Address);
            var map = JsonConvert.DeserializeObject<StoryMap>(pack.Data.Document.story);
            await Ask(chapter.id);
            if (Open != null && Open != chapter) SchoolPack.Close("story-" + Open.name);
            (Open, Map, Chosen) = (chapter, map, chapter.name);
        }

        async Awaitable Ask(int chapter = 0)
        {
            await Recover();
            told = await server.Request<StorySnapshot>("/api/story" + (chapter > 0 ? "?chapter=" + chapter : ""));
        }

        // ---- what is open

        public bool Cleared(StoryChapter chapter, int step) => told.progress.cleared.TryGetValue(chapter.name, out var done) && done.Contains(step);
        /// <summary>One of the steps before it is cleared, and its fork has not gone the other way.</summary>
        public bool CanPlay(StoryChapter chapter, StoryStep step) =>
            (step.preConditionIds.Length == 0 || step.preConditionIds.Any(id => Cleared(chapter, id))) && (Cleared(chapter, step.id) || !step.otherWayLockIds.Any(id => Cleared(chapter, id)));

        /// <summary>Those told to be the end, else those that nothing depends on.</summary>
        static StoryStep[] Last(StoryChapter chapter)
        {
            var told = chapter.steps.Where(step => step.isFinalStep).ToArray();
            return told.Length > 0 ? told : chapter.steps.Where(step => !chapter.steps.Any(other => other.preConditionIds.Contains(step.id))).ToArray();
        }

        /// <summary>Once one of its ends is: a fork's other branch never has to be played.</summary>
        public bool Cleared(StoryChapter chapter) => chapter.steps != null && Last(chapter).Any(step => Cleared(chapter, step.id));

        /// <summary>The steps of the shortest way to an end.</summary>
        static int Needed(StoryChapter chapter)
        {
            var known = new Dictionary<int, int>();
            int Depth(StoryStep step, HashSet<int> seen)
            {
                if (known.TryGetValue(step.id, out int depth)) return depth;
                if (!seen.Add(step.id)) return 1;
                return known[step.id] = 1 + step.preConditionIds.Select(id => Array.Find(chapter.steps, one => one.id == id)).Where(one => one != null).Select(one => Depth(one, seen)).DefaultIfEmpty(0).Min();
            }
            var last = Last(chapter);
            return last.Length > 0 ? last.Min(step => Depth(step, new HashSet<int>())) : chapter.steps.Length;
        }

        /// <summary>The picture of its card: 0 as it lies there, 1 under the mouse, 2 pressed, 3 locked.</summary>
        public static Texture2D Card(StoryChapter chapter, int state) => SchoolPack.Of(Book).Picture($"card-{chapter.name}-{state}") ?? SchoolPack.Of(Book).Picture($"card-{chapter.name}-1");

        public string Done(StoryChapter chapter) => chapter.steps == null ? "暂无关卡数据" : $"已完成 {Math.Min(told.progress.cleared.GetValueOrDefault(chapter.name)?.Length ?? 0, Needed(chapter))} / {Needed(chapter)} 关";

        /// <summary>A chapter needs the one it names; the main story also the main chapter before it.</summary>
        public bool CanOpen(StoryChapter chapter)
        {
            if (chapter.steps == null) return false;
            if (chapter.preClearChapterId is { } before && Array.Find(Chapters, one => one.id == before) is { } first && !Cleared(first)) return false;
            var main = Chapters.Where(one => one.regular).ToList();
            return !chapter.regular || main.IndexOf(chapter) is var at && (at <= 0 || Cleared(main[at - 1]));
        }

        /// <summary>The chapter whose board is shown when none is pointed at.</summary>
        public StoryChapter Shown => Array.Find(Chapters, one => one.name == Chosen) ?? Array.Find(Chapters, one => CanOpen(one) && !Cleared(one)) ?? Chapters.FirstOrDefault();

        // ---- its map

        /// <summary>Where the rider stands: the first open step not yet cleared, else the last cleared one.</summary>
        public StoryStep Current => Array.Find(Open.steps, step => CanPlay(Open, step) && !Cleared(Open, step.id)) ?? Array.FindLast(Open.steps, step => Cleared(Open, step.id)) ?? Open.steps.FirstOrDefault();
        static Rect Box(float[] at) => new(at[0], at[1], at[2], at[3]);
        public Rect? Place(StoryStep step) => step != null && Map.places.TryGetValue(step.id, out var at) ? Box(at) : null;

        /// <summary>Where the pages of a map begin that is wider than its window: a page ends where a step would be cut.</summary>
        public float[] Pages()
        {
            var places = Map.places.Values.Select(Box).ToArray();
            float wide = Math.Max(Map.pieces.Select(piece => piece.at[0] + piece.at[2]).DefaultIfEmpty(0).Max(), places.Select(at => at.xMax).DefaultIfEmpty(0).Max()), last = Math.Max(0, wide - StoryMap.Wide);
            var pages = new List<float> { 0 };
            while (pages[^1] < last)
            {
                float start = pages[^1], edge = start + StoryMap.Wide;
                float next = places.Where(at => at.x > start && at.x < edge && at.xMax > edge).Select(at => at.x).DefaultIfEmpty(edge).Min();
                pages.Add(Math.Min(last, Math.Max(start + 1, next)));
            }
            return pages.ToArray();
        }

        /// <summary>The first page that a place is whole on, else the one with its middle.</summary>
        public static int PageOf(float[] pages, Rect at)
        {
            int whole = Array.FindIndex(pages, from => Whole(from, at));
            if (whole >= 0) return whole;
            int found = Array.FindIndex(pages, from => at.center.x >= from && at.center.x < from + StoryMap.Wide);
            return found >= 0 ? found : pages.Length - 1;
        }
        public static bool Whole(float from, Rect at) => at.x >= from && at.xMax <= from + StoryMap.Wide;

        // ---- a step

        StoryInfo Info(StoryStep step) => told.steps.GetValueOrDefault(step.id);
        public string Prize(StoryStep step) => Info(step)?.reward is { Length: > 0 } reward ? reward : step.prize ?? "";
        /// <summary>0 for none.</summary>
        public int Emblem(StoryStep step) => Info(step)?.emblem is > 0 and var emblem ? emblem : step.emblem ?? 0;

        /// <summary>"赛道完成 %d回/%d回" with what has been done of it.</summary>
        public string Mission(StoryStep step)
        {
            double goal = Info(step)?.goal is > 0 and var asked ? asked : step.goal > 0 ? step.goal : 1;
            double amount = Cleared(Open, step.id) ? goal : Math.Clamp(step.goal > 0 ? told.progress.goals.GetValueOrDefault($"{Open.id}.{step.id}") : 0, 0, goal);
            int place = 0;
            return Regex.Replace(step.missionText ?? "", @"%d|%\.(\d)f", found =>
            {
                double value = place++ == 0 ? amount : goal;
                return found.Groups[1].Success ? (value / 1000).ToString("F" + found.Groups[1].Value) : value.ToString("0");
            });
        }

        public static TrackEntry Track(StoryStep step) => step.mission == null ? null : Content.Track(step.mission.track);

        /// <summary>Why it cannot be driven now, or null.</summary>
        public string Refused(StoryStep step)
        {
            if (Info(step)?.minExp is > 0 and var least && server.Me?.progress is { } mine && mine.exp < least) return Says("EXP_REQUIRED");
            return step.Multi || Track(step) != null ? null : $"赛道 {step.mission?.track} 不在本地资源中";
        }

        /// <summary>Who drives what in it: the story's own rider and kart where it has some.</summary>
        public Outfit Outfit(StoryStep step)
        {
            var outfit = dressed();
            if (step.mission?.fixedKartId is { } kart && Content.Kart(kart) != null) outfit = outfit.With(Server.KartSlot, kart);
            if (step.mission?.fixedCharId is { } character && Content.Rider(character, 0) != null) outfit = outfit.With(1, character);
            return outfit;
        }

        public StoryPage[] Scene(string name) => string.IsNullOrEmpty(name) ? Array.Empty<StoryPage>() : Map.scenes.GetValueOrDefault(name) ?? Array.Empty<StoryPage>();

        /// <summary>A figure's pictures come in a pack of its own.</summary>
        static string Cast(string id) => "cast-" + Regex.Replace(id, "[^a-zA-Z0-9_-]", one => "~" + ((int)one.Value[0]).ToString("x"));
        public async Awaitable Prepare(StoryPage page)
        {
            foreach (string id in page.characters.Where(one => !string.IsNullOrEmpty(one.picture)).Select(one => one.id).Distinct())
                if (Content.Solo(Cast(id)) != null) await SchoolPack.Open(Cast(id), server.Address);
        }
        public static Texture2D Picture(StoryFigure figure) => SchoolPack.Of(Cast(figure.id))?.Picture(figure.picture);
        public Texture2D Ground(StoryPage page, int half) => string.IsNullOrEmpty(page.background) ? null : Pack(Open).Picture($"ground-{page.background}_{half}");

        /// <summary>The words of a page in as many turns as its box holds lines.</summary>
        public static string[] Turns(List<string> lines, int most) => Enumerable.Range(0, Math.Max(1, (lines.Count + most - 1) / most)).Select(i => string.Join("\n", lines.Skip(i * most).Take(most))).ToArray();

        // ---- its race

        /// <summary>Tells the server and makes the race. `back`: on the page again, with what is to be said and whether the step is cleared.</summary>
        public async Awaitable<SoloTask> Race(StoryStep step, Action<string, bool> back)
        {
            var (chapter, mission) = (Open, step.mission);
            var track = Track(step) ?? throw new InvalidDataException(Refused(step));
            byte[] recording = mission.rival != null ? Pack(chapter).File($"run-{step.id}.ksv") : null;
            await Recover();
            var run = await server.Request<StoryRun>("/api/story/start", new JObject { ["chapter"] = chapter.id, ["step"] = step.id, ["track"] = track.id });
            if (run?.key == null || run.chapter != chapter.id || run.step != step.id || !run.track.Equals(track.id, StringComparison.OrdinalIgnoreCase)) throw new ServerException("INVALID_STORY_RUN");
            Awaitable<string> settled = null;
            var race = new StoryRace(mission, Outfit(step), recording);
            return new SoloTask
            {
                track = track, mode = new SoloMode(mission.speed, false), mission = race,
                // The server is told at the line, so nothing is lost when the game is closed there.
                Line = (outcome, _) => { if (outcome.cleared) settled ??= Settle(new StoryFinish { key = run.key, track = run.track, laps = mission.kind == "Tracing" && race.Forced == true ? 0 : mission.laps, elapsedMs = outcome.ms }); },
                Back = async outcome => { string said = settled != null ? await settled : null; back(said, outcome.cleared && failure == null); },
            };
        }

        /// <summary>What went wrong with the last finish.</summary>
        string failure;

        async Awaitable<string> Settle(StoryFinish finish)
        {
            failure = null;
            try { return await Send(finish) is { first: true, reward: { Length: > 0 } reward } ? "首次通关奖励  " + reward : null; }
            catch (ServerException error) { return failure = Told(error); }
        }

        string Waiting => $"{Server.Place}story.{server.Address}.{server.Me?.account?.username}";

        async Awaitable<StoryReceipt> Send(StoryFinish finish)
        {
            string kept = JsonConvert.SerializeObject(finish), place = Waiting;
            PlayerPrefs.SetString(place, kept);
            PlayerPrefs.Save();
            try
            {
                var receipt = await server.Request<StoryReceipt>("/api/story/finish", JObject.Parse(kept));
                if (receipt?.key != finish.key) throw new ServerException("BAD_RECEIPT", true);
                PlayerPrefs.DeleteKey(place);
                if (receipt.first) await server.Refresh();
                return receipt;
            }
            catch (ServerException error) when (!error.Retry && !error.EndsLogin) { PlayerPrefs.DeleteKey(place); throw; }
        }

        /// <summary>A finish that did not reach the server goes there before anything else is asked.</summary>
        async Awaitable Recover()
        {
            if (PlayerPrefs.GetString(Waiting) is { Length: > 0 } kept) await Send(JsonConvert.DeserializeObject<StoryFinish>(kept));
        }

        public static string Told(ServerException error) => Says(error.Code);
        static string Says(string code) => code switch
        {
            "INVALID_STORY_STEP" => "关卡资料已更新，请重新打开这一章。",
            "STORY_LOCKED" => "上一关尚未通关或已选择另一条路线。",
            "STORY_RUN_EXPIRED" => "本局已失效，请重新开始关卡。",
            "INVALID_STORY_RESULT" => "比赛用时、赛道或圈数与本关不符，未计入通关。",
            "LOGIN_REQUIRED" => "请登录账号后继续。",
            "EXP_REQUIRED" => "经验不足，请达到关卡要求后再试。",
            _ => "暂时无法同步故事进度，请重新打开故事模式重试。",
        };
    }
}
