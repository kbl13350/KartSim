using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.Networking;

namespace KartClient
{
#pragma warning disable 0649  // filled in by JsonUtility
    [Serializable] public class Notice { public string title, message, kind; }
    [Serializable] public class Notices { public Notice[] notices; }
    /// <summary>A picture or board of the lobby as the server's keeper set it.</summary>
    [Serializable] public class Promo { public string url, link, title; }
    [Serializable] public class Promos { public float interval; public Promo[] carousel, boards; }
#pragma warning restore 0649

    /// <summary>What the lobby tells of the season: what can be taken, and which event stands in the last place.</summary>
    public sealed class SeasonStatus
    {
        public readonly HashSet<string> claimable = new();
        public string onlineHint, returning;

        public static bool Open(JToken range, long now) => range is JObject && ((long?)range["from"] ?? 0) <= now && ((long?)range["until"] is not > 0 || now < (long)range["until"]);

        /// <summary>From the answer to /api/season, as the web client reads it.</summary>
        public static SeasonStatus Of(JObject season, long now)
        {
            var status = new SeasonStatus();
            JToken account = season["account"], catalog = season["catalog"], state = account["state"];
            long Number(JToken value) => value is null || value.Type == JTokenType.Null ? 0 : (long)value;
            if (Open(catalog["attend"], now) && Number(state["lastVisit"]) < Number(account["day"])) status.claimable.Add("attendance");
            if (catalog["online"]?.FirstOrDefault(one => Open(one, now)) is { } online)
            {
                string id = (string)online["id"];
                long left = Math.Max(0, Number(online["minutes"]) - Number(state["online"]?[id]) / 60000);
                bool taken = Number(state["onlineClaims"]?[id]) != 0;
                if (!taken && left == 0) status.claimable.Add("online");
                status.onlineHint = $"{online["title"]} · {(taken ? "已领取" : left > 0 ? $"还需在线 {left} 分钟" : "可领取")}";
            }
            bool On(JToken value) => value?.Type == JTokenType.Boolean && (bool)value;
            if (Open(catalog["pass"], now) && catalog["pass"]["tracks"].Any(track =>
            {
                string kind = (string)track["kind"];
                if (kind == "premium" && !On(state["premium"]) || kind == "special" && !On(state["special"])) return false;
                long points = Number(state[kind == "special" ? "specialPoints" : "passPoints"]);
                return track["stages"].Any(stage => Number(stage["points"]) <= points && !On(state["claimed"]?[$"pass.{kind}.{stage["level"]}"]));
            })) status.claimable.Add("pass");
            bool back = Number(state["returnAt"]) > 0;
            if (back && state["wishes"]?["cards"] is JArray { Count: > 0 } cards)
            {
                status.returning = cards.Any(card => On(card["complete"]) && Number(card["stock"]) == 0) ? "wishReady" : "wish";
                if (status.returning == "wishReady") status.claimable.Add("wishReady");
            }
            else if (catalog["promises"]?.Any(one => Open(one, now) && ((string)state["promiseTarget"] == (string)one["target"] ||
                ((string)one["target"] == "return" ? back : Open(one, Number(account["createdAt"]))))) == true) status.returning = "promise";
            return status;
        }
    }

    /// <summary>What the lobby's home page asks of the server.</summary>
    public sealed partial class Server
    {
        [Serializable] class Pulse { public int ready; }

        public async Awaitable Rename(string nickname)
        {
            await Ask("/multiplayer/auth/nickname", new JObject { ["nickname"] = nickname }.ToString(Formatting.None));
            await Refresh();
        }

        public async Awaitable<JObject> Season()
        {
            string text = await Ask("/api/season");
            try { return JObject.Parse(text) is { } season && season["account"]?["state"] is JObject && season["catalog"] is JObject ? season : throw new ServerException("INVALID_RESPONSE", true); }
            catch (JsonException) { throw new ServerException("INVALID_RESPONSE", true); }
        }

        /// <summary>Tells the server that the player is here; the answer is how many rewards for that are waiting.</summary>
        public async Awaitable<int> Beat() => Read<Pulse>(await Ask("/api/season/pulse", "{}")).ready;
        public async Awaitable<Notice[]> Notices() => Read<Notices>(await Ask("/api/notices")).notices ?? Array.Empty<Notice>();
        public async Awaitable<Promos> Promos() => Read<Promos>(await Ask("/api/lobby/promos"));

        /// <summary>A picture the server's keeper put into the lobby.</summary>
        public async Awaitable<Texture2D> PromoPicture(string path)
        {
            if (!System.Text.RegularExpressions.Regex.IsMatch(path ?? "", "^/api/lobby/promo-images/[0-9a-f]{32}$")) return null;
            using var request = UnityWebRequestTexture.GetTexture(Address + path, true);
            (request.timeout, request.redirectLimit) = (15, 0);
            await request.SendWebRequest();
            return request.result == UnityWebRequest.Result.Success ? DownloadHandlerTexture.GetContent(request) : null;
        }
    }
}
