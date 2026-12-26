using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>Where somebody stands in a room, in the web client's coordinates.</summary>
    struct MyRoomPose
    {
        public float x, y, z;
        public double yaw;
        public bool moving;
        public static MyRoomPose? Of(JToken from) => from is not JObject || from["x"] == null || from["yaw"] == null ? null
            : new MyRoomPose { x = (float)from["x"], y = (float)from["y"], z = (float)from["z"], yaw = (double)from["yaw"], moving = (bool?)from["moving"] == true };
    }

    /// <summary>Somebody in a room; seat 0 is the owner's.</summary>
    sealed class MyRoomGuest
    {
        public string id, name, glove;
        public int slot, level;
        public bool owner;
        public JObject looks;
        public MyRoomPose? pose;

        public static MyRoomGuest Of(JToken from) => from is not JObject || (int?)from["slot"] is not (>= 0 and <= 7) ? null : new MyRoomGuest
        {
            id = (string)from["accountId"], name = (string)from["nickname"], glove = (string)from["glove"] ?? "", slot = (int)from["slot"], level = (int?)from["level"] ?? 1,
            owner = (bool?)from["owner"] == true, looks = Looks(from["appearance"]), pose = MyRoomPose.Of(from["pose"]),
        };
        public static JObject Looks(JToken from) => from?["equipment"]?["itemIds"] is JObject ? (JObject)from : null;

        /// <summary>What somebody is dressed in, out of the part of the profile that a room is told.</summary>
        public static Outfit Dressed(JObject looks)
        {
            if (looks == null) return new Outfit(0, 2, 4, 4);
            var worn = Equipment.Seen(looks);
            return new Outfit(worn.GetValueOrDefault(Server.KartSlot), worn.GetValueOrDefault(1) is > 0 and var character ? character : 2, worn.GetValueOrDefault(2), worn.GetValueOrDefault(70), worn);
        }
    }

    /// <summary>A room as its owner has set it up.</summary>
    sealed class MyRoomInfo
    {
        public string ownerId, owner;
        public JObject looks;
        public int place, song;
        public bool chat, etcLocked;
        /// <summary>The karts on show, by their numbers; null when the owner chose none.</summary>
        public (int item, string system)[] karts;

        public static MyRoomInfo Of(JToken from)
        {
            var set = from["settings"];
            return new MyRoomInfo
            {
                ownerId = (string)from["ownerId"], owner = (string)from["ownerNickname"], looks = MyRoomGuest.Looks(from["ownerAppearance"]), place = (int?)set["environmentId"] ?? 16, song = (int?)set["bgmId"] ?? 0,
                chat = (bool?)set["chatAllowed"] != false, etcLocked = (bool?)set["etcLocked"] == true, karts = Karts(set["displayKarts"]),
            };
        }
        public static (int, string)[] Karts(JToken from) => from is JArray list ? list.OfType<JObject>().Select(one => ((int?)one["itemId"] ?? 0, (string)one["systemKey"] ?? (string)one["systemKart"])).ToArray() : Array.Empty<(int, string)>();
    }

    sealed class MyRoomRefused : Exception
    {
        public readonly string Code, Nickname;
        public MyRoomRefused(string code, string nickname = null) : base(code) => (Code, Nickname) = (code, nickname);
    }

    /// <summary>The connection to the rooms of all players (/api/myroom/ws) while a room is open; after it was lost it goes back into the same room.</summary>
    sealed class MyRoomLink : LastingLink
    {
        (string nickname, string password)? last;

        /// <summary>joined, left, moved, chat, chat-error, settings, member, kicked, left-room, couple as the server sends them; connection { open } and rejoined, the answer to an entry.</summary>
        public event Action<JObject> Told;

        public MyRoomLink(string address, Func<string> token) : base(address, "/api/myroom/ws", token, 1000, 2000, 5000, 10000) { }

        protected override Exception Refused(string code, JObject answer) => new MyRoomRefused(code, (string)answer?["nickname"]);
        void Connected(bool open) => Told?.Invoke(new JObject { ["type"] = "connection", ["open"] = open });
        protected override bool Lost(bool was, int code) { if (was) Connected(false); return code != SessionEnded; }

        protected override void Take(string type, JObject message)
        {
            switch (type)
            {
                case "welcome":
                    Connected(true);
                    if (last is { } room) Again(room.nickname, room.password);
                    break;
                case "error":
                    if (((string)message["requestId"])?.StartsWith("chat-") == true) { message["type"] = "chat-error"; Told?.Invoke(message); }
                    else if ((string)message["code"] == "LOGIN_REQUIRED") GiveUp();
                    break;
                case "kicked": last = null; Told?.Invoke(message); break;
                case "left-room": if ((string)message["reason"] == "replaced") { last = null; Told?.Invoke(message); } break;
                default: Told?.Invoke(message); break;
            }
        }

        async void Again(string nickname, string password)
        {
            try
            {
                var answer = await Enter(nickname, false, password);
                answer["type"] = "rejoined";
                Told?.Invoke(answer);
            }
            catch (MyRoomRefused) { last = null; if (!Stopped) Told?.Invoke(new JObject { ["type"] = "kicked", ["ownerNickname"] = nickname }); }
        }

        /// <summary>Into the own room, somebody's, or anybody's; the answer has room, members and self.</summary>
        public async Awaitable<JObject> Enter(string nickname = null, bool random = false, string password = null)
        {
            var fields = new JObject { ["type"] = "enter" };
            if (random) fields["random"] = true; else if (nickname != null) fields["nickname"] = nickname;
            if (!string.IsNullOrEmpty(password)) fields["password"] = password;
            var answer = await Request(fields);
            if (answer["room"]?["settings"] is not JObject || answer["members"] is not JArray) throw new MyRoomRefused("INVALID_RESPONSE");
            last = ((string)answer["room"]["ownerNickname"], password);
            return answer;
        }

        public async Awaitable Kick(string id) => await Request(new JObject { ["type"] = "kick", ["accountId"] = id });
        public void Move(MyRoomPose pose) => Send(new JObject { ["type"] = "move", ["x"] = pose.x, ["y"] = pose.y, ["z"] = pose.z, ["yaw"] = pose.yaw, ["moving"] = pose.moving });
        public bool Chat(string text) => Send(new JObject { ["type"] = "chat", ["requestId"] = NextId("chat-"), ["text"] = text });

        public override void Stop()
        {
            if (Stopped) return;
            Send(new JObject { ["type"] = "leave", ["requestId"] = "leave" });
            last = null;
            base.Stop();
        }
    }
}
