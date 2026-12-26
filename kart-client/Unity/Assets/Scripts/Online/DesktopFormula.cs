using System;
using UnityEngine;

namespace KartClient
{
    sealed partial class DesktopPages
    {
        /// <summary>极速方程 opens over the page.</summary>
        void OpenFormula() => Run(async () =>
        {
            var under = page;
            await FormulaCup.Load(server.Address);
            if (page == under) new FormulaWindow(this, new FormulaCup(), false);
        });

        /// <summary>Its two windows, before the first round and after each (formula/formula-ui.ts of the web client).</summary>
        sealed class FormulaWindow
        {
            const int Navy = 0x2a3750, Line = 0xaab0be;

            readonly DesktopPages of;
            readonly FormulaCup cup;
            readonly RectTransform root;
            readonly FormulaRow[] totals;
            bool total;
            int lesson;
            /// <summary>The button that the Enter key presses; it is lit like one under the mouse.</summary>
            string focus;
            Action focused;

            public FormulaWindow(DesktopPages of, FormulaCup cup, bool raced)
            {
                (this.of, this.cup, total, focus) = (of, cup, cup.Complete, "next");
                if (raced) totals = cup.Totals();
                root = of.OpenWindow(of.Shut);
                const int Enter = 28, PadEnter = 156;
                root.gameObject.AddComponent<WebKeys>().Set(code => { if (code is Enter or PadEnter) focused?.Invoke(); });
                Easel.On(root, "Formula", raced ? PaintResults : PaintSetup).Now();
            }

            void Start(Easel b)
            {
                var (pages, round) = (of, cup);
                of.Shut();
                (pages.desk.ToRace, pages.tipsOpen) = (true, false);
                pages.Run(async () => { await Awaitable.NextFrameAsync(); pages.menus.RaceTask(round.Next(pages.server.Me?.account?.nickname ?? "自己", over => { if (over) new FormulaWindow(pages, round, true); })); });
            }

            static void Dialog(Easel b, string title, float x, float y, float width, float height, Action close)
            {
                b.Press("Shade", 0, 0, 1600, 900, null);
                b.Fill(0, 0, 1600, 900, 0, 150 / 255f);
                b.Frame("CaptionDialog", 0, x, y, width, height);
                b.Mid(title, 800, y + 23, 20, 0xffffff);
                b.Art("close_" + (b.StateOf("关闭") + 1), x + width - 36, y + 9, 26, 26);
                b.Press("关闭", x + width - 36, y + 9, 26, 26, close);
            }

            void Button(Easel b, string name, string label, float x, float y, float width, float height, Action pressed)
            {
                int state = Mathf.Max(b.StateOf(name), focus == name ? 1 : 0);
                b.Frame("TextButton", state, x, y, width, height);
                b.Mid(label, x + width / 2, y + height / 2, 16, state == 0 ? 0x3c3c3c : 0x005096);
                void Act() { focus = name; pressed(); }
                b.Press(name, x, y, width, height, Act);
                if (focus == name) focused = Act;
            }

            /// <summary>Lines of words from a place on, each `step` under the one before.</summary>
            static void Words(Easel b, string text, float x, float y, float width, int px, float step)
            {
                foreach (string line in b.Lines(text, px, width)) { b.From(line, x, y + px / 2f - (px > 16 ? 2 : 1), px, Navy); y += step; }
            }

