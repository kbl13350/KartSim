using System;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    public partial class OnlinePages
    {
        /// <summary>The pages lie over somebody else's picture: no bar, no ground of their own.</summary>
        internal bool Abroad;
        internal void OpenThings() => OpenInventory();
        internal virtual void DropThings() => Abroad = false;
        internal RoomEquipment Wears => server.Worn;
#if UNITY_EDITOR || DEVELOPMENT_BUILD
        /// <summary>Buys the dearest thing of a category that the coins are enough for and puts it on.</summary>
        internal async Awaitable<string> DevNew(int category)
        {
            var (item, offer) = server.Catalog.items.Where(item => item.category == category && item.offers != null && server.Own(category, item.itemId) == null)
                .SelectMany(item => item.offers.Select(offer => (item, offer))).Where(one => one.offer.currency == "lucci" && one.offer.price > 0 && one.offer.price <= server.Me.wallet.lucci)
                .OrderByDescending(one => one.offer.price).First();
            await server.Buy(offer, Guid.NewGuid().ToString());
            await server.Equip(category, item.itemId);
            return $"{item.name} for {offer.price}";
        }
#endif
    }

    sealed partial class City
    {
        /// <summary>One's things over the city, to change the kart and the clothes on the spot (city-session.ts openGarage).</summary>
        internal async void Garage()
        {
            if (window is not (null or "menu")) return;
            if (!Seated || kartOf != Me) { Open(null); Notice("坐回自己的车里才能打开车库。"); return; }
            Open("garage");
            var pages = game.Online;
            (pages.Abroad, game.Instead) = (true, LeaveGarage);
            game.Camera.cullingMask = ~(1 << KartStage.Layer);
            try
            {
                if (hud.Menus.Dress != null) await hud.Menus.Dress();
                if (!closed) pages.OpenThings();
            }
            catch (Exception error) { Debug.LogWarning($"garage: {error}"); if (!closed) { Notice($"车库打开失败：{Lobby.Tell(error)}"); EndGarage(); } }
        }

        void EndGarage()
        {
            CloseGarage();
            Shut("garage");
            radio.Resume();
        }

        /// <summary>The pages give the picture back, also when the city ends while they are open.</summary>
        void CloseGarage()
        {
            if (!Has("garage")) return;
            game.Online.DropThings();
            game.Instead = null;
            game.HideKart();
            game.Camera.cullingMask = ~0;
            hud.Menus.Hide();
        }

        async void LeaveGarage()
        {
            EndGarage();
            var now = game.Online.Wears;
            if (now == null || Equipment.Json(now).ToString() == Equipment.Json(worn).ToString()) return;
            try
            {
                await link.Ask("city-equipment", new JObject { ["equipment"] = Equipment.Json(now) });
                if (closed) return;
                worn = now;
                walker?.Dispose();
                walker = null;
                if (Seated && kartOf == Me) { var pose = KartPose; await Mount(worn); if (closed) return; Teleport(pose); }
                Notice("已换上新的装备");
            }
            catch (Exception error) when (error is LobbyException or IOException or InvalidDataException) { Debug.LogWarning($"garage: {error}"); if (!closed) Notice($"换装失败：{Lobby.Tell(error)}"); }
        }
    }
}
