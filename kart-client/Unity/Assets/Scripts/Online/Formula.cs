using System;
using Cell = KartBase.Cell;
using Native = KartBase.Native;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using UnityEngine;
using UnityEngine.InputSystem;

namespace KartClient
{
#pragma warning disable 0649
    // tools/solo_content.py formula
    [Serializable] public class FormulaDriver { public string name; public int kart, paint, character, dye; }
    [Serializable] public class FormulaLevel { public double[] tunings; }
    [Serializable] public class FormulaStage { public string track; public double[] pits; public FormulaDriver[] drivers; public FormulaLevel[] levels; }
    public partial class PackDocument { public FormulaStage[] formula; public PackRun[] formulaArt; }

    /// <summary>KcFormulaState and KcFormulaNpc of native/kart_client.h.</summary>
    [StructLayout(LayoutKind.Sequential)] struct FormulaNow { public float energy; public int boosting, inPit, hits, leftMs, over; }
    [StructLayout(LayoutKind.Sequential)] struct FormulaNpc { public Vector3 position, right, up, forward; public float speedKmh; public int boosting, stunned; }
#pragma warning restore 0649

    /// <summary>One round of 极速方程 (formula/formula-runtime.ts of the web client): the plugin drives the 19 others behind the own race and counts the energy, the hits and the places.</summary>
    sealed class FormulaRace
    {
        const int Drivers = 19;
        static int kc_struct_size(int index) => unchecked((int)Native.Call("kc_struct_size", index));
        static unsafe int kc_formula_begin(IntPtr race, int round, double[] tunings, double[] pits, int pitCount)
        {
            fixed (double* pTunings = tunings)
            fixed (double* pPits = pits)
                return unchecked((int)Native.Call("kc_formula_begin", race, round, Cell.In(pTunings, checked(tunings.Length * sizeof(double))), Cell.In(pPits, checked(pits.Length * sizeof(double))), pitCount));
        }
        static void kc_formula_end(IntPtr race) => Native.Call("kc_formula_end", race);
        static int kc_formula_activate(IntPtr race) => unchecked((int)Native.Call("kc_formula_activate", race));
        static unsafe void kc_formula_state(IntPtr race, out FormulaNow now, FormulaNpc[] npcs, int[] ids, int[] finishedMs)
        {
            now = default;
            fixed (FormulaNow* pNow = &now)
            fixed (FormulaNpc* pNpcs = npcs)
            fixed (int* pIds = ids)
            fixed (int* pFinishedMs = finishedMs)
                Native.Call("kc_formula_state", race, Cell.Out(pNow, sizeof(FormulaNow)), Cell.Out(pNpcs, checked(npcs.Length * sizeof(FormulaNpc))), Cell.Out(pIds, checked(ids.Length * sizeof(int))), Cell.Out(pFinishedMs, checked(finishedMs.Length * sizeof(int))));
        }

        /// <summary>The round that is raced.</summary>
        public static FormulaRace Current { get; private set; }
        static Action unshown;

        readonly FormulaStage stage;
        readonly int level;
        readonly int[] ids = new int[Drivers + 1], finishedMs = new int[Drivers + 1], stuns = new int[Drivers];
        FormulaNpc[] npcs = new FormulaNpc[Drivers], before = new FormulaNpc[Drivers];
        FormulaNow now;
        IntPtr race;
        bool spent;
        internal bool ConsumedSpace { get; private set; }

        public FormulaRace(FormulaStage stage, int round, int level) => (this.stage, Round, this.level) = (stage, round, level);

        public int Round { get; }
        public FormulaNow Now => now;
        /// <summary>Whether the race runs and the own kart is across the line, for the display; and how far the picture is between two ticks.</summary>
        public bool Running, Arrived, Paused;
        public float Between;
        /// <summary>Its place from 0 on; 0 is the player, 1 to 19 are the others.</summary>
        public int Place(int id) => Array.IndexOf(ids, id);

        /// <summary>Puts the round's drivers into the race that begins, or takes the last ones out.</summary>
        public static void Take(KartPhysics physics, FormulaRace next, RaceHud hud)
        {
            unshown?.Invoke();
            unshown = null;
            Current = next;
            if (next == null) { kc_formula_end(physics.Handle); return; }
            next.Begin(physics.Handle);
            if (WebUi.Wanted) unshown = new DesktopFormulaDisplay(hud.Over, next).Remove; else unshown = MobileFormulaDisplay.Show(hud, next);
        }