            void PaintSetup(Easel b)
            {
                const float x = 308, y = 144;
                Dialog(b, "极速方程 · 单人挑战", 290, 103, 1020, 694, of.Shut);
                b.From("1 名玩家 + 19 名 NPC  ·  连续三回合  ·  累计积分争夺冠军", x + 14, y + 18, 20, Navy);
                Words(b, "选择难度", x + 16, y + 50, 450, 19, 23);
                for (int i = 0; i < 4; i++)
                {
                    int its = i;
                    Button(b, "difficulty" + i, (cup.level == i ? "✓ " : "") + FormulaCup.Levels[i].name, x + 16 + i * 112, y + 82, 102, 34, () => { cup.level = its; b.Again(); });
                }
                Words(b, FormulaCup.Levels[cup.level].advice, x + 16, y + 127, 440, 16, 24);
                Words(b, "三回合赛程", x + 16, y + 193, 440, 19, 23);
                for (int i = 0; i < FormulaCup.Rounds; i++) Words(b, $"第 {i + 1} 回合   {FormulaCup.Track(i)}", x + 16, y + 233 + i * 35, 440, 17, 35);
                Words(b, FormulaCup.Rules, x + 16, y + 367, 440, 16, 26);
                b.Fill(x + 478, y + 50, 1, 464, Line);
                Words(b, "原版玩法教程", x + 504, y + 50, 450, 19, 23);
                for (int i = 0; i < 2; i++)
                {
                    int its = i;
                    Button(b, "tutorial" + i, (lesson == i ? "● " : "") + FormulaCup.Lessons[i].title, x + 504 + i * 230, y + 86, 218, 30, () => { lesson = its; b.Again(); });
                }
                b.Fill(x + 504, y + 132, 450, 232, 0x101b2c);
                b.Fit(FormulaCup.Picture("tutorial" + (lesson + 1)), x + 518, y + 146, 422, 204, 1.8f);
                Words(b, FormulaCup.Lessons[lesson].text, x + 516, y + 383, 426, 18, 30);
                b.Mid("方向键驾驶  ·  Shift 漂移  ·  Ctrl 氮气  ·  Space 激进加速  ·  Esc 暂停", x + 485, y + 539, 16, Navy);
                Button(b, "cancel", "返回单人游戏", x + 294, y + 577, 150, 38, of.Shut);
                Button(b, "next", "开始三回合挑战", x + 464, y + 577, 230, 38, () => Start(b));
            }

            void PaintResults(Easel b)
            {
                const float x = 233, y = 111;
                bool final = cup.Complete;
                Dialog(b, final ? "极速方程 · 三回合总成绩" : "极速方程 · 回合成绩", 215, 70, 1170, 760, of.Shut);
                b.Fit(FormulaCup.Picture("round" + cup.Done), x + 330, y, 470, 58, 1.25f);
                b.Mid(cup.Summary(totals), x + 565, y + 81, 19, Navy);
                Button(b, "round", (total ? "" : "✓ ") + "本轮排名", x + 16, y + 110, 160, 34, () => { total = false; b.Again(); });
                Button(b, "total", (total ? "✓ " : "") + "累计排名", x + 188, y + 110, 160, 34, () => { total = true; b.Again(); });
                b.Upto(total ? "按累计积分排名 · 金色行是你的成绩" : "按本轮完赛顺序排名 · 金色行是你的成绩", x + 1114, y + 124, 15, Navy);
                for (int i = 0; i < 2; i++)
                {
                    float left = x + 16 + i * 560;
                    b.Fill(left, y + 160, 542, 32, 0x374f6f);
                    b.Mid("名次", left + 24, y + 175, 15, 0xffffff);
                    b.From("车手", left + 52, y + 175, 15, 0xffffff);
                    b.Upto("本轮用时", left + 355, y + 175, 15, 0xffffff);
                    b.Upto("本轮 / 总分", left + 524, y + 175, 15, 0xffffff);
                }
                var rows = total ? totals : cup.Last;
                for (int i = 0; i < rows.Length; i++)
                {
                    var row = rows[i];
                    var (round, all) = (Array.Find(cup.Last, one => one.id == row.id), Array.Find(totals, one => one.id == row.id));
                    bool own = row.id == 0;
                    int ink = own ? 0x623700 : Navy;
                    float left = x + 16 + i / 10 * 560, top = y + 197 + i % 10 * 37, middle = top + 16;
                    b.Fill(left, top, 542, 34, own ? 0xffdc7c : row.rank % 2 == 1 ? 0xe9eef5 : 0xf7f9fc);
                    b.Mid(row.rank.ToString(), left + 22, middle, 16, ink);
                    b.From(b.Short((own ? "▶ " : "") + row.name, 16, 215), left + 52, middle, 16, ink);
                    b.Upto(round.Time, left + 355, middle, 15, round.ms < 0 ? 0xb33630 : ink);
                    b.Upto($"{round.points} / {all.points}", left + 524, middle, 16, ink);
                }
                b.Mid(final ? "三回合挑战结束。重新挑战将从第一回合开始。" : $"已完成 {cup.Done} / 3 回合；下一回合保留所有车手的累计积分。", x + 565, y + 595, 15, Navy);
                Button(b, "cancel", "返回单人游戏", x + 354, y + 634, 160, 38, of.Shut);
                Button(b, "next", final ? "重新挑战" : $"开始第 {cup.Done + 1} 回合", x + 536, y + 634, 240, 38, () =>
                {
                    if (!final) { Start(b); return; }
                    of.Shut();
                    new FormulaWindow(of, new FormulaCup { level = cup.level }, false);
                });
            }
        }
    }

