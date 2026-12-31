using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.Networking;

namespace KartClient
{
#pragma warning disable 0649  // filled in from server JSON
    [Serializable] public class AccountInfo { public string username, nickname; public bool admin; public long createdAt; }
    [Serializable] public class Progress { public int level, maxLevel; public long exp, levelExp, nextLevelExp; public string glove, gloveName; }
    [Serializable] public class Wallet { public long coupon, lucci, koin; }
    [Serializable] public class RaceStats { public int races, wins, podiums, points; }
    [Serializable] public class Account { public AccountInfo account; public Progress progress; public Wallet wallet; public Batteries batteries; public RaceStats stats; public bool onboarded; }
    [Serializable] public class OwnedItem { public int category, itemId, quantity; public string systemKey, source; public long expiresAt; }
    [Serializable] public class Offer
    {
        public string offerId, currency, discountLabel, source;
        public long price, originalPrice, minExp;
        public int days, count, buyLimit, discountPercent;
        public bool limited;
        public string Term => days > 0 ? $"{days} 天" : count > 1 ? $"{count} 个" : "永久";
    }
    [Serializable] public class ShopItem
    {
        public int category, itemId;
        public string kind, name, desc, internalId, displayOfferId, shopCategory, shopSubCategory;
        public string[] shopSubCategories, marks, recommend;
        public bool isAdditional;
        public int engineGrade, kartType;
        public Offer[] offers;
        public string Key => $"{category}:{itemId}";
        public Offer Shown => offers.FirstOrDefault(offer => offer.offerId == displayOfferId) ?? offers.FirstOrDefault();
    }
    [Serializable] public class ShopSubTab { public string id, name; public string[] cardItems; }
    [Serializable] public class ShopTab { public string id, name, allSubTab, defaultSubTab; public string[] cardItems; public ShopSubTab[] subTabs; }
    [Serializable] public class ShopCatalog { public string version; public ShopTab[] shopTabs; public ShopItem[] items; }
    [Serializable] public class FreeCoupon { public bool enabled; public long coupon, lucci, koin; }
    [Serializable] public class RunKart { public int itemId; public string systemKey, name; }
    /// <summary>A finished practice run as the web client hands it in: standard speed (7), solo boosters (0).</summary>
    [Serializable] public class Run { public string trackId, requestId, mode = "practice"; public int elapsedMs, speed = 7, booster, crashCount, boosterCount; public RunKart kart; }
    [Serializable] public class GoalReward { public string type, name; public long value; public int category, itemId, count, days; }
    [Serializable] public class GoalStage { public int stage, count; public long requirement, value; public bool cleared, claimed; public GoalReward[] rewards; }
    [Serializable] public class Goal { public int index, current; public string title, type; public bool hidden; public GoalStage[] stages; }
    [Serializable] public class Goals { public Goal[] goals; public Duel duel; public Duel[] duels; public Account summary; }
    [Serializable] public class SettledRace { public long exp, lucci; public bool newRecord, capped, modeNewRecord, topTen; public int modeBestMs, rank; public ContestScore contest; public Account summary; }
#pragma warning restore 0649

    /// <summary>A refusal by the server (its stable code) or a failure to reach it.</summary>
    public sealed class ServerException : Exception
    {
        public readonly string Code;
        /// <summary>The outcome is unknown or passing; the same request may be repeated.</summary>
        public readonly bool Retry;
        /// <summary>Of a ban: its end in milliseconds since 1970 (0 when it is not told) and what it is for.</summary>
        public long Until { get; internal set; }
        public string Reason { get; internal set; }
        public ServerException(string code, bool retry = false) : base(Text(code)) { Code = code; Retry = retry; }

        public bool EndsLogin => Code is "LOGIN_REQUIRED" or "SESSION_REPLACED";

