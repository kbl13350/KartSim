using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// The player's stay in 小屋, from the way in until it is left: which room it is, who is in it, what is said (my-room-view.ts, ready-house.ts).
    /// The pages of the computer and of the phone draw it and ask what it wants to know.
    /// </summary>
    sealed class MyRoomVisit
    {
        const int Kept = 50, Balloon = 5;

        readonly Server server;
        readonly Func<Outfit> outfit;
        readonly MyRoomLink link;
        public readonly MyRoomScene Scene;
        readonly Dictionary<string, MyRoomGuest> members = new();
        readonly Dictionary<string, (string text, float until)> balloons = new();
        MyRoomInfo room;
        string self, etcPassword;
        bool entering, left;

        /// <summary>What was said and who came and went.</summary>
        public readonly List<string> Lines = new();
        /// <summary>What stays on the screen while something is wrong; null when nothing is.</summary>
        public string Status { get; private set; }
        /// <summary>Something that the page shows has changed.</summary>
        public Action Changed = () => { };
        public Func<string, string, Awaitable> Notice;
        /// <summary>Asks for the password of that name; null when the player gives none.</summary>
        public Func<string, Awaitable<string>> Password;
        /// <summary>News of 情侣: a message of the server, or a rider who was pressed.</summary>
        public Action<JObject, string> Couple;
        /// <summary>A window of the room's buttons is open or on its way.</summary>
        public bool Busy { get; private set; }

        public MyRoomVisit(Server server, Func<Outfit> outfit, string visit)
        {
            (this.server, this.outfit) = (server, outfit);
            Scene = MyRoomScene.Create(server.Address);
            link = new MyRoomLink(Lobby.OriginOf(server.Address), () => server.Token);
            link.Told += Take;
            Scene.Beat = link.Pump;
            Scene.Moved = pose => { if (room != null) link.Move(pose); };
            Begin(visit);
        }

        async void Begin(string visit)
        {
            try
            {
                await MyRoomBook.Open();
                if (left) return;
                Refresh();
                // It opens as the player's own; the riders who are in it come with the answer.
                if (visit == null || !await Enter(visit)) await Enter();
            }
            catch (Exception error) when (!left) { Debug.LogWarning($"room: {error}"); Tell("我的小屋：" + error.Message); }
        }

        public bool Visiting => room != null && room.ownerId != self;
        public string Self => self;
        string Name => server.Me.account.nickname;
        public string Owner => room?.owner ?? Name;
        public bool MayTalk => !Visiting || room.chat;
        int Song => Visiting ? room.song : (int?)server.MyRoom["bgmId"] ?? 0;
        int Place => Visiting ? room.place : (int?)server.MyRoom["environmentId"] ?? 0;
        /// <summary>Everybody here by their seats.</summary>
        public MyRoomGuest[] Riders => room == null ? new[] { new MyRoomGuest { id = "", name = Name } } : members.Values.OrderBy(one => one.slot).ToArray();

        /// <summary>Whose name and what words stand over somebody; the player's own id is empty.</summary>
        public (string name, string words) Label(string id)
        {
            string account = id != "" ? id : self ?? "";
            string name = members.TryGetValue(account, out var member) ? member.name : id == "" ? Name : null;
            return (name, balloons.TryGetValue(account, out var said) && said.until > Time.unscaledTime ? said.text : null);
        }

        // ---- the way in

        public async Awaitable<bool> Enter(string nickname = null, bool random = false, string password = null)
        {
            if (left || entering) return false;
            entering = true;
            try
            {
                var answer = await link.Enter(nickname, random, password);
                if (left) return false;
                Arrive(answer);
                return true;
            }
            catch (MyRoomRefused refused)
            {
                entering = false;
                if (left) return false;
                if (refused.Code == "PASSWORD_REQUIRED") return await Password("小屋密码") is { Length: > 0 } typed && await Enter(nickname, random, typed);
                // Into the own room it goes without a word, and stays as it is when that fails.
                if (random || nickname != null) await Notice(random ? "随机进入" : "寻找小屋", Reason(refused, random));
                return false;
            }
            finally { entering = false; }
        }

        static string Reason(MyRoomRefused refused, bool random) => refused.Code switch
        {
            "UNKNOWN_RIDER" => "不存在的车手", "ALREADY_HERE" => $"已经在 {refused.Nickname}的小屋里", "WRONG_PASSWORD" => "密码错误", "RANDOM_FAILED" => "随机进入失败",
            "ROOM_FULL" => "小屋已满员，进入小屋失败", "RATE_LIMITED" => "密码尝试次数过多，请稍后再试", _ => random ? "随机进入失败" : "进入小屋失败",
        };

        public async void GoHome() { if (Visiting) await Enter(); }

        void Arrive(JObject answer)
        {
            var next = MyRoomInfo.Of(answer["room"]);
            bool other = room?.ownerId != next.ownerId;
            (room, self) = (next, (string)answer["self"]);
            members.Clear();
            foreach (var one in answer["members"].Select(MyRoomGuest.Of)) if (one != null) members[one.id] = one;
            if (other) { etcPassword = null; Lines.Clear(); }
            Status = null;
            Refresh();
            if (other && Visiting) Lines.Add($"{(members.TryGetValue(self, out var me) ? me.name : Name)}进入小屋");
            Changed();
        }

        // ---- what is in it

        /// <summary>The karts on show: those the owner chose, else the first two starred ones.</summary>
        (int item, string system)[] OnShow => Visiting ? room.karts : server.MyRoom["displayKarts"] is JArray chosen ? MyRoomInfo.Karts(chosen) : server.RoomKarts().Where(kart => kart.starred).Take(2).Select(kart => (kart.kart.itemId, kart.kart.systemKey)).ToArray();

        async void Refresh()
        {
            Scene.SetSelf(outfit(), room != null && members.TryGetValue(self, out var me) ? me.slot : 0);
            Seats();
            MyRoomBook.Sings?.Invoke(MyRoomBook.Song(Song, Place));
            try { await Scene.SetPlace(Place); }
            catch (Exception error) { if (!left) { Debug.LogWarning($"room {Place}: {error.Message}"); Tell("小屋场景加载失败：" + error.Message); } }
        }

        void Seats()
        {
            Scene.SetGuests(members.Values.Where(one => one.id != self && one.looks != null));
            var karts = new Dictionary<string, Outfit> { ["own"] = Visiting && room.looks != null ? MyRoomGuest.Dressed(room.looks) : outfit() };
            var shown = OnShow;
            for (int i = 0; i < shown.Length && i < 2; i++) karts["show" + i] = new Outfit(shown[i].item, 2, 0, 0);
            foreach (var one in members.Values.Where(one => one.slot > 0)) if (one.id == self) karts["row" + one.slot] = outfit(); else if (one.looks != null) karts["row" + one.slot] = MyRoomGuest.Dressed(one.looks);
            Scene.SetKarts(karts);
        }

        void Take(JObject told)
        {
            string id = (string)told["accountId"];
            switch ((string)told["type"])
            {
                case "couple": Couple?.Invoke(told, null); break;
                case "joined":
                    if (MyRoomGuest.Of(told["member"]) is not { } guest) return;
                    members[guest.id] = guest;
                    Add(guest.name + "进入小屋");
                    Seats();
                    break;
                case "left":
                    members.Remove(id);
                    if ((string)told["nickname"] is { Length: > 0 } gone) Add(gone + "离开小屋");
                    Seats();
                    break;
                case "moved":
                    if (MyRoomPose.Of(told) is not { } pose) return;
                    if (members.TryGetValue(id, out var walking)) walking.pose = pose;
                    Scene.Move(id, pose);
                    return;
                case "chat":
                    Add($"{(string)told["nickname"]} : {(string)told["text"]}");
                    balloons[id] = ((string)told["text"], Time.unscaledTime + Balloon);
                    break;
                case "chat-error": Add((string)told["code"] switch { "CHAT_DISABLED" => "小屋主人关闭了聊天", "CHAT_FLOOD" => "发言过于频繁，请稍后再试", _ => "进入小屋失败" }); break;
                case "settings":
                    if (room == null || told["room"]?["settings"] is not JObject) return;
                    room = MyRoomInfo.Of(told["room"]);
                    if (Visiting) Refresh();
                    break;
                case "member":
                    if (MyRoomGuest.Of(told["member"]) is not { } changed) return;
                    members[changed.id] = changed;
                    Seats();
                    break;
                case "kicked":
                    string owner = (string)told["ownerNickname"] is { Length: > 0 } name ? name : room?.owner;
                    room = null;
                    members.Clear();
                    Say("小屋", $"你被请出了{owner}的小屋");
                    Return();
                    break;
                case "left-room":
                    room = null;
                    members.Clear();
                    Seats();
                    Tell("已在其他窗口进入小屋");
                    break;
                case "connection": Tell((bool)told["open"] ? null : "与小屋服务器的连接中断，正在重新连接…"); return;
                case "rejoined": Arrive(told); return;
                default: return;
            }
            Changed();
        }

        async void Return() => await Enter();
        async void Say(string title, string words) => await Notice(title, words);
        void Tell(string status) { Status = status; Changed(); }
        void Add(string line) { Lines.Add(line); if (Lines.Count > Kept) Lines.RemoveAt(0); }

        // ---- what the player does

        public void Talk(string text)
        {
            text = text.Trim();
            if (text == "" || !MayTalk) return;
            // Without a connection the words show only here.
            if (room == null || !link.Chat(text)) { Add($"{Riders.FirstOrDefault(one => one.slot == 0)?.name ?? Owner} : {text}"); balloons[self ?? ""] = (text, Time.unscaledTime + Balloon); }
            Changed();
        }

        public async void Kick(string id)
        {
            try { await link.Kick(id); }
            catch (MyRoomRefused refused) { await Notice("小屋", Reason(refused, false)); }
        }

        public bool Ours(string id) => id == "" || id == self;

        /// <summary>One window of the room's buttons at a time; what goes wrong in it is told.</summary>
        public async void With(Func<Awaitable> window)
        {
            if (Busy || left) return;
            Busy = true;
            try { await window(); }
            catch (Exception error) when (error is ServerException or MyRoomRefused) { if (!left) await Notice("小屋", error is ServerException ? error.Message : "进入小屋失败"); }
            finally { Busy = false; }
        }

        /// <summary>What a visitor looks at here: a password that the owner put before it is asked for once. Null when it is not given or wrong.</summary>
        public async Awaitable<T> Look<T>(Func<string, string, Awaitable<T>> load) where T : class
        {
            if (!Visiting) return await load(null, null);
            string password = etcPassword;
            if (room.etcLocked && password == null && string.IsNullOrEmpty(password = await Password("车库等公开密码"))) return null;
            try
            {
                var found = await load(room.owner, password);
                etcPassword = password;
                return found;
            }
            catch (ServerException refused) when (refused.Code is "WRONG_PASSWORD" or "PASSWORD_REQUIRED")
            {
                etcPassword = null;
                await Notice("小屋", "密码错误");
                return null;
            }
        }

        /// <summary>Keeps the settings of the room; a place that cannot be shown is not kept.</summary>
        public async Awaitable<bool> Keep(JObject changes)
        {
            try
            {
                if (!await Scene.SetPlace((int)changes["environmentId"])) { Tell("小屋场景未能加载，设置没有保存。"); return false; }
                await server.KeepRoom(changes);
                Status = null;
                Refresh();
                Changed();
                return true;
            }
            catch (Exception error) { Debug.LogWarning($"room settings: {error.Message}"); Tell("保存失败：" + error.Message); return false; }
        }

        public void Leave()
        {
            if (left) return;
            left = true;
            Changed = () => { };
            link.Told -= Take;
            link.Stop();
            MyRoomBook.Sings?.Invoke(null);
            if (Scene) UnityEngine.Object.Destroy(Scene.gameObject);
        }
    }
}
