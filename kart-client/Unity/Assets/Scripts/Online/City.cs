using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// A stay in 卡丁城 (city-session.ts), from the lobby's word for its game server to the way back: loads the city, drives the own
    /// kart with the physics and shows everybody else there. RaceGame gives way for its time. As in a race everything moves in
    /// ticks of 16 ms, and the picture is between the last two. What belongs to one thing (walking, fuel, quests …) is in City….cs.
    /// </summary>
    sealed partial class City : MonoBehaviour
    {
        const int Beat = 6;                 // a frame for the others in every 64 ms
        const double StartedAgo = 7000, EscapeTwice = 2000;
        static readonly SoloMode driving = new(SoloMode.Standard, false);
        /// <summary>From here on an empty tank leaves no way to a road (FUEL.md 4.3).</summary>
        const string Stalled = "油箱空了，车已熄火，请按 F 呼叫道路救援。";

        internal static City Current { get; private set; }

        RaceGame game;
        RaceHud hud;
        Lobby lobby;
        CityLink link;
        TrackView track;
        RaceSounds sounds;
        RacePhysics physics;
        PackDocument scenery;
        CityKart own;
        KartView view;
        CityFace face;
        CitySky sky;
        CitySnapshot snapshot;
        RoomEquipment worn;
        string nickname, playerId;
        Action<string> ended;

        bool givenWay, running, leaving, closed, wasInBackground;
        /// <summary>What the node's clock is ahead of this client's.</summary>
        double clock;
        double tickAt, statusAt, escapedAt = double.NegativeInfinity;
        long beat;
        KartState previous, state;
        KartKeys pressed;
        readonly KeyboardDrift drift = new();
        bool resetAsked, forwardAnew;
        float steer;
        Vector4 fog, fogColor;
        int driverColor;
        Texture2D minimap;

        internal RaceGame Game => game;
        internal CityLink Link => link;
        internal TrackView Track => track;
        internal RacePhysics Physics => physics;
        internal CitySky Sky => sky;
        internal CityTalk Talk { get; } = new();
        internal string Name => nickname;
        internal string PlayerId => playerId;
        internal string Instance => snapshot.instance;
        internal string Line => snapshot.name;
        internal int Me => snapshot.me;
        internal string Address => game.Address;
        internal Camera Camera => game.Camera;
        internal bool Running => running;
        internal ref readonly KartState Shown => ref shown;
        KartState shown;
        /// <summary>The node's clock now.</summary>
        internal double NodeNow => MultiRace.Now + clock;
        /// <summary>The own kart on the map.</summary>
        internal CityPose KartPose => physics.CityPose();

        internal void Notice(string text) => Talk.Notice(WebUi.Wanted ? text : buttons.Aggregate(text, (words, key) => words.Replace(key.key, key.button)));

        // A phone has buttons where the web client names keys.
        static readonly (string key, string button)[] buttons =
        {
            ("按 H 查看卡丁城操作说明，按 G 打开车库换车换装", "点右上角的齿轮查看操作说明、打开车库换车换装"), ("请按 F 呼叫道路救援", "请点“道路救援”"),
            ("按 F 呼叫道路救援", "点“道路救援”叫救援车"), ("按 F 加油", "点“加油”"), ("按 E 下车", "点“下车”离开"), ("再按一次 Esc ", "再按一次返回键"),
        };

        // ---- in

        /// <summary>`stage`: what the page over it says. `ended`: it is over, for this reason or, when nothing went wrong, none.</summary>
        internal static async Awaitable Enter(RaceGame game, Lobby lobby, RoomEquipment worn, string nickname, CityLoading loading, Action<string> ended)
        {
            var city = new GameObject("City").AddComponent<City>();
            Current = city;
            (city.game, city.hud, city.lobby, city.worn, city.nickname, city.playerId, city.ended) = (game, game.Hud, lobby, worn, nickname, lobby.PlayerId, ended);
            city.wasInBackground = Application.runInBackground;
            Application.runInBackground = true;
            try
            {
                city.link = await lobby.City(loading.Say, () => !city.closed);
                city.link.Lost += () => city.Close("与卡丁城服务器的连接已断开。");
                await city.Load(loading);
            }
            catch (Exception)
            {
                if (city.closed) throw new OperationCanceledException();  // it has told why
                city.Close();
                throw;
            }
        }

        void Check() { if (closed) throw new OperationCanceledException(); }

        async Awaitable Load(CityLoading loading)
        {
            (fog, fogColor) = (Shader.GetGlobalVector("_KartFog"), Shader.GetGlobalVector("_KartFogColor"));
            var entry = Content.Track(CityData.Track) ?? throw new InvalidDataException("这个版本还没有卡丁城，请把游戏更新到最新版本");
            string size = $"{entry.bytes / 1048576f:0.0}";
            loading.Say(Content.Here(entry) ? "正在下载城市地图…" : $"正在下载城市地图…  0.0 / {size} MB");
            var kart = CityKart.Fetch(worn, Address, game);
            var map = await Content.Get("tracks", entry, Address, part => { Check(); loading.Say($"正在下载城市地图…  {part * entry.bytes / 1048576f:0.0} / {size} MB"); });
            Check();
            loading.Say("正在加入卡丁城线路…");
            link.Event += Heard;
            var answer = await link.Ask("city-join");
            Check();
            snapshot = CityRead.Snapshot(answer["city"] ?? answer);
            clock = link.ServerNow - MultiRace.Now;
            loading.Say("正在准备城市、车辆和界面…");
            await game.GiveWay();
            givenWay = true;
            if (closed) game.TakeBack();
            Check();
            own = await kart;
            Check();
            var pack = new GamePack(map) { Squeezed = !WebUi.Wanted };
            await pack.Warm(() => !closed);
            Check();
            track = TrackView.Create(pack);
            string scene = Content.WriteScene(map, own.Chassis, driving, own.Pet, await game.Tuning(own.Chassis, worn));
            Check();
            scenery = map.Document;
            sounds = new RaceSounds(own.Chassis.Document.id, own.Pet, entry.id, scenery, Address);
            sky = new CitySky(track);
            map.Drop();
            await Awaitable.NextFrameAsync();
            await Awaitable.BackgroundThreadAsync();
            try { physics = new RacePhysics(scene, new RaceOptions { speed = 7, autoDualBoost = 1, mode = RaceMode.City }); }
            finally { await Awaitable.MainThreadAsync(); }
            if (closed) { physics.Dispose(); physics = null; }
            Check();
            physics.City(CityData.OffsetX, CityData.OffsetZ, CityData.SeaLevel, CityData.Samples, CityData.Kerbs);
            view = own.Build(Instance, 0);
            await sounds.Here();
            Check();
            loading.Say("正在显示卡丁城…");
            await Awaitable.NextFrameAsync();
            await Awaitable.NextFrameAsync();
            Check();
            Begin(entry);
        }

        void Begin(TrackEntry entry)
        {
            clock = link.ServerNow - MultiRace.Now;
            tickAt = MultiRace.Now;
            sky.Set(snapshot.clock);
            view.Around.Road = physics.Road;
            if (view.Effects != null) view.Effects.Blurs = false;
            KartDriving.Enter(entry.id);
            physics.Teleport(snapshot.spawn);
            // The countdown has been already.
            physics.Schedule(tickAt - StartedAgo);
            state = previous = shown = physics.Kart;
            game.Camera.cullingMask = ~0;
            game.Camera.farClipPlane = track.CameraFar;
            game.Camera.backgroundColor = Color.black;
            game.Follow.Restart();
            (RaceHud.Song, RaceHud.AutoDualBoost) = (null, true);
            driverColor = RaceHud.DriverColor;
            RaceHud.DriverColor = CityKart.Color(Instance, 0);
            if (hud is DesktopHud desk) desk.Town = (CityData.SmallMap, minimap = CityData.Picture(CityData.Parts.minimap));
            hud.SetRace(entry, own.Chassis.Document.id, nickname);
            hud.SetRoute(track.Route);
            hud.SetBestLap(0);
            hud.SetCountdown("");
            hud.ShowComplete(false);
            (hud.Laps, hud.Course) = (false, false);
            hud.Menus.Hide();
            hud.ShowRace(true, true);
            Settle();
            face = WebUi.Wanted ? new DesktopCity(this) : new MobileCity(this);
            hud.Pause = face.Pause;
            sounds.Begin(tickAt);
            running = true;
            radio.Begin();
            Greet();
        }

        // ---- news

        void Heard(string type, JObject of)
        {
            if (closed) return;
            switch (type)
            {
                case "city-chat":
                {
                    string from = (string)of["playerId"];
                    Talk.Hear((string)of["name"], (string)of["text"], from == playerId, (string)of["channel"], PhoneMark.Of(of));
                    Said(from, (string)of["text"]);
                    break;
                }
                case "city-clock":
                    snapshot.clock = CityRead.Clock(of["clock"]);
                    sky?.Set(snapshot.clock);
                    break;
                case "city-kicked":
                    Close($"已离开卡丁城：{(string)of["reason"]}");
                    break;
                default:
                    HeardOf(type, of);
                    break;
            }
        }

        // ---- the ticks

        /// <summary>What is typed drives no kart.</summary>
        static bool Typing => EventSystem.current && EventSystem.current.currentSelectedGameObject is { } focused && focused
            && focused.TryGetComponent<InputField>(out var field) && field.isFocused;

        /// <summary>The own kart hears the keys.</summary>
        bool Driving => !Busy && !Typing && Seated;

        void Update()
        {
            if (link == null) return;
            if (!lobby.Connected) { Close("与联机服务器的连接已断开，已返回大厅。可以重新进入多人游戏。"); return; }
            link.Pump();
            if (!running) return;
            if (!Typing && !face.Talking) Press();
            if (!running) return;
            var keys = Keys();
            double now = MultiRace.Now;
            while (running && tickAt + physics.TickMs <= now)
            {
                tickAt += physics.TickMs;
                Tick(tickAt, keys, now);
            }
            if (running) Draw(now);
        }

        /// <summary>On the phone the kart drives on by itself, unless it is halted: by its button, or by braking to a stand. A booster drives on.</summary>
        internal bool Halted { get; private set; } = true;
        bool stopping;
        internal void Halt() => stopping = Halted = !Halted;

        KartKeys Keys()
        {
            bool driving = Driving && Application.isFocused, small = DriveInput.TouchSmallBoost, reset = DriveInput.ResetPressed();
            drift.Listen(driving);
            DriveInput.TouchSmallBoost = false;
            var keys = driving ? DriveInput.Read() : KartKeys.None;
            resetAsked |= driving && reset;
            forwardAnew |= driving && small;
            if (DriveInput.TouchForward && driving)
            {
                float speed = state.velocity.magnitude * 3.6f;
                bool brakes = (keys & KartKeys.Reverse) != 0;
                if (brakes) (Halted, stopping) = (Halted || speed < 6, false);
                else if (small || (keys & KartKeys.Boost) != 0) Halted = stopping = false;
                stopping &= speed > 6;
                if (!brakes && (stopping || !Halted)) keys |= stopping ? KartKeys.Reverse : KartKeys.Forward;
            }
            var pedal = !DriveInput.TouchForward || !driving ? KartKeys.None :
                stopping ? KartKeys.Reverse : Halted ? KartKeys.None : KartKeys.Forward;
            drift.Sample(keys, pedal);
            if (!driving) forwardAnew = false;
            steer = drift.Steer(keys);
            return keys;
        }

        void Tick(double at, KartKeys keys, double now)
        {
            var changes = drift.Drain(ref keys, (now - at) * 0.001, forwardAnew && state.physicsState <= 2);
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            if (DevKeys != null) { keys = Driving ? DevKeys(this, at) : KartKeys.None; changes = null; }
#endif
            pressed = keys;
            physics.Keys(at, keys, changes);
            forwardAnew = false;
            if (resetAsked) physics.AskReset();
            resetAsked = false;
            TickOthers(at);
            previous = state;
            var race = physics.Step(at);
            if (physics.Fault is { } fault) { Debug.LogError($"kartcity: {fault}"); running = false; Leave(); return; }
            state = physics.Kart;
            if ((race.events & RaceEvent.Reset) != 0) Arrived(physics.CityPose(true), true);
            if ((race.events & RaceEvent.ResetRefused) != 0) Notice(Stalled);
            Hold();
            sounds.Tick(at, physics.Handle, SoundState.Of(physics.Handle), state, physics.TickMs / 1000, physics.Track);
            sounds.Wake(slipstream.Gathering, slipstream.Pushed);
            if (now - at < 64 && (long)at >> Beat != beat)
            {
                beat = (long)at >> Beat;
                Send(at);
            }
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            DevTick?.Invoke(this, at);
#endif
        }

        /// <summary>Puts the own kart onto the ground of a place; `tell`: the node does not know it yet.</summary>
        internal void Teleport(in CityPose pose, bool tell = true)
        {
            physics.Teleport(pose);
            state = physics.Kart;
            Arrived(pose, tell);
        }

        async void Arrived(CityPose pose, bool tell)
        {
            previous = state;
            fuel?.Jump();
            if (!tell) return;
            try { await link.Ask("city-respawn", new JObject { ["pose"] = CityRead.Json(pose) }); }
            catch (LobbyException refused) { if (refused.Message == "FUEL_EMPTY") Notice(Stalled); }
        }

        // ---- the picture

        void Draw(double now)
        {
            float at = (float)((now - tickAt) / physics.TickMs), seconds = Mathf.Min(Time.unscaledDeltaTime, 0.1f);
            shown = RaceGame.Between(previous, state, at);
            var around = view.Around;
            (around.Running, around.Forward, around.Reverse) = (true, (pressed & KartKeys.Forward) != 0, (pressed & KartKeys.Reverse) != 0);
            if (view.Effects is { } effects) (effects.Draft, effects.DraftBurst) = (slipstream.Gathering, slipstream.Pushed);
            view.Show(shown, steer, seconds);
            if (view.PetCame) sounds.PetComes();
            DrawOthers(at, seconds, now);
            WalkOn(now, seconds);
            var camera = game.Camera;
            camera.farClipPlane = track.CameraFar;
            if (!Watch()) game.Follow.Follow(shown, seconds, track.Effects);
            physics.SeenBy(camera.transform);
            sky.Update(now, now + clock);
            track.Show(now + clock, camera.transform);
            foreach (var kart in Karts()) if (kart.gameObject.activeSelf) track.Arrange(kart, camera.transform);
            track.ShowWeather(now, 0, camera);
            sounds.Show(camera.transform);
            KartDriving.Show(camera, track);
            Frame(now, seconds);
            hud.Show(MapState, 0);
            if (now - statusAt >= 1000)
            {
                statusAt = now;
                var here = KartPose;
                string weather = sky.Weather switch { "rain" => " · 雨", "snow" => " · 雪", _ => "" };
                face.Status = $"{snapshot.name} · {CityData.DistrictAt(here.x, here.z) ?? "城外"} · {sky.Hour}{weather} · 在线 {fleet.Count + 1}" + (WebUi.Wanted ? " · G 车库 · P 收音机 · H 说明" : "");
            }
            face.Frame(now, seconds);
        }

        // ---- out

        /// <summary>Escape: the first asks, the second within two seconds leaves.</summary>
        void Escape()
        {
            double now = MultiRace.Now;
            if (now - escapedAt < EscapeTwice) { Leave(); return; }
            escapedAt = now;
            Notice("再按一次 Esc 离开卡丁城");
        }

        internal async void Leave()
        {
            if (leaving) return;
            leaving = true;
            try { await link.Ask("city-leave"); }
            catch (LobbyException) { }  // gone already
            Close(null);
        }

        void OnDisable() => drift.Listen(false);

        void OnApplicationFocus(bool here)
        {
            if (!here && running) { drift.Listen(false); forwardAnew = false; physics.LetGo(); }
        }

        void Close(string reason)
        {
            if (closed) return;
            Close();
            ended(reason);
        }

        void Close()
        {
            if (closed) return;
            bool played = face != null;
            (closed, running) = (true, false);
            if (played) Music.Silence();
            CloseGarage();
            if (link != null) link.Event -= Heard;
            link?.Dispose();
            CloseOthers();
            face?.Dispose();
            if (view) { view.Effects?.Reset(); Destroy(view.gameObject); }
            KartDriving.Show(game.Camera, null);
            sounds?.Dispose();
            sky?.Dispose();
            if (track) Destroy(track.gameObject);
            physics?.Dispose();
            Shader.SetGlobalVector("_KartFog", fog);
            Shader.SetGlobalVector("_KartFogColor", fogColor);
            Application.runInBackground = wasInBackground;
            RaceHud.Draft = false;
            if (played) RaceHud.DriverColor = driverColor;
            if (minimap) { ((DesktopHud)hud).Town = null; Destroy(minimap); }
            (hud.Laps, hud.Course) = (true, true);
            if (Current == this) Current = null;
            if (givenWay) game.TakeBack();
            Destroy(gameObject);
            Resources.UnloadUnusedAssets();
        }

        void OnDestroy() { if (!closed) physics?.Dispose(); }  // the game is quit

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        internal static Func<City, double, KartKeys> DevKeys;
        internal static Action<City, double> DevTick;
        internal KartState DevState => state;
        internal void DevTeleport(in CityPose pose) => Teleport(pose);
        internal CitySnapshot DevSnapshot => snapshot;
#endif
    }
}
