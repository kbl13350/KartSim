using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>A game of the rotation: when it is open, what it is for, its daily tasks (rotation.json).</summary>
    sealed class RotationGame
    {
        public string gameplay, key, name, desc, guide;
        public bool team, item;
        public JArray tasks;
    }

    /// <summary>
    /// The rooms' other games beside 竞速赛 and 道具赛: which seats, tracks and channels they have, how their rooms are made and what their
    /// races ask of the physics (lobby-room-form.ts, lobby-settings.ts, lobby-track.ts, season-rp.ts, rotation-rules.ts of the web client).
    /// </summary>
    static class RoomGames
    {
        static JObject data;
        static RotationGame[] rotation;

        /// <summary>Reads room-games.json (tools/room_games.py).</summary>
        public static async Awaitable Load()
        {
            if (data != null) return;
            var read = JObject.Parse(Encoding.UTF8.GetString(await GamePack.Read("room-games.json")));
            rotation = read["modes"].Select(one => new RotationGame
            {
                gameplay = (string)one["gameplay"], key = (string)one["key"], name = (string)one["name"], desc = (string)one["desc"], guide = (string)one["guide"],
                team = (bool)one["team"], item = (bool)one["item"], tasks = (JArray)one["tasks"],
            }).ToArray();
            data = read;
        }

        public static JObject Data => data;
        public static RotationGame Rotation(string gameplay) => gameplay is "flagIndi" or "flagTeam" or "speedDuo" or "itemDuo" or "miniGround" or "miniBoost" ? rotation?.FirstOrDefault(one => one.gameplay == gameplay) : null;

        // ---- kinds

        /// <summary>Raced with items.</summary>
        public static bool Items(string gameplay) => gameplay is "item" or "rpItem" or "tierItem" or "flagIndi" or "flagTeam" or "itemDuo" or "miniGround" or "miniBoost";
        public static bool Flag(string gameplay) => gameplay is "flagIndi" or "flagTeam";
        public static bool Duo(string gameplay) => gameplay is "speedDuo" or "itemDuo";
        /// <summary>Kart and pet are drawn by lot for each race.</summary>
        public static bool Drawn(string gameplay) => gameplay is "rp" or "rpSpeed" or "rpItem";
        public static bool Season(string gameplay) => gameplay is "rpSpeed" or "rpItem";
        public static bool Tier(string gameplay) => gameplay is "tierSpeed" or "tierItem";
        /// <summary>Nobody arrives anywhere in these.</summary>
        public static bool Arena(string gameplay) => Flag(gameplay) || gameplay == "deathmatch";
        /// <summary>The team of a seat: two and two in the duo games, else one half and the other.</summary>
        public static int SeatTeam(string gameplay, int slot) => Duo(gameplay) ? 1 + slot / 2 : 1 + slot / 4;

        // ---- the room

        public static int[] Seats(string gameplay, bool team) => gameplay switch
        {
            "deathmatch" => new[] { 8 },
            "brave" or "speedDuo" or "itemDuo" => new[] { 4, 6, 8 },
            "roadblock" => new[] { 5, 6, 7, 8 },
            "brawl" => new[] { 10, 20, 30, 40, 50 },
            _ => team ? new[] { 2, 4, 6, 8 } : new[] { 2, 3, 4, 5, 6, 7, 8 },
        };
        /// <summary>A game of the 轮换模式, which has its days and tasks; 组队夺旗赛 is always open and has none.</summary>
        public static RotationGame Mode(string gameplay) => Rotation(gameplay) is { tasks: { Count: > 0 } } own ? own : null;
        public static bool Team(string gameplay, string channel) => Rotation(gameplay)?.team ?? Lobby.Channels[channel].mode == "team";
        /// <summary>Where 选择队伍 takes a player: the other team, in the duo games the next one that has a seat.</summary>
        public static int NextTeam(RoomSnapshot room, RoomMember me)
        {
            if (!Duo(room.gameplay)) return me.team == 1 ? 2 : 1;
            int teams = room.capacity / 2, now = me.team ?? 1;
            for (int by = 1; by < teams; by++)
            {
                int next = (now - 1 + by) % teams + 1;
                bool Free(int slot) => !room.closedSlots.Contains(slot) && room.members.All(member => member.slot != slot);
                if (Free(2 * next - 2) || Free(2 * next - 1)) return next;
            }
            return now;
        }
        public static int MostSeats(string gameplay) => gameplay == "brawl" ? 50 : 8;

        /// <summary>What a new room asks for beside its channel, name, seats and password.</summary>
        public static JObject Form(string gameplay)
        {
            var form = new JObject { ["gameplay"] = gameplay };
            if (gameplay is "ordinary" or "item") return form;
            form["resourceVersion"] = "p3553";
            if (gameplay == "brave") form["trackId"] = "village_R07";
            else if (Rotation(gameplay) != null || gameplay == "deathmatch") form["randomTrackCode"] = 0;
            if (Rotation(gameplay) is { } own) (form["mode"], form["speed"]) = (own.team ? "team" : "individual", 7);
            return form;
        }

        public static string Name(string gameplay, bool team, bool infinite) => Rotation(gameplay)?.name ?? gameplay switch
        {
            "tierSpeed" => "个人竞速等级赛", "tierItem" => "个人道具等级赛", "rpSpeed" => "个人 RP 竞速", "rpItem" => "个人 RP 道具", "roadblock" => "挡人模式",
            "brave" => "勇者组队竞速赛", "deathmatch" => "死斗模式", "brawl" => "50人乱斗", "giant" => "巨人模式",
            "rp" => team ? "组队RP" : "个人RP", "grip" or "shadow" => (team ? "组队" : "个人") + (gameplay == "grip" ? "抓地" : "幽灵") + (infinite ? "无限加速" : "赛"),
            _ => (team ? "组队" : "个人") + (gameplay == "item" ? "道具赛" : "竞速赛"),
        };

        /// <summary>The tracks of a game that is not raced everywhere, null: all.</summary>
        public static string[] Tracks(string gameplay) => data?["tracks"]?[gameplay]?.Values<string>().ToArray();
        /// <summary>The host has no choice.</summary>
        public static bool TrackFixed(string gameplay) => gameplay is "roadblock" or "brave";
        /// <summary>The cards by lot: only 全部随机 in games with tracks of their own.</summary>
        public static bool Lot(string gameplay, int code) => Tracks(gameplay) == null ? code != (Items(gameplay) ? 40 : 20) : code == 0 && !TrackFixed(gameplay);

        /// <summary>A race may start with this many, in the words of the room's state line; null: as always.</summary>
        public static string Waiting(string gameplay) => gameplay switch { "deathmatch" => "等待8人，红蓝各4人", "brave" => "至少4人，人数均等", _ => null };

        /// <summary>Why it cannot start with so few, null: as always.</summary>
        public static string Few(string gameplay) => gameplay switch { "brave" => "勇者模式至少需要四名玩家，且红蓝两队人数相等。", "deathmatch" => Lobby.Tell("DEATHMATCH_TEAMS_UNBALANCED"), _ => null };

        /// <summary>What stands on the room's track card of 挡人模式 instead of a name.</summary>
        public static string Limit(RoomSnapshot room) => room.gameplay == "roadblock" ? $"限制时间：{(room.race?.rules?.limitMs is > 0 and { } own ? own : 180000) / 60000} 分钟" : null;

        // ---- the race

        public static RaceMode Mode(RoomSnapshot room, string playerId) => (room.race?.gameplay ?? room.gameplay) switch
        {
            "grip" => RaceMode.Grip, "shadow" => RaceMode.Shadow, "giant" => RaceMode.Giant, "brawl" => RaceMode.Brawl, "brave" => RaceMode.Brave, "deathmatch" => RaceMode.Deathmatch,
            "roadblock" => room.race.rules?.runnerId == playerId ? RaceMode.Runner : RaceMode.Blocker, "flagIndi" or "flagTeam" => RaceMode.Flag, _ => RaceMode.Ordinary,
        };

        /// <summary>The words in a room's name that ask for a speed level, in the order the web client looks for them; `old`: levels of the old versions.</summary>
        static readonly (string[] words, int speed, bool old)[] asked =
        {
            (new[] { "慢速", "s0" }, 3, false), (new[] { "普通", "s1" }, 0, false), (new[] { "快速", "s2" }, 1, false), (new[] { "高速", "s3" }, 2, false), (new[] { "真无限" }, 6, false), (new[] { "pro" }, 5, true),
            (new[] { "标准" }, 7, false), (new[] { "新手" }, 0, true), (new[] { "初级" }, 1, true), (new[] { "l3" }, 2, true), (new[] { "l2" }, 3, true), (new[] { "l1" }, 4, true),
        };

        /// <summary>The version and speed level that the karts of a room drive with: what its name asks for, else the room's own (RI of the web client's generated/library.js).</summary>
        public static SoloMode Driving(RoomSnapshot room)
        {
            string name = room.name.ToLowerInvariant();
            var (words, speed, old) = Array.Find(asked, one => one.words.Any(name.Contains));
            bool korean = name.Contains("韩服");
            return words == null || korean && !old ? new(room.speed, false)
                : new(speed, false, korean ? SoloMode.Old : old ? "国服复古" : SoloMode.Now, room.speed == SoloMode.Endless);
        }

        /// <summary>By which number a racer's frames go: the seat, but where the race deals out places of its own (race-motion-slots.ts).</summary>
        public static int MotionSlot(RaceSnapshot race, RoomMember member) =>
            (race.gameplay is "brave" or "deathmatch") && race.startSlots != null && race.startSlots.TryGetValue(member.playerId, out int slot) ? slot : member.slot;

        const int PracticeKart = 1137;

        /// <summary>A room whose name says 比赛: its racers all see each other in the kart and the clothes of their own, without names (RI and zQ of generated/library.js).</summary>
        public static bool Contest(RoomSnapshot room) => room.name.Contains("比赛");

        /// <summary>What a racer drives in and wears: the own things or those given in their place, but for the runner of 挡人模式 and where they are drawn by lot.</summary>
        public static RoomEquipment Worn(RaceSnapshot race, RoomMember member, RoomEquipment instead = null)
        {
            var worn = (race?.rules?.draws == null ? instead : null) ?? member.equipment ?? new RoomEquipment();
            if (race?.rules is not { } rules) return worn;
            var changed = new RoomEquipment { itemIds = new Dictionary<int, int>(worn.itemIds) };
            if (rules.runnerId != null)
            {
                if (rules.runnerId != member.playerId) return worn;
                changed.itemIds[3] = PracticeKart;
                foreach (int slot in new[] { 68, 69, 76, 77 }) changed.itemIds[slot] = 0;
                return changed;
            }
            if (rules.draws == null || !rules.draws.TryGetValue(member.playerId, out var draw)) return worn;
            (changed.itemIds[3], changed.itemIds[52]) = (draw.kart, draw.pet);
            if (draw.items != null) foreach (int slot in new[] { 8, 9, 11, 21 }) changed.itemIds[slot] = draw.items.GetValueOrDefault(slot);
            return changed;
        }

        /// <summary>What the start card says of a game (track-info-card), and the colour of its strip.</summary>
        public static string Card(string gameplay, bool items, bool team) => ArenaArt.Data.cards.ContainsKey(gameplay) ? gameplay : (items ? "item" : "speed") + (team ? "Team" : "");
        // A missing or unknown team must never index outside the local palette.
        public static JObject DuoColor(int team) => data?["duoColors"] is JArray colors && team > 0 && team <= colors.Count
            ? colors[team - 1] as JObject : null;
        public static int CardTeam(string gameplay, int team) => Duo(gameplay) ? (int?)DuoColor(team)?["teamColorId"] ?? 0 : team;

        /// <summary>The kart is not the player's own one, so its parts and its level count for nothing.</summary>
        public static bool Lent(RaceSnapshot race, string playerId) => race?.rules is { } rules && (rules.draws != null || rules.runnerId == playerId);

        /// <summary>The dye of a driver where the game says it; null: as in all rooms.</summary>
        public static int? Dye(RoomSnapshot room, RoomMember member)
        {
            string gameplay = room.race?.gameplay ?? room.gameplay;
            if (gameplay == "roadblock") return (room.race?.rules?.runnerId ?? room.hostId) == member.playerId ? 1 : 6;
            if (Duo(gameplay) && member.team is { } team) return (int?)DuoColor(team)?["dyeId"];
            return null;
        }
    }

    /// <summary>What a race of these games carries beside the usual: the service's roadblock, rp, brave, brawl, deathmatch and flag.</summary>
    public sealed class RaceRules
    {
        public sealed class Draw { public int kart, pet, level; public bool lucky; public Dictionary<int, int> items; }

        public sealed class Life
        {
            public int sequence, spawnSlot, kills, deaths;
            public bool alive;
            public double protectedUntil;
            public double? respawnAt;
        }

        public sealed class Arena
        {
            public double fallY, limitMs;
            public double[] starts;
            public int target, events, red, blue;
            public Dictionary<string, Life> players;
            /// <summary>0 a draw, null while it goes on.</summary>
            public int? winner;
            public string reason;
            public double? endedAt;
        }

        public sealed class Bearer { public long heldMs; public int captures, steals; }

        public sealed class FlagGame
        {
            public double[] starts;
            public Vector3 red, blue, center, position;
            public Dictionary<string, Bearer> players;
            public string holder, outcome;
            public double since, readyAt, dropAt;
            public int sequence, redScore, blueScore;
            public bool overtime;
        }

        public string runnerId;
        public double limitMs;
        /// <summary>Who won 挡人模式 and why it ended: the service's roadblockOutcome.</summary>
        public JObject roadblockEnd;
        public Dictionary<string, Draw> draws;
        /// <summary>Brave: the team that drives the course as it is.</summary>
        public int forwardTeam;
        public HashSet<string> aiIds;
        public Arena arena;
        public FlagGame flag;

        static Vector3 Point(JToken of) => new((float)of["x"], (float)of["y"], (float)of["z"]);
        static double[] Starts(JToken spawns) => spawns.SelectMany(one => new[] { one["position"], one["forward"] }).SelectMany(at => new[] { (double)at["x"], (double)at["y"], (double)at["z"] }).ToArray();

        /// <summary>Null when the race has none of it.</summary>
        internal static RaceRules Read(JObject race)
        {
            var rules = new RaceRules();
            bool any = false;
            if (race["roadblock"] is JObject roadblock) (rules.runnerId, rules.limitMs, any) = ((string)roadblock["runnerId"], (double)roadblock["limitMs"], true);
            rules.roadblockEnd = race["roadblockOutcome"] as JObject;
            if (race["rp"]?["draws"] is JObject draws)
            {
                any = true;
                rules.draws = draws.Properties().ToDictionary(one => one.Name, one => new Draw
                {
                    kart = (int)one.Value["kartId"], pet = (int?)one.Value["flyingPetId"] ?? 0, level = (int?)one.Value["level"] ?? 0,
                    lucky = (bool?)one.Value["lucky"] ?? ((int?)one.Value["flyingPetId"] ?? 0) != 0,
                    items = one.Value["items"] is JObject items ? items.Properties().ToDictionary(item => int.Parse(item.Name), item => (int)item.Value) : null,
                });
            }
            if (race["brave"] is JObject brave) (rules.forwardTeam, any) = ((int)brave["forwardTeam"], true);
            if (race["brawl"] is JObject brawl) (rules.aiIds, any) = (brawl["aiIds"]?.Values<string>().ToHashSet() ?? new HashSet<string>(), true);
            if (race["deathmatch"] is JObject arena)
            {
                any = true;
                rules.arena = new Arena
                {
                    fallY = (double)arena["fallY"], limitMs = (double)arena["timeLimitMs"], target = (int)arena["targetScore"], events = (int)arena["eventSequence"], starts = Starts(arena["spawns"]),
                    red = (int)arena["scores"]["1"], blue = (int)arena["scores"]["2"], winner = (int?)arena["outcome"]?["winningTeam"], reason = (string)arena["outcome"]?["reason"], endedAt = (double?)arena["outcome"]?["endedAt"],
                    players = ((JObject)arena["players"]).Properties().ToDictionary(one => one.Name, one => new Life
                    {
                        sequence = (int)one.Value["lifeSeq"], alive = (bool)one.Value["alive"], spawnSlot = (int)one.Value["spawnSlot"], kills = (int)one.Value["kills"],
                        deaths = (int)one.Value["deaths"], protectedUntil = (double)one.Value["protectedUntil"], respawnAt = (double?)one.Value["respawnAt"],
                    }),
                };
            }
            if (race["flag"] is JObject flag)
            {
                any = true;
                rules.flag = new FlagGame
                {
                    starts = Starts(flag["spawns"]), red = Point(flag["goals"][0]), blue = Point(flag["goals"][1]), center = Point(flag["center"]), position = Point(flag["position"]),
                    holder = (string)flag["holder"] is { Length: > 0 } holder ? holder : null, outcome = (string)flag["outcome"], since = (double)flag["since"], readyAt = (double)flag["readyAt"],
                    dropAt = (double)flag["dropAt"], sequence = (int)flag["sequence"], redScore = (int)flag["scores"][0], blueScore = (int)flag["scores"][1], overtime = (bool)flag["overtime"],
                    players = ((JObject)flag["players"]).Properties().ToDictionary(one => one.Name, one => new Bearer
                        { heldMs = (long)one.Value["heldMs"], captures = (int)one.Value["captures"], steals = (int)one.Value["steals"] }),
                };
            }
            return any ? rules : null;
        }
    }
}
