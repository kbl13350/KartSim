using System;
using Cell = KartBase.Cell;
using Native = KartBase.Native;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in from the chapters' pack (tools/school_content.py)
    /// <summary>A driver of the story as its chapter describes him (StoryAi of story/story-ai.ts); the first one carries the others.</summary>
    sealed class StoryAi
    {
        public int character, kart, kartPaint, characterColor, level, uniform, headBand, handGearL, goggle, balloon;
        public string playerName, mode;
        public double speed, accel, startTick;
        public int[] items = Array.Empty<int>();
        public StoryAi[] opponents = Array.Empty<StoryAi>();
        /// <summary>Use the full story AI pool. False restricts the draw to the chapter list.</summary>
        public bool freeItems;
        /// <summary>In 挑战赛: his team and how often its drivers attack.</summary>
        public RivalBattle battle;
    }
    sealed class RivalBattle { public int team; public double useGap, useProb, specialStart, saGap, saProb; public int[] specials = Array.Empty<int>(); }

    [StructLayout(LayoutKind.Sequential)]
    struct RivalSpot { public double x, y, z; public readonly Spot Spot => new(x, y, z); }
    /// <summary>KcRival of native/kart_client.h, in the web's frame.</summary>
    [StructLayout(LayoutKind.Sequential)]
    struct RivalPose { public RivalSpot position, right, up, forward; public double distance, finishMs; }
