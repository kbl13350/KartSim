using System;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>挡人模式, before the race: what the own side has to do (roadblock-mission-notice.ts), on computers and phones.</summary>
    sealed class RoadblockNotice : MonoBehaviour
    {
        const float LastsMs = 4000, TurnMs = 500;
        ArtPage page;
        Sheet sheet;
        RectTransform field;
        float begun;
        AwaitableCompletionSource done;

        public static async Awaitable Show(Transform over, bool runner)
        {
            var field = UiKit.Stretch("RoadblockNotice", over);
            var notice = field.gameObject.AddComponent<RoadblockNotice>();
            (notice.field, notice.page, notice.begun, notice.done) = (field, new ArtPage(runner ? "mission-runner" : "mission-blocker"), Time.unscaledTime, new AwaitableCompletionSource());
            notice.sheet = new Sheet(UiKit.Stretch("Mission", field));
            await notice.done.Awaitable;
        }

        void Update()
        {
            float ms = (Time.unscaledTime - begun) * 1000;
            if (ms > LastsMs) { Destroy(gameObject); return; }
            int frame = (int)(ms / TurnMs) % 2;
            sheet.Begin();
            page.Paint(sheet, node => new ArtState { shown = node.kind != "ImageBoard" || node.name.EndsWith(frame.ToString()) }, new Vector2((field.rect.width - 1600) / 2, (field.rect.height - 900) / 2));
            sheet.End();
        }

        void OnDestroy() => done?.TrySetResult();
    }

    /// <summary>挡人模式: one runner against all others, three minutes (roadblock-result-view.ts, roadblock-result-presentation.ts).</summary>
    sealed class RoadblockShow : GameShow
    {
        const float ResultMs = 6000, ToldMs = 3000;
        ArtPage page;
        RoomMember[] roster;
        Action back;
        double begun, shownAt, toldAt = double.NegativeInfinity;
        bool runner;

        internal override bool Places => false;
        internal override bool Laps => false;
        internal override bool Banners => false;
        internal override string FlagOn => Rules?.runnerId;

        protected override void Begin()
        {
            runner = race.Mode == RaceMode.Runner;
            begun = race.Clock;
            if (runner) Model("runnerFlag")?.Fade(0.3f);
            page = new ArtPage(runner ? "road-runner" : "road-blocker");
            roster = race.Race.roster.OrderBy(member => member.playerId == Rules.runnerId ? -1 : member.slot).ToArray();
        }

        JObject End => Rules?.roadblockEnd;

        protected override void Show(double now, float seconds)
        {
            if (back != null) { if (now - shownAt >= ResultMs) Leave(); return; }
            var rules = Rules;
            if (rules == null) return;
            if (Kart(rules.runnerId) is { } marked) Put("runnerFlag", now - begun, marked.position, marked.forward, marked.up, marked.localScale.x);
            double left = rules.limitMs;
            if (race.StartedAt is { } start) left = Math.Clamp(rules.limitMs - ((End is { } end ? race.Local((double)end["endAt"]) : now) - start), 0, rules.limitMs);
            var state = race.OwnStates.now;
            var chased = race.Of(rules.runnerId);
            sheet.Begin();
            page.Paint(sheet, node => node.name switch
            {
                "min" => new ArtState { text = Two(left, 60000, 100) },
                "sec" => new ArtState { text = Two(left, 1000, 60) },
                "mil" => new ArtState { text = Two(left, 10, 100) },
                "myLap" => new ArtState { text = Mathf.Clamp(chased?.lap ?? 1, 1, state.laps).ToString() },
                "totalLap" => new ArtState { text = state.laps.ToString() },
                // On a phone beside its map and over the list.
                "digit" => new ArtState { move = Web ? default : new Vector2(Stage.x - 280, 0) },
                "rankboard" => new ArtState { move = Web ? default : new Vector2(-Stage.x, -212) },
                _ => default,
            }, Stage);
            sheet.End();
        }

        internal override void Refused()
        {
            if (race.Clock - toldAt <= ToldMs) return;
            toldAt = race.Clock;
            GameWindow.Tell(race.Hud.transform, "系统提示", ArenaArt.Data.words["roadBlockNoReset"]);
        }

        internal override bool Results(Action back)
        {
            (this.back, shownAt) = (back, race.Clock);
            GameWindow.Close();
            bool won = End != null && (bool)End["runnerWon"];
            string reason = (string)End?["reason"];
            if (Web && race.Reward is { } reward) GameWindow.Toast(race.Hud.transform, "本局奖励 " + string.Join(" ", RaceNews.Reward(reward)), 6);
            race.StandAlone(Rules.runnerId, won);
            Music.Result(End != null && won == (Rules.runnerId == race.Link.PlayerId));
            var results = new ArtPage("road-results");
            sheet.Begin();
            results.Paint(sheet, node =>
            {
                if (node.name.StartsWith("roadblockName")) return At(node) is { } member ? new ArtState { text = member.name, phone = member.phone } : new ArtState { text = "" };
                if (node.name == "roadblockRow0") return new ArtState { shown = reason != "runner-left" };
                if (node.name.StartsWith("roadblockRow")) return new ArtState { shown = At(node) != null };
                return node.name switch
                {
                    "roadblockRunnerLeft" => new ArtState { shown = reason == "runner-left" },
                    "runnerWin" => new ArtState { shown = End != null && won },
                    "runnerLose" => new ArtState { shown = End != null && !won },
                    "limitTime" => new ArtState { text = $"限制时间：{(int)(Rules.limitMs / 60000)} 分钟" },
                    "finishTime" => new ArtState { shown = won, text = won ? $"完成时间：{((double)End["endAt"] - race.Race.startAt) / 1000:0.00} 秒" : "" },
                    "runnerRetire" => new ArtState { shown = End != null && !won },
                    _ => default,
                };
            }, Stage);
            sheet.End();
            if (!Web) Foot(Leave);
            return true;
        }

        RoomMember At(ArtNode node) => int.Parse(node.name[^1..]) is var row && row < roster.Length ? roster[row] : null;

        void Leave() { var then = back; back = () => { }; shownAt = double.PositiveInfinity; then?.Invoke(); }
    }
}
