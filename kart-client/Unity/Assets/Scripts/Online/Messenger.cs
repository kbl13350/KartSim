using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in by the server
    /// <summary>A friend, somebody who asked or was asked to be one, or somebody shut out.</summary>
    public sealed class Contact
    {
        public string accountId, nickname, glove = "", presence = "offline", state;
        public int level = 1;
        public bool favorite;
        public long since, createdAt, expiresAt;
        public long? resolvedAt;
        public bool Here => presence != "offline";
    }
    public sealed class TalkSettings { public bool blockFriendRequests, blockGameInvites, invisible; }
    public sealed class TalkNews { public string accountId, nickname; public long lastMessageId, lastMessageAt, lastReadId; public int unread; }
    public sealed class TalkState { public Contact me; public TalkSettings settings = new(); public Contact[] friends = Array.Empty<Contact>(), incoming = Array.Empty<Contact>(), outgoing = Array.Empty<Contact>(), blocks = Array.Empty<Contact>(); public TalkNews[] conversations = Array.Empty<TalkNews>(); public long serverTime; }
    public sealed class TalkMessage { public long id, sentAt; public string from, to, text, clientId; }
    public sealed class TalkPage { public TalkMessage[] messages = Array.Empty<TalkMessage>(); public bool hasMore; }
    sealed class RoomInvite
    {
        public string from, nickname, roomId, roomName, gameplay;
        public bool locked;
        public long expiresAt;
    }
    public sealed class ChannelLine { public long id, at; public string channel, from, text; }
