using System;
using System.Collections.Generic;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.InputSystem;

namespace KartClient
{
    /// <summary>The windows of 卡丁城, its keys, and the parts that belong to neither the kart nor the others.</summary>
    sealed partial class City
    {
        const string HelpSeen = "city.helpSeen";
        /// <summary>A key that closed a window does no more than that for so long.</summary>
        const double Afterwards = 400;

        CityFuel fuel;
        CityNavigator navigator;
        string window, beneath;
        double shutAt = double.NegativeInfinity;
        int shutIn = -1;

        internal CityFuel Fuel => fuel;
        internal CityNavigator Navigator => navigator;
        /// <summary>The window that is open: help, map, refuel, rescue, …; or none.</summary>
        internal string Window => window;
        /// <summary>It is open, or lies under one of the quests' windows.</summary>
        internal bool Has(string name) => window == name || beneath == name;
        /// <summary>No chat and no driving now, nor for the key that has just closed a window.</summary>
        internal bool Busy => window != null || shutIn == Time.frameCount;
        /// <summary>A window lies over the pages of the garage: their keys rest.</summary>
        internal static bool OverPages => Current && Current.beneath == "garage";

        void SettleRest()
        {
            if (snapshot.tank != null) fuel = new CityFuel(this, snapshot.tank);
            navigator = new CityNavigator(() => Here, Notice);
            SettleSeats();
            SettleStreets();
            quests = new CityQuests(this);
            radio = new CityRadio(this);
            foreach (var (type, of) in early) HeardOf(type, of);
            early.Clear();
        }

        void Greet()
        {
            fuel?.Greet();
            Notice("按 H 查看卡丁城操作说明，按 G 打开车库换车换装");
            if (PlayerPrefs.GetInt(HelpSeen) != 0) return;
            PlayerPrefs.SetInt(HelpSeen, 1);
            Open("help");
        }

        void HeardMore(string type, JObject of)
        {
            if (HeardSeat(type, of)) return;
            if (type.StartsWith("city-quest-")) quests.Heard(type, of);
            else if (type == "city-fuel") fuel?.Apply(CityRead.Tank(of["fuel"]), (string)of["reason"] ?? "");
        }

        /// <summary>Opens a window in the place of the one that is open, or none.</summary>
        internal void Open(string name) => Open(name, null);

        /// <summary>A quest has something to say, whatever is open; that comes back when `Uncover` is called.</summary>
        internal void Cover(string name) => Open(name, CityQuests.Has(window) ? beneath : window);
        internal void Uncover() { if (CityQuests.Has(window)) Open(beneath); }

        /// <summary>What this window was for is done.</summary>
        internal void Shut(string name) { if (window == name) Open(null); else if (beneath == name) Open(window, null); }

        void Open(string name, string under)
        {
            if (window == name && beneath == under) return;
            // Help, the radio and the garage take the hands off the wheel.
            bool was = Pauses(window) || Pauses(beneath), now = Pauses(name) || Pauses(under);
            if (window != null && name == null) (shutAt, shutIn) = (MultiRace.Now, Time.frameCount);
            (window, beneath) = (name, under);
            if (was == now) return;
            if (now) physics.Release();
            link.Tell("city-state", new JObject { ["state"] = now ? "parked" : "driving" });
        }

        static bool Pauses(string name) => name is "help" or "radio" or "garage" or "talk" or "mission" or "reward";

        void Hold()
        {
            if (fuel?.Lock() is { } held) { physics.EmptyTank(fuel.Tank.empty); physics.LockCity(held); }
            if (!Seated) physics.LockCity(true);
        }

        /// <summary>What the small map and the gauges show: the kart, or who walks or rides along.</summary>
        KartState MapState
        {
            get
            {
                if (Seated || Here is not { } at) return state;
                var turn = CityData.Turn(at.heading);
                return new KartState { position = CityData.World(at), forward = turn * Vector3.forward, right = turn * Vector3.right, up = Vector3.up, visualScale = Vector3.one };
            }
        }

        void Frame(double now, float seconds)
        {
            if (Seated) fuel?.Frame(KartPose, state.velocity.magnitude * 3.6);
            navigator.Frame(now);
            Carry(seconds);
            Streets(now, seconds);
            quests.Frame(now);
            radio.Frame();
            face.Covered = Has("map") || Has("help") || Has("radio") || Has("garage") && !WebUi.Wanted;
            if (Has("garage")) game.StandKart();
        }

        void CloseRest() { CloseSeats(); CloseQuests(); CloseStreets(); radio?.Dispose(); }

        // ---- the keys

        void Press()
        {
            if (window == "garage") { if (DriveInput.PausePressed()) hud.Menus.Back(); return; }
            if (Keyboard.current is not { } keys) return;
            bool Hit(Key key) => keys[key].wasPressedThisFrame;
            bool leaves = Hit(Key.Escape);
            if (window != null)
            {
                bool answers = Hit(Key.Enter) || Hit(Key.NumpadEnter);
                if (leaves && !CityQuests.Has(window) || window == "help" && (answers || Hit(Key.H) || Hit(Key.F1)) || window == "map" && (answers || Hit(Key.M)) || window == "radio" && Hit(Key.P)) { if (fuel is not { Busy: true }) Open(null); }
                else if (CityQuests.Has(window)) { if (leaves || answers || window == "mission" && Hit(Key.F5)) quests.Answer(!leaves); }
                else if (answers && window == "refuel") fuel.Buy();
                else if (answers && window == "rescue") fuel.Call();
                else face.Pressed(keys);
                return;
            }
            if (Hit(Key.H) || Hit(Key.F1)) Open("help");
            else if (Hit(Key.T) && quests.Nearest != null) quests.Greet();
            else if (Hit(Key.E)) Change();
            else if (Hit(Key.L)) Lock();
            else if (Hit(Key.M)) Open("map");
            else if (Hit(Key.R) && seat == CitySeat.Foot) StepToRoad();
            else if (Hit(Key.F)) fuel?.Press();
            else if (Hit(Key.G)) Garage();
            else if (Hit(Key.P)) Open("radio");
            else if (Hit(Key.N)) radio.Next();
            else if (Hit(Key.B)) radio.Previous();
            else if (leaves && MultiRace.Now - shutAt > Afterwards) Escape();
        }

        /// <summary>The sign for the menu, on the phone.</summary>
        internal void Menu() => Open(window == "menu" ? null : "menu");
    }
}
