using System;
using Cell = KartBase.Cell;
using Native = KartBase.Native;
using System.Collections.Generic;
using System.Runtime.InteropServices;

namespace KartClient
{
    /// <summary>KcSoundState of native/kart_client.h: what the kart is heard doing in the last tick.</summary>
#pragma warning disable 0649
    [StructLayout(LayoutKind.Sequential)]
    struct SoundState
    {
        public double speed;
        public float crash, scrape;
        public int landed;
        public float landing;
        public int road, animationState, chargesBySpeed;
        public RaceEvent events;
        public int backwards;

        static int kc_struct_size(int index) => unchecked((int)Native.Call("kc_struct_size", index));
        static unsafe void kc_sound_state(IntPtr race, out SoundState state)
        {
            state = default;
            fixed (SoundState* pState = &state)
                Native.Call("kc_sound_state", race, Cell.Out(pState, sizeof(SoundState)));
        }
        static string kc_road_sound(IntPtr race, int road) => Native.Text("kc_road_sound", race, road, count: 2);

        static SoundState()
        {
            if (kc_struct_size(13) != Marshal.SizeOf<SoundState>()) throw new InvalidOperationException("The kartclient library does not match KartVoice.cs; run native/build.sh again.");
        }

        public static SoundState Of(IntPtr race) { kc_sound_state(race, out var state); return state; }
        /// <summary>The kart on the start line, before the race that the physics is ready for.</summary>
        public static SoundState Waiting(IntPtr race) { var state = Of(race); (state.crash, state.scrape, state.landed, state.events, state.backwards) = (0, 0, 0, 0, -1); return state; }
        /// <summary>What the track calls the sound of a road, or null.</summary>
        public static string RoadName(IntPtr race, int road) => road < 0 ? null : kc_road_sound(race, road) is { Length: > 0 } name ? name : null;
    }
#pragma warning restore 0649

    /// <summary>Forward pressed while drift is held before GO: a second of flames and noise that moves nothing (startVehiclePlayBooster). The physics of a single race begins at GO and does not know of it.</summary>
    struct PlayBooster
    {
        float left;
        bool forward;

        public KartState Over(KartState state, KartKeys keys, bool counting, float seconds)
        {
            bool held = (keys & KartKeys.Forward) != 0;
            if (counting && held && !forward && (keys & KartKeys.Drift) != 0) left = 1;
            if (!held) left = 0;
            forward = held;
            left -= seconds;
            if (left > 0 && state.physicsState == 0) state.physicsState = 18;
            return state;
        }
    }

    /// <summary>What the own kart sounds like: vehicle/kart-audio-runtime.ts of the web client, call by call. Of the others' karts nothing is heard there.</summary>
    sealed class KartVoice
    {
        const float Idle = 0.25f;
        const double Forever = 1048576 / 48000.0;
        readonly Voices voices;
        readonly RaceClips clips;
        /// <summary>The booster that carries a kart on is not heard on three tracks.</summary>
        readonly bool delivers;
        Voice motor, crash, shock, booster, dual, exceed, charger, transforming, drift, road;
        readonly List<Voice> scrapes = new(), resets = new();
        bool running, crashed;
        uint? moved;
        uint crashedAt;
        int state, dualState;
        /// <summary>1 the dual booster is ready, 3 it burns; stays when the sound has ended.</summary>
        int dualMode;
        PackRoadSound ground;
        string groundName;
        double? quiet;

        public KartVoice(Voices voices, RaceClips clips, string track) => (this.voices, this.clips, delivers) = (voices, clips, track is not ("castle_I01" or "nymph_I01" or "nymph_I02"));

        public void Start() => (running, crashed) = (true, false);

        /// <summary>One tick of `seconds`. `ground`: what the road under it is called for its sound.</summary>
        public void Tick(in SoundState heard, in KartState kart, string ground, float seconds)
        {
            uint now = (uint)(long)voices.Now;
            Motor(now, heard.speed);
            Crash(heard.crash, now);
            Scrape(heard.scrape);
            if (heard.landed != 0 && !voices.Plays(shock)) shock = voices.Play(clips["shock"], volume: Math.Min(1, Math.Max(0.1f, heard.landing * 0.04f)));
            State(kart.physicsState, kart.dualBoosterState);
            Single(ref charger, kart.chargerActive != 0, "charger");
            Single(ref exceed, kart.exceedActive != 0, "exceed");
            if (heard.chargesBySpeed != 0 && heard.animationState == 1 && !voices.Plays(transforming)) transforming = voices.Play(clips["transforming"]);
            if (kart.drifting == 0) voices.Stop(ref drift); else drift ??= voices.Play(clips["drift"], loop: true);
            Road(ground, (float)Math.Max(0, heard.speed), seconds);
        }