        static string Text(string code) => code switch
        {
            "NETWORK_ERROR" => "连不上服务器，请检查网络",
            "INVALID_RESPONSE" => "服务器的版本和这个客户端不符",
            "INVALID_CREDENTIALS" => "账号名或密码不对",
            "INVALID_ACCOUNT_FIELDS" => "账号名 3–24 位字母数字，昵称最多 16 字，密码至少 8 位",
            "USERNAME_TAKEN" => "账号名已被使用",
            "NICKNAME_TAKEN" => "昵称已被使用",
            "REGISTRATION_CLOSED" => "服务器没有开放注册",
            "INVALID_INVITE" => "邀请码不对，或这个服务器注册需要邀请码",
            "ACCOUNT_ONLINE" => "这个账号正在别处游戏",
            "ACCOUNT_IN_USE" => "请先退出联机模式，并确认家园内没有访客",
            "ACCOUNT_PROTECTED" => "此账号受保护，无法自行删除",
            "ACCOUNT_LINKED" => "请先处理车队、情侣关系及待领取的礼物",
            "INVALID_CONFIRMATION" => "请重新确认删除",
            "KART_PROTECTED" => "基础、装备、展示、锁定或探险中的车辆无法删除",
            "GARAGE_CHANGED" => "仓库已变化，请重新打开仓库",
            "ACCOUNT_BANNED" => "账号已被封禁",
            "LOGIN_REQUIRED" => "登录已失效，请重新登录",
            "SESSION_REPLACED" => "这个账号在别处登录了，请重新登录",
            "TOO_MANY_ATTEMPTS" => "操作太频繁，请稍后再试",
            "INSUFFICIENT_FUNDS" => "余额不足",
            "ALREADY_OWNED" => "已经永久拥有",
            "EXP_REQUIRED" => "经验不足，暂时不能购买",
            "VEHICLE_DISABLED" => "这辆车已关闭",
            "OFFER_NOT_FOUND" or "PRICE_CHANGED" => "商品或价格有变化，请重新打开商城",
            "QUANTITY_LIMIT" => "数量已达上限",
            "SHOP_CLAIM_CLOSED" => "领取已关闭",
            "FAVORITES_FULL" => "最多收藏 50 条赛道",
            "BALANCE_LIMIT" => "余额已达上限",
            "ITEM_NOT_OWNED" => "有装备已过期或不再拥有",
            "INVALID_TRACK" => "该赛道没有计时赛记录。",
            "INVALID_SPEED_MODE" => "速度或加速模式无效。",
            "NO_RANKED_ENTRY" => "本局没有排位入场记录，成绩不计入排名。",
            "INVALID_REPLAY" => "录像无效，未能上传。",
            "REPLAY_NOT_FOUND" => "该纪录没有可观看的录像。",
            "DUEL_NOT_ACTIVE" => "赛道对决期间已结束。",
            "INVALID_DUEL" => "赛道对决无效。",
            "DUEL_STAGE_LOCKED" => "在上一阶段胜利时开放。",
            "DATA_SERVICE_UNAVAILABLE" or "INTERNAL_ERROR" => "服务器暂时出错，请稍后再试",
            _ => $"操作失败（{code}）",
        };
    }

    /// <summary>The KartSim data service (server-go): the account, the shop and the inventory. The server decides everything.</summary>
    public sealed partial class Server
    {
        /// <summary>The one server this client plays on. Passwords travel to it, so it has to be https, but for one at home.</summary>
        public const string Home = KartBase.Home.Address;
        /// <summary>Where the login is kept; the development test keeps its own elsewhere.</summary>
        internal static string Place = "server";
        static string AddressKey => Place + ".address";
        static string TokenKey => Place + ".token";
        public const int KartSlot = 3;

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        /// <summary>The tests name a server of their own and never come to the players' one.</summary>
        static string Here => Place == "server" ? Home : PlayerPrefs.GetString(AddressKey, "http://127.0.0.1:1");
#else
        static string Here => Home;
#endif

        /// <summary>A login is only for the server that gave it.</summary>
        string token = PlayerPrefs.GetString(AddressKey, "") == Here ? PlayerPrefs.GetString(TokenKey, "") : "";

