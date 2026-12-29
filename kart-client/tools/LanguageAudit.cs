// Compiled by audit_languages.mjs with the player's actual LanguageTable.
// Reads syntax only. No Unity assembly, game resources or online services.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Text.RegularExpressions;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;
using KartClient;

static class LanguageAudit
{
    static readonly Regex Han = new(@"[\u3400-\u9fff]");
    static readonly Regex Argument = new(@"\{(\d+)\}");
    const string Gap = "\u001f";
    record Entry(string file, int line, string key, string kind, string status, string detail);

    static bool IsPlus(SyntaxNode node) => node.IsKind(SyntaxKind.AddExpression);
    static bool IsString(SyntaxNode node) => node.IsKind(SyntaxKind.StringLiteralExpression) ||
        node.IsKind(SyntaxKind.InterpolatedStringExpression);

    // Keep the visible text in a nested conditional, interpolated expression,
    // switch or concatenation. The contents of unknown expressions are slots.
    static string[] Parts(ExpressionSyntax node)
    {
        static string[] Combine(string[] a, string[] b) =>
            (from left in a from right in b select left + right).Distinct().ToArray();
        switch (node)
        {
            case LiteralExpressionSyntax literal when IsString(node):
                return new[] { literal.Token.ValueText };
            case ElementAccessExpressionSyntax index when index.Expression is LiteralExpressionSyntax letters && IsString(letters):
                // Weekday names in RoomModes are read from a string by index.
                return letters.Token.ValueText.Select(c => c.ToString()).Distinct().ToArray();
            case ParenthesizedExpressionSyntax group:
                return Parts(group.Expression);
            case ConditionalExpressionSyntax choice:
                return Parts(choice.WhenTrue).Union(Parts(choice.WhenFalse)).ToArray();
            case SwitchExpressionSyntax cases:
                return cases.Arms.SelectMany(arm => Parts(arm.Expression)).Distinct().ToArray();
            case BinaryExpressionSyntax expr when IsPlus(node):
                return Combine(Parts(expr.Left), Parts(expr.Right));
            case InterpolatedStringExpressionSyntax format:
                string[] pieces = { "" };
                foreach (var part in format.Contents)
                    pieces = Combine(pieces, part is InterpolationSyntax value ? Parts(value.Expression) :
                        new[] { ((InterpolatedStringTextSyntax)part).TextToken.ValueText });
                return pieces;
            default: return new[] { Gap };
        }
    }

    static bool InMessage(SyntaxNode node)
    {
        while (node.Parent is ParenthesizedExpressionSyntax || node.Parent is ConditionalExpressionSyntax c && c.Condition != node ||
               node.Parent is SwitchExpressionArmSyntax or SwitchExpressionSyntax)
            node = node.Parent;
        return node.Parent != null && (IsPlus(node.Parent) || node.Parent is InterpolationSyntax);
    }

    // Input aliases, protocol tokens and hierarchy keys must stay untouched.
    // Scope each exception to a specific source file and known expression.
    static string Invariant(string file, string key, ExpressionSyntax expr) => (Path.GetFileName(file), key) switch
    {
        ("GameLanguage.cs", "中文") => "language self-name",
        ("LessonRace.cs", "与(.+?)(?:的)?对决") => "regex for parsing the race name",
        ("RoomModes.cs", "日一二三四五六") when expr.Parent is ElementAccessExpressionSyntax => "weekday index, expanded separately",
        ("RoomModes.cs", "(汗)") => "chat input alias",
        ("RoomModes.cs", _) when expr.Parent is ArgumentSyntax arg && arg.Parent is ArgumentListSyntax args &&
            args.Arguments.IndexOf(arg) == 3 && args.Parent is InvocationExpressionSyntax call && call.Expression.ToString() == "Of" => "chat input aliases",
        ("MobileGarageLevel.cs", "，性能槽" or "，\n性能槽") => "line wrap marker",
        ("WebFocus.cs", "Head/快速进入设置") or
        ("DesktopContest.cs", "{0} 详细信息" or "举报 {0}" or "{0} 分数详细信息") or
        ("DesktopEntry.cs", "{0}染色剂" or "{0}喷漆") or
        ("DesktopExpedition.cs", "队员{0}" or "队员角色{0}" or "队员车辆{0}" or "移除队员{0}" or "任务{0}" or "更换任务{0}" or "角色{0}" or "车辆{0}" or "好友{0}") or
        ("DesktopGarage.cs", "已装 {0}" or "槽 {0}" or "已{0}") or
        ("DesktopGarageLevel.cs" or "MobileGarageLevel.cs", "更换{0}" or "增加{0}" or "减少{0}") or
        ("DesktopMyRoomBooks.cs", "点击完成 {0}" or "图鉴{0}") or
        ("DesktopSettings.cs", "新按键 {0}") or
        ("DesktopTier.cs", "车手信息 {0}" or "赛车信息 {0}") or
        ("MobileGarage.cs", "已装{0}") => "UI control ID",
        _ => null
    };

