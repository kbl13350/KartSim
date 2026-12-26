using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// What a race with others adds to the computer's display (DesktopHud): everybody's place and mark, how the race ends, what is
    /// said and the results, all as the web client shows it.
    /// </summary>
    sealed class DesktopRaceDisplay : IRaceDisplay
    {
        const float BarHeight = 84;
        readonly RaceNews news = new();
        readonly List<Racer> racers = new();
        readonly List<RankBoard.Row> rows = new();
        DesktopHud hud;
        RectTransform root;
        Sheet over, chat;
        RaceTalk talk;
        DesktopResults results;

        public void Begin(IRaceView race)
        {
            hud = (DesktopHud)RaceHud.Current;
            news.Begin(race);
            racers.Clear();
            foreach (var member in race.Race.roster) if (race.Of(member.playerId) is { } racer) racers.Add(racer);
            root = UiKit.Stretch("Race", hud.Over);
            over = new Sheet("News", root);
            chat = new Sheet("Chat", root);
            chat.Root.anchoredPosition = new Vector2(9, -735);
            chat.Root.sizeDelta = new Vector2(520, 156);
            var field = WebUi.Type(root, "Field", 9 + 15.6f, 735 + 156 * 0.93f - 22, 520 * 0.94f, 22, 16, 0xffffff, limit: 20);
            talk = RaceTalk.Create(field, root.gameObject, () => news.MayTalk && results == null, text => news.Say(text, news.Notice));
        }

        public void Show(IRaceView race, in KartState own)
        {
            var play = (race as MultiRace)?.Play;
            news.Update(play?.Banners ?? true);
            hud.Arrived = race.Own.finished || news.Banner != null || results != null;
            rows.Clear();
            foreach (var racer in racers) rows.Add(new RankBoard.Row { id = racer.member.playerId, name = news.Name(racer), rank = racer.rank, color = RaceNews.Color(race, racer), own = racer.own, phone = racer.member.phone, finished = racer.finished, departed = racer.departed });
            hud.Board.Show(rows, racers.Count, play?.Places ?? true);
            hud.Others.Begin();
            foreach (var racer in racers)
            {
                if (racer.own || racer.departed || racer.unseen) continue;
                var forward = racer.rotation * Vector3.forward;
                hud.Others.Add(new Vector2(-racer.position.x, -racer.position.z), new Vector2(-forward.x, -forward.z), RaceNews.Color(race, racer));
            }
            if (play?.FlagAt is { } lies) hud.Others.Add(new Vector2(-lies.x, -lies.z), new Vector2(-own.forward.x, -own.forward.z), 0x00ff00);
            hud.Others.End();
            hud.Flags.Begin();
            if (play?.FlagAt is { } flag) hud.Flags.Add(new Vector2(-flag.x, -flag.z), new Vector2(-own.forward.x, -own.forward.z), 0xffffff);
            else if (race.Of(play?.FlagOn) is { departed: false } bearer)
            {
                var forward = bearer.own ? own.forward : bearer.rotation * Vector3.forward;
                var at = bearer.own ? own.position : bearer.position;
                hud.Flags.Add(new Vector2(-at.x, -at.z), new Vector2(-forward.x, -forward.z), 0xffffff);
            }
            hud.Flags.End();
            hud.Course = play?.Course ?? true;
            if (results != null) return;
            // A game with results of its own: nothing of the race stays over them.
            if (race is MultiRace { ResultsShown: true }) { over.Clear(); chat.Clear(); return; }

            over.Begin();
            if (news.Banner != null)
            {
                float high = Mathf.Round(BarHeight * Mathf.Clamp01((Time.time - news.EndedAt) / 0.375f));
                over.Fill(0, 0, 1600, high, 0);
                over.Fill(0, 900 - high, 1600, high, 0);
            }
            if (news.LastSeconds is >= 0 and var passed && (play?.Course ?? true))
            {
                int second = (int)(passed / 1000);
                over.Draw(RaceArt.Picture("finish-count"), 739, 327, 120, 84, new Rect(second % 4 * 120, second / 4 * 84, 120, 84), grow: Mathf.Clamp01(passed % 1000 / 100));
            }
            else if (news.Banner != null) Announce(news.Banner, (Time.time - news.BannerAt) * 1000);
            over.End();
            Talk();
        }

        void Announce(string banner, float ms)
        {
            var (x, y, width, height, from, stay, fade) = banner switch
            {
                "winner" => (694, 314, 210, 110, new Rect(210, 322, 210, 110), 700, 1000),
                "finish" => (694, 314, 210, 110, new Rect(0, 322, 210, 110), 700, 300),
                "retire" => (653, 314, 292, 110, new Rect(0, 106, 292, 110), 2700, 350),
                _ => (612, 316, 374, 106, new Rect(0, 0, 374, 106), 2700, 350),
            };
            var (grow, alpha) = RaceNews.Pop(ms, 100, stay, fade);
            over.Draw(RaceArt.Picture("banner"), x, y, width, height, from, alpha, grow: grow);
        }

        void Talk()
        {
            chat.Begin();
            if (talk.Open) chat.Draw("chat", 0, 0, 520, 156);
            string waiting = news.Waiting;
            if (waiting != null) chat.Write(waiting, 12, 10, 496, 16, 16, 0x00e9ff, 0, thick: 0.55f);
            var lines = news.Lines;
            int most = waiting != null ? 4 : 5, first = Mathf.Max(0, lines.Count - most);
            for (int i = first; i < lines.Count; i++)
            {
                float x = lines[i].phone ? 12 + PhoneMark.Step(16) : 12, y = 156 - 56 - (lines.Count - 1 - i) * 19;
                PhoneMark.Before(chat, lines[i].phone, lines[i].text, x, y, 508 - x, 16, 16);
                chat.Write(lines[i].text, x, y, 508 - x, 16, 16, lines[i].color, 0, thick: 0.55f);
            }
            chat.End();
        }

        public void ShowResults(IRaceView race, Action back)
        {
            talk.Close();
            over.Clear();
            chat.Clear();
            results = DesktopResults.Create(root, race, back);
            hud.Arrived = true;
        }

        public void End()
        {
            news.End();
            hud.Arrived = false;
            hud.Others.Begin(); hud.Others.End();
            hud.Flags.Begin(); hud.Flags.End();
            hud.Course = true;
            // The item display's too.
            foreach (var layer in new[] { hud.Under, hud.Over }) foreach (Transform child in layer) UnityEngine.Object.Destroy(child.gameObject);
            results = null;
        }
    }
}
