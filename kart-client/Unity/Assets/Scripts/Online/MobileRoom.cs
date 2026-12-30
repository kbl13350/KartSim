using System;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>The room on a phone: the seats, the track, the talk and the buttons.</summary>
    public partial class OnlinePages
    {
        const float SideWide = 372;
        private protected RoomKarts seats;
        Text roomStatus;
        bool faces;

        private protected virtual void FrameRoom()
        {
            Begin(Room.name, () => LeaveRooms(null), literal: true);
            seats = RoomKarts.On(page, server.Address, 1.6f);
            seats.Ready = Fresh;
            faces = false;
            var say = Field(page, BottomLeft, new Vector2(Left, 122), new Vector2(SideWide - 74, 56), "说点什么…", limit: 120);
            say.onEndEdit.AddListener(text => { if (text.Trim() != "" && say) { Speak(text); say.text = ""; } });
            Push(page, "表情", BottomLeft, new Vector2(Left + SideWide - 68, 122), new Vector2(68, 56), Look.Second, 24, () => { faces = !faces; Fresh(); });
        }

        private protected virtual void DrawRoom()
        {
            var room = Room;
            seats.Set(room);
            Canvas.ForceUpdateCanvases();
            float width = page.rect.width, height = page.rect.height;

            // What is played, over the bar.
            roomStatus = Label(RoomStatus, live, TopRight, new Vector2(-24, -8), new Vector2(560, 36), 28, TextAnchor.MiddleRight, Yellow);
            Label($"{RoomModes.Speed(room)}   {RoomModes.Name(room)}   {(room.locked ? "加密" : "未加密")}", live, TopRight, new Vector2(-24, -44), new Vector2(560, 32), 23, TextAnchor.MiddleRight, Soft);

            // The track.
            var card = At("Track", live, TopLeft, new Vector2(Left, -100), new Vector2(SideWide, 236));
            Framed(card, Pale, new Color(0.3f, 0.46f, 0.86f), new Color(0.17f, 0.24f, 0.55f), 8);
            var track = Content.Known(room.trackId);
            if (room.randomTrackCode != null) Label("?", card, Center, new Vector2(0, 14), card.sizeDelta, 130, TextAnchor.MiddleCenter, Gold, true).Outlined(Ground, 3);
            else if (track != null)
            {
                RoomCards.Track(card, new Vector2(0.5f, 1), new Vector2(0, -5), new Vector2(SideWide - 10, 190), room.gameplay, track);
                Stars(card, TopLeft, new Vector2(14, -8), 24, track.difficulty);
            }
            Label(RoomGames.Limit(room) ?? RoomModes.Track(room.trackId, room.randomTrackCode), card, Bottom, new Vector2(0, 2), new Vector2(SideWide - 20, 44), 27, TextAnchor.MiddleCenter, Color.white).Fitted();
            if (MayChooseTrack) Clickable(Shape(Stretch("Choose", card), Color.clear, Color.clear), ChangeTrack);

            // The talk, its newest line at the bottom.
            var talk = Stretch("Talk", live);
            talk.anchorMax = new Vector2(0, 1);
            talk.offsetMin = new Vector2(Left, 186); talk.offsetMax = new Vector2(Left + SideWide, -344);
            Round(talk, new Color(0.08f, 0.13f, 0.3f, 0.75f), new Color(0.08f, 0.13f, 0.3f, 0.75f), 8);
            talk.gameObject.AddComponent<RectMask2D>();
            var lines = Label("", talk, BottomLeft, new Vector2(12, 8), new Vector2(SideWide - 24, 0), 23, TextAnchor.LowerLeft, Color.white);
            lines.horizontalOverflow = HorizontalWrapMode.Wrap;
            lines.fontStyle = FontStyle.Normal;
            PhoneMark.Talk(lines, Talk(room).TakeLast(12));

            // The seats.
            const float gap = 10;
            float left = Left + SideWide + 18, wide = Mathf.Min(340, (width - left - 24 - 3 * gap) / 4), high = Mathf.Min((height - 100 - 116 - gap) / 2, wide * 1.32f);
            float start = left + (width - left - 24 - 4 * wide - 3 * gap) / 2, top = -100 - Mathf.Max(0, (height - 100 - 116 - 2 * high - gap) / 2);
            var all = RoomModes.Seats(room, lobby.PlayerId);
            if (RoomCards.Crowd(room)) Crowd(all, left, width, height);
            else for (int i = 0; i < 8; i++) Seat(At("Seat", live, TopLeft, new Vector2(start + i % 4 * (wide + gap), top - i / 4 * (high + gap)), new Vector2(wide, high)), all[i]);

            // The buttons.
            float x = 24;
            void Button(string text, Look look, float size, Action pressed, int px = 28)
            {
                var button = Push(live, text, BottomRight, new Vector2(-x, 20), new Vector2(size, 82), look, px, pressed, px > 30);
                if (px <= 30) button.GetComponentInChildren<Text>().Fitted();
                if (text is "开始" or "准备") button.GetComponent<PressSound>().kind = PageSounds.Kind.start;
                x += size + 12;
            }
            bool ready = Me?.ready == true && !Host;
            Button(Host ? "开始" : ready ? "取消准备" : "准备", (Host ? MayStart : Free && !(ready && CountLocked) && Me?.changing != true) ? ready ? Look.Second : Look.Main : Look.Off, 250, Primary, 40);
            bool rotates = RoomGames.Mode(room.gameplay) != null;
            bool invite = !RoomGames.Tier(room.gameplay);
            float small = Mathf.Min(170, (width - x - Left - (room.Team ? 184 : 0)) / ((room.Team ? Host ? 4 : 3 : Host ? 3 : 2) + (rotates ? 1 : 0) + (invite ? 1 : 0)) - 12);
            if (invite) Button("邀请好友", Free && room.members.Length < room.capacity ? Look.Second : Look.Off, small, InviteFriends, 25);
            if (rotates) Button("模式信息", Look.Second, small, () => ShowMode(room.gameplay));
            if (Host) Button("选择赛道", MayChooseTrack ? Look.Second : Look.Off, small, ChangeTrack);
            Button("我的物品", MayDress ? Look.Second : Look.Off, small, () => Change(OpenInventory));
            if (room.Team) Button("换队", MayChangeTeam ? Look.Second : Look.Off, small, RoomGames.Duo(room.gameplay) ? PickDuo : ChangeTeam);
            if (Host) Button("房间设置", Free ? Look.Second : Look.Off, small, ChangeSettings);
            else Button(AutoReady ? "自动准备 开" : "自动准备 关", Look.Second, small, SwitchAutoReady, 24);
            if (room.Team) Chip(live, room.randomTeam ? "随机分队 开" : "随机分队 关", Left, -(height - 112 + 10), room.randomTeam, () => { if (Host) SetRandomTeam(!room.randomTeam); else Tell(Lobby.Tell("HOST_REQUIRED")); }, 172);
            if (faces) Faces();
        }

        static string Plain(string text) => text.Replace("<", "<\u200b").Replace(' ', '\u00a0');

        void Seat(RectTransform seat, RoomSeat of)
        {
            var size = seat.sizeDelta;
            var member = of.member;
            int team = Room.Team ? member?.team ?? 0 : 0;
            var color = team == 1 ? Red : team == 2 ? Blue : new Color(0.3f, 0.55f, 0.95f);
            if (RoomCards.Ink(RoomCards.Color(Room, member)) is { } special) color = special;
            bool own = member?.playerId == lobby.PlayerId, host = member != null && member.playerId == Room.hostId;
            if (member == null)
            {
                Framed(seat, new Color(color.r, color.g, color.b, 0.45f), new Color(0.1f, 0.17f, 0.38f, 0.6f), new Color(0.1f, 0.17f, 0.38f, 0.75f), 10);
                Label(of.open ? "空位" : "关闭", seat, Center, Vector2.zero, size, 28, TextAnchor.MiddleCenter, new Color(1, 1, 1, of.open ? 0.5f : 0.25f));
                if (Host && RoomModes.Closable(Room, of.slot)) Clickable(seat.GetComponent<Slant>(), () => SetSeat(of.slot, of.open));
                return;
            }
            Framed(seat, own ? Yellow : color, Color.Lerp(color, Color.white, 0.25f), Color.Lerp(color, NavyDeep, 0.6f), 10, own ? 5 : 3);
            // The web client's pictures have much air around the kart.
            float picture = Mathf.Min(size.x * 1.45f, size.y * 1.15f);
            // Leave the name and ribbon clear on short cards. The helmet reaches about 54% above the kart's anchor.
            if (member.gm) picture = Mathf.Min(picture, (size.y - 46 - 78) / 0.54f);
            seats.Show(seat, Bottom, new Vector2(0, 46 - picture * 0.36f), new Vector2(picture, picture * RoomKarts.Height / RoomKarts.Width), member.playerId);
            Label(member.name, seat, new Vector2(0.5f, 1), new Vector2(0, -4), new Vector2(size.x - 16, 38), 26, TextAnchor.MiddleCenter, Color.white).Fitted().Outlined(Ground, 1.5f).Marked(member).supportRichText = false;
            if (Room.gameplay == "roadblock") Label(RoomCards.Runner(Room, member) ? "红方" : "蓝方", seat, TopLeft, new Vector2(12, -44), new Vector2(90, 34), 26, TextAnchor.MiddleLeft, Color.white, true).Outlined(color, 2);
            if (signs?.Of(member) is { } about) Signs(seat, about, Room.gameplay == "roadblock" ? 86 : 50);
            string sign = member.changing ? "更换中" : host ? "房主" : member.ready ? "准备" : null;
            if (sign != null)
            {
                var strip = At("Sign", seat, Bottom, new Vector2(0, 8), new Vector2(size.x - 30, 40));
                var (above, below) = member.changing ? (new Color(0.55f, 0.6f, 0.7f, 0.95f), new Color(0.42f, 0.47f, 0.58f, 0.95f)) : host ? (Yellow, YellowDeep) : (new Color(0.45f, 0.85f, 0.35f, 0.95f), new Color(0.25f, 0.68f, 0.2f, 0.95f));
                Shape(strip, above, below, 14, 14);
                Label(sign, strip, Center, Vector2.zero, strip.sizeDelta, 25, TextAnchor.MiddleCenter, host && !member.changing ? Brown : Color.white, true);
            }
            if (member.gm) DeveloperBadge.Show(seat, size.y - 74, 110, 30, 21, Room.gameplay == "roadblock" ? 76 : 54);
            if (Bubble(member) is { } said)
            {
                string text = RoomModes.Wrapped(said);
                var balloon = At("Bubble", seat, new Vector2(0.5f, 1), new Vector2(0, member.gm ? -80 : -44), new Vector2(Mathf.Min(size.x - 16, 236), 18 + 29 * text.Split('\n').Length));
                Round(balloon, Color.white, new Color(0.92f, 0.95f, 1), 14);
                Label(text, balloon, Center, Vector2.zero, balloon.sizeDelta - new Vector2(12, 8), 24, TextAnchor.MiddleLeft, Ink).Literal().Fitted().supportRichText = false;
            }
            Clickable(seat.GetComponent<Slant>(), () => LookAtSeat(member));
        }

        /// <summary>The club and the worn emblems, one below the other at the seat's left.</summary>
        static void Signs(RectTransform seat, RiderCard about, float below)
        {
            // Three of them end above the strip that says who is ready.
            float step = Mathf.Min(48, (seat.sizeDelta.y - 50 - below) / 3), size = step - 8;
            if (about.club is { } club) { ClubSign(seat, TopLeft, new Vector2(10 + size * 0.175f, -below - size * 0.175f), size * 0.65f, club.mark, club.frame); below += step; }
            foreach (int emblem in about.mainEmblems) if (emblem > 0) { Sign(seat, TopLeft, new Vector2(10, -below), new Vector2(size, size), "e-" + emblem); below += step; }
        }

        void Faces()
        {
            var panel = At("Faces", live, BottomLeft, new Vector2(Left, 190), new Vector2(SideWide, 268));
            Framed(panel, Pale, Paper, PaperDeep, 10).GetComponent<Slant>().raycastTarget = true;
            for (int i = 0; i < RoomModes.Faces.Length; i++)
            {
                var face = RoomModes.Faces[i];
                Push(panel, face.label, TopLeft, new Vector2(10 + i % 2 * 180, -10 - i / 2 * 63), new Vector2(172, 56), Look.Second, 25, () => { faces = false; Speak(face.Marker); Fresh(); });
            }
        }

        private protected virtual void TrackChanged() => Tell(Host ? "赛道已变更，其他车手正在确认赛道，请稍后。" : "房主变更了赛道，请确认赛道。");

        /// <summary>What runs with the clock in the room.</summary>
        private protected virtual void TickRoom()
        {
            if (roomStatus) roomStatus.text = RoomStatus;
            if (voteWords && Room?.kickVote is { } vote) voteWords.text = $"剩余时间 {VoteLeft}秒      同意 {vote.yesIds.Length}   反对 {vote.noIds.Length}";
        }

        // ---- the room's track

        /// <summary>The tracks are shown to choose one for the room.</summary>
        private protected bool forRoom;

        private protected virtual void OpenRoomTracks()
        {
            (forRoom, theme, trackSearch, trackKind) = (true, "random", "", 0);
            ShowTracks();
        }

        void ShowRandoms()
        {
            var randoms = RoomModes.RandomsFor(Room.gameplay).ToArray();
            Grid(randoms.Length, "", 166, 250, (card, i) =>
            {
                var (code, title, _) = randoms[i];
                bool chosen = Room?.randomTrackCode == code;
                Clickable(Body(card, chosen ? Yellow : Pale, chosen ? new Color(0.98f, 0.6f, 0.1f) : new Color(0.26f, 0.5f, 0.95f)), () => TakeTrack(null, code));
                Label(title, card, new Vector2(0.5f, 1), new Vector2(0, -3), new Vector2(card.sizeDelta.x - 18, 40), 24, TextAnchor.MiddleCenter, Color.white).Fitted();
                Label("?", card, Center, new Vector2(0, -18), card.sizeDelta, 110, TextAnchor.MiddleCenter, Gold, true).Outlined(Ground, 3);
            });
        }
    }
}
