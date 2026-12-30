using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.Networking;

namespace KartClient
{
    /// <summary>
    /// The lobby of the data service and, while the room races, its game server (server-go/GLOBAL_LOBBY.md; lobby-*.ts and race-host.ts of the
    /// web client). Room commands go to the server that has the room at the time.
    /// </summary>
    public sealed partial class Lobby : ILobby
    {
        const int ChatLines = 32;
        const double MeasureMs = 180000;
        /// <summary>The channels of this client's rooms: what the service wants to be told with them.</summary>
        public static readonly IReadOnlyDictionary<string, (string gameplay, string mode, int speed)> Channels = new Dictionary<string, (string, string, int)>
        {
            ["speedIndiCombine"] = ("ordinary", "individual", 7), ["speedTeamCombine"] = ("ordinary", "team", 7),
            ["speedIndiInfinit"] = ("ordinary", "individual", 4), ["speedTeamInfinit"] = ("ordinary", "team", 4),
            ["itemIndiCombine"] = ("item", "individual", 7), ["itemTeamCombine"] = ("item", "team", 7),
            ["bokbulbokSpeedIndi"] = ("rpSpeed", "individual", 7), ["bokbulbokItemNewItemIndi"] = ("rpItem", "individual", 7), ["flagTeam"] = ("flagTeam", "team", 7),
        };

        internal static void Register() => Parts.NewLobby = () => new Lobby();

        [DefaultExecutionOrder(-1000)]
        sealed class Pump : MonoBehaviour
        {
            public Lobby lobby;
            void Update() => lobby.Update();
            void OnDestroy() => lobby.Close();
        }

        RoomSocket lobby, node;
        bool nodeReady, goingHome;
        string origin, token, nickname, nodeRoom, cheat, said, missed, measuredFor;
        JToken held;
        RoomEquipment worn;
        RaceLink race;
        Pump pump;
        readonly HashSet<string> departed = new();
        Dictionary<string, int> latency = new();
        bool measuring;
        double nextMeasure;

        public bool Connected => lobby is { Open: true } && PlayerId != null;
        public string PlayerId { get; private set; }
        public RoomSnapshot Room { get; private set; }
        public bool Waiting => Room?.race is { } run && (run.raceId == missed || WaitReason(Room) != null);
        public double ServerNow => node != null && nodeReady ? node.ServerNow : lobby?.ServerNow ?? 0;
        public event Action Changed;
        public event Action<ChatLine> Chat;
        public event Action<string, bool> Said;
        public event Action<IRaceLink> RaceStarting;

        RoomSocket Current => node is { Open: true } ? node : lobby;

        // ---- in and out

        public async Awaitable Open(string address, string token, string nickname, RoomEquipment equipment)
        {
            Close();
            if (await KartBase.Updates.Newer()) throw new LobbyException("CLIENT_UPDATE_REQUIRED");
            origin = OriginOf(address);
            (this.token, this.nickname, worn) = (token, nickname, equipment);
            if (pump == null)
            {
                pump = new GameObject("Lobby").AddComponent<Pump>();
                pump.lobby = this;
                UnityEngine.Object.DontDestroyOnLoad(pump.gameObject);
            }
            var socket = lobby = Listen(new RoomSocket());
            for (bool repaired = false; ; repaired = true)
            {
                try
                {
                    var ticket = await Http(origin + "/multiplayer/lobby/ticket", "{}");
                    if (socket != lobby) throw new LobbyException("Connection closed");
                    var welcome = await socket.Connect(origin, "/multiplayer/lobby/ws", Hello((string)ticket["ticket"]));
                    if (socket != lobby) throw new LobbyException("Connection closed");
                    PlayerId = (string)welcome["playerId"];
                    break;
                }
                catch (LobbyException refused) when (refused.Message == "ITEM_NOT_OWNED" && !repaired && socket == lobby)
                {
                    socket.Close();
                    socket = lobby = Listen(new RoomSocket());
                    await Repair();
                }
                catch (Exception)
                {
                    socket.Close();
                    if (socket == lobby) lobby = null;
                    throw;
                }
            }
            Application.runInBackground = true;  // a room and a race go on behind other windows
            nextMeasure = 0;
            Changed?.Invoke();
        }

