using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// One race with others, from the room's start signal to the way back into the room: loads the track and everybody's karts,
    /// drives the own one with the physics and shows the others from their motion frames. RaceGame gives way for its time.
    /// Everything moves in ticks of 16 ms, also the others; the picture is between the last two ticks of all of them.
    /// </summary>
    public sealed partial class MultiRace : MonoBehaviour, IRaceView
    {
        /// <summary>A racer with what is behind them: the frames of the others, the kart in the scene.</summary>
        sealed class Driver
        {
            public Racer racer;
            public PackData chassis;
            public KartView view;
            public RemoteFleet.Kart kart;  // null for oneself
            public bool celebrated;
            public Vector3 before, now;
            public Quaternion turnBefore = Quaternion.identity, turnNow = Quaternion.identity;
            public readonly MultiRaceRules.Slipstream slipstream = new();
            public KartParameters? parameters;
        }

        /// <summary>Around GO the forward key sets off the start boost; a kart that drives by itself waits until that is over.</summary>
        const int StartBoostWindow = 100;
        const double CountdownMs = 3000;
        const float ResultSeconds = 5;

        static MultiRace current;

        RaceGame game;
        IRaceLink link;
        RaceHud hud;
        TrackView track;
        TrackShow show;
        RaceSounds sounds;
        RacePhysics physics;
        RemoteFleet fleet;
        IRaceDisplay display;
        IItemRace items;
        IItemScene scene;
        IItemDisplay itemDisplay;
        AwardStand stand;
        Driver own;
        Driver[] drivers = Array.Empty<Driver>();
        readonly List<Racer> roster = new(), ranked = new();
        readonly Dictionary<string, Racer> byId = new();
        readonly Queue<(MotionFrame frame, double at)> heard = new();

        bool givenWay, running, closed, leaving, resultsShown, naturalFinish, raceOver, wasInBackground;
        string trouble, flaw;
        /// <summary>What the service's clock is ahead of this client's, fixed when the loading is done.</summary>
        double clock;
        double tickAt, chargedAt, finishedAt, goShownAt;
        double? startAt, flownFrom;
        KartState previous, state;
        RaceState race;
        KartKeys held;
        readonly KeyboardDrift drift = new();
        bool resetAsked, forwardAnew, rolling, changeAsked;
        float teamCharge;
        int teamCharges;
        long teamGauges;
        float steer;
        KartKeys pressed;
        Action tellLoading;
        Vector4 fog, fogColor;
        /// <summary>What is told before the loading screen.</summary>
        RectTransform notices;
        CancellationToken over;

        // ---- IRaceView

        public IRaceLink Link => link;
        public RaceSnapshot Race => link.Room.race;
        /// <summary>None before the race is over (the network's list is empty until then).</summary>
        RaceResult[] Results => Race.results is { Length: > 0 } results ? results : null;
        public bool Team => link.Room.Team;
        public bool Items => link.Room.Items;
        public Racer Own => own.racer;
        public IReadOnlyList<Racer> Racers => ranked;
        public Racer Of(string playerId) => playerId != null && byId.TryGetValue(playerId, out var racer) ? racer : null;
        public double RaceMs => startAt is { } start ? Now - start : -60000;
        public float TeamGauge => race.teamGauge;
        public Camera Camera => game.Camera;

        /// <summary>
        /// This client's clock: milliseconds, the same all through a frame, never backwards. It takes the even steps of the picture's
        /// time but is held to the real one, from which that strays on a busy computer (200 ms in two minutes were seen).
        /// </summary>
        internal static double Now
        {
            get
            {
                if (Time.frameCount == clockFrame) return frameTime;
                clockFrame = Time.frameCount;
                double even = frameTime + Time.unscaledDeltaTime * 1000, off = Real - even;
                return frameTime = Math.Max(frameTime, Math.Abs(off) > 50 ? Real : even + off * 0.1);
            }
        }
        static double frameTime;
        static int clockFrame = -1;
        /// <summary>The physics wants more than 6 seconds on its clock.</summary>
        static double Real => (System.Diagnostics.Stopwatch.GetTimestamp() - began) * 1000.0 / System.Diagnostics.Stopwatch.Frequency + 10000;
        static readonly long began = System.Diagnostics.Stopwatch.GetTimestamp();

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        /// <summary>Development only: the keys of each tick instead of the player's, and a look at each tick (DevRace).</summary>
        internal static Func<MultiRace, double, KartKeys> DevKeys;
        internal static Action<MultiRace, double> DevTick;
        internal static bool DevFail;
        internal static float DevWait;
        internal IEnumerable<(Racer racer, KartView view)> DevViews => drivers.Select(driver => (driver.racer, driver.view));
        internal RacePhysics DevPhysics => physics;
        internal RemoteFleet DevFleet => fleet;
        internal KartState DevState => state;
        internal RaceState DevRaceState => race;
        internal double DevClock => clock;
        internal double DevMoved => link.ServerNow - Real - clock;
        internal static MultiRace DevCurrent => current;
        internal static bool DevOver => current && current.resultsShown;
        internal void DevAskReset() => resetAsked = true;
        internal void DevAct(int motion) => Act(motion);
        internal void DevAskToLeave() => AskToLeave();
        internal void DevLeave() => Leave();
        internal bool DevRunning => running;
#endif

        internal static void Begin(RaceGame game, IRaceLink link)
        {
            if (current) current.Close();  // the results of the race before are still up
            current = new GameObject("Race").AddComponent<MultiRace>();
            current.Load(game, link);
        }

        // ---- loading

        async void Load(RaceGame stage, IRaceLink with)
        {
            (game, link, hud, over) = (stage, with, stage.Hud, destroyCancellationToken);
            link.Over += Over;
            link.Updated += Updated;
            link.Motion += Heard;
            link.TeamGauge += Gauge;
            if (link is RaceLink real) { real.Acted += Acted; real.Giant += HearGiant; real.Brave += HearBrave; }
            wasInBackground = Application.runInBackground;
            Application.runInBackground = true;  // the others race on
            (fog, fogColor) = (Shader.GetGlobalVector("_KartFog"), Shader.GetGlobalVector("_KartFogColor"));
            try
            {
                await game.GiveWay();
                if (closed) { game.TakeBack(); return; }
                givenWay = true;
                var room = link.Room;
                var entry = Content.Track(Race.trackId) ?? throw new InvalidDataException($"这个版本还没有赛道「{Race.trackId}」，请把游戏更新到最新版本");
                int done = 0, all = Race.roster.Length + 1;
                float fetched = 0;
                void Tell() => hud.Menus.ShowLoading($"游戏即将开始，稍等一下哦~。  {Race.loadedIds.Count(id => !Array.Exists(Race.roster, one => one.playerId == id && one.ai))}/{link.Room.members.Length}", (done + fetched) / all);
                mode = RoomGames.Mode(room, link.PlayerId);
                notices = UiKit.Stretch("Notices", hud.transform);
                if (Race.randomTeam) { var told = new AwaitableCompletionSource(); RandomTeams.Show(notices, told.SetResult); await told.Awaitable; Check(); }
                await GameShow.Introduce(this, notices, game.Address);
                Check();
                Destroy(notices.gameObject);
                (tellLoading = Tell)();
                Music.Prepare(entry.id);
                var award = AwardStand.Load(game.Address);
                var racers = Race.roster.Select(member => new Racer { member = member, own = member.playerId == link.PlayerId, lap = 1 }).ToList();
                var karts = racers.Select(racer => Fetch(racer.member)).ToArray();
                var scenery = await Content.Get("tracks", entry, game.Address, part => { if (!closed) { fetched = part; Tell(); } }, over);
                Check();
                track = TrackView.Create(new GamePack(scenery));
                if (mode == RaceMode.Brave) braveCourse = await Content.Get("items", Content.Item("brave") ?? throw new InvalidDataException("赛道资源不完整"), game.Address, stop: over);
                if (Items && Parts.LoadItemScene is { } more) await more(entry.id, game.Address, null);
                Check();
                (done, fetched) = (1, 0);
                Tell();
                for (int i = 0; i < karts.Length; i++)
                {
                    var parts = await karts[i];
                    Check();
                    var driver = new Driver { racer = racers[i] };
                    drivers = drivers.Append(driver).ToArray();
                    if (driver.racer.own) own = driver;
                    if (!Dress(driver, parts))
                    {
                        parts = await FetchPractice(driver.racer.member);
                        Check();
                        if (!Dress(driver, parts)) throw new InvalidDataException("赛车加载失败");
                    }
                    driver.view.gameObject.SetActive(false);
                    done++;
                    Tell();
                    await Awaitable.NextFrameAsync();
                    Check();
                }
                if (own == null) throw new InvalidDataException("你不在这局比赛的名单中。");
                await award;
                Check();
#if UNITY_EDITOR || DEVELOPMENT_BUILD
                if (DevFail) throw new IOException("加载失败的检查");
#endif
                play = GameShow.For(this);
                if (play?.Load(game.Address) is { } more2) await more2;
                Check();
                var driving = RoomGames.Driving(room);
                await SpeedLevels.Load(driving, game.Address);
                var tuning = RoomGames.Lent(Race, link.PlayerId) ? null : await game.Tuning(own.chassis, own.racer.member.equipment);
                Check();
                Prepare(room, scenery, driving, tuning);
                show = await TrackShow.Create(track, game.Camera, game.Follow, hud, game.Address, this);
                if (closed) show.Dispose();
                Check();
                sounds = new RaceSounds(own.chassis.Document.id, Worn(own.racer.member, RiderWear.PetSlot), entry.id, scenery.Document, game.Address);
                await sounds.Here();
                Check();
                // The frame that did all that was long; the clocks are compared in a short one.
                await Awaitable.NextFrameAsync();
                await Awaitable.NextFrameAsync();
                Check();
                Enter(entry);
#if UNITY_EDITOR || DEVELOPMENT_BUILD
                if (DevWait > 0) await Awaitable.WaitForSecondsAsync(DevWait);
#endif
                await link.Loaded();
            }
            catch (OperationCanceledException) { }
            catch (Exception error)
            {
                if (closed) return;
                Debug.LogWarning($"race: {error}");
                trouble = "比赛加载失败：" + Lobby.Tell(error);
                try { await link.LoadFailed(); }  // that ends it here
                catch (LobbyException) { }  // the service knows already
                Close(trouble);
            }
        }

        void Check() { if (closed) throw new OperationCanceledException(); }

        int Worn(RoomMember member, int slot) => Wears(member).itemIds.TryGetValue(slot, out int item) ? item : 0;

        async Awaitable<(PackData chassis, PackData rider, int character, WornItems items)> Fetch(RoomMember member)
        {
            int character = Worn(member, 1) > 0 ? Worn(member, 1) : 2;
            bool mine = member.playerId == link.PlayerId && !RoomGames.Lent(Race, member.playerId);
            var worn = Wears(member).itemIds;
            if (mine) worn = game.WithGarage(worn, Worn(member, 3));
            var items = await RiderWear.Fetch(worn, game.Address, mine);
            Check();
            try
            {
                if (Content.Kart(Worn(member, 3)) is { } entry) return await Fetch(entry, character, items, mine);
                Debug.LogWarning($"kart {Worn(member, 3)} is not in the catalogue");
            }
            catch (Exception error) when (error is IOException or InvalidDataException) { Debug.LogWarning($"kart {Worn(member, 3)}, driver {character}: {error.Message}"); }
            return await FetchPractice(member);
        }

        /// <summary>The practice kart, for whoever's own cannot be shown here.</summary>
        Awaitable<(PackData, PackData, int, WornItems)> FetchPractice(RoomMember member) => Fetch(Content.Kart(0), 2, null);

        async Awaitable<(PackData, PackData, int, WornItems)> Fetch(KartEntry entry, int character, WornItems items, bool mine = false)
        {
            var chassis = await Content.Get("karts", entry, game.Address, stop: over);
            if (await KartDriving.Load(int.Parse(entry.id), game.Address, items?.worn, mine) is { } missing && mine) flaw = missing;
            int linked = chassis.Document.linked;
            var rider = linked > 0 ? Content.Linked(linked) : Content.Rider(character, entry.pose) ?? Content.Rider(2, entry.pose);
            return (chassis, rider == null || chassis.Document.mount < 0 ? null : await Content.Get("riders", rider, game.Address, stop: over), character, items);
        }

        bool Dress(Driver driver, (PackData chassis, PackData rider, int character, WornItems items) parts)
        {
            var member = driver.racer.member;
            try
            {
                var paint = Content.Paint(Worn(member, 2));
                bool faint = Faint(driver.racer);
                if (parts.items != null) parts.items.through = faint;
                driver.view = KartView.Create(new GamePack(parts.chassis, paint) { Through = faint, Plate = Worn(member, KartPlate.Slot) }, parts.rider == null ? null
                    : new GamePack(parts.rider, parts.chassis.Document.linked > 0 ? paint : Content.Dye(MultiRaceRules.RiderDye(link.Room, member), parts.character)) { Through = faint });
                if (parts.items != null) driver.view.Dress(parts.items);
                driver.view.Racing = true;
                driver.chassis = parts.chassis;
                driver.racer.view = driver.view.transform;
                return true;
            }
            catch (Exception error) when (error is not OperationCanceledException)
            {
                Debug.LogWarning($"kart {parts.chassis.Document.id}, driver {parts.character}: {error}");
                return false;
            }
        }

        static KartParameters Parameters(PackData chassis) =>
            RacePhysics.Parameters(chassis.Bytes(chassis.Document.physicsKart).ToArray()) ?? throw new InvalidDataException("赛车的驾驶数据读不出来");

        void Prepare(RoomSnapshot room, PackData scenery, SoloMode driving, GarageTuning tuning)
        {
            int Place(Driver driver) => Race.startSlots != null && Race.startSlots.TryGetValue(driver.racer.member.playerId, out int slot) ? slot : driver.racer.member.slot;
            physics = new RacePhysics(Content.WriteScene(Course(scenery), own.chassis, driving, Worn(own.racer.member, RiderWear.PetSlot), tuning, room.speed), new RaceOptions
            {
                slot = Place(own), items = room.Items ? 1 : 0, team = room.Team ? 1 : 0, speed = room.speed, autoDualBoost = 1, mode = mode,
                itemBoosterBonusMs = room.Items ? ItemPassives.BoosterBonusMs(own.racer.member.equipment) : 0,
            }, Starts());
            foreach (var driver in drivers)
            {
                roster.Add(driver.racer);
                byId[driver.racer.member.playerId] = driver.racer;
                (driver.now, driver.turnNow) = (driver.before, driver.turnBefore) = physics.StartPose(Place(driver));
                (driver.racer.position, driver.racer.rotation) = (driver.now, driver.turnNow);
            }
            ranked.AddRange(roster);
            for (int i = 0; i < ranked.Count; i++) ranked[i].rank = i + 1;
            previous = state = physics.Kart;
        }

        void Enter(TrackEntry entry)
        {
            clock = link.ServerNow - Real;
            tickAt = Now;
            fleet = new RemoteFleet(drivers.Where(driver => driver != own).Select(driver => (driver.racer.member, RoomGames.MotionSlot(Race, driver.racer.member), Parameters(driver.chassis))),
                mode == RaceMode.Brawl, clock, physics.Road);
            foreach (var driver in drivers)
            {
                driver.kart = fleet.Of(driver.racer.member.playerId);
                driver.view.Around.Road = physics.Road;
                driver.view.Around.Others = driver != own;
                if (driver.view.Effects != null) (driver.view.Effects.Others, driver.view.Effects.Blurs) = (driver != own, false);
            }
            KartDriving.Enter(entry.id);
            Parts.Race = this;
            EnterGame();
            if (Items)
            {
                scene = Parts.NewItemScene?.Invoke(this, track);
                itemDisplay = Parts.NewItemDisplay?.Invoke();
                items = Parts.NewItemRace?.Invoke(this, physics, scene, itemDisplay);
            }
            game.Camera.cullingMask = ~0;
            game.Camera.farClipPlane = track.CameraFar;
            game.Camera.backgroundColor = Color.black;
            game.Follow.Restart();
            // The option for the dual booster is for the time attack only.
            (RaceHud.Song, RaceHud.AutoDualBoost) = (Music.Race(entry.id), true);
            hud.SetRace(entry, own.chassis.Document.id, own.racer.member.name);
            hud.SetRoute(Backwards ? Enumerable.Reverse(track.Route).ToArray() : track.Route);
            hud.SetBestLap(0);
            hud.SetCountdown("");
            hud.ShowComplete(false);
            hud.Laps = play?.Laps ?? true;
            display = Parts.NewDisplay?.Invoke();
            display?.Begin(this);
            play?.Begin(WebUi.Wanted ? ((DesktopHud)RaceHud.Current).Over : UiKit.Stretch("Show", hud.Game));
            hud.Menus.Hide();
            hud.ShowRace(true, true);
            if (flaw != null) KartDriving.Tell(hud.transform, flaw);
            hud.Pause = AskToLeave;
            sounds.Begin(tickAt);
            running = true;
            Updated();
        }

        // ---- what the service says

        void Updated()
        {
            if (!running)
            {
                if (!closed) tellLoading?.Invoke();
                return;
            }
            fleet.SetRoom(link.Room);
            foreach (var driver in drivers) if (driver.kart != null) driver.racer.departed = driver.kart.Departed;
            if (startAt == null && Race.startAt is { } start) physics.Schedule((startAt = start - clock).Value);
            if (startAt != null && !EndOpen) physics.End(GameEnd() - clock, Race.raceOverAt - clock, Results != null || Race.results != null && link.Room.phase == "finished");
            UpdateGame();
        }

        void Heard(MotionFrame frame) { if (running) heard.Enqueue((frame, Now)); }

        void Gauge(JObject gauge)
        {
            if (!running || (int)gauge["team"] != own.racer.Team || (long)gauge["sequence"] <= teamGauges || link.Room.phase != "racing") return;
            teamGauges = (long)gauge["sequence"];
            physics.TeamGauge((float)gauge["target"]);
        }

        void Over(string reason)
        {
            // The room may go home while the results are still looked at.
            if (reason == null && trouble == null && resultsShown) return;
            Close(trouble ?? reason);
        }

        // ---- the ticks

        void Update()
        {
            if (!running) return;
            var keys = Keys();
            double now = Now;
            while (running && tickAt + physics.TickMs <= now)
            {
                tickAt += physics.TickMs;
                Tick(tickAt, keys, now);
            }
            if (!running) return;
            Settle();
            Draw(now);
        }

        /// <summary>What is typed into the chat drives no kart.</summary>
        static bool Typing => EventSystem.current && EventSystem.current.currentSelectedGameObject is { } focused && focused
            && focused.TryGetComponent<InputField>(out var field) && field.isFocused;

        KartKeys Keys()
        {
            bool typing = Typing, told = GameWindow.Open;
            if (told) { if (DriveInput.PausePressed() || UnityEngine.InputSystem.Keyboard.current is { } board && (board.enterKey.wasPressedThisFrame || board.numpadEnterKey.wasPressedThisFrame)) GameWindow.Close(); }
            else if (!typing && DriveInput.PausePressed())
            {
                if (resultsShown) Back(); else if (leaving) Stay(); else AskToLeave();
            }
            bool small = DriveInput.TouchSmallBoost, reset = DriveInput.ResetPressed(), change = DriveInput.ChangePressed();
            DriveInput.TouchSmallBoost = false;
            bool driving = Application.isFocused && !leaving && !typing && !told && race.phase < 3;
            drift.Listen(driving);
            var keys = driving ? DriveInput.Read() : KartKeys.None;
            resetAsked |= driving && reset;
            forwardAnew |= driving && small;
            int ms = race.phase is 1 or 2 ? race.raceMs : int.MinValue;
            rolling |= ms > StartBoostWindow || small && ms >= -StartBoostWindow;
            bool autoForward = DriveInput.TouchForward && rolling && driving;
            if (autoForward && (keys & KartKeys.Reverse) == 0) keys |= KartKeys.Forward;
            drift.Sample(keys, autoForward ? KartKeys.Forward : KartKeys.None);
            changeAsked |= change && driving && race.phase == 2;
            if (!driving) { held = KartKeys.None; forwardAnew = changeAsked = false; }
            if (stand != null) Act(typing ? KartKeys.None : DriveInput.Read());
            steer = race.phase >= 3 ? 0 : drift.Steer(keys);
            return keys;
        }

        void ItemKeys(KartKeys keys)
        {
            if ((keys & KartKeys.Boost) != (held & KartKeys.Boost)) items.Use((keys & KartKeys.Boost) != 0);
            if ((keys & ~held & KartKeys.Swap) != 0) items.Swap();
            held = keys;
        }

        void Tick(double at, KartKeys keys, double now)
        {
            var changes = drift.Drain(ref keys, (now - at) * 0.001, forwardAnew && state.physicsState <= 2);
            while (heard.TryPeek(out var next) && next.at <= at)
            {
                heard.Dequeue();
                if (fleet.Receive(next.frame, next.at) && mode == RaceMode.Giant && !giantsOver) physics.GiantFlatten(next.frame.slot, next.frame.visualScaleMode);
            }
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            if (DevKeys != null)
            {
                changes = null;
                keys = race.phase < 3 ? DevKeys(this, at) : KartKeys.None;
                steer = drift.Steer(keys);
            }
#endif
            if (items != null && race.phase == 2 && changes != null)
            {
                foreach (var sample in changes) ItemKeys(sample);
                ItemKeys(keys);
                if (changeAsked) items.Change();
            }
            held = keys;
            pressed = race.phase < 3 ? keys : KartKeys.None;
            physics.Keys(at, keys, changes);
            forwardAnew = changeAsked = false;
            if (resetAsked) physics.AskReset();
            resetAsked = false;

            fleet.Update(at, race.phase < 2 || race.phase == 5 || raceOver);
            physics.ClearPeers();
            foreach (var driver in drivers)
            {
                if (driver.kart == null) continue;
                (driver.before, driver.turnBefore) = (driver.now, driver.turnNow);
                if (driver.kart.HasPose) (driver.now, driver.turnNow) = (driver.kart.Pose.position.Web.Unity, driver.kart.Pose.rotation.Unity);
                // Do not interpolate across the track on the tick of a reset or warp.
                if (driver.kart.Snapped) (driver.before, driver.turnBefore) = (driver.now, driver.turnNow);
                if (Touchable(driver.kart.playerId, at + clock) && fleet.PeerOf(driver.kart) is { } peer) physics.AddPeer(peer);
                Tell(driver, at);
            }
            Scale(at);
            items?.Update(at - (startAt ?? at + 60000));

            previous = state;
            race = physics.Step(at);
            if (physics.Fault is { } fault) { Stop(fault); return; }
            state = physics.Kart;
            StepGiants();
            Touch(at);
            play?.Tick(at);
            if (stand == null && show.Hear(physics.Track, physics.Items, SceneMs(at))) previous = state;
            Tell(own, at);
            if (race.phase == 2) sounds.TimeLeft(at, Race.finishDeadline - clock);
            sounds.Tick(at, physics.Handle, SoundState.Of(physics.Handle), state, physics.TickMs / 1000, physics.Track);
            sounds.Wake(own.slipstream.Gathering, own.slipstream.Pushed);
            Hear(race.events, at);
            Charge(at);
            if (closed) return;
            // After a hitch the ticks are made up for, but what was then is no news to anybody.
            if (now - at < 64) Send(at);
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            DevTick?.Invoke(this, at);
#endif
        }

        readonly List<double> freshDistances = new();
        readonly List<MultiRaceRules.Ahead> fresh = new();

        void Scale(double at)
        {
            if (race.phase != 2 || mode == RaceMode.Deathmatch)
            {
                foreach (var driver in drivers) driver.slipstream.Reset();
                physics.Scales(1, 1, 1, 1);
                return;
            }
            freshDistances.Clear();
            fresh.Clear();
            foreach (var driver in drivers)
            {
                if (driver.kart == null || !driver.kart.Fresh(at)) continue;
                if (driver.kart.Progress is { } progress) freshDistances.Add(progress.distance);
                fresh.Add(new MultiRaceRules.Ahead { playerId = driver.kart.playerId, position = driver.now, forward = driver.turnNow * Vector3.forward });
            }
            var (drag, steering, charger) = MultiRaceRules.CatchUp(physics.Distance, freshDistances);
            float draft = own.slipstream.Update(at, state.position, state.velocity.magnitude * 3.6f, fresh, own.parameters ??= Parameters(own.chassis), race.resetPhase is 1 or 2);
            RaceHud.Draft = draft > 1;
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            DevSounds.Wake(at, state, fresh, own.parameters.Value, race.resetPhase is 1 or 2, race.phase == 2 ? Race.finishDeadline - clock : null);
#endif
            physics.Scales(drag, steering, draft, charger);

            // How it looks for the others: each behind all but itself, of which the own kart is one.
            fresh.Add(new MultiRaceRules.Ahead { playerId = own.racer.member.playerId, position = state.position, forward = state.forward });
            bool crowd = fresh.Count > 9;
            crowdTurn = (crowdTurn + 1) % 3;
            for (int turn = 0; turn < drivers.Length; turn++)
            {
                var driver = drivers[turn];
                if (driver.kart == null || crowd && Skipped(driver, turn)) continue;
                int self = -1;
                for (int i = 0; i < fresh.Count; i++) if (fresh[i].playerId == driver.kart.playerId) self = i;
                if (self < 0) { driver.slipstream.Reset(); continue; }
                var there = fresh[self];
                fresh.RemoveAt(self);
                driver.slipstream.Update(at, there.position, driver.kart.SpeedKmh, fresh, driver.parameters ??= Parameters(driver.chassis), false);
                fresh.Insert(self, there);
            }
        }

        /// <summary>What the others' parts read of a racer, as of this tick.</summary>
        void Tell(Driver driver, double at)
        {
            var racer = driver.racer;
            if (driver.kart is not { } kart)
            {
                (racer.position, racer.rotation, racer.velocity, racer.speedKmh) = (state.position, state.Rotation, state.velocity, state.speedKmh);
                (racer.distance, racer.lap, racer.shown) = (physics.Distance, Mathf.Clamp(race.lap, 1, Mathf.Max(1, race.laps)), race.resetVisible != 0);
                if (race.finished != 0) (racer.finished, racer.finishMs) = (true, race.finishMs);
                return;
            }
            (racer.position, racer.rotation) = (driver.now, driver.turnNow);
            racer.shown = !kart.HasPose ? !kart.Departed : kart.Visible(at);
            (racer.silent, racer.unseen) = (kart.Silent, scene != null && scene.Opacity(racer.member.playerId) == 0);
            if (!kart.HasPose) return;
            (racer.velocity, racer.speedKmh) = (kart.Velocity, kart.Frame?.displaySpeedKmh ?? kart.SpeedKmh);
            if (kart.Progress is not { } progress) return;
            (racer.distance, racer.lap) = (fleet.Distance(kart, at), Mathf.Max(1, progress.lap));
            if (progress.finishMs is { } ms) (racer.finished, racer.finishMs) = (true, (int)ms);
        }

        void Hear(RaceEvent events, double at)
        {
            if (events == RaceEvent.None) return;
            bool Now(RaceEvent one) => (events & one) != 0;
            if (Now(RaceEvent.Three)) hud.SetCountdown("3");
            if (Now(RaceEvent.Two)) hud.SetCountdown("2");
            if (Now(RaceEvent.One)) hud.SetCountdown("1");
            if (Now(RaceEvent.Go)) { hud.SetCountdown("GO!"); goShownAt = at; }
            if (Now(RaceEvent.Lap | RaceEvent.FinalLap | RaceEvent.Finish)) hud.SetBestLap(race.bestLapMs);
            if (Now(RaceEvent.RaceOver)) raceOver = true;
            if (Now(RaceEvent.ResetRefused)) play?.Refused();
            if (Now(RaceEvent.Finish))
            {
                (naturalFinish, finishedAt) = (true, at);
                Report(race.finishMs, race.boosterCount, race.startBoosted != 0);
                hud.ShowComplete(true);
                if (mode is not (RaceMode.Runner or RaceMode.Blocker)) Music.Finish(Race.finishDeadline == null);
            }
            if (Now(RaceEvent.ForcedFinish) && (play?.Banners ?? true)) Music.Result(false);
            if (Now(RaceEvent.SlotsSwapped)) PageSounds.Play(PageSounds.Kind.slotChanger);
            if (Now(RaceEvent.Finish | RaceEvent.ForcedFinish))
            {
                items?.Cancel();
                if (leaving) Stay();
                hud.ShowRace(true, false);
            }
            if (Now(RaceEvent.Results)) ShowResults();
        }

        async void Report(int ms, int boosters, bool perfectStart)
        {
            try
            {
                await GiantsSent();
                if (!closed) await link.Finish(ms, boosters, Items ? perfectStart : null);
            }
            catch (LobbyException refused) { if (!closed && link.Room.phase != "finished") Close("多人比赛已停止：" + Lobby.Tell(refused)); }
        }

        async void Charge(double at)
        {
            if (!Team || Items || link.Room.speed == 4 || mode == RaceMode.Grip) return;
            teamCharge += physics.TakeTeamCharge();
            if (race.phase != 2 || !(teamCharge > 0) || at - chargedAt < 100) return;
            float charge = teamCharge;
            (teamCharge, chargedAt) = (0, at);
            try { await link.SendTeamCharge(charge, ++teamCharges); }
            catch (LobbyException refused) { if (!closed && link.Room.phase == "racing" && !naturalFinish) Close("多人比赛已停止：" + Lobby.Tell(refused)); }
        }

        void Send(double at)
        {
            if (race.phase == 5 || link.Room.phase == "finished" || !Race.loadedIds.Contains(link.PlayerId)) return;
            var frame = physics.Frame(at, clock);
            if (fleet.Recipients(at) is not { } to) return;
            frame.recipientMask = to;
            if (to != 0 || RoomGames.Arena(Gameplay)) link.Send(frame);
        }

        void Settle()
        {
            foreach (var finish in Race.finishes)
                if (Of(finish.playerId) is { } racer) (racer.finished, racer.finishMs) = (true, (int)finish.elapsedMs);
            MultiRaceRules.Rank(roster, ranked, racer => racer.own || Array.Find(drivers, driver => driver.racer == racer).kart.Progress != null, Results);
            if (Results == null) play?.Rank(ranked);
            // Whoever arrives cheers, whoever is out of time cries.
            foreach (var driver in drivers)
            {
                bool late = driver == own ? race.phase >= 3 && !naturalFinish
                    : Results is { } results && Array.Exists(results, result => result.playerId == driver.racer.member.playerId && result.elapsedMs == null);
                if (driver.celebrated || !driver.racer.finished && !late) continue;
                driver.celebrated = true;
                driver.view.Celebrate(driver.racer.finished);
            }
        }

        // ---- the picture

        /// <summary>The scene's clock: it stands still at nothing until 7 s before GO, as the physics has it.</summary>
        double SceneMs(double at) => startAt is { } start ? Math.Max(0, TrackView.SceneAtGo + at - start) : 0;

        void Draw(double now)
        {
            float at = (float)((now - tickAt) / physics.TickMs), seconds = Mathf.Min(Time.unscaledDeltaTime, 0.1f);
            // As in the solo race the physics' obstacles stand here, and the kart is shown up to a tick behind them.
            double sceneMs = SceneMs(now - physics.TickMs);
            var shown = RaceGame.Between(previous, state, at);
            if (stand != null) stand.Show(now, seconds, game.Camera, track);
            else
            {
                own.view.gameObject.SetActive(own.racer.shown && show.KartShown);
                var around = own.view.Around;
                (around.Running, around.Forward, around.Reverse) = (true, (pressed & KartKeys.Forward) != 0, (pressed & KartKeys.Reverse) != 0);
                foreach (var driver in drivers)
                {
                    if (startAt is { } start && now < start + 1000) driver.view.Count((float)(start - now) / 1000);
                    if (scene != null) driver.view.ShowBalloon(scene.BalloonVisible(driver.racer.member.playerId));
                    if (driver.view.Effects is not { } effects) continue;
                    (effects.Draft, effects.DraftBurst) = (driver.slipstream.Gathering, driver.slipstream.Pushed);
                    effects.Unseen = driver.racer.unseen;
                    effects.MagnetHidden = scene != null && scene.Pulling(driver.racer.member.playerId);
                }
                own.view.Show(shown, steer, seconds);
                if (own.view.PetCame) sounds.PetComes();
                foreach (var driver in drivers) if (driver.kart != null) Draw(driver, at, seconds);

                if (naturalFinish) RaceGame.Circle(game.Camera, shown, (float)(now - finishedAt) / 1000);
                else if (KartReady.Here && !(startAt - now <= CountdownMs))
                {
                    // Like the web client's it begins when the start becomes known, and "3" cuts it off when that was late.
                    if (startAt != null) flownFrom ??= now;
                    KartReady.Show((float)(now - (flownFrom ?? now)), shown, game.Camera);
                }
                else
                {
                    game.Camera.farClipPlane = track.CameraFar;
                    show.Look(Steady(shown), seconds, sceneMs);
                }
            }
            physics.SeenBy(game.Camera.transform);
            track.Show(sceneMs, game.Camera.transform);
            foreach (var driver in drivers) if (driver.view.gameObject.activeSelf) track.Arrange(driver.view, game.Camera.transform);
            show.Show(shown, own.view.transform, sceneMs);
            track.ShowWeather(now, state.section, game.Camera);
            sounds.Show(game.Camera.transform);
            if (goShownAt > 0 && now - goShownAt > 800) { hud.SetCountdown(""); goShownAt = 0; }
            if (naturalFinish && now - finishedAt > hud.ResultDelay * 1000) hud.ShowComplete(false);
            hud.Show(state, race.bestLapMs);
            items?.Present(RaceMs);
            KartDriving.Show(game.Camera, track);  // now that the karts are where the items throw them
            display?.Show(this, state);
            play?.Frame(now, seconds);
        }

        /// <summary>For the camera: it goes along with a kart that an item throws, but looks at it as if it did not spin or flip.</summary>
        KartState Steady(KartState shown)
        {
            if (items == null) return shown;
            if (scene != null) shown.position += scene.Lift(Link.PlayerId);
            var item = physics.Items;
            if (item.hasCameraBasis == 0) return shown;
            var turn = item.CameraRotation;
            (shown.right, shown.up, shown.forward) = (turn * Vector3.right, turn * Vector3.up, turn * Vector3.forward);
            return shown;
        }

        void Draw(Driver driver, float at, float seconds)
        {
            driver.view.gameObject.SetActive(driver.racer.shown && !driver.racer.unseen);
            var turn = Quaternion.Slerp(driver.turnBefore, driver.turnNow, at);
            var picture = new KartState
            {
                position = Vector3.Lerp(driver.before, driver.now, at), right = turn * Vector3.right, up = turn * Vector3.up, forward = turn * Vector3.forward,
                visualScale = driver.kart.VisualScale, wheelCompression = Vector4.one * 0.5f, eventScaleSecondary = Vector3.one,
            };
            float lean = 0;
            if (driver.kart.Frame is { } frame)
            {
                (picture.velocity, picture.speedKmh, picture.physicsState) = (driver.kart.Velocity, frame.displaySpeedKmh, frame.physicsState);
                (picture.dualBoosterMode, picture.dualBoosterState, picture.motionMode) = (frame.dualMode, frame.dualBoosterState, frame.motionMode);
                (picture.landingSequence, picture.collisionSequence, picture.collisionStrength) = (frame.landingSequence, frame.collisionSequence, frame.collisionStrength);
                (picture.visualScaleMode, picture.tireTransient, picture.forwardSpeed) = (frame.visualScaleMode, frame.tireTransient, frame.forwardSpeed);
                (picture.exceedActive, picture.motorcycleType) = (frame.instantAcceleration ? 1 : 0, frame.motorcycle ? 1 : 0);
                picture.chargerActive = frame.chargerActive ? 1 : 0;
                if (driver.view.Effects != null) driver.view.Effects.DualTeam = frame.dualTeam;
                lean = Math.Sign(frame.rawSteer);
                (driver.view.Around.Forward, driver.view.Around.Reverse) = (frame.frontLamp, frame.rearLamp);
            }
            driver.view.Show(picture, lean, seconds);
        }

        // ---- the end

        internal bool ResultsShown => resultsShown;

        void ShowResults()
        {
            if (resultsShown) return;
            resultsShown = true;
            game.AccountAfterRace();
            sounds.Results();
            hud.ShowComplete(false);
            hud.ShowRace(false, false);
            itemDisplay?.Hide();
            Settle();
            own.view.EndPet();
            if (play?.Results(Back) == true) return;
            if (play?.Stand ?? true) { Music.Podium(); if (AwardStand.Here) Award(); }
            if (display != null) display.ShowResults(this, Back); else Invoke(nameof(Back), ResultSeconds);
        }

        /// <summary>The winners on their stand: of teams all of the better one, else the first three who arrived.</summary>
        async void Award()
        {
            var results = Results ?? Array.Empty<RaceResult>();
            show.Reset();
            foreach (var driver in drivers)
            {
                driver.view.gameObject.SetActive(false);
                driver.view.Effects?.Reset();
            }
            stand = new AwardStand(Team, physics.StartPose(0), Views(results.Where(result => Team
                ? byId.TryGetValue(result.playerId, out var racer) && racer.Team == Race.winningTeam
                : result.rank <= 3 && result.elapsedMs != null).Select(result => result.playerId)), Now);
            var risen = await game.LevelUps(link.RaceId);
            if (!closed) stand.Rise(Views(risen), Now);
        }

        IEnumerable<(string, KartView)> Views(IEnumerable<string> players) =>
            players.Select(id => Array.Find(drivers, driver => driver.racer.member.playerId == id)).Where(driver => driver != null).Select(driver => (driver.racer.member.playerId, driver.view)).ToArray();

        KartKeys acting;

        /// <summary>A winner cheers with forward and leans with left and right, and the others see it.</summary>
        void Act(KartKeys keys)
        {
            KartKeys down = keys & ~acting, up = acting & ~keys;
            acting = keys;
            // A kart's own character does not lean.
            bool linked = own.chassis.Document.linked > 0;
            if ((down & KartKeys.Forward) != 0) Act(12);
            if ((down & KartKeys.Left) != 0 && !linked) Act(4);
            if ((down & KartKeys.Right) != 0 && !linked) Act(5);
            if ((up & (KartKeys.Left | KartKeys.Right)) != 0) Act(3);
        }

        async void Act(int motion)
        {
            if (!stand.Act(link.PlayerId, motion) || link is not RaceLink real) return;
            try { await real.Act(motion); }
            catch (LobbyException) { }  // the room went home in this moment
        }

        void Acted(string playerId, int motion) => stand?.Act(playerId, motion);

        async void Back()
        {
            if (closed || leaving) return;
            leaving = true;
            try { if (!link.Ended) await link.Return(); }
            catch (LobbyException refused)
            {
                // The room may have gone home in this moment, with the answer lost on the way.
                await Awaitable.NextFrameAsync();
                if (!closed && !link.Ended) trouble = Lobby.Tell(refused);
            }
            Close(trouble);
        }

        /// <summary>The race goes on behind this page, as nobody can stop it for the others.</summary>
        void AskToLeave()
        {
            if (leaving || resultsShown) return;
            leaving = true;
            items?.Cancel();
            hud.ShowRace(true, false);
            hud.Menus.ShowLeave(Stay, Leave);
        }

        void Stay()
        {
            if (closed || !leaving) return;
            leaving = false;
            hud.Menus.Hide();
            hud.ShowRace(true, race.phase < 3);
        }

        async void Leave()
        {
            try { await link.Leave(); }
            catch (LobbyException refused) { if (!closed && !link.Ended) game.Notice("退出失败：" + Lobby.Tell(refused)); return; }
            Close(null);
        }

        /// <summary>The race cannot go on for this player (KartPhysics.Fault): as in the web he leaves the room and is told why.</summary>
        async void Stop(string fault)
        {
            running = false;
            Debug.LogError($"{link.Room.trackId}: {fault}");
            try { await link.Leave(); }
            catch (LobbyException refused) { if (!closed && !link.Ended) game.Notice("退出失败：" + Lobby.Tell(refused)); }
            Close("多人比赛已停止：" + fault);
        }

        void OnDisable() => drift.Listen(false);

        void OnApplicationFocus(bool here)
        {
            if (here || !running) return;
            drift.Listen(false);
            held = KartKeys.None;
            forwardAnew = changeAsked = false;
            physics.LetGo();
            items?.Cancel();
        }

        /// <summary>The end, for whatever reason: shows the room again.</summary>
        void Close(string reason)
        {
            if (closed) return;
            Close();
            if (Parts.BackToRoom != null) Parts.BackToRoom(reason); else game.GoHome(reason);
        }

        /// <summary>Gives everything back to RaceGame.</summary>
        void Close()
        {
            if (closed) return;
            if (running) Music.Silence();
            (closed, running) = (true, false);
            link.Over -= Over;
            link.Updated -= Updated;
            link.Motion -= Heard;
            link.TeamGauge -= Gauge;
            if (link is RaceLink real) { real.Acted -= Acted; real.Giant -= HearGiant; real.Brave -= HearBrave; }
            if (Parts.Race == this as IRaceView) Parts.Race = null;
            play?.Dispose();
            display?.End();
            items?.Dispose();
            itemDisplay?.Hide();
            if (scene != null) scene.Dispose(); else if (Items) ItemFiles.Forget();
            stand?.Dispose();
            foreach (var driver in drivers)
            {
                if (!driver.view) continue;
                driver.view.Effects?.Reset();
                Destroy(driver.view.gameObject);
            }
            if (notices) Destroy(notices.gameObject);
            KartDriving.Show(game.Camera, null);  // what burnt in the last picture goes out
            show?.Dispose();
            sounds?.Dispose();
            if (track) Destroy(track.gameObject);
            physics?.Dispose();
            Shader.SetGlobalVector("_KartFog", fog);
            Shader.SetGlobalVector("_KartFogColor", fogColor);
            Application.runInBackground = wasInBackground;
            RaceHud.Draft = false;
            hud.SetCountdown("");
            hud.ShowComplete(false);
            hud.Laps = true;
            if (current == this) current = null;
            if (givenWay) game.TakeBack();
            Destroy(gameObject);
        }

        // When the program ends its things go by themselves, in no order that Close could keep to.
        void OnApplicationQuit() => closed = true;
        void OnDestroy() => physics?.Dispose();
    }
}
