#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// Development builds only: the race displays in the made-up races of tools/race2d_scenes.json, to be held against the web
    /// client's own pictures of them (tools/race2d.py check), then quits. No service, track or physics.
    /// KartClient -dev-display race2d_scenes.json -dev-places places.json -dev-out folder [-dev-only aim,scan] [-dev-ground picture.png] [-dev-touch]
    /// </summary>
    static class DevDisplay
    {
        const int Step = 16;

        /// <summary>A race that only exists for its display.</summary>
        sealed class Made : IRaceView, IRaceLink
        {
            public readonly RoomSnapshot room;
            public readonly List<Racer> racers = new();
            public readonly Dictionary<string, float> ways = new();
            public double now;

            public Made(JObject file, JObject scene, JObject places)
            {
                int own = (int)scene["own"];
                (Team, Items) = ((bool?)scene["team"] ?? false, (bool?)scene["items"] ?? false);
                string channel = Items ? Team ? "itemTeamCombine" : "itemIndiCombine" : Team ? "speedTeamCombine" : "speedIndiCombine";
                var roster = file["racers"].Select((racer, i) => new RoomMember { playerId = $"p{i + 1}", name = (string)racer["name"], slot = i, team = Team ? i % 2 + 1 : null, equipment = new RoomEquipment() }).ToArray();
                var race = new RaceSnapshot { raceId = "made", channelName = channel, gameplay = Items ? "item" : "speed", trackId = (string)file["track"], roster = roster, loadedIds = roster.Select(one => one.playerId).ToArray(), startAt = 0 };
                room = new RoomSnapshot { roomId = (string)file["room"], name = "测试", mode = Team ? "team" : "individual", channelName = channel, gameplay = race.gameplay, trackId = race.trackId, speed = 7, members = roster, race = race, capacity = 8 };
                for (int i = 0; i < roster.Length; i++)
                {
                    var place = places["racers"][i];
                    // Unity's x is the game's mirrored.
                    var racer = new Racer { member = roster[i], own = i == own, shown = true, rank = i + 1, lap = 2, position = new Vector3(-(float)place["at"][0], 0, (float)place["at"][1]) };
                    racer.rotation = Quaternion.LookRotation(new Vector3(-(float)place["aim"][0], 0, (float)place["aim"][1]));
                    racers.Add(racer);
                    if ((float?)file["racers"][i]["ping"] is { } way) ways[roster[i].playerId] = way;
                }
            }

            public IRaceLink Link => this;
            public RaceSnapshot Race => room.race;
            public bool Team { get; }
            public bool Items { get; }
            public Racer Own => racers.First(one => one.own);
            public IReadOnlyList<Racer> Racers => racers;
            public Racer Of(string playerId) => racers.Find(one => one.member.playerId == playerId);
            public double RaceMs => now;
            public float TeamGauge { get; set; }
            public Camera Camera => Camera.main;

            public string RoomId => room.roomId;
            public string RaceId => Race.raceId;
            public string PlayerId => Own.member.playerId;
            public int Slot => Own.member.slot;
            public RoomSnapshot Room => room;
            public double ServerNow => now;
            public float RoundTripMs => ways.TryGetValue(PlayerId, out float way) ? way : 0;
            public float? LatencyOf(string playerId) => ways.TryGetValue(playerId, out float way) ? way : null;
            public bool Ended => false;
#pragma warning disable 0067
            public event Action Updated;
            public event Action<string> Over;
            public event Action<MotionFrame> Motion;
            public event Action<JObject> Item, TeamGaugeNews;
            event Action<JObject> IRaceLink.TeamGauge { add => TeamGaugeNews += value; remove => TeamGaugeNews -= value; }
#pragma warning restore 0067
            public event Action<ChatLine> Chat;
            long said;
            public void Tell(string playerId, string text) => Chat?.Invoke(new ChatLine { sequence = ++said, playerId = playerId, name = Of(playerId).member.name, text = text, phone = Of(playerId).member.phone });
#pragma warning disable 1998
            public async Awaitable Loaded() { }
            public async Awaitable LoadFailed() { }
            public void Send(in MotionFrame frame) { }
            public async Awaitable<JObject> SendItem(string action, JObject fields = null) => new();
            public async Awaitable SendTeamCharge(float charge, int sequence) { }
            public async Awaitable Say(string text) => Tell(PlayerId, text);
            public async Awaitable Finish(int elapsedMs, int boosterCount, bool? perfectStart = null) { }
            public async Awaitable Return() { }
            public async Awaitable Leave() { }
#pragma warning restore 1998
        }

        /// <summary>The item display's feed out of a scene; its times count back from the moment of the picture.</summary>
        static void Fill(ItemFeed feed, JObject of, double end, double now)
        {
            double? At(string name) => (double?)of[name] is { } ms ? end - ms : null;
            feed.now = now;
            feed.slots = of["slots"].ToObject<int[]>();
            (feed.slotIcons, feed.slotRounds) = (of["slotIcons"]?.ToObject<int?[]>(), of["slotRounds"]?.ToObject<int[]>());
            (feed.lockLeftMs, feed.timeBombLeftMs, feed.reorder) = ((double?)of["lockLeftMs"], (double?)of["timeBombLeftMs"], (float?)of["reorder"]);
            (feed.slotChangers, feed.itemChangers, feed.slotUsable, feed.itemUsable) = ((int?)of["slotChangers"] ?? 0, (int?)of["itemChangers"] ?? 0, (bool?)of["slotUsable"] ?? false, (bool?)of["itemUsable"] ?? false);
            (feed.aim, feed.aimProgress, feed.warning) = ((string)of["aim"], (float?)of["aimProgress"] ?? 0, (string)of["warning"]);
            if (of["aimAt"] is { } spot) feed.aimAt = new Vector2((float)spot[0], (float)spot[1]);
            (feed.cloud, feed.cloudVariant) = ((float?)of["cloud"] ?? 0, (int?)of["cloudVariant"] ?? 0);
            (feed.overlay, feed.overlayUntil, feed.overlayOpacity) = ((string)of["overlay"], At("overlayUntil") ?? 0, (float?)of["overlayOpacity"] ?? 0);
            (feed.startItemFlash, feed.lucci, feed.lucciAt) = (At("startItemFlash"), (int?)of["lucci"] ?? 0, At("lucciAt"));
            feed.abuseUntil = (double?)of["abuseUntil"] is { } left ? end + left : null;
            (feed.tutorial, feed.infoCard) = ((string)of["tutorial"], (int?)of["infoCard"]);
            (feed.talisman, feed.talismanDone) = (of["talisman"]?.ToObject<string[]>(), (int?)of["talismanDone"] ?? 0);
            feed.notices.Clear(); feed.log.Clear(); feed.scan.Clear();
            foreach (var one in of["notices"] ?? new JArray()) feed.notices.Add(new ItemFeed.Notice { good = (bool)one[0], item = (int)one[1], text = (string)one[2], at = end - (double)one[3] });
            foreach (var one in of["log"] ?? new JArray()) feed.log.Add(new ItemFeed.LogLine { attacker = (string)one[0], victim = (string)one[1], item = (int)one[2], team = (int)one[3], failed = (bool)one[4], at = end - (double)one[5] });
            foreach (var one in of["scan"] ?? new JArray()) feed.scan.Add(new ItemFeed.Scan { playerId = (string)one[0], slots = one[1].ToObject<int[]>() });
        }

        internal static async void Run()
        {
            var arguments = Environment.GetCommandLineArgs();
            string Value(string name) { int at = Array.IndexOf(arguments, name); return at >= 0 && at + 1 < arguments.Length ? arguments[at + 1] : null; }
            if (Value("-dev-display") is not { } path) return;
            try
            {
                Application.runInBackground = true;
                DriveInput.ForceTouch = Array.IndexOf(arguments, "-dev-touch") >= 0;
                (QualitySettings.vSyncCount, Application.targetFrameRate) = (0, -1);
                await Content.Open();
                JObject file = JObject.Parse(File.ReadAllText(path)), places = JObject.Parse(File.ReadAllText(Value("-dev-places")));
                var only = Value("-dev-only")?.Split(',');
                string folder = Value("-dev-out");
                Directory.CreateDirectory(folder);
                Time.captureDeltaTime = Step / 1000f;
                var ground = new GameObject("Ground", typeof(Canvas)).GetComponent<Canvas>();
                (ground.renderMode, ground.sortingOrder) = (RenderMode.ScreenSpaceOverlay, 20000);
                var behind = UiKit.Stretch("Picture", ground.transform).gameObject.AddComponent<RawImage>();
                if (Value("-dev-ground") is { } picture) { var texture = new Texture2D(2, 2); texture.LoadImage(File.ReadAllBytes(picture)); behind.texture = texture; }
                else behind.color = WebUi.Hex(0x4f6f8f);
                var route = places["route"].Select(point => new Vector2(-(float)point[0], (float)point[1])).ToArray();
                foreach (var (name, scene) in (JObject)file["scenes"])
                {
                    if (only != null && !only.Contains(name)) continue;
                    await Play(file, (JObject)scene, places, route, async word => await Shoot(Path.Combine(folder, name + word + ".png")));
                    Debug.Log($"Dev display: {name}");
                }
                if (only == null || only.Contains("random"))
                {
                    var canvas = Hud();
                    bool over = false;
                    RandomTeams.Show(canvas.transform, () => over = true);
                    Time.captureDeltaTime = 0;
                    foreach (int ms in new[] { 260, 520, 1300, 2400 })
                    {
                        while (Time.unscaledTime < notice + ms / 1000f) await Awaitable.NextFrameAsync();
                        await Shoot(Path.Combine(folder, $"random-{ms}.png"));
                    }
                    while (!over) await Awaitable.NextFrameAsync();
                }
                Application.Quit();
            }
            catch (Exception error) { Debug.LogException(error); Application.Quit(1); }
        }

        static float notice;

        static RaceHud Hud()
        {
            var hud = RaceHud.Create();
            hud.GetComponent<Canvas>().sortingOrder = 20001;
            hud.Menus.Hide();
            notice = Time.unscaledTime;
            return hud;
        }

        static async Awaitable Play(JObject file, JObject scene, JObject places, Vector2[] route, Func<string, Awaitable> shoot)
        {
            var race = new Made(file, scene, places);
            var hud = Hud();
            Parts.Race = race;
            double end = (double?)scene["ms"] ?? 65000;
            float since = (float?)scene["since"] ?? 1000, bannerAge = (float?)scene["bannerAge"] ?? 0, teamFull = (float?)scene["teamFull"] ?? -1;
            string banner = (string)scene["banner"];
            var items = scene["feed"] != null ? Parts.NewItemDisplay?.Invoke() : null;
            // The room before the start: not everybody has loaded, the card is there.
            bool start = scene["song"] != null;
            if (start) (race.Race.startAt, race.Race.loadedIds, RaceHud.Song) = (null, race.Race.loadedIds.Skip(2).ToArray(), (string)scene["song"]);
            hud.SetRace(Content.Track(race.Race.trackId), (string)file["kart"], race.Own.member.name);
            hud.SetRoute(route);
            hud.SetBestLap(0);
            hud.SetCountdown("");
            hud.ShowComplete(false);
            var display = Parts.NewDisplay();
            display.Begin(race);
            hud.ShowRace(true, true);
            if (!start) { hud.SetCountdown("3"); hud.SetCountdown("GO!"); }
            foreach (var line in scene["chat"] ?? new JArray()) race.Tell((string)line[0], (string)line[1]);

            JObject feed = (JObject)scene["feed"], before = null;
            if (feed != null)
            {
                before = (JObject)feed.DeepClone();
                foreach (string gone in new[] { "infoCard", "startItemFlash", "overlay", "cloud" }) before.Remove(gone);
                before.Merge(scene["before"] ?? new JObject());
            }
            foreach (var (number, change) in scene["change"] as JObject ?? new JObject())
            {
                var racer = race.racers[int.Parse(number)];
                if ((int?)change["finish"] is { } ms) (racer.finished, racer.finishMs) = (true, ms);
                (racer.silent, racer.departed) = ((bool?)change["dis"] ?? false, (bool?)change["out"] ?? false);
                racer.shown = !((bool?)change["out"] ?? false);
            }
            if ((double?)scene["deadline"] is { } left) race.Race.finishDeadline = end + left;
            if (banner == "retire") race.Race.finishDeadline = end - bannerAge;
            if (banner == "raceOver") race.Race.raceOverAt = end - bannerAge;
            if (scene["change"]?["0"]?["finish"] != null && banner == "finish") race.Race.finishDeadline = end + 9000;
            var slots = scene["speedSlots"]?.ToObject<int[]>() ?? new[] { -1, -1 };
            var state = new KartState { lap = 2, laps = 3, lapsDone = 1, slotCapacity = slots.Length, boosterSlots = slots.Count(id => id >= 0),
                speedSlot0 = slots[0], speedSlot1 = slots.Length > 1 ? slots[1] : -1, speedSlot2 = slots.Length > 2 ? slots[2] : -1,
                gaugeRatio = 0.4f, speedKmh = 187, chargeSpeedKmh = 200, wallSpeedKmh = 150, instantUsableRatio = 0.5f };
            var (place, aim) = (race.Own.position, race.Own.rotation * Vector3.forward);
            (state.position, state.forward, state.up, state.right) = (place, aim, Vector3.up, Vector3.Cross(Vector3.up, aim));
            var fed = new ItemFeed();
            double length = 2400 + Math.Max(since, bannerAge), beginning = end - length;
            for (double at = beginning; ; at = Math.Min(at + Step, end))
            {
                race.now = at;
                if (at > beginning + 200) hud.SetCountdown("");
                state.raceMs = (int)at;
                if (banner == "lap") (state.lap, state.lapsDone) = at >= end - bannerAge ? (2, 1) : (1, 0);
                if ((int?)scene["finished"] is { } done && (banner == "raceOver" ? at >= end - 2300 : at >= end - bannerAge)) (state.finishMs, state.done, race.Own.finished, race.Own.finishMs) = (done, 1, true, done);
                race.TeamGauge = teamFull >= 0 && at < end - teamFull ? 1 : (float?)scene["teamGauge"] ?? 0;
                hud.Show(state, 31230);
                display.Show(race, state);
                if (items != null)
                {
                    Fill(fed, at < end - since ? before : feed, end, at);
                    items.Show(fed);
                }
                if (at >= end) break;
                await Awaitable.NextFrameAsync();
            }
            while (Cover.Loading > 0) await Awaitable.NextFrameAsync();
            if (scene["results"] != null)
            {
                race.Race.results = file["results"].Select((row, i) => new RaceResult { playerId = $"p{i + 1}", rank = i + 1, elapsedMs = (long?)row["elapsedMs"], points = (long)row["points"], titles = row["titles"]?.ToObject<string[]>() ?? Array.Empty<string>() }).ToArray();
                race.Race.rewards = file["results"].Select((row, i) => (i, of: row["reward"])).Where(row => row.of != null).ToDictionary(row => $"p{row.i + 1}", row => new RaceReward { exp = (long)row.of[0], lucci = (long)row.of[1], coupon = (long)row.of[2], koin = (long)row.of[3] });
                if (race.Team) (race.Race.winningTeam, race.Race.teamScores) = (1, new() { [1] = (long)file["teamScores"][0], [2] = (long)file["teamScores"][1] });
                hud.ShowComplete(false);
                display.ShowResults(race, () => { });
                hud.ShowRace(true, false);
                for (int ms = 0; ms < 2000; ms += Step) await Awaitable.NextFrameAsync();
            }
            float speed = Time.timeScale;
            await shoot("");
            Time.timeScale = speed;
            display.End();
            items?.Hide();
            Parts.Race = null;
            UnityEngine.Object.Destroy(hud.gameObject);
            await Awaitable.NextFrameAsync();
        }

        static async Awaitable Shoot(string path)
        {
            await Awaitable.EndOfFrameAsync();
            var part = new Texture2D(Screen.width, Screen.height, TextureFormat.RGB24, false);
            part.ReadPixels(new Rect(0, 0, Screen.width, Screen.height), 0, 0);
            File.WriteAllBytes(path, part.EncodeToPNG());
            UnityEngine.Object.Destroy(part);
        }
    }
}
#endif
