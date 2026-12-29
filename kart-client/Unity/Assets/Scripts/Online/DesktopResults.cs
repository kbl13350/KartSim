using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>The computer's page of results: the original's own page, which slides in, stays for seven seconds and goes.</summary>
    sealed class DesktopResults : MonoBehaviour
    {
        const float Wide = 702, SlideMs = 250, StayMs = 7000, TitleMs = 1600;
        Sheet sheet;
        ArtNode[] nodes;
        float[] moved;
        bool[] seen;
        float begun;
        RaceSnapshot race;
        string own;
        RaceResult[] results;
        ArtTitle[][] titles;
        bool items, team;
        int ownTeam;
        Action back;

        public static DesktopResults Create(Transform parent, IRaceView race, Action back)
        {
            var sheet = new Sheet("Results", parent);
            var page = sheet.Root.gameObject.AddComponent<DesktopResults>();
            (page.sheet, page.race, page.own, page.back, page.items, page.team, page.begun) = (sheet, race.Race, race.Link.PlayerId, back, race.Items, race.Team, Time.time);
            page.nodes = ResultSheets.Page(race.Race) ?? RaceArt.Data.results[race.Team ? $"{(race.Items ? "itemTeam" : "team")}{Mathf.Max(1, race.Own.Team)}" : race.Items ? "item" : "solo"];
            page.ownTeam = race.Own.Team;
            (page.moved, page.seen) = (new float[page.nodes.Length], new bool[page.nodes.Length]);
            page.results = ResultSheets.Shown(race.Race.results ?? Array.Empty<RaceResult>(), page.own);
            page.titles = page.results.Select(result => RaceArt.Data.titles.Where(title => race.Items && result.titles?.Contains(title.key) == true).ToArray()).ToArray();
            page.Update();
            return page;
        }

        void Update()
        {
            float ms = (Time.time - begun) * 1000;
            float away = ms < SlideMs ? 1 - ms / SlideMs : ms < SlideMs + StayMs ? 0 : (ms - SlideMs - StayMs) / SlideMs;
            if (away > 1) { var then = back; back = null; sheet.Clear(); then?.Invoke(); return; }
            sheet.Begin();
            for (int i = 0; i < nodes.Length; i++) Draw(i, -away * Wide, ms);
            sheet.End();
        }

        RoomMember Member(RaceResult result) => race.roster.First(one => one.playerId == result.playerId);

        void Draw(int i, float slid, float ms)
        {
            var node = nodes[i];
            bool above = node.parent < 0 || i == 0;
            float x = above ? 0 : moved[node.parent];
            seen[i] = false;
            if (!above && !seen[node.parent]) return;
            string text = node.text, name = node.name;
            bool shown = !node.hidden & ResultSheets.Box(race, name, ref x);
            if (name == "resultList") x += slid;
            else if (name == "teamRight") x -= slid;
            else if (name.StartsWith("teamWin")) shown = race.winningTeam == name[^1] - '0';
            else if (name == "riderRankCon") shown = false;
            else if (name.EndsWith("/board")) text = (race.teamScores != null && race.teamScores.TryGetValue(name[5] - '0', out long score) ? score : 0).ToString();
            else if (name.StartsWith("row"))
            {
                int row = name[3] - '0';
                if (row >= results.Length) return;
                var (visible, said, aside) = Row(name[5..], row, ms, node);
                (shown, text, x) = (visible, said ?? text, x + aside);
                if (name.EndsWith("/viewIcons") && shown) Icons(node, row, x, ms);
            }
            if (!shown) return;
            (seen[i], moved[i]) = (true, x);
            if (node.characters != null) { if (!string.IsNullOrEmpty(text)) sheet.Count(node.picture, node.characters, text, node.at[0] + x, node.at[1]); return; }
            if (node.picture != null && (GameLanguage.Index == 0 || !Caption(node, x)))
                sheet.Draw(ResultSheets.Ground(race, node.picture, ownTeam), node.at[0] + x, node.at[1], node.at[2], node.at[3]);
            if (node.kind != "Label" || string.IsNullOrEmpty(text)) return;
            string align = node.align;
            int size = int.TryParse(node.render.Replace("outline", ""), out int given) ? given : 16;
            // The original sets every letter by itself, with a line of one pixel about it. The small numbers are where a browser puts them.
            int side = align.Contains("right") ? 1 : align is "center" || align.Contains("hcenter") ? 0 : -1;
            float high = align.Contains("vcenter") || align == "center" ? node.at[3] : size + 4, low = size == 20 ? 1 : node.at[3] < size * 1.5f ? 3 : 0;
            bool phone = name.EndsWith("/id") && Member(results[name[3] - '0']).phone;
            if (phone) x += PhoneMark.Aside;
            PhoneMark.Before(sheet, phone, text, node.at[0] + x, node.at[1] + low, node.at[2], high, size);
            sheet.Write(text, node.at[0] + x + 0.5f - side * 0.5f, node.at[1] + low, node.at[2], high, size, Ink(node.color), 0, side, thick: 0.55f, shrink: false, apart: 2, literal: name.EndsWith("/id"));
        }

        // The header, team victory and score panels have lettering baked into their textures.
        bool Caption(ArtNode node, float offset)
        {
            float x = node.at[0] + offset, y = node.at[1], w = node.at[2], h = node.at[3];
            if (node.name == "" && node.parent >= 0 && nodes[node.parent].name == "resultCon")
            {
                sheet.Write("比赛结果", x, y, 340, h, 36, 0xffffff, 0, thick: 2);
                return true;
            }
            if (node.name.StartsWith("teamWin"))
            {
                int won = node.name[^1] - '0';
                string team = RoomGames.Duo(race.gameplay) ? RoomCards.Name(won) : won == 1 ? "红队" : "蓝队";
                int ink = team switch { "红队" => 0xff6235, "蓝队" => 0x52c6ff, "绿队" => 0xa8ef49, _ => 0xffed43 };
                sheet.Write(GameLanguage.Translate(team + "胜利！"), x, y, w, h, 46, ink, 0x142038, 0, thick: 3);
                return true;
            }
            if (node.name is not ("bgTemplate" or "bgred" or "bgblue" or "bgyellow" or "bggreen")) return false;
            void Score(string team, float left, float width)
            {
                // A strip at the edge of each panel keeps its two original team colours.
                sheet.Draw(node.picture, x + left, y, width, h, new Rect(left + 2, 0, 1, h));
                sheet.Write(team, x + left, y, width, 28, 18, 0xffffff, 0x142038, 0);
            }
            if (node.name == "bgTemplate") { Score("蓝队", 0, w / 2); Score("红队", w / 2, w / 2); }
            else Score(node.name switch { "bgred" => "红队", "bgblue" => "蓝队", "bggreen" => "绿队", _ => "黄队" }, 0, w);
            return true;
        }

        static int Ink(string color)
        {
            if (color is null or "white") return 0xffffff;
            if (color == "yellow") return 0xffff00;
            var parts = color.Split(' ').Select(int.Parse).ToArray();
            return parts[^3] << 16 | parts[^2] << 8 | parts[^1];
        }

        (bool, string, float) Row(string part, int row, float ms, ArtNode node)
        {
            var result = results[row];
            RaceReward reward = null;
            race.rewards?.TryGetValue(result.playerId, out reward);
            switch (part)
            {
                case "line1": return (true, null, 0);
                case "timeCon1" or "bg": return (true, null, 0);
                case "bg1" or "bg2" or "bg3" or "bg4" or "team1" or "team2" or "team3" or "team4": return (Member(result).team == part[^1] - '0', null, 0);
                case "tp": return (!(items && team), result.points.ToString(), 0);
                case "reward": return (reward != null, reward == null ? "" : string.Join(" ", RaceNews.Reward(reward)), 0);
                case "reward0" or "reward1": return (reward != null, reward == null ? "" : RaceNews.Reward(reward)[part[^1] - '0'], 0);
                case "titleCont" or "viewIcons": return (titles[row].Length > 0, null, 0);
                case "titleFrame": return (titles[row].Length > 0, null, 90 - 21 * Shown(row).Length - 72);
                case "title": return (true, titles[row][(int)(ms / TitleMs) % titles[row].Length].chinese, 0);
                case "timeCon2" or "team": return (false, null, 0);
                case "colorBg" or "meLine": return (result.playerId == own, null, 0);
                case "rank": return (true, result.elapsedMs == null ? "x" : result.rank.ToString(), 0);
                case "id": return (true, Member(result).name, 0);
                case "time": return (true, ResultSheets.Time(race, result), 0);
                default: return (!node.hidden, null, 0);
            }
        }

        ArtTitle[] Shown(int row) => titles[row].Where(title => title.icon).TakeLast(4).ToArray();

        void Icons(ArtNode node, int row, float x, float ms)
        {
            var icons = Shown(row);
            string focused = titles[row][(int)(ms / TitleMs) % titles[row].Length].key;
            for (int i = 0; i < icons.Length; i++) sheet.Draw($"title/{icons[i].key}-{(icons[i].key == focused ? 2 : 1)}", node.at[0] + x + 90 - 21 * icons.Length + i * 21, node.at[1] + 5, 20, 20);
        }
    }
}
