using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace KartClient
{
    /// <summary>The service's snapshots into the contract's classes, by hand: IL2CPP strips what only reflection would use.</summary>
    static class LobbyRead
    {
        static T[] All<T>(JToken list, Func<JToken, T> one) => list is JArray array ? array.Select(one).ToArray() : Array.Empty<T>();
        static string[] Texts(JToken list) => All(list, item => (string)item);
        static Dictionary<string, T> Map<T>(JToken of, Func<JToken, T> one) =>
            of is JObject map ? map.Properties().ToDictionary(entry => entry.Name, entry => one(entry.Value)) : new Dictionary<string, T>();

        public static ChatLine Chat(JToken from) => new()
            { sequence = (long)from["sequence"], playerId = (string)from["playerId"], name = (string)from["name"], text = (string)from["text"], phone = PhoneMark.Of(from) };

        static RoomMember Member(JToken from) => new()
        {
            playerId = (string)from["playerId"], name = (string)from["name"], initial = (string)from["initial"], slot = (int)from["slot"],
            ready = (bool?)from["ready"] ?? false, changing = (bool?)from["changing"] ?? false, gm = from["gm"] is JValue { Value: true }, ai = (bool?)from["ai"] ?? false,
            team = (int?)from["team"], equipment = Equipment.Read(from["equipment"]), phone = PhoneMark.Of(from),
        };

        public static RoomSnapshot Room(JToken from) => new()
        {
            roomId = (string)from["roomId"], name = (string)from["name"], mode = (string)from["mode"], speedVersion = (string)from["speedVersion"],
            channelName = (string)from["channelName"], gameplay = (string)from["gameplay"] ?? "ordinary", resourceVersion = (string)from["resourceVersion"],
            hostId = (string)from["hostId"], phase = (string)from["phase"], trackId = (string)from["trackId"], raceError = (string)from["raceError"],
            revision = (long)from["revision"], capacity = (int)from["capacity"], speed = (int)from["speed"], members = All(from["members"], Member),
            randomTrackCode = (int?)from["randomTrackCode"], autoStartAt = (double?)from["autoStartAt"], closedSlots = All(from["closedSlots"], slot => (int)slot),
            locked = (bool?)from["locked"] ?? false, randomTeam = (bool?)from["randomTeam"] ?? false, chat = All(from["chat"], Chat),
            kickVote = from["kickVote"] is not JObject vote ? null : new KickVote
            {
                voteId = (string)vote["voteId"], targetId = (string)vote["targetId"], deadline = (double)vote["deadline"],
                eligibleIds = Texts(vote["eligibleIds"]), yesIds = Texts(vote["yesIds"]), noIds = Texts(vote["noIds"]),
            },
            race = from["race"] is JObject race ? Race(race) : null,
        };

        static RaceSnapshot Race(JObject from) => new()
        {
            raceId = (string)from["raceId"], channelName = (string)from["channelName"], gameplay = (string)from["gameplay"] ?? "ordinary", trackId = (string)from["trackId"],
            loadingDeadline = (double?)from["loadingDeadline"] ?? 0, roster = All(from["roster"], Member), loadedIds = Texts(from["loadedIds"]), returnedIds = Texts(from["returnedIds"]),
            startAt = (double?)from["startAt"], finishDeadline = (double?)from["finishDeadline"], raceOverAt = (double?)from["raceOverAt"],
            finishes = All(from["finishes"], one => new RaceFinish { playerId = (string)one["playerId"], elapsedMs = (long)one["elapsedMs"] }),
            results = All(from["results"], one => new RaceResult
            {
                playerId = (string)one["playerId"], rank = (int)one["rank"], elapsedMs = (long?)one["elapsedMs"], points = (long?)one["points"] ?? 0, titles = Texts(one["titles"]),
            }),
            chat = All(from["chat"], Chat), winningTeam = (int?)from["winningTeam"],
            teamScores = from["teamScores"] is JObject scores ? scores.Properties().ToDictionary(team => int.Parse(team.Name), team => (long)team.Value) : null,
            item = from["item"] is JObject item ? new ItemRules { ruleset = (string)item["ruleset"], table = (string)item["table"] } : null,
            startSlots = Map(from["startSlots"], slot => (int)slot),
            rewards = Map(from["rewards"], one => new RaceReward
            {
                exp = (long?)one["exp"] ?? 0, lucci = (long?)one["lucci"] ?? 0, coupon = (long?)one["coupon"] ?? 0, koin = (long?)one["koin"] ?? 0,
            }),
            randomTeam = (bool?)from["randomTeam"] ?? false, rules = RaceRules.Read(from),
        };

        public static RoomLine Line(JToken from)
        {
            bool gaming = (bool?)from["gaming"] ?? false;
            return new RoomLine
            {
                roomId = (string)from["roomId"], name = (string)from["name"], mode = (string)from["mode"], channelName = (string)from["channelName"],
                gameplay = (string)from["gameplay"] ?? "ordinary", trackId = (string)from["trackId"], phase = gaming ? "racing" : "open", locked = (bool?)from["locked"] ?? false,
                gaming = gaming, count = (int)from["count"], capacity = (int)from["capacity"], speed = (int)from["speed"], randomTrackCode = (int?)from["randomTrackCode"],
            };
        }
    }
}
