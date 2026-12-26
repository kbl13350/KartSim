using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// The web client's pages on a computer, at their places on its stage of 1600 x 900. What only the web client has yet
    /// keeps its entry and tells so.
    /// </summary>
    sealed partial class DesktopPages : OnlinePages
    {
        const int Slate = 0x555a64, Navy = 0x2a3750;
        readonly DesktopMenus desk;
        /// <summary>The page to come back to when a window is closed: lobby, single, timeattack or ready.</summary>
        string view = "lobby";
        RaceEntry race;
        int best;
        TrackEntry picked;
        RectTransform tip;
        /// <summary>The bar's place the page belongs to: single, shop, garage or none.</summary>
        string within;

        public DesktopPages(Menus menus, Action home) : base(menus, home)
        {
            desk = (DesktopMenus)menus;
            menus.Safe.gameObject.AddComponent<LastUsed>();
            (desk.Starting, desk.Broken) = (Starting, Broken);
            // The track that was picked is loaded when the race starts, as on the web.
            menus.StartRace = () =>
            {
                if (desk.ToRace || Writing) return;
                if (dueling) { StartDuel(); return; }
                var track = chance != null ? DrawTrack() : Picked;
                if (track == null || Content.Track(track.id) == null) { Tell("这条赛道还没有开放"); return; }
                view = "ready";
                desk.ToRace = true;
                tipsOpen = false;
                menus.RaceOn(track);
            };
        }

        /// <summary>Who has not chosen a driver yet stands in the lobby in what the page for that begins with.</summary>
        public override Outfit Outfit => trial ?? (server.Me?.onboarded == false ? First : Dressed);
        /// <summary>The web client's shop does not tell what it fetches to be tried on.</summary>
        public override void Notice(string text) { if (within != "shop" || !text.StartsWith("正在下载")) base.Notice(text); }

        // ---- the frame of the pages

        /// <summary>What Escape does while a window is open; without it the window shuts.</summary>
        Action closing;
        bool behindAtHome;
        /// <summary>The window leaves the keys F6 to F8 to the page, as few of the web client's do.</summary>
        bool loose;
        internal override bool SoundKeys => server.LoggedIn && within != "shop" && !menu && !giftBox && (!dialog || loose);

        RectTransform Open(Action back, string active = null, bool backdrop = true, bool money = false)
        {
            if (behind) ForgetHome();
            if (within == "garage" && trial != null) { trial = null; Redress(); }
            dialog = tip = null;
            SoundMix.Take();
            page = desk.Open(() =>
            {
                if (!server.LoggedIn || HomeKeys.Has(menu ? menu : dialog)) return;
                if (giftBox) leaveGifts();
                else if (dialog) (escape ?? closing ?? Shut)();
                else back?.Invoke();
            });
            (within, behind) = (active, null);
            HomeRoom.Kept = active is "single" or "shop";
            if (backdrop) SeasonArt.Draw(page);
            else if (!Abroad) WebUi.Fill(page, 0, 0, 1600, 834, Color.black).raycastTarget = true;
            if (!Abroad) Bar();
            (before, placed) = (placed, null);
            if (money) Purse();
            if (toast) toast.SetAsLastSibling();
            return page;
        }

        void Go(string where) { view = where; trial = null; home(); }

        /// <summary>A window over the page; the page stays as it is.</summary>
        RectTransform Over()
        {
            if (dialog) UnityEngine.Object.Destroy(dialog.gameObject); else (behindAtHome, desk.AtHome) = (desk.AtHome, false);
            (closing, loose) = (null, false);
            dialog = WebUi.Box("Dialog", page, 0, 0, 1600, 900);
            Heard.Of(dialog, false, within != "shop");
            if (toast) toast.SetAsLastSibling();
            return dialog;
        }

        RectTransform OpenWindow(Action close) { var over = Over(); closing = close; return over; }

        void Shut()
        {
            if (!dialog) return;
            UnityEngine.Object.Destroy(dialog.gameObject);
            dialog = null;
            desk.AtHome = behindAtHome;
        }

        // ---- login: Online/DesktopEntry.cs

        private protected override void ShowTitle()
        {
            house?.Leave();
            house = null;
            if (server.Ended != null && page is not null)
            {
                if (!page || !page.gameObject.activeInHierarchy)  // after a race
                {
                    dialog = null;
                    page = desk.Open(null);
                    WebUi.Draw(page, SeasonArt.Backdrop, 0, 0, 1600, 900, false);
                }
                else if (startup && !startLanguages) startLanguages = LanguageBox(startup.Stage);
                TellEnded();
                return;
            }
            server.Ended = null;
            Mute();
            ForgetHome();
            behind = null;
            page = desk.Open(null);
            Start();
            startup.Reach("正在连接账号服务，请完成登录", 40);
            if (!Premiere(Gate)) Gate();
        }

        // ---- lobby

        private protected override void StartScreen(RectTransform screen, RaceEntry race, int best)
        {
            (this.race, this.best, trial) = (race, best, null);
            desk.ForgetReward();
            desk.ToRace = false;
            if (multi) { ShowRooms(); Follow(); return; }
            if (house != null) { house.Show(); Started(); Follow(); return; }
            Music.Ready();
            if (view == "single") ShowSingle();
            else if (view == "timeattack") ShowTimeAttack();
            else if (view == "replays") ShowReplays();
            else if (view == "license") ShowLicense();
            else if (view == "story") ShowStory();
            else if (view == "ready") ShowReady();
            else ShowLobby();
            // F5 starts the practice race from all of these pages, but not from a window over them.
            if (dialog) behindAtHome = true; else desk.AtHome = true;
            Started();
            Follow();
        }

        // ---- small parts

        /// <summary>Tells when the mouse is on something; clicks and the wheel go on to what is below.</summary>
        sealed class Hover : MonoBehaviour, ILit, IPointerEnterHandler, IPointerExitHandler
        {
            public Action<bool> over;
            bool on;
            public void Light(int? state) => over(state is { } wanted ? wanted > 0 : on);
            public void OnPointerEnter(PointerEventData _) => over(on = true);
            public void OnPointerExit(PointerEventData _) => over(on = false);
        }

        void Hide() { if (tip) UnityEngine.Object.Destroy(tip.gameObject); tip = null; }
    }
}
