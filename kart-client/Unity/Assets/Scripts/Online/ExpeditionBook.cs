using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in by the server
    public sealed class ExpeditionPair { public int character, kart; public string kartKey; }
    public sealed class ExpeditionItem { public int category, itemId, count = 1, days; public string name; }
    public sealed class ExpeditionBonus { public int time, reward, points; }
    public sealed class ExpeditionReward { public int stockId; public string name; public ExpeditionItem[] items = Array.Empty<ExpeditionItem>(); }
    public sealed class ExpeditionMission
    {
        /// <summary>bonusType: 0 experience, 1 lucci, 2 both.</summary>
        public int slot, mission, specific, theme, bonusType, difficulty = 1, hours, exp, lucci, completeCost;
        public string trackId, state, friend;
        public bool added;
        public long started, ends;
        public ExpeditionPair[] crew = Array.Empty<ExpeditionPair>();
        public ExpeditionBonus bonus = new();
        public ExpeditionReward reward = new();
    }
    public sealed class ExpeditionBasic { public int weeklyMissions = 10, buyableMissions = 10, addMissionTokens = 3, reduceTimeTokens = 1, reduceMinutes = 30, changeMissionTokens = 2; }
    public sealed class ExpeditionConstants { public int rp, lucci, rpLucci, character, characterMatched, characterUnmatched; }
    public sealed class ExpeditionRules
    {
        public ExpeditionBasic basic = new();
        public ExpeditionConstants constants = new();
        /// <summary>By level or by number of parts, one value for each difficulty.</summary>
        public Dictionary<int, int[]> kartTuning = new(), parts = new();
        public Dictionary<int, int> rewards = new();
        public int maxTimeBonus = 500;
    }
    public sealed class ExpeditionView
    {
        public ExpeditionMission[] missions = Array.Empty<ExpeditionMission>();
        public int started, limit, added, tokens;
        public bool canAdd;
        public long weekStart, weekEnds, serverTime;
        public ExpeditionRules rules = new();
    }
    public sealed class ExpeditionCharacter { public int itemId, specific; }
    public sealed class ExpeditionKart { public int itemId, specific, level, parts; public string kartKey; public string Id => itemId == 0 ? "0:" + kartKey : itemId.ToString(); }
    public sealed class ExpeditionFriend { public string accountId, nickname; public int specific, character = 1, kart; public bool usedToday; }
    public sealed class ExpeditionCrew
    {
        public ExpeditionCharacter[] characters = Array.Empty<ExpeditionCharacter>();
        public ExpeditionKart[] karts = Array.Empty<ExpeditionKart>();
        public ExpeditionFriend[] friends = Array.Empty<ExpeditionFriend>();
    }
    public sealed class ExpeditionClaim { public ExpeditionView expedition; public int exp, lucci; public ExpeditionItem[] items = Array.Empty<ExpeditionItem>(); }
