using System;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>What seats of the rooms' other games look like (lobby-room-template.ts): the runner and the blockers, the four colours of the duo games, the fifty of 乱斗.</summary>
    static class RoomCards
    {
        static readonly string[] names = { "红队", "黄队", "绿队", "蓝队" };

        public static bool Crowd(RoomSnapshot room) => RoomGames.MostSeats(room.gameplay) > 8;
        public static bool Runner(RoomSnapshot room, RoomMember member) => member != null && member.playerId == (room.phase == "open" ? room.hostId : room.race?.rules?.runnerId ?? room.hostId);
        public static string Alias(int team) => (string)RoomGames.DuoColor(team)?["alias"];
        /// <summary>red, yellow, green, blue; null where the seat looks as in all rooms.</summary>
        public static string Color(RoomSnapshot room, RoomMember member) => member == null ? null : room.gameplay == "roadblock" ? Runner(room, member) ? "red" : "blue"
            : RoomGames.Duo(room.gameplay) && member.team is { } team ? Alias(team) : null;
        public static Color? Ink(string color) => color switch
        {
            "red" => new Color(0.95f, 0.36f, 0.36f), "yellow" => new Color(0.95f, 0.76f, 0.2f), "green" => new Color(0.36f, 0.75f, 0.3f), "blue" => new Color(0.35f, 0.62f, 1), _ => null,
        };
        public static Color? Ink(RaceSnapshot race, int team) => RoomGames.Duo(race.gameplay) ? Ink(Alias(team)) : null;

        /// <summary>The ground of a racer's row on a phone.</summary>
        public static int Row(IRaceView race, Racer racer) => !race.Team ? 0x101c2e : (RoomGames.Duo(race.Race.gameplay) ? Alias(racer.Team) : racer.Team == 1 ? "red" : "blue") switch
        {
            "red" => 0xb3262e, "yellow" => 0xa87a12, "green" => 0x2f7d2a, _ => 0x1f5fd0,
        };

        /// <summary>Which teams of a duo room have a seat for this player.</summary>
        public static bool[] Open(RoomSnapshot room) => Enumerable.Range(0, Math.Clamp(room.capacity / 2, 0, names.Length))
            .Select(team => Enumerable.Range(2 * team, 2).Any(slot => !room.closedSlots.Contains(slot) && room.members.All(member => member.slot != slot))).ToArray();
        public static string Name(int team) => team > 0 && team <= names.Length ? names[team - 1] : "—";

        /// <summary>The track's picture; 勇者组队竞速赛 has its own.</summary>
        public static void Track(Transform parent, Vector2 corner, Vector2 position, Vector2 size, string gameplay, TrackEntry track)
        {
            if (gameplay != "brave" || RaceArt.Picture("room/brave-track") is not { } own) { ItemPicture.ShowCard(parent, corner, position, size, track.card); return; }
            var image = UiKit.At("Track", parent, corner, position, new Vector2(own.width, own.height) * Mathf.Min(size.x / own.width, size.y / own.height)).gameObject.AddComponent<RawImage>();
            image.texture = own;
            image.raycastTarget = false;
        }

        /// <summary>红方 or 蓝方, and what is forbidden to the runner.</summary>
        public static void Tags(Transform seat, RoomSnapshot room, RoomMember member)
        {
            bool runner = Runner(room, member);
            foreach (var node in ArenaArt.Data.pages["room-road"])
                if (node.name != null && (node.name == "blockerTag") != runner && node.picture != null)
                    WebUi.Draw(seat, RaceArt.Picture(node.picture), node.at[0], node.at[1], node.at[2], node.at[3]);
        }
    }

    /// <summary>The web client's developer-badge.ts ribbon, independent of the host/ready strip.</summary>
    sealed class DeveloperBadge : MaskableGraphic
    {
        public static void Show(RectTransform seat, float bottom, float width, float height, int px, float left = 0)
        {
            // Keep clear of the club emblem or team name on narrow phone seats.
            width = Mathf.Min(width, seat.sizeDelta.x - left - 10);
            float shift = Mathf.Max(0, left - (seat.sizeDelta.x - width) / 2);
            var badge = UiKit.At("Developer", seat, UiKit.Bottom, new Vector2(shift, bottom), new Vector2(width, height));
            badge.gameObject.AddComponent<DeveloperBadge>().raycastTarget = false;
            UiKit.Label("开发者", badge, UiKit.Center, Vector2.zero, badge.sizeDelta, px, TextAnchor.MiddleCenter, WebUi.Hex(0xfff1c4));
        }

        protected override void OnPopulateMesh(VertexHelper mesh)
        {
            mesh.Clear();
            var r = rectTransform.rect;
            void Ribbon(float inset, Color top, Color bottom)
            {
                int start = mesh.currentVertCount;
                float tip = Mathf.Min(8, r.height * 0.4f);
                float x = r.width / 2 - inset, y = r.height - inset;
                Color middle = Color.Lerp(top, bottom, 0.5f);
                mesh.AddVert(new Vector2(-x, r.center.y), middle, Vector2.zero);
                mesh.AddVert(new Vector2(-x + tip, y), top, Vector2.zero);
                mesh.AddVert(new Vector2(x - tip, y), top, Vector2.zero);
                mesh.AddVert(new Vector2(x, r.center.y), middle, Vector2.zero);
                mesh.AddVert(new Vector2(x - tip, inset), bottom, Vector2.zero);
                mesh.AddVert(new Vector2(-x + tip, inset), bottom, Vector2.zero);
                for (int i = 1; i <= 4; i++) mesh.AddTriangle(start, start + i, start + i + 1);
            }
            Ribbon(0, WebUi.Hex(0xffe29a), WebUi.Hex(0xffe29a));
            Ribbon(Mathf.Max(1, r.height / 18), WebUi.Hex(0x6842ad), WebUi.Hex(0x302052));
        }
    }

    sealed partial class DesktopPages
    {
        Texture2D SeatGround(string card, string look, bool over) => card != null ? RaceArt.Picture($"room/{card}{(over ? "-over" : "")}") : WebUi.Picture($"ui/room-seat-{look}{(over ? "-over" : "")}");

        /// <summary>The fifty seats of 乱斗 (brawlSeats) in the place of the eight.</summary>
        void Crowd(RoomSeat[] places, bool free)
        {
            for (int i = 0; i < places.Length; i++) CrowdSeat(places[i], 475 + Mathf.Round(i % 10 * 100.4f), 112 + Mathf.Round(i / 10 * 125.2f), free);
        }

        void CrowdSeat(RoomSeat of, float x, float y, bool free)
        {
            const float wide = 100, high = 125;
            var member = of.member;
            bool own = member?.playerId == lobby.PlayerId, may = Host && free && RoomModes.Closable(Room, of.slot);
            var seat = WebUi.Press(live, member == null ? of.open ? "关闭空位" : "开放空位" : "Seat", x, y, wide, high, () => Take(of, may));
            Hears(seat, of, free, may);
            string look = member != null || !of.open ? "taken" : "empty";
            var ground = WebUi.Draw(seat, SeatGround(null, look, false), 0, 0, wide, high);
            if (member != null) seats.Show(seat, UiKit.TopLeft, new Vector2(-2, member.gm ? 6 : 0), new Vector2(wide, high - 2), member.playerId);
            WebUi.Draw(seat, "ui/room-cover", 0, 0, wide, high);
            RawImage shut = null;
            if (member == null && !of.open) shut = WebUi.Draw(seat, "ui/room-shut", 0, 0, wide, high);
            if (member != null)
            {
                string tag = member.changing ? "changing" : member.playerId == Room.hostId ? own ? "host-me" : "host" : member.ready ? "ready" : null;
                if (tag != null) WebUi.Draw(seat, "ui/room-tag-" + tag, 0, high - 18, wide, 18);
                if (member.gm) DeveloperBadge.Show(seat, 18, Host && !own ? 48 : 68, 14, 10);
                if (own) WebUi.Draw(seat, "ui/room-own", 0, 0, wide, high);
                Spread(Line(seat, member.name, 0, 19, wide, 16, 0xffffff, TextAnchor.MiddleCenter)).Marked(member, 2, foot: 15);  // a long one runs over the seat before, as in the web client
                Command("车手信息", "info", wide - 23, 25, 22, 22, free, () => LookAtSeat(member), seat);
                if (Host && !own)
                {
                    Transfer(seat, member, 2, 26, 24, 20, free);
                    Command("移出", "kick", wide - 25, high - 44, 26, 26, free, () => Kick(member), seat);
                }
            }
            else if (of.open) Spread(Line(seat, "AI", 0, 68.5f, wide, 16, 0x96a8c4, TextAnchor.MiddleCenter));
            if (free) Feel.On(seat, (over, _) =>
            {
                ground.texture = SeatGround(null, look, over);
                if (shut) shut.texture = WebUi.Picture("ui/room-shut" + (over ? "-over" : ""));
            });
        }

        /// <summary>更改队伍 of the duo games, with its four colours.</summary>
        void DuoButton(float x, bool enabled)
        {
            var button = WebUi.Press(live, "选择队伍", x, 739, 80, 78, ChooseDuo);
            var picture = WebUi.Draw(button, RaceArt.Picture("room/duo-" + (enabled ? "up" : "off")), 0, 0, 80, 78);
            button.GetComponent<Button>().interactable = enabled;
            if (enabled) Feel.On(button, (over, down) => picture.texture = RaceArt.Picture("room/duo-" + (down ? "down" : over ? "over" : "up")));
        }

        /// <summary>showLobbyTeamDialog.</summary>
        void ChooseDuo()
        {
            if (!MayChangeTeam || Me?.team is not { } now) return;
            var open = RoomCards.Open(Room);
            var stage = Panel("选择队伍", 610, 340, 380, 219);
            void Done() { asking = false; roomEscape = null; Shut(); if (lobbyPage && page == lobbyPage) Fresh(); }
            (asking, roomEscape) = (true, Done);
            float left = 800 - (open.Length * 98 - 12) / 2f;
            for (int i = 0; i < open.Length; i++)
            {
                int team = i + 1;
                bool may = open[i] && team != now;
                string look = "room/pick-" + RoomCards.Alias(team) + "-";
                var button = WebUi.Press(stage, RoomCards.Name(team), left + i * 98, 393, 86, 92, () => { Done(); if (MayChangeTeam) Send("team", new JObject { ["team"] = team }); });
                var picture = WebUi.Draw(button, RaceArt.Picture(look + (may ? "up" : "off")), 0, 0, 86, 92);
                button.GetComponent<Button>().interactable = may;
                if (may) Feel.On(button, (over, down) => picture.texture = RaceArt.Picture(look + (down ? "down" : over ? "over" : "up")));
            }
            Sign(stage, "取消", 734, 502, 132, 42, false, Done);
            if (showsRoomNow) Fresh();
        }
    }

    public partial class OnlinePages
    {
        /// <summary>The fifty seats on a phone: names and who is ready; the host presses one to close or open it.</summary>
        void Crowd(RoomSeat[] places, float left, float width, float height)
        {
            const float gap = 6;
            float wide = (width - left - 24 - 9 * gap) / 10, high = (height - 216 - 4 * gap) / 5;
            for (int i = 0; i < places.Length; i++)
            {
                var of = places[i];
                var member = of.member;
                bool own = member?.playerId == lobby.PlayerId, host = member != null && member.playerId == Room.hostId;
                var seat = UiKit.At("Seat", live, UiKit.TopLeft, new Vector2(left + i % 10 * (wide + gap), -100 - i / 10 * (high + gap)), new Vector2(wide, high));
                var color = new Color(0.3f, 0.55f, 0.95f);
                if (member == null)
                {
                    UiKit.Framed(seat, new Color(color.r, color.g, color.b, 0.45f), new Color(0.1f, 0.17f, 0.38f, 0.6f), new Color(0.1f, 0.17f, 0.38f, 0.75f), 6);
                    UiKit.Label(of.open ? "AI" : "关闭", seat, UiKit.Center, Vector2.zero, seat.sizeDelta, 24, TextAnchor.MiddleCenter, new Color(1, 1, 1, of.open ? 0.5f : 0.25f));
                    if (Host && RoomModes.Closable(Room, of.slot)) UiKit.Clickable(seat.GetComponent<Slant>(), () => SetSeat(of.slot, of.open));
                    continue;
                }
                UiKit.Framed(seat, own ? UiKit.Yellow : color, UnityEngine.Color.Lerp(color, UnityEngine.Color.white, 0.25f), UnityEngine.Color.Lerp(color, UiKit.NavyDeep, 0.6f), 6, own ? 4 : 2);
                float picture = Mathf.Min(wide * 1.45f, member.gm ? high : high * 1.15f);
                seats.Show(seat, UiKit.Bottom, new Vector2(0, 16 - picture * 0.36f), new Vector2(picture, picture * RoomKarts.Height / RoomKarts.Width), member.playerId);
                UiKit.Label(member.name, seat, new Vector2(0.5f, 1), new Vector2(0, -1), new Vector2(wide - 6, 26), 19, TextAnchor.MiddleCenter, UnityEngine.Color.white).Fitted().Outlined(Ground, 1).Marked(member).supportRichText = false;
                string sign = member.changing ? "更换中" : host ? "房主" : member.ready ? "准备" : null;
                if (sign != null) UiKit.Label(sign, seat, UiKit.Bottom, new Vector2(0, 1), new Vector2(wide - 6, 26), 20, TextAnchor.MiddleCenter, host ? UiKit.Yellow : new Color(0.6f, 1, 0.5f), true).Outlined(Ground, 1.5f);
                if (member.gm) DeveloperBadge.Show(seat, high - 47, 74, 20, 15);
                UiKit.Clickable(seat.GetComponent<Slant>(), () => LookAtSeat(member));
            }
        }

        /// <summary>选择队伍 of the duo games.</summary>
        void PickDuo()
        {
            if (!MayChangeTeam || Me?.team is not { } now) return;
            var open = RoomCards.Open(Room);
            var card = Window("选择队伍", Over(shade, shade), new Vector2(120 + open.Length * 210, 260));
            for (int i = 0; i < open.Length; i++)
            {
                int team = i + 1;
                bool may = open[i] && team != now;
                var button = UiKit.Push(card, RoomCards.Name(team), UiKit.BottomLeft, new Vector2(65 + i * 210, 40), new Vector2(190, 96), may ? UiKit.Look.Main : UiKit.Look.Second, 34, () =>
                {
                    if (!may) return;
                    Close();
                    if (MayChangeTeam) Send("team", new JObject { ["team"] = team });
                });
                if (RoomCards.Ink(RoomCards.Alias(team)) is { } ink) UiKit.Shape(UiKit.At("Colour", button.transform, UiKit.Bottom, new Vector2(0, 6), new Vector2(150, 10)), ink, ink, 4, 4);
            }
        }
    }
}