        public string Address { get; private set; } = Here;
        public Account Me { get => me; private set { var before = me; me = value; if (me?.account != null) Records.BelongTo(me.account); Compare(before); } }
        public ShopCatalog Catalog { get; private set; }
        public Dictionary<string, ShopItem> Items { get; private set; } = new();
        public List<OwnedItem> Owned { get; private set; } = new();
        /// <summary>What is worn, by category. The rest of the profile is only passed on.</summary>
        public Dictionary<int, int> Equipped { get; private set; } = new();
        /// <summary>The same as it is seen on the driver and the kart, with what the garage put on that.</summary>
        public Dictionary<int, int> Seen { get; private set; } = new();
        JObject profile;

        public bool LoggedIn => Me != null;
        public bool HasToken => token != "";
        /// <summary>For the lobby (Online/LobbyClient.cs).</summary>
        internal string Token => token;
        /// <summary>What is worn, as a room wants it. After LoadOwned.</summary>
        public RoomEquipment Worn => profile == null ? null : Equipment.Of(profile);

        [Serializable] class Credentials { public string token; }
        [Serializable] class Failure { public string error, reason; public long until; }
        [Serializable] class AuthConfig { public bool loginRequired; public string registration; }
        [Serializable] class Inventory { public OwnedItem[] items; }
        [Serializable] class Bought { public Wallet wallet; }
        [Serializable] class StarterBody { public int character, paint, dye; }
        [Serializable] class PurchaseBody { public string offerId, requestId, expectedCurrency; public long expectedPrice; }
        [Serializable] class RequestBody { public string requestId; }
        [Serializable] class ClaimBody { public string requestId, trackId; public int set, stage; }

        /// <summary>With a `tag` it is only asked what has changed since the answer that had it: then nothing comes back.</summary>
        async Awaitable<string> Ask(string path, object body = null, string method = null, string[] tag = null)
        {
            method ??= body == null ? "GET" : "POST";
            using var request = new UnityWebRequest(Address + path, method) { downloadHandler = new DownloadHandlerBuffer(), timeout = 15, redirectLimit = 0 };
            if (body != null)
            {
                request.uploadHandler = new UploadHandlerRaw(Encoding.UTF8.GetBytes(body as string ?? JsonConvert.SerializeObject(body)));
                request.SetRequestHeader("Content-Type", "application/json");
            }
            if (token != "") request.SetRequestHeader("Authorization", "Bearer " + token);
            if (tag?[0] != null) request.SetRequestHeader("If-None-Match", tag[0]);
            await request.SendWebRequest();
            string text = request.downloadHandler.text ?? "";
            if (tag != null) tag[0] = request.GetResponseHeader("ETag") ?? tag[0];
            if (request.result == UnityWebRequest.Result.Success) return text;
            if (request.responseCode == 0) throw new ServerException("NETWORK_ERROR", true);
            var told = Read<Failure>(text, false);
            string code = told?.error;
            if (string.IsNullOrEmpty(code)) code = request.responseCode == 401 ? "LOGIN_REQUIRED" : request.responseCode >= 500 ? "DATA_SERVICE_UNAVAILABLE" : "INVALID_RESPONSE";
            var refused = new ServerException(code, request.responseCode is 429 or >= 500) { Until = told?.until ?? 0, Reason = told?.reason };
            if (refused.EndsLogin && token != "") { Forget(); Ended = code; }
            throw refused;
        }

        // For example the service sends expiresAt: null for a permanent item. The game uses zero.
        static readonly JsonSerializerSettings responses = new() { NullValueHandling = NullValueHandling.Ignore };

        static T Read<T>(string text, bool required = true) where T : class
        {
            try { if (JsonConvert.DeserializeObject<T>(text, responses) is { } value) return value; }
            catch (Exception error) when (error is ArgumentException or JsonException) { }
            return required ? throw new ServerException("INVALID_RESPONSE", true) : null;
        }

        /// <summary>What is owned stays until the next login: the page behind the news that this one has ended still shows it.</summary>
        void Forget()
        {
            token = "";
            Me = null;
            PlayerPrefs.DeleteKey(TokenKey);
            PlayerPrefs.Save();
        }

