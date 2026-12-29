using System.Linq;
using System.Threading.Tasks;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    public sealed partial class Server
    {
        const int LongestTranslation = 2400;
        double silentUntil;

        /// <summary>A line of a room's talk in the player's language, null where the server does not translate (server-go/CHAT_TRANSLATION.md).</summary>
        internal async Task<string> Translate(RoomTranslations.Line line)
        {
            if (token == "" || Time.realtimeSinceStartupAsDouble < silentUntil) return null;
            string language = GameLanguage.Code;
            var context = new JArray(line.context.Select(one => new JObject { ["speaker"] = one.speaker, ["text"] = one.text }));
            var answer = JObject.Parse(await Ask("/api/chat/translate", new JObject { ["text"] = line.text, ["target"] = language, ["context"] = context }.ToString(Formatting.None)));
            bool? enabled = answer["enabled"] is { Type: JTokenType.Boolean } told ? (bool)told : null;
            if (enabled == false) silentUntil = Time.realtimeSinceStartupAsDouble + RoomTranslations.PauseMs / 1000;
            return enabled == true && answer["target"] is { Type: JTokenType.String } target && (string)target == language
                && answer["text"] is { Type: JTokenType.String } text && ((string)text).Length <= LongestTranslation ? (string)text : null;
        }
    }
}
