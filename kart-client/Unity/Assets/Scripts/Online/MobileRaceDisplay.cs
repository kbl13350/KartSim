using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>What a race with others adds to the phone's display (RaceHud), in the look of the mobile game: places, dots on the map, the team's gauge, how it ends, what is said.</summary>
    sealed class MobileRaceDisplay : IRaceDisplay
    {
        const float First = 92, RowHeight = 31, RowWidth = 262;
        readonly RaceNews news = new();
        readonly List<Racer> racers = new();
        readonly List<string> order = new();
        RaceHud hud;
        RectTransform root, teamBar, teamFill, sayButton;
        Sheet sheet;
        MapDots dots;
        RaceTalk talk;
        MobileResults results;
        float laidOut;

        public static MobileRaceDisplay Current { get; private set; }

        public void Begin(IRaceView race)
        {
            Current = this;
            hud = RaceHud.Current;
            hud.SetKind(true, race.Items);
            news.Begin(race);
            racers.Clear();
            foreach (var member in race.Race.roster) if (race.Of(member.playerId) is { } racer) racers.Add(racer);
            laidOut = -1;
            root = Stretch("Race", hud.Layer);
            sheet = new Sheet(Stretch("News", root));
            dots = Stretch("Dots", hud.MapBox).gameObject.AddComponent<MapDots>();
            dots.Route(hud.Route);
            if (race.Team && !race.Items)
            {
                var (top, bottom) = RoomCards.Ink(race.Race, race.Own.Team) is { } pair ? (Color.Lerp(pair, Color.white, 0.35f), pair) : race.Own.Team == 1 ? (new Color(1, 0.5f, 0.45f), new Color(0.9f, 0.15f, 0.15f)) : (new Color(0.5f, 0.75f, 1), new Color(0.12f, 0.4f, 0.95f));
                teamBar = At("Team", hud.Dash, Bottom, new Vector2(0, 130), new Vector2(256, 18));
                Shape(teamBar, new Color(1, 1, 1, 0.9f), new Color(1, 1, 1, 0.9f));
                Shape(At("Empty", teamBar, Center, Vector2.zero, new Vector2(250, 12)), new Color(0.12f, 0.2f, 0.32f), new Color(0.2f, 0.3f, 0.42f));
                Shape(teamFill = At("Fill", teamBar, new Vector2(0, 0.5f), new Vector2(3, 0), new Vector2(0, 12)), top, bottom);
                Label("组队", teamBar, new Vector2(0, 0.5f), new Vector2(-64, 0), new Vector2(60, 26), 18, TextAnchor.MiddleRight, Soft, true).Outlined(new Color(0.05f, 0.1f, 0.2f, 0.75f), 1);
            }
            sayButton = Push(root, "聊天", TopLeft, new Vector2(300, -330), new Vector2(110, 46), Look.Second, 24, () => talk.Begin());
            var field = Field(root, TopLeft, new Vector2(300, -330), new Vector2(420, 54), "说点什么", limit: 20);
            talk = RaceTalk.Create(field, root.gameObject, () => news.MayTalk && results == null, text => news.Say(text, news.Notice));
        }

        /// <summary>The upper edge of a racer's row, -1 when it is not shown.</summary>
        public float RowOf(string playerId) => order.IndexOf(playerId) is >= 0 and var row ? First + row * RowHeight : -1;
        public const float RowEnd = RowWidth;

        public void Show(IRaceView race, in KartState own)
        {
            string banner = news.Banner;
            var play = (race as MultiRace)?.Play;
            news.Update(play?.Banners ?? true);
            if (results) return;
            if (news.Banner != banner) hud.ShowBand(null);
            sheet.Begin();
            float width = sheet.Root.rect.width;
            // Beside the rows is what the others hold.
            Places(race);
            if (play?.Places ?? true) RankBoard.Place(sheet, race.Own.rank, racers.Count, race.Items ? 372 : 300, 58);
            dots.Show(own, racers, race, play);
            hud.Course = play?.Course ?? true;
            if (teamFill)
            {
                float full = race.TeamGauge >= 1 ? 0.75f + 0.25f * Mathf.Sin(Time.time * 12) : 1;
                teamFill.sizeDelta = new Vector2(250 * Mathf.Clamp01(race.TeamGauge), 12);
                teamFill.GetComponent<Slant>().color = new Color(full, full, full);
            }
            if (news.LastSeconds is >= 0 and var passed && (play?.Course ?? true))
            {
                int second = (int)(passed / 1000);
                sheet.Draw(RaceArt.Picture("finish-count"), width / 2 - 90, 220, 180, 126, new Rect(second % 4 * 120, second / 4 * 84, 120, 84), grow: Mathf.Clamp01(passed % 1000 / 100));
            }
            else if (news.Banner != null) Announce(news.Banner, (Time.time - news.BannerAt) * 1000);
            Talk(width);
            sheet.End();
        }

        /// <summary>The racers by place; the rows change twice a second at most, as on the computer.</summary>
        void Places(IRaceView race)
        {
            if (laidOut < 0 || Time.time - laidOut >= 0.5f)
            {
                laidOut = Time.time;
                order.Clear();
                foreach (var racer in race.Racers) order.Add(racer.member.playerId);
                // Of more than eight the first seven and one's own.
                if (order.Count > 8) { if (order.IndexOf(race.Own.member.playerId) > 7) order[7] = race.Own.member.playerId; order.RemoveRange(8, order.Count - 8); }
            }
            for (int i = 0; i < order.Count; i++)
            {
                var racer = race.Of(order[i]);
                float y = First + i * RowHeight, high = RowHeight - 2;
                int team = RoomCards.Row(race, racer);
                sheet.Fill(0, y, RowWidth, high, racer.own ? 0xffc92e : team, racer.own ? 0.92f : race.Team ? 0.6f : 0.55f);
                sheet.Fill(0, y, 6, high, race.Team ? team : RaceNews.Color(race, racer));
                int ink = racer.own ? 0x4a2a00 : racer.departed || racer.silent ? 0x9aa6b5 : 0xffffff;
                sheet.Write(racer.rank.ToString(), 10, y, 30, high, 23, ink, align: 0);
                string state = racer.departed ? "离开" : racer.silent ? "断线" : racer.finished ? RaceNews.Clock(racer.finishMs) : null;
                float x = racer.member.phone ? 43 : 46, wide = (state == null ? RowWidth - 6 : 164) - x;
                string name = RaceNews.Unnamed(race, racer) ? RaceNews.Nobody : racer.member.name;
                PhoneMark.Beside(sheet, racer.member.phone, name, ref x, y, ref wide, high, 19);
                sheet.Write(name, x, y, wide, high, 19, ink);
                if (state != null) sheet.Write(state, RowWidth - 94, y, 90, high, 17, ink, align: 1);
            }
        }

        void Announce(string banner, float ms)
        {
            var (from, stay, fade) = banner switch
            {
                "winner" => (new Rect(210, 322, 210, 110), 700, 1000),
                "finish" => (new Rect(0, 322, 210, 110), 700, 300),
                "retire" => (new Rect(0, 106, 292, 110), 2700, 350),
                _ => (new Rect(0, 0, 374, 106), 2700, 350),
            };
            var (grow, alpha) = RaceNews.Pop(ms, 100, stay, fade);
            if (alpha <= 0) return;
            // On the band that the mobile game has for its COMPLETE.
            float width = sheet.Root.rect.width, height = sheet.Root.rect.height, y = height * 0.26f - 80;
            sheet.Fill(-200, y, width + 400, 160, banner is "retire" or "raceOver" ? 0x24508f : 0xe07a20, 0.85f * alpha);
            sheet.Fill(-200, y, width + 400, 5, 0xffe68c, alpha);
            sheet.Fill(-200, y + 155, width + 400, 5, 0xffe68c, alpha);
            sheet.Draw(RaceArt.Picture("banner"), width / 2 - from.width * 0.7f, y + 80 - from.height * 0.7f, from.width * 1.4f, from.height * 1.4f, from, alpha, grow: grow);
        }

        void Talk(float width)
        {
            bool may = news.MayTalk && !talk.Open;
            if (sayButton.gameObject.activeSelf != may) sayButton.gameObject.SetActive(may);
            if (news.Waiting is { } waiting) sheet.Write(waiting, width / 2 - 300, 330, 600, 40, 28, 0xffffff, 0x0d1a33, 0, thick: 2);
            var lines = news.Lines;
            for (int i = Mathf.Max(0, lines.Count - 5), y = 385; i < lines.Count; i++, y += 28)
            {
                float x = lines[i].phone ? 138 + PhoneMark.Step(20) : 138;
                sheet.Fill(130, y, Mathf.Min(470, sheet.Wide(lines[i].text, 20) + x - 122), 26, 0x0d1826, 0.45f);
                PhoneMark.Before(sheet, lines[i].phone, lines[i].text, x, y, 0, 26, 20);
                sheet.Write(lines[i].text, x, y, 592 - x, 26, 20, lines[i].color, 0x0d1826, thick: 1.5f);
            }
        }

        public void ShowResults(IRaceView race, Action back)
        {
            talk.Close();
            sheet.Clear();
            root.gameObject.SetActive(false);
            hud.ShowBand(null);
            results = MobileResults.Create(hud.Safe, race, back);
        }

        public void End()
        {
            news.End();
            hud.SetKind(false, false);
            hud.Course = true;
            hud.ShowBand(null);
            foreach (var one in new Component[] { dots, teamBar, results }) if (one) UnityEngine.Object.Destroy(one.gameObject);
            // The item display's too.
            foreach (var layer in new[] { hud.Under, hud.Layer }) foreach (Transform child in layer) UnityEngine.Object.Destroy(child.gameObject);
            hud.Touch?.EndItems();
            (results, teamFill, Current) = (null, null, null);
        }
    }

    /// <summary>The other racers on the phone's map, which RouteMap turns and moves with the own kart.</summary>
    sealed class MapDots : MaskableGraphic
    {
        readonly List<(Vector2 at, Color32 color, bool flag)> dots = new();
        float extent = 1;

        public void Route(Vector2[] route)
        {
            raycastTarget = false;
            Vector2 min = route[0], max = route[0];
            foreach (var point in route) { min = Vector2.Min(min, point); max = Vector2.Max(max, point); }
            extent = Mathf.Max(max.x - min.x, max.y - min.y, 1);
        }

        public void Show(in KartState own, List<Racer> racers, IRaceView race, GameShow play)
        {
            dots.Clear();
            foreach (var racer in racers)
                if (!racer.own && !racer.departed && !racer.unseen)
                    Put(own, racer.position, race.Team && !RoomGames.Duo(race.Race.gameplay) ? racer.Team == 1 ? new Color32(255, 70, 70, 255) : new Color32(70, 140, 255, 255) : (Color32)WebUi.Hex(RaceNews.Color(race, racer)), racer.member.playerId == play?.FlagOn);
            if (play?.FlagAt is { } lies) Put(own, lies, new Color32(0, 255, 0, 255), true);
            SetVerticesDirty();
        }

        public void Show(in KartState own, SoloGhost[] ghosts)
        {
            dots.Clear();
            foreach (var ghost in ghosts) Put(own, ghost.Now.position, WebUi.Hex(ghost.Color < 0 ? 0xffffff : ghost.Color));
            SetVerticesDirty();
        }

        void Put(in KartState own, Vector3 place, Color32 color, bool flag = false)
        {
            Vector2 heading = new Vector2(own.forward.x, own.forward.z).normalized, across = new(heading.y, -heading.x), away = new(place.x - own.position.x, place.z - own.position.z);
            var area = rectTransform.rect;
            var at = new Vector2(area.center.x, area.yMin + area.height * 0.4f) + new Vector2(Vector2.Dot(away, across), Vector2.Dot(away, heading)) * (Mathf.Min(area.width, area.height) / (extent * 0.42f));
            // Who is beyond the map has no mark, as on the desktop.
            if (at.x >= area.xMin + 9 && at.x <= area.xMax - 9 && at.y >= area.yMin + 9 && at.y <= area.yMax - 9) dots.Add((at, color, flag));
        }

        protected override void OnPopulateMesh(VertexHelper helper)
        {
            helper.Clear();
            foreach (var (at, color, flag) in dots) { Disc(helper, at, flag ? 13 : 9, flag ? new Color32(255, 210, 40, 255) : Color.white); Disc(helper, at, flag ? 9 : 6.5f, color); }
        }

        static void Disc(VertexHelper helper, Vector2 middle, float radius, Color32 color)
        {
            const int steps = 14;
            int first = helper.currentVertCount;
            helper.AddVert(middle, color, Vector2.zero);
            for (int i = 0; i < steps; i++) helper.AddVert(middle + new Vector2(Mathf.Cos(i * Mathf.PI * 2 / steps), Mathf.Sin(i * Mathf.PI * 2 / steps)) * radius, color, Vector2.zero);
            for (int i = 0; i < steps; i++) helper.AddTriangle(first, first + 1 + (i + 1) % steps, first + 1 + i);
        }
    }
}
