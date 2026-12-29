using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>The web client's list of rooms (client/src/ui/lobby-list-render.ts) and the windows of its multiplayer pages.</summary>
    sealed partial class DesktopPages
    {
        const float RowTop = 242, RowStep = 49, ModeWide = 140, TitleWide = 460, TrackWide = 370;
        int modePage;
        float turned;

        // ---- the list

        /// <summary>The lobby lies blurred behind the multiplayer pages.</summary>
        void Behind()
        {
            int before = page.childCount;
            var (still, room) = ShowRoom();
            WebUi.Box("Lobby", page, 0, 0, 1600, 834).gameObject.AddComponent<Softened>().Set(still, room);
            for (int at = 1; before < page.childCount && at <= 4; at++, before++) page.GetChild(before).SetSiblingIndex(at);
        }

        private protected override void FrameList()
        {
            view = "lobby";  // where one leaves the rooms for, wherever one came from
            Open(() => LeaveRooms(() => { onPage.name = null; home(); }), backdrop: false);
            Heard.Of(page, true, true, false);  // the canvas knows the mouse only by its moves
            Behind();
            void Shade(float y, float height, Color above, Color below) => UiKit.Shape(WebUi.Box("Shade", page, 0, y, 1600, height), above, below);
            Shade(0, 417, WebUi.Hex(0x102c68, 0.62f), WebUi.Hex(0x163a80, 0.42f));
            Shade(417, 417, WebUi.Hex(0x163a80, 0.42f), WebUi.Hex(0x0c2254, 0.58f));
            Sweep(page, 0, 150, 420, 684, (0, WebUi.Hex(0x0a1e4c, 0.55f)), (0.85f, WebUi.Hex(0x0a1e4c, 0.35f)), (1, WebUi.Hex(0x0a1e4c, 0)));
            modePage = mode.second ? 1 : 0;
        }

        private protected override void DrawList()
        {
            for (int i = 0; i < 3; i++) TopTab(i);
            var modes = RoomModes.All.Where(one => one.tab == mode.tab && (one.tab != "etc" || one.second == (modePage == 1))).ToArray();
            for (int i = 0; i < modes.Length; i++) ModeLine(modes[i], 168 + i * 72);
            if (mode.tab == "etc")
            {
                var pager = WebUi.Press(live, "Pager", 0, 803, 380, 30, () => { modePage ^= 1; Fresh(); });
                var words = WebUi.Say(pager, modePage == 0 ? "1/2  轮换模式 / 挑战赛 »" : "2/2  其他玩法 »", 0, 0, 380, 30, 16, 0xcce6ff, TextAnchor.MiddleCenter);
                Feel.On(pager, (over, _) => words.color = over ? Color.white : WebUi.Hex(0xcce6ff));
            }

            Shaded(WebUi.Say(live, mode.title, 424, 149, 700, 48, 28, 0xffffff));
            if (InTier) { DrawTier(); return; }
            if (mode.gameplay == "deathmatch" || mode.days != null)
            {
                ModeButton();
            }
            if (mode.gameplay == "brave") WebUi.Draw(live, "garage/tier/brave-mode", 1451, 159, 93, 29);
            if (mode.boxes)
            {
                float right = 1544;
                foreach (var (id, name) in RoomModes.Kinds.Reverse())
                {
                    float wide = name.Length * 18;
                    Tick(right - 22 - 8 - wide, 163, boxes.Contains(id), name, 18, wide, true, true, () => { if (!boxes.Remove(id)) boxes.Add(id); Fresh(); });
                    right -= wide + 56;
                }
            }

            WebUi.Fill(live, 422, 204, 1122, 32, WebUi.Hex(0x0c2052, 0.72f));
            float x = 422;
            foreach (var (name, width) in new[] { ("模式", ModeWide), ("房间名称", TitleWide), ("赛道名称", TrackWide), ("房间人数", 152f) })
            {
                WebUi.Say(live, name, x, 203, width, 32, 16, 0xe2ecff, TextAnchor.MiddleCenter);
                if (x > 422) WebUi.Fill(live, x, 212, 1, 16, WebUi.Hex(0xaac4f0, 0.4f));
                x += width;
            }
            var rooms = ShownLines;
            for (int i = 0; i < 10; i++)
                if (i < rooms.Length) RoomRow(rooms[i], RowTop + i * RowStep);
                else WebUi.Fill(live, 422, RowTop + i * RowStep, 1122, 44, new Color(1, 1, 1, 0.07f));
            if (rooms.Length == 0) Shaded(WebUi.Say(live, ListNote, 422, RowTop - 1, 1122, 485, 20, 0xebf2ff, TextAnchor.MiddleCenter));

            float thumb = Mathf.Max(48, 485f / ListPages), at = RowTop + (485 - thumb) * (ListPages > 1 ? (float)listPage / (ListPages - 1) : 0);
            UiKit.Round(WebUi.Box("Bar", live, 1550, RowTop, 7, 485), new Color(1, 1, 1, 0.22f), new Color(1, 1, 1, 0.22f), 3.5f);
            if (listPage > 0) WebUi.Press(live, "Before", 1542, RowTop, 23, at - RowTop, () => Turn(-1));
            if (listPage + 1 < ListPages) WebUi.Press(live, "After", 1542, at + thumb, 23, RowTop + 485 - at - thumb, () => Turn(1));
            UiKit.Round(WebUi.Box("Thumb", live, 1550, at, 7, thumb), new Color(1, 1, 1, 0.9f), new Color(1, 1, 1, 0.9f), 3.5f);

            WebUi.Say(Drawn("创建房间", 422, 748, 96, 78, "create", CreateRoom), "创建房间", 0, 48, 96, 22, 15, 0x3b4a66, TextAnchor.MiddleCenter);
            x = 556;
            foreach (var (id, name) in RoomModes.Locks)
            {
                Tick(x, 776, locks == id, name, 17, name.Length * 17, false, locks == id, () => ChooseLocks(id));
                x += name.Length * 17 + 64;
            }
            var quick = Drawn("快速开始", 1250, 748, 310, 78, "quick", QuickStart);
            Shaded(WebUi.Say(quick, "快速开始", 86, -1, 150, 78, 28, 0xffffff));
            WebUi.Say(quick, "F5", 240, 24, 48, 32, 17, 0xffffff, TextAnchor.MiddleCenter);
            if (!lobby.Connected) foreach (var button in live.GetComponentsInChildren<Button>()) button.interactable = false;
        }

        static Text Shaded(Text text)
        {
            var shadow = text.gameObject.AddComponent<Shadow>();
            (shadow.effectColor, shadow.effectDistance) = (new Color(0, 0.05f, 0.16f, 0.5f), new Vector2(0, -1.5f));
            return text;
        }

        /// <summary>A button of the list with its three pictures, whose line lies two pixels outside.</summary>
        RectTransform Drawn(string name, float x, float y, float width, float height, string look, Action pressed)
        {
            var button = WebUi.Press(live, name, x, y, width, height, pressed);
            var picture = WebUi.Draw(button, $"ui/room-{look}-up", -2, -2, width + 4, height + 4);
            Feel.On(button, (over, down) => picture.texture = WebUi.Picture($"ui/room-{look}-{(down ? "down" : over ? "over" : "up")}"));
            return button;
        }

        void Tick(float x, float y, bool on, string name, int px, float wide, bool boxLast, bool bright, Action pressed)
        {
            var tick = WebUi.Press(live, name, x - 4, y - 7, wide + 38, 36, pressed);
            var box = WebUi.Draw(tick, "ui/room-box-off", boxLast ? wide + 10 : 2, 5, 26, 26);
            Feel.On(tick, (over, _) => box.texture = WebUi.Picture($"ui/room-box-{(on ? "on" : "off")}{(over ? "-over" : "")}"));
            var words = WebUi.Say(tick, name, boxLast ? 4 : 34, boxLast ? -1 : -2, wide + 6, 36, px, bright ? 0xffffff : 0xccdff9);
            if (bright) Shaded(words);
        }

        void TopTab(int i)
        {
            var (id, name) = RoomModes.Tabs[i];
            bool on = mode.tab == id;
            const float width = 1520 / 3f;
            var tab = WebUi.Press(live, name, 40 + i * width, 54, width, 78, () => ChooseTab(id));
            WebUi.Draw(tab, "ui/room-tab-" + id, 0, 0, width, 78);
            if (!on) WebUi.Fill(tab, 0, 0, width, 78, WebUi.Hex(0x10265c, 0.74f));
            Frame(tab, width, 78, on ? 3 : 1.5f, on ? Color.white : WebUi.Hex(0x78a0e6, 0.55f));
            var words = WebUi.Say(tab, name, 30, 0, 300, 78, 26, 0xffffff);
            if (on) Shaded(words); else Feel.On(tab, (over, _) => words.color = WebUi.Hex(over ? 0xd6e4ff : 0x8fa9d6));
        }

        static void Frame(Transform parent, float width, float height, float thick, Color color)
        {
            WebUi.Fill(parent, 0, 0, width, thick, color); WebUi.Fill(parent, 0, height - thick, width, thick, color);
            WebUi.Fill(parent, 0, thick, thick, height - 2 * thick, color); WebUi.Fill(parent, width - thick, thick, thick, height - 2 * thick, color);
        }

        void ModeLine(RoomMode one, float y)
        {
            bool on = one == mode;
            var line = WebUi.Press(live, one.title, 0, y, 380, 66, () => Choose(one));
            var ground = Sweep(line, 0, 0, 380, 66, (0, new Color(1, 1, 1, on ? 0.34f : 0.16f)), (1, new Color(1, 1, 1, on ? 0.12f : 0.04f)));
            if (on) WebUi.Fill(line, 0, 0, 4, 66, Color.white); else Feel.On(line, (over, _) => ground.enabled = over);
            var flag = WebUi.Draw(line, "ui/room-flag", 24.6f, 18, 50.8f, 30);
            flag.color = new Color(1, 1, 1, on ? 1 : 0.7f);
            var title = WebUi.Say(line, one.title, 82, 5, 280, 30, 22, 0xffffff);
            var note = WebUi.Say(line, one.note.Replace(" · ", "·") + (one.days != null && RoomModes.Open(one) ? "·开放中" : ""), 82, 36, 276, 22, 14, 0xffffff);
            title.color = on ? Color.white : WebUi.Hex(0xd6e2f6, 0.78f);
            note.color = on ? WebUi.Hex(0xebf3ff, 0.9f) : WebUi.Hex(0xaabee0, 0.72f);
            if (!on) return;
            Shaded(title);
            WebUi.Say(line, "»", 326, 3, 40, 44, 34, 0xffffff, TextAnchor.MiddleCenter, false);
        }

        void RoomRow(RoomLine room, float y)
        {
            bool full = room.count >= room.capacity;
            float dim = full ? 0.6f : 1;
            var row = full ? WebUi.Box("Full", live, 422, y, 1122, 44) : WebUi.Press(live, room.name ?? "未命名房间", 422, y, 1122, 44, () => Join(room));
            var ground = WebUi.Fill(row, 0, 0, 1122, 44, full ? WebUi.Hex(0xd6ddea, 0.82f) : WebUi.Hex(0xecf2fb, 0.93f));
            if (!full)
            {
                var line = WebUi.Box("Line", row, 0, 0, 1122, 44);
                Frame(line, 1122, 44, 2, WebUi.Hex(0x2a9df4));
                Feel.On(row, (over, down) => { line.gameObject.SetActive(over); ground.color = down ? WebUi.Hex(0xd6e8ff, 0.98f) : over ? Color.white : WebUi.Hex(0xecf2fb, 0.93f); });
            }
            void Say(string text, float x, float width, int px, int color, TextAnchor anchor, bool literal = false)
            {
                var words = WebUi.Say(row, text, x, -2, width, 44, px, color, anchor);
                if (literal) words.Literal();
                words.color = WebUi.Hex(color, dim);
                if (words.preferredWidth > width) words.Fitted();
            }
            Say(RoomModes.Label(room), 0, ModeWide, 17, 0x22304d, TextAnchor.MiddleCenter);
            if (room.randomTrackCode != null) WebUi.Draw(row, "ui/room-random", ModeWide + 16, 8, 28, 28);
            else if (Content.Known(room.trackId) is { } track) ThemeIcon(row, track.theme, ModeWide + 16, 8, 28);
            Say(string.IsNullOrEmpty(room.name) ? "未命名房间" : room.name, ModeWide + 56, TitleWide - 68 - (room.gaming ? 66 : 0), 18, 0x22304d, TextAnchor.MiddleLeft, !string.IsNullOrEmpty(room.name));
            if (room.gaming)
            {
                UiKit.Round(WebUi.Box("Gaming", row, ModeWide + TitleWide - 70, 11, 58, 22), WebUi.Hex(0xe0544f), WebUi.Hex(0xe0544f), 11);
                WebUi.Say(row, "游戏中", ModeWide + TitleWide - 70, 10, 58, 22, 13, 0xffffff, TextAnchor.MiddleCenter);
            }
            Say(RoomModes.Track(room.trackId, room.randomTrackCode), ModeWide + TitleWide + 12, TrackWide - 24, 17, 0x22304d, TextAnchor.MiddleCenter);
            float middle = ModeWide + TitleWide + TrackWide + 66;
            Say(room.count.ToString(), middle - 42, 40, 22, full ? 0xe0544f : 0x1c8ce8, TextAnchor.MiddleRight);
            var of = WebUi.Say(row, "/" + room.capacity, middle - 2, 0, 40, 44, 16, 0x6b7894);
            of.color = WebUi.Hex(0x6b7894, dim);
            if (room.locked) WebUi.Draw(row, "ui/room-lock", 1090, 11, 16, 20);
        }

        /// <summary>Colours that change from left to right.</summary>
        static Swept Sweep(Transform parent, float x, float y, float width, float height, params (float at, Color color)[] stops)
        {
            var sweep = WebUi.Box("Sweep", parent, x, y, width, height).gameObject.AddComponent<Swept>();
            (sweep.stops, sweep.raycastTarget) = (stops, false);
            return sweep;
        }

        /// <summary>The web client's keys and wheel on the list.</summary>
        private protected override void TickList()
        {
            if (dialog || Writing || !lobby.Connected || Keyboard.current is not { } keys) return;
            if (InTier) { if (keys.f5Key.wasPressedThisFrame) TierKey(); return; }
            if (keys.f5Key.wasPressedThisFrame) QuickStart();
            else if (keys.pageDownKey.wasPressedThisFrame || keys.rightArrowKey.wasPressedThisFrame) Turn(1);
            else if (keys.pageUpKey.wasPressedThisFrame || keys.leftArrowKey.wasPressedThisFrame) Turn(-1);
            if (Mouse.current is not { } mouse || mouse.scroll.ReadValue().y is var by && by == 0 || Time.unscaledTime - turned < 0.26f) return;
            RectTransformUtility.ScreenPointToLocalPointInRectangle(page, mouse.position.ReadValue(), null, out var at);
            float x = at.x - page.rect.xMin, y = page.rect.yMax - at.y;
            if (x < 380 && y >= 168 && mode.tab == "etc") { turned = Time.unscaledTime; int next = by < 0 ? 1 : 0; if (next != modePage) { modePage = next; Fresh(); } }
            else if (x >= 422 && x <= 1570 && y >= 204 && y <= RowTop + 485) { turned = Time.unscaledTime; Turn(by < 0 ? 1 : -1); }
        }

        // ---- the original windows

        /// <summary>A stretched picture whose edges keep their measure.</summary>
        static Image Nine(Transform parent, string picture, float x, float y, float width, float height, Vector4 border)
        {
            var image = WebUi.Box(picture, parent, x, y, width, height).gameObject.AddComponent<Image>();
            image.sprite = Cut(picture, border);
            image.type = Image.Type.Sliced;
            image.raycastTarget = false;
            return image;
        }

        static readonly Dictionary<string, Sprite> sprites = new();

        static Sprite Cut(string picture, Vector4 border)
        {
            if (sprites.TryGetValue(picture, out var known) && known) return known;
            var texture = WebUi.Picture("ui/room-" + picture);
            return sprites[picture] = Sprite.Create(texture, new Rect(0, 0, texture.width, texture.height), UiKit.Center, 100, 0, SpriteMeshType.FullRect, border);
        }

        static readonly Vector4 windowEdge = new(18, 13, 18, 41), fieldEdge = Vector4.one * 6, buttonEdge = new(4, 6, 4, 6);

        /// <summary>The original button, blue or grey.</summary>
        static RectTransform Sign(Transform parent, string text, float x, float y, float width, float height, bool blue, Action pressed, bool enabled = true)
        {
            string look = blue ? "blue" : "grey";
            var button = WebUi.Press(parent, text, x, y, width, height, pressed);
            var face = Nine(button, look + (enabled ? "-up" : "-off"), 0, 0, width, height, buttonEdge);
            WebUi.Say(button, text, 0, -1, width, height, 16, !enabled ? 0xdcdcdc : blue ? 0xffffff : 0x404b5f, TextAnchor.MiddleCenter);
            button.GetComponent<Button>().interactable = enabled;
            if (enabled) Feel.On(button, (over, down) => face.sprite = Cut($"{look}-{(down ? "down" : over ? "over" : "up")}", buttonEdge));
            return button;
        }

        /// <summary>The original window in the middle of the page, which is darkened but for the password. All that is put on it is placed on the stage.</summary>
        RectTransform Board(string title, float x, float y, float width, float height, Action cross, float dark = 0.392f)
        {
            var stage = OpenWindow(CloseWindow);
            Heard.Of(stage, true, true, false);
            roomEscape = null;
            WebUi.Fill(stage, 0, 0, 1600, 900, new Color(0, 0, 0, dark), true);
            Nine(stage, "window", x, y, width, height, windowEdge);
            WebUi.Say(stage, title, x, y + 7, width, 30, 20, 0xffffff, TextAnchor.MiddleCenter);
            if (cross != null)
            {
                var close = WebUi.Press(stage, "Close", x + width - 36, y + 9, 26, 26, cross);
                WebUi.Draw(close, "ui/room-close", 0, 0, 26, 26);
            }
            return stage;
        }

        static void Rule(Transform stage, float x, float y, float width) => WebUi.Fill(stage, x, y, width, 1, ruled);

        InputField Entry(Transform stage, string name, float x, float y, float width, string text, int limit, bool secret = false)
        {
            Nine(stage, "field", x, y, width, 26, fieldEdge);
            var ring = UiKit.Round(WebUi.Box("Ring", stage, x - 1, y - 1, width + 2, 28), WebUi.Hex(0x005fcc), WebUi.Hex(0x005fcc), 4);
            UiKit.Round(WebUi.Box("Within", ring.transform, 2, 2, width - 2, 24), Color.white, Color.white, 2);
            var field = WebUi.Type(stage, name, x, y, width, 26, 16, 0x486aa3, secret, limit);
            field.text = text;
            field.show = ring.gameObject.SetActive;  // the ring that a browser draws around the field one types in
            return field;
        }

        private protected override void AskPassword(Action<string> enter)
        {
            var stage = Board("输入密码", 570, 350, 460, 200, Shut, 0);
            WebUi.Say(stage, "密码", 570, 401, 460, 26, 16, 0x2a3750, TextAnchor.MiddleCenter);
            var field = Entry(stage, "房间密码", 596, 431, 408, "", 12, true);
            Rule(stage, 596, 473, 408);
            RectTransform yes = null;
            void Enter() { if (field.text != "") enter(field.text); }
            void Yes()
            {
                if (yes) UnityEngine.Object.Destroy(yes.gameObject);
                yes = Sign(stage, "确定", 664, 491, 132, 40, true, Enter, field.text != "");
            }
            Yes();
            field.onValueChanged.AddListener(_ => Yes());
            Sign(stage, "取消", 804, 491, 132, 40, false, Shut);
            stage.gameObject.AddComponent<Fields>().Set(new[] { field }, Enter);
        }

        private protected override void ShowForm(string title, string channel, string name, string password, Action<string, string, int, string> submit)
        {
            // The settings know no other game and no other number of seats, and their window is that much lower.
            bool create = channel != null, secret = password != "";
            var offered = RoomModes.Offered.Where(one => one.gameplay == mode.gameplay).ToArray();
            bool Team() => RoomGames.Team(mode.gameplay, channel);
            int capacity = create ? RoomGames.MostSeats(mode.gameplay) : 8;
            float down = create ? 0 : 31, up = create ? 0 : -30;
            var stage = Board(title, 560, 299 + down, 480, create ? 301 : 240, Shut);
            void Caption(string text, float y, int color) { WebUi.Fill(stage, 588, y + 11, 4, 4, WebUi.Hex(color)); WebUi.Say(stage, text, 601, y - 1, 80, 26, 16, color); }
            Caption("选择游戏", 351 + down, 0x486aa3); Caption("房间名称", 393 + down, 0x546481); Caption("房间加密", 453 + down + up, 0x546481);
            if (create) Caption("房间人数", 423, 0x546481);
            WebUi.Fill(stage, 588, 380 + down, 424, 1, WebUi.Hex(0x486aa3));
            Rule(stage, 588, 523 + down + 2 * up - (create ? 0 : 1), 424);
            var word = Entry(stage, "房间名称", 686, 393 + down, 326, name, 18);
            var hidden = Entry(stage, "房间密码", 876, 453 + down + up, 136, password, 12, true);
            var part = WebUi.Box("Part", stage, 0, 0, 1600, 900);

            void Enter()
            {
                if (secret && hidden.text == "") return;
                if (word.text.Trim() == "") { Tell("请填写房间名称"); return; }
                submit(channel, word.text.Trim(), capacity, secret ? hidden.text : "");
            }
            void Draw()
            {
                foreach (Transform old in part) UnityEngine.Object.Destroy(old.gameObject);
                if (create && offered.Length > 1) Choice(part, 828, 351, 184, offered.Select(one => one.name).ToArray(), Array.FindIndex(offered, one => one.channel == channel), i =>
                {
                    channel = offered[i].channel;
                    if (Team()) capacity += capacity % 2;
                    Draw();
                }, true);
                else WebUi.Say(part, create ? offered[0].name : RoomModes.Name(Room).TrimEnd('赛'), 828, (create ? 350 : 349) + down, 184, 26, 16, create ? 0x546481 : 0x486aa3, create ? TextAnchor.MiddleCenter : TextAnchor.MiddleRight);
                var counts = create ? RoomGames.Seats(mode.gameplay, Team()) : Array.Empty<int>();
                if (create) Choice(part, 876, 423, 136, counts.Select(count => $"{count} 名").ToArray(), Array.IndexOf(counts, capacity), i => { capacity = counts[i]; Draw(); }, false);
                string look = secret ? "on" : "off";
                var check = WebUi.Press(part, "设置房间密码", 686, 456 + down + up, 20, 20, () => { secret = !secret; if (!secret) hidden.text = ""; Draw(); });
                var mark = WebUi.Draw(check, "ui/room-check-" + look, 0, 0, 20, 20);
                Feel.On(check, (over, _) => mark.texture = WebUi.Picture($"ui/room-check-{look}{(over ? "-over" : "")}"));
                hidden.interactable = secret;
                Sign(part, "确定", 734, create ? 539 : 509, 132, 42, true, Enter, !secret || hidden.text != "");
                Sign(part, "取消", 880, create ? 539 : 509, 132, 42, false, Shut);
            }
            Draw();
            hidden.onValueChanged.AddListener(_ => Draw());
            stage.gameObject.AddComponent<Fields>().Set(new[] { word, hidden }, Enter);
        }

        /// <summary>The original drop-down box; its list opens below it.</summary>
        void Choice(RectTransform parent, float x, float y, float width, string[] choices, int chosen, Action<int> choose, bool arrow)
        {
            RectTransform list = null;
            void Close() { if (list) UnityEngine.Object.Destroy(list.gameObject); list = null; }
            Nine(parent, "field", x, y, width, 26, fieldEdge);
            if (arrow) WebUi.Draw(parent, "ui/room-arrow", x + width - 21, y + 8, 16, 11);
            WebUi.Say(parent, choices[Mathf.Max(0, chosen)], x, y - 1, width, 26, 16, 0x546481, TextAnchor.MiddleCenter);
            WebUi.Press(parent, "Choice", x, y, width, 26, () =>
            {
                if (list) { Close(); return; }
                list = WebUi.Box("List", parent, 0, 0, 1600, 900);
                WebUi.Press(list, "Away", 0, 0, 1600, 900, Close);
                Nine(list, "field", x, y, width, choices.Length * 26 + 12, fieldEdge).raycastTarget = true;
                for (int i = 0; i < choices.Length; i++)
                {
                    int at = i;
                    var row = WebUi.Press(list, choices[i], x + 13, y + 6 + i * 26, width - 26, 26, () => { Close(); choose(at); });
                    var ground = WebUi.Fill(row, 0, 0, width - 26, 26, WebUi.Hex(0x1c8cff));
                    var words = WebUi.Say(row, choices[i], 0, -1, width - 26, 26, 16, 0x546481, TextAnchor.MiddleCenter);
                    Feel.On(row, (over, _) => { ground.enabled = over || at == chosen && !Feel.Any(list); words.color = over ? Color.white : WebUi.Hex(0x546481); });
                }
            });
        }
    }

    /// <summary>Enter stands for the window's main button.</summary>
    sealed class Confirming : MonoBehaviour
    {
        public Action enter;
        void Update() { if (Keyboard.current is { } keys && (keys.enterKey.wasPressedThisFrame || keys.numpadEnterKey.wasPressedThisFrame)) enter(); }
    }

    /// <summary>Tells a button's look, also when the button was drawn anew under a resting mouse.</summary>
    sealed class Feel : MonoBehaviour
    {
        static readonly List<RaycastResult> hits = new();
        Action<bool, bool> look;
        bool over, down;

        public static void On(RectTransform button, Action<bool, bool> look)
        {
            var feel = button.gameObject.AddComponent<Feel>();
            feel.look = look;
            feel.Look(false, false);
            feel.Update();
        }

        public static bool Any(Transform list) => list && list.GetComponentsInChildren<Feel>().Any(one => one.over);

        void Look(bool over, bool down) { (this.over, this.down) = (over, down); look(over, down); }

        void Update()
        {
            if (Mouse.current is not { } mouse || !EventSystem.current) return;
            var at = mouse.position.ReadValue();
            bool on = RectTransformUtility.RectangleContainsScreenPoint((RectTransform)transform, at);
            if (on)
            {
                hits.Clear();
                EventSystem.current.RaycastAll(new PointerEventData(EventSystem.current) { position = at }, hits);
                on = hits.Count > 0 && hits[0].gameObject.transform.IsChildOf(transform);
            }
            bool held = on && mouse.leftButton.isPressed;
            if (on != over || held != down) Look(on, held);
        }
    }

    sealed class Swept : MaskableGraphic
    {
        public (float at, Color color)[] stops;

        protected override void OnPopulateMesh(VertexHelper helper)
        {
            helper.Clear();
            var r = rectTransform.rect;
            for (int i = 0; i < stops.Length; i++)
            {
                float x = r.xMin + r.width * stops[i].at;
                helper.AddVert(new Vector2(x, r.yMin), stops[i].color * color, Vector2.zero);
                helper.AddVert(new Vector2(x, r.yMax), stops[i].color * color, Vector2.zero);
                if (i == 0) continue;
                helper.AddTriangle(2 * i - 2, 2 * i - 1, 2 * i + 1);
                helper.AddTriangle(2 * i - 2, 2 * i + 1, 2 * i);
            }
        }
    }

    /// <summary>The lobby's room with one's own kart and driver in it, out of focus as the web client's (800 x 417, blurred by 5). It covers the sharp one.</summary>
    sealed class Softened : MonoBehaviour
    {
        const int Width = 800, Height = 417;
        readonly RenderTexture[] steps = new RenderTexture[7];
        RawImage still, room;

        public void Set(RawImage still, RawImage room)
        {
            (this.still, this.room) = (still, room);
            for (int i = 0; i < steps.Length; i++)
            {
                int by = i < 4 ? 1 << i : 1 << 6 - i;
                steps[i] = new RenderTexture(Width / by, Height / by, 0, RenderTextureFormat.ARGB32) { filterMode = FilterMode.Bilinear, wrapMode = TextureWrapMode.Clamp };
            }
            var image = gameObject.AddComponent<RawImage>();
            (image.texture, image.raycastTarget) = (steps[6], false);
        }

        void LateUpdate()
        {
            if (!still || !room) return;
            Graphics.Blit(still.texture, steps[0], still.uvRect.size, still.uvRect.position);
            if (room.enabled && room.texture)
            {
                var before = RenderTexture.active;
                RenderTexture.active = steps[0];
                GL.PushMatrix();
                GL.LoadPixelMatrix(0, Width, Height, 0);
                Graphics.DrawTexture(new Rect(0, 0, Width, Height), room.texture, new Rect(0, 0, 1, 1), 0, 0, 0, 0, room.color, room.material);
                GL.PopMatrix();
                RenderTexture.active = before;
            }
            for (int i = 1; i < steps.Length; i++) Graphics.Blit(steps[i - 1], steps[i]);
        }

        void OnDestroy() { foreach (var step in steps) { step.Release(); Destroy(step); } }
    }
}