#pragma warning restore 0649

    /// <summary>A line of a talk: a message, one that is still on its way (no id yet), or something the client says itself (no writer).</summary>
    sealed class TalkLine
    {
        public long id, at;
        public string from, text, clientId;
        public bool failed, warning;
    }

    /// <summary>The talk with one friend.</summary>
    sealed class TalkRoom
    {
        public string peer, nickname, draft = "";
        public readonly List<TalkLine> lines = new();
        public int unread;
        public long last, erased;
        public bool loaded, loading, more, greeted;
    }

    public sealed partial class Server
    {
        static string Said(params (string name, JToken value)[] fields) => new JObject(fields.Select(one => new JProperty(one.name, one.value))).ToString(Newtonsoft.Json.Formatting.None);
        internal async Awaitable<TalkState> Talks() => Parsed<TalkState>(await Ask("/api/messenger/state"));
        /// <summary>friends/request { nickname }, friends/respond { accountId, accept }, friends/cancel, friends/remove, friends/favorite { favorite }, outbox/clear, blocks/add, blocks/remove, conversations/hide { with }, read { with, upTo }.</summary>
        internal async Awaitable<JObject> Talk(string what, params (string name, JToken value)[] fields) => JObject.Parse(await Ask("/api/messenger/" + what, Said(fields)) is { Length: > 0 } text ? text : "{}");
        internal async Awaitable KeepTalks(TalkSettings settings) => await Ask("/api/messenger/settings", Said(("blockFriendRequests", settings.blockFriendRequests), ("blockGameInvites", settings.blockGameInvites), ("invisible", settings.invisible)), "PUT");
        internal async Awaitable<TalkPage> TalkedWith(string peer, long before, int limit) => Parsed<TalkPage>(await Ask($"/api/messenger/messages?with={Uri.EscapeDataString(peer)}&limit={limit}" + (before > 0 ? "&before=" + before : "")));
    }

    /// <summary>
    /// 好友聊天系统 and 聊天 of the account that is logged in, for both interfaces: friends, requests, talks and the two open channels
    /// (messenger-store.ts, messenger-connection.ts, global-chat.ts). It lives from the login to the logout.
    /// </summary>
    sealed class Messenger
    {
        public const int MostRooms = 10, MostLetters = 30;
        const int KeptLines = 100;

        /// <summary>Said by the client in the open channels, or by somebody.</summary>
        public sealed class Shout { public string from, text; public bool own; }

        sealed class Link : LastingLink
        {
            const int Replaced = 4002;
            readonly Messenger of;
            public Link(Messenger of) : base(Lobby.OriginOf(of.server.Address), "/api/messenger/ws", () => of.server.Token, 1000, 2000, 5000, 10000, 30000) => this.of = of;
            protected override Exception Refused(string code, JObject _) => new ServerException(code);
            protected override bool Lost(bool was, int code) { of.LinkLost(was, code == Replaced); return code is not (SessionEnded or Replaced); }
            protected override void Take(string type, JObject message) => of.Take(type, message);
            public async Awaitable<JObject> Say(string type, params (string name, JToken value)[] fields)
            {
                if (!Open) throw new ServerException("MESSENGER_OFFLINE");
                var frame = new JObject { ["type"] = type };
                foreach (var (name, value) in fields) frame[name] = value;
                return await Request(frame);
            }
            public bool Tell(JObject frame) => Send(frame);
        }

        readonly Server server;
        readonly Link link;
        readonly Dictionary<string, long> closed = new(), told = new();
        double syncAt = double.MaxValue, mutedUntil;
        bool syncing, again;
        long ahead;

        public TalkState State { get; private set; }
        public readonly List<TalkRoom> rooms = new();
        public string active;
        /// <summary>The login was taken over in another window.</summary>
        public bool replaced;
        /// <summary>Grows with every change.</summary>
        public int Turn { get; private set; }
        /// <summary>Tells whether the player looks at a talk just now: what comes into it is read at once.</summary>
        public Func<TalkRoom, bool> watching = _ => false;
        public bool Online => link.Open;
        public long Now => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() + ahead;

        public Messenger(Server server)
        {
            this.server = server;
            link = new Link(this);
        }

        public void Stop() => link.Stop();
        void Changed() => Turn++;

        public void Pump()
        {
            link.Pump();
            if (Time.realtimeSinceStartupAsDouble >= syncAt) Sync();
        }

        // ---- what the server holds

        /// <summary>Reads everything anew; when it is asked for while that goes on, once more.</summary>
        public async void Sync()
        {
            syncAt = double.MaxValue;
            if (syncing) { again = true; return; }
            syncing = true;
            try { do { again = false; Apply(await server.Talks()); } while (again); }
            catch (ServerException refused) { Debug.Log("messenger: " + refused.Code); }
            finally { syncing = false; }
        }

        void Apply(TalkState state)
        {
            State = state;
            if (state.serverTime > 0) ahead = state.serverTime - DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
            foreach (var news in state.conversations.OrderByDescending(one => one.lastMessageAt))
            {
                var room = Room(news.accountId);
                if (room == null)
                {
                    if (closed.TryGetValue(news.accountId, out long then)) { if (news.lastMessageId <= then) continue; closed.Remove(news.accountId); }
                    if (rooms.Count >= MostRooms) continue;
                    rooms.Add(room = new TalkRoom { peer = news.accountId });
                }
                if (!string.IsNullOrEmpty(news.nickname)) room.nickname = news.nickname;
                (room.last, room.unread) = (Math.Max(room.last, news.lastMessageId), Math.Max(0, news.unread));
            }
            foreach (var room in rooms)
            {
                if (Friend(room.peer) is { } friend) room.nickname = friend.nickname;
                if (!state.conversations.Any(one => one.accountId == room.peer)) room.unread = 0;
            }
            Changed();
        }

        public Contact Friend(string id) => State?.friends.FirstOrDefault(one => one.accountId == id);
        public TalkRoom Room(string peer) => rooms.FirstOrDefault(one => one.peer == peer);
        public TalkRoom Active => active == null ? null : Room(active);
        public int Unread => rooms.Sum(one => one.unread);
        public int Waiting => State?.incoming.Length ?? 0;
        public bool Alert => Unread > 0 || Waiting > 0;

        /// <summary>The friends by name in their groups: starred ones (when there are any), those who are here, those who are not.</summary>
        public (string key, string title, Contact[] friends)[] Groups(string words = "")
        {
            var shown = (State?.friends ?? Array.Empty<Contact>()).Where(one => one.nickname.Contains(words.Trim(), StringComparison.OrdinalIgnoreCase)).OrderBy(one => one.nickname, SocialBook.Names).ToArray();
            Contact[] starred = shown.Where(one => one.favorite).ToArray(), here = shown.Where(one => !one.favorite && one.Here).ToArray(), away = shown.Where(one => !one.favorite && !one.Here).ToArray();
            var groups = new List<(string, string, Contact[])>();
            if (starred.Length > 0) groups.Add(("favorite", $"特别关注 ({starred.Length})", starred));
            groups.Add(("online", $"在线好友 ({here.Length})", here));
            groups.Add(("offline", $"离线好友 ({away.Length})", away));
            return groups.ToArray();
        }

        public Contact[] Sent() => (State?.outgoing ?? Array.Empty<Contact>()).OrderByDescending(one => one.resolvedAt ?? one.createdAt).ToArray();
        public int DaysLeft(long until) => Math.Max(1, (int)Math.Ceiling((until - Now) / 86_400_000.0));

        // Game invitations are transient. Keep at most the latest one per friend while the UI is occupied.
        readonly List<RoomInvite> invites = new();
        public bool HasInvite => invites.Count != 0;
        public bool Current(RoomInvite invite) => invite.expiresAt > Now && State?.settings.blockGameInvites == false &&
            !State.settings.invisible && Friend(invite.from) != null && !string.IsNullOrEmpty(invite.roomId) &&
            !string.IsNullOrEmpty(invite.nickname) && !string.IsNullOrEmpty(invite.roomName) && !string.IsNullOrEmpty(invite.gameplay);

        public RoomInvite NextInvite()
        {
            while (invites.Count > 0)
            {
                var next = invites[0];
                invites.RemoveAt(0);
                if (Current(next)) return next;
            }
            return null;
        }

        // ---- what arrives

        void LinkLost(bool was, bool taken)
        {
            invites.Clear();
            replaced = taken;
            // Without a connection the window still shows what can be asked for.
            if (!was && State == null) Sync();
            if (was) Shouted(null, "断开聊天链接。");
            Changed();
        }

        void Take(string type, JObject message)
        {
            switch (type)
            {
                case "welcome":
                    if (message["state"] is JObject state) Apply(state.ToObject<TalkState>());
                    foreach (var room in rooms.Where(one => one.loaded).ToArray()) Catch(room);
                    if (listening) Join();
                    break;
                case "sync": syncAt = Math.Min(syncAt, Time.realtimeSinceStartupAsDouble + 0.12); break;
                case "presence": if (Friend((string)message["accountId"]) is { } friend) { friend.presence = (string)message["presence"] ?? "offline"; Changed(); } break;
                case "message": if (message["message"] is JObject one && !Receive(one.ToObject<TalkMessage>())) syncAt = Math.Min(syncAt, Time.realtimeSinceStartupAsDouble + 0.12); break;
                case "room-invite":
                    var invite = message.ToObject<RoomInvite>();
                    if (!Current(invite)) break;
                    invites.RemoveAll(one => one.from == invite.from);
                    invites.Add(invite);
                    break;
                case "chat": if (listening && message["line"] is JObject line) Heard(line.ToObject<ChannelLine>()); break;
            }
        }

        /// <summary>A message that came or was taken; false when there is no place for its talk.</summary>
        bool Receive(TalkMessage message)
        {
            bool own = message.from == State?.me.accountId;
            string peer = own ? message.to : message.from;
            var room = Room(peer);
            if (room == null)
            {
                if (rooms.Count >= MostRooms) return false;
                closed.Remove(peer);
                rooms.Add(room = new TalkRoom { peer = peer, nickname = Friend(peer)?.nickname ?? "" });
            }
            bool counted = message.id <= room.last;
            Insert(room, message);
            room.last = Math.Max(room.last, message.id);
            if (!own && !counted && !watching(room)) room.unread++;
            Changed();
            return true;
        }

        static void Insert(TalkRoom room, TalkMessage message)
        {
            var line = new TalkLine { id = message.id, at = message.sentAt, from = message.from, text = message.text, clientId = message.clientId };
            int waiting = room.lines.FindIndex(one => one.id == 0 && one.clientId != null && one.clientId == message.clientId);
            if (waiting >= 0) { room.lines[waiting] = line; return; }
            if (room.lines.Any(one => one.id == message.id)) return;
            // Before what is on its way and what came later; the client's own lines stay where they were said.
            int at = room.lines.Count;
            while (at > 0 && room.lines[at - 1] is var before && before.from != null && (before.id == 0 || before.id > message.id)) at--;
            room.lines.Insert(at, line);
        }

        // ---- the talks

        /// <summary>The talk with a friend, opened if need be; null when ten are open.</summary>
        public TalkRoom Enter(Contact friend)
        {
            var room = Room(friend.accountId);
            if (room == null)
            {
                if (rooms.Count >= MostRooms) return null;
                rooms.Add(room = new TalkRoom { peer = friend.accountId, nickname = friend.nickname, greeted = true });
                foreach (string line in new[] { "聊天房间已创建。", Word("chatAlertGuide1"), Word("chatAlertGuide2"), Word("chatAlertGuide3"), Word("chatAlertGuide4") }) if (line != "") Note(room, line);
                Away(room);
            }
            closed.Remove(room.peer);
            Select(room);
            return room;
        }

        /// <summary>One of the original's sentences (tools/webui_social.py).</summary>
        public static string Word(string key) => SocialBook.Word(key);

        public void Select(TalkRoom room)
        {
            active = room?.peer;
            if (room != null)
            {
                if (!room.greeted) { room.greeted = true; Away(room); }
                if (!room.loaded) Older(room);
            }
            Changed();
        }

        void Away(TalkRoom room) { if (Friend(room.peer)?.Here == false) Note(room, $"{room.nickname}处于离线状态"); }

        public void Note(TalkRoom room, string text, bool warning = false) { room.lines.Add(new TalkLine { text = text, warning = warning }); Changed(); }

        /// <summary>退出: the talk leaves the list, until something new is written in it.</summary>
        public async Awaitable Leave(TalkRoom room)
        {
            int at = rooms.IndexOf(room);
            closed[room.peer] = Math.Max(room.last, State?.conversations.FirstOrDefault(one => one.accountId == room.peer)?.lastMessageId ?? 0);
            rooms.RemoveAt(at);
            if (active == room.peer) Select(rooms.Count > 0 ? rooms[Math.Min(at, rooms.Count - 1)] : null);
            Changed();
            if (room.last > 0) await Do("conversations/hide", ("with", room.peer));
        }

        /// <summary>The eraser takes away what is written, only here.</summary>
        public void Erase(TalkRoom room)
        {
            room.lines.Clear();
            (room.erased, room.more) = (room.last, false);
            Changed();
        }

        /// <summary>The page before the first line that is known, or the newest one.</summary>
        public async void Older(TalkRoom room)
        {
            if (room.loading || room.loaded && !room.more) return;
            room.loading = true;
            try
            {
                bool first = !room.loaded;
                var page = await server.TalkedWith(room.peer, first ? 0 : room.lines.FirstOrDefault(one => one.id > 0)?.id ?? 0, 30);
                Add(room, page, !first);
            }
            catch (ServerException refused) { Debug.Log("messenger: " + refused.Code); }
            finally { room.loading = false; Changed(); }
        }

        void Add(TalkRoom room, TalkPage page, bool older)
        {
            var known = room.lines.Select(one => one.id).ToHashSet();
            var fresh = page.messages.Where(one => one.id > room.erased && !known.Contains(one.id)).ToArray();
            if (older)
            {
                room.lines.InsertRange(0, fresh.Select(one => new TalkLine { id = one.id, at = one.sentAt, from = one.from, text = one.text, clientId = one.clientId }));
                room.more = page.hasMore && !(page.messages.Length > 0 && page.messages[0].id <= room.erased);
            }
            else
            {
                foreach (var one in fresh) Insert(room, one);
                if (!room.loaded) room.more = page.hasMore;
            }
            room.loaded = true;
            foreach (var one in page.messages) room.last = Math.Max(room.last, one.id);
            Changed();
        }

        /// <summary>After the connection was gone: back to what is known already.</summary>
        async void Catch(TalkRoom room)
        {
            long known = Math.Max(room.erased, room.lines.Select(one => one.id).DefaultIfEmpty().Max()), before = 0;
            try
            {
                for (int i = 0; i < 20; i++)
                {
                    var page = await server.TalkedWith(room.peer, before, 100);
                    Add(room, page, false);
                    if (!page.hasMore || page.messages.Length == 0 || page.messages[0].id <= known) return;
                    before = page.messages[0].id;
                }
            }
            catch (ServerException) { }
        }

        public async void Write(TalkRoom room, string text)
        {
            text = text.Trim();
            if (text == "") return;
            const string flood = "为防止刷屏，聊天禁止10秒。";
            if (Time.realtimeSinceStartupAsDouble < mutedUntil) { Note(room, flood, true); return; }
            if (Friend(room.peer) == null) { Note(room, "聊天对象不在房间内，无法再进行对话。", true); return; }
            var line = new TalkLine { from = State.me.accountId, text = text, clientId = Guid.NewGuid().ToString() };
            room.draft = "";
            room.lines.Add(line);
            Changed();
            var what = new (string, JToken)[] { ("to", room.peer), ("text", text), ("clientId", line.clientId) };
            try
            {
                JObject answer;
                try { answer = link.Open ? await link.Say("send", what) : await server.Talk("messages", what); }
                // The same letter cannot be stored twice.
                catch (ServerException lost) when (lost.Code is "TIMEOUT" or "CONNECTION_CLOSED" or "MESSENGER_OFFLINE") { answer = await server.Talk("messages", what); }
                Receive(answer["message"].ToObject<TalkMessage>());
            }
            catch (ServerException refused)
            {
                if (refused.Code == "CHAT_FLOOD") { mutedUntil = Time.realtimeSinceStartupAsDouble + 10; room.lines.Remove(line); Note(room, flood, true); }
                else { line.failed = true; Note(room, Text(refused), true); }
            }
        }

        /// <summary>What the player has seen is told to the server.</summary>
        public void Read(TalkRoom room)
        {
            if (!room.loaded) return;
            bool some = room.unread > 0;
            if (some) { room.unread = 0; if (State?.conversations.FirstOrDefault(one => one.accountId == room.peer) is { } news) news.unread = 0; Changed(); }
            if (room.last <= 0 || !some && room.last <= told.GetValueOrDefault(room.peer)) return;
            told[room.peer] = room.last;
            if (!link.Tell(new JObject { ["type"] = "read", ["with"] = room.peer, ["upTo"] = room.last })) Quiet("read", ("with", room.peer), ("upTo", room.last));
        }

        async void Quiet(string what, params (string, JToken)[] fields) { try { await server.Talk(what, fields); } catch (ServerException) { } }

        // ---- friends

        /// <summary>Asks the server to change something and reads everything anew; its refusal is thrown.</summary>
        public async Awaitable<JObject> Do(string what, params (string name, JToken value)[] fields)
        {
            try { return await server.Talk(what, fields); }
            finally { Sync(); }
        }

        public async Awaitable Keep(Action<TalkSettings> change)
        {
            if (State == null) return;
            var settings = new TalkSettings { blockFriendRequests = State.settings.blockFriendRequests, blockGameInvites = State.settings.blockGameInvites, invisible = State.settings.invisible };
            change(settings);
            try { await server.KeepTalks(settings); }
            finally { Sync(); }
        }

        public async Awaitable Block(string id) { await Do("blocks/add", ("accountId", id)); if (Room(id) is { } room) await Leave(room); }

        public static string Text(ServerException refused) => refused.Code switch
        {
            "PLAYER_NOT_FOUND" => "无法找到该车手。", "FRIEND_REQUESTS_BLOCKED" => "对方车手已关闭好友请求功能。", "FRIEND_LIMIT" or "TARGET_FRIEND_LIMIT" => "对方或我的好友数量已达上限，无法添加好友。",
            "ALREADY_FRIENDS" or "REQUEST_PENDING" => "已发送好友申请或已经是好友了。", "REQUEST_LIMIT" => "已超过请求好友数量上限，无法再发送好友请求。", "REQUEST_COOLDOWN" => "对方已拒绝好友请求，|到次日上午6点前无法再次申请。",
            "CANNOT_ADD_SELF" => "不能将自己添加为好友。", "CANNOT_BLOCK_SELF" => "不能屏蔽自己。", "BLOCKED_TARGET" => "已屏蔽该车手。|请先在管理 → 屏蔽管理中解除屏蔽。", "BLOCK_LIMIT" => "屏蔽人数已达上限。",
            "REQUEST_NOT_FOUND" or "FRIEND_NOT_FOUND" or "BLOCK_NOT_FOUND" => "该请求已过期或无法处理，将删除此信息", "NOT_FRIENDS" => "没有可进行对话的对象。", "CHAT_FLOOD" => "为防止刷屏，聊天禁止10秒。",
            "TOO_MANY_ATTEMPTS" or "RATE_LIMITED" => "操作过于频繁，请稍后再试。", "NETWORK_ERROR" or "DATA_SERVICE_UNAVAILABLE" or "MESSENGER_OFFLINE" => "无法连接数据服务，请稍后重试。", _ => "发生错误。|请重试。",
        };

        // ---- 聊天: what all riders and those of the club say

        bool listening;
        readonly HashSet<long> heard = new();
        public readonly List<Shout> all = new(), club = new();
        public bool HasClub { get; private set; }

        /// <summary>From the first opening of the window on the channels are heard.</summary>
        public void Listen()
        {
            if (listening) return;
            listening = true;
            if (link.Open) Join(); else Shouted(null, "未连接聊天频道。");
        }

        async void Join()
        {
            try
            {
                var answer = await link.Say("chat-join");
                string name = (string)answer["clubName"] ?? "";
                HasClub = (bool?)answer["hasClub"] == true;
                Shouted("all", "已连接至聊天");
                Shouted("club", HasClub ? $"已连接至“{name}”俱乐部聊天" : "没有可连接的聊天");
                foreach (string channel in new[] { "all", "club" }) foreach (var line in answer[channel] as JArray ?? new JArray()) Heard(line.ToObject<ChannelLine>());
            }
            catch (ServerException) { }
        }

        void Heard(ChannelLine line) { if (heard.Add(line.id)) Add(line.channel == "club" ? club : all, new Shout { from = line.from, text = line.text, own = line.from == State?.me.nickname }); }

        /// <summary>Something the client says itself, in one channel or both.</summary>
        public void Shouted(string channel, string text)
        {
            if (!listening) return;
            if (channel != "club") Add(all, new Shout { text = text });
            if (channel != "all") Add(club, new Shout { text = text });
        }

        void Add(List<Shout> to, Shout line) { to.Add(line); if (to.Count > KeptLines) to.RemoveAt(0); Changed(); }

        /// <summary>False when it could not be said, which stands in the channel; the words may stay then.</summary>
        public bool Call(string channel, string text)
        {
            if (!link.Open) { Shouted(channel, "未连接聊天频道。"); return false; }
            if (channel == "club" && !HasClub) { Shouted(channel, "没有可连接的聊天"); return false; }
            Say();
            return true;
            async void Say()
            {
                try { Heard((await link.Say("chat", ("channel", channel), ("text", text)))["line"].ToObject<ChannelLine>()); }
                catch (ServerException refused) { Shouted(channel, refused.Code switch { "CHAT_FLOOD" => "为防止刷屏，聊天禁止10秒。", "NOT_IN_CLUB" => "没有可连接的聊天", "INVALID_CHAT" => "请输入内容", _ => "未连接聊天频道。" }); }
            }
        }
    }
}
