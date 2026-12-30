using System;
using Newtonsoft.Json.Linq;

namespace KartClient
{
    public sealed partial class Lobby
    {
        const string Disconnected = "联机服务已断开。请返回单人游戏，再重新进入多人游戏。";

        /// <summary>The words for a failure of any of the lobby's calls.</summary>
        public static string Tell(Exception error) => error is LobbyException refused ? Tell(refused.Message, refused.Body) : error.Message;

        /// <summary>The words for a refusal (errors.ts of the web client).</summary>
        public static string Tell(string code, JObject body = null) => code switch
        {
            "CLIENT_UPDATE_REQUIRED" => "有新版本可用。请重新打开游戏完成更新后再联机。",
            "ACCOUNT_BANNED" => Banned(body),
            "ITEM_NOT_OWNED" when (string)body?["command"] == "ready" => "你的装备中有已过期或未拥有的物品，已换回默认装备。请在「选择赛车」中确认装备后再准备。",
            "ITEM_NOT_OWNED" when (string)body?["command"] == "start" => "有玩家的装备中有已过期或未拥有的物品，已取消其准备。请等待更换装备后再开始比赛。",
            "RACE_IN_PROGRESS" or "ROOM_NOT_OPEN" => "比赛正在准备或进行中，无法修改房间。",
            "NOT_ENOUGH_PLAYERS" => "至少需要两名玩家。",
            "TRACK_REQUIRED" => "请房主先选择赛道。",
            "NO_ENABLED_TRACKS" => "当前随机池没有开放的地图，请房主重新选择赛道。",
            "VEHICLE_DISABLED" => "该车辆已关闭，请重新打开选择赛车或车库并更换车辆。",
            "EQUIPMENT_REQUIRED" => "有玩家的装备尚未同步。",
            "PLAYERS_NOT_READY" => "请等待其他玩家准备，并关闭我的物品。",
            "TEAM_REQUIRED" => "红蓝两队都需要有玩家。",
            "CLIENT_RACE_UNAVAILABLE" => "有玩家尚未接入多人驾驶功能。",
            "STALE_RACE" or "RACE_NOT_FOUND" => "该局比赛已经结束或取消。",
            "LOAD_TIMEOUT" => "有玩家加载超时，本次开赛已取消，请重新准备。",
            "LOAD_FAILED" => "有玩家加载失败，本次开赛已取消。",
            "MEMBER_LEFT" => "有玩家在开赛前离开，本次开赛已取消。",
            "HOST_CANCELLED" => "房主已取消本次开赛。",
            "WRONG_PASSWORD" or "INVALID_PASSWORD" => "房间密码错误，请重新输入。",
            "INVITE_EXPIRED" => "邀请已过期或好友已离开房间。",
            "ROOM_FULL" => "房间已满，请选择其他房间。",
            "ROOM_NOT_FOUND" => "房间已经关闭，请刷新列表。",
            "ROOM_IDLE_TIMEOUT" => "房间连续 10 分钟只有你一人，已自动解散。",
            "TEAM_FULL" => "该队伍人数已满，请选择另一队。",
            "STALE_REVISION" => "房间刚刚发生变化，已刷新，请再操作一次。",
            "HOST_REQUIRED" => "只有房主可以执行此操作。",
            "PLAYER_NOT_FOUND" => "该玩家已经离开房间。",
            "RESOURCE_VERSION_MISMATCH" => "游戏资源版本不同，无法加入该房间。",
            "ROOM_LIMIT" => "房间数量已达上限，请稍后再试。",
            "NOT_IN_ROOM" or "NOT_ROOM_MEMBER" => "你已经不在该房间中。",
            "ALREADY_IN_ROOM" => "你已经加入一个房间，请先退出。",
            "SLOT_OUTSIDE_CAPACITY" or "INVALID_SLOT" => "该席位不在本房间的人数范围内。",
            "SLOT_OCCUPIED" => "该席位已有玩家，不能关闭。",
            "VOTE_IN_PROGRESS" => "已有移出投票正在进行。",
            "VOTE_NOT_FOUND" => "这次投票已经结束。",
            "VOTE_NOT_ELIGIBLE" => "你不能参与这次投票，或已经投过票。",
            "PLAYER_CHANGING" => "请先关闭我的物品，再准备。",
            "HOST_HAS_START_BUTTON" or "HOST_CANNOT_READY" => "房主通过开始按钮发起比赛，无需准备。",
            "PLAYER_READY" => "请先取消准备，再更换队伍或道具。",
            "READY_COUNTDOWN_LOCKED" => "房间倒数已进入最后三秒，不能取消准备。",
            "CHAT_RATE_LIMIT" => "发送过快，请稍后重试。",
            "VERSION_MISMATCH" => "联机前端与后端版本不一致，请同步更新。",
            "ROOM_RACING" => "房间正在比赛中，请等本局结束后再加入。",
            "NO_GAME_SERVER" => "暂无可用的比赛服务器，本次开赛已取消，请稍后再试。",
            "RACE_SERVER_UNREACHABLE" => "比赛服务器没有响应，本次开赛已取消，请重新开始。",
            "RACE_SERVER_LOST" => "比赛服务器已断开，本局比赛已结束，房间已恢复。",
            "NOT_RACE_PARTICIPANT" => "你不在这局比赛的名单中。",
            "NICKNAME_TAKEN" => "该昵称已被使用或已在游戏中。",
            "LOGIN_REQUIRED" => "登录已失效，请重新登录后再进入多人游戏。",
            "TICKET_REQUIRED" => "游戏服务器需要入场票据，请重新进入多人游戏。",
            "TICKET_INVALID" => "入场票据无效，请重新进入多人游戏。",
            "TICKET_EXPIRED" => "入场票据已过期，请重新进入多人游戏。",
            "TICKET_REUSED" => "入场票据已被使用，请重新进入多人游戏。",
            "TICKET_WRONG_NODE" => "入场票据不属于该游戏服务器，请重新选择服务器。",
            "DATA_NODE_MISMATCH" => "游戏服务器与数据服务不匹配，请联系服务器管理员。",
            "GAME_SERVER_NOT_FOUND" => "所选游戏服务器已下线，请重新选择服务器。",
            "GAME_SERVER_FULL" => "所选游戏服务器已满，请选择其他服务器。",
            "SERVER_FULL" => "游戏服务器人数已满，请稍后再试或选择其他服务器。",
            "SERVER_BUSY" => "游戏服务器繁忙，请稍后再试或选择其他服务器。",
            "SERVER_SHUTTING_DOWN" => "游戏服务器正在关闭，请重新进入多人游戏并选择其他服务器。",
            "ROOM_LIMIT_REACHED" => "该游戏服务器的房间数量已达上限，请加入已有房间或选择其他服务器。",
            "DATA_SERVICE_UNAVAILABLE" => "数据服务暂时不可用，请稍后再试。",
            "REGISTRATION_CLOSED" => "当前服务器已关闭注册，请联系管理员。",
            "TOO_MANY_ATTEMPTS" => "尝试过于频繁，请稍后再试。",
            "ONBOARDING_REQUIRED" => "请先完成新车手注册，领取新手礼包后再进入多人游戏。",
            "ITEM_NOT_OWNED" => "装备中有未拥有或已过期的物品，请在「选择赛车」或车库中更换后再试。",
            "RATE_LIMITED" or "Connection busy" => "操作太频繁，请稍后再试。",
            "ACCOUNT_ONLINE" => "该账号已在其他地方在线，请先退出另一处登录。",
            "PROTOCOL_MISMATCH" => "游戏服务器版本与前端不一致，请选择其他服务器或联系服务器管理员。",
            "WebSocket connection failed" => "无法连接游戏服务器（可能已下线、已满、繁忙或正在关闭），请稍后再试。",
            "WebSocket connection timeout" => "连接游戏服务器超时，请稍后再试。",
            "TRACK_UNAVAILABLE" or "INVALID_TRACK" or "TRACK_NOT_ITEM" => "该赛道未开放当前玩法。",
            "ROADBLOCK_NEEDS_FIVE" => "挡人模式至少需要五名玩家。",
            "TIER_CLOSED" => "等级赛当前未开放，请查看赛季时间。",
            "TIER_LOGIN_REQUIRED" => "请先登录账号再参加等级赛。",
            "TIER_LOBBY_REQUIRED" => "请使用 P3553 资源并从多人大厅参加等级赛。",
            "TIER_MATCH_ONLY" => "等级赛由系统自动开赛，不允许修改房间。",
            "TIER_WAITING" => "请先取消等级赛匹配。",
            "TIER_KART" => "这辆车不能参加等级赛，请到车库换车。",
            "TIER_TIMEOUT" => "本轮匹配已满 3 分钟，请重新匹配。",
            "TIER_COOLDOWN" => "取消次数过多，请稍后再进行匹配。",
            "RP_CLOSED" => "本期个人 RP 赛开放时间为 12 月 24 日 06:00 至 1 月 7 日 05:59（北京时间）",
            "BRAVE_TEAMS_UNBALANCED" => "勇者模式需要红蓝两队人数相等，每队至少两人。",
            "DEATHMATCH_TEAMS_UNBALANCED" => "死斗模式需要8名玩家，红蓝两队各4人。",
            "DEATHMATCH_REQUIRED" => "该操作仅限死斗模式。",
            "DEATHMATCH_FINISH_DISABLED" => "死斗模式按撞落积分和比赛时间结算。",
            "INVALID_DEATHMATCH_TARGET" => "撞击目标已离开或无法被撞击。",
            "DEATHMATCH_POSITION_UNAVAILABLE" => "正在同步撞击位置，请稍候。",
            "DEATHMATCH_CONTACT_COOLDOWN" => "撞击仍在冷却中。",
            "INVALID_DEATHMATCH_SEQUENCE" => "复活状态已变化，正在重新同步。",
            "DEATHMATCH_NOT_FALLEN" => "车辆尚未坠落。",
            "DUO_PAIRS_REQUIRED" => "双人模式需要至少两支完整队伍，每队两人。",
            "ROTATION_CLOSED" => "当前时间未开放该模式。",
            // These have no words in the web client.
            "Request timeout" => "服务器没有响应，请稍后再试。",
            "Not connected" or "Connection closed" => Disconnected,
            "NETWORK_ERROR" => "连不上服务器，请检查网络",
            "INVALID_CHAT" => "这条消息不能发送。",
            _ => code,
        };

