using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

namespace KartClient
{
    /// <summary>
    /// What the others say in a room, in the player's language, as the server's AI translates it (chat-translation.ts of the web client). What was said
    /// stays as it is. Three lines are asked for at a time; one that got no answer may be asked for again after half a minute.
    /// </summary>
    public sealed class RoomTranslations
    {
        /// <summary>A line of another racer with the talk before it, the oldest first. Speaker 1 wrote the line, the others are numbered as they appear; names are not sent.</summary>
        public readonly struct Line
        {
            public readonly long sequence;
            public readonly string text;
            public readonly (int speaker, string text)[] context;
            public Line(long sequence, string text, (int, string)[] context) => (this.sequence, this.text, this.context) = (sequence, text, context);
        }

        // Obsolete replies must not replace newer translations after switching languages.
        public void Clear()
        {
            entries.Clear();
            queue.Clear();
        }

        /// <summary>The server refuses more than this.</summary>
        const int MostBefore = 8, Longest = 120;
        const int AtOnce = 3;
        public const int PauseMs = 30000;

        sealed class Entry { public string text; public bool pending = true; public double retryAt; }

        public readonly string roomId;
        readonly Func<Line, Task<string>> request;
        readonly Func<double> now;
        // The same words can mean something else later in the talk.
        readonly Dictionary<(long sequence, string text), Entry> entries = new();
        readonly Queue<(Line line, Entry entry, Action changed)> queue = new();
        int active;

        /// <summary>`request` answers null when there is no translation; `now` in ms.</summary>
        public RoomTranslations(string roomId, Func<Line, Task<string>> request, Func<double> now) => (this.roomId, this.request, this.now) = (roomId, request, now);

        /// <summary>The line in the player's language, null when there is nothing to add to it.</summary>
        public string Of(long sequence, string text) => entries.TryGetValue((sequence, text), out var entry) && !string.IsNullOrEmpty(entry.text) && entry.text != text ? entry.text : null;

        /// <summary>The lines that there are now; `changed` whenever one of them has got another text.</summary>
        public void Sync(IReadOnlyList<Line> lines, Action changed)
        {
            var there = lines.Select(line => (line.sequence, line.text)).ToHashSet();
            foreach (var key in entries.Keys.Where(key => !there.Contains(key)).ToArray()) entries.Remove(key);
            foreach (var line in lines)
            {
                var key = (line.sequence, line.text);
                if (entries.TryGetValue(key, out var known) && (known.pending || known.text != null || known.retryAt > now())) continue;
                queue.Enqueue((line, entries[key] = new Entry(), changed));
            }
            Pump();
        }

        void Pump()
        {
            while (active < AtOnce && queue.TryDequeue(out var next)) Work(next.line, next.entry, next.changed);
        }

        async void Work(Line line, Entry entry, Action changed)
        {
            bool Wanted() => entries.TryGetValue((line.sequence, line.text), out var one) && one == entry;
            active++;
            try
            {
                if (!Wanted()) return;
                string text = null;
                try { text = await request(line); }
                catch (Exception) { }  // as when there is none
                if (!Wanted()) return;
                (entry.pending, entry.retryAt, entry.text) = (false, now() + PauseMs, text);
                if (text != null && text != line.text) changed();
            }
            finally { active--; Pump(); }
        }

        /// <summary>The others' lines of a room's talk; `read` makes of a line what is shown of it. For all who hear a line it comes out alike, so that the server translates it once.</summary>
        public static List<Line> Lines(IEnumerable<ChatLine> chat, string playerId, Func<string, string> read)
        {
            var said = chat.Select(line => (line.sequence, line.playerId, text: read(line.text))).Where(line => line.text.Trim() != "" && Letters(line.text) <= Longest).ToArray();
            var lines = new List<Line>();
            for (int i = 0; i < said.Length; i++)
            {
                if (said[i].playerId == playerId) continue;
                var speakers = new List<string> { said[i].playerId };
                var context = said[Math.Max(0, i - MostBefore)..i].Select(earlier =>
                {
                    if (!speakers.Contains(earlier.playerId)) speakers.Add(earlier.playerId);
                    return (speakers.IndexOf(earlier.playerId) + 1, earlier.text);
                }).ToArray();
                lines.Add(new Line(said[i].sequence, said[i].text, context));
            }
            return lines;
        }

        /// <summary>A sign outside the first 65536 is one, too.</summary>
        static int Letters(string text)
        {
            int count = text.Length;
            for (int i = 1; i < text.Length; i++) if (char.IsSurrogatePair(text[i - 1], text[i])) count--;
            return count;
        }
    }
}
