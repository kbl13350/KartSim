using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>挑战赛 on the computer: its room with the two teams, and the choice of the other team and of how hard it is (season/battle-window.ts of the web client).</summary>
    sealed partial class DesktopPages
    {
        private protected override void ShowBattle()
        {
            var (of, room) = (battle, SchoolArt["battle"]);
            var riders = of.Room(DriverName);
            RectTransform window = null;
            void Leave() => Lower(window, true);
            window = Raise("Battle", Leave);
            window.gameObject.AddComponent<WebKeys>().Set(code => { if (code == 63) StartBattle(); });
            Rect Slot(int i) { var at = WebWindows.Find(room, "rider" + i).at; return new Rect(at[0], at[1], at[2], at[3]); }
            static string Side(int i) => i < 4 ? "blue" : "red";
            Easel names = null;
            var board = Easel.On(window, "Room", b => b.Tree(room, new Easel.Hooks
            {
                visible = (name, _) => name switch { "readyButtonCont_itemPreset" or "start" or "트랙카드Cont" => true, "ready" or "itemPreset" or "readyButtonCont" => false, _ => null },
                label = name => name switch { "roomName" => Battle.Title, "gameInfo" => Battle.ModeNames[of.Difficulty], _ => null },
                picture = name => name switch { "vsImage" => of.Team.name + "Vs@zz", "campaignCard" => SchoolArt.Art($"itemPreset_{of.Team.name}@zz") ? $"itemPreset_{of.Team.name}@zz" : of.Team.name + "@zz", _ => null },
                button = name => name switch
                {
                    "goBackButton" => (Leave, false, false, "退出"),
                    "배틀팀" or "vsImage" => (ChooseTeam, false, false, name == "vsImage" ? "战队" : "选择战队"),
                    "카트" => (() => { Leave(); OpenInventory(); }, false, false, "车库"),
                    "start" => (StartBattle, !of.Open(of.Team), false, "开始挑战"),
                    _ => null,
                },
                draw = (name, node, at) =>
                {
                    if (name.StartsWith("rider") && name.Length == 6) b.Art($"ridercard_{Side(name[5] - '0')}_2", at.x, at.y, at.width, at.height);
                    else if (name == "gameType" && string.IsNullOrEmpty(node.text)) b.Words(node, "组队道具赛", at);
                    else if (name == "chat")
                    {
                        string[] lines = { $"{of.Team.title}  {Battle.ModeNames[of.Difficulty]}", $"战斗等级 {of.Level}    战斗积分 {of.Points}", $"赛道  {of.Course.title}  {of.Course.laps}圈", room.strings.GetValueOrDefault("emphasizeStart", "") };
                        b.Rich(string.Join("|", lines), at.x + 9, at.y + 225, at.width - 12, 114, 14, 0xffffff, -1, false);
                    }
                    else if (name == "트랙카드")
                    {
                        if (Battle.Track(of.Course) is { } track) b.Card(track.card, at.x, at.y + 24, 338, 197);
                        b.Press("选择赛道", at.x, at.y + 24, 338, 197, OpenBattleTracks);
                        if (b.Near("选择赛道")) names.Again();
                    }
                    else return false;
                    return true;
                },
            }));
            board.from = SchoolArt;
            var seats = RoomKarts.On(window, server.Address);
            var karts = WebUi.Box("Karts", window, 0, 0, 1600, 900);
            void Seat()
            {
                WebParts.Clear(karts);
                for (int i = 0; i < riders.members.Length; i++) { var at = Slot(i); seats.Show(karts, UiKit.TopLeft, new Vector2(at.x - 5, -at.y), new Vector2(250, 308), i.ToString()); }
            }
            seats.Ready = Seat;
            seats.Set(riders);
            names = Easel.On(window, "Names", b =>
            {
                for (int i = 0; i < riders.members.Length; i++)
                {
                    var at = Slot(i);
                    b.Art($"ridercard_{Side(i)}_Cover", at.x, at.y, at.width, at.height);
                    foreach (string part in i == 0 ? new[] { "riderNameLabel", "bossTag_me", "myRiderTag" } : new[] { "riderNameLabel", "ready" })
                        b.Tree(WebWindows.Find(SchoolArt["rider"], part), new Easel.Hooks { visible = (_, _) => true, label = _ => riders.members[i].name, plain = true }, at.x, at.y);
                }
            });
            names.from = SchoolArt;
            // The mouse means what lies under the names.
            foreach (var graphic in names.GetComponentsInChildren<UnityEngine.UI.Graphic>()) graphic.raycastTarget = false;
            board.Now();
            names.Now();
            if (!of.Entered) ChooseTeam();
        }

        void ChooseTeam()
        {
            var of = battle;
            var teams = of.Teams;
            var tree = SchoolArt["teams"];
            int index = Mathf.Max(0, Array.IndexOf(teams, of.Team)), hard = of.Difficulty;
            RectTransform window = null;
            Easel board = null;
            // Without a team there is no room to go back to.
            void Leave() { Lower(window); if (!of.Entered) Lower(stack.LastOrDefault(), true); }
            void Accept()
            {
                of.Choose(teams[index], hard);
                foreach (var open in stack.ToArray()) Lower(open);
                ShowBattle();
            }
            window = Raise("Teams", Leave, Accept);
            window.gameObject.AddComponent<WebKeys>().Set(code =>
            {
                const int Up = 200, Down = 208, Left = 203, Right = 205;
                int way = code switch { Up => -4, Down => 4, Left => -1, Right => 1, _ => 0 };
                if (way == 0) return;
                index = Mathf.Clamp(index + way, 0, teams.Length - 1);
                board.Again();
            });
            board = Easel.On(window, "Teams", b => b.Tree(tree, new Easel.Hooks
            {
                visible = (name, _) => name == "selected" ? false : null,
                label = name => name.StartsWith("level") ? "" : null,
                button = name => name switch
                {
                    "level0" or "level1" or "level2" => (() => { hard = name[5] - '0'; board.Again(); }, false, hard == name[5] - '0', Battle.ModeNames[name[5] - '0']),
                    "ok" => (Accept, false, false, "选择"),
                    "cancel" => (Leave, false, false, "取消"),
                    _ => null,
                },
                draw = (name, node, at) =>
                {
                    if (name == "campain") { b.Words(node, node.text, new Rect(at.x, at.y, 360, at.height)); return true; }
                    if (name != "thumbList") return false;
                    for (int i = 0; i < teams.Length; i++)
                    {
                        var (team, which) = (teams[i], i);
                        float x = at.x + i % 4 * 234, y = at.y + i / 4 * 66;
                        int state = i == index ? 2 : b.StateOf(team.title);
                        b.Art($"btn_teamselect_{1 + state}", x, y, 226, 58);
                        b.Art($"{team.name}Thumb{(SchoolArt.Art($"{team.name}Thumb{1 + state}@zz") ? 1 + state : 1)}@zz", x + 4, y + 4, 64, 50);
                        b.Mid(team.title, x + 145, y + 29, 16, 0xffffff);
                        if (i == index) b.Art("btn_teamselect_selected", x - 5, y - 5, 236, 68);
                        b.Press(team.title, x, y, 226, 58, () => { index = which; b.Again(); });
                    }
                    return true;
                },
                after = (name, at) =>
                {
                    if (!name.StartsWith("level")) return;
                    int which = name[5] - '0';
                    if (which == hard) b.Art("selected", at.x - 4, at.y - 4, 312, 150);
                    var node = WebWindows.Find(tree, name);
                    b.Words(node, tree.strings.GetValueOrDefault(Battle.Modes[which] + "_desc", ""), new Rect(at.x + node.shift[0], at.y + node.shift[1], at.width - 10, 20));
                },
            }));
            board.from = SchoolArt;
            board.Now();
        }

        /// <summary>The track picker with the courses of 挑战赛 only.</summary>
        void OpenBattleTracks()
        {
            var of = battle;
            foreach (var open in stack.ToArray()) Lower(open);
            (forRoom, forRanking, forReplays, pickItem, pickSpeed) = (false, false, false, true, true);
            Pick(Battle.Track(of.Course), null, (of.Book.courses.Select(course => course.id).ToArray(), track => { if (track != null) of.Choose(of.Book.courses.First(course => course.id == track.id)); ShowBattle(); }));
        }

        private protected override void LeaveForBattle(SoloTask task) => LeaveForTask("home", task);
    }
}