        static string Banned(JObject body)
        {
            string reason = ((string)body?["reason"])?.Trim(), why = string.IsNullOrEmpty(reason) ? "" : $"（原因：{reason}）";
            double until = (double?)body?["until"] ?? 0;
            if (until <= 0) return why == "" ? "账号已被封禁。" : "账号已被封禁" + why;
            var end = DateTimeOffset.FromUnixTimeMilliseconds((long)(Math.Ceiling(until / 60000) * 60000)).ToOffset(TimeSpan.FromHours(8));
            return end.Year >= 2099 ? "账号已被永久封禁" + why : $"账号已被封禁，解封时间：{end:yyyy-MM-dd HH:mm}{why}";
        }

        static string Cheated(string check)
        {
            string label = check switch
            {
                "TELEPORT" => "坐标瞬移", "SPEED" => "移动速度异常", "CLOCK" => "游戏时钟加速", "PROGRESS" => "赛道进度异常", "LAP" => "圈数异常",
                "FINISH_TIME" => "完赛时间异常", "FINISH_EARLY" => "未跑完赛道就完赛", "CUBE_RATE" => "道具箱拾取过快", _ => "数据异常",
            };
            return $"服务器检测到异常操作（{label}），你已被移出比赛并断开联机。如有疑问请联系管理员。";
        }
    }
}
