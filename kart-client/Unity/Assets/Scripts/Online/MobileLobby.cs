using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>The list of rooms on a phone, and the windows of the multiplayer pages, in the look of the other pages.</summary>
    public partial class OnlinePages
    {
        static readonly Color shade = new(0.04f, 0.07f, 0.18f, 0.78f), Dim = new(0.4f, 0.47f, 0.68f), Red = new(0.95f, 0.36f, 0.4f), Blue = new(0.26f, 0.55f, 1);
        float listAt;
        Text voteWords;

        // ---- the list

        private protected virtual void FrameList()
        {
            Begin("多人游戏", () => LeaveRooms(home));
            Money(-24);
            menus.Sidebar(RoomModes.All.Where(one => one.tab == mode.tab).Select(one => (one.id, one.title)).ToArray(), mode.id, id => Choose(RoomModes.Of(id)));
            Parts(RoomModes.Tabs.ToList(), mode.tab, ChooseTab);
            listAt = 0;
            if (InTier) return;
            Push(page, "快速开始", BottomRight, new Vector2(-18, 22), new Vector2(270, 80), Look.Main, 36, QuickStart, true);
            Push(page, "创建房间", BottomRight, new Vector2(-304, 22), new Vector2(230, 80), Look.Second, 32, CreateRoom);
        }

        static float Chip(Transform parent, string text, float x, float y, bool on, Action pressed, float width = 0)
        {
            if (width == 0) width = text.Length * 25 + 40;
            var chip = At(text, parent, TopLeft, new Vector2(x, y), new Vector2(width, 56));
            Clickable(on ? Round(chip, Yellow, YellowDeep, 8) : Round(chip, new Color(0.1f, 0.16f, 0.36f, 0.75f), new Color(0.1f, 0.16f, 0.36f, 0.75f), 8), pressed);
            Label(text, chip, Center, Vector2.zero, chip.sizeDelta, 25, TextAnchor.MiddleCenter, on ? Brown : Soft);
            return x + width + 8;
        }

        private protected virtual void DrawList()
        {
            if (InTier) { DrawTier(); return; }
            float x = Inner;
            if (mode.boxes)
            {
                foreach (var (id, name) in RoomModes.Kinds) x = Chip(live, name, x, -166, boxes.Contains(id), () => { if (!boxes.Remove(id)) boxes.Add(id); Fresh(); });
                x += 20;
            }
            foreach (var (id, name) in RoomModes.Locks) x = Chip(live, name, x, -166, locks == id, () => ChooseLocks(id));
            if (mode.gameplay == "deathmatch" || mode.days != null) Chip(live, mode.days != null ? "模式信息 »" : "玩法说明 »", x + 20, -166, false, () => ShowMode(mode.gameplay), 190);

            var view = Stretch("Rooms", live);
            view.offsetMin = new Vector2(Inner, 116); view.offsetMax = new Vector2(-18, -234);
            view.gameObject.AddComponent<RectMask2D>();
            Shape(view, Color.clear, Color.clear).raycastTarget = true;
            var rooms = ShownLines;
            if (rooms.Length == 0) Label(ListNote, view, Center, Vector2.zero, new Vector2(900, 60), 30, TextAnchor.MiddleCenter, Soft);
            Canvas.ForceUpdateCanvases();
            float width = view.rect.width;
            var content = At("Content", view, TopLeft, new Vector2(0, listAt), new Vector2(width, rooms.Length * 88));
            var scroll = view.gameObject.AddComponent<ScrollRect>();
            (scroll.content, scroll.viewport, scroll.horizontal, scroll.scrollSensitivity) = (content, view, false, 40);
            scroll.onValueChanged.AddListener(_ => listAt = content.anchoredPosition.y);
            for (int i = 0; i < rooms.Length; i++) RoomRow(At("Room", content, TopLeft, new Vector2(0, -i * 88), new Vector2(width, 80)), rooms[i]);

            if (ListPages == 1) return;
            var pager = At("Pager", live, BottomLeft, new Vector2(Inner, 22), new Vector2(300, 80));
            Push(pager, "‹", BottomLeft, Vector2.zero, new Vector2(80, 80), listPage > 0 ? Look.Second : Look.Off, 50, () => Turn(-1));
            Label($"{listPage + 1}/{ListPages}", pager, BottomLeft, new Vector2(80, 0), new Vector2(110, 80), 30, TextAnchor.MiddleCenter, Color.white);
            Push(pager, "›", BottomLeft, new Vector2(190, 0), new Vector2(80, 80), listPage + 1 < ListPages ? Look.Second : Look.Off, 50, () => Turn(1));
        }

        void RoomRow(RectTransform row, RoomLine room)
        {
            float width = row.sizeDelta.x;
            bool full = room.count >= room.capacity, team = room.mode == "team";
            Framed(row, new Color(0.6f, 0.78f, 1), full ? new Color(0.72f, 0.77f, 0.87f) : Color.white, full ? new Color(0.64f, 0.7f, 0.82f) : new Color(0.89f, 0.93f, 1), 8, 2);
            Clickable(row.GetComponent<Slant>(), () => { if (full) Tell(Lobby.Tell("ROOM_FULL")); else Join(room); });
            var sign = At("Kind", row, new Vector2(0, 0.5f), new Vector2(12, 0), new Vector2(134, 50));
            Shape(sign, team ? new Color(0.98f, 0.52f, 0.3f) : Sky, team ? new Color(0.9f, 0.36f, 0.2f) : SkyDeep, 12, 12);
            Label(RoomModes.Label(room), sign, Center, Vector2.zero, sign.sizeDelta - new Vector2(16, 0), 24, TextAnchor.MiddleCenter, Color.white).Fitted();
            float track = Mathf.Max(260, width * 0.3f), name = width - 160 - track - 150;
            var title = Label(string.IsNullOrEmpty(room.name) ? "未命名房间" : room.name, row, TopLeft, new Vector2(160, 0), new Vector2(name - 12 - (room.gaming ? 98 : 0), 80), 28, TextAnchor.MiddleLeft, Ink).Fitted();
            if (!string.IsNullOrEmpty(room.name)) title.Literal();
            title.supportRichText = false;
            if (room.gaming)
            {
                var gaming = At("Gaming", row, new Vector2(0, 0.5f), new Vector2(160 + name - 100, 0), new Vector2(88, 36));
                Round(gaming, Red, Red, 6);
                Label("游戏中", gaming, Center, Vector2.zero, gaming.sizeDelta, 22, TextAnchor.MiddleCenter, Color.white);
            }
            Label(RoomModes.Track(room.trackId, room.randomTrackCode), row, TopLeft, new Vector2(160 + name, 0), new Vector2(track - 10, 80), 25, TextAnchor.MiddleLeft, Dim).Fitted();
            Label($"{room.count}/{room.capacity}", row, TopRight, new Vector2(-70, 0), new Vector2(90, 80), 30, TextAnchor.MiddleRight, full ? Red : SkyDeep);
            if (room.locked) Icon("home_lock", row, new Vector2(1, 0.5f), new Vector2(-14, 0), 42).preserveAspect = true;
        }

        // ---- windows

        /// <summary>A window with words and up to two buttons; the main one at the right.</summary>
        RectTransform Ask(string title, string text, string yes, Action pressed, string no = null, Action refused = null, bool closes = true, float height = 400)
        {
            var card = Window(title, Over(shade, shade, closes), new Vector2(780, height));
            var words = Label(text, card, TopLeft, new Vector2(40, -90), new Vector2(700, 180), 32, TextAnchor.MiddleCenter, Ink);
            words.horizontalOverflow = HorizontalWrapMode.Wrap;
            words.supportRichText = false;
            Push(card, yes, no == null ? Bottom : BottomRight, new Vector2(no == null ? 0 : -60, 30), new Vector2(310, 88), Look.Main, 36, () => { Close(); pressed?.Invoke(); });
            if (no != null) Push(card, no, BottomLeft, new Vector2(60, 30), new Vector2(310, 88), Look.Second, 36, () => { Close(); refused?.Invoke(); });
            return card;
        }

        private protected virtual void AskFirst(string title, string text, Action yes) => Ask(title, text, "确定", yes, "取消");
        private protected virtual void Warn(string title, string text) => Ask(title, text, "确定", null);

        private protected virtual void AskPassword(Action<string> enter)
        {
            var card = Window("输入密码", Over(shade, shade, false), new Vector2(780, 330));
            var field = Field(card, TopLeft, new Vector2(60, -110), new Vector2(660, 72), "房间密码", true, 12);
            void Enter() { if (field.text != "") enter(field.text); }
            field.onSubmit.AddListener(_ => Enter());
            Push(card, "确定", BottomRight, new Vector2(-60, 30), new Vector2(310, 88), Look.Main, 36, Enter);
            Push(card, "取消", BottomLeft, new Vector2(60, 30), new Vector2(310, 88), Look.Second, 36, Close);
        }

        /// <summary>Makes a room, or changes its name and password when there is no channel.</summary>
        private protected virtual void ShowForm(string title, string channel, string name, string password, Action<string, string, int, string> submit)
        {
            var offered = RoomModes.Offered.Where(one => one.gameplay == mode.gameplay).ToArray();
            bool create = channel != null, secret = password != "";
            int capacity = create ? RoomGames.MostSeats(mode.gameplay) : 8;
            var card = Window(title, Over(shade, shade, false), new Vector2(1010, create ? 640 : 440));
            float y = -96;
            void Caption(string text) => Label(text, card, TopLeft, new Vector2(40, y), new Vector2(130, 56), 26, TextAnchor.MiddleLeft, Dim);
            var choices = At("Choices", card, TopLeft, Vector2.zero, card.sizeDelta);
            float channelsAt = y, capacityAt = y - 164;
            void Choices()
            {
                foreach (Transform old in choices) UnityEngine.Object.Destroy(old.gameObject);
                bool team = RoomGames.Team(mode.gameplay, channel);
                if (team && capacity % 2 != 0) capacity++;
                for (int i = 0; i < offered.Length; i++)
                {
                    var one = offered[i];
                    Chip(choices, one.name, 180 + i * 198, channelsAt, one.channel == channel, () => { channel = one.channel; Choices(); }, 190);
                }
                float x = 180;
                foreach (int one in RoomGames.Seats(mode.gameplay, team))
                {
                    x = Chip(choices, $"{one}人", x, capacityAt, one == capacity, () => { capacity = one; Choices(); }, 104);
                }
            }
            if (create) { Caption("选择游戏"); y -= 82; }
            Caption("房间名称");
            var title2 = Field(card, TopLeft, new Vector2(180, y + 4), new Vector2(790, 64), "房间名称", limit: 18);
            title2.text = name;
            y -= 82;
            if (create) { Caption("房间人数"); y -= 82; Choices(); }
            Caption("房间加密");
            var word = Field(card, TopLeft, new Vector2(390, y + 4), new Vector2(580, 64), "房间密码", true, 12);
            word.text = password;
            var toggle = At("Lock", card, TopLeft, new Vector2(180, y), new Vector2(200, 56));
            void Toggle()
            {
                foreach (Transform old in toggle) UnityEngine.Object.Destroy(old.gameObject);
                Chip(toggle, secret ? "加密" : "不加密", 0, 0, secret, () => { secret = !secret; if (!secret) word.text = ""; Toggle(); }, 190);
                word.interactable = secret;
            }
            Toggle();
            choices.SetAsLastSibling();
            Push(card, "确定", BottomRight, new Vector2(-40, 28), new Vector2(330, 88), Look.Main, 38, () =>
            {
                if (title2.text.Trim() == "") Tell("请填写房间名称");
                else if (secret && word.text == "") Tell("请填写房间密码");
                else submit(channel, title2.text.Trim(), capacity, secret ? word.text : "");
            });
            Push(card, "取消", BottomLeft, new Vector2(40, 28), new Vector2(330, 88), Look.Second, 38, Close);
        }

        private protected virtual void ShowVote(string name)
        {
            var card = Ask("踢出投票", $"即将把 {name} 踢出等待室。\n是否踢出将依投票结果决定。\n您是否同意？", "同意", () => Vote(true), "反对", () => Vote(false), false, 450);
            card.Find("Head/Close").gameObject.SetActive(false);
            voteWords = Label("", card, Bottom, new Vector2(0, 126), new Vector2(700, 40), 25, TextAnchor.MiddleCenter, Dim);
        }

        private protected int VoteLeft => Room?.kickVote is { } vote ? (int)Math.Ceiling(Math.Max(0, vote.deadline - lobby.ServerNow) / 1000) : 0;
    }
}