        void Begin(IntPtr handle)
        {
            if (kc_struct_size(14) != Marshal.SizeOf<FormulaNow>() || kc_struct_size(15) != Marshal.SizeOf<FormulaNpc>()) throw new InvalidOperationException("The kartclient library does not match Formula.cs; run native/build.sh again.");
            race = handle;
            if (kc_formula_begin(race, Round, stage.levels[level].tunings, stage.pits, stage.pits.Length / 9) == 0) throw new InvalidDataException(KartPhysics.kc_last_error());
            Array.Clear(stuns, 0, Drivers);
            (Running, Arrived, Between) = (false, false, 0);
            Read();
            Array.Copy(npcs, before, Drivers);
        }

        void Read() => kc_formula_state(race, out now, npcs, ids, finishedMs);

        /// <summary>After each tick of the race; false once it is over for all.</summary>
        public bool Tick()
        {
            (npcs, before) = (before, npcs);
            Read();
            for (int i = 0; i < Drivers; i++) if (npcs[i].stunned > before[i].stunned) stuns[i]++;
            return now.over == 0;
        }

        /// <summary>The energy, by its key or its button.</summary>
        public void Boost() { if (Running && kc_formula_activate(race) != 0) Read(); }
        /// <summary>The space bar gives the energy free when it can; that press is then not the burst's as well.</summary>
        public KartKeys Without(KartKeys keys)
        {
            var space = Keyboard.current?.spaceKey;
            if (space?.wasPressedThisFrame == true && Running && Ready) { spent = true; Boost(); }
            ConsumedSpace = spent;
            spent &= space?.isPressed == true;
            return spent ? keys & ~KartKeys.Exceed : keys;
        }

        // ---- its display

        string Left => now.leftMs < 0 ? "" : GameLanguage.Translate($" {Mathf.CeilToInt(now.leftMs / 1000f)} 秒");
        public string Status => Paused ? "已暂停" : Arrived ? "已完赛 · 等待其他车手" + Left : now.boosting != 0 ? "激进加速中 · 撞击 NPC" : now.inPit != 0 ? "PIT · 维修区充能" : now.energy >= 1 ? "能量已满 · 可以释放" : "跟随前车积攒能量";
        public bool Ready => now.energy >= 1 && now.boosting == 0 && !Paused && !Arrived;
        /// <summary>The words of the button for the energy; `key` is the key that does the same.</summary>
        public string Label(string key) => (now.boosting != 0 ? "激进加速中" : "激进加速" + key) + (now.leftMs >= 0 && !Arrived ? " · 剩余" + Left : "");

        /// <summary>What the own kart shows: its flame burns with the energy too.</summary>
        public KartState Flaming(KartState state)
        {
            if (now.boosting != 0) (state.physicsState, state.dualBoosterState, state.dualBoosterMode) = (3, 0, 0);
            return state;
        }

        KartState Stand(int driver)
        {
            var (from, to) = (before[driver], npcs[driver]);
            Vector3 Seen(Vector3 a, Vector3 b) { var at = Vector3.Lerp(a, b, Between); at.x = -at.x; return at; }
            // 3 is what the web client's drivers tell of their boost.
            var state = SoloGhost.Stand(Seen(from.position, to.position), Quaternion.LookRotation(Seen(from.forward, to.forward), Seen(from.up, to.up)), to.boosting != 0 ? 3 : 0);
            (state.speedKmh, state.collisionSequence, state.collisionStrength, state.lapDistance) = (to.speedKmh, stuns[driver], to.stunned, -Place(driver + 1));
            return state;
        }

        public async Awaitable<SoloGhost[]> Load(string server)
        {
            var ghosts = new SoloGhost[Drivers];
            for (int i = 0; i < Drivers; i++)
            {
                var (its, one) = (i, stage.drivers[i]);
                ghosts[i] = await SoloGhost.Of(new Ksv.Player { name = one.name, kart = one.kart, paint = one.paint, character = one.character, dye = one.dye, startSlot = i + 1 }, () => Stand(its), server);
            }
            return ghosts;
        }

        /// <summary>All 20 in the order of the round; who did not finish has no time and no points.</summary>
        public FormulaRow[] Rows(string own) => ids.Select((id, at) => new FormulaRow { id = id, name = id == 0 ? own : stage.drivers[id - 1].name, rank = at + 1, ms = finishedMs[at], points = finishedMs[at] < 0 ? 0 : ids.Length - at }).ToArray();
    }