        void Motor(uint now, double speed)
        {
            if (!running) return;
            if (motor == null) (motor, moved) = (voices.Play(clips["motor"], loop: true, volume: 0, rate: Idle), null);
            if (motor == null || moved is { } last && unchecked(now - last) <= 64) return;
            float level = (float)(Math.Max(0, speed) * 0.01171875) + Idle;
            (motor.rate, motor.volume) = (speed < 128 ? level : 1.5f, speed < 64 ? level : 1);
            moved = now;
        }

        void Crash(float strength, uint now)
        {
            if (voices.Plays(crash) || !(strength > 0) || crashed && unchecked(now - crashedAt) <= 2000) return;
            crash = voices.Play(clips["crash"], volume: Math.Min(1, Math.Max(0.1f, strength * 0.1f)));
            (crashed, crashedAt) = (true, now);
        }

        /// <summary>A wall that turns the kart: the motor breaks off until the next tick.</summary>
        void Scrape(float volume)
        {
            if (!(volume > 0)) return;
            voices.Stop(ref motor);
            voices.Add(scrapes, clips["crash"], volume);
        }

        void State(int now, int dualNow)
        {
            if (now == state && dualNow == dualState) return;
            if (!(state == 10 && now is 3 or 4 && dualNow == 4) && now != state && now != 10)
            {
                voices.Stop(ref booster);
                booster = voices.Play(now switch
                {
                    1 => clips["boosterStart"], 2 => clips["boosterDrift"], 3 or 4 => clips["booster"], 13 => clips["boosterZone"], 14 => clips["boosterJumpZone"],
                    15 when delivers => clips["boosterDelivery"], 16 => clips["using"], 18 => clips["boosterPlay"], _ => null,
                });
            }
            Dual(now, dualNow);
            (state, dualState) = (now, dualNow);
        }

        void Dual(int now, int dualNow)
        {
            if (now == 10)
            {
                if (dualMode == 3) return;
                var ready = dual;
                if (voices.Play(clips.Dual("dualBooster")) is { } burns) (dual, dualMode) = (burns, 3);
                if (ready == dual) (dual, dualMode) = (null, 0);
                voices.Stop(ref ready);
                return;
            }
            if (dualMode == 3) { voices.Stop(ref dual); dualMode = 0; }
            if (dualNow == 6 && dualMode == 0 && voices.Play(clips.Dual("dualBoosterReady")) is { } waits) (dual, dualMode) = (waits, 1);
        }

        void Single(ref Voice voice, bool active, string name)
        {
            if (!active) voices.Stop(ref voice);
            else voice ??= voices.Play(name == "charger" ? clips.Dual(name) : clips[name]);
        }

        static float RoadLevel(float speed, PackRoadSound road) => speed < road.volume0 ? 0 : speed < road.volume100 ? (float)((float)(speed - road.volume0) / (float)(road.volume100 - road.volume0)) : 1;

        /// <summary>Roads of plates and planks clatter in steps that grow shorter with the speed, the others sound on.</summary>
        void Road(string name, float speed, float seconds)
        {
            if (!SoundMix.Road) name = null;
            if (name != groundName) { voices.Stop(ref road); (groundName, quiet) = (name, null); ground = null; }
            if (name == null || (ground ??= clips.Road(name)) == null || clips[ground.path] is not { } sound) return;
            float volume = RoadLevel(speed, ground);
            if (road != null && !voices.Plays(road)) (road, quiet) = (null, 0);
            if (road != null) { road.volume = volume; return; }
            if (ground.spacing && quiet != null)
            {
                quiet += seconds;
                if (quiet < (speed < 1 ? Forever : sound.Ms * 0.005 / speed)) return;
            }
            (road, quiet) = (voices.Play(sound, loop: !ground.spacing, volume: volume), null);
        }

        public void Reset() => voices.Add(resets, clips["reset"]);

        /// <summary>All but the motor, which hums on in a pause.</summary>
        public void Hush()
        {
            voices.Stop(ref crash);
            voices.Stop(ref shock);
            voices.Stop(ref booster);
            voices.Stop(ref dual);
            voices.Stop(ref charger);
            voices.Stop(ref exceed);
            voices.Stop(ref transforming);
            voices.Stop(ref drift);
            voices.Stop(ref road);
            voices.Stop(scrapes);
            voices.Stop(resets);
            state = dualState = dualMode = 0;
            quiet = null;
        }

        public void Stop()
        {
            Hush();
            voices.Stop(ref motor);
            running = false;
        }
    }
}
