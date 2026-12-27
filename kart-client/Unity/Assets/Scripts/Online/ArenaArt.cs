using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json;
using UnityEngine;

namespace KartClient
{
    /// <summary>A scene of the game as pictures one after the other, one every `stepMs`: `columns` x `rows` of them on each sheet.</summary>
    public sealed class ArtFilm { public string name, picture; public float[] at; public int[] cell; public int stepMs, frames, columns, rows; }
    public sealed class ArtGiant { public int zeroMs; public ArtNode[] steps; }
    public sealed class ArtDraws { public Dictionary<int, string> karts, pets, effects; public Dictionary<int, Dictionary<int, string>> things; }
    public sealed class ArenaData
    {
        public Dictionary<string, ArtNode[]> pages;
        public Cover[] covers;
        public ArtFilm[] films;
        public ArtGiant giant;
        public ArtDraws rp;
        /// <summary>Texts of the original's string bags.</summary>
        public Dictionary<string, string> words;
        /// <summary>What the start card calls the games that have a name of their own there.</summary>
        public Dictionary<string, string> cards;
        /// <summary>The ground of the own row of results in the colour of each team, in the duo games and in 组队夺旗赛.</summary>
        public string[] own, ownFlag;
    }

    /// <summary>The pictures and pages of the rooms' other games, from Resources/arena (tools/arena2d.py). RaceArt finds their pictures and covers too.</summary>
    static class ArenaArt
    {
        static ArenaData data;
        public static ArenaData Data
        {
            get
            {
                if (data != null) return data;
                data = JsonConvert.DeserializeObject<ArenaData>(KartBase.Art.Load<TextAsset>("arena/arena").text);
                foreach (var cover in data.covers) cover.home = "arena";
                return data;
            }
        }

        public static Cover Cover(string name) => Array.Find(Data.covers, cover => cover.name == name);

        /// <summary>Paints a film as it is after `ms`; `moved` and `grown` place its stage of 1600 x 900.</summary>
        public static void Film(Sheet sheet, string name, float ms, Vector2 moved = default, float grown = 1)
        {
            var film = Array.Find(Data.films, one => one.name == name);
            int frame = (int)(ms / film.stepMs);
            if (frame < 0 || frame >= film.frames) return;
            int page = film.columns * film.rows, at = frame % page;
            sheet.Draw(film.picture + frame / page, moved.x + film.at[0] * grown, moved.y + film.at[1] * grown, film.at[2] * grown, film.at[3] * grown,
                new Rect(at % film.columns * (film.cell[0] + 2) + 1, at / film.columns * (film.cell[1] + 2) + 1, film.cell[0], film.cell[1]));
        }
    }

    /// <summary>What a panel of a page is at the moment, where that is not what the page says; `move` takes its children along.</summary>
    struct ArtState { public bool? shown; public bool phone; public string text; public int? ink; public Vector2 move; public Action<ArtNode, Vector2> paint; }

    /// <summary>A page as the web client laid it out, painted onto a sheet with what the moment changes.</summary>
    sealed class ArtPage
    {
        readonly ArtNode[] nodes;
        readonly bool[] seen;
        readonly Vector2[] offset;

        public ArtPage(string name) => (seen, offset) = (new bool[(nodes = ArenaArt.Data.pages[name]).Length], new Vector2[nodes.Length]);

        public ArtNode this[string name] => nodes.First(node => node.name == name);

        /// <summary>Whether a panel lies in one of that name.</summary>
        public bool Under(ArtNode node, string name)
        {
            for (int at = node.parent; at >= 0; at = nodes[at].parent) if (nodes[at].name == name) return true;
            return false;
        }

        public void Paint(Sheet sheet, Func<ArtNode, ArtState> state, Vector2 moved = default, float alpha = 1)
        {
            for (int i = 0; i < nodes.Length; i++)
            {
                var node = nodes[i];
                bool under = i == 0 || node.parent < 0 || seen[node.parent];
                var now = under ? state(node) : default;
                if (!(seen[i] = under && (now.shown ?? !node.hidden))) continue;
                offset[i] = now.move + (i == 0 || node.parent < 0 ? moved : offset[node.parent]);
                float x = node.at[0] + offset[i].x, y = node.at[1] + offset[i].y;
                string text = now.text ?? node.text;
                if (now.paint != null) { now.paint(node, new Vector2(x, y)); continue; }
                if (node.fill != null) { var (ink, cover) = Ink(node.fill); sheet.Fill(x, y, node.at[2], node.at[3], ink, cover * alpha); }
                if (node.characters != null) { if (!string.IsNullOrEmpty(text)) sheet.Count(node.picture, node.characters, text, x, y); continue; }
                if (node.picture != null) sheet.Draw(node.picture, x, y, node.at[2], node.at[3], node.part is { } part ? new Rect(part[0], part[1], part[2] - part[0], part[3] - part[1]) : null, alpha);
                if (node.kind == "Label" && !string.IsNullOrEmpty(text)) Write(sheet, node, text, x, y, now.ink ?? Ink(node.color).ink, now.phone);
            }
        }

        /// <summary>One line where the original sets it, with its black line about white and coloured letters.</summary>
        static void Write(Sheet sheet, ArtNode node, string text, float x, float y, int ink, bool phone)
        {
            string align = node.align, digits = new(node.render.Where(char.IsDigit).ToArray());
            int size = digits.Length > 0 ? int.Parse(digits) : 16, side = align.Contains("right") ? 1 : align is "center" || align.Contains("hcenter") ? 0 : -1;
            float high = align.Contains("vcenter") || align == "center" ? node.at[3] : size + 4;
            if (phone && side < 0) x += PhoneMark.Aside;
            PhoneMark.Before(sheet, phone, text, x, y, node.at[2], high, size, side);
            sheet.Write(text, x, y, node.at[2], high, size, ink, ink == 0 ? Sheet.NoRim : 0, side, thick: 0.55f, shrink: false);
        }

        static (int ink, float cover) Ink(string color)
        {
            switch (color)
            {
                case null or "white": return (0xffffff, 1);
                case "yellow": return (0xffff00, 1);
                case "red": return (0xff0000, 1);
                case "black": return (0, 1);
            }
            var parts = color.Split(' ', StringSplitOptions.RemoveEmptyEntries).Select(int.Parse).ToArray();
            return (parts[^3] << 16 | parts[^2] << 8 | parts[^1], parts.Length > 3 ? parts[0] / 255f : 1);
        }
    }
}