    sealed class FormulaRow
    {
        public int id, rank, points, ms;
        public string name;
        public string Time => ms < 0 ? "DNF" : $"{ms / 60000}:{ms / 1000 % 60:00}.{ms % 1000:000}";
    }

    /// <summary>The three rounds and their points (timeattack/ready-formula.ts and FormulaChampionship of the web client).</summary>
    sealed class FormulaCup
    {
        public const string Title = "极速方程";
        public const int Rounds = 3;
        public static readonly (string name, string advice)[] Levels = { ("极易", "熟悉跟车充能与激进加速器，挑战极易档 NPC。"), ("容易", "保持跟车节奏，挑战容易档 NPC。"), ("普通", "把握超车时机，挑战普通档 NPC。"), ("困难", "合理利用激进加速和维修区，挑战困难档 NPC。") };
        public static readonly (string title, string text)[] Lessons = { ("跟车充能", "追随前方 NPC 行驶，积攒激进加速器能量。"), ("激进加速", "能量充满后按 Space，或点击比赛中的激进加速按钮。加速期间撞击 NPC，可使对手短暂眩晕。") };

        public const string Rules = "每回合按完赛名次计分。\n三回合积分累加，决定最终排名。\n激进加速时可撞晕 NPC；驶入维修区加快充能。";

        static PackData pack;
        static readonly Dictionary<string, Texture2D> pictures = new();

        public int level = 2;
        readonly List<FormulaRow[]> rounds = new();

        public static async Awaitable Load(string server) => pack ??= await Content.Get("solo", Content.Solo("formula") ?? throw new InvalidDataException("资源目录里没有极速方程"), server);
        static FormulaStage[] Stages => pack.Document.formula;
        public static TrackEntry Entry(int round) => Content.Track(Stages[round].track) ?? throw new InvalidDataException($"赛道 {Stages[round].track} 不在本地资源中");
        public static string Track(int round) => Entry(round).title;

        public static Texture2D Picture(string name)
        {
            if (pictures.TryGetValue(name, out var known) && known) return known;
            if (pack == null || Array.Find(pack.Document.formulaArt, one => one.name == name) is not { } found) return null;
            var picture = new Texture2D(2, 2, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp, name = name };
            picture.LoadImage(pack.Bytes(found.data).ToArray(), true);
            return pictures[name] = picture;
        }

        public int Done => rounds.Count;
        public bool Complete => Done == Rounds;
        public FormulaRow[] Last => rounds[^1];

        /// <summary>The next round; `back` hears whether it was raced to its end.</summary>
        public SoloTask Next(string own, Action<bool> back)
        {
            var (stage, track) = (Stages[Done], Entry(Done));
            var race = new FormulaRace(stage, Done + 1, level);
            return new SoloTask
            {
                track = track, mode = new SoloMode(SoloMode.Standard, false), formula = race, Rivals = race.Load,
                Back = _ =>
                {
                    bool over = race.Now.over != 0;
                    if (over) rounds.Add(race.Rows(own));
                    back(over);
                },
            };
        }

        /// <summary>By their points of all rounds so far, then by wins, then by the last round. The names are the last round's: one driver shows who he is there.</summary>
        public FormulaRow[] Totals()
        {
            var last = Last.ToDictionary(row => row.id);
            int Points(int id) => rounds.Sum(rows => rows.First(row => row.id == id).points);
            int Wins(int id) => rounds.Count(rows => rows[0].id == id && rows[0].ms >= 0);
            return last.Keys.OrderByDescending(Points).ThenByDescending(Wins).ThenBy(id => last[id].rank).ThenBy(id => id)
                .Select((id, at) => new FormulaRow { id = id, name = last[id].name, rank = at + 1, points = Points(id), ms = last[id].ms }).ToArray();
        }

        /// <summary>The summary over the table of results.</summary>
        public string Summary(FormulaRow[] totals)
        {
            var (row, total) = (Last.First(one => one.id == 0), totals.First(one => one.id == 0));
            return $"本轮 {(row.ms < 0 ? "DNF 未完赛" : $"第 {row.rank} 名")}  ·  获得 {row.points} 分  ·  累计 {total.points} 分  ·  总排名第 {total.rank} 名";
        }
    }
}
