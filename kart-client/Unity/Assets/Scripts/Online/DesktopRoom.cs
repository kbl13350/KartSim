using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>The web client's room (lobby-room-template.ts, lobby-room-state.ts): the original board with its seats, at the original's places.</summary>
    sealed partial class DesktopPages
    {
        InputField talk;
        Text statusLine, voteTime, voteYes, voteNo;
        Image voteBar;
        RawImage count;
        bool facesOpen, asking;
        Action roomEscape;

        /// <summary>The web client's room rests while one of its windows is open.</summary>
        bool RoomRests => asking && dialog || looked != null;
        private protected override string RoomStatus => RoomRests ? "正在处理…" : base.RoomStatus;

        private protected override void FrameRoom()
        {
            view = "lobby";
            Open(Escape, backdrop: false);
            Behind();
            // The blurred lobby lies under the whole window here.
            WebUi.Fill(page, 0, 834, 1600, 66, Color.white).transform.SetSiblingIndex(1);
            WebUi.Draw(page, "ui/room-board", 120, 61, 1360, 758).raycastTarget = true;
            Purse();
            seats = RoomKarts.On(page, server.Address);
            seats.Ready = Fresh;
            (facesOpen, asking, roomEscape, statusLine, count) = (false, false, null, null, null);
            WebUi.Fill(page, 124, 784, 350, 33, WebUi.Hex(0xcfd6de));
            talk = WebUi.Type(page, "Talk", 124, 784, 304, 33, 16, 0x486aa3, limit: 120);
            // Return sends and stays in the field; an empty line leaves it.
            talk.onSubmit.AddListener(text =>
            {
                if (text.Trim() == "") { talk.text = ""; talk.DeactivateInputField(); EventSystem.current.SetSelectedGameObject(null); return; }
                Speak(text);
                talk.text = "";
                talk.ActivateInputField();
            });
        }

        void Escape()
        {
            if (facesOpen) { facesOpen = false; Fresh(); }
            else LeaveRooms(null);
        }

        /// <summary>Escape in a window: its answer no, if it has one.</summary>
        void CloseWindow() { if (roomEscape != null) roomEscape(); else Shut(); }

        /// <summary>A line of the original: its place is the start of its base line.</summary>
        static Text Line(Transform parent, string text, float x, float below, float width, int px, int color, TextAnchor anchor = TextAnchor.MiddleLeft) =>
            WebUi.Say(parent, text, x, below - px * 0.36f - 16, width, 30, px, color, anchor);

        static Text Spread(Text text, float gap = 2)
        {
            text.gameObject.AddComponent<Apart>().gap = gap;
            return text.Outlined(Color.black, 1);
        }

        /// <summary>Those that look the same under the mouse.</summary>
        static readonly string[] oneLook = { "kick", "info", "count", "uncount" };

        /// <summary>An original button with its pictures for rest, mouse, press and off.</summary>
        RectTransform Command(string name, string look, float x, float y, float width, float height, bool enabled, Action pressed, Transform parent = null)
        {
            var button = WebUi.Press(parent ? parent : live, name, x, y, width, height, pressed);
            Heard.Of(button, true, true, false);
            if (look is "start" or "count" or "ready") button.GetComponent<PressSound>().kind = PageSounds.Kind.start;
            var picture = WebUi.Draw(button, $"ui/room-{look}-{(enabled ? "up" : "off")}", 0, 0, width, height);
            button.GetComponent<Button>().interactable = enabled;
            if (enabled) Feel.On(button, (over, down) => picture.texture = WebUi.Picture($"ui/room-{look}-{(oneLook.Contains(look) || !over ? "up" : down && look != "unready" ? "down" : "over")}"));
            return button;
        }

        private protected override void DrawRoom()
        {
            var room = Room;
            seats.Set(room);
            bool free = Free && !RoomRests, me = Me != null, counting = Counting;
            facesOpen &= free;
            Line(live, room.name, 130, 96, 345, 24, 0xffffff).Literal().Fitted();
            Line(live, RoomModes.Speed(room), 480, 92, 80, 16, 0xa8b7c3);
            Line(live, RoomModes.Name(room), 574, 92, 120, 16, 0xa8b7c3);
            Line(live, room.locked ? "加密" : "未加密", 714, 92, 90, 16, room.locked ? 0x984ee0 : 0x2481ff);
            foreach (float x in new[] { 561f, 701, 1337 }) WebUi.Draw(live, "ui/room-line", x, 74, 2, 25);
            statusLine = Line(live, RoomStatus, 700, 92, 300, 16, 0xffff00, TextAnchor.MiddleCenter);
            if (Host) Command("房间设置", "settings", 1203, 68, 134, 38, free, ChangeSettings);
            Command("返回大厅", "leave", 1365, 68, 104, 38, !working && !RoomRests, () => LeaveRooms(null));
            if (room.Team)
            {
                // Whose room it is may switch it.
                string who = Host ? "host" : "guest", state = room.randomTeam ? "on" : "off";
                var mix = WebUi.Press(live, "队伍随机分配", 941, 67, 252, 38, () => SetRandomTeam(!room.randomTeam));
                var picture = WebUi.Draw(mix, $"ui/room-mix-{who}-{state}", -1, -1, 254, 40);
                mix.GetComponent<Button>().interactable = Host && free;
                if (Host && free) Feel.On(mix, (over, _) => picture.texture = WebUi.Picture($"ui/room-mix-{(over ? "over" : who)}-{state}"));
            }

            Board(room);
            Chat(room);
            var places = RoomModes.Seats(room, lobby.PlayerId);
            if (RoomCards.Crowd(room)) Crowd(places, free);
            else for (int i = 0; i < 8; i++) Place(places[i], 475 + (i / 4 * 2 + i % 2) * 251, 112 + i / 2 % 2 * 313, free);

            float at = room.Team ? 986 : 1066;
            if (RoomGames.Mode(room.gameplay) != null) Command("模式信息", "mode", at - 80, 739, 80, 78, free, () => ShowMode(room.gameplay));
            Command("我的物品", "items", at, 739, 80, 78, free && MayDress, () => Change(OpenInventory));
            Command(Host ? "选择赛道" : "由房主选择赛道", "tracks", at + 80, 739, 80, 78, free && MayChooseTrack, ChangeTrack);
            if (RoomGames.Duo(room.gameplay)) DuoButton(at + 160, free && MayChangeTeam);
            else if (room.Team) Command("选择队伍", "team", at + 160, 739, 80, 78, free && MayChangeTeam, ChangeTeam);
            bool ready = me && Me.ready && !Host;
            Command("Primary", Host ? counting ? "count" : "start" : ready ? counting ? "uncount" : "unready" : "ready", 1229, 739, 249, 78, Host ? free && MayStart : ready ? free && !CountLocked : free && me && !Me.changing, Primary);
            FaceButton(free);
            if (facesOpen) FacePanel(free);
            count = counting ? WebUi.Draw(live, "ui/room-count9", Host ? 1244 : 1232, 746, 64, 64) : null;
            if (counting) CountDown();
        }

        void Board(RoomSnapshot room)
        {
            string limit = RoomGames.Limit(room);
            ShowTrack(room, limit == null);
            if (limit != null) Spread(Line(live, limit, 189, 137, 260, 16, 0xffffff));
        }

        void ShowTrack(RoomSnapshot room, bool named)
        {
            if (room.randomTrackCode is { } code)
            {
                WebUi.Draw(live, "ui/room-random" + code, 122, 114, 352, 206);
                if (named) Spread(Line(live, RoomModes.Track(null, code), 163, 305, 300, 16, 0xffffff));
                return;
            }
            var track = Content.Known(room.trackId);
            if (track != null)
            {
                var card = WebUi.Box("Track", live, 122, 114, 352, 206);
                card.gameObject.AddComponent<RectMask2D>();
                RoomCards.Track(card, UiKit.Center, Vector2.zero, new Vector2(352, 206), room.gameplay, track);
                if (track.id.EndsWith("_rvs", StringComparison.OrdinalIgnoreCase)) WebUi.Draw(live, "ui/room-reverse", 122, 114, 352, 206);
                ThemeIcon(live, track.theme, 128, 286, 30);
                WebUi.Draw(live, "ui/room-level", 359, 290, 40, 18);
                for (int i = 0; i < 6; i++) WebUi.Draw(live, "ui/bar-off", 397 + i * 10, 292, 13, 15).Cut(i < track.difficulty ? 13 : 0, 0, 13, 15);
            }
            if (named) Spread(Line(live, RoomModes.Track(room.trackId, null), 163, 305, 190, 16, 0xffffff));
        }

        void Chat(RoomSnapshot room)
        {
            // Nineteen whole rows between the track and the input field.
            const float inset = 6, padding = 4, step = 24;
            var view = WebUi.Box("Chat", live, 124, 320 + padding, 350, 464 - 2 * padding);
            view.gameObject.AddComponent<RectMask2D>();
            var ground = view.gameObject.AddComponent<Image>();
            ground.color = Color.clear;
            float width = view.rect.width - 2 * inset;
            var words = WebUi.Say(view, "", inset, 0, width, view.rect.height, 16, 0xffffff, TextAnchor.UpperLeft);
            words.supportRichText = true;
            words.horizontalOverflow = HorizontalWrapMode.Wrap;
            words.verticalOverflow = VerticalWrapMode.Overflow;
            words.lineSpacing = step / (words.font.lineHeight * (float)words.fontSize / words.font.fontSize);
            var scroll = view.gameObject.AddComponent<ScrollRect>();
            (scroll.content, scroll.viewport, scroll.horizontal, scroll.scrollSensitivity, scroll.movementType) = (words.rectTransform, view, false, step, ScrollRect.MovementType.Clamped);

            // WebInk stretches the mesh after Unity wraps and measures it. Account for both axes at the current window scale.
            float scale = 0;
            void Layout()
            {
                if (scale == words.pixelsPerUnit) return;
                float position = scale != 0 && scroll.content.rect.height > view.rect.height ? scroll.verticalNormalizedPosition : 0;
                scale = words.pixelsPerUnit;
                scroll.content.SetSizeWithCurrentAnchors(RectTransform.Axis.Horizontal, width / WebInk.More(words));
                WebParts.Clear(words.transform);
                PhoneMark.Talk(words, Talk(room));
                float height = Mathf.Max(view.rect.height, words.GetComponent<WebInk>().FitRows(step));
                scroll.content.SetSizeWithCurrentAnchors(RectTransform.Axis.Vertical, height);
                scroll.content.anchoredPosition = new Vector2(inset, (height - view.rect.height) * (1 - position));
            }
            Layout();
            view.gameObject.AddComponent<Ticking>().tick = Layout;
        }

        // ---- the seats

        void Place(RoomSeat of, float x, float y, bool free)
        {
            var member = of.member;
            int team = Room.Team && member != null ? member.team ?? 0 : 0;
            bool own = member?.playerId == lobby.PlayerId, host = member != null && member.playerId == Room.hostId, may = Host && free && RoomModes.Closable(Room, of.slot);
            var seat = WebUi.Press(live, member == null ? of.open ? "关闭空位" : "开放空位" : "Seat", x, y, 251, 313, () => Take(of, may));
            Hears(seat, of, free, may);
            string look = team == 1 ? "red" : team == 2 ? "blue" : member != null || !of.open ? "taken" : "empty";
            string card = RoomCards.Color(Room, member);
            string tag = member?.changing == true ? "changing" : host ? own ? "host-me" : "host" : member?.ready == true ? "ready" : null;
            var ground = WebUi.Draw(seat, SeatGround(card, look, false), 0, 0, 251, 313);
            if (member != null) seats.Show(seat, UiKit.TopLeft, new Vector2(-5, member.gm && tag != null ? 20 : 0), new Vector2(250, 308), member.playerId);
            WebUi.Draw(seat, card != null ? RaceArt.Picture($"room/{card}-cover") : WebUi.Picture(team == 0 ? "ui/room-cover" : $"ui/room-cover-{look}"), 0, 0, 251, 313);
            if (member != null) Command("车手信息", "info", 219, 47, 22, 22, free, () => LookAtSeat(member), seat);
            for (int i = 0; i < 3; i++) WebUi.Draw(seat, "ui/room-box", 10, 47 + i * 39, 36, 36);
            if (member != null) Signs(seat, member);
            RawImage shut = null;
            if (member == null && !of.open) shut = WebUi.Draw(seat, "ui/room-shut", 0, 0, 251, 313);
            if (member != null)
            {
                if (tag != null) WebUi.Draw(seat, "ui/room-tag-" + tag, 0, 268, 251, 45);
                if (member.gm) DeveloperBadge.Show(seat, tag == null ? 26 : 48, 128, 22, 14);
                Spread(Line(seat, member.name, 0, 21, 251, 16, 0xffffff, TextAnchor.MiddleCenter)).Marked(member, 2, foot: 15);
                if (own) WebUi.Draw(seat, "ui/room-own", 0, 0, 251, 313);
                if (Host && !own) Command("移出", "kick", 217, 3, 26, 26, free, () => Kick(member), seat);
                if (Room.gameplay == "roadblock") RoomCards.Tags(seat, Room, member);
                if (Host && !own) Transfer(seat, member, 216, 77, 28, 24, free);
                if (Bubble(member) is { } said) Bubble(seat, member, said, team);
            }
            if (free) Feel.On(seat, (over, _) =>
            {
                ground.texture = SeatGround(card, look, over);
                if (shut) shut.texture = WebUi.Picture("ui/room-shut" + (over ? "-over" : ""));
            });
        }

        /// <summary>A press on a seat: who sits there, or whether somebody may.</summary>
        void Take(RoomSeat seat, bool may)
        {
            if (seat.member != null) LookAtSeat(seat.member); else if (may) SetSeat(seat.slot, seat.open);
        }

        /// <summary>Somebody's seat is a button, a closed one tells the mouse too.</summary>
        static void Hears(RectTransform place, RoomSeat seat, bool free, bool may)
        {
            Heard.Of(place, free && seat.member == null && !seat.open, seat.member == null ? may : free, false);
            if (free && seat.member != null) place.gameObject.AddComponent<HeardAround>();
        }

        void Transfer(Transform seat, RoomMember member, float x, float y, float width, float height, bool enabled)
        {
            var button = WebUi.Press(seat, "移交房主", x, y, width, height, () => HandOver(member));
            Heard.Of(button, true, true, false);
            button.GetComponent<Button>().interactable = enabled;
            WebUi.Draw(button, "ui/room-transfer", 0, 0, width, height);
        }

        /// <summary>The club and the worn emblems in the seat's three boxes.</summary>
        void Signs(Transform seat, RoomMember member)
        {
            if (signs?.Of(member) is not { } card) return;
            if (card.club is { } club)
                foreach (var (name, side) in new[] { ($"mark-{club.mark}_s", 20), ($"frame-{club.frame}_s", 24) })
                    if (SocialBook.Sign(name) is { } picture) WebUi.Draw(seat, picture, 28 - side / 2, 65 - side / 2, side, side);
            for (int i = 0; i < 2; i++) if (card.mainEmblems.ElementAtOrDefault(i) is > 0 and var id && WebUi.Has("emblems/" + id)) WebUi.Draw(seat, "emblems/" + id, 18, 94 + i * 39, 20, 20);
        }

        void Bubble(Transform seat, RoomMember member, string text, int team)
        {
            string words = RoomModes.Wrapped(text);
            int rows = words.Split('\n').Length;
            Nine(seat, "bubble", 16, 30, 140, 70 + (rows - 1) * 19, new Vector4(34, 23, 6, 9));
            Line(seat, member.name, 25, 57, 126, 16, team == 1 ? 0xc73b23 : 0x246bb3).Fitted().Marked(member, beside: true);
            for (int i = 0; i < rows; i++) Line(seat, words.Split('\n')[i], 26, 82 + i * 19, 126, 14, 0x000000).Literal();
        }

        // ---- expressions

        void FaceButton(bool free)
        {
            var button = WebUi.Press(live, "表情", 432, 785, 38, 31, () => { facesOpen = !facesOpen; Fresh(); });
            Heard.Of(button, false, false);
            var picture = WebUi.Draw(button, "ui/room-face-up", 0, 0, 38, 31);
            button.GetComponent<Button>().interactable = free;
            if (!free) picture.color = new Color(1, 1, 1, 0.4f);
            else Feel.On(button, (over, _) => picture.texture = WebUi.Picture(over || facesOpen ? "ui/room-face-over" : "ui/room-face-up"));
        }

        void FacePanel(bool free)
        {
            WebUi.Press(live, "Away", 0, 0, 1600, 900, () => { facesOpen = false; Fresh(); });
            live.GetChild(live.childCount - 1).SetSiblingIndex(0);
            WebUi.Draw(live, "ui/room-faces", 86, 497, 424, 330);
            Heard.Of(WebUi.Press(live, "关闭", 425, 540, 28, 28, () => { facesOpen = false; Fresh(); }), false, false);
            for (int i = 0; i < 8; i++)
            {
                int one = i;
                var face = WebUi.Press(live, RoomModes.Faces[i].label, 143 + i % 4 * 79.5f, 580 + i / 4 * 84, 71.5f, 76, () => Show(one));
                Heard.Of(face, false, false);
                var light = WebUi.Draw(face, "ui/room-face-light", 0, 0, 71.5f, 76);
                face.GetComponent<Button>().interactable = free;
                Feel.On(face, (over, _) => light.enabled = over && free);
            }
        }

        void Show(int face)
        {
            facesOpen = false;
            Speak(RoomModes.Faces[face].Marker);
            Fresh();
        }

        // ---- the room's track: the page of all tracks with the lots of the web client

        /// <summary>A room for items offers nothing else.</summary>
        bool OnlyItems => forRoom && Room.Items;
        bool DeathOnly => forRoom && Room.gameplay == "deathmatch";
        SoloGroup[] roomGroups;
        /// <summary>The random cards: those of a room, or those of a race of one's own.</summary>
        SoloGroup[] Groups => forRoom ? roomGroups : Solo.Data.groups;

        private protected override void OpenRoomTracks()
        {
            (forRoom, forRanking, forReplays) = (true, false, false);
            var groups = Solo.Data.groups.Where(group => group.item == Room.Items && RoomModes.RandomsFor(Room.gameplay).Any(lot => lot.card == group.type));
            if (RoomGames.Tracks(Room.gameplay) is { } own)
                groups = groups.Take(1).Select(group => new SoloGroup
                {
                    id = "room:all", type = "all", token = group.token, item = Room.Items, card = group.card, tracks = own, shown = Array.Empty<string>(),
                    named = RoomGames.Season(Room.gameplay) ? $"RP 随机 · {own.Length} 张" : DeathOnly ? "全部随机（死斗模式限定5张）" : null,
                });
            else if (Room.Items)
            {
                var crazy = Content.Everything.Where(track => track.id.EndsWith("__crz")).Select(track => track.id).ToArray();
                groups = groups.Append(new SoloGroup { id = "item:crazy:1", type = "crazy", token = "crazyRandom", item = true, level = 1, tracks = crazy }).Select(ForItems);
            }
            roomGroups = groups.ToArray();
            int? lot = Room.randomTrackCode;
            (pickItem, pickSpeed) = (Room.Items || lot == null, !Room.Items);
            Open(ShowRooms, backdrop: false, money: true);
            Behind();
            Pick(Content.Known(Room.trackId), lot == null ? null : roomGroups.FirstOrDefault(group => RoomModes.Randoms.Any(one => one.code == lot && one.card == group.type)));
        }

        /// <summary>The list beside a card of a room for items names only what it can draw.</summary>
        static SoloGroup ForItems(SoloGroup group) => new()
        {
            id = group.id, type = group.type, token = group.token, item = true, card = group.card, level = group.level, tracks = group.tracks,
            shown = group.tracks.Take(group.type == "new" ? 10 : 99).Select(id => Content.Known(id)?.title).Where(title => title != null).ToArray(),
        };

        void TakeForRoom()
        {
            if (pickTheme == ByChance) { if (pickGroup != null) TakeTrack(null, RoomModes.Randoms.First(lot => lot.card == pickGroup.type).code); }
            else if (Content.Track(pickTrack) != null) TakeTrack(pickTrack, null);
            else Tell("这个客户端还没有这条赛道，请换一条赛道。");
        }

        // ---- windows

        private protected override void AskFirst(string title, string text, Action yes) => Notice(title, text, () => { Shut(); yes(); }, Shut);
        private protected override void Warn(string title, string text) => Notice(title, text, Shut, null);

        void Notice(string title, string text, Action yes, Action no)
        {
            var stage = Panel(title, 568, 340, 464, 219);
            void Done(Action then) { asking = false; roomEscape = null; then(); if (lobbyPage && page == lobbyPage) Fresh(); }
            asking = true;
            roomEscape = () => Done(no ?? yes);
            var words = Line(stage, text, 588, 462, 424, 16, 0x2a3750, TextAnchor.MiddleCenter);
            words.horizontalOverflow = HorizontalWrapMode.Wrap;
            WebUi.Fill(stage, 596, 482, 408, 1, ruled);
            Sign(stage, "确定", no == null ? 734 : 663, 498, 132, 42, true, () => Done(yes)).gameObject.AddComponent<FirstLit>();
            if (no != null) Sign(stage, "取消", 805, 498, 132, 42, false, () => Done(no));
            stage.gameObject.AddComponent<Confirming>().enter = () => { PageSounds.Play(PageSounds.Kind.click); Done(yes); };
            if (showsRoomNow) Fresh();
        }

        bool showsRoomNow => lobbyPage && page == lobbyPage && Room != null;

        /// <summary>A small window on the page as it is; it takes all the clicks.</summary>
        RectTransform Panel(string title, float x, float y, float width, float height)
        {
            var stage = OpenWindow(CloseWindow);
            Heard.Of(stage, true, true, false);
            WebUi.Fill(stage, 0, 0, 1600, 900, Color.clear, true);
            Nine(stage, "window", x, y, width, height, windowEdge);
            Line(stage, title, x, y + 31, width, 20, 0xffffff, TextAnchor.MiddleCenter);
            return stage;
        }

        /// <summary>The track is another one: a word about it for three seconds, which nobody has to press away.</summary>
        private protected override async void TrackChanged()
        {
            var lines = Host ? new[] { "赛道已变更，其他车手正在确认赛道", "，请稍后。" } : new[] { "房主变更了赛道，请确认赛道。" };
            float up = (lines.Length - 1) * 11;
            var notice = WebUi.Box("Notice", page, 0, 0, 1600, 900);
            Nine(notice, "window", 638, 374 - up, 324, 152 + 2 * up, windowEdge);
            Line(notice, "提示", 638, 405 - up, 324, 20, 0xffffff, TextAnchor.MiddleCenter);
            WebUi.Draw(notice, "ui/room-sign", 778, 427 - up, 44, 44);
            for (int i = 0; i < lines.Length; i++) Line(notice, lines[i], 638, 496 - up + i * 23, 324, 16, 0x2a3750, TextAnchor.MiddleCenter);
            await Awaitable.WaitForSecondsAsync(StartPause);
            if (notice) UnityEngine.Object.Destroy(notice.gameObject);
        }

        private protected override void ShowVote(string name)
        {
            var stage = Panel("踢出投票", 540, 235, 520, 430);
            asking = true;
            void Done(bool approve) { asking = false; roomEscape = null; Shut(); Vote(approve); }
            roomEscape = () => Done(false);
            WebUi.Draw(stage, "ui/room-ballot", 760, 283, 80, 64);
            var words = Line(stage, $"即将把 <color=#2f7bff>{name.Replace("<", "<\u200b")}</color> 踢出等待室。", 540, 374, 520, 16, 0x2a3750, TextAnchor.MiddleCenter);
            words.supportRichText = true;
            Line(stage, "是否踢出将依投票结果决定。", 540, 399, 520, 16, 0x2a3750, TextAnchor.MiddleCenter);
            Line(stage, "您是否同意？", 540, 424, 520, 16, 0x2a3750, TextAnchor.MiddleCenter);
            WebUi.Draw(stage, "ui/room-votes", 579, 439, 442, 152);
            voteTime = Line(stage, "", 757, 461, 200, 14, 0xffffff);
            voteBar = WebUi.Fill(stage, 580, 470, 440, 6, WebUi.Hex(0x3fd2ff));
            voteYes = Line(stage, "", 682, 567, 80, 44, 0x3fd2ff);
            voteNo = Line(stage, "", 902, 567, 80, 44, 0xffffff);
            WebUi.Fill(stage, 580, 587, 440, 1, ruled);
            Choice("同意", "enter", 635, 101, 52, true);
            Choice("反对", "esc", 810, 109, 42, false);
            void Choice(string text, string chip, float x, float chipAt, float wide, bool yes)
            {
                var button = Sign(stage, "", x, 598, 155, 42, yes, () => Done(yes));
                button.name = text;
                if (yes) button.gameObject.AddComponent<FirstLit>();
                Line(button, text, 61, 27, 60, 16, yes ? 0xffffff : 0x404b5f);
                WebUi.Draw(button, "ui/room-key-" + chip, chipAt - 2, 9, wide, 24);
            }
            stage.gameObject.AddComponent<Confirming>().enter = () => Done(true);
            CountVotes();
            Fresh();
        }

        void CountVotes()
        {
            if (!voteTime || Room?.kickVote is not { } vote) return;
            voteTime.text = $"剩余时间 {VoteLeft}秒";
            voteBar.rectTransform.sizeDelta = new Vector2(440 * Mathf.Clamp01((float)((vote.deadline - lobby.ServerNow) / 20000)), 6);
            (voteYes.text, voteNo.text) = (vote.yesIds.Length.ToString(), vote.noIds.Length.ToString());
        }

        /// <summary>The figures of the last nine seconds (대기실카운트.1s): each comes and goes within its second, only the last one fades slowly.</summary>
        void CountDown()
        {
            if (!count) return;
            float past = (float)(CountdownMs - CountLeft), within = past % 1000;
            int figure = 9 - (int)(past / 1000);
            count.enabled = figure is > 0 and < 10;
            if (!count.enabled) return;
            count.texture = WebUi.Picture("ui/room-count" + figure);
            count.color = new Color(1, 1, 1, Mathf.Clamp01(Mathf.Min(within / 150, (1000 - within) / 150)));
        }

        static readonly Color ruled = WebUi.Hex(0xaab0be);

        private protected override void TickRoom()
        {
            if (statusLine) statusLine.text = RoomStatus;
            CountVotes();
            if (Counting) CountDown();
            if (Writing || Keyboard.current is not { } keys) return;
            bool typing = talk && talk.isFocused;
            if (dialog || looked != null) return;
            if (!typing && (keys.enterKey.wasPressedThisFrame || keys.numpadEnterKey.wasPressedThisFrame) && !talkedJustNow) talk.ActivateInputField();
            talkedJustNow = typing;
            if (keys.f5Key.wasPressedThisFrame && Free)
            {
                if (Host ? MayStart : Me is { ready: false, changing: false }) PageSounds.Play(PageSounds.Kind.start);
                Primary();
            }
            else if (keys.ctrlKey.isPressed)
            {
                for (int i = 0; i < 8; i++) if (keys[Key.Digit1 + i].wasPressedThisFrame && Free) Show(i);
            }
            else if (typing) return;
            else if (keys.pKey.wasPressedThisFrame) SwitchAutoReady();
            else if (keys.backquoteKey.wasPressedThisFrame && Free) { facesOpen = !facesOpen; Fresh(); }
        }

        bool talkedJustNow;
    }

    /// <summary>Space between the letters of a text; goes before its outline.</summary>
    sealed class Apart : BaseMeshEffect
    {
        public float gap;
        static readonly List<UIVertex> corners = new();

        public override void ModifyMesh(VertexHelper helper)
        {
            if (!IsActive() || GetComponent<Text>() is not { } text) return;
            corners.Clear();
            helper.GetUIVertexStream(corners);
            int letters = corners.Count / 6;
            float back = text.alignment == TextAnchor.MiddleCenter ? letters / 2f : 0;
            for (int i = 0; i < corners.Count; i++)
            {
                var corner = corners[i];
                corner.position.x += (i / 6 - back) * gap;
                corners[i] = corner;
            }
            helper.Clear();
            helper.AddUIVertexTriangleStream(corners);
        }
    }
}
