using System.Collections.Generic;
using UnityEngine;

namespace KartClient
{
    /// <summary>The original's place on the left of the desktop's race: the large figure and a row for every racer.</summary>
    sealed class RankBoard
    {
        public struct Row { public string id, name; public int rank, color; public bool own, finished, departed, phone; }

        const string Digits = "0123456789";
        const int Shown = 8;
        readonly Sheet sheet;
        /// <summary>The rows' order as laid out last: twice a second, the figures in them change at once.</summary>
        readonly List<int> order = new();
        float laidOut = -1;

        public RankBoard(Sheet sheet) => this.sheet = sheet;
        public void Reset() => laidOut = -1;

        /// <summary>The upper edge of a row.</summary>
        public static float Top(int row) => 310 + row * 33;
        /// <summary>Which row a racer is in now, -1 when not shown.</summary>
        public int RowOf(string playerId) => shown == null ? -1 : order.FindIndex(i => shown[i].id == playerId);
        IReadOnlyList<Row> shown;

        /// <summary>`rows` come in an order that stays; `place`: with the own place in large figures.</summary>
        public void Show(IReadOnlyList<Row> rows, int count, bool place = true)
        {
            shown = rows;
            if (laidOut < 0 || order.Count != Mathf.Min(rows.Count, Shown) || Time.time - laidOut >= 0.5f) Lay(rows);
            sheet.Begin();
            int rank = 1;
            foreach (var row in rows) if (row.own) rank = row.rank;
            if (place) Place(sheet, rank, count, 24, 212);
            for (int i = 0; i < order.Count; i++)
            {
                var row = rows[order[i]];
                float x = 2, y = Top(i);
                if (row.own) sheet.Draw("own", x + 24, y, 220, 30, tint: row.color);
                sheet.Draw("spot", x + 24, y, 30, 30, tint: row.color);
                if (!row.own) sheet.Draw("spot-line", x + 24, y, 30, 30);
                bool two = row.rank is > 9 and < 100;  // the first figure stands further to the left
                if (two) sheet.Draw("rank", x + 20, y + 4, 22, 22, new Rect(row.rank / 10 * 22, 0, 22, 22));
                sheet.Draw("rank", x + (two ? 42 : 28), y + 4, 22, 22, new Rect((row.rank > 99 ? 10 : row.rank % 10) * 22, 0, 22, 22));
                if (row.own) sheet.Draw("own-line", x + 24, y, 220, 30);
                if (row.departed) sheet.Draw("out", x + 210, y + 9, 28, 12);
                float left = x + (row.rank > 9 ? 65 : 61) - (row.phone ? 3 : 0), wide = 400;
                PhoneMark.Beside(sheet, row.phone, row.name, ref left, y - 1, ref wide, 31, 16);
                sheet.Write(row.name, left, y - 1, wide, 31, 16, 0xffffff, row.finished && !row.own ? 0x0000ff : 0, shrink: false, literal: true);
            }
            sheet.End();
        }

        /// <summary>The own place in large figures, and of how many.</summary>
        internal static void Place(Sheet sheet, int rank, int count, float x, float y)
        {
            if (rank > 9) x -= 20;
            sheet.Count("big", rank.ToString(), x, y, new Vector2(64, 80), Digits, perRow: 8);
            if (rank > 9) x += 64;
            int suffix = rank % 100 is 11 or 12 or 13 || rank % 10 is 0 or > 3 ? 3 : rank % 10 - 1;
            sheet.Draw("st", x + 59, y + 50, 40, 28, new Rect(suffix * 40, 0, 40, 28));
            sheet.Draw("diagonal", x + 91, y + 42, 24, 34);
            sheet.Count("count", count.ToString(), x + 111, y + 44, new Vector2(26, 34), Digits);
        }

        /// <summary>In the order of the places; of more than eight the first seven and one's own.</summary>
        void Lay(IReadOnlyList<Row> rows)
        {
            laidOut = Time.time;
            order.Clear();
            for (int i = 0; i < rows.Count; i++) order.Add(i);
            order.Sort((a, b) => rows[a].rank != rows[b].rank ? rows[a].rank - rows[b].rank : a - b);
            if (order.Count <= Shown) return;
            int own = order.FindIndex(i => rows[i].own), last = own >= Shown ? order[own] : order[Shown - 1];
            order.RemoveRange(Shown - 1, order.Count - Shown + 1);
            order.Add(last);
        }
    }
}