        public void Close()
        {
            DropNode();
            lobby?.Close();
            lobby = null;
            PlayerId = null;
            latency.Clear();
            departed.Clear();
            Gone(null);
        }

        RoomSocket Listen(RoomSocket socket)
        {
            socket.Message += message => Heard(message, socket);
            socket.Frame += frame => { if (socket == node) race?.Hear(frame); };
            socket.Lost += () => Lost(socket);
            return socket;
        }

        JObject Hello(string ticket) => new() { ["name"] = nickname, ["initial"] = "", ["equipment"] = Equipment.Json(worn), ["ticket"] = ticket };

        internal static string OriginOf(string address)
        {
            string origin = new Uri(address).GetLeftPart(UriPartial.Authority);
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            var arguments = Environment.GetCommandLineArgs();
            int at = Array.IndexOf(arguments, "-dev-lobby");
            if (at >= 0) return arguments[at + 1];
#endif
            return origin;
        }

        async Awaitable<JObject> Http(string url, string body = null, int seconds = 15, bool own = true)
        {
            using var request = new UnityWebRequest(url, body == null ? "GET" : "POST") { downloadHandler = new DownloadHandlerBuffer(), timeout = seconds, redirectLimit = 0 };
            if (body != null)
            {
                request.uploadHandler = new UploadHandlerRaw(System.Text.Encoding.UTF8.GetBytes(body));
                request.SetRequestHeader("Content-Type", "application/json");
            }
            if (own) request.SetRequestHeader("Authorization", "Bearer " + token);
            await request.SendWebRequest();
            JObject answer = null;
            try { answer = JObject.Parse(request.downloadHandler.text ?? ""); }
            catch (JsonException) { }
            if (request.result == UnityWebRequest.Result.Success && answer != null) return answer;
            throw new LobbyException((string)answer?["error"] ?? (request.responseCode == 0 ? "NETWORK_ERROR" : request.responseCode == 401 ? "LOGIN_REQUIRED" : "DATA_SERVICE_UNAVAILABLE"), answer);
        }

        /// <summary>Something worn has run out: the profile, read again, has starter gear in its place.</summary>
        async Awaitable Repair() => worn = Equipment.Of(await Http(origin + "/api/account/profile"));

        // ---- commands

        async Awaitable<JObject> Ask(JObject message)
        {
            var socket = Current;
            if (socket == null) throw new LobbyException("Not connected");
            try { return await socket.Request(message); }
            catch (LobbyException late) when (late.Message == "Request timeout")
            {
                socket.End();  // what became of the command is unknown
                throw;
            }
        }

        /// <summary>A command that carries what the player wears; sent once more when some of that had run out.</summary>
        async Awaitable<JObject> AskWearing(JObject message)
        {
            message["equipment"] = Equipment.Json(worn);
            try { return await Ask(message); }
            catch (LobbyException refused) when (refused.Message == "ITEM_NOT_OWNED") { }
            await Repair();
            message["equipment"] = Equipment.Json(worn);
            if (Room != null) message["revision"] = Room.revision;
            return await Ask(message);
        }

        public async Awaitable<(RoomLine[] rooms, int total)> List(string gameplay, int page, JObject filters = null)
        {
            var message = filters == null ? new JObject() : new JObject(filters);
            message["type"] = gameplay == "ordinary" ? "list-ordinary" : "list-gameplay";
            if (gameplay != "ordinary") message["gameplay"] = gameplay;
            message["page"] = page;
            if (lobby == null) throw new LobbyException("Not connected");
            var answer = await lobby.Request(message);
            return (answer["rooms"].Select(LobbyRead.Line).ToArray(), (int)answer["total"]);
        }

        public async Awaitable Create(JObject form)
        {
            var message = new JObject(form) { ["type"] = "create", ["speedVersion"] = "国服" };
            if (Channels.TryGetValue((string)form["channelName"] ?? "", out var channel))
            {
                message["gameplay"] ??= channel.gameplay;
                (message["mode"], message["speed"]) = (channel.mode, channel.speed);
            }
            message["password"] ??= "";
            await AskWearing(message);
        }

