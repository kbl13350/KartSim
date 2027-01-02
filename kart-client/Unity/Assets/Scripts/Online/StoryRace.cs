using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in from the chapters' pack (tools/school_content.py)
    sealed class StoryKnockout { public string type; public int startOffsetMs; public StoryOpponent[] rivals = Array.Empty<StoryOpponent>(); }
    sealed class StoryOpponent { public string ksv, name; public int? kartId, characterId, paint, dye; }
    sealed class StoryChase { public int startOffsetMs; public double distanceM; }
    /// <summary>What a course asks for besides its finish; its values follow each other over all laps.</summary>
    sealed class StoryCourse
    {
        public string kind, target;
        public double[] speeds = Array.Empty<double>(), times = Array.Empty<double>();
        public int rockets, maxCollisions;
        public bool booster;
    }
    /// <summary>The race of a step of 故事模式 (StoryMission of story/story-data.ts).</summary>
    sealed class StoryMission
    {
        public string kind, track;
        public int laps, timeLimitMs, speed;
        public int? fixedKartId, fixedCharId;
        public StoryOpponent rival;
        public StoryAi ai;
        public StoryCourse course;
        public StoryKnockout knockout;
        public StoryChase chase;
    }
#pragma warning restore 0649

    /// <summary>
    /// A mission of the story while it is driven, or a 挑战赛: against recorded drivers (a duel, 追击, 逃脱, 淘汰赛), against drivers of
    /// its own (StoryRivals), or against what its course asks for (story/story-chase.ts, story-knockout.ts and story-course.ts of the web client).
    /// </summary>
    sealed class StoryRace : SoloMission
    {
        /// <summary>Beside those of the ghosts that are seen.</summary>
        const int FirstWay = 10;
        const double PassedMs = 750, BonusMs = 1200;
        static readonly Regex checkpoint = new(@"^checkpoint(\d+)$", RegexOptions.IgnoreCase);

        /// <summary>How far one of the recorded drivers has come, followed tick by tick.</summary>
        sealed class Way { public Ksv.Stamp[] stamps; public Vector3 position; public int passed; public double distance; public int lap; public bool eliminated; }

        readonly StoryMission mission;
        readonly StoryCourse course;
        readonly byte[] recording;
        Way[] ways = Array.Empty<Way>();
        SoloGhost[] ghosts = Array.Empty<SoloGhost>();
        LessonTargets targets;
        TrackView track;
        Camera view;
        RacePhysics road;
        double shownMs;

        /// <summary>The time of the rival's recording, 0 without one.</summary>
        public int RivalMs { get; private set; }
        public StoryRivals Rivals { get; private set; }

        // 追击 and 逃脱: three-dimensional separation for tracingLeft, independent of race order.
        float gapM;
        public int CompletedLaps => Forced == true && mission.chase != null ? physics.State.lapsDone : laps;
        // 淘汰赛
        int nextLine;
        bool lost;
        // the course's tasks
        int[] gates = Array.Empty<int>();
        int passed, crashes;
        double bonusMs;
        bool missed, blocked;
        (double until, string panel, double value)? flash;

        /// <summary>`recording`: the file with its rivals, or null.</summary>
        public StoryRace(StoryMission mission, Outfit outfit, byte[] recording)
        {
            (this.mission, course, this.recording, this.outfit) = (mission, mission.course, recording, outfit);
            (laps, limitMs) = (mission.laps, mission.timeLimitMs);
            hideMap = noWrongWay = course is { kind: "ItemAttack" or "ItemAttackCheckPoint" };
        }

        public override string Title => mission.kind == "Battle" ? Battle.Title : Story.Title;

        public override async Awaitable<SoloGhost[]> Load(TrackEntry entry, TrackView track, string server)
        {
            this.track = track;
            await SchoolBook.Open(server);
            if (hideMap || mission.ai is { mode: "item" }) items = new LocalItems();
            await base.Load(entry, track, server);
            if (course != null && items != null) await Arm(entry.id, server);
            if (mission.ai != null) return await Oppose(entry.id, server);
            if (recording == null) return ghosts;
            var run = Ksv.Read(recording);
            RivalMs = run.bestMs;
            for (int i = 0; i < run.records.Count; i++)
            {
                var (one, player) = (mission.knockout?.rivals.ElementAtOrDefault(i) ?? (i == 0 ? mission.rival : null), run.players[i]);
                if (one == null) continue;
                if (!string.IsNullOrEmpty(one.name)) player.name = one.name;
                if (one.kartId is { } kart && Content.Kart(kart) != null) player.kart = kart;
                if (one.characterId is { } character && Content.Rider(character, 0) != null) player.character = character;
                (player.paint, player.dye) = (one.paint ?? player.paint, one.dye ?? player.dye);
            }
            if (mission.knockout is { } knockout && (run.records.Count == 0 || run.records.Count > knockout.rivals.Length || run.records.Count != run.players.Count)) throw new InvalidDataException("对手录像无法读取。");
            ways = run.records.Select(record => new Way { stamps = record }).ToArray();
            return ghosts = await SoloGhost.Of(run, server, Offset, true);
        }

        /// <summary>So far the rivals run ahead of the clock, or behind it.</summary>
        int Offset => mission.chase?.startOffsetMs ?? mission.knockout?.startOffsetMs ?? 0;

        /// <summary>A course with something to shoot at: one slot, as in the lessons (storyCourseItems).</summary>
        async Awaitable Arm(string course, string server)
        {
            int rockets = this.course.rockets;
            (items.Capacity, items.Attacker, items.AimRange) = (1, "海盗船长", LessonRace.AimRange);
            if (rockets > 0) (items.StartSlots, items.Ammo, items.Refill) = (new[] { ItemIdx.Rocket }, rockets, false);
            else items.CubeItem = this.course.booster ? ItemIdx.Booster : ItemIdx.Rocket;
            items.Pull = LessonRace.Pull;
            items.OnHit = (target, item) => { if (targets != null && targets.IsBoard(target) && physics.State.done == 0) targets.Hit(target, RaceMs, true); };
            if (SchoolBook.Targets(course) is not { Length: > 0 } dummies) return;
            targets = new LessonTargets(dummies, string.IsNullOrEmpty(this.course.target) ? null : this.course.target, !string.IsNullOrEmpty(this.course.target), false, false);
            await targets.Load(server);
            items.Targets = targets.Targets;
        }

        /// <summary>Its own drivers, on the lines that were recorded for the track.</summary>
        async Awaitable<SoloGhost[]> Oppose(string track, string server)
        {
            Rivals = new StoryRivals(mission.ai, Content.Solo(StoryRivals.Lines(track)) != null ? await SchoolPack.Open(StoryRivals.Lines(track), server) : null, laps);
            if (items != null)
            {
                bool battle = mission.ai.battle != null;
                (items.Targets, items.Teams, items.Ahead, items.Struck) = (Rivals.Targets, battle, Rivals.Ahead, Rivals.Hit);
                items.Draw = Rivals.Draw;
                if (battle) items.ProtectAllies = item => Rivals.Protect(1, item);
                Rivals.Attack = (item, from, eta, at, point) => items.Attack(item, from, eta, at, point?.Unity);
                Rivals.Boxed = (from, to) => items.Scene.LeadsThroughBox(from.Unity, to.Unity);
            }
            bool Ray(Spot from, Spot movement, out Spot point, out Spot normal) => road.Road(from, movement, out point, out normal);
            return ghosts = await Rivals.Karts(server, () => Mathf.Clamp01((float)((shownMs - RaceMs) / (physics.TickSeconds * 1000) + 1)), id => items?.Scene?.MotionOf(id, items.RaceMs) != null, Ray);
        }

        protected override void Prepare()
        {
            road = new RacePhysics(physics);
            Rivals?.Enter(physics.Handle);
            if (course == null) return;
            // Some courses name their gates out of turn, and one gate can reach over several sections.
            var found = new SortedSet<int>();
            for (int i = 0; Surface(i) is { } surface; i++) if (checkpoint.Match(surface) is { Success: true } gate && int.Parse(gate.Groups[1].Value) is > 0 and var number) found.Add(number);
            gates = found.ToArray();
        }

        protected override void Began(Camera camera)
        {
            view = camera;
            Rivals?.Reset();
            targets?.Reset();
            (gapM, nextLine, lost, passed, crashes, bonusMs, missed, blocked, flash) = (0, 2, false, 0, 0, 0, false, false, null);
            for (int i = 0; i < ways.Length; i++)
            {
                var way = ways[i];
                (way.passed, way.eliminated) = (int.MaxValue, false);
                Follow(i, 0);
            }
            foreach (var ghost in ghosts) ghost.Out = false;
            Gone();
        }

        internal override void Gone() { if (course?.kind == "ItemAttackCheckPoint") Checkpoint(-1); }

        void Follow(int which, double raceMs)
        {
            var way = ways[which];
            var at = SoloGhost.At(way.stamps, Math.Max(0, raceMs + Ksv.GoMs + Offset), out int next);
            if (next < way.passed)
            {
                // Skip the dummy origin when the chase has a real grid stamp at the same time.
                // Crossing the start gate on the way to that dummy would change the rank.
                var grid = Math.Min(1, way.stamps.Length - 1);
                physics.Follow(FirstWay + which, way.stamps[grid].Point, true);
                way.passed = mission.chase != null && way.stamps[0] is { time: 0, x: 0, y: 0, z: -29500 }
                    && way.stamps[grid].time == 0 ? grid : 0;
            }
            for (; way.passed < next; way.passed++) physics.Follow(FirstWay + which, way.stamps[way.passed].Point);
            way.position = at.position;
            way.distance = physics.Follow(FirstWay + which, at.position);
            way.lap = physics.FollowedLap(FirstWay + which);
        }

        // ---- the ticks

        protected override void BeforeRun(in KartState state)
        {
            if (Rivals != null && items != null) Rivals.Drive(RaceMs, Spot.Of(state.position), state.lapDistance);
        }

        int Count => gates.Length * laps;
        /// <summary>Whether everything there was to shoot at is down.</summary>
        bool Cleared => targets is { Boards: > 0, Standing: false };

        /// <summary>The speed that the next gate asks for; some courses tell those of one lap only.</summary>
        double? Speed => course.kind != "MaxSpeed" || passed >= Count ? null : passed < course.speeds.Length ? course.speeds[passed] : passed % gates.Length is var again && again < course.speeds.Length ? course.speeds[again] : null;

        protected override void Entered(int which, in EnteredSection section, string surface)
        {
            if (course is null or { kind: "Delivery" or "ItemAttack" } || section.resetting != 0 || missed || blocked || passed >= Count || checkpoint.Match(surface) is not { Success: true } found) return;
            int gate = int.Parse(found.Groups[1].Value), index = Array.IndexOf(gates, gate);
            // A gate at the starting line, or the last one of an open course, is told after the lap was counted.
            int lap = Math.Min(section.lap - (section.section == FirstSection ? 1 : 0), laps);
            // Nothing is given twice for driving back over a gate.
            if (index < 0 || (lap - 1) * gates.Length + index != passed) return;
            if (TimeLimit > 0 && RaceMs > TimeLimit) { missed = true; return; }
            if (course.kind == "MaxSpeed")
            {
                double speed = physics.State.speedKmh;
                if (Speed is not { } least || !double.IsFinite(speed) || speed < least) { missed = true; return; }
                flash = (RaceMs + PassedMs, "passed", Math.Floor(speed));
            }
            else
            {
                if (course.kind == "ItemAttackCheckPoint" && !string.IsNullOrEmpty(course.target))
                {
                    // Behind what still stands one begins again at the gate before, where the box is.
                    if (items.Of($"target{gate - 1}") is not { alive: false }) { blocked = true; return; }
                    Checkpoint(which);
                }
                double bonus = passed < course.times.Length ? course.times[passed] : 0;
                bonusMs += bonus;
                if (bonus > 0) flash = (RaceMs + BonusMs, "bonus", bonus / 1000);
            }
            passed++;
        }

        protected override void AfterRun(in KartState state)
        {
            if (course == null) return;
            if (blocked) { blocked = false; Reset(); }
            if (course is { kind: "Delivery", maxCollisions: > 0 }) missed |= (crashes = state.crashes) > course.maxCollisions;
            if (missed) End(true);
        }

        protected override void Rules(in KartState state, KartKeys keys)
        {
            for (int i = 0; i < ways.Length; i++) Follow(i, RaceMs);
            if (mission.chase != null)
            {
                if (Chase(state) is { } won) End(!won);
            }
            else if (mission.knockout != null)
            {
                Eliminate(state);
                for (int i = 0; i < ways.Length; i++) ghosts[i].Out = ways[i].eliminated;
                if (lost) End(true);
            }
            if (Rivals != null && items == null) Rivals.Drive(RaceMs);
            if (Rivals?.Beaten == true) End(true);
            base.Rules(state, keys);
        }

        /// <summary>When the rival is at the finish.</summary>
        double RivalFinish => RivalMs > 0 ? RivalMs - Offset : double.PositiveInfinity;

        /// <summary>Use the same X, Z, Y float order and eight world units per metre as story-chase.ts.</summary>
        bool? Chase(in KartState state)
        {
            var delta = state.position - ways[0].position;
            gapM = Mathf.Sqrt(delta.x * delta.x + delta.z * delta.z + delta.y * delta.y) * 0.125f;
            if (RaceMs <= 0 || !float.IsFinite(gapM) || !float.IsFinite(state.lapDistance) || !double.IsFinite(ways[0].distance)) return null;
            if (RaceMs >= RivalFinish) return false;
            double routeLead = state.lapDistance - ways[0].distance;
            if (mission.kind == "Escape")
            {
                if (gapM > mission.chase.distanceM) return true;
                return RaceMs > -Offset && routeLead < 0 ? false : null;
            }
            if (routeLead > 0) return true;
            return gapM > mission.chase.distanceM ? false : null;
        }

        /// <summary>淘汰赛: at each line the last one is out, once all the others have passed it. With "rank" nobody is, and the first wins.</summary>
        void Eliminate(in KartState state)
        {
            var (lap, distance) = (state.lap, (double)state.lapDistance);
            var active = ways.Where(way => !way.eliminated).ToList();
            if (mission.knockout.type == "rank") { lost = active.Any(way => way.lap > laps && (lap <= laps || way.distance >= distance)); return; }
            while (nextLine <= laps + 1 && active.Count > 0)
            {
                var behind = active.Where(way => way.lap < nextLine).ToArray();
                bool late = lap < nextLine;
                if (behind.Length + (late ? 1 : 0) > 1) break;
                // Who crossed in the same tick is told apart by the way he has come.
                var last = late ? null : behind.Length > 0 ? behind[0] : active.OrderBy(way => way.distance).First();
                if (last == null || behind.Length == 0 && distance <= last.distance) { lost = true; return; }
                last.eliminated = true;
                active.Remove(last);
                nextLine++;
            }
        }

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        /// <summary>For DevRivals: the rules alone, for a player whose way is given; first with `run`, then tick by tick. 0: not decided, 1: cleared, 2: failed.</summary>
        internal int DevRule(KartPhysics on, Ksv run, double raceMs, in KartState state, double[] rivals)
        {
            DevAt(on, raceMs);
            if (run != null)
            {
                RivalMs = run.bestMs;
                ways = run.records.Select(record => new Way { stamps = record, passed = int.MaxValue }).ToArray();
                (nextLine, lost) = (2, false);
            }
            for (int i = 0; i < ways.Length; i++) { Follow(i, raceMs); (rivals[2 * i], rivals[2 * i + 1]) = (ways[i].distance, ways[i].lap); }
            if (mission.chase != null) return Chase(state) switch { true => 1, false => 2, _ => 0 };
            if (!lost) Eliminate(state);
            return lost ? 2 : 0;
        }
        internal int DevOut => ways.Select((way, i) => way.eliminated ? 1 << i : 0).Sum();
#endif

        // ---- the result

        public override bool Met(int elapsedMs)
        {
            if (lost || Rivals?.Won(elapsedMs) == false) return false;
            if (mission.chase != null && Forced == true) return true;
            if (mission.chase != null && elapsedMs >= RivalFinish) return false;
            if ((mission.kind == "Shadow" || mission.knockout?.type == "rank") && RivalMs > 0 && elapsedMs + (mission.knockout?.startOffsetMs ?? 0) >= RivalMs) return false;
            if (limitMs > 0 && elapsedMs > TimeLimit) return false;
            return course == null || course.kind switch
            {
                _ when missed => false,
                "Delivery" => course.maxCollisions == 0 || crashes <= course.maxCollisions,
                "ItemAttack" => Cleared,
                "ItemAttackCheckPoint" when !string.IsNullOrEmpty(course.target) && !Cleared && (Count == 0 || course.target == "target_gate") => false,
                "ItemAttackCheckPoint" when course.times.Length == 0 && Count == 0 => course.booster,
                _ => Count > 0 && passed == Count,
            };
        }

        // ---- the picture

        internal override void Show(double raceMs, in KartState shown, bool running)
        {
            shownMs = raceMs;
            targets?.Show(raceMs, shown.position, id => items.Scene.MotionOf(id, raceMs), view, track);
            if (running && raceMs >= 0 && mission.chase != null && !physics.Track.Warping) display.Count("chase", Math.Clamp(Math.Truncate(gapM), 0, 999));
            if (course != null)
            {
                if (course.kind == "Delivery") { if (course.maxCollisions > 0) display.Count("count", Math.Max(0, course.maxCollisions - crashes), $"hits{course.maxCollisions}"); }
                else if (flash is { } now && now.until > raceMs) display.Count(now.panel, now.value);
                else if (course.rockets > 0) display.Count("count", items.Left, "ammo");
                else if (Speed is { } speed) display.Count("speed", speed);
            }
            base.Show(raceMs, shown, running);
        }

        protected override double TimeLimit => limitMs > 0 ? limitMs + bonusMs : 0;

        internal override void Close()
        {
            base.Close();
            targets?.Dispose();
            targets = null;
        }
    }
}