    static string Key(string s)
    {
        // Adjacent unknown values have no delimiter in a rendered label.
        int index = 0;
        return Regex.Replace(s, Gap + "+", _ => "{" + index++ + "}");
    }

    static IEnumerable<Entry> Read(string file, string path, LanguageTable table, Dictionary<string, string[]> rows)
    {
        string text = File.ReadAllText(path);
        var platforms = new[] { "UNITY_STANDALONE_WIN", "UNITY_STANDALONE_OSX", "UNITY_IOS", "UNITY_ANDROID" };
        foreach (var platform in platforms)
        {
            var symbols = platform.Contains("STANDALONE") ? new[] { platform, "UNITY_STANDALONE" } : new[] { platform };
            var tree = CSharpSyntaxTree.ParseText(text, new CSharpParseOptions(preprocessorSymbols: symbols));
            var syntaxError = tree.GetDiagnostics().FirstOrDefault(d => d.Severity == DiagnosticSeverity.Error);
            if (syntaxError != null) throw new Exception(file + ": " + syntaxError);
            foreach (var expr in tree.GetRoot().DescendantNodes().OfType<ExpressionSyntax>())
            {
                if ((!IsString(expr) && !IsPlus(expr)) || InMessage(expr)) continue;
                if (!Han.IsMatch(expr.ToString()) && !expr.ToString().Contains(@"\u")) continue;
                int line = expr.GetLocation().GetLineSpan().StartLinePosition.Line + 1;
                foreach (string raw in Parts(expr).Distinct())
                {
                    string key = Key(raw);
                    if (!Han.IsMatch(key)) continue;
                    string kind = IsPlus(expr) ? "concat" : expr is InterpolatedStringExpressionSyntax ? "interpolation" : "literal";
                    string detail = Invariant(file, key, expr);
                    string status = detail != null ? "invariant" : Check(table, rows, key, out detail);
                    yield return new Entry(file, line, key, kind, status, detail);
                }
            }
            if (!text.Contains("#if")) break;
        }
    }

    // Simulate rendering each number, filename or username with an opaque,
    // unique value. Neither translation may lose it or translate it.
    static string Check(LanguageTable table, Dictionary<string, string[]> rows, string key, out string detail)
    {
        detail = "";
        string Example(string input) => Argument.Replace(input, match => "VALUE" + match.Groups[1].Value + "X");
        string sample = Example(key);
        rows.TryGetValue(key, out var expected);
        for (int n = 0; n < 2; n++)
        {
            string output = table.Get(sample, n);
            if (Han.IsMatch(output)) { detail = output; return "missing"; }
            if (Argument.Matches(key).Any(m => !output.Contains(Example(m.Value)))) { detail = output; return "lost"; }
            if (expected != null && output != Example(expected[n]))
            {
                detail = output + " != " + Example(expected[n]); return "collision";
            }
        }
        return expected == null ? "composed" : "exact";
    }