#pragma warning restore 0649

    public sealed partial class Server
    {
        internal async Awaitable<ExpeditionView> Expedition() => Parsed<ExpeditionView>(await Ask("/api/expedition"));
        internal async Awaitable<ExpeditionCrew> ExpeditionCrew() => Parsed<ExpeditionCrew>(await Ask("/api/expedition/crew"));
        internal async Awaitable<ExpeditionView> Depart(JObject crew) => Parsed<ExpeditionView>(await Ask("/api/expedition/start", crew.ToString(Newtonsoft.Json.Formatting.None)));
        internal async Awaitable<ExpeditionView> SpendTokens(string action, int slot, int count) => Parsed<ExpeditionView>(await Ask("/api/expedition/tokens", $"{{\"action\":\"{action}\",\"slot\":{slot},\"count\":{count}}}"));
        internal async Awaitable<ExpeditionClaim> ClaimExpedition(int slot) => Parsed<ExpeditionClaim>(await Ask("/api/expedition/claim", $"{{\"slot\":{slot}}}"));
    }

    /// <summary>
    /// 赛车探险队 as both the page of the computer and that of the phone need it: the week's missions, who is chosen for them and what that brings
    /// (ui/my-room-expedition.ts, myroom/expedition-api.ts; the server decides, these sums only show it before).
    /// </summary>
    sealed class Expeditions
    {
        public sealed class Member { public ExpeditionCharacter character; public ExpeditionKart kart; public bool Full => character != null && kart != null; }
        public sealed class Draft { public readonly Member[] members = { new(), new(), new() }; public ExpeditionFriend friend; }

        const long Minute = 60_000, Hour = 60 * Minute, Week = 7 * 24 * Hour;
        readonly Server server;
        readonly Dictionary<int, Draft> drafts = new();
        long ahead;
        public ExpeditionView View { get; private set; }
        public ExpeditionCrew Crew { get; private set; }
        public ExpeditionKart[] Karts { get; private set; }
        public int Selected { get; private set; }
        public bool Busy { get; private set; }
        public Action Changed = () => { };
        public Func<string, string, Awaitable> Notice;

        public Expeditions(Server server) => this.server = server;
        static string Word(string key) => MyRoomBook.Word(key);

        public async Awaitable Load()
        {
            await server.LoadHidden();
            Apply(await server.Expedition());
            Fill(await server.ExpeditionCrew());
        }

        void Fill(ExpeditionCrew crew) => (Crew, Karts) = (crew, crew.karts.Where(kart => !server.Hidden(new OwnedItem { category = Server.KartSlot, itemId = kart.itemId, systemKey = kart.kartKey })).ToArray());

        void Apply(ExpeditionView view)
        {
            View = view;
            ahead = view.serverTime - DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
            if (view.missions.All(one => one.slot != Selected)) Selected = view.missions.FirstOrDefault()?.slot ?? 0;
            foreach (int slot in drafts.Keys.Where(slot => !view.missions.Any(one => one.slot == slot && one.state is "ready" or "blocked")).ToArray()) drafts.Remove(slot);
        }

        public long Now => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() + ahead;
        public ExpeditionMission Mission => View.missions.FirstOrDefault(one => one.slot == Selected);
        public void Select(int slot) { Selected = slot; Changed(); }
        /// <summary>A crew that is out comes back by itself.</summary>
        public string State(ExpeditionMission mission) => mission == null ? "" : mission.state == "running" && Now >= mission.ends ? "done" : mission.state;
        public bool Waits(ExpeditionMission mission) => State(mission) is "ready" or "blocked";
        public bool AllDone => View.missions.Length == 0 && View.started >= View.limit;
        public int Addable => View.rules.basic.buyableMissions - View.added;
        public bool AnyWaits => View.missions.Any(Waits);
        public Draft DraftOf(ExpeditionMission mission) => drafts.TryGetValue(mission.slot, out var draft) ? draft : drafts[mission.slot] = new Draft();

        // ---- who goes

        /// <summary>Who is out now, and who is chosen beside `member` of the mission.</summary>
        public (HashSet<int> characters, HashSet<string> karts) Taken(ExpeditionMission mission = null, int member = -1)
        {
            HashSet<int> characters = new();
            HashSet<string> karts = new();
            foreach (var pair in View.missions.Where(one => State(one) == "running").SelectMany(one => one.crew)) { characters.Add(pair.character); karts.Add(pair.kart == 0 ? "0:" + pair.kartKey : pair.kart.ToString()); }
            if (mission != null) for (int i = 0; i < 3; i++) if (i != member && DraftOf(mission).members[i] is { Full: true } other) { characters.Add(other.character.itemId); karts.Add(other.kart.Id); }
            return (characters, karts);
        }

        /// <summary>自动填充: those whose kind fits first, then karts by their level.</summary>
        public void AutoFill(ExpeditionMission mission)
        {
            var (characters, karts) = Taken();
            var draft = DraftOf(mission);
            var riders = Crew.characters.Where(one => !characters.Contains(one.itemId)).OrderByDescending(one => one.specific == mission.specific).ToArray();
            var cars = Karts.Where(one => !karts.Contains(one.Id)).OrderByDescending(one => one.specific == mission.specific).ThenByDescending(one => one.level).ThenByDescending(one => one.parts).ToArray();
            for (int i = 0; i < 3; i++) draft.members[i] = i < riders.Length && i < cars.Length ? new Member { character = riders[i], kart = cars[i] } : new Member();
            draft.friend = Crew.friends.FirstOrDefault(one => !one.usedToday && one.specific == mission.specific) ?? Crew.friends.FirstOrDefault(one => !one.usedToday) ?? draft.friend;
            Changed();
        }

        public void Clear(ExpeditionMission mission) { drafts.Remove(mission.slot); Changed(); }

        public bool Departs(ExpeditionMission mission)
        {
            var crew = DraftOf(mission).members.Where(one => one.Full).ToArray();
            return crew.Any(one => one.character.specific == mission.specific) && crew.Any(one => one.kart.specific == mission.specific);
        }

        // ---- what it brings, in tenths of a percent

        public int ByCharacter(ExpeditionMission mission, int specific) => View.rules.constants is var rule ? rule.character * (specific == mission.specific ? rule.characterMatched : rule.characterUnmatched) / 1000 : 0;
        public int ByFriend(ExpeditionMission mission, int specific) => View.rules.constants.character / (specific == mission.specific ? 1 : 2);

        public ExpeditionBonus ByKart(ExpeditionMission mission, ExpeditionKart kart)
        {
            var rules = View.rules;
            int Of(Dictionary<int, int[]> table, int row) => table.TryGetValue(row, out var values) ? values.ElementAtOrDefault(mission.difficulty - 1) : 0;
            return new() { time = Of(rules.kartTuning, Mathf.Clamp(kart.level, 0, rules.kartTuning.Keys.DefaultIfEmpty().Max())), points = Of(rules.parts, kart.parts) };
        }

        public ExpeditionBonus Bonus(ExpeditionMission mission)
        {
            var draft = DraftOf(mission);
            var all = new ExpeditionBonus();
            foreach (var member in draft.members.Where(one => one.Full))
            {
                var kart = ByKart(mission, member.kart);
                all.reward += ByCharacter(mission, member.character.specific);
                all.time += kart.time;
                all.points += kart.points;
            }
            if (draft.friend != null) all.reward += ByFriend(mission, draft.friend.specific);
            all.time = Math.Min(all.time, View.rules.maxTimeBonus);
            return all;
        }

        public (int exp, int lucci) Payout(ExpeditionMission mission)
        {
            if (!Waits(mission) || mission.slot != Selected) return (mission.exp, mission.lucci);
            var (rules, bonus) = (View.rules, Bonus(mission));
            var rule = rules.constants;
            long all = (rules.rewards.TryGetValue(mission.difficulty, out int known) ? known : 0) + bonus.points;
            int Scaled(long value) => (int)((value * (1000 + bonus.reward) + 500) / 1000);
            return mission.bonusType switch
            {
                0 => (Scaled(all * rule.rp / 1000), 0), 1 => (0, Scaled(all * rule.lucci / 1000)),
                _ => (Scaled(all * rule.rp * rule.rpLucci / 1_000_000), Scaled(all * rule.lucci * rule.rpLucci / 1_000_000)),
            };
        }

        static string Share(string sentence, int tenths) => sentence.Replace("%.1f%%", (tenths / 10f).ToString("0.0", System.Globalization.CultureInfo.InvariantCulture) + "%");
        public string RewardWords(int tenths) => Share(Word(tenths > 0 ? "rewardBonus" : "rewardBonusNoreward"), tenths);
        public string TimeWords(int tenths) => Share(Word(tenths > 0 ? "timeBonus" : "timeBonusNoreward"), tenths);

        // ---- how long it takes

        public long Left(ExpeditionMission mission) => Math.Max(0, mission.ends - Now);
        public float Done(ExpeditionMission mission, long left) => mission.ends > mission.started ? Mathf.Clamp01(1 - left / (float)(mission.ends - mission.started)) : 1;
        public float WeekDone => Mathf.Clamp01((Now - View.weekStart) / (float)Week);
        public string WeekLeft => Span(Math.Max(0, View.weekEnds - Now));
        public long Unit => View.rules.basic.reduceMinutes * Minute;
        /// <summary>How many steps of 缩短时间 are left of it.</summary>
        public int Steps(ExpeditionMission mission) => (int)((Left(mission) + Unit - 1) / Unit);
        public int CompleteCost(ExpeditionMission mission) => Steps(mission) * View.rules.basic.reduceTimeTokens;

        public string Span(long ms)
        {
            if (ms < Minute) return Word("lessThan1Minute");
            long days = ms / (24 * Hour), hours = ms / Hour % 24, minutes = ms / Minute % 60;
            return days > 0 ? $"{days}天" + (hours > 0 ? $"{hours}小时" : "") : hours > 0 ? $"{hours}小时" + (minutes > 0 ? $"{minutes}分" : "") : $"{minutes}分";
        }

        // ---- what is done

        async Awaitable<bool> Do(Func<Awaitable> what)
        {
            if (Busy) return false;
            Busy = true;
            Changed();
            string wrong = null;
            try { await what(); }
            catch (ServerException refused)
            {
                wrong = refused.Code switch
                {
                    "ITEM_NOT_ENOUGH" => Word("insufficientRacingTokenDesc"), "NO_MATCHING_CREW" => Word("expeditionStartCondition"), "CREW_BUSY" => "队员正在进行其他探险。", "FRIEND_USED" => "这位好友今天已经参加过探险了。",
                    "MISSION_NOT_IN_PROGRESS" or "MISSION_NOT_COMPLETE" => Word("racingTokenUseFailDesc").Replace("|", ""), _ => "发生未知的错误。",
                };
            }
            if (wrong != null) await Notice("赛车探险队", wrong);
            Busy = false;
            Changed();
            return wrong == null;
        }

        /// <summary>What tokens are used for (reduce, complete, change, add), and how many it takes; `reduce` is counted in steps.</summary>
        public (string words, int count) Tokens(string action, ExpeditionMission mission)
        {
            var rules = View.rules.basic;
            return (Word(action switch { "reduce" => "racingTokenDescReduce30Min", "change" => "racingTokenDescReplaceMission", "add" => "racingTokenDescAddWeeklyMission", _ => "racingTokenUseClearRemainTime" }),
                action switch { "reduce" => 1, "complete" => CompleteCost(mission), "change" => rules.changeMissionTokens, _ => rules.addMissionTokens });
        }

        public Awaitable<bool> Start(ExpeditionMission mission) => Do(async () =>
        {
            var draft = DraftOf(mission);
            var crew = draft.members.Where(one => one.Full).Select(one =>
            {
                var pair = new JObject { ["character"] = one.character.itemId, ["kart"] = one.kart.itemId };
                if (!string.IsNullOrEmpty(one.kart.kartKey)) pair["kartKey"] = one.kart.kartKey;
                return pair;
            });
            Apply(await server.Depart(new JObject { ["slot"] = mission.slot, ["crew"] = new JArray(crew), ["friend"] = draft.friend?.accountId ?? "" }));
            drafts.Remove(mission.slot);
            if (draft.friend != null) draft.friend.usedToday = true;
        });

        /// <summary>reduce, complete, change or add; false when that did not go.</summary>
        public async Awaitable<bool> Spend(string action, int slot, int count, int cost)
        {
            if (cost > View.tokens) { await Notice(Word("insufficientRacingToken"), Word("insufficientRacingTokenDesc")); return false; }
            return await Do(async () =>
            {
                Apply(await server.SpendTokens(action, slot, action == "reduce" ? count : 0));
                if (action == "add") Selected = View.missions.LastOrDefault()?.slot ?? Selected;
                await Account();
            });
        }

        public async Awaitable<bool> Claim(ExpeditionMission mission)
        {
            List<string> parts = null;
            if (!await Do(async () =>
            {
                var gain = await server.ClaimExpedition(mission.slot);
                Apply(gain.expedition);
                await Account();
                parts = gain.items.Select(NameOf).ToList();
                if (gain.lucci > 0) parts.Insert(0, "金币 " + gain.lucci);
                if (gain.exp > 0) parts.Insert(0, "经验 " + gain.exp);
                try { Fill(await server.ExpeditionCrew()); }
                catch (ServerException) { }  // the lists stay as they were
            })) return false;
            await Notice(Word("racingExpeditionReward"), $"{Word("racingExpeditionSuccess")} {string.Join("，", parts)}");
            return true;
        }

        async Awaitable Account()
        {
            try { await server.Refresh(); await server.LoadOwned(); }
            catch (ServerException error) when (!error.EndsLogin) { }  // what was done holds all the same
        }

        public static string NameOf(ExpeditionItem item) => (ItemPicture.Name(item.category, item.itemId) ?? item.name) + (item.count > 1 ? " ×" + item.count : "");
    }
}
