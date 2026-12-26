using System.Collections.Generic;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// What one kart shows because of how it is driven: the flames of its boosters and the waves around it (the web client's
    /// kart-booster-effects.ts), its trails, tyre marks and sparks, the air at high speed, a landing, a crash, the charger, the
    /// dust of the road, the slipstream and the blur of a booster. KartView hands it the state, KartDriving.Show draws it.
    /// </summary>
    public sealed class KartEffects
    {
        enum Kind { Booster, Team, Play, DualIdle, Dual, DualIdleTeam, DualTeam, BaseWave, Wave, DriftWave, ExceedWave, Magnet }
        enum Dual { None, Idle, Use }
        sealed class Flame { public string type; public Kind kind; public ItemModel model; public Transform node; public long begun; public bool flare, shown; }

        /// <summary>The web client leaves nothing on the road and no streaks in the air for the other racers.</summary>
        public bool Others;
        /// <summary>The ghost of a run: only flames, waves and trails, and those as streaks of its own.</summary>
        public bool Ghost { get => trails.Ghost; set => Others |= trails.Ghost = value; }
        /// <summary>An item hides the kart from this player, and its trails too, which hang in the scene.</summary>
        public bool Unseen;
        /// <summary>The web client blurs the picture only in races alone.</summary>
        public bool Blurs = true;
        /// <summary>The kart rides in a slipstream, and gets the push out of it (only in races with others).</summary>
        public bool Draft, DraftBurst;
        /// <summary>The kart is looked at in the garage: only its flames burn, and its trails stand still.</summary>
        internal bool Looked { get => trails.Standing; set => trails.Standing = value; }
        /// <summary>The magnet item draws its own field around this kart.</summary>
        public bool MagnetHidden;
        /// <summary>What another racer's frame tells of a dual booster: that it is the team's. Of the own kart it follows from the states.</summary>
        public bool? DualTeam;
        /// <summary>For the time before a start alone, or null.</summary>
        internal KartTuning Tuning;
        internal KartAround.RoadRay Road;
        internal KartState Last => last;

        const int Magnet = 16, DualUse = 10;
        static readonly string[] kinds = { "booster", "boosterTeam", "boosterPlay" };

        readonly DrivingKart kart;
        readonly Transform body, scene;
        readonly Transform[] wheels;
        readonly List<Flame> flames = new();
        readonly KartTrails trails;
        readonly KartDrift drift;
        readonly KartAir air;
        readonly KartCrash crash;
        readonly KartBlur blur;
        readonly ItemModel shockWave, charger, draft, draftBurst;
        readonly Transform[] nodes;
        bool hasTeamDual;

        double clock = 100000;
        float pending;
        int steps, state, dualMode, landings, hits;
        Dual dual;
        bool dualTeam, exceeding, lastTeam, hit;
        long now, shockBegun = -1, chargerBegun = -1, draftBegun = -1, burstBegun = -1, dustBegun;
        Matrix4x4 shockPlace;
        ItemModel dust;
        string dustName;
        KartState last;

        internal KartEffects(DrivingKart kart, Transform[] nodes, Transform body)
        {
            (this.kart, this.nodes, this.body, scene) = (kart, nodes, body, nodes[1]);
            wheels = System.Array.FindAll(nodes, node => node.name is "wheel0" or "wheel1" or "wheel2" or "wheel3");
            (shockWave, charger, draft, draftBurst) = (Common("shockWave"), Common("charger"), Common("draft"), Common("draftBurst"));
            trails = new KartTrails(kart.trails, nodes, body);
            drift = new KartDrift(kart);
            air = new KartAir();
            crash = new KartCrash(Common("crash"));
            if (kart.blur.Length == 4) blur = new KartBlur(kart.blur, kart.boosterMs);
            Dress(null);
        }

        /// <summary>Puts on what is worn, by slot: tyre marks, lamps, flames (KartDriving.Load fetched them). A ghost has none of it.</summary>
        internal void Dress(IReadOnlyDictionary<int, int> worn)
        {
            if (Ghost) worn = null;
            drift.Look(KartDriving.Skid(worn));
            trails.Look(KartDriving.Lamp(kart, worn));
            flames.Clear();
            foreach (var booster in kart.boosters)
            {
                string type = KartDriving.TypeOf(booster, worn);
                if (KartDriving.Booster(type) is not { } models) continue;
                foreach (string family in new[] { "booster", "boosterFlare" })
                {
                    void Add(Kind kind, params string[] names)
                    {
                        foreach (string name in names)
                        {
                            int number = models.Find($"{family}/{name}");
                            if (number == 0) continue;
                            flames.Add(new Flame { type = type, kind = kind, model = models[number], node = nodes[booster.node], flare = family == "boosterFlare" });
                            return;
                        }
                    }
                    for (int kind = 0; kind < kinds.Length; kind++) Add((Kind)kind, kinds[kind]);
                    if (kart.grade <= 6) continue;
                    bool grades = kart.grade is 8 or 9;
                    if (grades) { Add(Kind.DualIdle, "boosterDualIdle_S", "boosterDualIdle"); Add(Kind.Dual, "boosterDual_S", "boosterDual"); Add(Kind.DualIdleTeam, "boosterDualIdle_T"); Add(Kind.DualTeam, "boosterDual_T"); }
                    else { Add(Kind.DualIdle, "boosterDualIdle"); Add(Kind.Dual, "boosterDual"); }
                }
            }
            hasTeamDual = flames.Exists(flame => flame.kind == Kind.DualTeam);
            void Whole(Kind kind, string key) { if (Common(key) is { } model) flames.Add(new Flame { kind = kind, model = model, node = scene }); }
            Whole(Kind.BaseWave, "wave/effect");
            Whole(Kind.Wave, "wave/" + kart.wave);
            Whole(Kind.DriftWave, "wave/" + kart.driftWave);
            if (kart.exceedWave.Length > 0) Whole(Kind.ExceedWave, "wave/" + kart.exceedWave);
            Whole(Kind.Magnet, "magnet");
            Reset();
        }

        static ItemModel Common(string key) => KartDriving.Common.Find(key) is > 0 and var number ? KartDriving.Common[number] : null;

        internal bool Has(string booster) => flames.Exists(flame => flame.type == booster);

        internal void Reset()
        {
            (state, dualMode, dual, dualTeam, exceeding, lastTeam, hit) = (0, 0, Dual.None, false, false, false, false);
            (landings, hits, last) = (-1, -1, default);
            shockBegun = chargerBegun = draftBegun = burstBegun = -1;
            (dust, dustName) = (null, null);
            foreach (var flame in flames) flame.shown = false;
            trails.Reset();
            drift.Reset();
            air.Reset();
            crash.Reset();
            blur?.Reset();
            Tuning?.Reset();
        }

        /// <summary>
        /// What is written down of a run for its ghost (Gh0 and BD of the web client): flames as if from one booster, and nothing
        /// of a dual one that waits.
        /// </summary>
        internal static KartState AsGhost(KartState state)
        {
            state.physicsState = state.physicsState switch { 5 or 6 or 7 or 8 => 3, 1 or 2 or 3 or 4 or DualUse or 13 or 14 or 18 => state.physicsState, _ => 0 };
            state.dualBoosterMode = state.physicsState == DualUse ? 3 : 0;
            state.chargerActive = 0;
            return state;
        }

        /// <summary>
        /// The kart stands where this state has it. What the web client does once in a picture is done 60 times in a second.
        /// True if a dual booster begins that has flames (KartMotion.EnterDualUse).
        /// </summary>
        internal bool Show(in KartState state, float deltaTime)
        {
            clock += deltaTime * 1000.0;
            now = (long)clock;
            pending = Mathf.Min(pending + deltaTime * 60, 4);
            steps = Mathf.Max(0, (int)(pending + 0.3f));
            pending -= steps;
            last = state;
            bool seen = body.gameObject.activeInHierarchy, grounded = state.grounded != 0;

            if (landings >= 0 && state.landingSequence > landings && !Others && shockBegun < 0) (shockBegun, shockPlace) = (now, body.localToWorldMatrix);
            else if (shockBegun >= 0 && now - shockBegun > 1000) shockBegun = -1;
            hit |= hits >= 0 && state.crashSequence > hits && !Others;
            (landings, hits) = (state.landingSequence, state.crashSequence);

            if (state.chargerActive == 0) chargerBegun = -1;
            else if (chargerBegun < 0) chargerBegun = now;
            Follow(ref draftBegun, Draft && seen);
            Follow(ref burstBegun, DraftBurst && seen);

            var road = seen && !Ghost && KartDriving.Roads != null && Road != null ? Under(state) : null;
            string raised = (grounded || Others) && road != null && Mathf.Abs(state.speedKmh) >= road.speed && road.dust.Length > 0 ? road.dust : null;
            if (raised != dustName) (dustName, dust, dustBegun) = (raised, raised == null ? null : Common("dust/" + raised), now);
            if (!Others) drift.Show(state, road is { slip: true }, now, steps, seen, Road);

            bool anew = SetState(state);
            // A ghost of a kart from before the seventh grade leaves none while it uses a dual booster (ghostTrailState).
            trails.Show(Ghost && kart.id != 0 && kart.grade <= 6 && state.physicsState == DualUse ? 0 : state.physicsState, now);
            blur?.Show(state.physicsState, state.speedKmh, now, KartDriving.Blur && Blurs && !Others && !Looked);
            Tuning?.Show(steps);
            return anew;
        }

        internal void Count(float untilGo) => Tuning?.Count(untilGo, now);

        void Follow(ref long begun, bool on)
        {
            if (!on) begun = -1;
            else if (begun < 0) begun = now;
        }

        /// <summary>The own kart asks its wheels for the road, the first that stands on one; of the others only the place is known.</summary>
        DrivingRoadKind Under(in KartState state)
        {
            if (Others || wheels.Length == 0) return Road(state.position + Vector3.up, Vector3.down * 2, out var point, out _) ? KartDriving.Roads.Find(point) : null;
            foreach (var wheel in wheels) if (Road(wheel.position + Vector3.up, Vector3.down * 2, out var point, out _)) return KartDriving.Roads.Find(point);
            return null;
        }

        // ---- flames and waves: which of them burn is decided anew when the state changes, and then they begin anew

        static bool Burns(Kind kind, int state) => kind switch
        {
            Kind.Booster => state is 1 or 2 or 3 or 8,
            Kind.Team => state is 4 or 9 or 13 or 14,
            Kind.Play => state == 18,
            Kind.BaseWave => state is 1 or 13 or 14 or 19,
            Kind.DriftWave => state == 2,
            Kind.Wave => state is 3 or 4 or 5 or 6 or 8 or 9 or 12 or 17,
            Kind.Magnet => state == Magnet,
            _ => false,
        };

        bool Active(Kind kind) => kind switch
        {
            Kind.Magnet => state == Magnet && !MagnetHidden,
            Kind.ExceedWave => exceeding,
            Kind.BaseWave => Burns(kind, state) || dual == Dual.Use,
            Kind.Wave or Kind.DriftWave => Burns(kind, state),
            _ when dual == Dual.None => Burns(kind, state),
            Kind.DualIdle => dual == Dual.Idle && !dualTeam,
            Kind.DualIdleTeam => dual == Dual.Idle && dualTeam,
            Kind.Dual => dual == Dual.Use && !dualTeam,
            Kind.DualTeam => dual == Dual.Use && dualTeam,
            _ => false,
        };

        bool SetState(in KartState its)
        {
            bool began = false;
            if (its.physicsState is 3 or 4) lastTeam = its.physicsState == 4;
            bool team = DualTeam ?? (its.physicsState == 4 || its.physicsState == DualUse && lastTeam), exceed = its.exceedActive != 0, changed = its.physicsState != state;
            if (changed || its.dualBoosterMode != dualMode || exceed != exceeding)
            {
                var visual = its.dualBoosterMode == 3 && its.physicsState == DualUse ? Dual.Use : its.dualBoosterMode == 1 && its.physicsState is 3 or 4 or 5 ? Dual.Idle : Dual.None;
                bool anew = changed || visual == Dual.Idle && dualMode != 1, exceedAnew = !exceeding;
                if (anew) (dual, dualTeam) = (visual, team && hasTeamDual);
                (state, dualMode, exceeding) = (its.physicsState, its.dualBoosterMode, exceed);
                began = changed && dual == Dual.Use;
                foreach (var flame in flames)
                {
                    flame.shown = Active(flame.kind) && !(Looked && (flame.flare || flame.type == null));
                    if (flame.shown && (flame.kind == Kind.ExceedWave ? exceedAnew : anew)) flame.begun = now;
                }
            }
            if (state == Magnet)
                foreach (var flame in flames)
                    if (flame.kind == Kind.Magnet && flame.shown == MagnetHidden) (flame.shown, flame.begun) = (!MagnetHidden, now);
            if (!began) return false;
            foreach (var flame in flames) if (!flame.flare && flame.kind == (dualTeam ? Kind.DualTeam : Kind.Dual)) return true;
            return false;
        }

        // ---- drawing

        internal void Draw(Camera camera, TrackView track, ItemDraws draws)
        {
            var view = camera.transform;
            bool seen = body.gameObject.activeInHierarchy;
            if (seen)
            {
                foreach (var flame in flames) if (flame.shown && flame.node.gameObject.activeInHierarchy) flame.model.Draw(now - flame.begun, flame.node.localToWorldMatrix, view, draws);
                var mount = scene.localToWorldMatrix;
                if (chargerBegun >= 0) charger.Draw(now - chargerBegun, mount, view, draws, Others ? kart.chargerMs : last.chargerLastsMs);
                dust?.Draw(now - dustBegun, mount, view, draws);
                if (draftBegun >= 0) draft.Draw(now - draftBegun, mount, view, draws);
                if (burstBegun >= 0) draftBurst.Draw(now - burstBegun, mount, view, draws);
                Tuning?.Draw(now, nodes[KartView.KartRoot].localToWorldMatrix, view, draws);
            }
            if (shockBegun >= 0) shockWave.Draw(now - shockBegun, shockPlace, view, draws);
            trails.Draw(view.position, !Unseen);
            drift.Draw(view, track);
            air.Draw(last.speedKmh, last.velocity, view, now, steps, seen && !Others);
            crash.Draw(hit, body, view, track, draws, now, steps);
            blur?.Draw(camera, now);
            hit = false;
            steps = 0;
        }

        internal void Dispose()
        {
            KartDriving.Remove(this);
            trails.Dispose();
            drift.Dispose();
            air.Dispose();
            crash.Dispose();
            blur?.Dispose();
        }
    }
}