        void Empty()
        {
            Owned.Clear(); Equipped.Clear();
            Seen = new();
        }

        /// <summary>Logs in, or first registers when there is a nickname. `entered` comes before the account is read.</summary>
        public async Awaitable Enter(string username, string password, string nickname = null, string invite = null, Action entered = null)
        {
            token = "";
            if (!Read<AuthConfig>(await Ask("/multiplayer/auth/config")).loginRequired) throw new ServerException("INVALID_RESPONSE");
            var fields = new JObject { ["username"] = username, ["password"] = password };
            if (nickname != null) fields["nickname"] = nickname;
            if (!string.IsNullOrEmpty(invite)) fields["invite"] = invite;
            string answer = await Ask("/multiplayer/auth/" + (nickname == null ? "login" : "register"), fields.ToString(Formatting.None));
            token = Read<Credentials>(answer).token ?? "";
            if (token == "") throw new ServerException("INVALID_RESPONSE");
            Empty();
            PlayerPrefs.SetString(AddressKey, Address);
            PlayerPrefs.SetString(TokenKey, token);
            PlayerPrefs.Save();
            entered?.Invoke();
            await Refresh();
        }

        public async Awaitable Refresh()
        {
            var me = Read<Account>(await Ask("/api/account"));
            Me = me;
        }

        public async Awaitable Leave()
        {
            try { await Ask("/multiplayer/auth/logout", "{}"); }
            catch (ServerException) { }  // the token is dropped here in any case
            Forget();
            Empty();
        }

        public async Awaitable TakeStarter(int character, int paint, int dye) =>
            Me = Read<Account>(await Ask("/api/account/starter", new StarterBody { character = character, paint = paint, dye = dye }));

        public async Awaitable LoadCatalog()
        {
            if (Catalog == null) await FreshCatalog();
        }

        public async Awaitable LoadOwned()
        {
            var items = Read<Inventory>(await Ask("/api/inventory")).items;
            string text = await Ask("/api/account/profile");
            Owned = items?.ToList() ?? new();
            ReadProfile(text);
        }

        // Favourite tracks are kept in the profile under the web client's own numbers.
        const int MostFavorites = 50, MostItems = 100;

        public int FavoriteTracks => (profile?["favoriteTracks"] as JArray)?.Count ?? 0;

        public bool IsFavorite(TrackEntry track) => track.favoriteTheme >= 0 && (profile?["favoriteTracks"] as JArray)?.Any(entry => Same(entry, track)) == true;
        static bool Same(JToken entry, TrackEntry track) => (long?)entry["themeId"] == track.favoriteTheme && (long?)entry["trackId"] == track.favoriteTrack;

        public async Awaitable Favorite(TrackEntry track, bool on)
        {
            await Favorite("favoriteTracks", entry => Same(entry, track), on ? new JObject { ["themeId"] = track.favoriteTheme, ["trackId"] = track.favoriteTrack } : null, MostFavorites);
        }

        public bool IsFavorite(OwnedItem item) => (profile?["favoriteItems"] as JArray)?.Any(entry => Same(entry, item)) == true;
        static bool Same(JToken entry, OwnedItem item) =>
            (int?)entry["category"] == item.category && (int?)entry["itemId"] == item.itemId && (item.itemId != 0 || (string)entry["systemKart"] == item.systemKey);

        public async Awaitable Favorite(OwnedItem item, bool on)
        {
            var entry = new JObject { ["category"] = item.category, ["itemId"] = item.itemId, ["serial"] = 0 };
            if (item.itemId == 0) entry["systemKart"] = item.systemKey;
            await Favorite("favoriteItems", other => Same(other, item), on ? entry : null, MostItems);
        }

