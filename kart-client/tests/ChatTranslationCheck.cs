using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using KartClient;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace KartClient
{
    public sealed class ChatLine { public long sequence; public string playerId, text; }
}

// The C# side of chat_translation_check.mjs.
static class ChatTranslationCheck
{
    static string Read(string text)
    {
        int at = text.IndexOf("(笑)", StringComparison.Ordinal);
        return at < 0 ? text : text.Remove(at, 3).Trim();
    }

    static object Play(JToken steps)
    {
        var told = new List<object>();
        var chat = new List<ChatLine>();
        var open = new List<(TaskCompletionSource<string> answer, string text, int number)>();
        double now = 0;
        int changes = 0, asked = 0;
        var translations = new RoomTranslations("room", line =>
        {
            told.Add(new object[] { "ask", line.text, line.context.Select(one => new object[] { one.speaker, one.text }).ToArray() });
            var answer = new TaskCompletionSource<string>();
            open.Add((answer, line.text, asked++));
            return answer.Task;
        }, () => now);
        void Sync() => translations.Sync(RoomTranslations.Lines(chat, "p0", Read), () => changes++);
        foreach (var step in steps)
        {
            if (step["say"] is { } say) { chat.Add(say.ToObject<ChatLine>()); if (chat.Count > 32) chat.RemoveAt(0); Sync(); }
            if (step["pass"] is { } pass) now += (double)pass;
            if (step["update"] != null) Sync();
            if (step["answer"] is { } which && open.Count > 0)
            {
                var (answer, text, number) = open[(int)which % open.Count];
                open.RemoveAt((int)which % open.Count);
                string with = (string)step["with"];
                if (with == "fails") answer.SetException(new IOException("no")); else answer.SetResult(with == "none" ? null : with == "same" ? text : $"译{number}");
            }
            told.Add(new object[] { changes, chat.Select(line => translations.Of(line.sequence, Read(line.text))).ToArray() });
        }
        return told;
    }

    static void Main(string[] args)
    {
        Console.OutputEncoding = new System.Text.UTF8Encoding(false);
        Console.WriteLine(JsonConvert.SerializeObject(JArray.Parse(File.ReadAllText(args[0])).Select(Play)));
    }
}
