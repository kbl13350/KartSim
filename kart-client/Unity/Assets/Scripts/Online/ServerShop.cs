using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.Networking;

namespace KartClient
{
#pragma warning disable 0649  // filled in by JsonUtility
    /// <summary>The paid and the free part of the coupons ("batteries"); the free ones may end at a time.</summary>
    [Serializable] public class Batteries { public long paid, activity, expiring, expiresAt; }
    [Serializable] public class Purchase { public Wallet wallet; public Batteries batteries; public OwnedItem item; }
    [Serializable] public class FreeCouponClaim { public Wallet wallet, granted; public Batteries batteries; public bool duplicate; }
    [Serializable] public class Gift
    {
        public long id, price, createdAt, resolvedAt;
        public string sender, recipient, message, name, offerId, state;
        public int category, itemId, count, days;
    }
    [Serializable] public class GiftBox { public Gift[] incoming, history; public int total, page; }
#pragma warning restore 0649

    /// <summary>What only the desktop's shop asks for: gifts, batteries, the catalog anew.</summary>
    public sealed partial class Server
    {
        [Serializable] class GiftBody { public string recipient, message, offerId, requestId; public long expectedPrice; }
        [Serializable] class GiftSent { public Gift gift; public Account summary; }
        [Serializable] class GiftAction { public long id; public string action; }
        [Serializable] class Friend { public string nickname; }
        [Serializable] class Friends { public Friend[] friends; }

        [Serializable] class VehicleSettings { public string[] disabledVehicleIds; }

        readonly string[] catalogTag = { null };
        HashSet<string> withdrawn = new();

        /// <summary>Whether it may be shown for sale: single vehicles are withdrawn at times.</summary>
        public bool Offered(ShopItem item) => item.category != KartSlot || !withdrawn.Contains($"catalog:{KartSlot}:{item.itemId}");

        /// <summary>Which vehicles are withdrawn now; without an answer it stays as it was.</summary>
        public async Awaitable LoadVehicles()
        {
            using var request = UnityWebRequest.Get(Address + "/api/vehicle-settings");
            request.timeout = 3;
            await request.SendWebRequest();
            if (request.result == UnityWebRequest.Result.Success && Read<VehicleSettings>(request.downloadHandler.text, false)?.disabledVehicleIds is { } ids)
                withdrawn = ids.Select(id => id.ToLowerInvariant()).ToHashSet();
        }

        /// <summary>The catalog as the server has it now; the same object while nothing in it changed.</summary>
        public async Awaitable<ShopCatalog> FreshCatalog()
        {
            if (Catalog == null) catalogTag[0] = null;
            string text = await Ask("/api/shop/catalog", tag: catalogTag);
            if (text == "") return Catalog;
            var catalog = Read<ShopCatalog>(text);
            if (Catalog != null && Catalog.version == catalog.version) return Catalog;
            Items = catalog.items.ToDictionary(item => item.Key);
            return Catalog = catalog;
        }

        public async Awaitable<FreeCouponClaim> TakeFreeCoupons(string requestId)
        {
            var claim = Read<FreeCouponClaim>(await Ask("/api/shop/free-coupon/claim", new RequestBody { requestId = requestId }));
            (Me.wallet, Me.batteries) = (claim.wallet, claim.batteries);
            return claim;
        }

        public async Awaitable<GiftBox> Gifts(int page) => Read<GiftBox>(await Ask($"/api/shop/gifts?page={page}"));

        public async Awaitable<Gift> SendGift(Offer offer, string recipient, string message, string requestId)
        {
            var sent = Read<GiftSent>(await Ask("/api/shop/gifts/send", new GiftBody
                { recipient = recipient, message = message, offerId = offer.offerId, expectedPrice = offer.price, requestId = requestId }));
            if (sent.summary?.account != null) Me = sent.summary;
            return sent.gift;
        }

        /// <summary>`action`: receive, drop or hide.</summary>
        public async Awaitable Resolve(Gift gift, string action) => await Ask("/api/shop/gifts/resolve", new GiftAction { id = gift.id, action = action });

        public async Awaitable<string[]> FriendNames() =>
            (Read<Friends>(await Ask("/api/messenger/state")).friends ?? Array.Empty<Friend>()).Select(friend => friend.nickname).ToArray();

        /// <summary>The reminder of gifts that wait ("有2份礼物等待接收。|点击查看礼物箱。"), or null.</summary>
        public async Awaitable<string> GiftNotice() =>
            (Read<Notices>(await Ask("/api/notices")).notices ?? Array.Empty<Notice>()).FirstOrDefault(notice => notice.kind == "giftBox")?.message;
    }
}