        async Awaitable Favorite(string list, Func<JToken, bool> same, JObject added, int most)
        {
            ReadProfile(await Ask("/api/account/profile"));
            var changed = (JObject)profile.DeepClone();
            var kept = new JArray((changed[list] as JArray ?? new JArray()).Where(entry => !same(entry)));
            if (added != null && kept.Count >= most) throw new ServerException("FAVORITES_FULL");
            if (added != null) kept.Add(added);
            changed[list] = kept;
            string text = changed.ToString(Formatting.None);
            await Ask("/api/account/profile", text, "PUT");
            ReadProfile(text);
        }

        public OwnedItem Own(int category, int itemId) => Owned.Find(item => item.category == category && item.itemId == itemId);

        /// <summary>Repeating a purchase with the same requestId never charges twice.</summary>
        public async Awaitable<Purchase> Buy(Offer offer, string requestId)
        {
            var bought = Read<Purchase>(await Ask("/api/shop/purchase", new PurchaseBody
                { offerId = offer.offerId, requestId = requestId, expectedPrice = offer.price, expectedCurrency = offer.currency }));
            (Me.wallet, Me.batteries) = (bought.wallet, bought.batteries);
            return bought;
        }

        public async Awaitable<FreeCoupon> FreeCoupons() => Read<FreeCoupon>(await Ask("/api/shop/free-coupon"));
        public async Awaitable ClaimFreeCoupons(string requestId) =>
            Me.wallet = Read<Bought>(await Ask("/api/shop/free-coupon/claim", new RequestBody { requestId = requestId })).wallet;

        public async Awaitable<SettledRace> Settle(Run run)
        {
            var settled = Read<SettledRace>(await Ask("/api/timeattack/settle", run));
            if (settled.summary?.account != null) Me = settled.summary;
            return settled;
        }

        /// <summary>The tracks with a 赛道对决 now, as far as the server was asked for goals.</summary>
        public string[] DuelTracks => Duels.Select(duel => duel.trackId).ToArray();

        /// <summary>The practice goals of a track.</summary>
        public async Awaitable<Goal[]> GoalsOf(string trackId)
        {
            var found = Read<Goals>(await Ask("/api/timeattack/missions?trackId=" + UnityWebRequest.EscapeURL(trackId)));
            Keep(found);
            return found.goals ?? Array.Empty<Goal>();
        }

        public async Awaitable<Goal[]> ClaimGoal(string trackId, int set, int stage, string requestId)
        {
            var claimed = Read<Goals>(await Ask("/api/timeattack/goals/claim", new ClaimBody { trackId = trackId, set = set, stage = stage, requestId = requestId }));
            if (claimed.summary?.account != null) Me = claimed.summary;
            return claimed.goals ?? Array.Empty<Goal>();
        }

        // Everything in the profile that this client does not know stays as the web client left it.
        void ReadProfile(string text)
        {
            JObject found;
            try
            {
                // Texts that look like dates stay texts.
                using var reader = new JsonTextReader(new System.IO.StringReader(text)) { DateParseHandling = DateParseHandling.None };
                found = JObject.Load(reader);
            }
            catch (JsonException) { throw new ServerException("INVALID_RESPONSE"); }
            if (found["equipment"]?["itemIds"] is not JObject worn) throw new ServerException("INVALID_RESPONSE");
            received = text;
            if (Changing) Write(found);
            Equipped = worn.Properties().ToDictionary(slot => int.Parse(slot.Name), slot => (int)slot.Value);
            (profile, Seen) = (found, Equipment.Seen(found));
        }

        public async Awaitable Equip(int category, int itemId, string systemKey = null)
        {
            if (category == KartSlot)
            {
                await Garage.Open();
                await Equip(new Dictionary<int, OwnedItem> { [KartSlot] = new() { category = KartSlot, itemId = itemId, systemKey = systemKey } });
                return;
            }
            ReadProfile(await Ask("/api/account/profile"));  // another device may have changed it
            if (!Equipped.ContainsKey(category)) throw new ServerException("INVALID_EQUIPMENT");
            profile["equipment"]["itemIds"][category.ToString()] = itemId;
            string text = profile.ToString(Formatting.None);
            await Ask("/api/account/profile", text, "PUT");
            ReadProfile(text);
        }
    }
}
