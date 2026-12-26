using System;
using System.Collections.Generic;
using System.Linq;

namespace KartClient
{
    /// <summary>
    /// 像素娃娃机 without its pictures: what lies on the three belts, and what a row of grabs takes from them. The server plays the grabs again
    /// (server-go/internal/data/store/season_pixel.go), so every number here is the web client's (season/pixel.ts), also where it runs over.
    /// </summary>
    sealed class PixelGame
    {
        public const int Duration = 60000, Pause = 1200, Lanes = 3;
        public static readonly string[] Names = { "Fail", "Bronze", "Silver", "Gold", "Diamond" };
        static readonly int[] delays = { 380, 530, 675 }, points = { -100, 100, 200, 300, 600 };

        public struct Block { public int id, tier, x; }
        public struct Catch { public int id, tier, at; }

        public static IEnumerable<Block> Belt(PixelRound round, int lane, int at)
        {
            long distance = (long)at * Speed(round, lane) / 1000 + (round.seed >> lane * 8 & 255);
            for (int i = 0; i < 6; i++)
            {
                int id = (int)(distance / 235 + i) * 3 + lane, x = i * 235 - (int)(distance % 235);
                uint n = unchecked((round.seed ^ (uint)(id + 1) * 2246822519u) * 1664525u + 1013904223u);
                yield return new Block { id = id, tier = (int)((n >> 16) % 5), x = lane == 1 ? 960 - x : x };
            }
        }

        /// <summary>Pixels a second.</summary>
        public static int Speed(PixelRound round, int lane) => 105 + round.level * 25 + lane * 18;
        public static int Worth(PixelRound round, int tier) => points[tier] * (round.level + 1) / 2;

        /// <summary>What the grabs take; null if they cannot have been made.</summary>
        public static List<Catch> Replay(PixelRound round, IReadOnlyList<PixelMove> moves)
        {
            var taken = new HashSet<int>();
            var catches = new List<Catch>();
            int previous = -Pause, position = 4;
            if (round.level is < 1 or > 3 || moves.Count > 50) return null;
            foreach (var move in moves)
            {
                if (move.at is < 0 or >= Duration || move.column is < 0 or > 8 || move.at - previous < Pause || move.at - Math.Max(0, previous + 1000) < Math.Abs(position - move.column) * 100) return null;
                (previous, position) = (move.at, move.column);
                for (int lane = 0; lane < Lanes; lane++)
                {
                    int at = move.at + delays[lane];
                    if (at > Duration) break;
                    var under = Belt(round, lane, at).Where(one => Math.Abs(one.x - move.column * 120) <= 48 && !taken.Contains(one.id)).Take(1).ToArray();
                    if (under.Length == 0) continue;
                    taken.Add(under[0].id);
                    catches.Add(new Catch { id = under[0].id, tier = under[0].tier, at = at });
                    break;
                }
            }
            return catches;
        }

        public static int Score(PixelRound round, IEnumerable<Catch> catches) => Math.Max(0, catches.Sum(one => Worth(round, one.tier)));

        // ---- a round that is being played

        public readonly PixelRound round;
        readonly Func<long> now;
        readonly List<PixelMove> moves = new();
        List<Catch> caught = new();
        int moved = -100;
        public int Column { get; private set; } = 4;
        /// <summary>When the claw went down last.</summary>
        public int Grabbed { get; private set; } = -Pause;
        /// <summary>The grabs changed: what has been done so far is to be kept, should the client be left.</summary>
        public Action<string> keep;

        public PixelGame(PixelRound round, Func<long> now, string kept)
        {
            (this.round, this.now) = (round, now);
            var before = (kept ?? "").Split(',').Select(one => one.Split(':')).Where(one => one.Length == 2 && int.TryParse(one[0], out _) && int.TryParse(one[1], out _)).Select(one => new PixelMove { at = int.Parse(one[0]), column = int.Parse(one[1]) }).ToList();
            if (before.Count == 0 || Replay(round, before) is not { } catches) return;
            moves = before;
            (caught, Column, Grabbed) = (catches, moves[^1].column, moves[^1].at);
        }

        public int Elapsed => (int)Math.Clamp(now() - round.start, -Duration, 10L * Duration);
        public IReadOnlyList<PixelMove> Moves => moves;
        public IEnumerable<Catch> Until(int time) => caught.Where(one => one.at <= time);

        /// <summary>-1 to the left, 1 to the right, 0 grabs.</summary>
        public void Move(int direction)
        {
            int at = Elapsed;
            if (at is < 0 or >= Duration || at < Grabbed + 1000 || at - moved < 100) return;
            if (direction != 0) { (Column, moved) = (Math.Clamp(Column + direction, 0, 8), at); return; }
            if (at - Grabbed < Pause) return;
            var next = moves.Append(new PixelMove { at = at, column = Column }).ToList();
            if (Replay(round, next) is not { } catches) return;
            moves.Add(next[^1]);
            (caught, Grabbed) = (catches, at);
            keep?.Invoke(string.Join(",", moves.Select(one => $"{one.at}:{one.column}")));
        }

        /// <summary>How far the claw is down at a moment, and what it holds then (-1 nothing).</summary>
        public (int drop, int held) Claw(int time)
        {
            int since = time - Grabbed, contact = 675, held = -1;
            var all = Until(time).ToArray();
            if (all.Length > 0 && all[^1].at > Grabbed) (contact, held) = (all[^1].at - Grabbed, all[^1].tier);
            int drop = since is < 0 or >= 1000 ? 0 : since <= contact ? since : (int)Math.Floor(contact * (1000 - since) / (double)(1000 - contact) + 0.5);
            return (drop, since < 1000 ? held : -1);
        }
    }
}