        public async Awaitable Join(string roomId, string password, string invitedBy = null)
        {
            while (forsaking > 0) await Awaitable.NextFrameAsync();  // its late "left" would end the new stay
            departed.Remove(roomId);
            var request = new JObject { ["type"] = "join", ["roomId"] = roomId, ["password"] = password ?? "" };
            if (!string.IsNullOrEmpty(invitedBy)) request["invitedBy"] = invitedBy;
            await AskWearing(request);
        }

        JObject OfRoom(string type, JObject fields = null)
        {
            if (Room == null) throw new LobbyException("NOT_IN_ROOM");
            return new JObject(fields ?? new JObject()) { ["type"] = type, ["roomId"] = Room.roomId, ["revision"] = Room.revision };
        }

        public async Awaitable<JObject> Tier(string type, int? season = null) =>
            season is { } id ? await AskWearing(new JObject { ["type"] = type, ["season"] = id }) : await Ask(new JObject { ["type"] = type });

        string leaving;

        public async Awaitable Leave()
        {
            if (Room == null) return;
            string roomId = leaving = Room.roomId;
            bool racing = Current != lobby;
            try { await Ask(OfRoom("leave")); }
            catch (LobbyException) when (racing && lobby != null && Room?.roomId == roomId)
            {
                // The last racer's leaving ends the race: the room may be back on the lobby, this player in it, before the game server has answered.
                await lobby.Request(new JObject { ["type"] = "leave", ["roomId"] = roomId });
            }
            finally { leaving = null; }
        }

        public async Awaitable<JObject> Command(string type, JObject fields = null)
        {
            var message = OfRoom(type, fields);
            try { return await Ask(message); }
            catch (LobbyException refused) when (refused.Message == "ITEM_NOT_OWNED")
            {
                refused.Body["command"] = type;
                if (type == "ready" && Room is { phase: "open" })
                {
                    await Repair();
                    if (Room != null) await Ask(OfRoom("equipment", new JObject { ["equipment"] = Equipment.Json(worn) }));
                }
                throw;
            }
        }

        public async Awaitable Say(string text)
        {
            if (race is { Ended: false } && Room.phase != "open") await race.Say(text);
            else await Ask(OfRoom("chat", new JObject { ["text"] = text }));
        }

        public async Awaitable Wear(RoomEquipment equipment)
        {
            worn = equipment;
            if (Room is { phase: "open" }) await AskWearing(OfRoom("equipment"));
        }

        // ---- what the servers say

        void Update()
        {
            lobby?.Pump();
            node?.Pump();
            if (!Connected || node != null || measuring) return;
            if (Room?.roomId is { } room && room != measuredFor) nextMeasure = 0;  // the next race starts on fresh round trips
            measuredFor = Room?.roomId;
            if (RoomSocket.Now >= nextMeasure) Measure();
        }

        void Heard(JObject message, RoomSocket from)
        {
            bool home = from == lobby;
            if (!home && from != node) return;
            switch ((string)message["type"])
            {
                case "room":
                    if (home) Take(message["room"], true);
                    else if (!nodeReady) held = message["room"];
                    else if ((string)message["room"]["phase"] != "open") Take(message["room"], false);  // open again: on its way home, the lobby will tell
                    break;
                case "chat":
                case "race-chat":
                    Hear(message);
                    break;
                case "left":
                    Left(message, home);
                    break;
                case "race-host" when home:
                    EnterRace(message);
                    break;
                case "room-home" when !home:
                    goingHome = true;
                    break;
                case "error" when (string)message["code"] == "CHEAT_DETECTED":
                    cheat = Cheated((string)message["check"]);
                    break;
                case "latency-probe":
                    Answer(from, message);
                    break;
                default:
                    if (!home) race?.Hear(message);
                    break;
            }
        }

        static async void Answer(RoomSocket from, JObject probe)
        {
            try { await from.Request(new JObject { ["type"] = "latency-reply", ["roomId"] = probe["roomId"], ["raceId"] = probe["raceId"], ["nonce"] = probe["nonce"] }); }
            catch (LobbyException) { }  // the race is over
        }

