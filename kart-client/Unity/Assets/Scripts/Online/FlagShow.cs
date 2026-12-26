using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>个人夺旗赛 and 组队夺旗赛: the flag and where it is or has to go, the clocks and points (flag-hud.ts, flag-models.ts).</summary>
    sealed class FlagShow : GameShow
    {
        const double WholeMs = 180000, GoldenMs = 60000, WarnMs = 10000, EatMs = 500, PortalMs = 1800, GlowMs = 800;
        ArtPage page;
        int heard = -1, scored;
        string holder;
        readonly int[] scores = new int[2];
        double pickedUntil, portalUntil, glowUntil;
        bool warned, gone;

        internal override bool Course => false;
        internal override bool Laps => false;
        internal override bool Banners => false;
        internal override string FlagOn => Rules?.flag?.holder;
        internal override Vector3? FlagAt => Rules?.flag is { holder: null } flag ? Here(flag.position) : null;

        bool Team => Rules.flag != null && race.Gameplay == "flagTeam";
        static Vector3 Here(Vector3 web) => new(-web.x, web.y, web.z);

        protected override void Begin() => page = new ArtPage(race.Gameplay == "flagTeam" ? "flag-team" : "flag-solo");

        static long Held(RaceRules.FlagGame flag, string id, double serverNow) => (flag.players.TryGetValue(id, out var bearer) ? bearer.heldMs : 0) + (id == flag.holder ? (long)Math.Max(0, serverNow - flag.since) : 0);

        internal override void Rank(List<Racer> ranked)
        {
            if (Rules?.flag is not { } flag) return;
            double now = race.Clock + race.ServerAhead;
            var none = new RaceRules.Bearer();
            RaceRules.Bearer Of(Racer racer) => flag.players.GetValueOrDefault(racer.member.playerId, none);
            var order = race.Race.roster.Select(member => race.Of(member.playerId)).Where(racer => racer != null)
                .OrderByDescending(racer => Of(racer).captures).ThenByDescending(racer => Held(flag, racer.member.playerId, now)).ThenByDescending(racer => Of(racer).steals).ToArray();
            ranked.Clear();
            ranked.AddRange(order);
            for (int i = 0; i < order.Length; i++) order[i].rank = i + 1;
        }

        protected override void Show(double now, float seconds)
        {
            if (gone || Rules?.flag is not { } flag) return;
            string self = race.Link.PlayerId;
            double server = now + race.ServerAhead, left = flag.overtime ? GoldenMs : WholeMs;
            if (!float.IsNaN(race.Ends)) left = Math.Clamp(race.Ends - now, 0, left);
            Hear(flag, now, left);
            Models(flag, now, server, self);
            Page(flag, now, left, flag.overtime ? 0 : Team ? left : Held(flag, self, server));
        }

        void Hear(RaceRules.FlagGame flag, double now, double left)
        {
            if (heard != flag.sequence)
            {
                if (flag.holder != null && flag.holder != holder) { pickedUntil = now + EatMs; Sound(ArenaFiles.Sound.Eaten); }
                if (flag.holder == null && flag.dropAt != 0 && holder != null) Sound(ArenaFiles.Sound.Drop);
                int[] points = { flag.redScore, flag.blueScore };
                for (int i = 0; i < 2; i++) if (points[i] > scores[i]) (scored, portalUntil, glowUntil) = (i + 1, now + PortalMs, now + GlowMs);
                points.CopyTo(scores, 0);
                (heard, holder) = (flag.sequence, flag.holder);
            }
            if (left > WarnMs) warned = false;
            else if (left > 0 && !warned) { warned = true; Sound(ArenaFiles.Sound.TimeWarn); }
        }

        void Models(RaceRules.FlagGame flag, double now, double server, string self)
        {
            void At(string key, Vector3 at, Vector3? toward = null, float up = 0, float scale = 1)
            {
                // Each has its own clock, which begins when it is seen again.
                if (!shown.TryGetValue(key, out var since) || since.last < Time.frameCount - 1) since.from = now;
                shown[key] = (since.from, Time.frameCount);
                var ahead = toward is { } way ? new Vector3(way.x, 0, way.z) : Vector3.forward;
                Put(key, now - since.from, at + Vector3.up * up, ahead.sqrMagnitude > 1e-6f ? ahead : Vector3.forward, Vector3.up, scale);
            }
            Vector3[] goals = { Here(flag.red), Here(flag.blue) };
            var lies = Here(flag.position);
            var carrier = flag.holder != null ? Kart(flag.holder) : null;
            if (Team)
            {
                At("red", goals[0]);
                At("blue", goals[1]);
                if (now < portalUntil) At(scored == 1 ? "scoreRed" : "scoreBlue", goals[scored - 1]);
            }
            if (carrier)
            {
                // Beside the driver, not before the camera's sight of it.
                var ahead = carrier.forward;
                At("hang", carrier.position + new Vector3(-ahead.z, 0, ahead.x) * 0.9f, ahead, 0.45f, 0.43f);
                if (now < pickedUntil) At("eat", carrier.position);
            }
            else if (flag.holder == null && server >= flag.readyAt) At(flag.dropAt != 0 ? "drop" : "stay", lies);
            Vector3? target = flag.holder == self ? Team && race.Own.Team > 0 ? goals[race.Own.Team - 1] : null : carrier ? carrier.position : lies;
            if (target is not { } goal || Kart(self) is not { } own) return;
            var way = goal - own.position;
            if (new Vector2(way.x, way.z).magnitude <= 6) return;
            At(Team ? "arrowTeam" : "arrowSolo", new Vector3(own.position.x + own.forward.x * 3, own.position.y, own.position.z + own.forward.z * 3), way, 3.2f, 0.32f);
            At(Team ? "upTeam" : "upSolo", goal, null, (carrier ? 8 : 13) + Mathf.Sin((float)(now / 320 % (2 * Math.PI))));
        }

        readonly Dictionary<string, (double from, int last)> shown = new();

        void Page(RaceRules.FlagGame flag, double now, double left, double clock)
        {
            sheet.Begin();
            page.Paint(sheet, node => State(node, flag, now, left, clock), Stage);
            sheet.End();
        }

        ArtState State(ArtNode node, RaceRules.FlagGame flag, double now, double left, double clock)
        {
            switch (node.name)
            {
                // On a phone under the clock, clear of the map.
                case "digit": return new ArtState { shown = !flag.overtime, move = Web ? default : new Vector2(Stage.x - 655, 72) };
                case "bestinfo": return new ArtState { shown = false };
                case "goldenflag": return new ArtState { shown = flag.overtime, move = Web ? default : new Vector2(Stage.x - 710, 72) };
                case "gf_2": return new ArtState { shown = now % 800 < 400 };
                case "TeamScore1": return new ArtState { text = flag.redScore.ToString("00") };
                case "TeamScore2": return new ArtState { text = flag.blueScore.ToString("00") };
                case "TeamScore1Glow": return new ArtState { shown = now < glowUntil && scored == 1, text = flag.redScore.ToString("00") };
                case "TeamScore2Glow": return new ArtState { shown = now < glowUntil && scored == 2, text = flag.blueScore.ToString("00") };
                case "min" or "sec" or "mil":
                    double ms = page.Under(node, "lefttime") ? left : clock;
                    return new ArtState { text = node.name == "min" ? Two(ms, 60000, 100) : node.name == "sec" ? Two(ms, 1000, 60) : Two(ms, 10, 100) };
                default: return default;
            }
        }

        internal override bool Results(Action back)
        {
            gone = true;
            sheet.Clear();
            return false;
        }

        /// <summary>A draw of the teams has no winners to stand anywhere.</summary>
        internal override bool Stand => Rules?.flag == null || !Team || race.Race.winningTeam is > 0;
    }
}
