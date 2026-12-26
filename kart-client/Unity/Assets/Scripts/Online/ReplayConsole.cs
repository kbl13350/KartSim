using System;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;

namespace KartClient
{
    /// <summary>The original's replay stage over a recording (ui/replay-console.ts of the web client), with the small map.</summary>
    sealed class ReplayConsole : IReplayView
    {
        const int Lights = 17, Red = 4, FullKmh = 250;
        const string Riders = "라이더", Camera = "카메라";
        static readonly Rect bar = new(120, 741, 1360, 4);

        readonly Replay run;
        readonly RectTransform root;
        readonly Easel board, facts;
        readonly RectTransform maps;
        readonly GroundMap road;
        readonly MapMarks mark;
        bool help, locked, begun;

        public ReplayConsole(Transform parent, Replay run)
        {
            this.run = run;
            root = WebUi.Box("Replay", parent, 0, 0, 1600, 900);
            maps = WebUi.Box("Maps", root, 0, 0, 1600, 900);
            if (WebUi.Data.maps.TryGetValue(run.track.id, out var map))
            {
                var ground = WebUi.Box("Map", maps, 1333, 325, 250, 250);
                road = GroundMap.On(ground);
                var near = WebUi.Box("Near", maps, 1333, 443, 250, 132);
                near.gameObject.AddComponent<UnityEngine.UI.RectMask2D>();
                mark = MapMarks.Create(ground, WebUi.Box("Whole", near, 0, -118, 250, 250), road, "mark-own");
                road.Set(map, WebUi.Picture($"map/{run.track.id}"));
            }
            facts = Easel.On(root, "Facts", DrawFacts);
            board = Easel.On(root, "Console", DrawConsole);
            facts.beat = 1 / 30f;
        }

        public void Remove() => UnityEngine.Object.Destroy(root.gameObject);

        public void Show(float seconds)
        {
            var keys = Keyboard.current;
            if (keys != null)
            {
                run.Adjust((keys.rightArrowKey.isPressed ? 1 : 0) - (keys.leftArrowKey.isPressed ? 1 : 0), (keys.downArrowKey.isPressed ? 1 : 0) - (keys.upArrowKey.isPressed ? 1 : 0), seconds);
                foreach (var (letter, _) in Replay.Cameras) if (keys[Key.A + (letter - 'A')].wasPressedThisFrame) Change(() => run.Look(letter));
                if (keys.spaceKey.wasPressedThisFrame) Change(() => locked = !locked);
                if (keys.iKey.wasPressedThisFrame) Change(() => run.Facts = !run.Facts);
                if (keys.f1Key.wasPressedThisFrame) Change(() => help = !help);
                if (keys.escapeKey.wasPressedThisFrame) { if (help) Change(() => help = false); else { run.Leave(); return; } }
            }
            else run.Adjust(0, 0, seconds);
            if (stood != run.Stands) board.Again();
            stood = run.Stands;
            maps.gameObject.SetActive(run.Facts);
            if (mark == null || !run.Facts) return;
            var now = run.Ghost.Now;
            Vector2 place = new(-now.position.x, -now.position.z), aim = new(-now.forward.x, -now.forward.z);
            road.Move(place, aim, seconds, !begun);
            begun = true;
            mark.Begin();
            mark.Add(place, aim, run.Ghost.Color);
            mark.End();
        }

        bool stood;
        void Change(Action act) { act(); board.Again(); }

        void DrawConsole(Easel b)
        {
            string mode = run.Stands ? "pause" : run.Rate == 0.5f ? "play05" : run.Rate == 0.25f ? "play025" : "play1";
            (Action, bool, bool, string)? Does(string name, Action act, bool chosen = false) => (() => Change(act), chosen, false, name);  // the fourth picture of these is that of the choice
            b.Tree(TimeArt.Tree("replay"), new Easel.Hooks
            {
                plain = true,
                visible = (name, node) => name switch
                {
                    "ScreenUI" or "timeBar" or "progressBar" => false, "helpMessage" => help,
                    // The view of a camera is drawn with its button.
                    "카메라시야" => false,
                    _ => null,
                },
                button = name => name switch
                {
                    "play1" => Does("播放", () => run.Play(1), mode == name), "pause" => Does("暂停", run.Stand, mode == name),
                    "play05" => Does("0.5 倍速", () => run.Play(0.5f), mode == name), "play025" => Does("0.25 倍速", () => run.Play(0.25f), mode == name),
                    "나가기" => Does("退出", () => run.Leave()), "help" => Does("帮助", () => help = !help), "helpClose" => Does("关闭帮助", () => help = false),
                    "displayOnOff" => Does("比赛资料", () => run.Facts = !run.Facts), "선수고정" => Does(locked ? "取消锁定车手" : "锁定车手", () => locked = !locked),
                    Riders + "1" => Does("第 1 名 " + run.rider, () => { }, true),
                    _ when name.Length == Camera.Length + 1 && name.StartsWith(Camera) => Does(Array.Find(Replay.Cameras, one => one.key == name[^1]).name, () => run.Look(name[^1]), run.Camera == name[^1]),
                    _ => null,
                },
                picture = name => name switch
                {
                    "displayOnOff" when !run.Facts => $"ta/displayOn_{b.StateOf("比赛资料") + 1}@zz",
                    "선수고정" => TimeArt.Named($"선수고정_{(locked ? "활성" : "비활성")}_{(b.StateOf(locked ? "取消锁定车手" : "锁定车手") > 0 ? 2 : 1)}@zz"),
                    _ => null,
                },
                after = (name, place) =>
                {
                    // The cone of the chosen camera turns about the middle of its left edge.
                    if (!name.StartsWith(Camera) || name.Length != Camera.Length + 1 || name[^1] != run.Camera) return;
                    var cone = TimeArt.Find("replay", name).parts[0];
                    float x = cone.at[0], y = cone.at[1] + 20, wide = cone.at[2], high = cone.at[3], turn = (cone.turn ?? 0) * Mathf.Deg2Rad;
                    var middle = new Vector2(wide / 2, high / 2 - 20);
                    middle = new Vector2(middle.x * Mathf.Cos(turn) - middle.y * Mathf.Sin(turn), middle.x * Mathf.Sin(turn) + middle.y * Mathf.Cos(turn));
                    b.Draw(Garage.Art(cone.picture), x + middle.x - wide / 2, y + middle.y - high / 2, wide, high, null, 1, 0xffffff, cone.turn ?? 0);
                },
            });
            var zone = b.Press("回放进度", bar.x, bar.y - 10, bar.width, 24, null);
            zone.drag = mouse => { run.Set((mouse.x - bar.x) / bar.width * run.lastMs); Change(() => { }); };
        }