        /// <summary>Why this player waits in a room that races (roomWaitReason), null when he does not.</summary>
        string WaitReason(RoomSnapshot room)
        {
            if (room.race is not { } run || room.phase == "open") return null;
            if (run.roster.All(member => member.playerId != PlayerId)) return "late";
            // Before the start it is as usual that somebody has not loaded.
            if (room.phase != "loading" && !run.loadedIds.Contains(PlayerId)) return "dropped";
            return run.returnedIds.Contains(PlayerId) ? "returned" : null;
        }

        /// <summary>This client cannot load the race: he waits in the room at once, before the service says so.</summary>
        internal void Miss(RaceLink link)
        {
            if (link != race) return;
            missed = link.RaceId;
            End(null);
        }

        void Take(JToken from, bool home)
        {
            var next = LobbyRead.Room(from);
            if (home && next.roomId == nodeRoom) DropNode();
            if (next.members.All(member => member.playerId != PlayerId) || departed.Contains(next.roomId) || leaving == next.roomId
                || Room != null && (Room.roomId != next.roomId || next.revision <= Room.revision)) return;
            var run = next.race;
            if (Room == null || Room.race?.raceId != run?.raceId) said = null;
            Room = next;
            string wait = WaitReason(next);
            string words = wait == "late" ? "房间正在比赛中，本局结束后即可准备。"
                : wait == "dropped" ? "你未能完成加载，已退出本局比赛；其他玩家继续比赛，本局结束后即可准备。"
                : wait == "returned" ? "已返回原房间，等待其他玩家结束结算；全部返回后可重新准备。"
                : next.phase == "countdown" ? "已加载玩家等待统一起跑；超时玩家已按掉线处理。"
                : next.phase == "open" && next.raceError != null ? Tell(next.raceError) : null;
            bool trouble = wait == "dropped" || next.phase == "open" && next.raceError != null;

            bool told = false;
            if (race != null && (run?.raceId != race.RaceId || wait != null))
            {
                told = trouble;
                End(trouble ? words : null);
            }
            if (race == null && next is { phase: "loading", race: not null } && !Waiting)
            {
                race = new RaceLink(this, node, PlayerId, next);
                RaceStarting?.Invoke(race);
            }
            else race?.Take(next);
            if (words != said && words != null && !told) Said?.Invoke(words, trouble);
            said = words;
            Changed?.Invoke();
        }

        void Hear(JObject message)
        {
            if (Room == null || (string)message["roomId"] != Room.roomId) return;
            var line = LobbyRead.Chat(message["message"]);
            bool racing = (string)message["type"] == "race-chat";
            if (racing && (string)message["raceId"] != Room.race?.raceId) return;
            var lines = racing ? Room.race.chat : Room.chat;
            if (lines.Length > 0 && lines[^1].sequence >= line.sequence) return;
            lines = lines.Append(line).Skip(Math.Max(0, lines.Length + 1 - ChatLines)).ToArray();
            if (racing) Room.race.chat = lines; else Room.chat = lines;
            Chat?.Invoke(line);
            race?.Hear(line);
        }

        void Left(JObject message, bool home)
        {
            string roomId = (string)message["roomId"];
            if (roomId == nodeRoom)
            {
                DropNode();
                if (!home) Forsake(roomId);
            }
            if (Room?.roomId != roomId) return;
            departed.Add(roomId);
            string code = (string)message["code"];
            if (message["tierSeason"] != null || code == "ROOM_IDLE_TIMEOUT") Gone(string.IsNullOrEmpty(code) ? null : Tell(code));
            else if (message["requestId"] != null) { Gone(null); Said?.Invoke("已返回多人大厅。", false); }
            else Gone("你已被移出房间。");
        }

        int forsaking;

        /// <summary>Out of the room on the lobby too, after its game server.</summary>
        async void Forsake(string roomId)
        {
            forsaking++;
            try { await lobby.Request(new JObject { ["type"] = "leave", ["roomId"] = roomId }); }
            catch (LobbyException) { }  // the lobby may know already
            finally { forsaking--; }
        }

