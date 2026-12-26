using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.EventSystems;

namespace KartClient
{
    /// <summary>What changes in the account while one plays: a login that ended, a higher level, lent things that ran out.</summary>
    public sealed partial class Server
    {
        // What the shop sells is worn only while it is owned (the web client's ownership.ts).
        static readonly HashSet<int> sold = new() { 1, 2, 3, 4, 8, 9, 11, 12, 16, 18, 20, 21, 23, 26, 27, 31, 32, 52, 58, 61, 70, 71 };
        static readonly int[] starters = { 2, 3 }, starterColors = { 6, 4, 5, 7 };

        Account me;

        /// <summary>Why the server ended the login, until the player was told.</summary>
        public string Ended { get; set; }
        /// <summary>The same player has a higher level than before.</summary>
        public event Action<Progress> Raised;
        /// <summary>The room the player has chosen, 0 before the profile is read.</summary>
        public int Room => (int?)profile?["myRoom"]?["environmentId"] ?? 0;

        void Compare(Account before)
        {
            if (before != null && me != null && before.account.username == me.account.username && me.progress.level > before.progress.level) Raised?.Invoke(me.progress);
        }

        public bool RunOut(long now) => Owned.Any(item => item.expiresAt > 0 && item.expiresAt <= now);

        /// <summary>Takes off what is no longer owned; kart, driver and colours change to the starter's. The answer tells whether kart or driver did.</summary>
        public async Awaitable<bool> TakeOff(long now)
        {
            bool Has(int category, int item, string system = null) => Owned.Any(own => own.category == category && own.itemId == item && (system == null || own.systemKey == system) && (own.expiresAt == 0 || own.expiresAt > now));
            int Starter(int category, int[] all, int usual) =>
                Owned.FirstOrDefault(own => own.category == category && own.source == "starter" && all.Contains(own.itemId))?.itemId ?? all.Append(usual).First(item => item == usual || Has(category, item));
            if (profile?["equipment"] is not JObject equipment) return false;
            var gone = Equipped.Where(slot => sold.Contains(slot.Key) && (slot.Value != 0 || slot.Key == KartSlot) && !Has(slot.Key, slot.Value, slot.Value == 0 ? (string)equipment["systemKart"] : null)).Select(slot => slot.Key).ToArray();
            if (gone.Length == 0) return false;
            foreach (int slot in gone)
                equipment["itemIds"][slot.ToString()] = slot switch { 1 => Starter(1, starters, 2), 2 or 70 => Starter(slot, starterColors, 4), _ => 0 };
            if (gone.Contains(KartSlot))
            {
                equipment["kartSerial"] = equipment["exceedType"] = 0;
                equipment["systemKart"] = "practiceKart";
                equipment.Remove("systemKartVariant");
            }
            string text = profile.ToString(Formatting.None);
            ReadProfile(text);
            await Ask("/api/account/profile", text, "PUT");
            return gone.Contains(KartSlot) || gone.Contains(1);
        }
    }

    sealed partial class DesktopPages
    {
        /// <summary>Once a minute: what was lent and has run out is taken off, whatever page is open.</summary>
        async Awaitable LookAfter()
        {
            if (!server.RunOut(SeasonNow)) return;
            await Arrive();
            bool other = await server.TakeOff(SeasonNow);
            Renew();
            if (!other) return;
            Tell("部分装备已到期，已换回默认装备。", 5);
            if (page && page.gameObject.activeInHierarchy) await menus.Dress();  // a race goes on with what it has
        }

        private protected override void Risen(Progress now)
        {
            Higher(now, text => Tell(text, 5));
            Renew();
        }

        /// <summary>The login does not count any more. The page stays darkened behind the message until the player has logged in again.</summary>
        async void TellEnded()
        {
            if (page.Find("Ended") || dialog && dialog.Find("Ended")) return;
            CloseMenu();
            desk.AtHome = false;  // Enter belongs to the message
            if (EventSystem.current) EventSystem.current.SetSelectedGameObject(null);
            ShowLanguages();
            bool replaced = server.Ended == "SESSION_REPLACED";
            // Within an open window, so that the keys are this one's.
            var window = WebUi.Box("Ended", dialog ? dialog : page, 0, 0, 1600, 900);
            if (!dialog) dialog = window;
            WebUi.Fill(window, 0, 0, 1600, 900, new Color(0, 0, 0, 0.45f), true);
            await Asked(window, "账号", replaced ? "您的账号已在其他地方登录，这里的登录已失效。如果不是您本人操作，请尽快修改密码。" : "登录已失效，请重新登录。", "重新登录");
            server.Ended = null;
            // The announcement stands before the login once more.
            if (dialog is { } open && open.name == "活动公告")
            {
                UnityEngine.Object.Destroy(window.gameObject);
                while (open) await Awaitable.NextFrameAsync();
            }
            else Shut();
            LoginOver();
        }
    }
}
