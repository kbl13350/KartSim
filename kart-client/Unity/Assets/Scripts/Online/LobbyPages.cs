using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// The multiplayer pages, as far as phone and desktop share them: what the buttons of the room list and of the room do, and when
    /// a page changes. The rules are those of the web client (lobby-actions.ts, lobby-events.ts, lobby-changing.ts). What it looks
    /// like is in MobileLobby.cs and MobileRoom.cs, and for the desktop in DesktopLobby.cs and DesktopRoom.cs.
    /// </summary>
    public partial class OnlinePages
    {
        private protected const float StartPause = 3;
        const float RefreshSeconds = 5, BubbleSeconds = 5;
        private protected const double CountdownMs = 9001;
        const double LockedAfterMs = 6000;
        const string AutoReadyKey = "room.autoReady";
        static readonly HashSet<string> startRules = new() { "NOT_ENOUGH_PLAYERS", "TRACK_REQUIRED", "EQUIPMENT_REQUIRED", "PLAYERS_NOT_READY", "TEAM_REQUIRED", "CLIENT_RACE_UNAVAILABLE", "ITEM_NOT_OWNED",
            "DUO_PAIRS_REQUIRED", "ROTATION_CLOSED", "ROADBLOCK_NEEDS_FIVE", "BRAVE_TEAMS_UNBALANCED", "DEATHMATCH_TEAMS_UNBALANCED" };
        static OnlinePages lobbyPages;

        private protected ILobby lobby;
        /// <summary>The player is in the multiplayer part: home() leads to its pages.</summary>
        private protected bool multi;
        private protected RoomMode mode = RoomModes.Of("speedCustom");
        private protected readonly HashSet<string> boxes = RoomModes.Kinds.Select(kind => kind.id).ToHashSet();
        private protected string locks = "";
        /// <summary>The page of the list, null until it is there.</summary>
        private protected RoomLine[] lines;
        private protected int listPage, listTotal;
        /// <summary>The page with the list or the room, as long as nothing else is on the screen, and the part of it that is drawn anew.</summary>
        private protected RectTransform lobbyPage, live;
        private protected readonly Dictionary<string, (long sequence, string text, float until)> bubbles = new();
        RoomTranslations translations;
        private protected bool working;
        bool showsRoom, changing, readied, opening, roomViewFailed;
        int asked, ticked, counted;
        string wornThere, trackThere, votedOn;
        float startAfter, nextList;

        private protected RoomSnapshot Room => lobby?.Room;
        private protected RoomMember Me => Room?.members.FirstOrDefault(member => member.playerId == lobby.PlayerId);
        private protected bool Host => Room != null && Room.hostId == lobby.PlayerId;
        /// <summary>The room takes commands: nothing is under way, nobody is looked at and no race runs.</summary>
        private protected bool Free => !working && looked == null && lobby.Connected && Room is { phase: "open" };

        internal static void RegisterRooms()
        {
            KartClient.Parts.BackToRoom = text => lobbyPages?.FromRace(text);
            GameLanguage.Changed -= LanguageChanged;
            GameLanguage.Changed += LanguageChanged;
        }

        static void LanguageChanged()
        {
            var pages = lobbyPages;
            if (pages?.Room == null) return;
            pages.translations?.Clear();
            pages.Translate();
            pages.Fresh();
        }

        // ---- in and out

        private protected void OpenRooms(string id = "speedCustom")
        {
            if (server.Me == null) { Tell("请先登录"); return; }
            if (NeedsStarter()) return;
            if (!MeetLobby()) { NotYet("多人游戏"); return; }
            multi = true;
            (mode, listPage, lines) = (RoomModes.Of(id), 0, null);
            ShowRooms();
        }

        bool MeetLobby()
        {
            if (lobby != null) return true;
            if ((lobby = KartClient.Parts.Lobby) == null) return false;
            lobbyPages = this;
            lobby.Changed += RoomChanged;
            lobby.Chat += Spoke;
            // The web client shows the player only what went wrong (ready-multiplayer.ts, status).
            lobby.Said += (text, trouble) => { if (trouble) Trouble(text); else if (!WebUi.Wanted) Tell(text); };
            return true;
        }

        /// <summary>The room, or the list when the player is in none.</summary>
        private protected void ShowRooms()
        {
            (showsRoom, trackThere, dialog, live, looked) = (Room != null, null, null, null, null);
            roomViewFailed = false;
            ForgetQueue();
            KnowRiders();
            if (showsRoom) { FrameRoom(); Music.Room(); } else { FrameList(); Music.Lobby(); }
            lobbyPage = page;
            if (toast) toast.SetAsLastSibling();
            page.gameObject.AddComponent<Ticking>().tick = Tick;
            if (!lobby.Connected) Connect();
            else Settle();
            Fresh();
        }

        async void Connect()
        {
            if (opening) return;
            opening = true;
            string trouble = null;
            bool update = false;
            try
            {
                await RoomModes.Load();
                await server.LoadOwned();
                var worn = server.Worn;
                wornThere = Equipment.Json(worn).ToString();
                await lobby.Open(server.Address, server.Token, server.Me.account.nickname, worn);
            }
            catch (ServerException refused) { trouble = refused.Message; }
            catch (LobbyException refused) { update = refused.Message == "CLIENT_UPDATE_REQUIRED"; trouble = Lobby.Tell(refused); }
            catch (System.IO.IOException error) { trouble = error.Message; }
            finally { opening = false; }
            if (!multi) { lobby.Close(); return; }  // left meanwhile
            if (trouble == null) { LoadList(); return; }
            multi = false;
            home();
            if (update) AskFirst("更新游戏", "联机需要更新。现在退出游戏以便重新打开吗？", KartBase.Updates.Restart);
            else Tell(trouble);
        }

        /// <summary>Back from the garage, the items or the tracks: the room hears what is worn now, and that nothing is being changed any more.</summary>
        void Settle()
        {
            if (Room == null) LoadList();
            bool wasChanging = changing;
            changing = false;
            string now = Equipment.Json(server.Worn).ToString();
            if (now != wornThere)
            {
                wornThere = now;
                Do(async () => await lobby.Wear(server.Worn));
            }
            else if (wasChanging && Free && Me is { changing: true }) Send("changing", new JObject { ["changing"] = false });
        }

        /// <summary>Goes somewhere outside of the multiplayer part. A room is left first, after a question.</summary>
        private protected void LeaveRooms(Action then)
        {
            if (TierBlocked) { CancelTier(); return; }
            if (Room == null)
            {
                // A late back/leave tap can arrive after the server has already returned us to the list.
                if (then == null) return;
                multi = false;
                lobby?.Close();
                then();
                return;
            }
            if (!MayLeave) { Tell("比赛正在进行，请稍候"); return; }
            if (working || looked != null) return;
            var (room, race) = (Room.roomId, Room.race?.raceId);
            AskFirst("提示", "确定要离开队友退出房间吗", () =>
            {
                // The room has gone on behind the question.
                if (Room?.roomId != room || !MayLeave || Room.race is { } now && now.raceId != race) return;
                Do(lobby.Leave, () => { if (then != null) { multi = false; lobby.Close(); then(); } }, "leave");
            });
        }

        /// <summary>Also who only waits while the others race may go.</summary>
        bool MayLeave => Room is { phase: "open" } || lobby.Waiting;

        /// <summary>Nobody is logged in any more.</summary>
        void ForgetRooms()
        {
            multi = false;
            lobby?.Close();
        }

        /// <summary>After a race; the text tells why it ended, or is null.</summary>
        void FromRace(string text)
        {
            if (text == null) readied = Host;  // who did not get to the end of it is not made ready again by itself
            signs = null;
            startAfter = 0;
            multi = lobby.Connected;
            home();
            if (text != null) Trouble(text);
        }

        // ---- news

        void RoomChanged()
        {
            if (!lobbyPage || page != lobbyPage)
            {
                if (changing && multi && page && Room == null) home();  // put out while choosing something
                return;
            }
            if (!lobby.Connected)
            {
                if (opening || !multi) return;
                multi = false;
                home();
                Tell("与联机服务器的连接已断开，已返回大厅。可以重新进入多人游戏。");
                return;
            }
            if (Room != null != showsRoom)
            {
                if (Room == null) bubbles.Clear(); else readied = Host;
                Translate();
                ShowRooms();
                return;
            }
            Translate();
            KnowRiders();
            Fresh();
        }

        /// <summary>Has the others' lines translated that are not yet.</summary>
        void Translate()
        {
            if (Room == null) { translations = null; return; }
            if (translations?.roomId != Room.roomId) translations = new RoomTranslations(Room.roomId, server.Translate, () => Time.realtimeSinceStartupAsDouble * 1000);
            var current = translations;
            current.Sync(RoomTranslations.Lines(Room.chat, lobby.PlayerId, RoomModes.Spoken), () => { if (translations == current && showsRoom) Fresh(); });
        }

        /// <summary>The room's talk as it is read, each line in its colour, and under a line of the others what it says in the player's language.</summary>
        private protected IEnumerable<(string line, bool phone)> Talk(RoomSnapshot room)
        {
            foreach (var line in room.chat)
            {
                string text = RoomModes.Spoken(line.text);
                if (text == "") continue;
                bool own = line.playerId == lobby.PlayerId;
                string Drawn(string words) => $"<color={(own ? "#cef143" : "#d9dce3")}>{Plain(words)}</color>";
                yield return (Drawn($"{line.name}: {text}"), line.phone);
                if (!own && translations?.Of(line.sequence, text) is { } translated) yield return (Drawn("[AI] " + translated), false);
            }
        }

        /// <summary>What stands in the bubble of a racer who has just spoken, null when there is none.</summary>
        private protected string Bubble(RoomMember member) => !bubbles.TryGetValue(member.playerId, out var bubble) ? null
            : member.playerId != lobby.PlayerId && translations?.Of(bubble.sequence, bubble.text) is { } translated ? "[AI] " + translated : bubble.text;

        void Spoke(ChatLine line)
        {
            string text = RoomModes.Spoken(line.text, out int motion);
            if (text == "") bubbles.Remove(line.playerId); else bubbles[line.playerId] = (line.sequence, text, Time.unscaledTime + BubbleSeconds);
            Translate();
            if (!lobbyPage || page != lobbyPage) return;
            Fresh();
            if (showsRoom && seats) seats.Speak(line.playerId, motion);
        }

        /// <summary>Draws what can change anew, and does what the room's new state asks for.</summary>
        private protected void Fresh()
        {
            if (!lobbyPage || page != lobbyPage) return;
            if (showsRoom && Room == null) { RoomChanged(); return; }
            var old = live;
            live = UiKit.Stretch("Live", page);
            live.SetSiblingIndex(old ? old.GetSiblingIndex() : live.GetSiblingIndex());
            if (old) UnityEngine.Object.Destroy(old.gameObject);
            if (!showsRoom) { DrawList(); return; }
            if (looked != null && !Stays) CallOff();
            try
            {
                DrawRoom();
                roomViewFailed = false;
            }
            catch (Exception error)
            {
                // A bad seat or picture must not break the socket's message pump or strand a player in an empty room.
                if (!roomViewFailed) Debug.LogWarning($"Room display failed ({Room.gameplay}, {Room.phase}): {error}");
                roomViewFailed = true;
                CallOff();
                int index = live.GetSiblingIndex();
                live.gameObject.SetActive(false);
                UnityEngine.Object.Destroy(live.gameObject);
                live = UiKit.Stretch("RoomRecovery", page);
                live.SetSiblingIndex(index);
                UiKit.Label("房间显示异常，请重试或退出房间。", live, UiKit.Center, new Vector2(0, 55), new Vector2(940, 76),
                    34, TextAnchor.MiddleCenter, Color.white).Fitted();
                UiKit.Push(live, "重试", UiKit.Center, new Vector2(-144, -55), new Vector2(260, 80), UiKit.Look.Main, 32, Fresh);
                UiKit.Push(live, "退出房间", UiKit.Center, new Vector2(144, -55), new Vector2(260, 80), UiKit.Look.Second, 32, () => LeaveRooms(null));
                return;
            }
            if (Room.phase != "open")
            {
                votedOn = null;
                // Who waits keeps what he has open: the question whether to leave, and the windows of the bar below, which are not the room's.
                if (!lobby.Waiting) Close();
                return;
            }

            string track = $"{Room.trackId}/{Room.randomTrackCode}";
            if (trackThere != null && trackThere != track)
            {
                if (Host) startAfter = Time.unscaledTime + StartPause;
                TrackChanged();
            }
            trackThere = track;

            var vote = Room.kickVote;
            bool mine = vote != null && vote.eligibleIds.Contains(lobby.PlayerId) && !vote.yesIds.Contains(lobby.PlayerId) && !vote.noIds.Contains(lobby.PlayerId);
            if (votedOn != null && (!mine || vote.voteId != votedOn)) { votedOn = null; Close(); }
            if (mine && votedOn == null)
            {
                votedOn = vote.voteId;
                CallOff();
                ShowVote(Room.members.FirstOrDefault(member => member.playerId == vote.targetId)?.name ?? "");
            }

            if (AutoReady && !readied && !Host && !working && Me != null)
            {
                readied = true;
                if (!Me.ready && !dialog) Primary();
            }
        }

        /// <summary>Every frame while the list or the room is up.</summary>
        void Tick()
        {
            if (page != lobbyPage) return;
            if (!showsRoom)
            {
                if (lobby.Connected && Time.unscaledTime >= nextList && !opening) LoadList(true);
                if (InTier) TickTier();
                TickList();
                return;
            }
            if (roomViewFailed || Room == null) return;
            bool gone = false;
            foreach (string player in bubbles.Keys.Where(player => bubbles[player].until <= Time.unscaledTime).ToArray()) gone |= bubbles.Remove(player);
            // The buttons change when the count may no longer be stopped, and when the host may start again.
            int now = (Counting ? 1 + (int)Math.Ceiling(CountLeft / 1000) : 0) * 2 + (Time.unscaledTime >= startAfter ? 1 : 0);
            if (gone || now != ticked) { ticked = now; Fresh(); }
            int figure = Counting ? 9 - (int)((CountdownMs - CountLeft) / 1000) : 10;
            if (figure < counted && figure is > 0 and <= 5) PageSounds.Play(PageSounds.Kind.countdown);
            counted = figure;
            TickRoom();
        }

        private protected virtual void TickList() { }

        // ---- commands

        /// <summary>One command at a time; a refusal is told.</summary>
        private protected async void Do(Func<Awaitable> work, Action done = null, string command = null)
        {
            if (working || lobby is not { Connected: true }) return;
            LobbyException refused = null;
            working = true;
            try
            {
                // Leaving must work even when the current snapshot cannot be displayed.
                if (command != "leave") Fresh();
                await work();
            }
            catch (LobbyException error) { refused = error; }
            finally { working = false; }
            Fresh();
            if (refused == null) { done?.Invoke(); return; }
            string text = command == "start" && refused.Message == "NOT_ENOUGH_PLAYERS" && RoomGames.Few(Room?.gameplay) is { } few ? few : Lobby.Tell(refused);
            if (command == "start" && startRules.Contains(refused.Message)) Warn("无法开始比赛", text);
            else if (command == "ready" && refused.Message == "ITEM_NOT_OWNED") Warn("无法准备", text);
            else Tell(text);
        }

        private protected void Send(string type, JObject fields = null, Action done = null) => Do(async () => await lobby.Command(type, fields), done, type);

        // ---- the list

        private protected async void LoadList(bool quiet = false)
        {
            int mine = ++asked;
            nextList = Time.unscaledTime + RefreshSeconds;
            if (!lobby.Connected || Room != null) return;
            if (InTier) { if (!quiet) EnterTier(); return; }
            try
            {
                var (rooms, total) = await lobby.List(mode.gameplay, listPage, RoomModes.Filters(mode, locks));
                if (mine != asked) return;
                bool same = quiet && lines != null && total == listTotal && lines.Select(Key).SequenceEqual(rooms.Select(Key));
                if (listPage > 0 && rooms.Length == 0) { listPage = Mathf.Max(0, (total + 9) / 10 - 1); LoadList(quiet); return; }
                (lines, listTotal) = (rooms, total);
                if (same) return;
            }
            catch (LobbyException refused)
            {
                if (mine != asked) return;
                lines ??= Array.Empty<RoomLine>();
                if (!quiet) Tell(Lobby.Tell(refused));
            }
            if (!showsRoom) Fresh();
        }

        static string Key(RoomLine room) => $"{room.roomId} {room.name} {room.trackId} {room.randomTrackCode} {room.count} {room.capacity} {room.locked} {room.gaming}";

        private protected RoomLine[] ShownLines => lines == null ? Array.Empty<RoomLine>() : RoomModes.Shown(mode, lines, locks, boxes).ToArray();
        private protected string ListNote => !lobby.Connected ? "正在连接房间服务…" : lines == null ? "正在读取房间…"
            : listTotal > 0 && lines.Length > 0 ? "当前筛选条件下没有房间，可以调整筛选或翻页查看" : "暂无房间，点击「创建房间」邀请其他玩家吧";
        private protected int ListPages => Mathf.Max(1, (listTotal + 9) / 10);

        private protected void Choose(RoomMode next)
        {
            if (TierBlocked) return;
            if (next.id == "city") { OpenCity(false); return; }
            if (next.id == "battle") { LeaveRooms(() => { home(); OpenBattle(); }); return; }
            if (next.elsewhere) { NotYet(next.title); return; }
            if (!RoomModes.Open(next)) { ShowMode(next.gameplay); return; }
            if (mode != next) (mode, listPage, lines) = (next, 0, null);
            ShowRooms();
        }

        private protected void ChooseTab(string tab)
        {
            if (tab != mode.tab && !TierBlocked) Choose(RoomModes.All.First(one => one.tab == tab));
        }

        private protected void ChooseLocks(string next)
        {
            if (locks == next) return;
            (locks, listPage, lines) = (next, 0, null);
            LoadList();
            Fresh();
        }

        private protected void Turn(int by)
        {
            int next = Mathf.Clamp(listPage + by, 0, ListPages - 1);
            if (next == listPage) return;
            (listPage, lines) = (next, null);
            LoadList();
            Fresh();
        }

        private protected void Join(RoomLine room, RoomInvite invite = null)
        {
            if (!RoomModes.Playable(room.gameplay)) { NotYet(RoomModes.All.FirstOrDefault(one => one.gameplay == room.gameplay)?.title ?? room.gameplay); return; }
            void Enter(string password)
            {
                if (invite != null && talks?.Current(invite) != true) { Tell(Lobby.Tell("INVITE_EXPIRED")); return; }
                Do(async () => await lobby.Join(room.roomId, password, invite?.from));
            }
            if (room.locked) AskPassword(Enter);
            else Enter("");
        }

        private protected void QuickStart()
        {
            if (RoomModes.Free(ShownLines) is { } room) Join(room); else CreateRoom();
        }

        private protected void CreateRoom()
        {
            if (!lobby.Connected || working) return;
            if (!mode.Playable) { NotYet(mode.title); return; }
            string name = server.Me.account.nickname + "的房间";
            ShowForm("创建房间", mode.channels[0], name.Length > 18 ? name[..18] : name, "", (channel, title, capacity, password) =>
                
            {
                var form = RoomGames.Form(mode.gameplay);
                (form["channelName"], form["name"], form["capacity"], form["password"]) = (channel, title, capacity, password);
                Do(async () => await lobby.Create(form));
            });
        }

        // ---- the room

        private protected bool Counting => Room is { phase: "open", autoStartAt: not null };
        /// <summary>Milliseconds until the race starts by itself.</summary>
        private protected double CountLeft => Math.Clamp(Room.autoStartAt.Value - lobby.ServerNow, 0, CountdownMs);
        private protected bool CountLocked => Counting && CountdownMs - CountLeft >= LockedAfterMs;
        private protected bool MayStart => Free && Time.unscaledTime >= startAfter;
        private protected bool MayDress => Free && (Host ? !CountLocked : Me is { ready: false });
        private protected bool MayChooseTrack => Free && Host && !CountLocked && !RoomGames.TrackFixed(Room.gameplay);
        private protected bool MayChangeTeam => Free && Room.Team && (Host || Me is { ready: false });

        private protected virtual string RoomStatus => !lobby.Connected ? "连接已断开" : working ? "正在处理…" : Room.phase == "finished" ? "比赛结算中，请稍候" : Room.phase != "open" ? "比赛进行中，请稍候"
            : Counting ? $"自动开始倒数 {Math.Ceiling(CountLeft / 1000):0}" : Room.kickVote is { } vote ? $"移出投票 {vote.yesIds.Length}/{vote.eligibleIds.Length / 2 + 1}" : RoomGames.Waiting(Room.gameplay) ?? "等待中";

        private protected static bool AutoReady
        {
            get => PlayerPrefs.GetInt(AutoReadyKey, 0) != 0;
            set { PlayerPrefs.SetInt(AutoReadyKey, value ? 1 : 0); PlayerPrefs.Save(); }
        }

        private protected void SwitchAutoReady()
        {
            AutoReady = !AutoReady;
            readied = true;
            Tell(AutoReady ? "自动准备已开启。" : "自动准备已关闭。");
            Fresh();
        }

        /// <summary>The big button: start for the host, ready or not for the others.</summary>
        private protected void Primary()
        {
            if (!Free || Me is not { } me) return;
            if (me.ready && !Host) { if (!CountLocked) Send("ready", new JObject { ["ready"] = false }); return; }
            if (Host ? !MayStart : me.changing) return;
            if (Room.trackId != null && Content.Track(Room.trackId) == null) { Warn(Host ? "无法开始比赛" : "无法准备", Host ? "这个客户端还没有这条赛道，请换一条赛道。" : "这个客户端还没有房主选择的赛道，请等房主换一条赛道。"); return; }
            if (Host) Send("start"); else Send("ready", new JObject { ["ready"] = true });
        }

        private protected void ChangeTeam() { if (MayChangeTeam) Send("team", new JObject { ["team"] = RoomGames.NextTeam(Room, Me) }); }
        private protected void SetSeat(int slot, bool closed) { if (Free && Host) Send("slot", new JObject { ["slot"] = slot, ["closed"] = closed }); }
        private protected void SetRandomTeam(bool on) { if (Free && Host) Send("random-team", new JObject { ["enabled"] = on }); }

        private protected void Kick(RoomMember member)
        {
            if (Free && Host) AskFirst("发起移出投票", $"对 {member.name} 发起移出投票？", () => Send("kick", new JObject { ["playerId"] = member.playerId }));
        }

        private protected void HandOver(RoomMember member)
        {
            if (Free && Host) AskFirst("移交房主", $"将房主移交给 {member.name}？", () => Send("transfer-host", new JObject { ["playerId"] = member.playerId }));
        }

        private protected void Vote(bool approve)
        {
            string id = votedOn;
            if (id != null && Room?.kickVote?.voteId == id) Send("kick-vote", new JObject { ["voteId"] = id, ["approve"] = approve });
        }

        private protected void ChangeSettings()
        {
            if (!Free || !Host || dialog) return;
            JObject now = null;
            Do(async () => now = await lobby.Command("get-room-settings"), () =>
            {
                string name = (string)now["name"], password = (string)now["password"];
                ShowForm("房间设定", null, name, password, (_, title, _, secret) =>
                {
                    if (title == name && secret == password) { Close(); return; }
                    startAfter = Time.unscaledTime + StartPause;
                    Send("room-settings", new JObject { ["name"] = title, ["password"] = secret }, () => { Close(); Tell("房间设置已更新。"); });
                });
            });
        }

        private protected async void Speak(string text)
        {
            text = text.Trim();
            if (text == "" || Room == null || !lobby.Connected) return;
            try { await lobby.Say(text); }
            catch (LobbyException refused) { Tell(Lobby.Tell(refused)); }
        }

        /// <summary>Opens a page where the driver changes something; the others see so meanwhile.</summary>
        private protected void Change(Action open)
        {
            if (Room == null || !multi) { open(); return; }
            if (!MayDress) { Tell(Me is { ready: true } ? "请先取消准备，再更换队伍或道具。" : "现在不能更换。"); return; }
            Send("changing", new JObject { ["changing"] = true }, () => { changing = true; open(); });
        }

        private protected void ChangeTrack() { if (MayChooseTrack) Change(OpenRoomTracks); }

        /// <summary>The track that was chosen for the room, by its id or as a lot.</summary>
        private protected void TakeTrack(string trackId, int? random) => Do(async () =>
        {
            if (random is { } code) await lobby.Command("random-track", new JObject { ["randomTrackCode"] = code });
            else await lobby.Command("track", new JObject { ["trackId"] = trackId });
        }, ShowRooms);
    }

    /// <summary>Calls every frame while its page is there.</summary>
    sealed class Ticking : MonoBehaviour
    {
        public Action tick;
        void Update() => tick();
    }
}
