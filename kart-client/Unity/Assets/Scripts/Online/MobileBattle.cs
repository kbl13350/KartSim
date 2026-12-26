using System;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>挑战赛 on a phone: both teams with their karts, the other team, how hard it is and the track on one page (DesktopBattle has them in the web client's windows).</summary>
    public partial class OnlinePages
    {
        private protected Battle battle;

        /// <summary>From the list of rooms and from 任务 and 活动.</summary>
        private protected void OpenBattle()
        {
            if (!server.LoggedIn) { Tell("登录后可参加活动"); return; }
            var next = new Battle(server, () => Outfit);
            var from = page;
            Run(async () =>
            {
                try
                {
                    await next.Load();
                    await SchoolPack.Open(Battle.Pack, server.Address);
                }
                catch (Exception error) when (error is ServerException { EndsLogin: false } or IOException or InvalidDataException) { Tell(BattleTrouble(error)); return; }
                if (page != from) return;
                battle = next;
                ShowBattle();
            });
        }

        static string BattleTrouble(Exception error) => error is ServerException refused ? Battle.Told(refused) : error.Message;

        private protected void StartBattle()
        {
            var of = battle;
            if (!of.Open(of.Team)) { Tell("战队暂未开放"); return; }
            Run(async () =>
            {
                SoloTask task;
                try { task = await of.Race(said => { if (said != null) Tell(said); }); }
                catch (Exception error) when (error is ServerException { EndsLogin: false } or IOException or InvalidDataException) { Tell(BattleTrouble(error)); return; }
                LeaveForBattle(task);
            });
        }

        private protected virtual void LeaveForBattle(SoloTask task) => menus.RaceTask(task);

        private protected virtual void ShowBattle()
        {
            var (of, pictures) = (battle, SchoolPack.Of(Battle.Pack));
            Begin(Battle.Title, home);
            var riders = of.Room(DriverName);
            Canvas.ForceUpdateCanvases();
            float high = page.rect.height - 96 - 20, right = 470, wide = page.rect.width - right - 54;
            var ring = At("Teams", page, TopLeft, new Vector2(18, -96), new Vector2(wide, high));
            RoomKarts seats = null;
            void Seat()
            {
                foreach (Transform old in ring) UnityEngine.Object.Destroy(old.gameObject);
                float row = (high - 14) / 2, step = wide / 4;
                for (int i = 0; i < riders.members.Length; i++)
                {
                    bool mine = i < 4;
                    var seat = At("Rider", ring, TopLeft, new Vector2(i % 4 * step, -(i / 4) * (row + 14)), new Vector2(step - 10, row));
                    var color = mine ? new Color(0.16f, 0.5f, 0.98f) : new Color(0.92f, 0.24f, 0.24f);
                    Framed(seat, i == 0 ? Yellow : color, Color.Lerp(color, Color.white, 0.3f), Color.Lerp(color, NavyDeep, 0.6f), 8, i == 0 ? 4 : 2);
                    float picture = Mathf.Min(seat.sizeDelta.x * 1.35f, row * 1.1f);
                    seats.Show(seat, Bottom, new Vector2(0, 10 - picture * 0.3f), new Vector2(picture, picture * RoomKarts.Height / RoomKarts.Width), i.ToString());
                    Label(riders.members[i].name, seat, new Vector2(0.5f, 1), new Vector2(0, -4), new Vector2(step - 26, 34), 24, TextAnchor.MiddleCenter, Color.white).Fitted().Outlined(Ground, 1.5f);
                }
            }
            seats = RoomKarts.On(page, server.Address, 1.6f);
            seats.Ready = Seat;
            seats.Set(riders);
            Seat();

            var side = At("Choice", page, TopRight, new Vector2(-18, -96), new Vector2(right, high));
            Round(side, Dark, DarkBelow, 10);
            float cut = right - 32, versus = Mathf.Min(150, high * 0.23f);
            var team = At("Team", side, TopLeft, new Vector2(16, -14), new Vector2(cut, versus));
            Framed(team, Pale, new Color(0.35f, 0.58f, 0.98f), new Color(0.18f, 0.26f, 0.6f), 8);
            SchoolImage(team, pictures.Picture("vs-" + of.Team.name), new Vector2(0, 0.5f), new Vector2(8, 0), new Vector2((versus - 16) * 352 / 206, versus - 16));
            float beside = (versus - 16) * 352 / 206 + 18;
            Label(of.Team.title, team, TopLeft, new Vector2(beside, -12), new Vector2(cut - beside - 10, versus / 2 - 8), 30, TextAnchor.MiddleLeft, Color.white, true).Fitted();
            Label("更换战队 ›", team, BottomLeft, new Vector2(beside, 12), new Vector2(cut - beside - 10, versus / 2 - 8), 24, TextAnchor.MiddleLeft, Gold).Fitted();
            Clickable(team.GetComponent<Slant>(), PickTeam);

            float down = 14 + versus + 12;
            for (int i = 0; i < 3; i++)
            {
                int which = i;
                Push(side, Battle.ModeNames[i], TopLeft, new Vector2(16 + i * (cut + 10) / 3, -down), new Vector2((cut - 20) / 3, 62), of.Difficulty == i ? Look.Main : Look.Second, 28, () => { of.Choose(of.Team, which); ShowBattle(); });
            }
            down += 74;
            float left = high - down - 128 - 84;
            var place = At("Track", side, TopLeft, new Vector2(16, -down), new Vector2(cut, left));
            Framed(place, Pale, new Color(0.35f, 0.58f, 0.98f), new Color(0.18f, 0.26f, 0.6f), 8);
            if (Battle.Track(of.Course) is { } track) ItemPicture.ShowCard(place, new Vector2(0.5f, 1), new Vector2(0, -6), new Vector2(cut - 14, left - 50), track.card);
            Label($"{of.Course.title}　{of.Course.laps}圈 ›", place, Bottom, new Vector2(0, 3), new Vector2(cut - 20, 42), 26, TextAnchor.MiddleCenter, Color.white).Fitted();
            Clickable(place.GetComponent<Slant>(), PickCourse);
            Label($"战斗等级 {of.Level}　战斗积分 {of.Points}", side, BottomLeft, new Vector2(16, 126), new Vector2(cut, 60), 26, TextAnchor.MiddleCenter, Soft).Fitted();
            Push(side, "我的物品", BottomLeft, new Vector2(16, 18), new Vector2(136, 104), Look.Second, 28, OpenInventory);
            Push(side, "开始挑战", BottomLeft, new Vector2(162, 18), new Vector2(cut - 146, 104), of.Open(of.Team) ? Look.Main : Look.Off, 44, StartBattle, true);
        }

        void PickTeam()
        {
            var (of, pictures, teams) = (battle, SchoolPack.Of(Battle.Pack), battle.Teams);
            const int Columns = 4;
            int rows = (teams.Length + Columns - 1) / Columns;
            float step = Mathf.Min(104, (page.rect.height - 190) / Mathf.Max(1, rows));
            var card = Window("选择战队", Over(shade, shade), new Vector2(1240, 110 + rows * step));
            for (int i = 0; i < teams.Length; i++)
            {
                var team = teams[i];
                bool chosen = team == of.Team;
                var button = At("Team " + team.title, card, TopLeft, new Vector2(24 + i % Columns * 300, -88 - i / Columns * step), new Vector2(290, step - 10));
                Framed(button, chosen ? Yellow : Pale, chosen ? new Color(1, 0.72f, 0.2f) : new Color(0.35f, 0.58f, 0.98f), chosen ? new Color(0.95f, 0.45f, 0.08f) : new Color(0.18f, 0.32f, 0.72f), 8, chosen ? 4 : 2);
                float size = Mathf.Min(64, step - 22);
                SchoolImage(button, pictures.Picture("thumb-" + team.name), new Vector2(0, 0.5f), new Vector2(10, 0), new Vector2(size * 64 / 50, size));
                Label(team.title, button, new Vector2(0, 0.5f), new Vector2(size * 64 / 50 + 20, 0), new Vector2(262 - size * 64 / 50, step - 16), 28, TextAnchor.MiddleLeft, Color.white).Fitted();
                Clickable(button.GetComponent<Slant>(), () => { of.Choose(team, of.Difficulty); Close(); ShowBattle(); });
            }
        }

        void PickCourse()
        {
            var of = battle;
            var card = Window("选择赛道", Over(shade, shade), new Vector2(1300, 620));
            for (int i = 0; i < of.Book.courses.Length; i++)
            {
                var course = of.Book.courses[i];
                bool chosen = course == of.Course;
                var button = At("Track " + course.id, card, TopLeft, new Vector2(24 + i % 4 * 315, -94 - i / 4 * 256), new Vector2(303, 244));
                Framed(button, chosen ? Yellow : Pale, new Color(0.35f, 0.58f, 0.98f), new Color(0.18f, 0.26f, 0.6f), 8, chosen ? 5 : 2);
                if (Battle.Track(course) is { } track) ItemPicture.ShowCard(button, new Vector2(0.5f, 1), new Vector2(0, -7), new Vector2(289, 186), track.card);
                Label(course.title, button, Bottom, new Vector2(0, 3), new Vector2(285, 44), 25, TextAnchor.MiddleCenter, Color.white).Fitted();
                Clickable(button.GetComponent<Slant>(), () => { of.Choose(course); Close(); ShowBattle(); });
            }
        }

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        internal async Awaitable DevBattle(int team, int difficulty, string course)
        {
            OpenBattle();
            while (battle == null) await Awaitable.NextFrameAsync();
            battle.Choose(Array.Find(battle.Teams, one => one.id == team), difficulty);
            battle.Choose(Array.Find(battle.Book.courses, one => one.id == course));
            ShowBattle();
            await Awaitable.WaitForSecondsAsync(3);
            StartBattle();
        }
#endif
    }
}
