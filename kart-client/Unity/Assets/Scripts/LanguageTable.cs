using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;

namespace KartClient
{
    /// <summary>Chinese source strings and whole-message templates exported by tools/export_languages.mjs.</summary>
    sealed class LanguageTable
    {
        readonly Dictionary<string, string[]> entries;
        readonly Dictionary<char, List<Template>> byFirst = new(), byLast = new();
        readonly List<Template> byMiddle = new();
        readonly Dictionary<(string, int), string> recent = new();
        static readonly Regex slot = new(@"\{(\d+)\}");

        sealed class Template
        {
            public string[] parts, translations;
            public int[] indices;
            public LanguageTable catalog;
            public int specificity;

            // Match the complete message, never substitute individual syllables or words in a name.
            public string Match(string text, int language)
            {
                if (!text.StartsWith(parts[0], StringComparison.Ordinal) || !text.EndsWith(parts[^1], StringComparison.Ordinal)) return null;
                int at = parts[0].Length;
                var values = new string[indices.Length];
                for (int i = 0; i < indices.Length; i++)
                {
                    string next = parts[i + 1];
                    int end = i == indices.Length - 1 ? text.Length - next.Length : text.IndexOf(next, at, StringComparison.Ordinal);
                    if (end < at) return null;
                    values[indices[i]] = text.Substring(at, end - at);
                    at = end + next.Length;
                }
                if (catalog != null && values[0].Length < text.Length)
                    values[0] = catalog.Get(values[0], language);
                return slot.Replace(translations[language], match => values[int.Parse(match.Groups[1].Value)]);
            }
        }

        public LanguageTable(Dictionary<string, string[]> entries)
        {
            this.entries = entries;
            var sorted = new List<Template>();
            foreach (var key in entries.Keys.Where(key => key.Contains('{')))
            {
                // The 1.1.0 mobile players retain Regex.Matches but strip Regex.Split.
                var matches = slot.Matches(key);
                if (matches.Count == 0) continue;
                var template = new Template {
                    parts = new string[matches.Count + 1],
                    indices = new int[matches.Count],
                    translations = entries[key],
                    // Only these slots are catalog titles. A player name in a different template is literal.
                    catalog = key is "{0} · 还需在线 {1} 分钟" or "{0} · 已领取" or "{0} · 可领取" or
                        "当前角色不能穿这套服装，试穿角色为{0}" or
                        "已装备 {0}" or "已卸下 {0}" or "已领取 {0}" or "已获得 {0}（{1}）。" or
                        "已续期 {0}，到期 {1}。" or "{0} 已变为永久。" or "正在加载{0}" or "兑换成功！获得 {0}" or "{0}   {1} 圈" or "{0}   最好 {1}" or "{0}   还没有成绩" or
                        "赛道  {0}  {1}圈" or "{0}　{1}圈 ›" or "正在读取赛道  {0}" or "正在下载赛道  {0}" or
                        "正在下载赛道  {0}（{1} MB）" or "正在搭建赛道  {0}" or "正在读取赛车  {0}" or
                        "正在下载赛车  {0}" or "正在下载 {0}…" or "要删除这条回放吗？\n{0}　{1}" ? this : null
                };
                int start = 0;
                for (int i = 0; i < matches.Count; i++)
                {
                    var match = matches[i];
                    template.parts[i] = key.Substring(start, match.Index - start);
                    template.indices[i] = int.Parse(match.Groups[1].Value);
                    start = match.Index + match.Length;
                }
                template.parts[^1] = key.Substring(start);
                if (template.indices.Any(index => index >= template.indices.Length) || !template.indices.Contains(0)) continue;
                int letters = template.parts.Sum(part => part.Length);
                if (letters == 0) continue;
                template.specificity = letters * 100 - template.indices.Length;
                sorted.Add(template);
            }
            foreach (var template in sorted.OrderByDescending(t => t.specificity))
            {
                if (template.parts[0] == "" && template.parts[^1] == "") { byMiddle.Add(template); continue; }
                var lookup = template.parts[0] == "" ? byLast : byFirst;
                char letter = lookup == byLast ? template.parts[^1][^1] : template.parts[0][0];
                if (!lookup.TryGetValue(letter, out var group)) lookup[letter] = group = new();
                group.Add(template);
            }
        }

        public string Get(string source, int language)
        {
            if (string.IsNullOrEmpty(source)) return source;
            if (entries.TryGetValue(source, out var pair)) return pair[language];
            if (recent.TryGetValue((source, language), out var known)) return known;
            // The race HUD writes times, positions and other numbers every frame.
            foreach (char c in source)
            {
                if (c < 0x3400 || c > 0x9fff) continue;
                string translation = Message(source, language);
                if (recent.Count >= 1024) recent.Clear();
                return recent[(source, language)] = translation;
            }
            return source;
        }

        string Message(string text, int language)
        {
            // A specific suffix can be a better match than a generic prefix (and vice versa).
            string best = null;
            int score = int.MinValue;
            void Match(List<Template> candidates)
            {
                foreach (var template in candidates)
                {
                    if (template.specificity <= score) break;
                    if (candidates == byMiddle && !text.Contains(template.parts[1])) continue;
                    string value = template.Match(text, language);
                    if (value == null) continue;
                    score = template.specificity;
                    best = value;
                    break;
                }
            }
            if (byFirst.TryGetValue(text[0], out var starts)) Match(starts);
            if (byLast.TryGetValue(text[^1], out var ends)) Match(ends);
            Match(byMiddle);
            if (best != null) return best;
            // Dialogs, option summaries and coloured labels often combine several independent captions.
            string trimmed = text.Trim();
            if (trimmed.Length != text.Length) return trimmed.Length == 0 ? text : text.Replace(trimmed, Get(trimmed, language));
            if (text.StartsWith("<color=", StringComparison.Ordinal) && text.EndsWith("</color>", StringComparison.Ordinal)
                && text.IndexOf('>') is > 0 and var end && end + 1 < text.Length - 8)
                return text[..(end + 1)] + Get(text[(end + 1)..^8], language) + "</color>";
            foreach (var separator in separators)
                if (text.Contains(separator))
                    return string.Join(separator, text.Split(new[] { separator }, StringSplitOptions.None)
                        .Select(part => part.Length == 0 ? part : Get(part, language)));
            return text;
        }

        static readonly string[] separators = { "\n", "  ", " · ", " / ", "|" };
    }
}
