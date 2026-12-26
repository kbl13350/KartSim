#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// Development builds only: this client with its pages in a room with two others who are only connections, for what happens around a race that one
    /// does not run to its end. -dev-leaving "address part part …", -dev-out folder for pictures. Parts: cuts (left, or the connection lost, at some time while
    /// it loads), wait (cannot load, waits, leaves; waits until the others are back), next (back while others look at the results, then the next race), banner (lost while the teams are dealt).
    /// </summary>
    static class DevLeave
    {
        const BindingFlags Own = BindingFlags.NonPublic | BindingFlags.Instance;
        static readonly string[] tracks = { "village_R01", "forest_I01", "xyy_R01", "xyy_I01" };  // small ones, then the largest of the races and of the items

        sealed class Other
        {
            public Server server = new();
            public Lobby lobby = new();
            public IRaceLink race;
        }

        static RaceGame game;
        static OnlinePages pages;
        static Server server;
        static Lobby lobby;
        static string folder, address;
        static List<string> said = new();
        static int races;
        static Other host, guest;

        static string Value(string name)
        {
            var arguments = Environment.GetCommandLineArgs();
            int at = Array.IndexOf(arguments, name);
            return at >= 0 && at + 1 < arguments.Length ? arguments[at + 1] : null;
        }

        static void Log(string text) => Debug.LogFormat(LogType.Log, LogOption.NoStacktrace, null, "Dev leave: {0}", text);
        static object Hidden(object of, string field) => of.GetType().GetField(field, Own).GetValue(of);
        static T OfPages<T>(string field) => (T)typeof(OnlinePages).GetField(field, Own).GetValue(pages);
        static int Count<T>() where T : UnityEngine.Object => UnityEngine.Object.FindObjectsByType<T>(FindObjectsInactive.Include).Length;
        static bool Sees(string words) => UnityEngine.Object.FindObjectsByType<Text>().Any(text => text.isActiveAndEnabled && text.text.Contains(words));
        static bool Asked => OfPages<RectTransform>("dialog");
        static bool ShowsRoom => Count<RoomKarts>() > 0;
        static bool LoadingScreen => Sees("游戏即将开始");

        static void Check(bool met, string what)
        {
            if (!met) throw new Exception("not so: " + what);
            Log("ok " + what);
        }

        static async Awaitable Until(Func<bool> met, string what, float seconds = 30)
        {
            for (float end = Time.realtimeSinceStartup + seconds; !met();)
            {
                if (Time.realtimeSinceStartup > end) throw new Exception("waited in vain for " + what);
                await Awaitable.NextFrameAsync();
            }
            Log("ok " + what);
        }

        static async Awaitable Picture(string name)
        {
            for (int i = 0; i < 3; i++) await Awaitable.NextFrameAsync();
            await Awaitable.EndOfFrameAsync();
            ScreenCapture.CaptureScreenshot(Path.Combine(folder, name + ".png"));
            await Awaitable.NextFrameAsync();
            await Awaitable.NextFrameAsync();
        }

        static async Awaitable Press(string words)
        {
            Button Find() => UnityEngine.Object.FindObjectsByType<Button>().FirstOrDefault(button => button.isActiveAndEnabled && button.interactable
                && (button.name == words || button.GetComponentsInChildren<Text>().Any(text => text.text == words)));
            await Until(() => Find(), "a button " + words);
            Find().onClick.Invoke();
        }

        static Awaitable AskToLeave()
        {
            if (WebUi.Wanted) return Press("返回大厅");
            game.Hud.Menus.Back();
            return Until(() => Asked, "the question");
        }

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static async void Run()
        {
            if (Value("-dev-leaving") is not { } how) return;
            var parts = how.Split(' ');
            (address, folder) = (parts[0], Value("-dev-out"));
            DriveInput.ForceTouch = Array.IndexOf(Environment.GetCommandLineArgs(), "-dev-touch") >= 0;
            Server.Place = $"dev{System.Diagnostics.Process.GetCurrentProcess().Id}";
            PlayerPrefs.SetString(Server.Place + ".address", "http://" + address);
            Application.runInBackground = true;
            Directory.CreateDirectory(folder);
            int code = 0;
            game = UnityEngine.Object.FindAnyObjectByType<RaceGame>();
            try
            {
                await Until(() => game.DevAtHome || game.DevAtTitle, "the title", 60);
                pages = game.DevOnlinePages;
                server = OfPages<Server>("server");
                lobby = (Lobby)Parts.Lobby;
                lobby.Said += (text, trouble) => { said.Add(text); Log($"   told{(trouble ? " (trouble)" : "")}: {text}"); };
                lobby.RaceStarting += _ => races++;
                var back = Parts.BackToRoom;
                Parts.BackToRoom = reason => { if (reason != null) said.Add(reason); Log("   the race is over: " + (reason ?? "all well")); back(reason); };
                await Enter(server);
                await Until(() => !UnityEngine.Object.FindAnyObjectByType<Startup>(), "the end of the first screen", 60);
                Music.Open(server.Address);
                PageSounds.Open();
                OfPages<Action>("home")();
                await Until(() => game.DevAtHome, "the start screen", 60);
                (host, guest) = (await Come(), await Come());
                foreach (string part in parts.Skip(1))
                {
                    Log("---- " + part);
                    await (part switch { "cuts" => Cuts(), "wait" => Wait(), "next" => Next(), "banner" => Banner(), "windows" => Windows(), "off" => CalledOff(), "rp" => Rp(), "slow" => Slow(), "back" => Returned(), _ => throw new Exception("no part " + part) });
                }
                Log("all well");
            }
            catch (Exception error) { Debug.LogException(error); Log("FAILED: " + error.Message); await Picture("failed"); code = 1; }
            foreach (var one in new[] { lobby, host?.lobby, guest?.lobby }) one?.Close();
            DevOnline.Forget();
            await Awaitable.WaitForSecondsAsync(0.3f);
            Application.Quit(code);
        }

        static async Awaitable Enter(Server into)
        {
            string name = "v" + Guid.NewGuid().ToString("N").Substring(0, 11);
            await into.DevGo(address).Enter(name, Guid.NewGuid().ToString("N"), name);
            await into.TakeStarter(2, 6, 4);
            await into.LoadOwned();
        }

        static async Awaitable<Other> Come()
        {
            var other = new Other();
            await Enter(other.server);
            other.lobby.RaceStarting += link => other.race = link;
            await other.lobby.Open(other.server.Address, other.server.Token, other.server.Me.account.nickname, other.server.Worn);
            return other;
        }

        // ---- a room

        static async Awaitable Command(ILobby of, string type, JObject fields = null)
        {
            for (int tries = 0; ; tries++)
                try { await of.Command(type, fields); return; }
                catch (LobbyException refused) when (refused.Message == "STALE_REVISION" && tries < 10) { await Awaitable.WaitForSecondsAsync(0.2f); }
        }

        static async Awaitable Room(string channel, string track)
        {
            await host.lobby.Create(new JObject { ["name"] = "leave" + Guid.NewGuid().ToString("N").Substring(0, 8), ["channelName"] = channel, ["capacity"] = 8, ["password"] = "" });
            await Command(host.lobby, "track", new JObject { ["trackId"] = track });
        }

        static async Awaitable GoIn()
        {
            if (!OfPages<bool>("multi")) typeof(OnlinePages).GetMethod("OpenRooms", Own).Invoke(pages, new object[] { "speedCustom" });
            await Until(() => lobby.Connected, "in the lobby");
            await lobby.Join(host.lobby.Room.roomId, "");
            await Until(() => ShowsRoom, "in the room");
        }

        static async Awaitable Start(params ILobby[] ready)
        {
            foreach (var one in ready) await Command(one, "ready", new JObject { ["ready"] = true });
            await Until(() => host.lobby.Room.members.All(member => member.ready || member.playerId == host.lobby.PlayerId), "all are ready");
            await Command(host.lobby, "start");
        }

        static void Cut(string which) => ((System.Net.WebSockets.WebSocket)Hidden(Hidden(lobby, which), "socket")).Abort();

        static string Things()
        {
            int All<T>() where T : UnityEngine.Object => Resources.FindObjectsOfTypeAll<T>().Length;
            return $"races {Count<MultiRace>()} tracks {Count<TrackView>()} karts {Count<KartView>()} objects {All<GameObject>()} meshes {All<Mesh>()} textures {All<Texture>()} materials {All<Material>()} sounds {All<AudioClip>()} "
                + $"native {UnityEngine.Profiling.Profiler.GetTotalAllocatedMemoryLong() >> 20} MB managed {GC.GetTotalMemory(true) >> 20} MB";
        }

        static Dictionary<string, int> meshes;

        /// <summary>The meshes there are more of than at the last call, by name.</summary>
        static string Grown()
        {
            var now = Resources.FindObjectsOfTypeAll<Mesh>().GroupBy(mesh => mesh.name.Length > 0 ? mesh.name : $"({mesh.vertexCount} {mesh.hideFlags} {mesh.isReadable} {mesh.bounds.size})").ToDictionary(group => group.Key, group => group.Count());
            string more = meshes == null ? "" : string.Join(", ", now.Where(one => one.Value > meshes.GetValueOrDefault(one.Key)).Select(one => $"{one.Key} {meshes.GetValueOrDefault(one.Key)}>{one.Value}"));
            meshes = now;
            return more;
        }

        // ---- the parts

        /// <summary>`-dev-rounds`: how many; each is cut some more milliseconds after the loading has begun than the one before.</summary>
        static async Awaitable Cuts()
        {
            int rounds = int.Parse(Value("-dev-rounds") ?? "12"), step = int.Parse(Value("-dev-step") ?? "120");
            var ways = new[] { "leave", "node", "lobby" };
            for (int round = 0; round < rounds; round++)
            {
                string way = ways[round % 3], channel = round % 2 == 0 ? "speedIndiCombine" : "itemIndiCombine";
                await Room(channel, tracks[round / 2 % 2 * 2 + round % 2]);
                await GoIn();
                int before = races, there = Count<TrackView>(), wait = round * step;
                await Start(lobby);
                await Until(() => races > before, "the loading begins");
                float begun = Time.realtimeSinceStartup, longest = 0;
                while ((Time.realtimeSinceStartup - begun) * 1000 < wait) { await Awaitable.NextFrameAsync(); longest = Mathf.Max(longest, Time.unscaledDeltaTime); }
                bool runs = MultiRace.DevCurrent is { } now && now.DevRunning;
                said.Clear();
                if (way == "leave") await lobby.Leave(); else Cut(way);
                await Until(() => lobby.Room == null, $"{way} after {wait} ms ({(runs ? "loaded" : "loading")}, the longest picture took {longest * 1000:0} ms)");
                await Awaitable.NextFrameAsync();
                for (float end = Time.realtimeSinceStartup + 3; Time.realtimeSinceStartup < end; await Awaitable.NextFrameAsync())
                    if (ShowsRoom || LoadingScreen || MultiRace.DevCurrent || Count<MultiRace>() > 0) throw new Exception($"after {way}: room {ShowsRoom}, loading screen {LoadingScreen}, race {Count<MultiRace>()}");
                Log(Things() + " more meshes: " + Grown());
                Check(races == before + 1 && Count<TrackView>() == there && OfPages<bool>("multi") == (way != "lobby"), "no race, no room and no track came afterwards; told: " + string.Join(" / ", said));
                if (round < 3) await Picture($"cut-{way}");
                await host.lobby.Leave();
            }
        }

        static async Awaitable Banner()
        {
            await Room("speedTeamCombine", tracks[0]);
            await Command(host.lobby, "random-team", new JObject { ["enabled"] = true });
            await guest.lobby.Join(host.lobby.Room.roomId, "");
            await GoIn();
            await Start(guest.lobby, lobby);
            await Until(() => Count<RandomTeams>() == 1, "the teams are dealt");
            await Awaitable.WaitForSecondsAsync(0.8f);
            Check(ShowsRoom && !LoadingScreen, "over the room");
            Cut("node");
            await Until(() => lobby.Room == null, "the race's server is lost");
            await Awaitable.NextFrameAsync();
            for (float end = Time.realtimeSinceStartup + 4; Time.realtimeSinceStartup < end; await Awaitable.NextFrameAsync())
                if (ShowsRoom || LoadingScreen || Count<MultiRace>() + Count<RandomTeams>() > 0) throw new Exception("something is still there");
            Log("ok nothing of the race is left");
            foreach (var one in new[] { guest, host }) await one.lobby.Leave();
        }

        static async Awaitable Finish()
        {
            foreach (var one in new[] { host, guest }) await one.race.Finish((int)(one.race.ServerNow - one.race.Room.race.startAt.Value), 0);
            await Until(() => host.lobby.Room.phase == "finished", "the others are home");
        }

        static async Awaitable Loaded(Other one) { if (one.race.Room.phase == "loading") await one.race.Loaded(); }

        static int Told(string words) => said.Count(text => text.Contains(words));

        static async Awaitable Wait()
        {
            await Room("speedIndiCombine", tracks[0]);
            await guest.lobby.Join(host.lobby.Room.roomId, "");
            await GoIn();
            said.Clear();
            MultiRace.DevFail = true;
            int before = races + 1;
            JToken heard = null;
            lobby.RaceStarting += _ => ((RoomSocket)Hidden(lobby, "node")).Message += message => { if ((string)message["type"] == "room") heard = message["room"]; };
            await Start(guest.lobby, lobby);
            await Until(() => Told("比赛加载失败") == 1, "could not load");
            await Awaitable.NextFrameAsync();
            await Awaitable.NextFrameAsync();
            Check(lobby.Room.phase == "loading" && lobby.Waiting && ShowsRoom && !LoadingScreen && Count<MultiRace>() == 0, "the room is there while the others load");
            await Picture("wait-failed");
            await Loaded(guest);
            await Until(() => lobby.Room.race.loadedIds.Length == 1, "one of the others has loaded");
            Check(ShowsRoom && !LoadingScreen && Told("你未能完成加载") == 0, "still in the room");
            await AskToLeave();
            await Until(() => Asked, "the question");
            await Loaded(host);
            await Until(() => lobby.Room.phase == "countdown", "the others are counted down");
            Check(Asked && Told("你未能完成加载") == 1, "the question stays, the reason is told");
            await Until(() => lobby.Room.phase == "racing", "the others race");
            await guest.race.Say("los");
            await Awaitable.WaitForSecondsAsync(1);
            Check(Asked && Told("你未能完成加载") == 1, "the question stays, nothing is told twice");
            await Picture("wait-question");
            await Press("取消");
            // The service of today lets nobody into a room that races, others may: the room as such a guest gets it.
            await guest.race.Say("weiter");
            await Awaitable.WaitForSecondsAsync(0.5f);
            Check(heard != null && races == before, "a snapshot of the race");
            var late = (JArray)heard["race"]["roster"];
            late.Remove(late.First(member => (string)member["playerId"] == lobby.PlayerId));
            for (int i = 1; i <= 2; i++)
            {
                heard["revision"] = lobby.Room.revision + 1;
                typeof(Lobby).GetMethod("Take", Own).Invoke(lobby, new object[] { heard.DeepClone(), false });
            }
            Check(lobby.Waiting && Told("房间正在比赛中") == 1 && races == before && ShowsRoom && !LoadingScreen, "as a late guest he waits in the room and is told once");
            await AskToLeave();
            await Press("确定");
            await Until(() => lobby.Room == null && !ShowsRoom, "left the room while the others race");
            Check(host.lobby.Room.phase == "racing" && host.lobby.Room.members.Length == 2, "they race on");
            await Picture("wait-left");
            await Finish();
            foreach (var one in new[] { host, guest }) await one.race.Return();
            await Until(() => host.lobby.Room.phase == "open", "their room is open");

            // Again, until they are back.
            said.Clear();
            await GoIn();
            await Start(guest.lobby, lobby);
            await Until(() => Told("比赛加载失败") == 1, "could not load");
            foreach (var one in new[] { host, guest }) await Loaded(one);
            await AskToLeave();
            await Until(() => lobby.Room.phase == "racing", "the others race");
            await Finish();
            Check(Asked && Told("你未能完成加载") == 1, "the question stays, nothing is told twice");
            foreach (var one in new[] { host, guest }) await one.race.Return();
            await Until(() => lobby.Room.phase == "open", "the room is open");
            Check(Asked && !lobby.Waiting, "the question stays");
            (before, said) = (races, new());
            await Start(guest.lobby, lobby);
            await Until(() => races == before + 1, "the next race");
            await Until(() => !Asked, "the question is gone with it");
            await Until(() => Told("比赛加载失败") == 1, "could not load again");
            MultiRace.DevFail = false;
            foreach (var one in new[] { host, guest }) await Loaded(one);
            await Until(() => lobby.Room.phase == "racing", "the others race");
            foreach (var one in new[] { host, guest }) await one.lobby.Leave();
            await Until(() => lobby.Room.phase == "open" && lobby.Room.members.Length == 1, "alone in the open room");
            await lobby.Leave();
        }

        static async Awaitable Next()
        {
            await Room("speedIndiCombine", tracks[0]);
            await guest.lobby.Join(host.lobby.Room.roomId, "");
            await GoIn();
            for (int round = 1; round <= 2; round++)
            {
                said.Clear();
                await Start(guest.lobby, lobby);
                foreach (var one in new[] { host, guest }) { await Until(() => one.race is { Ended: false }, "the other loads"); await Loaded(one); }
                await Until(() => MultiRace.DevCurrent is { } race && race.DevRunning && race.RaceMs > 2000, "racing");
                Check(!OfPages<RectTransform>("lobbyPage") && !ShowsRoom, "nothing is drawn of the room meanwhile");
                await Picture($"next-race{round}");
                if (round == 2) break;
                foreach (var one in new[] { host, guest }) await one.race.Finish((int)(one.race.ServerNow - one.race.Room.race.startAt.Value), 0);
                await Until(() => MultiRace.DevOver, "the results");
                await guest.race.Return();
                typeof(MultiRace).GetMethod("Back", Own).Invoke(MultiRace.DevCurrent, null);
                await Until(() => ShowsRoom, "back in the room");
                await Awaitable.NextFrameAsync();
                Check(lobby.Waiting && lobby.Room.phase == "finished" && lobby.Room.race.returnedIds.Length == 2 && Count<MultiRace>() == 0, "while the host still looks at the results");
                await Awaitable.WaitForSecondsAsync(1);
                Check(Told("已返回原房间") == 1, "told once");
                await AskToLeave();
                await Until(() => Asked, "the question");
                await Picture("next-returned");
                await Press("取消");
                Check(lobby.Room != null, "stays");
                await host.race.Return();
                await Until(() => lobby.Room.phase == "open", "the room is open");
                Log(Things());
            }
            await lobby.Leave();
            await Until(() => !ShowsRoom && Count<MultiRace>() == 0, "out of the race");
            await Awaitable.WaitForSecondsAsync(1);
            Log(Things());
            await guest.lobby.Leave();
            await host.lobby.Leave();
        }

        /// <summary>What was opened from the bar below stays open over the waiting room, whatever happens in it.</summary>
        static async Awaitable Windows()
        {
            await Room("speedIndiCombine", tracks[0]);
            await guest.lobby.Join(host.lobby.Room.roomId, "");
            await GoIn();
            said.Clear();
            MultiRace.DevFail = true;
            await Start(guest.lobby, lobby);
            await Until(() => Told("比赛加载失败") == 1, "could not load");
            await Until(() => ShowsRoom && lobby.Waiting, "waits");
            pages.GetType().GetMethod("Tray", Own).Invoke(pages, new object[] { "설정" });
            await Until(() => Asked, "the settings");
            foreach (var one in new[] { host, guest }) await Loaded(one);
            await Until(() => lobby.Room.phase == "racing", "the others race");
            await guest.race.Say("los");
            await Awaitable.WaitForSecondsAsync(1);
            await Picture("windows");
            Log($"the settings are {(Asked ? "still open" : "GONE")}");
            MultiRace.DevFail = false;
            await Finish();
            foreach (var one in new[] { host, guest }) await one.race.Return();
            await Until(() => lobby.Room.phase == "open", "the room is open");
            Log($"the settings are {(Asked ? "still open" : "GONE")}");
            await lobby.Leave();
            foreach (var one in new[] { guest, host }) await one.lobby.Leave();
        }

        /// <summary>组队夺旗赛 needs both teams: when one is gone before the start, the race is called off while this client loads or waits.</summary>
        static async Awaitable CalledOff()
        {
            var form = RoomGames.Form("flagTeam");
            (form["name"], form["channelName"], form["capacity"], form["password"]) = ("leave" + Guid.NewGuid().ToString("N").Substring(0, 8), "flagTeam", 8, "");
            await host.lobby.Create(form);
            await Command(host.lobby, "track", new JObject { ["trackId"] = "village_F01" });
            for (int round = 0; round < 2; round++)
            {
                await guest.lobby.Join(host.lobby.Room.roomId, "");
                if (round == 0) await GoIn();
                int Team(ILobby of) => of.Room.members.First(member => member.playerId == of.PlayerId).team ?? 0;
                if (Team(lobby) != Team(host.lobby)) await Command(lobby, "team", new JObject { ["team"] = Team(host.lobby) });
                if (Team(guest.lobby) == Team(host.lobby)) await Command(guest.lobby, "team", new JObject { ["team"] = 3 - Team(host.lobby) });
                said.Clear();
                int before = races, there = Count<TrackView>();
                await Start(guest.lobby, lobby);
                await Until(() => races > before, "the loading begins");
                if (round == 1) await Until(() => MultiRace.DevCurrent is { } race && race.DevRunning && lobby.Room.race.loadedIds.Contains(lobby.PlayerId), "loaded, waits for the others");
                await guest.lobby.Leave();
                await Until(() => ShowsRoom, "back in the room");
                await Awaitable.WaitForSecondsAsync(1.5f);
                Check(lobby.Room is { phase: "open", raceError: "MEMBER_LEFT" } && ShowsRoom && !LoadingScreen && Count<MultiRace>() == 0 && Count<TrackView>() == there, "called off, nothing is left of it");
                Log($"told: {string.Join(" / ", said)}");
                await Picture($"off{round}");
                await host.lobby.Say("noch da");
                await Awaitable.WaitForSecondsAsync(0.5f);
                Log($"told: {string.Join(" / ", said)}");
            }
            foreach (var one in new[] { lobby, host.lobby }) await one.Leave();
        }

        /// <summary>个人 RP: lost at some times while the drawn kart is shown.</summary>
        static async Awaitable Rp()
        {
            foreach (float at in new[] { 0.05f, 1, 3.5f })
            {
                var form = RoomGames.Form("rpSpeed");
                (form["name"], form["channelName"], form["capacity"], form["password"]) = ("leave" + Guid.NewGuid().ToString("N").Substring(0, 8), "bokbulbokSpeedIndi", 8, "");
                await host.lobby.Create(form);
                await GoIn();
                int before = races, there = Count<TrackView>();
                await Start(lobby);
                await Until(() => races > before, "the loading begins");
                if (at > 1) await Until(() => Count<RpNotice>() == 1, "the notice");
                await Awaitable.WaitForSecondsAsync(at);
                Log($"the notice {(Count<RpNotice>() == 1 ? "is" : "is not")} there, the room {ShowsRoom}");
                await Picture($"rp{at}");
                Cut("node");
                await Until(() => lobby.Room == null, "the race's server is lost");
                await Awaitable.NextFrameAsync();
                for (float end = Time.realtimeSinceStartup + 4; Time.realtimeSinceStartup < end; await Awaitable.NextFrameAsync())
                    if (ShowsRoom || LoadingScreen || Count<MultiRace>() + Count<RpNotice>() > 0 || Count<TrackView>() != there) throw new Exception("something is still there");
                Log(Things() + " more meshes: " + Grown());
                await host.lobby.Leave();
            }
        }

        /// <summary>The track comes over a slow line (check/slow.mjs): the service drops this racer after 30 s while it is still on its way; then the next race on another.</summary>
        static async Awaitable Slow()
        {
            string far = Content.Tracks.First(track => track.id.Contains("_R") && track.bytes > 14e6 && !Content.Here(track)).id;
            Log("over the slow line: " + far);
            await Room("speedIndiCombine", far);
            await guest.lobby.Join(host.lobby.Room.roomId, "");
            await GoIn();
            said.Clear();
            int before = races, there = Count<TrackView>();
            await Start(guest.lobby, lobby);
            await Until(() => LoadingScreen, "the loading screen");
            foreach (var one in new[] { host, guest }) await Loaded(one);
            await Awaitable.WaitForSecondsAsync(5);
            await Picture("slow-loading");
            await Until(() => ShowsRoom, "in the room again", 40);
            await Awaitable.NextFrameAsync();
            Check(lobby.Waiting && !LoadingScreen && Count<MultiRace>() == 0 && Told("你未能完成加载") == 1 && Told("比赛加载失败") == 0, "dropped, told once");
            await Picture("slow-dropped");
            await Until(() => lobby.Room.phase == "racing", "the others race");
            await Finish();
            foreach (var one in new[] { host, guest }) await one.race.Return();
            await Until(() => lobby.Room.phase == "open", "the room is open");
            await Command(host.lobby, "track", new JObject { ["trackId"] = tracks[0] });
            Log("the track is " + (Content.Here(Content.Track(far)) ? "here" : "still on its way"));
            await Start(guest.lobby, lobby);
            foreach (var one in new[] { host, guest }) { await Until(() => one.race is { Ended: false }, "the other loads"); await Loaded(one); }
            await Until(() => MultiRace.DevCurrent is { } race && race.DevRunning && race.RaceMs > 1000, "racing");
            for (float end = Time.realtimeSinceStartup + 90; !Content.Here(Content.Track(far)) && Time.realtimeSinceStartup < end;) await Awaitable.NextFrameAsync();
            await Awaitable.WaitForSecondsAsync(2);
            Check(Content.Here(Content.Track(far)) && MultiRace.DevCurrent.DevRunning && Count<MultiRace>() == 1 && Count<TrackView>() == there + 1 && races == before + 2, "the first track came meanwhile and disturbed nothing");
            await Picture("slow-next");
            await lobby.Leave();
            foreach (var one in new[] { guest, host }) await one.lobby.Leave();
        }

        /// <summary>Back while the others look at the results, he leaves the room for good.</summary>
        static async Awaitable Returned()
        {
            await Room("speedIndiCombine", tracks[0]);
            await guest.lobby.Join(host.lobby.Room.roomId, "");
            await GoIn();
            said.Clear();
            await Start(guest.lobby, lobby);
            foreach (var one in new[] { host, guest }) { await Until(() => one.race is { Ended: false }, "the other loads"); await Loaded(one); }
            await Until(() => MultiRace.DevCurrent is { } race && race.DevRunning && race.RaceMs > 2000, "racing");
            await Finish();
            await Until(() => MultiRace.DevOver, "the results");
            typeof(MultiRace).GetMethod("Back", Own).Invoke(MultiRace.DevCurrent, null);
            await Until(() => ShowsRoom, "back in the room");
            await Awaitable.WaitForSecondsAsync(0.5f);
            await Picture("back-told");
            await AskToLeave();
            await Press("确定");
            await Until(() => lobby.Room == null && !ShowsRoom, "left the room while the others look at the results");
            await Awaitable.WaitForSecondsAsync(1);
            Check(Count<MultiRace>() == 0 && host.lobby.Room.members.Length == 2, "out of it");
            await Picture("back-left");
            foreach (var one in new[] { host, guest }) await one.race.Return();
            await Until(() => host.lobby.Room.phase == "open", "their room is open");
            foreach (var one in new[] { guest, host }) await one.lobby.Leave();
        }
    }
}
#endif
