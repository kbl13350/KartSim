using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// The original's tachometer of a kart, drawn from its own panels. What lights up when follows the web client
    /// (v1-, xgen- and mq-tachometer of client/src/vehicle and the gauges of client/src/generated/vehicle.js), step for step;
    /// tools/tacho_check.py holds the two against each other.
    /// </summary>
    sealed class Tachometer
    {
        sealed class Part
        {
            public WebPart of;
            public GameObject shown;
            public RawImage image;
            public Figures figures;
            public Film film;
            public bool on;
        }

        sealed class Film
        {
            public WebFilm of;
            public RawImage image;
            float at, speed = 1;
            public void Play(float speed = 1) => (at, this.speed) = (0, speed);
            public void Update(float seconds, bool shown)
            {
                float now = at * 1000 * speed / of.stepMs;
                at += seconds;
                if (!shown) return;
                int frame = (int)now, next = of.loop ? (frame + 1) % of.frames : Mathf.Min(frame + 1, of.frames - 1);
                float part = now - frame;
                frame = of.loop ? frame % of.frames : Mathf.Min(frame, of.frames - 1);
                image.Cut(frame % of.columns * of.at[2], frame / of.columns * of.at[3], of.at[2], of.at[3]);
                float right = (next % of.columns - frame % of.columns) * image.uvRect.width, up = (frame / of.columns - next / of.columns) * image.uvRect.height;
                image.material.SetVector(Next, new Vector4(right, up));
                image.material.SetFloat(Share, part);
            }
        }

        static readonly int Next = Shader.PropertyToID("_Next"), Share = Shader.PropertyToID("_Part");
        static Material plain, gauge, mask;

        /// <summary>The pictures' alpha is already in their colours. Nearly clear spots are left out, as in the original.</summary>
        static Material Paint(float least, int where = 8, int leave = 0)
        {
            var material = new Material(KartBase.Art.Load<Shader>("KartGauge"));
            material.SetFloat("_Least", least); material.SetFloat("_Where", where); material.SetFloat("_Leave", leave);
            return material;
        }

        readonly WebTacho tacho;
        readonly Part[] parts, bar, teamBar;
        readonly Dictionary<string, Part> named = new();
        readonly GameObject root;
        readonly string type;

        // The kart's race as it was a picture ago, to see what happened in between.
        KartState last;
        float lastTeam;
        // Clocks in ms of what has begun, -1 when nothing has; `now` starts with the race.
        float now, moved, drain, teamDrain, roadAt, fastAt, releaseAt, alarmAt, blinkAt, warnUntil, refillUntil, coolUntil, keptAt, unfoldAt, boostAt, chargerAt;
        float shownRatio, shownInstant, instantFrom, instantTo, instantAt, handBoost, handTimer, step, charge, chargeFrom, chargeAt;
        int road, handMode, handBoostMs, charges;
        bool full, wasFast, blinkOn, handLit, chargerOn;

        /// <summary>What the race knows beside the kart's own state: the team gauge and whether there is one, driving in a
        /// slipstream, and that the dual booster waits for the player's key (then its sign blinks).</summary>
        public bool Team, Draft, ManualAlarm;
        public float TeamGauge;
        /// <summary>No booster gauge beside the tachometer (races with items, and old gauges in new karts).</summary>
        public bool Bare;
        /// <summary>How long the kart unfolds when a booster starts; the round gauges light up only after it.</summary>
        public float TransformMs;

        /// <summary>The booster slots' frame that belongs to it.</summary>
        public string Slots => $"tacho/{tacho.slots}";

        public Tachometer(WebTacho tacho, Transform parent)
        {
            this.tacho = tacho;
            type = tacho.type;
            if (!plain) (plain, gauge, mask) = (Paint(8.5f / 255), Paint(8.5f / 255, leave: 2), Paint(8.5f / 255, where: 3));
            var rect = WebUi.Box("Tachometer", parent, 0, 0, 1600, 900);
            root = rect.gameObject;
            // The older karts' booster bars lie under the tachometer.
            if (tacho.boost != null)
            {
                bar = Build(tacho.boost, rect, "webui");
                if (RaceArt.There) teamBar = Build(RaceArt.Data.teamGauge[tacho.folder.Contains("nine") ? "nine" : tacho.folder is "디셉티콘" or "오토봇" ? "transformer" : "base"], rect, "race");
            }
            parts = Build(tacho.nodes, rect);
            Reset();
        }

        public void Remove()
        {
            foreach (var part in parts) if (part.film != null) UnityEngine.Object.Destroy(part.image.material);
            UnityEngine.Object.Destroy(root);
        }

        Part[] Build(WebPart[] nodes, Transform rect, string of = null)
        {
            bool main = of == null;
            var built = new Part[nodes.Length];
            for (int i = 0; i < nodes.Length; i++)
            {
                var node = nodes[i];
                var part = built[i] = new Part { of = node, on = !node.hidden };
                // Dials, and the whole of the oldest tachometers, lie half a pixel off, as the original draws them.
                float off = main && (node.dial != null || node.kind == "BlinkButton" || type == "MqTacho") ? 0.5f : 0, x = node.at[0] - off, y = node.at[1] - off;
                var film = main ? tacho.films.FirstOrDefault(f => f.name == node.name && node.kind.StartsWith("Play")) : null;
                if (film != null)
                {
                    part.image = WebUi.Draw(rect, $"tacho/{film.picture}", film.at[0], film.at[1], film.at[2], film.at[3]);
                    part.image.material = Paint(0);
                    part.film = new Film { of = film, image = part.image };
                }
                else if (node.characters is { } glyphs && node.picture != null)
                {
                    part.figures = Figures.Create(rect, $"tacho/{node.picture}", x, y, glyphs.right - glyphs.left, node.at[3], glyphs.fontWidth, glyphs.fontHeight,
                        glyphs.fontWidth + glyphs.spaceOffset, glyphs.fontCharacters, glyphs.centerAlign ? TextAnchor.UpperCenter : glyphs.rightAlign ? TextAnchor.UpperRight : TextAnchor.UpperLeft,
                        Mathf.Max(1, (int)(glyphs.textureWidth / glyphs.fontWidth)), glyphs.fontX, glyphs.fontY);
                    part.figures.material = plain;
                }
                else if (node.picture != null && node.at[2] > 0 && node.kind != "DashboardPanel")  // the lucci, which races do not count
                {
                    part.image = WebUi.Draw(rect, of == "race" ? RaceArt.Picture(node.picture) : WebUi.Picture($"tacho/{node.picture}"), x, y, node.at[2], node.at[3]);
                    if (of != "race") part.image.material = !node.name.Contains("Boost") || type != "XGenTacho" ? plain : node.name.Contains("BoostMask") ? mask : gauge;
                    if (node.uv != null) part.image.Cut(node.uv[0], node.uv[1], node.uv[2] - node.uv[0], node.uv[3] - node.uv[1]);
                    if (node.dial != null)
                    {
                        // Turned about its axis.
                        var turning = part.image.rectTransform;
                        turning.pivot = new Vector2(node.dial.axisX / node.at[2], 1 - node.dial.axisY / node.at[3]);
                        turning.anchoredPosition = new Vector2(x + node.dial.axisX, -y - node.dial.axisY);
                    }
                }
                part.shown = part.image ? part.image.gameObject : part.figures ? part.figures.gameObject : null;
                if (!main) continue;
                string name = node.name == "on" ? nodes[node.parent].name + "/on" : node.name;
                if (name != "") named.TryAdd(name, part);
            }
            return built;
        }

        /// <summary>Before a race.</summary>
        public void Reset()
        {
            last = default;
            lastTeam = now = shownRatio = shownInstant = instantFrom = instantTo = handBoost = handTimer = charge = 0;
            moved = drain = teamDrain = roadAt = fastAt = releaseAt = alarmAt = blinkAt = warnUntil = refillUntil = coolUntil = keptAt = unfoldAt = boostAt = chargerAt = instantAt = chargeAt = -1;
            road = 1;
            (handMode, charges) = (0, -1);
            full = wasFast = blinkOn = handLit = chargerOn = false;
            foreach (var part in parts) { part.on = !part.of.hidden; part.film?.Play(); }
        }

        bool Has(string name) => named.ContainsKey(name);
        void On(string name, bool on) { if (named.TryGetValue(name, out var part)) part.on = on; }
        void Play(string name, float speed = 1) { if (named.TryGetValue(name, out var part)) part.film?.Play(speed); }
        /// <summary>Shows a film or hides it; it begins anew each time it appears.</summary>
        void Appear(string name, bool on) { if (named.TryGetValue(name, out var part)) { if (on && !part.on) part.film?.Play(); part.on = on; } }
        void Words(string name, string text) { if (named.TryGetValue(name, out var part) && part.figures) part.figures.Text = text; }
        static void Fade(Part part, float alpha) { if (part?.image) part.image.color = new Color(1, 1, 1, alpha); }
        Part Named(string name) => named.TryGetValue(name, out var part) ? part : null;

        /// <summary>Shows the left part of a gauge and puts its mark at the end.</summary>
        static void Gauge(Part gauge, Part mark, float ratio, float scale)
        {
            if (gauge?.image == null) return;
            var of = gauge.of;
            float wide = of.at[2] * ratio * scale;
            gauge.image.rectTransform.sizeDelta = new Vector2(wide, of.at[3]);
            gauge.image.Cut(of.uv[0], of.uv[1], (of.uv[2] - of.uv[0]) * ratio * scale, of.uv[3] - of.uv[1]);
            if (mark?.image == null) return;
            float half = mark.of.at[2] / 2, first = of.at[0] - half + (mark.of.over?[0] ?? 0), end = of.at[0] + 0.99f * of.at[2] - half + (mark.of.over?[1] ?? 0);
            mark.image.rectTransform.anchoredPosition = new Vector2(Mathf.Min(Mathf.Max(of.at[0] + wide - half, first), end), -mark.of.at[1]);
        }

        static void Turn(Part part, float value)
        {
            if (part?.of.dial is not { } dial || !part.image) return;
            float turned = dial.minDegree + (dial.maxDegree - dial.minDegree) * (value - dial.minValue) / (dial.maxValue - dial.minValue);
            part.image.rectTransform.localRotation = Quaternion.Euler(0, 0, -turned);
        }

        /// <summary>The light that comes and goes while a mark moves and while a full gauge empties.</summary>
        static float Pulse(float ms) => Mathf.Abs(Mathf.Sin(ms * 0.0025f));
        static float Flash(float ms) => Mathf.Abs(Mathf.Sin(ms * 0.005f));
        static bool Within(float from, float now, float ms) => from >= 0 && now - from < ms;

        public void Show(in KartState state, float seconds)
        {
            now += seconds * 1000;
            step = seconds * 60;
            // A gauge that is full becomes a booster, or is lost when both slots are taken; the display empties slowly.
            if (state.gaugeFullSequence > last.gaugeFullSequence) drain = now;
            if (Team && lastTeam - TeamGauge > 0.5f) teamDrain = now;
            if (state.normalBoosterSequence > last.normalBoosterSequence) (boostAt, handBoostMs) = (now, (int)state.boostRemainingMs);

            switch (type)
            {
                case "V1GenTacho": case "XunGenTacho": Flat(state, seconds); break;
                case "XGenTacho": Dual(state); break;
                case "NineTacho": Nine(state); break;
                case "MqTacho": Classic(state); break;
                default: Round(state); break;
            }
            if (bar != null)
            {
                Separate(bar, drain, state.gaugeRatio, !Bare);
                if (teamBar != null) Separate(teamBar, teamDrain, TeamGauge, Team && !Bare);
            }
            (last, lastTeam) = (state, TeamGauge);
            Update(parts, seconds);
            if (bar != null) Update(bar, seconds);
            if (teamBar != null) Update(teamBar, seconds);
        }

        static void Update(Part[] all, float seconds)
        {
            var seen = new bool[all.Length];
            for (int i = 0; i < all.Length; i++)
            {
                var part = all[i];
                seen[i] = part.on && (part.of.parent < 0 || seen[part.of.parent]);
                if (!part.shown) continue;
                if (part.shown.activeSelf != seen[i]) part.shown.SetActive(seen[i]);
                part.film?.Update(seconds, seen[i]);
            }
        }

        static string Whole(float speed) => Mathf.FloorToInt(speed).ToString();
        static string Three(float speed) => Mathf.FloorToInt(speed).ToString("000");

        /// <summary>The older karts' own booster bar and the team's under it: ground, light while full, gauge, mark.</summary>
        void Separate(Part[] of, float since, float ratio, bool shown)
        {
            bool emptying = Within(since, now, 1000);
            if (emptying) ratio = 1 - (now - since) / 1000;
            of[0].on = shown;
            of[1].on = emptying;
            Fade(of[1], Flash(now - since));
            Gauge(of[2], of[3], ratio, 0.99f);
            Fade(of[3], of == teamBar ? Mathf.Abs(Mathf.Sin(now * 0.003f)) : Mark(ratio));
        }

        /// <summary>The mark at a gauge's end pulses for a second after it moved.</summary>
        float Mark(float ratio)
        {
            if (ratio != shownRatio) moved = now;
            shownRatio = ratio;
            return Within(moved, now, 1000) ? Pulse(now) : 1;
        }

        void Road(float speed)
        {
            if (!Has("blinkRoad1")) return;
            if (speed < 1) road = 1;
            else if (now - roadAt > (speed < 100 ? 1000 : speed < 150 ? 700 : speed < 200 ? 500 : speed < 250 ? 300 : 200)) (roadAt, road) = (now, road % 3 + 1);
            for (int i = 1; i <= 3; i++) On("blinkRoad" + i, i == road);
        }

        /// <summary>The karts of the V1 and the new generation: flat gauges, and what charges the booster besides drifting.</summary>
        void Flat(in KartState s, float seconds)
        {
            float speed = Mathf.Max(0, s.speedKmh), scale = type == "V1GenTacho" ? 0.99f : 1;
            bool slow = speed < s.chargeSpeedKmh && !(type == "XunGenTacho" && speed >= 300);
            string layer = type == "XunGenTacho" && speed >= 300 ? "kmh3" : slow ? "kmh" : "kmh2";
            On("kmh", layer == "kmh"); On("kmh2", layer == "kmh2"); On("kmh3", layer == "kmh3");
            Words(layer, Whole(speed));
            foreach (string pair in new[] { "v1gen_bg", "xungen_bg", "bg_engineIcon" }) { On(pair + "1", slow); On(pair + "2", !slow); }
            On("boostFeatures", true); On("exceedFeatures", true); On("collisionFeatures", true);
            On("n2o/on", s.physicsState is 3 or 4 or 5 or 10);
            On("draft/on", Draft);
            Road(speed);

            // Hitting a wall fast enough gives the gauge back; after that it must cool down.
            bool crash = speed >= s.wallSpeedKmh;
            if (s.wallAgeMs >= 0 && s.refillAgeMs < 0 && now >= warnUntil) warnUntil = now - s.wallAgeMs + 500;
            if (s.refilling != 0)
            {
                if (now >= refillUntil) refillUntil = now - s.refillAgeMs + 500;
                if (now >= coolUntil) coolUntil = now - s.refillAgeMs + s.wallCooldownMs;
            }
            bool refilling = now < refillUntil, cooling = now < coolUntil, resetting = !refilling && cooling, endless = s.boosterUnlimited != 0, ready = !refilling && !cooling && crash && !endless;
            Appear("playWarnBg", now < warnUntil); Appear("playCrashBg", cooling); Appear("playCrashBg_Inside", cooling);
            On("incGauge", !(ready || refilling || resetting || endless));
            On("incGauge/on", !slow && !(s.physicsState == 3 && !crash) && speed <= 200);
            On("chargeable", ready); On("charging", refilling); On("resetting", resetting);
            if (Named("resetting") is { of: { second: { } second } of } blink)
            {
                if (!resetting) blinkOn = false;
                else if (now - blinkAt > 350) (blinkAt, blinkOn) = (now, !blinkOn);
                blink.image.texture = WebUi.Picture($"tacho/{(blinkOn ? second : of.picture)}");
            }
            On("infinite", endless);

            // The instant booster's gauge follows at once, but takes half a second for what a wall gives it.
            bool refilled = s.refilling != 0 && (last.refilling == 0 || s.refillAgeMs < last.refillAgeMs);
            float given = Mathf.Clamp01(s.instantGaugeRatio);
            if (instantAt >= 0)
            {
                shownInstant = Mathf.Lerp(instantFrom, instantTo, (now - instantAt) / 500);
                if (now - instantAt >= 500) instantAt = -1;
            }
            if (given < shownInstant) (shownInstant, instantAt) = (given, -1);
            else if (refilled || instantAt >= 0 && given != instantTo) (instantFrom, instantTo, instantAt) = (shownInstant, given, now);
            else if (instantAt < 0) shownInstant = given;
            bool active = s.exceedActive != 0, usable = shownInstant >= s.instantUsableRatio, may = given >= s.instantUsableRatio;
            On("usable", usable); On("idling", !usable);
            On("instAccelGauge", !active && !usable); On("instAccelGaugeUsable", !active && usable); On("instAccelGaugeOn", active);
            Gauge(Named(active ? "instAccelGaugeOn" : usable ? "instAccelGaugeUsable" : "instAccelGauge"), Named("instAccelBar"), shownInstant, scale);
            full = full ? !(active && given < 1 || !may) : shownInstant >= 1;
            Appear("playFull", full); Appear("playUsing", active);

            bool emptying = Within(drain, now, 1000), teamEmptying = Team && Within(teamDrain, now, 1000);
            if (s.gaugeRatio != last.gaugeRatio || s.instantGaugeRatio != last.instantGaugeRatio) moved = now;
            float mark = Within(moved, now, 1000) ? Pulse(now) : 1;
            On("indiBoostFullFrame", emptying);
            Fade(Named("indiBoostFullFrame"), Flash(now - drain));
            Gauge(Named("indiBoostGauge"), Named("indiBoostBar"), emptying ? 1 - (now - drain) / 1000 : s.gaugeRatio, scale);
            Fade(Named("indiBoostBar"), mark); Fade(Named("instAccelBar"), mark);
            On("teamBoost", Team); On("boostGauegeBg_Team", Team); On("boostGauegeBg_Indi", !Team);
            On("teamBoostFullFrame", teamEmptying);
            Fade(Named("teamBoostFullFrame"), Flash(now - teamDrain));
            Gauge(Named("teamBoostGauge"), Named("teamBoostBar"), teamEmptying ? 1 - (now - teamDrain) / 1000 : TeamGauge, scale);
            if (type == "XunGenTacho") Charger(s, seconds);
        }

        /// <summary>Every so many boosters charge the new generation's second power, which then runs out.</summary>
        void Charger(in KartState s, float seconds)
        {
            int all = s.chargerCapacity;
            bool active = s.chargerActive != 0;
            if (charges < 0)
            {
                charges = s.chargerCount;
                On("charger", charges != 0); On("charger2", charges != 0 && charges == all - 1);
                charge = all > 0 ? (float)charges / all : 0;
            }
            if (charges != s.chargerCount)
            {
                if (!chargerOn && charges < s.chargerCount)
                {
                    (chargeFrom, chargeAt) = (charges, now);
                    if (s.chargerCount == all - 1) { On("charger2", true); Play("charger2"); }
                    else { On("charger2", false); Play("charger"); }
                }
                On("charger", s.chargerCount != 0 && s.chargerCount != all - 1);
                if (s.chargerCount == 0) On("charger2", false);
                if (!chargerOn && active) { (chargerOn, chargerAt, chargeAt) = (true, now, -1); On("charger_bg", true); Play("charger_bg", 3000f / Mathf.Max(1, s.chargerLastsMs)); }
                charges = s.chargerCount;
            }
            if (chargerOn)
            {
                charge = 1 - (now - chargerAt) / Mathf.Max(1, s.chargerLastsMs);
                if (charge < 0 && !active) (chargerOn, charge) = (false, all > 0 ? (float)charges / all : 0);
            }
            else if (chargeAt >= 0)
            {
                float part = (now - chargeAt) / 160;
                charge = all > 0 ? Mathf.Lerp(chargeFrom, charges, part) / all : 0;
                if (part >= 1) chargeAt = -1;
            }
            if (Named("instChargerGauge") is { image: { } image, of: { } of })
            {
                float shown = Mathf.Max(0, charge), high = of.at[3] * shown;
                image.rectTransform.sizeDelta = new Vector2(of.at[2], high);
                image.rectTransform.anchoredPosition = new Vector2(of.at[0], -(of.at[1] + of.at[3] - high));
                image.Cut(of.uv[0], of.uv[3] - (of.uv[3] - of.uv[1]) * shown, of.uv[2] - of.uv[0], (of.uv[3] - of.uv[1]) * shown);
            }
            On("incCharger_none", s.chargerCount == 0);
        }

        /// <summary>The X generation: round gauges under dark masks, and the dual booster.</summary>
        void Dual(in KartState s)
        {
            float speed = Mathf.Max(0, s.speedKmh);
            bool fast = speed >= s.chargeSpeedKmh;
            // The ground lights up at speed and goes out in 434 ms.
            if (!fast && wasFast) releaseAt = now;
            bool leaving = !fast && releaseAt >= 0 && now - releaseAt <= 434;
            Appear("xgen_bg2", fast); Appear("xgen_bg3", leaving); On("xgen_bg1", !fast && !leaving);
            // The dual booster's sign blinks, but only as long as the ground is lit.
            if (alarmAt < 0) alarmAt = now;
            if ((fast || leaving) && ManualAlarm && Named("dualBoostManualAlarm") is { on: true } && now - alarmAt > 100)
            {
                bool first = Named("BoostAlarmPanel1").on;
                On("BoostAlarmPanel1", !first); On("BoostAlarmPanel2", first);
                alarmAt = now;
            }
            if (ManualAlarm) On("dualBoostManualAlarm", s.dualBoosterState is 7 or 8);
            wasFast = fast;
            On("kmh", !fast); On("kmh2", fast);
            Words(fast ? "kmh2" : "kmh", Whole(speed));
            On("n2o/on", s.physicsState is 3 or 4 or 5 or 10); On("draft/on", Draft);
            Road(speed);
            bool using2 = s.physicsState == 10;
            Appear("dualBoostReady", s.dualBoosterMode == 1 && !using2); Appear("dualboostUse", using2);
            Arc("indi", drain, tacho.nodes[0].degree, tacho.nodes[0].drainMs, s.gaugeRatio);
            On("teamBoostBar", Team); On("teamBoostGauge", Team);
            if (Team) Arc("team", teamDrain, 194, 1000, TeamGauge);
            else foreach (string one in new[] { "teamBoostFullFrame", "teamBoostMask1", "teamBoostMask2", "teamBoostMask3" }) On(one, false);
        }

        /// <summary>A coloured arc that lies still. The dark masks above it turn, and so does the mark at their edge.</summary>
        void Arc(string of, float since, float degree, float ms, float ratio)
        {
            bool emptying = Within(since, now, ms);
            float value = degree * (emptying ? 1 - (now - since) / ms : ratio), third = degree / 3;
            Turn(Named(of + "BoostBar"), value);
            Fade(Named(of + "BoostBar"), Pulse(now));
            for (int i = 1; i <= 3; i++)
            {
                On(of + "BoostMask" + i, i == 1 || value < (4 - i) * third + (emptying ? 0 : 10));
                Turn(Named(of + "BoostMask" + i), value);
            }
            On(of + "BoostFullFrame", emptying);
            Fade(Named(of + "BoostFullFrame"), Flash(now - since));
        }

        void Nine(in KartState s)
        {
            float speed = Mathf.Max(0, s.speedKmh);
            bool fast = speed >= s.chargeSpeedKmh;
            // At speed five lights run outwards, 100 ms each; the last one stays, with everything else lit.
            if (!fast) fastAt = -1; else if (fastAt < 0) fastAt = now;
            int step = fast ? Mathf.Min(5, 1 + (int)((now - fastAt) / 100)) : 0;
            for (int i = 1; i <= 5; i++) On("side" + i, step == i);
            On("bg2", step == 5); On("transformerFace", step == 5); Appear("sideEffect", step == 5);
            On("transformerFaceBg", tacho.folder.Contains("디셉티콘") || tacho.folder.Contains("오토봇") || tacho.folder == "nine_lodi");
            On("draft/on", Draft); On("incGauge/on", s.speedGauge != 0);
            On("kmh", !fast); On("kmh2", fast);
            Words(fast ? "kmh2" : "kmh", Three(speed));
        }

        void Classic(in KartState s)
        {
            float speed = Mathf.Max(0, s.speedKmh);
            Words("kmh", Three(speed));
            int lit = Mathf.Clamp((int)(speed * 19 / 350), 0, 19);
            Words("speedGauge", new string(lit < 15 ? '1' : '2', lit) + new string('0', 19 - lit));
            // Some of them show for half a second that a part of the gauge was kept in a crash.
            if (tacho.folder is not ("ht" or "디셉티콘" or "오토봇")) return;
            if (keptAt < 0 && s.gaugePreserveSequence > last.gaugePreserveSequence) keptAt = now;
            if (keptAt >= 0 && now - keptAt > 500) keptAt = -1;
            On("bgpOn", keptAt >= 0);
        }

        static readonly Rect[] Quarters = { new(2, 0, 2, 2), new(0, 0, 2, 2), new(0, 3, 2, 2), new(0, 1, 2, 2) };

        void Round(in KartState s)
        {
            float speed = Mathf.Max(0, s.speedKmh);
            Words("kmh", Three(speed));
            Turn(Named("hand"), speed);
            // A booster empties the small gauge, its light flickers until the kart has unfolded, then burns to the end.
            if (boostAt == now) (handMode, handBoost, handTimer) = (1, 300, now);
            if (!(speed > s.chargeSpeedKmh || s.physicsState is > 2 and < 12)) unfoldAt = -1; else if (unfoldAt < 0) unfoldAt = now;
            bool unfolded = unfoldAt >= 0 && now - unfoldAt >= TransformMs;
            if (s.rescues > last.rescues) (handMode, handLit) = (0, false);
            if (handMode == 1)
            {
                if (now - handTimer > 60) (handLit, handTimer) = (!handLit, now);
                handBoost *= Ease();
                if (handBoost < 10) handBoost = 0;
                if (unfolded) (handMode, handLit, handTimer) = (2, true, now);
            }
            else if (handMode == 2) { if (now - handTimer > handBoostMs) (handMode, handLit) = (0, false); }
            else if (handBoost < 300) { handBoost = 300 - (300 - handBoost) * Ease(); if (handBoost >= 280) handBoost = 300; }
            On("boost_On", handLit); On("boost_Off", !handLit);
            Turn(Named("boostHand"), handBoost);
            if (Named("boostHand") is { image: { } hand })
            {
                var part = Quarters[handBoost >= 300 ? 3 : handBoost > 180 ? 2 : handBoost > 90 ? 1 : 0];
                hand.Cut(part.x, part.y, part.width, part.height);
            }
        }

        /// <summary>A quarter of the way in each picture at 60 a second.</summary>
        float Ease() => Mathf.Pow(0.75f, step);
    }
}