#pragma warning restore 0649

    /// <summary>
    /// The drivers of a story race or of 挑战赛 (StoryAiRace of the web client): each follows a line through the course, which the plugin
    /// drives (native/rivals.h); what slows them down, what they use and whom they attack is decided here. Places are the web's.
    /// </summary>
    sealed class StoryRivals
    {
        static int kc_struct_size(int index) => unchecked((int)Native.Call("kc_struct_size", index));
        static void kc_rivals_clear(IntPtr race) => Native.Call("kc_rivals_clear", race);
        static unsafe int kc_rival_add(IntPtr race, float[] points, int count, double speed, double accel, int laps)
        {
            fixed (float* pPoints = points)
                return unchecked((int)Native.Call("kc_rival_add", race, Cell.In(pPoints, checked(points.Length * sizeof(float))), count, speed, accel, laps));
        }
        static void kc_rival_reset(IntPtr race, int which) => Native.Call("kc_rival_reset", race, which);
        static void kc_rival_halt(IntPtr race, int which) => Native.Call("kc_rival_halt", race, which);
        static void kc_rival_advance(IntPtr race, int which, double ms, double factor, double elapsedMs) => Native.Call("kc_rival_advance", race, which, ms, factor, elapsedMs);
        static unsafe void kc_rival_state(IntPtr race, int which, out RivalPose pose)
        {
            pose = default;
            fixed (RivalPose* pPose = &pose)
                Native.Call("kc_rival_state", race, which, Cell.Out(pPose, sizeof(RivalPose)));
        }
        static unsafe void kc_rival_ahead(IntPtr race, int which, double metres, out RivalSpot point)
        {
            point = default;
            fixed (RivalSpot* pPoint = &point)
                Native.Call("kc_rival_ahead", race, which, metres, Cell.Out(pPoint, sizeof(RivalSpot)));
        }

        const double Boosting = 1.35, Slowed = 0.4;
        const int SpecialEtaMs = 900;

        /// <summary>One of them.</summary>
        public sealed class Rival
        {
            public StoryAi config;
            public int lane;
            public ItemTarget target;
            public RivalPose was, now;
            /// <summary>Metres before the player.</summary>
            public double lead;
            internal double elapsed, stoppedUntil, shieldUntil, boostUntil, immuneUntil, slowUntil, angelUntil, lastPickup, nextSpecial;
            internal int specials;
            internal double[] DevNow => new[] { now.position.x, now.position.y, now.position.z, lead, boostUntil, shieldUntil, angelUntil, -1, target.alive ? 1 : 0 };
            public bool Boosts => elapsed >= 0 && elapsed < boostUntil;
            public double FinishMs => now.finishMs < 0 ? double.PositiveInfinity : now.finishMs;
        }

        public readonly Rival[] All;
        public ItemTarget[] Targets => Array.ConvertAll(All, one => one.target);
        readonly StoryAi config;
        readonly float[][] lines;
        readonly int laps;
        IntPtr race;
        double lastItemRoll;

        /// <summary>From 0 to below 1.</summary>
        public Func<double> Chance = () => UnityEngine.Random.value is var one && one < 1 ? one : 0;
        /// <summary>Uses an item: which, who, after how long it arrives, at whom (null: at the player) and where it lands.</summary>
        public Action<int, string, double, string[], Spot?> Attack;

        public static string Lines(string track) => "lines-" + track;

        /// <summary>`lines`: the pack with the recorded lines of the track, null where there is none.</summary>
        public StoryRivals(StoryAi config, SchoolPack lines, int laps)
        {
            if (kc_struct_size(18) != Marshal.SizeOf<RivalPose>()) throw new InvalidOperationException("The kartclient library does not match StoryRivals.cs; run native/build.sh again.");
            (this.config, this.laps) = (config, laps);
            All = config.opponents.Prepend(config).Select((one, i) => new Rival { config = one, lane = i,
                target = new ItemTarget { id = i > 0 ? $"story-rival-{i}" : "story-rival", name = one.playerName, team = one.battle?.team ?? 0 } }).ToArray();
            this.lines = Array.ConvertAll(All, one => lines == null ? Array.Empty<float>() : Line(lines.File(lines.Has(one.lane.ToString()) ? one.lane.ToString() : "0")));
        }

        /// <summary>The places of a recorded line (decodeStoryPath): z is up in the file, and it repeats where the kart stood.</summary>
        static float[] Line(byte[] file)
        {
            byte[] body = Ksv.Plain(file);
            int count = body.Length < 17 ? 0 : BitConverter.ToInt32(body, 13);
            if (body.Length < 17 || count * 12L + 17 > body.Length) throw new InvalidDataException("故事 AI 路径数据不完整。");
            var points = new List<float>();
            var last = new Spot(double.PositiveInfinity, 0, 0);
            for (int i = 0; i < count; i++)
            {
                float At(int which) => BitConverter.ToSingle(body, 17 + i * 12 + which * 4);
                var point = new Spot(At(0), At(2), -At(1));
                if (!point.Finite) throw new InvalidDataException("故事 AI 路径坐标无效。");
                if (Spot.Dot(point, point) == 0 || (last - point).Length < 0.05) continue;
                points.AddRange(new[] { At(0), At(2), -At(1) });
                last = point;
            }
            if (points.Count < 6) throw new InvalidDataException("故事 AI 缺少行车路径。");
            return points.ToArray();
        }

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        internal static async Awaitable<Vector3[]> DevLine(string track, string server)
        {
            if (Content.Solo(Lines(track)) == null) return Array.Empty<Vector3>();
            var points = Line((await SchoolPack.Open(Lines(track), server)).File("0"));
            return Enumerable.Range(0, points.Length / 3).Select(i => new Spot(points[i * 3], points[i * 3 + 1], points[i * 3 + 2]).Unity).ToArray();
        }
#endif

        /// <summary>Puts them into the race, before its reset.</summary>
        public void Enter(IntPtr race)
        {
            this.race = race;
            kc_rivals_clear(race);
            for (int i = 0; i < All.Length; i++)
                if (kc_rival_add(race, lines[i], lines[i].Length / 3, All[i].config.speed, All[i].config.accel, laps) == 0) throw new InvalidDataException(KartPhysics.kc_last_error());
            Reset();
        }

        public void Reset()
        {
            lastItemRoll = 0;
            foreach (var one in All)
            {
                kc_rival_reset(race, one.lane);
                (one.slowUntil, one.angelUntil, one.shieldUntil, one.boostUntil, one.immuneUntil, one.lead, one.specials) = (0, 0, 0, 0, 0, 0, 0);
                // The head start of this driver.
                one.elapsed = one.stoppedUntil = -one.config.startTick;
                one.lastPickup = one.config.battle != null ? one.lane * 430 - 1200 : double.NegativeInfinity;
                one.nextSpecial = one.config.battle?.specialStart ?? double.PositiveInfinity;
                Place(one);
                one.was = one.now;
            }
        }

        void Place(Rival one)
        {
            one.was = one.now;
            kc_rival_state(race, one.lane, out one.now);
            var target = one.target;
            target.position = target.ground = one.now.position.Spot.Unity;
            target.rotation = Quaternion.LookRotation(one.now.forward.Spot.Unity, one.now.up.Spot.Unity);
            target.alive = one.now.finishMs < 0;
        }

        // ---- how it ends

        public int[] FinishTimes(double elapsedMs) => Array.ConvertAll(All, one => one.FinishMs <= elapsedMs ? (int)Math.Floor(one.FinishMs + 0.5) : 0);
        /// <summary>Whether the player is first; in 挑战赛 whether his team has the first.</summary>
        public bool Won(double elapsedMs)
        {
            if (elapsedMs <= 0) return false;
            if (config.battle == null) return All.All(one => elapsedMs < one.FinishMs);
            var (time, team) = (Math.Floor(elapsedMs + 0.5), 1);
            var times = FinishTimes(elapsedMs);
            for (int i = 0; i < All.Length; i++) if (times[i] != 0 && times[i] < time) (time, team) = (times[i], All[i].config.battle.team);
            return team == 1;
        }
        /// <summary>One of them is in before the player, which only a race of teams goes on after.</summary>
        public bool Beaten => config.battle == null && All.Any(one => !one.target.alive);

        // ---- for the player's items

        public ItemTarget Ahead(bool first)
        {
            var ahead = All.Where(one => one.target.alive && one.lead > 0 && one.config.battle?.team != 1).OrderBy(one => one.lead).ToArray();
            return (first ? ahead.LastOrDefault() : ahead.FirstOrDefault())?.target;
        }

        public int Draw() => Draw(All[0]);
        int Draw(Rival one) => one.config.items[(int)Math.Floor(Chance() * one.config.items.Length)];

        /// <summary>Something of the player's or of the other team reaches one of them.</summary>
        public (string result, string by) Hit(ItemTarget target, int item)
        {
            var one = Array.Find(All, rival => rival.target == target);
            var behaviour = ItemCatalog.Current.Get(item).behaviour;
            var verdict = ItemTuning.Decide(behaviour, new ItemTuning.Defences { immune = one.elapsed < one.immuneUntil, shield = one.elapsed < one.shieldUntil, angel = one.elapsed < one.angelUntil }, null, null);
            if (verdict.by == "shield") one.shieldUntil = 0;
            if (verdict.blocked) return ("blocked", verdict.by);
            if (behaviour.effect == "slow") one.slowUntil = one.elapsed + behaviour.effectMs;
            else if (config.battle != null || behaviour.effect is not ("reverse" or "cloud"))
            {
                kc_rival_halt(race, one.lane);
                one.stoppedUntil = one.elapsed + behaviour.effectMs;
                if (behaviour.effect == "trap") one.immuneUntil = one.stoppedUntil + (behaviour.escapeShieldMs ?? 0);
            }
            return ("hit", null);
        }

        /// <summary>The angel of a team covers all its drivers that are still on their way.</summary>
        public string[] Protect(int team, int item)
        {
            var members = All.Where(one => one.config.battle?.team == team && one.target.alive).ToArray();
            if (item == ItemIdx.Angel) foreach (var one in members) one.angelUntil = one.elapsed + ItemCatalog.Current.Get(item).behaviour.effectMs;
            return Array.ConvertAll(members, one => one.target.id);
        }

        // ---- a tick

        void Advance(Rival one, double ms)
        {
            kc_rival_advance(race, one.lane, ms, (one.elapsed < one.boostUntil ? Boosting : 1) * (one.elapsed < one.slowUntil ? Slowed : 1), one.elapsed);
            Place(one);
        }

        /// <summary>A race without items.</summary>
        public void Drive(double elapsedMs)
        {
            foreach (var one in All)
            {
                one.was = one.now;
                if (!one.target.alive) continue;
                double passed = elapsedMs - one.elapsed;
                one.elapsed = elapsedMs;
                if (passed > 0) Advance(one, passed);
            }
        }

        public void Drive(double elapsedMs, Spot player, double playerDistance)
        {
            foreach (var one in All)
            {
                one.was = one.now;
                if (!one.target.alive) continue;
                double passed = elapsedMs - Math.Max(one.elapsed, one.stoppedUntil);
                one.elapsed = elapsedMs;
                if (passed > 0) Advance(one, passed);
                if (one.target.alive) one.lead = one.now.distance - playerDistance;
            }
            if (config.battle != null)
            {
                foreach (var one in All) Fight(one, elapsedMs, player);
                return;
            }
            if (config.items.Length == 0 || config.level == 0 || elapsedMs - lastItemRoll <= 3000) return;
            lastItemRoll = elapsedMs;
            if (Beaten) return;
            var leads = All.Select(one => one.lead).Prepend(0d).ToArray();
            if (StoryTurn(config, leads, Chance) is not { } turn) return;
            var (actor, rival, item) = turn;
            var user = All[actor - 1];
            string from = user.target.id;
            var behaviour = ItemCatalog.Current.Get(item).behaviour;
            switch (item)
            {
                case ItemIdx.Booster or ItemIdx.Shield:
                    if (item == ItemIdx.Booster) user.boostUntil = elapsedMs + 3000;
                    else user.shieldUntil = elapsedMs + behaviour.effectMs;
                    Attack(item, from, 0, new[] { from }, null);
                    break;
                case ItemIdx.WaterBomb or ItemIdx.Banana or ItemIdx.Mine or ItemIdx.Cloud2:
                    var point = item == ItemIdx.WaterBomb ? Landing(user) :
                        user.now.position.Spot - user.now.forward.Spot * (behaviour.distance ?? 4);
                    Attack(item, from, 0, Array.Empty<string>(), point);
                    break;
                case ItemIdx.Devil:
                    Attack(item, from, 0, All.Where(one => one != user).Select(one => one.target.id).Prepend(LocalItems.Player).ToArray(), null);
                    break;
                default:
                    var other = rival == 0 ? null : All[rival - 1];
                    double gap = ((other?.now.position.Spot ?? player) - user.now.position.Spot).Length;
                    double eta = behaviour.speed is { } speed and > 0
                        ? Math.Min(behaviour.maxEtaMs ?? 0, Math.Max(300, Math.Floor(gap * 1000 / speed + 0.5))) : 0;
                    Attack(item, from, eta, new[] { other?.target.id ?? LocalItems.Player }, null);
                    break;
            }
        }

        // SnAiKartStage and SnAiKartStageEx use the same stage-wide timer and
        // weighted choices. Keep the draw order in sync with story-ai-items.ts.
        static readonly (int item, int weight)[] StoryPool =
        {
            (ItemIdx.Cloud2, 10), (ItemIdx.Ufo, 3), (ItemIdx.Devil, 4), (ItemIdx.WaterFly, 7),
            (ItemIdx.Rocket, 13), (ItemIdx.Banana, 8), (ItemIdx.WaterBomb, 11), (ItemIdx.Shield, 7),
            (ItemIdx.Mine, 5), (ItemIdx.Booster, 15),
        };

        // Slot zero is the player, all other slots are AI in grid order.
        internal static (int actor, int rival, int item)? StoryTurn(StoryAi ai, double[] leads, Func<double> random)
        {
            int count = leads.Length - 1, level = ai.level;
            if (count < 1 || level == 0 || (int)(random() * 100) > 20 * (level + 1)) return null;
            int DrawIndex(int[] weights)
            {
                int total = weights.Sum();
                if (total == 0) return -1;
                int roll = (int)(random() * total);
                return Array.FindIndex(weights, weight => (roll -= weight) < 0);
            }
            int[] order = Enumerable.Range(0, leads.Length).OrderByDescending(i => leads[i]).ToArray();
            int playerRank = Array.IndexOf(order, 0);
            int actor = 1 + DrawIndex(Enumerable.Range(1, count).Select(i =>
            {
                int gap = Math.Abs(Array.IndexOf(order, i) - playerRank);
                return gap == 1 ? 7 * level : 8 - gap;
            }).ToArray());
            int rival = 0;
            if ((int)(random() * 100) >= 40 + 10 * level && count > 1)
            {
                rival = 1 + (int)(random() * count);
                if (rival == actor) rival = rival % count + 1;
            }
            int rank = Array.IndexOf(order, actor);
            bool inFront = rank < Array.IndexOf(order, rival);
            int slot = DrawIndex(StoryPool.Select(choice =>
            {
                var (id, weight) = choice;
                if (!ai.freeItems && !ai.items.Contains(id)) return 0;
                return id switch
                {
                    ItemIdx.Rocket or ItemIdx.WaterBomb or ItemIdx.WaterFly => inFront ? 0 : weight,
                    ItemIdx.Banana or ItemIdx.Mine or ItemIdx.Cloud2 => inFront ? weight : 0,
                    ItemIdx.Ufo when rival == 0 && playerRank == 0 => weight + 4 * (level + 1),
                    _ => weight,
                };
            }).ToArray());
            if (slot < 0) return null;
            int item = StoryPool[slot].item;
            if (item == ItemIdx.WaterFly) rival = order[rank - 1];
            if (item == ItemIdx.Ufo)
            {
                if (rank == 0) return null;
                rival = order[0];
            }
            return (actor, rival, item);
        }

        /// <summary>He throws along his own line, round bends and over hills.</summary>
        Spot Landing(Rival one)
        {
            kc_rival_ahead(race, one.lane, ItemTuning.WaterBombAhead, out var point);
            return point.Spot;
        }

        /// <summary>挑战赛: each attacks only the other team, and sometimes one of its great skills falls on all of them.</summary>
        void Fight(Rival one, double elapsedMs, Spot player)
        {
            var battle = one.config.battle;
            if (battle == null || !one.target.alive || one.elapsed < one.stoppedUntil) return;
            string from = one.target.id;
            var foes = All.Where(other => other.target.alive && other.config.battle.team != battle.team).Select(other => (other.target.id, other.lead, point: other.now.position.Spot)).ToList();
            if (battle.team == 2) foes.Add((LocalItems.Player, 0, player));
            if (one.specials < battle.specials.Length && elapsedMs >= one.nextSpecial)
            {
                one.nextSpecial = elapsedMs + battle.saGap;
                if (Chance() * 100 < battle.saProb)
                {
                    Attack(battle.specials[one.specials++], from, SpecialEtaMs, foes.Select(foe => foe.id).ToArray(), null);
                    return;
                }
            }
            if (elapsedMs - one.lastPickup < battle.useGap) return;
            one.lastPickup = elapsedMs;
            if (Chance() * 100 >= battle.useProb) return;
            int item = Draw(one);
            var behaviour = ItemCatalog.Current.Get(item).behaviour;
            if (item is ItemIdx.Shield or ItemIdx.Booster)
            {
                if (item == ItemIdx.Shield) one.shieldUntil = elapsedMs + behaviour.effectMs; else one.boostUntil = elapsedMs + behaviour.effectMs;
                Attack(item, from, 0, new[] { from }, null);
                return;
            }
            if (item == ItemIdx.Angel)
            {
                Attack(item, from, 0, Protect(battle.team, item).Concat(battle.team == 1 ? new[] { LocalItems.Player } : Array.Empty<string>()).ToArray(), null);
                return;
            }
            var ahead = foes.Where(foe => foe.lead > one.lead).OrderBy(foe => foe.lead).ToArray();
            if (ahead.Length == 0) return;
            var target = item == ItemIdx.Ufo ? ahead[^1] : ahead[0];
            if (item == ItemIdx.WaterBomb) { Attack(item, from, 0, Array.Empty<string>(), Landing(one)); return; }
            double gap = (one.now.position.Spot - target.point).Length;
            Attack(item, from, behaviour.speed is { } speed and > 0 ? Math.Max(300, Math.Min(behaviour.maxEtaMs ?? 2500, Math.Floor(gap * 1000 / speed + 0.5))) : 0, new[] { target.id }, null);
        }

        // ---- the picture

        /// <summary>`road`: the ground they are put on, as a line between two points on a banked bend would lead through it.</summary>
        public async Awaitable<SoloGhost[]> Karts(string server, Func<double> between, Func<string, bool> thrown, RoadRay road)
        {
            var karts = new SoloGhost[All.Length];
            foreach (var one in All)
            {
                var its = one.config;
                var worn = new Dictionary<int, int>();
                foreach (var (slot, item) in new[] { (RiderWear.BalloonSlot, its.balloon), (RiderWear.GoggleSlot, its.goggle), (RiderWear.HeadBandSlot, its.headBand), (RiderWear.HandSlot, its.handGearL) }) if (item > 0) worn[slot] = item;
                karts[one.lane] = await SoloGhost.Of(new Ksv.Player { name = its.playerName, kart = its.kart, paint = its.kartPaint, character = its.character, dye = its.characterColor, uniform = its.uniform, startSlot = one.lane, worn = worn },
                    () => Stand(one, between(), thrown(one.target.id), road), server);
                one.target.view = karts[one.lane].View.transform;
            }
            return karts;
        }

        static KartState Stand(Rival one, double part, bool thrown, RoadRay road)
        {
            Spot Between(RivalSpot from, RivalSpot to) => from.Spot + (to.Spot - from.Spot) * part;
            Spot Unit(Spot of) => of * (1 / (of.Length is > 0 and var length ? length : 1));
            Spot position = Between(one.was.position, one.now.position), forward = Unit(Between(one.was.forward, one.now.forward));
            Spot right = Unit(new Spot(forward.z, 0, -forward.x)), up = Spot.Cross(forward, right);
            var (at, turn) = (position.Unity, Quaternion.LookRotation(forward.Unity, up.Unity));
            // What an item throws keeps its own way.
            if (!thrown)
            {
                var wire = new Spot(position.x, -position.z, position.y);
                var rows = new Rows
                {
                    a = new Vector3((float)right.x, -(float)forward.x, (float)up.x), b = new Vector3(-(float)right.z, (float)forward.z, -(float)up.z),
                    c = new Vector3((float)right.y, -(float)forward.y, (float)up.y),
                };
                var grounded = RemoteGround.Constrain(road, new RemotePose { position = wire, rotation = rows }, new MotionFrame { position = new Vector3((float)wire.x, (float)wire.y, (float)wire.z) }, 0, 0);
                (at, turn) = (grounded.position.Web.Unity, grounded.rotation.Unity);
            }
            var state = SoloGhost.Stand(at, turn, one.Boosts ? 1 : 0);
            state.lapDistance = (float)(one.was.distance + (one.now.distance - one.was.distance) * part);
            return state;
        }
    }
}
