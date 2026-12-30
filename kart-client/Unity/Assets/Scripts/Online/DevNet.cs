#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// Development builds only: the network parts against a test server, with new accounts and no pictures, then quits (0: all well).
    /// -dev-net "address part part …". Parts: invite, lobby, team, race, item, lost, and bot, which races in a room named -dev-room with server-go/test/lobby-bot.mjs.
    /// </summary>
    static class DevNet
    {
        sealed class Driver
        {
            public string name;
            public Server server;
            public readonly Lobby lobby = new();
            public readonly List<string> said = new(), chat = new(), raceChat = new(), over = new();
            public readonly List<MotionFrame> frames = new();
            public readonly List<JObject> items = new(), gauges = new();
            public IRaceLink race;
            public int races;
        }

        static string Value(string name)
        {
            var arguments = Environment.GetCommandLineArgs();
            int at = Array.IndexOf(arguments, name);
            return at >= 0 && at + 1 < arguments.Length ? arguments[at + 1] : null;
        }

        internal static async void Run()
        {
            if (Value("-dev-net") is not { } how) return;
            Server.Place = $"dev{System.Diagnostics.Process.GetCurrentProcess().Id}";
            Application.runInBackground = true;
            var parts = how.Split(' ');
            int code = 0;
            try
            {
                foreach (string part in parts.Skip(1))
                {
                    Log($"---- {part}");
                    await (part switch
                    {
                        "invite" => Invite(parts[0]), "lobby" => InLobby(parts[0]), "team" => Teams(parts[0]), "race" => Race(parts[0], false), "item" => Race(parts[0], true),
                        "lost" => LostRace(parts[0]), "close" => Closed(parts[0]), "bot" => WithBot(parts[0]), _ => throw new Exception("Dev net: no part " + part),
                    });
                }
                Log("all well");
            }
            catch (Exception error) { Debug.LogException(error); Log("FAILED: " + error.Message); code = 1; }
            DevOnline.Forget();
            await Awaitable.WaitForSecondsAsync(0.5f);
            Application.Quit(code);
        }

        static void Log(string text) => Debug.LogFormat(LogType.Log, LogOption.NoStacktrace, null, "Dev net: {0}", text);

        static void Check(bool met, string what)
        {
            if (!met) throw new Exception("not so: " + what);
            Log("ok " + what);
        }

        static async Awaitable Until(Func<bool> met, string what, float seconds = 20)
        {
            for (float end = Time.realtimeSinceStartup + seconds; !met();)
            {
                if (Time.realtimeSinceStartup > end) throw new Exception("waited in vain for " + what);
                await Awaitable.NextFrameAsync();
            }
            Log("ok " + what);
        }

        static async Awaitable Refused(string code, Awaitable call)
        {
            try { await call; }
            catch (LobbyException refused) when (refused.Message == code) { Log($"ok refused with {code}: {Lobby.Tell(refused)}"); return; }
            throw new Exception("not refused with " + code);
        }

        static Awaitable Refused<T>(string code, Awaitable<T> call)
        {
            async Awaitable Drop() => await call;
            return Refused(code, Drop());
        }

        static async Awaitable<Driver> New(string address)
        {
            string name = "n" + Guid.NewGuid().ToString("N").Substring(0, 11);
            var driver = new Driver { name = name, server = new Server() };
            await driver.server.DevGo(address).Enter(name, Guid.NewGuid().ToString("N"), name);
            await driver.server.TakeStarter(2, 6, 4);
            await driver.server.LoadOwned();
            var lobby = driver.lobby;
            lobby.Said += (text, trouble) => { driver.said.Add(text); Log($"   {name} is told{(trouble ? " (trouble)" : "")}: {text}"); };
            lobby.Chat += line => driver.chat.Add(line.text);
            lobby.RaceStarting += link =>
            {
                driver.race = link;
                driver.races++;
                driver.over.Clear();
                driver.frames.Clear();
                link.Motion += frame => driver.frames.Add(frame);
                link.Item += message => driver.items.Add(message);
                link.TeamGauge += message => driver.gauges.Add(message);
                link.Chat += line => driver.raceChat.Add(line.text);
                link.Over += reason => { driver.over.Add(reason); Log($"   {name}'s race is over: {reason ?? "all well"}"); };
            };
            await Open(driver);
            return driver;
        }

        static async Awaitable Open(Driver driver)
        {
            float begun = Time.realtimeSinceStartup;
            await driver.lobby.Open(driver.server.Address, driver.server.Token, driver.server.Me.account.nickname, driver.server.Worn);
            Check(driver.lobby.Connected && driver.lobby.PlayerId != null, $"{driver.name} in the lobby after {Time.realtimeSinceStartup - begun:0.00} s");
        }

        static JObject Form(string channel, int capacity = 8, string password = "") =>
            new() { ["name"] = "net" + Guid.NewGuid().ToString("N").Substring(0, 8), ["channelName"] = channel, ["capacity"] = capacity, ["password"] = password };

        static Awaitable Same(Driver a, Driver b) => Until(() => a.lobby.Room.revision == b.lobby.Room.revision, "both know the same room");
        static RoomMember Own(Driver driver) => driver.lobby.Room.members.First(member => member.playerId == driver.lobby.PlayerId);
        static object Hidden(object of, string field) => of.GetType().GetField(field, BindingFlags.Instance | BindingFlags.NonPublic)?.GetValue(of);

        static async Awaitable Invite(string address)
        {
            var a = await New(address);
            var b = await New(address);
            var talks = new Messenger(b.server);
            try
            {
                await a.server.Talk("friends/request", ("nickname", b.name));
                var sender = (await a.server.Talks()).me.accountId;
                await b.server.Talk("friends/respond", ("accountId", sender), ("accept", true));
                await Until(() => { talks.Pump(); return talks.Online && talks.Friend(sender) != null; }, "friends connected");

                await a.lobby.Create(Form("speedIndiCombine", 2, "together"));
                var room = a.lobby.Room;
                await a.server.Talk("room-invite", ("accountId", talks.State.me.accountId), ("roomId", room.roomId));
                await Until(() => { talks.Pump(); return talks.HasInvite; }, "invite pushed");
                var invite = talks.NextInvite();
                Check(invite.from == sender && invite.nickname == a.name && invite.roomId == room.roomId &&
                    invite.roomName == room.name && invite.gameplay == room.gameplay && invite.locked && !talks.HasInvite, "one invitation to the locked room");
                await Refused("INVALID_PASSWORD", b.lobby.Join(invite.roomId, "", invite.from));
                await b.lobby.Join(invite.roomId, "together", invite.from);
                await Until(() => a.lobby.Room.members.Length == 2, "both racers in the room");
                await Same(a, b);
                Check(b.lobby.Room.roomId == room.roomId, "joined the invited room");
            }
            finally { talks.Stop(); a.lobby.Close(); b.lobby.Close(); }
        }

        static async Awaitable InLobby(string address)
        {
            Driver a = await New(address), b = await New(address), c = await New(address);
            Check(a.lobby.PlayerId != b.lobby.PlayerId, "two players");
            double apart = Math.Abs(a.lobby.ServerNow - b.lobby.ServerNow);
            Check(apart < 20 && a.lobby.ServerNow > 0, $"one clock for both ({apart:0.0} ms apart)");
            var form = Form("speedIndiCombine", 2, "geheim");
            await a.lobby.Create(form);
            var room = a.lobby.Room;
            Check(room != null && room.locked && room.hostId == a.lobby.PlayerId && room.members[0].equipment.systemKart == "practiceKart" && room.capacity == 2, $"a locked room on {room?.trackId ?? "random " + room?.randomTrackCode}");
            RoomLine line = null;
            for (int page = 0, total = 1; line == null && page * 10 < total; page++)
            {
                var (rooms, all) = await b.lobby.List("ordinary", page);
                total = all;
                line = rooms.FirstOrDefault(one => one.roomId == room.roomId);
            }
            Check(line is { locked: true, gaming: false, count: 1 } && line.name == (string)form["name"], "the room in the list");
            foreach (var (filter, value, there) in new[] { ("privacy", "locked", true), ("privacy", "open", false), ("channelName", room.channelName, true), ("channelName", "itemTeamCombine", false) })
            {
                bool found = false;
                for (int page = 0, total = 1; !found && page * 10 < total; page++)
                {
                    var (rooms, all) = await b.lobby.List("ordinary", page, new JObject { [filter] = value });
                    total = all;
                    found = rooms.Any(one => one.roomId == room.roomId);
                }
                Check(found == there, $"{filter} {value}: {(there ? "" : "not ")}in the list");
            }
            await Refused("INVALID_PRIVACY", b.lobby.List("ordinary", 0, new JObject { ["privacy"] = "oops" }));
            await Refused("INVALID_PASSWORD", b.lobby.Join(room.roomId, "falsch"));
            await b.lobby.Join(room.roomId, "geheim");
            Check(b.lobby.Room?.members.Length == 2, "in with the password");
            await Until(() => a.lobby.Room.members.Length == 2, "the host sees the guest");
            await Refused("ROOM_FULL", c.lobby.Join(room.roomId, "geheim"));
            await Refused("ROOM_NOT_FOUND", c.lobby.Join(Guid.NewGuid().ToString(), ""));

            for (int i = 0; i < 3; i++) { await a.lobby.Say("你好 " + i); await b.lobby.Say("hallo " + i); }
            await Until(() => a.chat.Count >= 6 && b.chat.Count >= 6, "chat");
            Check(string.Join("|", a.chat) == "你好 0|hallo 0|你好 1|hallo 1|你好 2|hallo 2" && a.chat.SequenceEqual(b.chat) && a.lobby.Room.chat.Length == 6, "each line once and in order");

            await b.lobby.Command("ready", new JObject { ["ready"] = true });
            await Until(() => a.lobby.Room.members.Any(member => member.ready), "the guest is ready");
            await Refused("HOST_REQUIRED", b.lobby.Command("start"));
            await b.lobby.Command("ready", new JObject { ["ready"] = false });
            await Same(a, b);
            await Refused("PLAYERS_NOT_READY", a.lobby.Command("start"));
            await a.lobby.Command("track", new JObject { ["trackId"] = "village_R01" });
            await Until(() => b.lobby.Room.trackId == "village_R01", "another track");
            await a.lobby.Command("random-track", new JObject { ["randomTrackCode"] = 30 });
            await Until(() => b.lobby.Room.randomTrackCode == 30 && b.lobby.Room.trackId == null, "a random track");
            await b.lobby.Command("changing", new JObject { ["changing"] = true });
            await Until(() => a.lobby.Room.members.Any(member => member.changing), "the guest is changing");
            await b.lobby.Command("changing", new JObject { ["changing"] = false });
            await Same(a, b);
            var settings = await a.lobby.Command("get-room-settings");
            Check((string)settings["password"] == "geheim", "the host reads the password");
            await a.lobby.Command("room-settings", new JObject { ["name"] = "anders", ["password"] = "" });
            await Until(() => b.lobby.Room.name == "anders" && !b.lobby.Room.locked, "a new name and no password");
            var worn = b.server.Worn;
            worn.itemIds[70] = 9999;
            await b.lobby.Wear(worn);
            Check(Own(b).equipment.itemIds[70] == 4, "what is not owned is put right from the profile");
            await Same(a, b);

            await a.lobby.Command("transfer-host", new JObject { ["playerId"] = b.lobby.PlayerId });
            await Until(() => b.lobby.Room.hostId == b.lobby.PlayerId, "a new host");
            await b.lobby.Command("kick", new JObject { ["playerId"] = a.lobby.PlayerId });
            await Until(() => a.lobby.Room == null && a.said.Contains("你已被移出房间。"), "thrown out");
            Check(a.lobby.Connected, "still in the lobby");
            await a.lobby.Join(room.roomId, "");
            await Until(() => b.lobby.Room.members.Length == 2, "and in again");
            await b.lobby.Leave();
            await Until(() => b.lobby.Room == null && a.lobby.Room.hostId == a.lobby.PlayerId, "the host left, the guest is the host");
            await a.lobby.Leave();
            Check(a.lobby.Room == null && a.said.Last() == "已返回多人大厅。", "back in the lobby");
            await Refused("ROOM_NOT_FOUND", c.lobby.Join(room.roomId, ""));

            float begun = Time.realtimeSinceStartup;
            await Until(() => ((Dictionary<string, int>)Hidden(a.lobby, "latency")).Count > 0, "the game servers are measured: " + string.Join(", ", ((Dictionary<string, int>)Hidden(a.lobby, "latency")).Select(one => $"{one.Key} {one.Value} ms")));
            await a.lobby.Create(Form("itemTeamCombine"));
            Check(a.lobby.Room is { Items: true, Team: true, speed: 7 }, "an item team room");
            Cut(a, "lobby");
            await Until(() => !a.lobby.Connected && a.lobby.Room == null && a.said.Last().StartsWith("联机服务已断开"), "the lobby is gone");
            await Refused("Not connected", a.lobby.Join(room.roomId, ""));
            await Open(a);
            foreach (var driver in new[] { a, b, c }) driver.lobby.Close();
            Check(!a.lobby.Connected, "closed");
        }

        /// <summary>As when the network goes: the socket ends without a word.</summary>
        static void Cut(Driver driver, string which) => ((System.Net.WebSockets.WebSocket)Hidden(Hidden(driver.lobby, which), "socket")).Abort();

        static async Awaitable Teams(string address)
        {
            Driver a = await New(address), b = await New(address);
            await a.lobby.Create(Form("speedTeamInfinit", 4));
            Check(a.lobby.Room is { Team: true, speed: 4 } && Own(a).team == 1, "a team room with infinite boosters");
            await b.lobby.Join(a.lobby.Room.roomId, "");
            Check(Own(b).team == 2, "the guest is in the other team");
            await b.lobby.Command("team", new JObject { ["team"] = 1 });
            await Until(() => a.lobby.Room.members.All(member => member.team == 1), "both in one team");
            await b.lobby.Command("ready", new JObject { ["ready"] = true });
            await Same(a, b);
            await Refused("TEAM_REQUIRED", a.lobby.Command("start"));
            await a.lobby.Command("slot", new JObject { ["slot"] = 5, ["closed"] = true });
            await Until(() => b.lobby.Room.closedSlots.Contains(5), "a closed seat");
            await a.lobby.Command("random-team", new JObject { ["enabled"] = true });
            await Until(() => b.lobby.Room.randomTeam, "teams by chance");
            b.lobby.Close();
            await Until(() => a.lobby.Room.members.Length == 1, "the guest is gone");
            a.lobby.Close();
        }

        // ---- a race

        static MotionFrame Standing(IRaceLink race, int number) => new()
        {
            tick = (uint)(long)race.ServerNow, position = new Vector3(race.Slot, 2, 0.5f), rotation = Quaternion.identity,
            parts = MotionPart.Presentation | MotionPart.Progress | MotionPart.Collision | MotionPart.Animation | MotionPart.Routing | MotionPart.Scale,
            collisionActive = true, collisionScaleX = 1, collisionScaleY = 1, visualScale = Vector3.one, landingSequence = number,
        };

        static int number;

        static async Awaitable Drive(Driver[] drivers, double untilMs)
        {
            long bucket = 0;
            while (drivers[0].race.ServerNow < drivers[0].race.Room.race.startAt + untilMs)
            {
                foreach (var driver in drivers) if (driver.race.Ended) return;
                long now = (long)(RoomSocket.Now / 64);
                if (now != bucket)
                {
                    bucket = now;
                    number++;
                    foreach (var driver in drivers) driver.race.Send(Standing(driver.race, number));
                }
                await Awaitable.NextFrameAsync();
            }
        }

        static async Awaitable<bool> Start(Driver a, Driver b)
        {
            int before = a.races;
            await b.lobby.Command("ready", new JObject { ["ready"] = true });
            await Same(a, b);
            await a.lobby.Command("start");
            await Until(() => a.races > before && b.races > before && a.race.RaceId == b.race.RaceId, "both begin to load");
            var run = a.race.Room.race;
            Check(a.race.Room.phase == "loading" && run.roster.Length == 2 && run.trackId != null && run.startSlots.Count == 2 && run.loadingDeadline > a.race.ServerNow, $"{run.trackId}, {(run.loadingDeadline - a.race.ServerNow) / 1000:0} s to load");
            return true;
        }

        static async Awaitable Race(string address, bool items)
        {
            Driver a = await New(address), b = await New(address);
            await a.lobby.Create(Form(items ? "itemTeamCombine" : "speedTeamCombine"));
            await b.lobby.Join(a.lobby.Room.roomId, "");
            for (int round = 1; round <= 2; round++)
            {
                Log($"round {round}");
                await Start(a, b);
                if (round == 2)
                {
                    System.Threading.Thread.Sleep(12000);
                    Log("the main thread stood still for 12 s, as when a phone loads");
                }
                await a.race.Loaded();
                await Until(() => b.race.Room.race.loadedIds.Length == 1, "one has loaded");
                await b.race.Loaded();
                await Until(() => a.race.Room.phase == "countdown" && b.race.Room.phase == "countdown" && a.race.Room.race.startAt != null, "the countdown");
                double left = a.race.Room.race.startAt.Value - a.race.ServerNow;
                Check(left is > 5500 and < 7100 && Math.Abs(a.race.ServerNow - b.race.ServerNow) < 20, $"the start in {left:0} ms");
                await a.race.Say("los " + round);
                await b.lobby.Say("ja " + round);
                await Drive(new[] { a, b }, 0);
                int before = a.frames.Count;
                await Drive(new[] { a, b }, 2000);
                Log($"{before} frames before the start, {a.frames.Count - before} in the 2 s after it");
                Check(!a.race.Ended && a.race.Room.phase == "racing", "racing");
                await Until(() => a.raceChat.Count == 2 * round && b.raceChat.Count == 2 * round, "race chat");
                await Until(() => a.frames[^1].sequence == (uint)Hidden(b.race, "sequence") && b.frames[^1].sequence == (uint)Hidden(a.race, "sequence"), "the last frames");
                foreach (var (one, other) in new[] { (a, b), (b, a) })
                {
                    int slot = other.race.Slot;
                    Check(one.frames.Count > 80 && one.frames.All(frame => frame.slot == slot && frame.position.x == slot && frame.observedSlot == slot && frame.recipientMask == 1 << one.race.Slot)
                        && one.frames.Zip(one.frames.Skip(1), (first, next) => next.sequence == first.sequence + 1 && next.landingSequence > first.landingSequence).All(good => good),
                        $"{one.frames.Count} frames of the other, none missing, none twice");
                }
                Log($"round trips {a.race.RoundTripMs:0.0} and {b.race.RoundTripMs:0.0} ms, of the other {a.race.LatencyOf(b.lobby.PlayerId)?.ToString("0") ?? "unknown"}");
                if (items) await Items(a, b);
                else
                {
                    int gauges = b.gauges.Count;
                    for (int i = 1; i <= 3; i++) _ = a.race.SendTeamCharge(50, i);
                    await Until(() => a.gauges.Count > 0 && b.gauges.Count >= gauges, "the team gauge: " + string.Join(" ", a.gauges.Select(gauge => (string)gauge["target"])));
                }
                await a.race.Finish((int)(a.race.ServerNow - a.race.Room.race.startAt.Value), 3, items ? true : null);
                await Until(() => b.race.Room.race.finishes.Length == 1, "one has finished");
                await b.race.Finish((int)(b.race.ServerNow - b.race.Room.race.startAt.Value), 0);
                await Until(() => a.race.Room.phase == "finished" && a.race.Room.race.results.Length == 2, "the results");
                var race = a.race.Room.race;
                Check(race.results.Select(result => result.rank).SequenceEqual(new[] { 1, 2 }) && race.rewards.Count == 2, string.Join("; ", race.results.Select(result =>
                    $"{result.rank}. {result.elapsedMs} ms, {result.points} points, {race.rewards[result.playerId].exp} exp, {race.rewards[result.playerId].lucci} lucci, {race.rewards[result.playerId].coupon} coupons, {race.rewards[result.playerId].koin} koin, titles {string.Join(",", result.titles)}")) + $", winners {race.winningTeam}");
                await a.race.Return();
                await Until(() => a.over.Count == 1 && a.over[0] == null && a.lobby.Room.race.returnedIds.Length == 1, "one is back in the room");
                await b.race.Return();
                await Until(() => a.lobby.Room.phase == "open" && b.lobby.Room.phase == "open" && b.over.Count == 1 && b.over[0] == null, "the room is open again");
                Check(a.lobby.Room.members.Length == 2 && a.lobby.Room.members.All(member => !member.ready) && Hidden(a.lobby, "node") == null, "with both, and the race's server is let go");
            }
            a.lobby.Close(); b.lobby.Close();
        }

        static async Awaitable Items(Driver a, Driver b)
        {
            Log("slots at the start: " + string.Join(" | ", a.items.Select(item => item.ToString(Newtonsoft.Json.Formatting.None))));
            var asked = Enumerable.Range(0, 3).Select(_ => a.race.SendItem("slots")).ToArray();  // at once: the link must send them one after the other
            foreach (var one in asked) Check((string)(await one)["action"] == "slots", "slots");
            await Refused("INVALID_CUBEID", a.race.SendItem("cube", new JObject { ["cubeId"] = 0 }));
            Check((string)(await a.race.SendItem("slots"))["action"] == "slots", "and on after a refusal");
        }

        /// <summary>What ends a race otherwise: one does not load, leaves, loses the connection.</summary>
        static async Awaitable LostRace(string address)
        {
            Driver a = await New(address), b = await New(address);
            await a.lobby.Create(Form("speedIndiCombine"));
            await b.lobby.Join(a.lobby.Room.roomId, "");
            string roomId = a.lobby.Room.roomId;

            await Start(a, b);
            await a.race.LoadFailed();
            await b.race.Loaded();
            await Until(() => a.over.Count == 1, "one could not load");
            Log("the room of the other: " + b.lobby.Room.phase + " " + b.lobby.Room.raceError);
            await Until(() => b.lobby.Room.phase == "open" || b.lobby.Room.phase == "countdown", "how it goes on");
            if (b.lobby.Room.phase != "open") { await b.race.Leave(); await Until(() => a.lobby.Room.phase == "open", "the room is open again", 40); await b.lobby.Join(roomId, ""); }

            await Start(a, b);
            await a.race.Loaded(); await b.race.Loaded();
            await Until(() => a.race.Room.phase == "countdown", "the countdown");
            Cut(b, "node");
            await Until(() => b.over.Count == 1 && b.lobby.Room == null && b.over[0].StartsWith("与比赛服务器的连接已断开"), "the race's server is lost");
            Check(b.lobby.Connected, "but not the lobby");
            await Until(() => a.lobby.Room.members.Length == 1, "the other sees it", 40);
            Log($"the other's room: {a.lobby.Room.phase} {a.lobby.Room.raceError}, race ended: {a.race.Ended}");
            if (!a.race.Ended) await a.race.Leave();
            await Until(() => a.race.Ended, "out of the race");
            a.lobby.Close(); b.lobby.Close();
        }

        /// <summary>What the service does by itself: it ends a race 10 s after the first at the finish, and goes on without one who never loads.</summary>
        static async Awaitable Closed(string address)
        {
            Driver a = await New(address), b = await New(address);
            await a.lobby.Create(Form("speedIndiCombine"));
            await b.lobby.Join(a.lobby.Room.roomId, "");

            await Start(a, b);
            await a.race.Loaded(); await b.race.Loaded();
            await Until(() => a.race.Room.phase == "racing", "racing", 20);
            await Drive(new[] { a, b }, 1000);
            foreach (var (age, kept) in new[] { (2001, 2000u), (1500, 1500u), (-1, 0u) })
            {
                var frame = Standing(a.race, ++number);
                frame.parts |= MotionPart.Reset;
                frame.recipientMask = 1 << b.race.Slot;  // named, a frame goes out in between two beats too
                frame.resetStartedAt = unchecked(frame.tick - (uint)age);
                int before = b.frames.Count;
                a.race.Send(frame);
                await Until(() => b.frames.Count > before, "a frame in a reset");
                Check((b.frames[^1].parts & MotionPart.Reset) != 0 && b.frames[^1].tick - b.frames[^1].resetStartedAt == kept, $"a reset begun {age} ms ago arrives as {kept} ms");
            }
            await a.race.Finish((int)(a.race.ServerNow - a.race.Room.race.startAt.Value), 0);
            await Until(() => b.race.Room.race.finishDeadline != null, "one has finished");
            double wait = b.race.Room.race.finishDeadline.Value - b.race.ServerNow;
            Check(wait is > 9000 and < 10100, $"{wait:0} ms for the other");
            await Until(() => b.race.Room.phase == "finished", "the service ends the race", 15);
            var last = b.race.Room.race.results.Single(result => result.playerId == b.lobby.PlayerId);
            Check(last.rank == 2 && last.elapsedMs == null, "the other without a time");
            await b.race.Return(); await a.race.Return();
            await Until(() => a.lobby.Room.phase == "open" && b.lobby.Room.phase == "open" && a.race.Ended && b.race.Ended, "the room is open again");

            await Start(a, b);
            await a.race.Loaded();
            await Until(() => b.race.Ended, "the service waits no longer for one who does not load", 40);
            Check(b.over[^1]?.StartsWith("你未能完成加载") == true && b.lobby.Room != null && !a.race.Ended, b.over[^1]);
            await Until(() => a.race.Room.phase == "racing", "the other races alone", 20);
            await Drive(new[] { a }, 500);  // at the very start its time would be 0, which the service refuses
            await a.race.Finish((int)(a.race.ServerNow - a.race.Room.race.startAt.Value), 0);
            await Until(() => a.race.Room.phase == "finished" && a.race.Room.race.results.Length > 0, "the results");
            Log($"{a.race.Room.race.results.Length} in the results");
            await a.race.Return();
            await Until(() => a.lobby.Room.phase == "open" && b.lobby.Room is { phase: "open" }, "the room is open again", 20);
            a.lobby.Close(); b.lobby.Close();
        }

        /// <summary>With a bot of the repository's own, which comes in when the room is there.</summary>
        static async Awaitable WithBot(string address)
        {
            var a = await New(address);
            var form = Form("speedIndiCombine");
            form["name"] = Value("-dev-room");
            await a.lobby.Create(form);
            await Until(() => a.lobby.Room.members.Length == 2 && a.lobby.Room.members.Any(member => member.ready), "a bot that is ready", 60);
            await a.lobby.Command("start");
            await Until(() => a.races == 1, "the race");
            await a.race.Loaded();
            await Until(() => a.race.Room.phase == "racing", "racing", 60);
            await Until(() => a.race.Ended || a.race.Room.race.finishes.Length > 0, "the bot has finished", 60);
            if (!a.race.Ended) await a.race.Finish((int)(a.race.ServerNow - a.race.Room.race.startAt.Value), 0);
            await Until(() => a.race.Ended || a.race.Room.phase == "finished", "the results");
            Log($"round trip of the bot: {a.race.LatencyOf(a.race.Room.members.First(member => member.playerId != a.lobby.PlayerId).playerId)?.ToString("0") ?? "unknown"}");
            if (!a.race.Ended) await a.race.Return();
            await Until(() => a.lobby.Room is { phase: "open" }, "the room is open again", 40);
            a.lobby.Close();
        }
    }
}
#endif
