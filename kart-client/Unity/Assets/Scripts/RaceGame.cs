using System;
using System.Collections.Generic;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>The race that is set up, for the pages that tell of it.</summary>
    public sealed class RaceEntry { public string track, trackTitle, kartTitle; public int laps, crashes, boosters; }

    /// <summary>One time attack race: loads it, counts down, runs the physics in whole ticks and shows the result.</summary>
    public sealed class RaceGame : MonoBehaviour
    {
        enum Phase { Loading, Home, Countdown, Racing, Finished, Watching }

        const float CountdownSeconds = 3;
        const int StartBoostWindow = 100;
        internal const string FirstTrack = "village_R01";
        static string TrackKey => Server.Place + ".track";

        [SerializeField] Camera raceCamera;

        RaceEntry race;
        TrackEntry wanted, loaded;
        SoloMode driven = new(SoloMode.Standard, false);  // how the physics that is there drives
        PackData trackData, kartData;
        Outfit worn;
        LobbyDrivers drivers;
        string kartTitle;
        bool settingUp, physicsStale = true;
        JToken kept;  // what the garage had done to the kart when its physics were made
        double sceneMs, heardAt;
        KartPhysics physics;
        TrackView track;
        TrackShow show;
        RaceSounds sounds;
        GameObject verdict;
        KartView kart;
        DriveCamera follow;
        RaceHud hud;
        OnlinePages online;
        KartState previous, current;
        Phase phase;
        bool paused;
        float clock, untilGo, sinceGo, finishedAt;
        /// <summary>The keys of the countdown: milliseconds before GO and what was held from then on, pair by pair.</summary>
        readonly List<int> early = new();
        readonly KeyboardDrift drift = new();
        PlayBooster play;
        bool forwardAnew;
        int best, results, slot;

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        /// <summary>Development only: keys for each tick instead of the player's (see DevReplay).</summary>
        internal Func<int, KartKeys> DevKeys;
        internal (Func<int, KartKeys> keys, int version) DevRecording;
        void UseRecordedPhysics()
        {
            if (DevKeys != null && DevKeys == DevRecording.keys) physics.ReplayPhysics(DevRecording.version);
        }
        /// <summary>Development only: forward is pressed so many ms before GO, and held.</summary>
        internal int? DevEarly;
        /// <summary>Development only: the small boost button is pressed so many ms before GO, while the kart drives by itself.</summary>
        internal int? DevSmall;
        internal bool DevSettle;
        internal KartState DevState => current;
        internal KartPhysics DevPhysics => physics;
        internal bool DevAtHome => phase == Phase.Home;
        internal bool DevAtTitle { get; private set; }
        internal void DevStart() => StartRace();
        internal string DevTrack => loaded?.id;
        internal string DevKart => kartTitle;
        internal bool DevRacing => phase is Phase.Countdown or Phase.Racing && !settingUp;
        internal void DevHome() => GoHome();
        internal void DevHandIn(int ms) => online.Settle(loaded.id, driven, ms, "测试", 3, 7);
        internal void DevRace(string track, int kart) { phase = Phase.Loading; OnlinePages.DevOutfit = new Outfit(kart, kart % 2 == 0 ? 2 : 3, 4, 6); RaceOn(Content.Track(track)); }
        internal void DevPause(bool on) => Pause(on);
        internal Server DevAccount => online.DevAccount;
        internal OnlinePages DevOnlinePages => online;
        internal SoloTask DevTaskNow => task;
        internal void DevTask(SoloTask one) => RaceOn(one);
        /// <summary>What was driven up to now counts as the best run of the track.</summary>
        internal void DevBest(int ms)
        {
            Records.Keep(driven.Key(race.track), ms, kartTitle);
            SoloGhost.Keep(driven.Key(race.track), Driven(ms));
        }
        /// <summary>Ends the race at once, as if the kart had arrived.</summary>
        internal void DevFinish() { (current.done, current.finishMs) = (1, current.raceMs); Finish(); }
        int devTick;
#endif

        public void SetCamera(Camera value) => raceCamera = value;

        async void Start()
        {
            try { await StartGame(); }
            catch (Exception error) { PageError(error); }
        }

        bool firstPage = true;
        DriftLoading intro;

        void CloseIntro()
        {
            if (intro) intro.CloseIntro();
            intro = null;
        }

        internal void FirstPageReady()
        {
            if (!firstPage) return;
            CloseIntro();
            DriftLoading.Starting = false;
            KartBase.Updates.Running();
            firstPage = false;
        }

        void PageError(Exception error)
        {
            CloseIntro();
            Debug.LogException(error);
            if (firstPage) KartBase.Updates.Failed("游戏资源加载失败，请重启后重试");
            else hud.Menus.ShowError("游戏加载失败，请重试", false);
        }

        async Awaitable StartGame()
        {
            Application.targetFrameRate = Application.isMobilePlatform ? 60 : -1;
            QualitySettings.vSyncCount = Application.isMobilePlatform ? 0 : 1;
            Screen.sleepTimeout = SleepTimeout.NeverSleep;
            Current = this;
            hud = RaceHud.Create();
            hud.Pause = PauseRace;
            (hud.Menus.StartRace, hud.Menus.Restart) = (StartRace, Restart);
            hud.Menus.Resume = () => Pause(false);
            hud.Menus.Home = GoHome;
            hud.Menus.RaceOn = RaceOn;
            hud.Menus.RaceTask = RaceOn;
            hud.Menus.Dress = async () => await Dress(online.Outfit, null);
            hud.Menus.Best = track => Records.Best(SoloMode.Ready.Key(track));
            online = OnlinePages.Create(hud.Menus, GoHome);
            GameOptions.Kept = () => { if (kart) GameOptions.Apply(kart); };
            raceCamera.transparencySortMode = TransparencySortMode.Orthographic;  // by the depth along the view, as the web client does
            raceCamera.allowMSAA = false;
            follow = raceCamera.gameObject.AddComponent<DriveCamera>();
            if (Parts.Lobby != null) Parts.Lobby.RaceStarting += link => MultiRace.Begin(this, link);
            await DriftLoading.Prepare();
            if (!this) return;
            // The original base leaves its loading canvas up until FirstPageReady.
            // Keep the launcher's confirmation and failure handling intact.
            if (Application.version == "1.1.0") intro = DriftLoading.Launch(transform);
            hud.Menus.ShowLoading("正在读取资源目录", 0.1f);
            await Content.Open();
            if (intro) intro.Set(DriftLoading.Local("正在加载道具", "Loading items", "아이템 로딩 중"), .64f);
            try { await ItemPicture.Open(); }
            catch (Exception missing) when (KartBase.Files.DevFolder != null) { Debug.LogWarning($"no item pictures: {missing.Message}"); }
            wanted = (WebUi.Wanted ? null : Content.Track(PlayerPrefs.GetString(TrackKey))) ?? Content.Track(FirstTrack) ?? Content.Tracks[0];
            if (intro) await intro.FinishIntro();
            hud.Menus.ShowLoading("正在登录", 0.2f);
            await online.Resume();
            GoHome();
        }

        // ---- what is raced: the track, and the kart with its driver

        /// <summary>Sets up the wanted track and what is worn, as far as they are not there yet. `mode` is how it is driven; the pages do not mind.</summary>
        async Awaitable SetUp(SoloMode mode)
        {
            var outfit = dressed ?? online.Outfit;
            physicsStale |= !mode.Equals(driven) || !JToken.DeepEquals(online.Kept(outfit.kart), kept);
            if (track && kart && loaded == wanted && worn.Equals(outfit) && !physicsStale && flaw == null) return;
            phase = Phase.Loading;
            hud.ShowRace(false, false);
            if (!track || loaded != wanted)
            {
                var entry = wanted;
                string size = Content.Here(entry) ? "" : $"（{entry.bytes / 1048576f:0.0} MB）";
                hud.Menus.ShowLoading($"正在{(size == "" ? "读取" : "下载")}赛道  {entry.title}{size}", 0.05f);
                var data = await Content.Get("tracks", entry, online.Address, done => hud.Menus.ShowLoading($"正在下载赛道  {entry.title}{size}", 0.05f + 0.5f * done));
                hud.Menus.ShowLoading($"正在搭建赛道  {entry.title}", 0.6f);
                await Awaitable.NextFrameAsync();
                var built = TrackView.Create(new GamePack(data));
                var shows = await TrackShow.Create(built, raceCamera, follow, hud, online.Address);
                show?.Dispose();
                show = shows;
                if (track) Destroy(track.gameObject);
                (track, trackData, loaded, physicsStale) = (built, data, entry, true);
                hud.Menus.Track = entry.id;
                PlayerPrefs.SetString(TrackKey, entry.id);
                raceCamera.farClipPlane = track.CameraFar;
                raceCamera.backgroundColor = Color.black;
                hud.SetRoute(track.Route);
            }
            await Dress(outfit, text => hud.Menus.ShowLoading(text, 0.85f));
            if (physicsStale)
            {
                physics?.Dispose();
                physics = null;
                await SpeedLevels.Load(mode, online.Address);
                kept = online.Kept(outfit.kart);
                physics = new KartPhysics(Content.WriteScene(trackData, kartData, mode, Pet(worn), await GarageTuning.Load(int.Parse(kartData.Document.id), kept)));
                RaceHud.Mode = driven = mode;
                physicsStale = false;
            }
            KartDriving.Enter(loaded.id);
            best = Records.Best(driven.Key(loaded.id));
            hud.SetRace(loaded, kartData.Document.id, online.DriverName);
            race = new RaceEntry { track = loaded.id, trackTitle = loaded.title, laps = loaded.laps, kartTitle = kartTitle };
        }

        /// <summary>What the garage has done to a kart of the player's, for the driving among others.</summary>
        internal Awaitable<GarageTuning> Tuning(PackData kart, RoomEquipment worn) => GarageTuning.Load(int.Parse(kart.Document.id), online.Kept(int.Parse(kart.Document.id), worn.kartSerial));

        static int Pet(Outfit outfit) => outfit.worn?.GetValueOrDefault(RiderWear.PetSlot) ?? 0;

        /// <summary>Puts the kart with its driver into the view. A kart that cannot be shown here is stood in for by the practice kart.</summary>
        async Awaitable Dress(Outfit outfit, Action<string> tell)
        {
            if (kart && worn.Equals(outfit) && flaw == null) return;
            var asked = outfit;
            var entry = Content.Kart(outfit.kart);
            string trouble = entry == null ? "装备的车还不能在这里用，先换成练习车" : null;
            PackData chassis = null, driver = null;
            WornItems items = null;
            async Awaitable Fetch(KartEntry entry)
            {
                tell?.Invoke($"正在{(Content.Here(entry) ? "读取" : "下载")}赛车  {entry.title}");
                if (tell == null && !Content.Here(entry)) online.Notice($"正在下载 {entry.title}…");
                chassis = await Content.Get("karts", entry, online.Address);
                int linked = chassis.Document.linked;
                driver = chassis.Document.mount < 0 ? null : await Content.LoadRider(outfit.character, entry.pose, outfit.Uniform, online.Address, linked);
            }
            try { if (entry != null) await Fetch(entry); }
            catch (Exception error) when (error is System.IO.IOException or System.IO.InvalidDataException)
            {
                Debug.LogWarning($"kart {outfit.kart}, driver {outfit.character}: {error.Message}");
                trouble = $"{error.Message}，先换成练习车";
            }
            if (trouble != null)
            {
                outfit = new Outfit(outfit.kart, 2, outfit.paint, outfit.dye, outfit.worn);
                await Fetch(entry = Content.Kart(0));
            }
            if (outfit.worn != null) items = await RiderWear.Fetch(outfit.worn, online.Address);
            string missing = await KartDriving.Load(int.Parse(entry.id), online.Address, outfit.worn);
            await Awaitable.NextFrameAsync();
            if (tell == null && !asked.Equals(online.Outfit)) return;  // tried on, and left while it was fetched
            var built = KartView.Create(new GamePack(chassis, Content.Paint(outfit.paint)) { Plate = outfit.Plate }, driver == null ? null
                : new GamePack(driver, chassis.Document.linked > 0 ? Content.Paint(outfit.paint) : Content.Dye(outfit.dye, outfit.character)));
            if (items != null) built.Dress(items);
            built.Around.Road = (Vector3 from, Vector3 movement, out Vector3 point, out Vector3 normal) => physics.Road(from, movement, out point, out normal);
            if (WebUi.Wanted) GameOptions.Apply(built);
            if (kart) Destroy(kart.gameObject);
            if (kartData == null || kartData.Document.id != chassis.Document.id || Pet(outfit) != Pet(worn)) physicsStale = true;
            // After a failure the next page asks again.
            foreach (var part in built.GetComponentsInChildren<Transform>(true)) part.gameObject.layer = KartStage.Layer;
            (kart, kartData, kartTitle, worn) = (built, chassis, entry.title, trouble == null ? outfit : dressed ?? online.Outfit);
            if (trouble != null) online.Notice(trouble);
            flaw = missing;
        }

        /// <summary>The sounds for what is set up come by themselves.</summary>
        void Listen()
        {
            sounds?.Dispose();
            sounds = new RaceSounds(kartData.Document.id, Pet(worn), loaded.id, trackData.Document, online.Address);
        }

        /// <summary>Sets up and tells whether it worked. After a failure the track before stays. `sounding`: with the sounds, for a race that begins now.</summary>
        async Awaitable<bool> Ready(SoloMode mode, bool sounding)
        {
            if (settingUp) return false;
            settingUp = true;
            try
            {
                try
                {
                    await SetUp(mode);
                    Listen();
                    if (sounding) await sounds.Here();
                    return true;
                }
                catch (Exception error) when (loaded != wanted)
                {
                    Debug.LogWarning($"track {wanted.id}: {error}");
                    wanted = loaded ?? Content.Track(FirstTrack) ?? Content.Tracks[0];
                    await SetUp(mode);
                    Listen();
                    online.Notice(error is System.IO.IOException ? error.Message : "这条赛道打不开");
                    return false;
                }
            }
            catch (Exception error)
            {
                Debug.LogException(error);
                hud.Menus.ShowError(error.Message, false);
                return false;
            }
            finally { settingUp = false; }
        }

        void RaceOn(TrackEntry entry) => RaceOn(new SoloTask { track = entry, mode = SoloMode.Ready, Rivals = server => SoloGhost.Load(SoloMode.Ready.Key(entry.id), server) });

        static string SongsFor(SoloTask task, TrackEntry track) => task?.formula != null ? "formula" : track.id;

        async void RaceOn(SoloTask task)
        {
            shelved = task.aside ? shelved ?? wanted : null;
            (wanted, dressed) = (task.track, task.mission?.outfit);
            Music.Prepare(SongsFor(task, wanted));
            if (WebUi.Wanted || !track || loaded != wanted) hud.Menus.ShowLoading("", 0);
            if (!await Ready(task.mode, true)) { if (physics != null && !settingUp) GoHome(); return; }
            NoGhost();
            try
            {
                if (task.mission != null) RaceHud.Ghosts = await task.mission.Load(loaded, track, online.Address);
                else if (task.Rivals != null) RaceHud.Ghosts = await task.Rivals(online.Address);
            }
            catch (Exception error) when (error is System.IO.IOException or System.IO.InvalidDataException)
            {
                Debug.LogWarning($"rivals on {wanted.id}: {error.Message}");
                GoHome();
                online.Notice(error.Message);
                return;
            }
            this.task = task;
            if (WebUi.Wanted) await ((DesktopMenus)hud.Menus).Loaded();
            if (kart.Effects is { } effects) effects.Tuning = int.Parse(kartData.Document.id) is > 0 and var its ? await KartTuning.Load(kept, its, online.Address) : null;
            Restart();
            if (flaw != null) KartDriving.Tell(hud.transform, flaw);
        }

        TrackEntry shelved;  // the chosen track, while a task is raced that leaves it as it is
        string flaw;  // the kart's effects are not all there: they are asked for again before the next race

        /// <summary>What is raced for; between the races null.</summary>
        SoloTask task;
        /// <summary>Who drives what in a mission, in place of what the player wears.</summary>
        Outfit? dressed;

        static void NoGhost() { foreach (var ghost in RaceHud.Ghosts) ghost.Dispose(); RaceHud.Ghosts = Array.Empty<SoloGhost>(); }

        Ksv Driven(int ms) => SoloGhost.Driven(race.track, driven.speed, ms, worn, online.DriverName, slot);

        async void GoHome()
        {
            try { await ShowHome(); }
            catch (Exception error) { PageError(error); }
        }

        /// <summary>The start screen, with the kart on the start line behind it. Without a login it is the title instead.</summary>
        async Awaitable ShowHome()
        {
            if (Instead != null) { Instead(); return; }
            if (settingUp) return;
            NoGhost();
            var ended = task;
            task = null;
            ended?.Watch?.End();
            ended?.mission?.Close();
            hud.SetMission(null);
            dressed = null;
            hud.SetCountdown("");
            sounds?.End();
            if (shelved != null) (wanted, shelved) = (shelved, null);
            if (online.Entered)
            {
                await Ready(driven, false);
                if (physics == null || physicsStale)
                {
                    CloseIntro();
                    if (firstPage) KartBase.Updates.Failed("游戏资源加载失败，请重启后重试");
                    return;  // the page tells why
                }
                ToStartLine();
                phase = Phase.Home;
            }
            hud.ShowComplete(false);
            hud.ShowRace(false, false);
            bool enter = online.MayEnter();
            if (enter)
            {
                Music.Open(online.Address);
                PageSounds.Open();
                hud.Menus.ShowHome(race, best = hud.Menus.Best(loaded.id));
                ended?.Back?.Invoke(ended.outcome);
            }
            FirstPageReady();
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            DevAtTitle = !enter;
#endif
        }

        // ---- races with others (Online/MultiRace.cs) have the picture to themselves

        internal static RaceGame Current { get; private set; }
        internal Camera Camera => raceCamera;
        internal DriveCamera Follow => follow;
        internal RaceHud Hud => hud;
        internal string Address => online.Address;
        internal Awaitable<string[]> LevelUps(string raceId) => online.LevelUps(raceId);
        internal void AccountAfterRace() => online.RaceOver();
        internal void Notice(string text) => online.Notice(text);
        /// <summary>What the player wears in a room, with what the garage has put on this kart and the room does not tell: its flame, and the coating.</summary>
        internal Dictionary<int, int> WithGarage(IReadOnlyDictionary<int, int> worn, int its)
        {
            var (all, seen) = (new Dictionary<int, int>(worn), online.Outfit.kart == its ? online.Outfit.worn : null);
            int Seen(int slot) => seen?.GetValueOrDefault(slot) ?? 0;
            all[KartDriving.FlameSlot] = Seen(KartDriving.FlameSlot);
            foreach (int slot in new[] { KartDriving.CoatSlot, KartDriving.XunCoatSlot }) if (all.GetValueOrDefault(slot) == 0) all[slot] = Seen(slot);
            return all;
        }

        internal async Awaitable GiveWay()
        {
            while (settingUp) await Awaitable.NextFrameAsync();
            settingUp = true;
            results++;
            paused = false;
            phase = Phase.Loading;
            raceCamera.allowMSAA = false;
            show?.Reset();
            sounds?.End();
            if (track) track.gameObject.SetActive(false);
            if (kart) kart.gameObject.SetActive(false);
            hud.ShowRace(false, false);
        }

        /// <summary>Where the pages' way home leads when they lie over the picture of who has it.</summary>
        internal Action Instead;
        internal OnlinePages Online => online;

        /// <summary>The kart as the open page wants to see it, while somebody else has the picture.</summary>
        internal void StandKart()
        {
            if (!kart || !KartStage.Current) return;
            if (!kart.gameObject.activeSelf) kart.gameObject.SetActive(true);
            kart.Show(KartStage.Idle, 0, Time.deltaTime);
            KartStage.Current.Take(kart);
        }
        internal void HideKart() { if (kart) kart.gameObject.SetActive(false); }

        internal void TakeBack()
        {
            settingUp = false;
            hud.Pause = PauseRace;
            if (physics == null || !track) return;  // GoHome sets it up; or the game is quit
            track.gameObject.SetActive(true);
            raceCamera.farClipPlane = track.CameraFar;
            raceCamera.backgroundColor = Color.black;
            hud.SetRoute(track.Route);
            hud.SetRace(loaded, kartData.Document.id, online.DriverName);
            KartDriving.Enter(loaded.id);
            Listen();
            ToStartLine();
            phase = Phase.Home;
            hud.ShowRace(false, false);
        }

        /// <summary>The way out of a race with others when there are no pages for its room.</summary>
        internal void GoHome(string reason)
        {
            GoHome();
            if (reason != null) online.Notice(reason);
        }

        void PauseRace() { if (phase is Phase.Countdown or Phase.Racing) Pause(true); }

        void ToStartLine()
        {
            results++;
            hud.ShowComplete(false);
            if (verdict) Destroy(verdict);
            paused = false;
            RaceHud.AutoDualBoost = !WebUi.Wanted || GameOptions.Current.on["dualBoostAuto"];
            physics.AutoDualBoost(RaceHud.AutoDualBoost);
            RaceHud.DriverColor = RaceHud.ColorOf(worn.dye, worn.character);
            // The first place on the start line that no ghost has.
            slot = 0;
            while (Array.Exists(RaceHud.Ghosts, ghost => ghost.Slot == slot)) slot++;
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            if (DevKeys != null && task?.mission == null) slot = 0;
            UseRecordedPhysics();
#endif
            physics.StartAt(slot);
            FormulaRace.Take(physics, task?.formula, hud);
            SoloMission.Take(physics, task?.mission, hud, raceCamera);
            physics.Reset();
            task?.mission?.Start(kart);
            for (int i = 0; i < RaceHud.Ghosts.Length; i++) RaceHud.Ghosts[i].Join(physics, i);
            show.Reset();
            previous = current = physics.State;
            kart.ResetPose();
            follow.Restart();
            hud.SetBestLap(0);
            hud.SetCountdown("");
        }

        /// <summary>From the start screen, which comes without waiting for the sounds.</summary>
        async void StartRace()
        {
            if (physics == null || settingUp || physicsStale) return;
            settingUp = true;
            if (!sounds.AllHere) hud.Menus.ShowLoading("正在读取声音", 0.9f);
            await sounds.Here();
            settingUp = false;
            Restart();
        }

        void Restart()
        {
            if (physics == null || settingUp || physicsStale) return;
            drift.Listen(false);
            if (task == null || task.Back == null && !SoloMode.Ready.Equals(driven)) { RaceOn(loaded); return; }
            task.outcome = default;
            ToStartLine();
            track.BeginWeather();
            RaceHud.Song = Music.Race(SongsFor(task, loaded));
            if (task.Watch != null)
            {
                hud.ShowRace(false, false);
                hud.Menus.Hide();
                kart.gameObject.SetActive(false);
                (raceCamera.cullingMask, raceCamera.allowMSAA) = (~0, false);
                if (drivers) drivers.gameObject.SetActive(false);
                phase = Phase.Watching;
                task.Watch.Leave = GoHome;
                task.Watch.Begin(hud);
                return;
            }
            hud.SetRace(loaded, kartData.Document.id, online.DriverName);  // the card stands from the first moment
            hud.SetMission(task.mission);
            hud.ShowRace(true, true);
            hud.Menus.Hide();
            phase = Phase.Countdown;
            untilGo = CountdownSeconds + (KartReady.Here ? KartReady.Seconds : 0);
            best = Records.Best(driven.Key(loaded.id));
            SoloGhost.Begin(current);
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            devTick = 0;
#endif
            clock = sinceGo = 0;
            early.Clear();
            forwardAnew = false;
            play = default;
            sounds.Begin(TrackView.SceneAtGo - untilGo * 1000);
        }

        void Pause(bool on)
        {
            paused = on;
            if (on) { drift.Listen(false); forwardAnew = false; }
            if (on) sounds.Pause();
            hud.ShowRace(true, !on);
            if (on) hud.Menus.ShowPause(); else hud.Menus.Hide();
        }

        void OnApplicationPause(bool away) { if (away && phase is Phase.Racing or Phase.Countdown && !paused) Pause(true); }
        void OnApplicationFocus(bool here) { if (!here) { drift.Listen(false); forwardAnew = false; } }
        void OnDisable() => drift.Listen(false);

        void Update()
        {
            bool focused = Application.isFocused;
            drift.Listen(phase is Phase.Racing or Phase.Countdown && !paused && focused);
            if (phase == Phase.Loading) return;
            if (WebUi.Wanted && (phase != Phase.Home || online.SoundKeys)) SoundMix.Keys();
            if (phase == Phase.Watching) { task.Watch.Show(raceCamera, follow, track, hud, Mathf.Min(Time.deltaTime, 0.1f)); return; }
            if (DriveInput.PausePressed())
            {
                if (hud.Menus.EditingTouch) hud.Menus.Back();
                else if (phase == Phase.Finished && task?.formula != null) { }  // the others are still under way
                else if (phase is Phase.Finished or Phase.Home) hud.Menus.Back();
                else if (!WebUi.Wanted || phase == Phase.Racing) Pause(!paused);  // the web client's countdown cannot be stopped
            }
            if (!hud.Menus.EditingTouch && (hud.Menus.AtHome || !WebUi.Wanted && (paused || phase == Phase.Finished && !hud.Menus.Once)) && DriveInput.ConfirmPressed())
            {
                if (!hud.Menus.AtHome) { if (physics?.Fault != null) GoHome(); else Restart(); }
                else
                {
                    if (WebUi.Wanted) PageSounds.Play(PageSounds.Kind.start);
                    hud.Menus.StartRace?.Invoke();
                }
            }
            var formula = FormulaRace.Current;
            if (formula != null) (formula.Running, formula.Paused) = (phase == Phase.Racing && !paused, paused);
            if (paused) { sounds?.Follow(); return; }

            var keys = focused ? DriveInput.Read() : KartKeys.None;
            if (formula != null) keys = formula.Without(keys);
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            if (DevSmall is { } moment && phase == Phase.Countdown && untilGo * 1000 <= moment) (DriveInput.TouchSmallBoost, DevSmall) = (true, null);
#endif
            bool smallBoost = focused && DriveInput.TouchSmallBoost;
            DriveInput.TouchSmallBoost = false;
            bool itself = DriveInput.TouchForward && (keys & (KartKeys.Reverse | KartKeys.Forward)) == 0;
            if (focused && DriveInput.TouchForward && (keys & KartKeys.Reverse) == 0)
            {
                if (phase == Phase.Racing) forwardAnew |= smallBoost;
                keys |= KartKeys.Forward;
            }
            float deltaTime = Mathf.Min(Time.deltaTime, 0.1f);
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            if (DevEarly is { } ms && phase == Phase.Countdown) (keys, itself) = (untilGo * 1000 <= ms ? KartKeys.Forward : KartKeys.None, false);
#endif
            if (phase is Phase.Countdown or Phase.Racing)
            {
                drift.Sample(keys, DriveInput.TouchForward ? KartKeys.Forward : KartKeys.None, formula?.ConsumedSpace == true);
            }
            if (phase == Phase.Countdown) CountDown(keys, deltaTime, smallBoost, itself);
            else if (phase == Phase.Racing) Drive(keys, deltaTime);
            else if (phase == Phase.Finished) { if (task?.formula != null) AwaitOthers(deltaTime); else RollOut(); }
            if (phase == Phase.Loading) return;
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            if (DevKeys != null && phase == Phase.Racing) keys = DevKeys(devTick);
#endif

            var shown = Between(previous, current, clock / physics.TickSeconds);
            float steer = drift.Steer(keys);
            if (phase == Phase.Finished)
            {
                // The kart stands; its driver goes on.
                (shown.velocity, shown.forwardSpeed, shown.speedKmh, shown.physicsState, shown.exceedActive) = (Vector3.zero, 0, 0, 0, 0);
                steer = 0;
            }
            bool pedals = phase != Phase.Finished;
            (kart.Around.Running, kart.Around.Forward, kart.Around.Reverse) = (phase != Phase.Home, pedals && (keys & KartKeys.Forward) != 0, pedals && (keys & KartKeys.Reverse) != 0);
            kart.Around.Floats = phase == Phase.Home && KartStage.Current is { floats: true };
            kart.Racing = phase != Phase.Home;
            if (phase == Phase.Countdown) kart.Count(untilGo);
            if (task?.formula != null) task.formula.Between = Mathf.Clamp01(clock / physics.TickSeconds);
            kart.Show(task?.formula?.Flaming(shown) ?? shown, steer, deltaTime);
            if (phase != Phase.Home || !WebUi.Wanted) kart.ShowRider(phase != Phase.Home || hud.Menus.Showcase);  // PresentLobby does it there
            if (phase == Phase.Home) kart.Depart();
            kart.gameObject.SetActive(phase == Phase.Home ? hud.Menus.KartShown : phase != Phase.Racing || show.KartShown);
            // The obstacles of the physics are where the kart is shown: between its last two ticks.
            sceneMs = phase switch
            {
                Phase.Countdown => TrackView.SceneAtGo - untilGo * 1000,
                Phase.Racing => TrackView.SceneAtGo + Math.Max(0, current.raceMs + (clock - physics.TickSeconds) * 1000),
                _ => sceneMs + Time.deltaTime * 1000,
            };
            // The web client's race renderer smooths no edges; smoothed ones show the far side of the sparks' pictures as dotted lines.
            // Only the phone's start screen, which is no picture of the web client's, has them.
            (raceCamera.cullingMask, raceCamera.allowMSAA) = (~0, phase == Phase.Home && !WebUi.Wanted);
            if (drivers) drivers.gameObject.SetActive(phase == Phase.Home);
            if (phase == Phase.Home) PresentLobby(shown);
            else if (phase == Phase.Finished) Present(shown);
            else if (phase == Phase.Countdown && untilGo > CountdownSeconds) KartReady.Show((KartReady.Seconds + CountdownSeconds - untilGo) * 1000, shown, raceCamera);
            else
            {
                raceCamera.farClipPlane = track.CameraFar;
                show.Look(task?.mission?.Steady(shown) ?? shown, deltaTime, sceneMs);
            }
            physics.SeenBy(raceCamera.transform);
            foreach (var ghost in RaceHud.Ghosts) ghost.Show(sceneMs - TrackView.SceneAtGo, deltaTime);
            track.Show(sceneMs, raceCamera.transform);
            if (phase != Phase.Home || !WebUi.Wanted) track.Arrange(kart, raceCamera.transform);
            foreach (var ghost in RaceHud.Ghosts) track.Arrange(ghost.View, raceCamera.transform);
            if (phase != Phase.Home) task?.mission?.Show(sceneMs - TrackView.SceneAtGo, shown, phase != Phase.Finished);
            if (phase == Phase.Home && KartStage.Current) KartDriving.Show(KartStage.Current.View, null); else KartDriving.Show(raceCamera, track);
            show.Show(shown, kart.transform, sceneMs);
            track.ShowWeather(sceneMs, current.section, raceCamera);
            if (kart.PetCame) sounds?.PetComes();
            sounds?.Show(raceCamera.transform);
            RaceHud.TeamGauge = driven.team && current.boosterUnlimited == 0 ? physics.TeamGauge : null;
            hud.Show(current, best);
        }

        /// <summary>
        /// The view of the mobile game's start screen: level, the empty kart right of the middle where its driver stands. Both are
        /// where the page wants them, so the view keeps the measure of Menus.LobbyScale.
        /// </summary>
        void PresentLobby(in KartState state)
        {
            if (WebUi.Wanted)
            {
                // The pages of the desktop cover the view and show the kart in a place of their own.
                raceCamera.cullingMask = 0;
                if (KartStage.Current) KartStage.Current.Take(kart); else if (HomeRoom.Current) HomeRoom.Current.Take(kart); else kart.gameObject.SetActive(false);
                return;
            }
            const float distance = 6.6f, height = 1.2f, reach = 0.33f;
            bool showcase = hud.Menus.Showcase;
            float aside = showcase ? 0 : 1.3f, ahead = loaded.id == FirstTrack ? 60 : 0;
            // Up the road from the start line, past the gantry with its pictures, looking along the street.
            var place = state.position + state.forward * ahead;
            var turn = Quaternion.LookRotation(state.forward, Vector3.up) * Quaternion.Euler(0, 180, 0);
            var view = raceCamera.transform;
            view.position = place + turn * new Vector3(aside, height, distance);
            view.rotation = turn * Quaternion.Euler(0, 180, 0);
            raceCamera.fieldOfView = 2 * Mathf.Rad2Deg * Mathf.Atan(reach / hud.Menus.LobbyScale);
            // Where the ground is seen at a pixel of the page.
            Vector3 Ground(Vector2 at)
            {
                var spot = (hud.Menus.Middle + new Vector2(at.x - 640, 360 - at.y) * (1.25f * hud.Menus.LobbyScale)) * (2 * reach / hud.Menus.LobbyScale / hud.Menus.Height);
                var way = view.rotation * new Vector3(spot.x, spot.y, 1);
                return view.position + way * (height / Mathf.Max(0.05f, -way.y));
            }
            var booth = hud.Menus.Booth;
            if (booth) booth.Take(kart);
            kart.transform.SetPositionAndRotation(showcase ? place : Ground(hud.Menus.KartSpot), turn * Quaternion.Euler(0, showcase ? Time.time * 24 : booth ? -booth.Yaw : -34, 0));
            if (!drivers) drivers = new GameObject("Drivers").AddComponent<LobbyDrivers>();
            drivers.Show(hud.Menus.Drivers, online.Address, Ground, turn);
            if (!showcase) return;
            // In the middle between the side bar and the cards.
            float half = Mathf.Tan(raceCamera.fieldOfView * Mathf.Deg2Rad / 2) * raceCamera.aspect * distance;
            view.position += view.right * (half * 0.32f);
        }

        /// <summary>Behind the result: the kart from the front, right of the rows, with a slow sway.</summary>
        void Present(in KartState state)
        {
            if (WebUi.Wanted)
            {
                Circle(raceCamera, state, Time.time - finishedAt);
                return;
            }
            var turn = Quaternion.LookRotation(state.forward, Vector3.up) * Quaternion.Euler(0, 32 + 14 * Mathf.Sin(Time.time * 0.4f), 0);
            var view = raceCamera.transform;
            view.position = state.position + turn * new Vector3(0, 2, 7);
            view.LookAt(state.position + Vector3.up * 0.9f);
            view.rotation *= Quaternion.Euler(1, -4, 0);  // clear of the cards at the left
            raceCamera.fieldOfView = 42;
        }

        /// <summary>The web client's finish: once round the kart, from behind.</summary>
        internal static void Circle(Camera camera, in KartState state, float seconds)
        {
            var turn = Quaternion.LookRotation(state.forward, Vector3.up) * Quaternion.Euler(0, seconds * 72, 0);
            var view = camera.transform;
            view.position = state.position + turn * new Vector3(0, 2.6f, -6.5f);
            view.LookAt(state.position + Vector3.up * 1.1f);
            camera.fieldOfView = 55;
        }

        /// <summary>`small`: the button of the small boost was pressed; `itself`: nobody holds forward, the kart drives by itself.</summary>
        void CountDown(KartKeys keys, float deltaTime, bool small, bool itself)
        {
            untilGo -= deltaTime;
            current = play.Over(previous, keys, true, deltaTime);
            int left = Mathf.Max(0, Mathf.CeilToInt(untilGo));
            if (untilGo <= CountdownSeconds) sounds.Count(left, TrackView.SceneAtGo - Mathf.Max(0, untilGo) * 1000);
            sounds.Tick(TrackView.SceneAtGo - Mathf.Max(0, untilGo) * 1000, physics.Handle, SoundState.Waiting(physics.Handle), current, deltaTime, TrackState.Quiet);
            if (untilGo > 0)
            {
                if (untilGo <= CountdownSeconds) hud.SetCountdown(left.ToString());
                int beforeGo = Mathf.RoundToInt(untilGo * 1000);
                foreach (var sample in drift.Drain(keys)) Note(beforeGo, sample, false, DriveInput.TouchForward);
                Note(beforeGo, keys, small, itself);
                return;
            }
            // As in the web client the keys of the countdown count, too: forward pressed within 0.1 s of GO is the start boost, and forward over a held drift key takes it away.
            if (early.Count > 0)
            {
#if UNITY_EDITOR || DEVELOPMENT_BUILD
                UseRecordedPhysics();
#endif
                physics.Start(early);
                task?.mission?.Gone();
            }
            phase = Phase.Racing;
            forwardAnew |= small && DriveInput.TouchForward;
            Drive(keys, -untilGo);
        }

        void Note(int beforeGo, KartKeys keys, bool small, bool itself)
        {
            var before = early.Count > 0 ? (KartKeys)early[^1] : KartKeys.None;
            void Add(int ms, KartKeys held) { early.Add(ms); early.Add((int)held); }
            // The small boost button lets go of forward and presses it anew. Driving by itself never earns the start boost.
            if (small && (keys & before & KartKeys.Forward) != 0) Add(beforeGo, before &= ~KartKeys.Forward);
            if (keys != before) Add(itself && !small && (before & KartKeys.Forward) == 0 ? Mathf.Max(beforeGo, StartBoostWindow + 1) : beforeGo, keys);
        }

        void Drive(KartKeys keys, float deltaTime)
        {
            sinceGo += deltaTime;
            hud.SetCountdown(sinceGo < 0.8f ? "GO!" : "");
            if (DriveInput.ResetPressed()) physics.Rescue();
            if (task?.mission?.items != null && DriveInput.ChangePressed()) task.mission.Change();
            clock += deltaTime;
            while (clock >= physics.TickSeconds)
            {
                clock -= physics.TickSeconds;
                previous = current;
                var stepKeys = keys;
                var changes = drift.Drain(ref stepKeys, clock, forwardAnew && current.physicsState <= 2);
#if UNITY_EDITOR || DEVELOPMENT_BUILD
                if (DevKeys != null) { stepKeys = DevKeys(devTick++); changes = null; }
#endif
                if (task?.mission is { } mission) mission.Step(stepKeys, changes);
                else physics.Step(stepKeys, changes);
                forwardAnew = false;
                if (physics.Fault is { } fault) { Stop(fault); return; }
                current = play.Over(physics.State, stepKeys, false, physics.TickSeconds);
                SoloGhost.Note(current);
                if (current.lapsDone != previous.lapsDone) hud.SetBestLap(physics.BestLap);
                if (show.Hear(physics.Track, physics.Items, TrackView.SceneAtGo + current.raceMs)) previous = current;
                heardAt = TrackView.SceneAtGo + current.raceMs + (current.Finished ? physics.TickSeconds * 1000 : 0);  // its clock stops one tick early
                sounds.Tick(heardAt, physics.Handle, SoundState.Of(physics.Handle), current, physics.TickSeconds, physics.Track);
                if (task?.formula?.Tick() == false) { GoHome(); return; }
                if (task is { limitMs: > 0 } && current.raceMs > task.limitMs) { task.outcome.timedOut = true; GoHome(); return; }
                if (current.done == 0) continue;
                Finish();
                return;
            }
        }

        /// <summary>The web's game stops here for good, and so does this race; the next one runs again.</summary>
        void Stop(string fault)
        {
            Debug.LogError($"{race.track} at {current.raceMs} ms: {fault}");
            // The picture stands behind the box, as in the web.
            (phase, paused, clock) = (Phase.Finished, true, 0);
            hud.ShowRace(false, false);
            hud.Menus.ShowStopped();
        }

        /// <summary>The kart that is shown stands at the finish, but it is heard rolling out as in the web client, where nobody holds it.</summary>
        void RollOut()
        {
            while (heardAt < sceneMs && current.Finished)
            {
                if (task?.mission is { } mission) mission.Step(KartKeys.None); else physics.Step(KartKeys.None);
                sounds.Tick(heardAt += physics.TickSeconds * 1000, physics.Handle, SoundState.Of(physics.Handle), physics.State, physics.TickSeconds, physics.Track);
            }
        }

        /// <summary>极速方程 goes on for those behind.</summary>
        void AwaitOthers(float deltaTime)
        {
            for (clock += deltaTime; clock >= physics.TickSeconds; clock -= physics.TickSeconds)
            {
                physics.Step(KartKeys.None);
                sounds.Tick(heardAt += physics.TickSeconds * 1000, physics.Handle, SoundState.Of(physics.Handle), physics.State, physics.TickSeconds, physics.Track);
                if (!task.formula.Tick()) { GoHome(); return; }
            }
        }

        void Finish()
        {
            finishedAt = Time.time;
            (race.crashes, race.boosters) = (current.crashes, current.boosters);
            phase = Phase.Finished;
            clock = 0;
            previous = current;
            if (!current.Finished) { hud.ShowRace(false, false); hud.Menus.ShowError("赛车掉出了赛道", true); return; }
            var laps = physics.LapTimes();
            // The physics books a lap at the end of its tick but the finish at its start; keep the sum equal to the total.
            int earlier = 0;
            for (int i = 0; i < laps.Length - 1; i++) earlier += laps[i];
            if (laps.Length > 0) laps[^1] = current.finishMs - earlier;
            int before = best;
            if (task?.mission is { } mission) { Settle(mission, laps, before); return; }
            var done = task;
            bool own = done.Judge == null && done.formula == null, record = own && (best == 0 || current.finishMs < best);
            task.outcome = new SoloOutcome { finished = true, ms = current.finishMs, crashes = current.crashes, boosters = current.boosters };
            bool won = task.Judge?.Invoke(current.finishMs) ?? (best == 0 || current.finishMs < best);
            kart.Celebrate(won);
            if (done.Judge != null) verdict = MissionShow.Show(hud, won);
            // The song asks for the old record, also when the task was something else.
            if (done.formula == null) Music.Result(best == 0 || current.finishMs < best);
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            if (DevKeys != null && !DevSettle) record = false;
#endif
            if (record)
            {
                best = current.finishMs;
                Records.Keep(driven.Key(race.track), best, kartTitle, race.crashes, race.boosters);
                SoloGhost.Keep(driven.Key(race.track), Driven(best));
                if (done.Back == null) task = null;  // the next start fetches the new ghost
                PlayerPrefs.Save();
            }
            if (done.formula != null) done.formula.Arrived = true;
            (hud.Menus.Once, hud.Menus.Mission) = (done.Back != null, null);
            ShowResultSoon(current.finishMs, laps, before, record, done.Judge != null && !won);
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            if (DevKeys != null && !DevSettle) return;
#endif
            if (done.Line != null) done.Line(done.outcome, Driven(current.finishMs));
            else if (own) online.Settle(race.track, driven, current.finishMs, kartTitle, current.crashes, current.boosters);
        }

        /// <summary>The end of a mission: its verdict at once, and it is no run for the records.</summary>
        void Settle(SoloMission mission, int[] laps, int before)
        {
            var forced = mission.Forced;
            int ms = forced == null ? current.finishMs : (int)mission.RaceMs;
            bool cleared = forced != false && mission.Met(ms);
            task.outcome = new SoloOutcome { finished = forced != false, cleared = cleared, ms = ms, crashes = current.crashes, boosters = current.boosters };
            kart.Celebrate(cleared);
            Music.Result(forced ?? (before == 0 || ms < before));
            verdict = MissionShow.Show(hud, cleared);
            if (forced != false) task.Line?.Invoke(task.outcome, null);
            (hud.Menus.Once, hud.Menus.Mission) = (true, (mission.Title, cleared));
            if (forced != false) ShowResultSoon(ms, laps, before, false, !cleared); else GoHomeSoon();
        }

        async void GoHomeSoon()
        {
            const float Seconds = 8;
            int mine = ++results;
            hud.ShowRace(false, false);
            hud.ShowComplete(true, missed: true);
            await Awaitable.WaitForSecondsAsync(Seconds);
            if (mine == results && phase == Phase.Finished) GoHome();
        }

        /// <summary>The finish is celebrated first; a restart meanwhile takes precedence.</summary>
        async void ShowResultSoon(int finishMs, int[] laps, int before, bool record, bool missed = false)
        {
            int mine = ++results;
            hud.ShowRace(false, false);
            hud.ShowComplete(true, record, missed);
            await Awaitable.WaitForSecondsAsync(verdict ? MissionShow.Seconds : hud.ResultDelay);
            if (mine != results || phase != Phase.Finished) return;
            hud.ShowComplete(false);
            if (task?.formula != null) return;
            hud.Menus.ShowResult(race, finishMs, laps, before, record, missed);
        }

        /// <summary>The physics moves in ticks; the picture shows where the kart is between the last two.</summary>
        internal static KartState Between(in KartState from, in KartState to, float at)
        {
            var state = to;
            at = Mathf.Clamp01(at);
            state.position = Vector3.Lerp(from.position, to.position, at);
            var rotation = Quaternion.Slerp(from.Rotation, to.Rotation, at);
            state.forward = rotation * Vector3.forward;
            state.up = rotation * Vector3.up;
            state.right = rotation * Vector3.right;
            state.velocity = Vector3.Lerp(from.velocity, to.velocity, at);
            state.visualScale = Vector3.Lerp(from.visualScale, to.visualScale, at);
            state.wheelCompression = Vector4.Lerp(from.wheelCompression, to.wheelCompression, at);
            state.steering = Mathf.Lerp(from.steering, to.steering, at);
            state.eventScaleSecondary = Vector3.Lerp(from.eventScaleSecondary, to.eventScaleSecondary, at);
            return state;
        }

        // Others may still ask for the home page while the game ends.
        void OnDestroy() { sounds?.Dispose(); physics?.Dispose(); physics = null; }
    }
}
