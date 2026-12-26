using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>行驶练习: four prompts, each to be answered with held keys while the kart moves that way (license/license-mission.ts of the web client).</summary>
    sealed class KeyDrill
    {
        const double HoldMs = 800, LongestStepMs = 250, OkFallbackMs = 1000;
        const float Moving = 1.5f;
        public const string Ok = "ok@zz";
        static readonly (string scene, Func<KartKeys, float, bool> answered)[] prompts =
        {
            ("앞으로1@zz", (keys, speed) => Held(keys, KartKeys.Forward, KartKeys.Reverse) && speed > Moving),
            ("뒤로1@zz", (keys, speed) => Held(keys, KartKeys.Reverse, KartKeys.Forward) && speed < -Moving),
            ("오른쪽1@zz", (keys, speed) => Held(keys, KartKeys.Forward | KartKeys.Right, KartKeys.Left) && speed > Moving),
            ("왼쪽1@zz", (keys, speed) => Held(keys, KartKeys.Forward | KartKeys.Left, KartKeys.Right) && speed > Moving),
        };
        static bool Held(KartKeys keys, KartKeys all, KartKeys none) => (keys & all) == all && (keys & none) == 0;

        int at;
        double held, okUntil = -1;
        double? last;
        readonly double okMs = MissionDisplay.LengthOf(Ok) is > 0 and var ms ? ms : OkFallbackMs;

        public bool Done { get; private set; }
        public string Prompt => prompts[at].scene;

        /// <summary>What is to be shown from now on, null for the same as before.</summary>
        public string Update(KartKeys keys, float speed, double nowMs)
        {
            double passed = last is { } before ? Math.Clamp(nowMs - before, 0, LongestStepMs) : 0;
            last = nowMs;
            if (Done) return null;
            if (okUntil >= 0)
            {
                if (nowMs < okUntil) return null;
                okUntil = -1;
                Done = at >= prompts.Length;
                return Done ? null : Prompt;
            }
            if (prompts[at].answered(keys, speed)) held += passed;
            if (held < HoldMs) return null;
            (at, held, okUntil) = (at + 1, 0, nowMs + okMs);
            return Ok;
        }
    }

    /// <summary>
    /// A lesson of 驾照考试 while it is driven (license/license-mission.ts and license-item-race.ts of the web client): its items and
    /// targets, the attacks and hints of its course, and when it is cleared.
    /// </summary>
    sealed class LessonRace : SoloMission
    {
        /// <summary>导弹练习 is cleared the moment its board is down.</summary>
        const int EndsWithTargets = 3;
        internal const float AimRange = 300;
        internal static readonly JObject Pull = new() { ["acceleration"] = 60, ["maximumSpeed"] = 100 };
        const double FlyMs = 1500;
        static readonly Regex Devils = new(@"^devil\d*$");

        readonly LicenseStep step;
        readonly Queue<string> hints = new();
        readonly HashSet<string> fired = new();
        LessonTargets targets;
        KeyDrill drill;
        TrackView track;
        Camera view;
        string course;
        bool begun, cleared, trapped;

        /// <summary>What it asks for besides the line and the time is done.</summary>
        public bool Objective { get; private set; }
        /// <summary>What to tell when that is not done, or null.</summary>
        public string Failure { get; private set; }

        public LessonRace(LicenseStep step, Outfit outfit)
        {
            this.step = step;
            (this.outfit, laps, limitMs) = (outfit, step.laps, License.Limit(step));
            (hideMap, hideTime, noWrongWay) = (step.setup.hideMiniMap, !step.setup.showTimeUI, step.setup.wrongWayOff);
        }

        public override string Title => License.Title;

        public override async Awaitable<SoloGhost[]> Load(TrackEntry entry, TrackView track, string server)
        {
            (course, this.track) = (entry.id, track);
            await SchoolBook.Open(server);
            failsOffCourse = SchoolArt.Alone(course);
            if (step.rule == "item") items = new LocalItems();
            await base.Load(entry, track, server);
            if (items != null)
            {
                Equip();
                if (SchoolBook.Targets(course) is { Length: > 0 } dummies)
                {
                    var setup = step.setup;
                    bool water = items.StartSlots.Contains(ItemIdx.WaterBomb);
                    targets = new LessonTargets(dummies, setup.targetName, setup.targetArrow, setup.goalArrow, water);
                    await targets.Load(server);
                    items.Targets = targets.Targets;
                    if (targets.Boards > 0) Failure = water ? "任务失败：没有用水炸弹困住目标物。" : targets.Boards > 1 ? "任务失败：没有用导弹击中赛道上所有的海盗船长。" : "任务失败：没有用导弹击中目标物。";
                }
            }
            if (step.rival is not { } rival) return Array.Empty<SoloGhost>();
            var run = Ksv.Read(SchoolPack.Of(SchoolBook.Name).File(rival.ksv + ".ksv"));
            var driver = run.players[0];
            if (Regex.Match(step.name, "与(.+?)(?:的)?对决") is { Success: true } named) driver.name = named.Groups[1].Value;
            if (Content.Kart(rival.kartId) != null) driver.kart = rival.kartId;
            if (Content.Rider(rival.characterId, 0) != null) driver.character = rival.characterId;
            return await SoloGhost.Of(run, server);
        }

        void Equip()
        {
            var (setup, catalog) = (step.setup, ItemCatalog.Current);
            int Idx(string name) => catalog.Named(name)?.idx ?? throw new System.IO.InvalidDataException($"驾照考试第 {step.step} 关的道具 {name} 不在道具目录中。");
            int[] named = setup.slots.Select(Idx).ToArray();
            int cards = setup.oneTime ? 1 : -1;
            items.Capacity = setup.slotCount == 1 ? 1 : 2;
            items.StartSlots = named.Take(items.Capacity).ToArray();
            if (items.Capacity == 1 && named.Length > 1) (items.ChangeTo, items.ItemCards) = (named[1], cards);
            if (items.Capacity == 2 && named.Length == 2) items.SlotCards = cards;
            if (setup.cubeItem != null) items.CubeItem = Idx(setup.cubeItem);
            (items.Refill, items.AimRange, items.Attacker) = (setup.nonLimitItem, AimRange, "海盗船长");
            items.Pull = Pull;
            (items.OnHit, items.Landing) = (Struck, Landing);
            items.Sized = id => id == LocalItems.Player ? 1 : targets?.Scale ?? 1;
        }

        protected override void Began(Camera camera)
        {
            view = camera;
            (begun, cleared, trapped) = (false, false, false);
            hints.Clear();
            fired.Clear();
            targets?.Reset();
            drill = step.mission == 0 ? new KeyDrill() : null;
            Objective = items != null && targets?.Standing != true;
        }

        /// <summary>
        /// Where the player's water bomb lands: always so far down the course, as far off its centre line as the kart is. Only one thrown
        /// from the red band of the course reaches the target.
        /// </summary>
        Vector3? Landing()
        {
            const float Reach = ItemTuning.WaterBombAhead;
            var (at, forward) = (physics.State.position, physics.State.forward);
            if (items.Road(0) is { } here && items.Road(1) is { } next && items.Road(Reach) is { } there && next != here)
            {
                var way = (next - here).normalized;
                return there + (at - here) - way * Vector3.Dot(at - here, way);
            }
            forward.y = 0;
            return at + forward.normalized * Reach;
        }

        void Struck(ItemTarget target, int item)
        {
            // What lands after the finish is too late: it was judged without it.
            if (!targets.IsBoard(target) || physics.State.done != 0) return;
            targets.Hit(target, RaceMs, ItemCatalog.Current.Get(item)?.behaviour.family != "waterBomb");
            if (targets.Standing) return;
            Objective = true;
            cleared |= step.mission == EndsWithTargets;
            // With every board down the boxes give the magnet for the iron over the goal.
            if (targets.Iron) items.Give(ItemIdx.Magnet);
        }

        protected override void Entered(int which, in EnteredSection section, string surface)
        {
            if (!surface.StartsWith("event:")) return;
            string name = surface["event:".Length..];
            Attack(name);
            // A prompt of the drill is not interrupted by a hint.
            if (drill == null && SchoolArt.Hint(course, name) is { } scene) display.Play(scene, RaceMs);
        }

        /// <summary>What a point of the course throws at the player, once in a race.</summary>
        void Attack(string name)
        {
            if (items == null || Suspended) return;
            int item = name == "waterfly" ? ItemIdx.WaterFly : Devils.IsMatch(name) ? ItemIdx.Devil
                // Where one has a water bomb of one's own, the mark is where to throw it.
                : name == "waterbomb" && !items.StartSlots.Contains(ItemIdx.WaterBomb) ? ItemIdx.WaterBomb : 0;
            if (item == 0 || !fired.Add(name)) return;
            var behaviour = ItemCatalog.Current.Get(item).behaviour;
            if (item == ItemIdx.WaterFly)
            {
                hints.Enqueue("sheild");
                items.AttackPlayer(item, behaviour.maxEtaMs ?? FlyMs);
            }
            else if (item == ItemIdx.Devil) items.AttackPlayer(item, 0);
            // Thrown where the kart will be when it lands.
            else items.AttackPlayer(item, 0, physics.State.position + physics.State.velocity * (float)(behaviour.delayMs / 1000));
        }

        protected override void Rules(in KartState state, KartKeys keys)
        {
            if (!begun)
            {
                begun = true;
                if (drill != null) display.Play(drill.Prompt, RaceMs, true);
                else display.Play(step.setup.startTutoScene, RaceMs);
            }
            bool held = items?.Trapped == true;
            if (held && !trapped) hints.Enqueue("shakeHit");
            trapped = held;
            while (hints.Count > 0) display.Play(SchoolArt.Hint(course, hints.Dequeue()), RaceMs);
            if (drill?.Update(keys, state.forwardSpeed, RaceMs) is { } scene) display.Play(scene, RaceMs, scene != KeyDrill.Ok);
            if (drill?.Done == true) Objective = cleared = true;
            if (cleared) End(limitMs > 0 && RaceMs > limitMs);
            base.Rules(state, keys);
        }

        public override bool Met(int elapsedMs) => step.rule switch
        {
            "time" => step.timeMs == 0 || elapsedMs <= step.timeMs, "rival" => elapsedMs < step.rivalMs,
            "drill" => Objective, "item" => Objective && elapsedMs <= step.timeMs, _ => true,
        };

        internal override void Show(double raceMs, in KartState shown, bool running)
        {
            targets?.Show(raceMs, shown.position, id => items.Scene.MotionOf(id, raceMs), view, track);
            if (!running && display.Playing is not (null or KeyDrill.Ok)) display.Stop();
            base.Show(raceMs, shown, running);
        }

        internal override void Close()
        {
            base.Close();
            targets?.Dispose();
            targets = null;
        }
    }
}