    /// <summary>What the race shows of it on the desktop: the energy, the place and the button.</summary>
    sealed class DesktopFormulaDisplay
    {
        readonly FormulaRace race;
        readonly Easel board;
        static Texture2D plate;

        public DesktopFormulaDisplay(RectTransform over, FormulaRace race)
        {
            this.race = race;
            if (!plate) plate = Plate();
            board = Easel.On(over, "Formula", Paint);
            board.beat = 0.01f;
            board.Now();
        }

        public void Remove() => UnityEngine.Object.Destroy(board.gameObject);

        const int Corner = 6;

        /// <summary>The button's ground, #15283de8 with a line of #f5cb68 around it and corners of 5 pixels, to be drawn in nine parts.</summary>
        static Texture2D Plate()
        {
            const int size = 2 * Corner + 1;
            var picture = new Texture2D(size, size, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp };
            for (int y = 0; y < size; y++)
                for (int x = 0; x < size; x++)
                {
                    const float half = size / 2f;
                    var from = new Vector2(Mathf.Max(Mathf.Abs(x + 0.5f - half) - half + 5, 0), Mathf.Max(Mathf.Abs(y + 0.5f - half) - half + 5, 0));
                    float inside = 5 - from.magnitude, line = Mathf.Clamp01(1.5f - inside);
                    var color = Color.Lerp(WebUi.Hex(0x15283d, 0.91f), WebUi.Hex(0xf5cb68), line);
                    color.a *= Mathf.Clamp01(inside + 0.5f);
                    picture.SetPixel(x, y, color);
                }
            picture.Apply(false, true);
            return picture;
        }

        void Paint(Easel b)
        {
            const float x = 620, y = 687;
            const int Gold = 0xffe08a;
            var now = race.Now;
            b.Fill(x, y, 360, 95, 0x081425, 0.78f);
            b.From($"第 {race.Round} / 3 回合", x + 12, y + 16, 15, 0xffffff);
            b.Upto($"{race.Place(0) + 1} / 20 名", x + 348, y + 17, 16, Gold);
            float energy = Mathf.Clamp01(now.energy), wide = 148 * energy;
            b.Draw(FormulaCup.Picture("gauge"), x + 52, y + 35, 255, 26);
            b.Fill(x + 105, y + 40, wide, 14, now.boosting != 0 ? 0xff9a38 : 0xffcf49);
            if (wide > 0) b.Draw(FormulaCup.Picture("gaugeBar"), x + 105, y + 40, wide, 14, new Rect(53, 5, wide, 14));
            if (energy >= 1) b.Draw(FormulaCup.Picture("gaugeFull"), x + 52, y + 35, 255, 26);
            b.Upto($"{Mathf.FloorToInt(energy * 100)}%", x + 341, y + 47, 14, Gold);
            b.From(race.Status, x + 12, y + 78, 14, now.inPit != 0 ? 0x83f4d4 : 0xffffff);
            b.Upto($"撞晕 {now.hits}", x + 348, y + 78, 14, Gold);

            bool ready = race.Ready;
            float cover = ready ? 1 : 0.7f;
            string label = race.Label(" [Space]");
            float width = Mathf.Round(b.Wide(label, 14)) + 36, left = 800 - width / 2;
            const float top = y + 95, high = 36;
            float[] across = { left, left + Corner, left + width - Corner, left + width }, down = { top, top + Corner, top + high - Corner, top + high }, from = { 0, Corner, Corner + 1, 2 * Corner + 1 };
            for (int i = 0; i < 9; i++)
            {
                int column = i % 3, row = i / 3;
                b.Draw(plate, across[column], down[row], across[column + 1] - across[column], down[row + 1] - down[row], new Rect(from[column], from[row], from[column + 1] - from[column], from[row + 1] - from[row]), cover);
            }
            b.Mid(label, 800, top + 18, 14, 0xffe59e, alpha: cover);
            b.Press("Boost", left, top, width, high, race.Boost, !ready);
        }
    }
}
