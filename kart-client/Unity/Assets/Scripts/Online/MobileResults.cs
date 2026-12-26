using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>The phone's page of results: a row for everyone, the teams' points above, and the way back to the room, which it takes by itself as well.</summary>
    sealed class MobileResults : MonoBehaviour
    {
        const float RowHeight = 74, Wide = 1080, Stay = 10, TitleSeconds = 1.6f;
        readonly List<RectTransform> rows = new();
        readonly List<(Text words, Image[] icons, ArtTitle[] titles)> titled = new();
        Text back;
        Action done;
        float begun;

        public static MobileResults Create(RectTransform safe, IRaceView race, Action back)
        {
            var root = Stretch("Results", safe);
            var page = root.gameObject.AddComponent<MobileResults>();
            (page.done, page.begun) = (back, Time.unscaledTime);
            page.Build(root, safe, race);
            return page;
        }

        void Build(RectTransform root, RectTransform safe, IRaceView race)
        {
            var behind = Stretch("Behind", root);
            (behind.offsetMin, behind.offsetMax) = (new Vector2(-400, -200), new Vector2(400, 200));
            Shape(behind, new Color(0.05f, 0.12f, 0.27f, 0.94f), new Color(0.03f, 0.07f, 0.17f, 0.97f)).raycastTarget = true;
            Cover(behind, Pattern.Kind.Checker, 160, new Color(1, 1, 1, 0.03f), Pattern.Fade.Up, 0.5f);
            var data = race.Race;
            var results = ResultSheets.Shown(data.results ?? Array.Empty<RaceResult>(), race.Link.PlayerId);
            Label("比赛结果", root, TopLeft, new Vector2(40, -14), new Vector2(400, 80), 54, TextAnchor.MiddleLeft, Color.white, true).Outlined(new Color(0.12f, 0.3f, 0.75f), 3);
            if (RoomGames.Duo(data.gameplay)) Duos(root, safe, race);
            else if (race.Team)
            {
                float aside = Mathf.Max(0, 685 - safe.rect.width / 2);  // clear of the title
                foreach (int team in new[] { 1, 2 })
                {
                    var plate = At("Team", root, new Vector2(0.5f, 1), new Vector2(aside + (team == 1 ? -200 : 200), -12), new Vector2(390, 84));
                    Shape(plate, team == 1 ? new Color(0.95f, 0.36f, 0.36f) : new Color(0.35f, 0.62f, 1), team == 1 ? new Color(0.75f, 0.12f, 0.16f) : new Color(0.12f, 0.33f, 0.82f), team == 1 ? 24 : 0, team == 2 ? 24 : 0);
                    bool won = data.winningTeam == team;
                    long score = data.teamScores != null && data.teamScores.TryGetValue(team, out long known) ? known : 0;
                    Label(team == 1 ? "红队" : "蓝队", plate, Center, new Vector2(team == 1 ? -120 : 120, 0), new Vector2(140, 80), 34, TextAnchor.MiddleCenter, Color.white, true);
                    Label(score.ToString(), plate, Center, new Vector2(team == 1 ? 10 : -10, 0), new Vector2(140, 80), 60, TextAnchor.MiddleCenter, won ? Gold : Color.white, true).Outlined(new Color(0, 0, 0, 0.35f), 3);
                    if (won) Label("胜利", plate, Center, new Vector2(team == 1 ? 125 : -125, 0), new Vector2(120, 80), 34, TextAnchor.MiddleCenter, Gold, true).Outlined(new Color(0.35f, 0.16f, 0), 2);
                }
            }
            for (int i = 0; i < results.Length; i++) Row(root, race, results[i], 112 + i * (RowHeight + 4));
            back = Foot(root, race, Leave).GetComponentsInChildren<Text>()[^1];
        }

        /// <summary>At the lower edge what the player has won, and the way back.</summary>
        internal static RectTransform Foot(RectTransform root, IRaceView race, Action leave)
        {
            if (race.Own is { } own && race.Race.rewards != null && race.Race.rewards.TryGetValue(own.member.playerId, out var reward))
                Label("获得  " + string.Join("  ", RaceNews.Reward(reward)), root, BottomLeft, new Vector2(40, 24), new Vector2(720, 78), 32, TextAnchor.MiddleLeft, Gold, true).Outlined(new Color(0.2f, 0.1f, 0, 0.6f));
            return Push(root, "返回房间", BottomRight, new Vector2(-40, 24), new Vector2(300, 78), Look.Main, 34, leave, true);
        }

        /// <summary>Two to four teams of two with their points; a race with items goes to the first who arrives and has none.</summary>
        void Duos(RectTransform root, RectTransform safe, IRaceView race)
        {
            var data = race.Race;
            var teams = data.roster.Select(member => member.team ?? 0).Distinct().OrderBy(team => team).ToArray();
            float aside = Mathf.Max(0, 685 - safe.rect.width / 2);
            for (int i = 0; i < teams.Length; i++)
            {
                var ink = RoomCards.Ink(data, teams[i]) ?? Color.gray;
                var plate = At("Team", root, new Vector2(0.5f, 1), new Vector2(aside + (i - (teams.Length - 1) / 2f) * 212, -12), new Vector2(200, 84));
                Shape(plate, ink, Color.Lerp(ink, Color.black, 0.35f), 12, 12);
                bool won = data.winningTeam == teams[i];
                Label(RoomCards.Name(teams[i]) + (won ? " 胜" : ""), plate, new Vector2(0, 0.5f), new Vector2(12, 0), new Vector2(race.Items ? 176 : 116, 80), 30, race.Items ? TextAnchor.MiddleCenter : TextAnchor.MiddleLeft, won ? Gold : Color.white, true).Outlined(new Color(0, 0, 0, 0.35f), 2);
                if (race.Items) continue;
                long score = data.teamScores != null && data.teamScores.TryGetValue(teams[i], out long known) ? known : 0;
                Label(score.ToString(), plate, new Vector2(1, 0.5f), new Vector2(-14, 0), new Vector2(80, 80), 52, TextAnchor.MiddleRight, won ? Gold : Color.white, true).Outlined(new Color(0, 0, 0, 0.35f), 3);
            }
        }

        void Row(RectTransform root, IRaceView race, RaceResult result, float y)
        {
            var member = race.Race.roster.First(one => one.playerId == result.playerId);
            bool own = result.playerId == race.Link.PlayerId, arrived = result.elapsedMs != null;
            var row = At("Row", root, new Vector2(0.5f, 1), new Vector2(0, -y), new Vector2(Wide, RowHeight));
            rows.Add(row);
            var (upper, lower) = own ? (new Color(1, 0.87f, 0.4f, 0.97f), new Color(1, 0.74f, 0.16f, 0.97f)) : member.team == 1 ? (new Color(0.72f, 0.2f, 0.24f, 0.75f), new Color(0.55f, 0.12f, 0.16f, 0.75f))
                : member.team == 2 ? (new Color(0.18f, 0.4f, 0.8f, 0.75f), new Color(0.1f, 0.26f, 0.62f, 0.75f)) : (new Color(0.24f, 0.36f, 0.6f, 0.7f), new Color(0.15f, 0.25f, 0.46f, 0.7f));
            if (!own && member.team is { } duo && RoomCards.Ink(race.Race, duo) is { } ink4) (upper, lower) = (Color.Lerp(ink4, NavyDeep, 0.25f), Color.Lerp(ink4, NavyDeep, 0.5f));
            Shape(row, upper, lower, 18, 18);
            var ink = own ? Brown : Color.white;
            var medal = arrived && !own ? result.rank switch { 1 => Gold, 2 => new Color(0.86f, 0.92f, 1), 3 => new Color(0.95f, 0.66f, 0.4f), _ => ink } : ink;
            Vector2 left = new(0, 0.5f);
            Label(arrived ? result.rank.ToString() : "-", row, left, new Vector2(30, 0), new Vector2(80, RowHeight), 46, TextAnchor.MiddleCenter, medal, true);
            if (member.team is { } team && own)
            {
                var mark = RoomCards.Ink(race.Race, team) is { } four ? Color.Lerp(four, Color.black, 0.35f) : team == 1 ? new Color(0.85f, 0.15f, 0.18f) : new Color(0.15f, 0.4f, 0.9f);
                Shape(At("Team", row, left, new Vector2(8, 0), new Vector2(12, RowHeight)), mark, mark);
            }
            RaceReward reward = null;
            race.Race.rewards?.TryGetValue(result.playerId, out reward);
            Label(member.name, row, left, new Vector2(130, reward != null ? 14 : 0), new Vector2(330, 40), 30, TextAnchor.MiddleLeft, ink).Fitted().Marked(member);
            if (reward != null) Label(string.Join("  ", RaceNews.Reward(reward)), row, left, new Vector2(130, -20), new Vector2(400, 26), 18, TextAnchor.MiddleLeft, own ? new Color(0.45f, 0.24f, 0.05f) : Soft);
            if (race.Items) Titles(row, result, ink);
            if (race.Team && !race.Items) Label($"+{result.points}", row, new Vector2(1, 0.5f), new Vector2(-290, 0), new Vector2(110, RowHeight), 32, TextAnchor.MiddleCenter, ink, true);
            Label(ResultSheets.Time(race.Race, result), row, new Vector2(1, 0.5f), new Vector2(-50, 0), new Vector2(220, RowHeight), 34, TextAnchor.MiddleRight, ink, true);
        }

        void Titles(RectTransform row, RaceResult result, Color ink)
        {
            var titles = RaceArt.Data.titles.Where(title => result.titles?.Contains(title.key) == true).ToArray();
            if (titles.Length == 0) return;
            var shown = titles.Where(title => title.icon).TakeLast(4).ToArray();
            var icons = new Image[shown.Length];
            for (int i = 0; i < shown.Length; i++) icons[i] = Icon($"race/title/{shown[i].key}-1", row, new Vector2(1, 0.5f), new Vector2(-300 - (shown.Length - 1 - i) * 36, 14), 32);
            titled.Add((Label("", row, new Vector2(1, 0.5f), new Vector2(-300, -20), new Vector2(240, 26), 20, TextAnchor.MiddleRight, ink), icons, titles));
        }

        void Leave() { var then = done; done = null; then?.Invoke(); }

        void Update()
        {
            float age = Time.unscaledTime - begun;
            for (int i = 0; i < rows.Count; i++)
            {
                float away = 1 - Mathf.Clamp01((age - i * 0.06f) / 0.22f);
                var at = new Vector2(away * away * 1800, rows[i].anchoredPosition.y);
                if (rows[i].anchoredPosition != at) rows[i].anchoredPosition = at;
            }
            foreach (var (words, icons, titles) in titled)
            {
                var now = titles[(int)(age / TitleSeconds) % titles.Length];
                if (words.text != now.chinese) words.text = now.chinese;
            }
            if (done == null) return;
            string text = $"返回房间 ({Mathf.Max(0, Mathf.CeilToInt(Stay - age))})";
            if (back.text != text) back.text = text;
            if (age >= Stay) Leave();
        }
    }
}