        void DrawFacts(Easel b)
        {
            // The bar: what has been played, and its handle.
            float part = Mathf.Clamp01((float)(run.Ms / run.lastMs)), thumb = bar.x + part * (bar.width - 14);
            b.Art("ta/progressBar_bg", bar.x, bar.y, bar.width, bar.height);
            float filled = thumb + 7 - bar.x;
            if (filled > 0) b.Art("ta/progressBar", bar.x, bar.y, filled, bar.height, new Rect(0, 0, Mathf.Min(Garage.Art("ta/progressBar").width, filled), Garage.Art("ta/progressBar").height));
            b.Art("ta/progressBar_handle_normal", thumb, bar.y + bar.height / 2 - 7, 14, 14, new Rect(1, 1, 14, 14));
            if (!run.Facts) return;

            int race = Mathf.Max(0, (int)run.Ms - Ksv.GoMs), driven = run.recordMs > 0 ? Mathf.Min(race, run.recordMs) : race;
            void Figures(WebNode node, Rect at, string text)
            {
                // A blank stands for a figure that is not there.
                for (int i = 0; i < text.Length; i++)
                    if (text[i] != ' ') b.Art(node.picture, at.x + i * (node.font[0] + (node.space ?? 0)), at.y, node.font[0], node.font[1], new Rect(node.letters.IndexOf(text[i]) * node.font[0], 0, node.font[0], node.font[1]));
            }
            bool Clock(string name, WebNode node, int ms)
            {
                if (name is not ("min" or "sec" or "mil")) return false;
                // The figures stand 18 wide, one each 14.
                string text = (name == "min" ? ms / 60000 : name == "sec" ? ms / 1000 % 60 : ms / 10 % 100).ToString("00");
                for (int i = 0; i < 2; i++) b.Art(node.picture, node.at[0] + i * (node.font[0] + (node.space ?? 0)), node.at[1], node.font[0], node.font[1], new Rect((text[i] - '0') * node.font[0], 0, node.font[0], node.font[1]));
                return true;
            }
            foreach (var part1 in TimeArt.Tree("replayFacts").parts)
                b.Tree(part1, new Easel.Hooks
                {
                    draw = (name, node, _) => Clock(name, node, part1.name == "recordTimeinfo" ? run.recordMs : driven),
                    label = name => name switch { "currentRider" => run.rider, "currentCam" => Array.Find(Replay.Cameras, one => one.key == run.Camera).name, _ => null },
                });
            int lit = Mathf.RoundToInt(Mathf.Min(1, run.SpeedKmh / FullKmh) * Lights);
            b.Tree(TimeArt.Tree("replaySpeed"), new Easel.Hooks
            {
                draw = (name, node, at) =>
                {
                    if (name == "kmh") Figures(node, at, Mathf.RoundToInt(Mathf.Max(0, run.SpeedKmh)).ToString().PadLeft(3));
                    else if (name == "speedGauge") for (int i = 0; i < Lights; i++) b.Art(node.picture, node.at[0] + i * (node.font[0] + (node.space ?? 0)), node.at[1], node.font[0], node.font[1], new Rect((i >= lit ? 0 : i >= Lights - Red ? 2 : 1) * node.font[0], 0, node.font[0], node.font[1]));
                    return name is "kmh" or "speedGauge";
                },
            });
            int ink = run.Ghost.Color < 0 ? 0xffffff : run.Ghost.Color;
            b.Tree(TimeArt.Tree("replayRow"), new Easel.Hooks
            {
                visible = (name, _) => name switch { "ping" or "logout" or "exceedCon" => false, "observerSelect" or "observerSelect_line" => true, _ => null },
                draw = (name, node, at) =>
                {
                    if (name == "observerSelect") b.Art(TimeArt.Named("내순위표시_2"), at.x, at.y, at.width, at.height, null, 1, ink);
                    else if (name == "spot") { b.Art("ta/rank_slot_observer2", at.x, at.y, at.width, at.height, null, 1, ink); return false; }
                    else if (name == "rankStr") Figures(node, at, "1");
                    return name is "observerSelect" or "rankStr";
                },
                picture = name => name == "spot" ? "" : null,
                label = name => name == "rid" ? run.rider : null,
            }, 4, 156);
        }
    }
}
