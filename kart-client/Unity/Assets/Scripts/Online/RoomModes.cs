using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>A line in the left column of the room list.</summary>
    sealed class RoomMode
    {
        public string id, tab, title, note, gameplay;
        /// <summary>Its channels, the one for new rooms first, and which kinds of rooms it shows (null: all).</summary>
        public string[] channels, kinds;
        /// <summary>The weekdays of a game that comes and goes.</summary>
        public int[] days;
        /// <summary>The player chooses the kinds with boxes.</summary>
        public bool boxes;
        /// <summary>Leads to a page of its own instead of a list of rooms.</summary>
        public bool elsewhere;
        /// <summary>On the second page of ETC.</summary>
        public bool second;
        /// <summary>This client can race it.</summary>
        public bool Playable => RoomModes.Playable(gameplay);
    }

    /// <summary>A place in the room.</summary>
    struct RoomSeat { public int slot; public bool open; public RoomMember member; }

    /// <summary>The games of the room list, and what is said about rooms, as the web client has it (lobby-list-layout.ts, rotation-rules.ts, lobby-room-state.ts).</summary>
    static class RoomModes
    {
        public static readonly (string id, string name)[] Tabs = { ("speed", "竞速赛"), ("item", "道具赛"), ("etc", "ETC") };
        public static readonly (string id, string name)[] Kinds = { ("indi", "个人赛"), ("team", "团体赛"), ("indiInfinit", "无限个人"), ("teamInfinit", "无限团体") };
        public static readonly (string id, string name)[] Locks = { ("", "全部"), ("open", "公开"), ("locked", "加密") };
        /// <summary>The channels a room can be made in, by gameplay.</summary>
        public static readonly (string gameplay, string channel, string name)[] Offered =
        {
            ("ordinary", "speedIndiCombine", "个人标准"), ("ordinary", "speedTeamCombine", "组队标准"), ("ordinary", "speedIndiInfinit", "个人无限加速"), ("ordinary", "speedTeamInfinit", "组队无限加速"),
            ("item", "itemIndiCombine", "个人道具赛"), ("item", "itemTeamCombine", "组队道具赛"),
            ("grip", "speedIndiCombine", "个人抓地"), ("grip", "speedTeamCombine", "组队抓地"),
            ("shadow", "speedIndiCombine", "个人幽灵标准"), ("shadow", "speedTeamCombine", "组队幽灵标准"), ("shadow", "speedIndiInfinit", "个人幽灵无限加速"), ("shadow", "speedTeamInfinit", "组队幽灵无限加速"),
            ("rp", "speedIndiCombine", "个人RP竞速"), ("rp", "speedTeamCombine", "组队RP竞速"), ("rpSpeed", "bokbulbokSpeedIndi", "个人 RP 竞速"), ("rpItem", "bokbulbokItemNewItemIndi", "个人 RP 道具"),
            ("roadblock", "speedIndiCombine", "挡人模式（Web）"), ("giant", "speedIndiCombine", "巨人模式"), ("brawl", "speedIndiCombine", "50人乱斗"),
            ("brave", "speedTeamCombine", "勇者组队竞速赛"), ("deathmatch", "speedTeamCombine", "死斗模式"), ("flagTeam", "flagTeam", "组队夺旗赛"),
            ("flagIndi", "RotationMode", "个人夺旗赛"), ("speedDuo", "RotationMode", "双人模式 竞速赛"), ("itemDuo", "RotationMode", "双人模式 道具赛"),
            ("miniGround", "RotationMode", "组队地板赛"), ("miniBoost", "RotationMode", "个人加速赛"),
        };
        public static readonly RoomMode[] All =
        {
            new() { id = "speedIndi", tab = "speed", title = "竞速个人赛", note = "个人", gameplay = "ordinary", channels = new[] { "speedIndiCombine" }, kinds = new[] { "indi" } },
            new() { id = "speedTeam", tab = "speed", title = "竞速组队赛", note = "团体", gameplay = "ordinary", channels = new[] { "speedTeamCombine" }, kinds = new[] { "team" } },
            new() { id = "speedCustom", tab = "speed", title = "竞速自订", note = "一般/无限", gameplay = "ordinary", boxes = true, channels = new[] { "speedIndiCombine", "speedTeamCombine", "speedIndiInfinit", "speedTeamInfinit" } },
            new() { id = "speedInfinit", tab = "speed", title = "无限加速赛", note = "个人赛/团体赛", gameplay = "ordinary", channels = new[] { "speedIndiInfinit", "speedTeamInfinit" }, kinds = new[] { "indiInfinit", "teamInfinit" } },
            new() { id = "tierSpeed", tab = "speed", title = "个人竞速等级赛", note = "8 人匹配 · 赛季排名", gameplay = "tierSpeed", channels = new[] { "tierMatching_speedIndi" } },
            new() { id = "rpSpeed", tab = "speed", title = "个人 RP 竞速", note = "随机赛车和飞宠 · 13 张图", gameplay = "rpSpeed", channels = new[] { "bokbulbokSpeedIndi" }, kinds = new[] { "indi" } },
            Link("clubRace_speed", "speed", "俱乐部竞速赛", "俱乐部"),
            new() { id = "itemIndi", tab = "item", title = "个人道具赛", note = "个人", gameplay = "item", channels = new[] { "itemIndiCombine" }, kinds = new[] { "indi" } },
            new() { id = "itemTeam", tab = "item", title = "组队道具赛", note = "团体", gameplay = "item", channels = new[] { "itemTeamCombine" }, kinds = new[] { "team" } },
            new() { id = "tierItem", tab = "item", title = "个人道具等级赛", note = "8 人匹配 · 赛季排名", gameplay = "tierItem", channels = new[] { "tierMatching_itemNewItemIndi" } },
            new() { id = "rpItem", tab = "item", title = "个人 RP 道具", note = "随机赛车和装备 · 10 张图", gameplay = "rpItem", channels = new[] { "bokbulbokItemNewItemIndi" }, kinds = new[] { "indi" } },
            Link("clubRace_item", "item", "俱乐部道具赛", "俱乐部"),
            Etc("grip", "抓地模式", "个人/团体", "speedIndiCombine", "speedTeamCombine"),
            Etc("shadow", "幽灵模式", "标准/无限", "speedIndiCombine", "speedTeamCombine", "speedIndiInfinit", "speedTeamInfinit"),
            Etc("brave", "勇者组队竞速赛", "四人以上 · 两队相向竞速", "speedTeamCombine"),
            Etc("deathmatch", "死斗模式", "8人 · 红蓝4对4撞落计分", "speedTeamCombine"),
            Etc("roadblock", "挡人模式", "五人以上", "speedIndiCombine"),
            Etc("giant", "巨人模式", "个人", "speedIndiCombine"),
            Etc("rp", "RP竞速", "个人/团体", "speedIndiCombine", "speedTeamCombine"),
            Etc("brawl", "50人乱斗", "个人/AI补位", "speedIndiCombine"),
            new() { id = "city", tab = "etc", title = "卡丁城", note = "开放世界 · 自由驾驶", gameplay = "city", channels = new[] { "speedIndiCombine" }, elsewhere = true },
            Rotation("flagIndi", "个人夺旗赛", 5, 0), Rotation("speedDuo", "双人模式 竞速赛", 4, 0), Rotation("itemDuo", "双人模式 道具赛", 2, 6),
            Rotation("miniGround", "组队地板赛", 3, 0), Rotation("miniBoost", "个人加速赛", 1, 6),
            new() { id = "flagTeam", tab = "etc", title = "组队夺旗赛", note = "团体", gameplay = "flagTeam", channels = new[] { "flagTeam" }, second = true },
            Link("battle", "etc", "挑战赛", "个人 / 团体", true),
        };

        static RoomMode Link(string id, string tab, string title, string note, bool second = false) =>
            new() { id = id, tab = tab, title = title, note = note, gameplay = id, channels = new[] { id }, elsewhere = true, second = second };
        static RoomMode Etc(string gameplay, string title, string note, params string[] channels) =>
            new() { id = gameplay, tab = "etc", title = title, note = note, gameplay = gameplay, channels = channels, kinds = gameplay is "brave" or "deathmatch" ? new[] { "team" } : null };
        static RoomMode Rotation(string gameplay, string title, params int[] days) =>
            new() { id = gameplay, tab = "etc", title = title, gameplay = gameplay, channels = new[] { "RotationMode" }, days = days, second = true, note = "轮换模式 · " + string.Join(" / ", days.Select(day => "周" + "日一二三四五六"[day])) };

        public static RoomMode Of(string id) => All.First(mode => mode.id == id);
        public static bool Playable(string gameplay) => Offered.Any(one => one.gameplay == gameplay);

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        /// <summary>For tests/rotation_stand_in.mjs.</summary>
        static readonly bool everyDay = Array.IndexOf(Environment.GetCommandLineArgs(), "-dev-rotation") >= 0;
#else
        const bool everyDay = false;
#endif
        /// <summary>A game of the rotation has its day; days begin at midnight in China.</summary>
        public static bool Open(RoomMode mode) => mode.days == null || everyDay || mode.days.Contains((int)((DateTimeOffset.UtcNow.ToUnixTimeSeconds() / 3600 + 8) / 24 + 4) % 7);

        // ---- the list

        static readonly HashSet<string> narrowed = new() { "ordinary", "item", "rpSpeed", "rpItem", "flagTeam" };

        /// <summary>What the service is asked to leave out before it cuts the list into pages.</summary>
        public static JObject Filters(RoomMode mode, string locks)
        {
            var filters = new JObject();
            if (mode.channels.Length == 1 && narrowed.Contains(mode.gameplay)) filters["channelName"] = mode.channels[0];
            if (locks != "") filters["privacy"] = locks;
            return filters;
        }

        public static string Kind(RoomLine room) => (room.mode == "team" ? "team" : "indi") + (room.speed == 4 ? "Infinit" : "");

        public static IEnumerable<RoomLine> Shown(RoomMode mode, IEnumerable<RoomLine> rooms, string locks, HashSet<string> boxes) => rooms.Where(room =>
            room.gameplay == mode.gameplay && (mode.channels.Length > 1 || !narrowed.Contains(mode.gameplay) || room.channelName == mode.channels[0])
            && (locks == "" || room.locked == (locks == "locked")) && (mode.boxes ? boxes.Contains(Kind(room)) : mode.kinds == null || mode.kinds.Contains(Kind(room))));

        public static string Label(RoomLine room)
        {
            bool team = room.mode == "team", infinite = room.speed == 4;
            string special = room.gameplay switch
            {
                "grip" => "抓地", "shadow" => "幽灵", "roadblock" => "挡人", "giant" => "巨人", "rp" => "RP", "rpSpeed" => "RP竞速", "rpItem" => "RP道具",
                "item" => "道具", "brawl" => "乱斗", "brave" => "勇者", "deathmatch" => "死斗", _ => null,
            };
            if (special != null) return (team ? "组队" : "个人") + special + (infinite ? "无限" : "");
            if (room.gameplay != "ordinary" && All.FirstOrDefault(mode => mode.gameplay == room.gameplay) is { } mode) return mode.title;
            return infinite ? team ? "无限团体" : "无限个人" : team ? "团体赛" : "个人赛";
        }

        /// <summary>The one 快速开始 goes to.</summary>
        public static RoomLine Free(IEnumerable<RoomLine> rooms) => rooms.FirstOrDefault(room => !room.locked && !room.gaming && room.count < room.capacity);

        // ---- tracks

        /// <summary>The cards for a track by lot. 疯狂随机 is only in item rooms, 竞速随机 only in the others.</summary>
        public static readonly (int code, string title, string card)[] Randoms =
        {
            (3, "人气随机（极易）", "hot1"), (4, "人气随机（简单）", "hot2"), (5, "人气随机（普通）", "hot3"), (6, "人气随机（困难）", "hot4"), (7, "人气随机（极难）", "hot5"),
            (0, "全部随机", "all"), (40, "竞速随机", "speedAll"), (8, "新图随机", "new"), (30, "反方向随机", "reverse"), (20, "疯狂随机", "crazy"),
        };
        public static IEnumerable<(int code, string title, string card)> RandomsFor(string gameplay) => Randoms.Where(random => RoomGames.Lot(gameplay, random.code));

        static HashSet<string> itemTracks;
        /// <summary>Reads which tracks the service takes in a room for items (item-tracks.json of tools/webui_rooms.py).</summary>
        public static async Awaitable Load()
        {
            itemTracks ??= JArray.Parse(Encoding.UTF8.GetString(await GamePack.Read("item-tracks.json"))).Values<string>().ToHashSet();
            await RoomGames.Load();
        }
        public static bool ForItems(TrackEntry track) => itemTracks?.Contains(track.id) ?? track.item;
        /// <summary>Whether a room of this game can choose the track.</summary>
        public static bool Fits(string gameplay, TrackEntry track) => RoomGames.Tracks(gameplay) is { } own ? own.Contains(track.id) : !RoomGames.Items(gameplay) || ForItems(track);

        public static string Track(string trackId, int? random) =>
            random is { } code ? Randoms.FirstOrDefault(one => one.code == code).title ?? "随机赛道" : trackId == null ? "未选择赛道" : Content.Known(trackId)?.title ?? "赛道资源不可用";

        // ---- the room

        public static string Name(RoomSnapshot room) => RoomGames.Name(room.gameplay, room.Team, room.speed == 4);
        public static string Speed(RoomSnapshot room) => room.speed == 4 ? "无限加速" : "标准速度";

        /// <summary>The eight seats in the order they are shown: one's own first, but by number where there are teams.</summary>
        public static RoomSeat[] Seats(RoomSnapshot room, string me)
        {
            var seats = Enumerable.Range(0, RoomGames.MostSeats(room.gameplay)).Select(slot => new RoomSeat
            {
                slot = slot, member = room.members.FirstOrDefault(member => member.slot == slot), open = Allowed(room, slot) && !room.closedSlots.Contains(slot),
            }).ToArray();
            return room.Team || room.gameplay == "brawl" ? seats : seats.OrderBy(seat => seat.member?.playerId == me ? 0 : 1).ToArray();
        }

        public static bool Allowed(RoomSnapshot room, int slot) => room.Team && !RoomGames.Duo(room.gameplay) ? slot % 4 < room.capacity / 2 : slot < room.capacity;

        /// <summary>The host can close and open this place while nobody has it.</summary>
        public static bool Closable(RoomSnapshot room, int slot) => room.gameplay != "deathmatch" && Allowed(room, slot);

        // ---- expressions (etc_/emotionPatterns@cn.xml): words in the chat that make the driver move; those in brackets are not shown

        public sealed class Face { public string label, face; public int motion; public string[] signs, words; public string Marker => signs[0]; }

        static Face Of(int motion, string face, string label, string words) => new()
        { motion = motion, face = face, label = label, signs = new[] { $"({label})", $"（{label}）" }, words = words.Split('|') };

        public static readonly Face[] Faces =
        {
            Of(1, "\U0001F60A", "笑", "^^|哈哈|^_^|呵呵|xixi|:)|:-)|hoho|嘻嘻|嘎嘎|嘿嘿"), Of(2, "\U0001F602", "惊吓", "O_O|吓死了|怕怕|恐怖|啊啊啊|天哪"),
            Of(3, "\U0001F622", "哭", "TT|T T|T_T|T.T|555|哇哇|呜呜|~~~>_<~~~|~~>_<~~|~>_<~"), Of(4, "\U0001F620", "生气", "气死了|怒|哼"),
            Of(5, "\U0001F60E", "打招呼", "^_-|-_^|;)|;-)|hi"), Of(6, "\U0001F44F", "爱", "love u|喜欢|我爱你"),
            Of(7, "\U0001F62E", "装傻", "~_~|- -!"), Of(20, "\U0001F49B", "睡觉", "呼呼|zzz|犯困|ZZZ"),
        };

        /// <summary>A chat line as it is read (empty when it is only a face), and the motion of the driver who says it; 21 is talking.</summary>
        public static string Spoken(string text, out int motion)
        {
            foreach (var face in Faces)
            {
                motion = face.motion;
                foreach (string sign in face.signs) if (text.Contains(sign)) return Without(text, sign);
                if (face.motion == 7 && text.Contains("(汗)")) return Without(text, "(汗)");
                if (face.words.Any(text.Contains)) return text.Trim();
            }
            motion = 21;
            return text;
        }

        public static string Spoken(string text) => Spoken(text, out _);

        static string Without(string text, string sign)
        {
            int at = text.IndexOf(sign, StringComparison.Ordinal);
            return text.Remove(at, sign.Length).Trim();
        }

        /// <summary>A bubble's text in at most three lines (wrapLobbyChatBubble).</summary>
        public static string Wrapped(string text)
        {
            var lines = new List<string> { "" };
            int width = 0;
            foreach (char one in text)
            {
                int wide = one < 128 ? 7 : 14;
                if (width + wide > 119 && width > 0) { lines.Add(""); width = 0; }
                lines[^1] += one;
                width += wide;
            }
            if (lines.Count > 3) lines = new List<string> { lines[0], lines[1], lines[2][..^1] + "…" };
            return string.Join("\n", lines);
        }
    }
}