        /// <summary>No room any more. The reason goes to the race, if there is one, else to the player.</summary>
        void Gone(string reason)
        {
            bool racing = race != null, inside = Room != null;
            Room = null;
            End(reason);
            if (!racing && reason != null) Said?.Invoke(reason, true);
            if (inside || reason != null) Changed?.Invoke();
        }

        void End(string reason)
        {
            var ended = race;
            race = null;
            ended?.End(reason);
        }

        void Lost(RoomSocket socket)
        {
            if (socket == lobby)
            {
                bool inside = PlayerId != null;
                DropNode();
                lobby = null;
                PlayerId = null;
                if (inside) Gone(cheat ?? Disconnected);
                cheat = null;
            }
            else if (socket == node)
            {
                string roomId = nodeRoom;
                bool home = goingHome;
                DropNode();
                if (home) return;
                Forsake(roomId);
                departed.Add(roomId);
                Gone(cheat ?? "与比赛服务器的连接已断开，已退出本局比赛并回到多人大厅。");
                cheat = null;
            }
        }

        // ---- the race's own server

        async void EnterRace(JObject host)
        {
            string roomId = (string)host["roomId"], name = (string)host["name"];
            if (Room?.roomId != roomId) return;
            DropNode();
            var socket = node = Listen(new RoomSocket());
            nodeRoom = roomId;
            Said?.Invoke($"正在连接比赛服务器「{name}」…", false);
            try
            {
                string at = (string)host["origin"] ?? origin;
                if (origin.StartsWith("https:") && !at.StartsWith("https:")) throw new LobbyException("WebSocket connection failed");
                var welcome = await socket.Connect(at, "/multiplayer/ws", Hello((string)host["ticket"]));
                if (socket != node) return;
                if ((string)welcome["playerId"] != PlayerId) throw new LobbyException("比赛服务器身份未确认");
            }
            catch (Exception error)
            {
                if (socket != node) return;
                DropNode();
                Said?.Invoke($"无法连接比赛服务器「{name}」：{Tell(error)}。本局无法参加，其他玩家比赛结束后房间会恢复。", true);
                return;
            }
            // Only now is the server's clock known, which the times in its snapshots are told in.
            nodeReady = true;
            if (held != null && (string)held["phase"] != "open") Take(held, false);
            held = null;
            Said?.Invoke($"比赛服务器：{name}", false);
        }

        void DropNode()
        {
            var socket = node;
            node = null;
            nodeRoom = null;
            nodeReady = goingHome = false;
            held = null;
            socket?.Close();
        }

        // ---- how far the game servers are, for the lobby's choice

        async void Measure()
        {
            measuring = true;
            var socket = lobby;
            try
            {
                var servers = ((await Http(origin + "/multiplayer/game-servers"))["servers"] as JArray ?? new JArray()).Take(64).ToArray();
                latency = servers.Select(server => (string)server["nodeId"]).Where(latency.ContainsKey).ToDictionary(id => id, id => latency[id]);
                foreach (var server in servers)
                {
                    string id = (string)server["nodeId"], at = (string)server["origin"] ?? origin;
                    double best = double.MaxValue;
                    if (origin.StartsWith("https:") && !at.StartsWith("https:")) continue;  // EnterRace refuses it, too
                    for (int i = 0; i < 2; i++)
                    {
                        double begun = RoomSocket.Now;
                        try { await Http(at + "/multiplayer/healthz", seconds: 3, own: false); }
                        catch (LobbyException) { continue; }
                        best = Math.Min(best, RoomSocket.Now - begun);
                    }
                    if (socket != lobby) break;
                    int? before = latency.TryGetValue(id, out int known) ? known : null, after = best == double.MaxValue ? null : (int)Math.Min(Math.Round(best), 60000);
                    if (before == after) continue;
                    if (after is { } ms) latency[id] = ms; else latency.Remove(id);
                    await socket.Request(new JObject { ["type"] = "node-latency", ["latency"] = JObject.FromObject(latency) });
                }
            }
            catch (LobbyException) { }  // no list, no report: the lobby then chooses without
            finally
            {
                measuring = false;
                nextMeasure = RoomSocket.Now + MeasureMs;
            }
        }
    }
}
