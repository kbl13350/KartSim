using System.Collections.Generic;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// What tells before a start alone that the garage has tuned the kart: chips that float beside it until a second before GO and
    /// then shrink away, and a banner that slides in from the left and names what was tuned (dr and x7 of the web client).
    /// </summary>
    sealed class KartTuning
    {
        const int Rows = 3, Width = 240, Height = 40, Begins = 6000, Stays = 3000;
        const float Shrinks = 0.95f;
        static readonly Matrix4x4[] places = { Matrix4x4.Translate(new Vector3(-0.85f, 1.25f, 1.1f)), Matrix4x4.Translate(new Vector3(0.85f, 1.25f, 1.1f)) };
        /// <summary>By the hundreds of a factory's ability, and by the number of a skill.</summary>
        static readonly string[] abilities = { null, "最高速度", "加速度", "弯道加速度", "组队加速器时间", "加速时间", "启动加速时间", "变形加速度", "集气速度", "漂移最佳化" },
            skills = { null, "普通行驶加速度", "弯道加速", "最高速度", "加速时间", "组队加速时间", "启动加速时间", "变形加速度", "漂移最佳化", "集气速度" }, levels = { null, "一级", "二级", "三级" };

        readonly ItemModel chips;
        readonly Texture2D ground;
        readonly List<string> rows;
        readonly float[] at = new float[Rows];
        readonly bool[] slides = new bool[Rows];
        static Sheet sheet;
        long begun = -1;
        float size;
        int steps;
        bool waits;

        KartTuning(ItemModels pack, string chips, List<string> rows)
        {
            if (chips != null) this.chips = pack[pack.Find(chips)];
            (ground, this.rows) = (pack.Picture(pack.Document.pictures[0].texture), rows);
        }

        /// <summary>What there is to tell of a kart with this build of the garage, or null.</summary>
        public static async Awaitable<KartTuning> Load(JToken build, int kart, string address)
        {
            if (build == null || KartDriving.Row(kart.ToString()) is not { } its) return null;
            string chips = null;
            var rows = new List<string>();
            if (its.grade == KartDriving.Xun)
            {
                if ((string)build["progression"]?["kind"] != "xun") return null;
                if ((int?)build["progression"]["level"] is >= 1 and <= 5) chips = "xun";
                foreach (var skill in build["progression"]["skills"] ?? new JArray())
                    if ((int?)skill["points"] is > 0 and var points && (int?)skill["id"] is > 0 and var id && id < skills.Length) rows.Add($"{skills[id]} +{points}");
            }
            else if (its.grade is >= 0 and < KartDriving.Xun && (bool?)build["factory"]?["active"] == true)
            {
                chips = "factory";
                if (build["factory"]["abilities"] is JArray { Count: Rows } three)
                    foreach (int ability in three)
                        if (ability / 100 is > 0 and var kind && kind < abilities.Length && ability % 100 is > 0 and var level && level < levels.Length) rows.Add($"{abilities[kind]} {levels[level]}");
            }
            if (rows.Count > Rows) rows.Clear();
            return (chips != null || rows.Count > 0) && await KartDriving.LoadTuning(kart, address) is { } pack ? new KartTuning(pack, chips, rows) : null;
        }

        /// <summary>The start is waited for anew.</summary>
        public void Reset()
        {
            (begun, waits) = (-1, false);
            for (int i = 0; i < Rows; i++) (at[i], slides[i]) = (0, i >= Rows - rows.Count);
            if (sheet?.Root) sheet.Clear();
        }

        /// <summary>In every picture of the countdown, after Show.</summary>
        public void Count(float untilGo, long now)
        {
            if (waits && untilGo <= 1) size *= Shrinks;
            waits = untilGo > 1;
            if (waits && begun < 0) (begun, size) = (now, 1);
            if (waits && rows.Count > 0) Slide(untilGo * 1000);
        }

        /// <summary>`steps`: pictures of the web client since the last time.</summary>
        public void Show(int steps)
        {
            this.steps = steps;
            for (int step = 0; step < steps && !waits && begun >= 0; step++)
                if (3 * size * size < 0.002f) begun = -1; else size *= Shrinks;
        }

        void Slide(float left)
        {
            if (!sheet?.Root) sheet = new Sheet("Tuning", RaceHud.Current.Under);
            sheet.Begin();
            for (int row = Rows - rows.Count; row < Rows; row++)
            {
                if (!slides[row]) continue;
                float target = 328 - 20 * row, begins = target / 1000;
                // The web client adds to the speed in every picture.
                for (int step = steps; step-- > 0;)
                {
                    float age = Begins - left - step * 1000f / 60;
                    if (age < 0) continue;
                    if (age >= Stays) slides[row] = (at[row] -= begins * (age - Stays)) > 1;
                    else if (target - at[row] is > 0 and var missing) at[row] = missing < 5 ? target : at[row] + begins * age;
                }
                if (Begins < left || !slides[row]) continue;
                float x = Mathf.Round(at[row]), y = 435 + 38 * row;
                sheet.Draw(ground, x, y, Width, Height);
                sheet.Write(rows[row - Rows + rows.Count], x - 1, y - 6, Width, Height, 16, 0xffffff, 0x0065e1, 0, thick: 0.55f, shrink: false, apart: 2);
            }
            sheet.End();
        }

        /// <summary>`kart`: from its root's frame to the scene.</summary>
        public void Draw(long now, in Matrix4x4 kart, Transform view, ItemDraws draws)
        {
            if (chips == null || begun < 0) return;
            foreach (var place in places) chips.Draw(now - begun, kart * place * Matrix4x4.Scale(Vector3.one * size), view, draws);
        }
    }
}