    // Names that also appear in the dictionary must survive intact. In a
    // catalog-only position the same matcher should localize the argument.
    static IEnumerable<Entry> Examples(LanguageTable table, Dictionary<string, string[]> rows)
    {
        var examples = new (string key, string first, string second, bool catalog)[] {
            ("{0}的车 · 已上锁", "设置", "", false),
            ("{0}离开小屋", "我的账号", "", false),
            ("好友[color:255 0 221 254]{0}[/color]的对话", "开始比赛", "", false),
            ("确认举报车手“{0}”的竞争排位赛成绩？", "语言", "", false),
            ("车手 {0} · 赛车 {1}", "车库", "Kart V1", false),
            ("[{0}] 的礼物 [{1}] 已经送出", "金币", "Kart V1", false),
            ("已装备 {0}", "练习用卡丁车 V1", "", true),
            ("正在读取赛道  {0}", "城镇 高速公路", "", true),
            ("正在下载赛道  {0}（{1} MB）", "城镇 高速公路", "23.4", true)
        };
        foreach (var (key, first, second, catalog) in examples)
        {
            string source = key.Replace("{0}", first).Replace("{1}", second);
            for (int n = 0; n < 2; n++)
            {
                string output = table.Get(source, n);
                string expected = rows[key][n].Replace("{0}", catalog ? rows[first][n] : first).Replace("{1}", second);
                if (output != expected)
                    yield return new Entry("LanguageTable.cs", 0, source, "example", "collision", output + " != " + expected);
            }
        }
    }

    public static int Main(string[] args)
    {
        var rows = JsonSerializer.Deserialize<Dictionary<string, string[]>>(File.ReadAllText(args[1]));
        var table = new LanguageTable(rows);
        var files = new List<string>();
        var results = new List<Entry>();
        foreach (var directory in new[] { "Scripts", "Base" })
        foreach (string path in Directory.EnumerateFiles(Path.Combine(args[0], directory), "*.cs", SearchOption.AllDirectories).OrderBy(s => s))
        {
            string file = Path.GetRelativePath(args[0], path).Replace('\\', '/');
            files.Add(file);
            results.AddRange(Read(file, path, table, rows).Distinct());
        }
        var format = new JsonSerializerOptions {
            Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping, WriteIndented = true
        };
        File.WriteAllText(args[2], JsonSerializer.Serialize(results, format));
        // Check dynamic messages from game data as well as C# itself.
        var patterns = rows.Keys.Where(k => Argument.IsMatch(k)).Select(key =>
        {
            string status = Check(table, rows, key, out var detail);
            return new Entry("languages.json", 0, key, "template", status, detail);
        }).ToList();
        Console.WriteLine($"Also checked all {patterns.Count} templates against the runtime matcher");
        var unresolved = results.Concat(patterns).Concat(Examples(table, rows)).Where(e => e.status is "missing" or "lost" or "collision").ToList();
        File.WriteAllText(Path.ChangeExtension(args[2], "unresolved.json"), JsonSerializer.Serialize(unresolved, format));
        var lines = new List<string> { "file\toccurrences\tunique\texact\tcomposed\tinvariant\tmissing\tlost\tcollision" };
        var byFile = results.ToLookup(e => e.file);
        foreach (var file in files)
        {
            var items = byFile[file];
            var counts = new[] { "exact", "composed", "invariant", "missing", "lost", "collision" }.Select(status => items.Count(e => e.status == status));
            lines.Add($"{file}\t{items.Count()}\t{items.Select(e => e.key).Distinct().Count()}\t" + string.Join("\t", counts));
        }
        File.WriteAllLines(Path.ChangeExtension(args[2], "tsv"), lines);
        Console.WriteLine($"Scanned {files.Count} C# files in Scripts and Base");
        foreach (var group in results.GroupBy(e => e.status)) Console.WriteLine($"{group.Key}: {group.Count()} occurrences, {group.Select(e => e.key).Distinct().Count()} messages");
        foreach (var entry in unresolved.Take(10))
            Console.Error.WriteLine($"{entry.file}:{entry.line} {entry.status} {entry.key} -> {entry.detail}");
        return unresolved.Count == 0 ? 0 : 1;
    }
}
