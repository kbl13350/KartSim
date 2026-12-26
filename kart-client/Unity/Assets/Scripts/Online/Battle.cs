using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in from the service's JSON
    sealed class BattleRider { public string name; public int character, kart, color, dye; public int? uniform, balloon, headBand, goggle, handGearL; }
    sealed class BattleTeam
    {
        public int id, level;
        public long from, until;
        public string title, name;
        public BattleRider[] riders;
        public string[] specials = Array.Empty<string>();
    }
    sealed class BattleCourse { public string id, title; public int laps; }
    sealed class BattleLevel { public double speedCm, useProb, useGap, saProb, saGap; }
    /// <summary>The campaign of GET /api/season (season/api.ts of the web client).</summary>
    sealed class BattleBook
    {
        public int id;
        public BattleCourse[] courses = Array.Empty<BattleCourse>();
        public BattleTeam[] teams = Array.Empty<BattleTeam>();
        public BattleLevel[][] levels = Array.Empty<BattleLevel[]>();
        public double[] factors = Array.Empty<double>();
        public int[] thresholds = Array.Empty<int>();
        public double specialStart;
    }
    sealed class BattleRun { public string key, track; public int team, difficulty, level; public long start; }
#pragma warning restore 0649

    /// <summary>
    /// 挑战赛 as both interfaces need it: a race with items of two teams of four, the player's own against one of the season's
    /// (season/campaign.ts and battle-window.ts of the web client).
    /// </summary>
    sealed class Battle
    {
        public const string Title = "挑战赛", Pack = "battle";
        public static readonly string[] Modes = { "easy", "normal", "hard" }, ModeNames = { "简单", "普通", "困难" };
        public static readonly BattleRider[] Mates =
        {
            new() { name = "宝宝", character = 1, kart = 1644, dye = 1, color = 1 },
            new() { name = "皮蛋", character = 2, kart = 1645, dye = 1, color = 1 },
            new() { name = "黑妞", character = 3, kart = 1644, dye = 1, color = 1 },
        };
        static readonly int[] items = { ItemIdx.Shield, ItemIdx.Angel, ItemIdx.WaterFly, ItemIdx.Ufo, ItemIdx.Booster, ItemIdx.WaterBomb, ItemIdx.Rocket };

        readonly Server server;
        readonly Func<Outfit> dressed;
        long serverNow;
        float asked;

        public BattleBook Book { get; private set; }
        public int Points { get; private set; }
        public BattleTeam Team { get; private set; }
        public BattleCourse Course { get; private set; }
        public int Difficulty { get; private set; } = 1;
        /// <summary>Whether a team was chosen; before that the choice cannot be left without leaving the page.</summary>
        public bool Entered { get; private set; }

        public Battle(Server server, Func<Outfit> dressed) => (this.server, this.dressed) = (server, dressed);

        long Now => serverNow + (long)((Time.realtimeSinceStartup - asked) * 1000);
        public bool Open(BattleTeam team) => (team.from == 0 || team.from <= Now) && (team.until == 0 || Now < team.until);
        /// <summary>Those that can be chosen now.</summary>
        public BattleTeam[] Teams => Book.teams.Where(Open).ToArray();
        public int Level => Mathf.Min(Book.thresholds.Length, Book.thresholds.Count(least => Points >= least) + 1);
        public static TrackEntry Track(BattleCourse course) => Content.Track(course.id);

        public async Awaitable Load()
        {
            var view = await server.Request<JObject>("/api/season");
            if (view["catalog"]?["campaign"] is not JObject book || view["account"] is not JObject account) throw new InvalidDataException("无效的赛季数据");
            (Book, serverNow, asked) = (book.ToObject<BattleBook>(), (long)account["now"], Time.realtimeSinceStartup);
            Points = (int?)account["state"]?["battlePoints"] ?? 0;
            if (Teams.Length == 0 || Book.courses.Length == 0) throw new InvalidDataException("活动时间已过或还未开始");
            Team = Teams.FirstOrDefault(team => team.id == (Team?.id ?? Book.id)) ?? Teams[0];
            Course = Book.courses.FirstOrDefault(course => course.id == Course?.id) ?? Book.courses[0];
        }

        public void Choose(BattleTeam team, int difficulty) => (Team, Difficulty, Entered) = (team, difficulty, true);
        public void Choose(BattleCourse course) => Course = course;

        /// <summary>The eight of the room: the player and his team, then the others (racer() of battle-window.ts).</summary>
        public RoomSnapshot Room(string me)
        {
            RoomMember One(BattleRider rider, int i)
            {
                var worn = new Dictionary<int, int> { [1] = rider.character, [2] = rider.color, [Server.KartSlot] = rider.kart, [70] = rider.dye };
                foreach (var (slot, item) in new[] { (RiderWear.GoggleSlot, rider.goggle), (RiderWear.BalloonSlot, rider.balloon), (RiderWear.HeadBandSlot, rider.headBand), (RiderWear.HandSlot, rider.handGearL) }) if (item > 0) worn[slot] = item.Value;
                return new RoomMember { playerId = i.ToString(), name = rider.name, slot = i, team = i < 4 ? 2 : 1, equipment = new RoomEquipment { itemIds = worn } };
            }
            var own = dressed();
            var worn = new Dictionary<int, int>(own.worn ?? new Dictionary<int, int>()) { [1] = own.character, [2] = own.paint, [Server.KartSlot] = own.kart, [70] = own.dye };
            var mine = new RoomMember { playerId = "0", name = me, slot = 0, team = 2, equipment = new RoomEquipment { itemIds = worn } };
            return new RoomSnapshot { mode = "team", gameplay = "item", members = Mates.Concat(Team.riders).Select((rider, i) => One(rider, i + 1)).Prepend(mine).ToArray() };
        }

        // ---- the race

        /// <summary>What the great skills of the teams are here.</summary>
        static int Volley(string special) => special switch { "pirate" or "hammer" or "castle" or "dynamite" => ItemIdx.Rocket, "eagle" or "witchUnion" => ItemIdx.Ufo, _ => ItemIdx.WaterFly };

        internal static StoryAi Grid(BattleBook book, BattleRun run)
        {
            var team = book.teams.FirstOrDefault(one => one.id == run.team);
            if (team == null || team.from > 0 && team.from > run.start || team.until > 0 && run.start >= team.until) throw new InvalidDataException("战队暂未开放");
            if (book.levels.ElementAtOrDefault(team.level)?.ElementAtOrDefault(run.level) is not { } level || book.factors.ElementAtOrDefault(run.difficulty) is not (> 0 and var factor) || team.riders.Length != 4)
                throw new InvalidDataException("无法读取挑战赛等级");
            var all = team.riders.Concat(Mates).Select((rider, i) =>
            {
                bool mate = i >= 4;
                return new StoryAi
                {
                    character = rider.character, kart = rider.kart, characterColor = rider.dye, kartPaint = rider.color, playerName = (mate ? "蓝 · " : "红 · ") + rider.name,
                    uniform = rider.uniform ?? 0, balloon = rider.balloon ?? 0, headBand = rider.headBand ?? 0, goggle = rider.goggle ?? 0, handGearL = rider.handGearL ?? 0,
                    speed = (mate ? 0.96 : factor / 100) * level.speedCm / 100 * (1 - i % 4 * 0.012), accel = 32, level = run.difficulty, mode = "item", items = items,
                    battle = new RivalBattle { team = mate ? 1 : 2, useGap = level.useGap, useProb = level.useProb, saGap = level.saGap, saProb = level.saProb, specialStart = book.specialStart,
                        specials = i == 0 ? team.specials.Select(Volley).ToArray() : Array.Empty<int>() },
                };
            }).ToArray();
            all[0].opponents = all[1..];
            return all[0];
        }

        /// <summary>The race that was chosen; `back` hears what the server says to it, null when it was given up.</summary>
        public async Awaitable<SoloTask> Race(Action<string> back)
        {
            var (team, course, difficulty) = (Team, Course, Difficulty);
            if (Track(course) is not { } track) throw new InvalidDataException("当前资源不包含该赛道");
            JObject Plan() => new() { ["track"] = course.id, ["team"] = team.id, ["difficulty"] = difficulty };
            var run = (await Submit(new JObject { ["action"] = "campaignStart", ["battle"] = Plan() }))["battle"]?.ToObject<BattleRun>();
            if (string.IsNullOrEmpty(run?.key) || run.track != course.id || run.team != team.id || run.difficulty != difficulty) throw new InvalidDataException("无法开始挑战赛");
            var race = new StoryRace(new StoryMission { kind = "Battle", track = course.id, laps = course.laps, speed = 1, ai = Grid(Book, run) }, dressed(), null);
            Awaitable<string> told = null;
            return new SoloTask
            {
                track = track, mode = new SoloMode(1, false), mission = race,
                // Lost or won, the server counts it, at the line already.
                Line = (outcome, _) =>
                {
                    if (told != null) return;
                    var battle = Plan();
                    (battle["laps"], battle["elapsedMs"], battle["times"]) = (course.laps, outcome.ms, new JArray(race.Rivals.FinishTimes(outcome.ms)));
                    told = End(new JObject { ["action"] = "campaignEnd", ["key"] = run.key, ["battle"] = battle });
                },
                Back = async _ => back(told != null ? await told : null),
            };
        }

        async Awaitable<JObject> Submit(JObject action, string id = null)
        {
            action["requestId"] = id ?? Guid.NewGuid().ToString();
            var result = await server.Request<JObject>("/api/season/action", action);
            if (result["message"]?.Type != JTokenType.String) throw new ServerException("BAD_RECEIPT", true);
            return result;
        }

        /// <summary>Twice when it is not known whether the first request arrived; the server gives one receipt for both.</summary>
        async Awaitable<string> End(JObject action)
        {
            string id = Guid.NewGuid().ToString();
            for (bool again = false; ; again = true)
                try
                {
                    string message = (string)(await Submit(action, id))["message"];
                    await server.Refresh();
                    return message;
                }
                catch (ServerException error) { if (again || !error.Retry) return Told(error); }
        }

        /// <summary>seasonError() of season/api.ts.</summary>
        public static string Told(ServerException error) => error.Code switch
        {
            "SEASON_CLOSED" => "活动时间已过或还未开始",
            "SEASON_LOCKED" => "尚未满足条件",
            "SEASON_LIMIT" => "已达到本期上限",
            "LOGIN_REQUIRED" => "请先登录账号",
            "INVALID_CAMPAIGN_RESULT" => "挑战赛已失效或成绩不符合本局条件，请重新开始",
            "INVALID_SEASON_ACTION" => "操作无效，请刷新后重试",
            "REQUEST_ID_CONFLICT" => "请求冲突，请刷新重试",
            _ => error.Retry ? "无法连接活动服务，请重试" : "活动服务暂不可用 · " + error.Code,
        };
    }
}
