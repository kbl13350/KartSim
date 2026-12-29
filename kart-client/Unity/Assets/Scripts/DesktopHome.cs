using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem;
using UnityEngine.UI;
using UnityEngine.Video;

namespace KartClient
{
    /// <summary>The lobby's home page: room, shortcuts, pictures, boards and events, what the season shows after the login, the account.</summary>
    sealed partial class DesktopPages
    {
        const string PandaPromotion = "판다 테마 업데이트 프로모션";
        static readonly (string id, string title)[] events =
        {
            ("treasureHunt", "寻宝活动"), ("gacha", "精品道具"), ("bingo", "BINGO2"), ("online", "在线有礼"), ("jackpot", "天降财神"), ("duel", "赛道对决"), ("mix", "合成"),
            ("pixel", "像素娃娃机"), ("exchange", "繁荣兑换所"), ("attendance", "签到任务"), ("promise", "约定"), ("wish", "心愿"), ("wishReady", "心愿"),
        };
        static readonly string[] boardTitles = { "竞争排位赛", "跑跑通行证" };

        /// <summary>One picture of the carousel: a file of ours, or one the server's keeper set.</summary>
        sealed class Poster { public string file, link, title; public Texture2D picture; public bool film; }

        Poster[] banners = Array.Empty<Poster>();
        readonly Texture2D[] boardPictures = new Texture2D[2];
        Promos promos;
        JObject season;
        SeasonStatus status = new();
        double seasonAt, asked = -60, promosAt = -60;
        int posterAt, eventPage, waiting, shortcutAt;
        bool shortcutPointed;
        float bannerSeconds = 5, eventsTurned;
        RectTransform home1, carousel, boards, eventBox, languageBox, list;
        Repeats turning, beating;
        static Texture2D rowLight, leftShade;

        long SeasonNow => season == null ? DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() : (long)season["account"]["now"] + (long)((Time.realtimeSinceStartupAsDouble - seasonAt) * 1000);
        static WebShow[] Shown(WebShow[] all, long now) => all.Where(one => one.from <= now && (one.until == 0 || now < one.until)).ToArray();
        WebShow Announcement => Shown(WebUi.Data.home.popup, SeasonNow).FirstOrDefault();
        bool AtLobby => home1 && home1 == page && page.gameObject.activeInHierarchy;

        /// <summary>Colours from left to right.</summary>
        static Texture2D Ramp(params (float at, Color color)[] stops)
        {
            var texture = new Texture2D(256, 1, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp };
            for (int i = 0; i < 256; i++)
            {
                int next = Mathf.Max(1, Array.FindIndex(stops, stop => stop.at >= i / 255f));
                texture.SetPixel(i, 0, Color.Lerp(stops[next - 1].color, stops[next].color, Mathf.InverseLerp(stops[next - 1].at, stops[next].at, i / 255f)));
            }
            texture.Apply(false, true);
            return texture;
        }

        static RawImage Shine(Transform parent, Texture2D ramp, float x, float y, float width, float height)
        {
            var image = WebUi.Box("Light", parent, x, y, width, height).gameObject.AddComponent<RawImage>();
            (image.texture, image.raycastTarget) = (ramp, false);
            return image;
        }

        (RawImage still, RawImage room) ShowRoom(bool figures = true) => HomeRoom.Show(page, $"ui/{Shown(WebUi.Data.home.still, SeasonNow)[0].picture}.jpg", server.Address, Outfit, server.Equipped, figures);

        void ShowLobby()
        {
            Open(() => { }, backdrop: false);  // Escape only shuts what is open over the page
            home1 = page;
            HomeRoom.Wanted = server.Room;
            ShowRoom();
            Shine(page, leftShade ? leftShade : leftShade = Ramp((0, WebUi.Hex(0x040e24, 0.42f)), (1, WebUi.Hex(0x040e24, 0))), 0, 0, 480, 834);
            UiKit.Shape(WebUi.Box("Shade", page, 0, 0, 1600, 117), WebUi.Hex(0x040e24, 0.2f), WebUi.Hex(0x040e24, 0));
            Purse();
            ShowShortcuts();
            carousel = WebUi.Box("Carousel", page, 1286, 72, 292, 168);
            boards = WebUi.Box("Boards", page, 1286, 248, 292, 137);
            eventBox = WebUi.Box("Events", page, 1286, 398, 292, 142);
            SetBanners();
            ShowBoards();
            ShowEvents(eventPage);
            if (!turning) Turn();
            Repeats.Add(page, 0, ShowLanguages);
            Repeats.Add(page, 1, LobbySecond);
            PageFocus(LobbyStops);
            if (toast) toast.SetAsLastSibling();
            if (!beating)
            {
                beating = Repeats.Add(new GameObject("Season").transform, 30, () => Quietly(Beat));
                Repeats.Add(beating, 60, () => Quietly(ReadNotices));
                Repeats.Add(beating, 60, () => Quietly(LookAfter));
                // The first beat may put something into the reward box, which a notice tells of.
                Quietly(async () =>
                {
                    try { await Beat(); }
                    catch (ServerException refused) when (!refused.EndsLogin) { }
                    await ReadNotices();
                });
            }
            LobbySecond();
        }

        /// <summary>The pictures take turns, but not behind the announcement and the settings. Their clock goes on while the player is on another page.</summary>
        void Turn()
        {
            if (turning) UnityEngine.Object.Destroy(turning.gameObject);
            turning = Repeats.Add(new GameObject("Turning").transform, bannerSeconds, () => { if (carousel && carousel.gameObject.activeInHierarchy && (!dialog || dialog.name is not ("活动公告" or "快速进入设置"))) ShowBanner(posterAt + 1); });
        }

        // ---- the live data

        /// <summary>Asks the server beside what the player does; only an ended login is told.</summary>
        async void Quietly(Func<Awaitable> work)
        {
            if (!server.LoggedIn) return;
            try { await work(); }
            catch (ServerException refused) { if (refused.EndsLogin && server.Ended != null && page && page.gameObject.activeInHierarchy) home(); }
            catch (Exception error) { Debug.LogWarning($"lobby: {error.Message}"); }
        }

        async Awaitable Beat()
        {
            if (!server.Me.onboarded) return;
            int ready = await server.Beat();
            if (ready > waiting) Tell("在线奖励已就绪，请点击“在线有礼”领取");
            waiting = ready;
        }

        void LobbySecond()
        {
            if (!AtLobby || !server.LoggedIn) return;
            double time = Time.realtimeSinceStartupAsDouble;
            if (time - asked >= 60) { asked = time; Quietly(ReadSeason); }
            if (time - promosAt >= 60) { promosAt = time; Quietly(ReadPromos); }
            Announce();
        }

        async Awaitable ReadSeason()
        {
            var found = await server.Season();
            (season, seasonAt) = (found, Time.realtimeSinceStartupAsDouble);
            status = SeasonStatus.Of(found, SeasonNow);
            if (!AtLobby) return;
            ShowEvents(eventPage);
            ShowBoards();
            if (promos?.carousel is not { Length: > 0 }) SetBanners();
        }

        async Awaitable ReadPromos()
        {
            var found = await server.Promos();
            var pictures = new List<Poster>();
            foreach (var one in (found.carousel ?? Array.Empty<Promo>()).Take(8))
                if (await server.PromoPicture(one.url) is { } picture) pictures.Add(new Poster { picture = picture, link = Link(one.link), title = Short(one.title) });
            for (int i = 0; i < 2; i++) boardPictures[i] = found.boards?.Length > i ? await server.PromoPicture(found.boards[i].url) : null;
            promos = found;
            if (pictures.Count > 0) (banners, posterAt, bannerSeconds) = (pictures.ToArray(), 0, found.interval > 0 ? Mathf.Clamp(found.interval, 2, 60) : 5);
            else promos.carousel = null;
            if (pictures.Count > 0) Turn();
            if (!AtLobby) return;
            if (pictures.Count > 0) ShowBanner(0);
            ShowBoards();
        }

        static string Short(string title) => title?.Length > 40 ? title[..40] : title;

        /// <summary>A link the lobby may open in the browser: http, https or a place on the server itself.</summary>
        string Link(string link)
        {
            link = link?.Trim() ?? "";
            if (link == "" || link.Length > 500 || link.StartsWith("//") || link.IndexOfAny(" \t\r\n\\<>\"'`".ToCharArray()) >= 0) return null;
            if (link[0] == '/') link = server.Address + link;
            return Uri.TryCreate(link, UriKind.Absolute, out var place) && place.Scheme is "http" or "https" && place.UserInfo == "" ? place.AbsoluteUri : null;
        }

        /// <summary>Nothing of the one who was here stays for the next.</summary>
        void ForgetHome()
        {
            Rest();
            if (turning) UnityEngine.Object.Destroy(turning.gameObject);
            (season, promos, status, asked, promosAt, waiting, eventPage, posterAt, shortcutAt) = (null, null, new(), -60, -60, 0, 0, 0, 0);
            (notices, noticesSeen, tipPage, tipsOpen, tipsMade, banners) = (Array.Empty<Notice>(), "", 0, false, false, Array.Empty<Poster>());
        }

        /// <summary>The server is not asked any more.</summary>
        void Rest()
        {
            if (beating) UnityEngine.Object.Destroy(beating.gameObject);
            beating = null;
        }

        // ---- the shortcuts at the left

        void ShowShortcuts()
        {
            if (list) UnityEngine.Object.Destroy(list.gameObject);
            // The browser's line around the head has letters that do not shrink with a small window.
            list = WebUi.Box("Shortcuts", page, 0, 275 + Mathf.Max(0, 18.56f * Startup.Point / page.lossyScale.y - 21.5f), 451, 380);
            var head = WebUi.Box("Head", list, 35, 1, 100, 30);
            UiKit.Round(head, WebUi.Hex(0x141c2e, 0.82f), WebUi.Hex(0x141c2e, 0.82f), 3.3f);
            Thick(Wide(WebUi.Say(head, "快速进入", 9, -1, 70, 30, 15, 0xffffff), 0.98f));
            var gear = WebUi.Press(head, "快速进入设置", 75, 5, 20, 20, ShowQuickSettings);
            var ground = WebUi.Box("Ground", gear, 0, 0, 20, 20);
            UiKit.Round(ground, new Color(1, 1, 1, 0.18f), new Color(1, 1, 1, 0.18f), 2.5f);
            ground.gameObject.SetActive(false);
            WebUi.Draw(gear, "ui/home-gear", 2, 2, 16, 16);
            gear.gameObject.AddComponent<Touched>().show = state => ground.gameObject.SetActive(state > 0);

            var chosen = Quicks();
            var marks = new Action<bool>[chosen.Length];
            void Mark(int one) { shortcutAt = one; for (int i = 0; i < marks.Length; i++) marks[i](i == one); }
            markShortcut = Mark;
            // Only what holds all of them may light the first one again.
            var rows = WebUi.Press(list, "Rows", 0, 47.4f, 451, chosen.Length * 44.2f, () => { });
            rows.gameObject.AddComponent<Hover>().over = on => { shortcutPointed = on; if (!on) Mark(0); };
            for (int i = 0; i < chosen.Length; i++)
            {
                var (id, title, _) = quicks.First(quick => quick.id == chosen[i]);
                int mine = i;
                var row = WebUi.Press(rows, title, 0, i * 44.2f, 451, 44.2f, () => Quick(id));
                var light = Shine(row, rowLight ? rowLight : rowLight = Ramp((0, WebUi.Hex(0x2896ff, 0.78f)), (0.7f, WebUi.Hex(0x2896ff, 0.35f)), (1, WebUi.Hex(0x2896ff, 0))), 0, 1.7f, 336, 40.8f);
                Text Word(string text, int size, float x) => Edged(Thick(Wide(WebUi.Say(row, text, x, -1, 400, 44.2f, size, 0xffffff), 1.028f)), WebUi.Hex(0x142038));
                var usual = Word(title, 24, 35.2f);
                var large = Word(title, 28, 35.2f);
                var arrow = Word("»", 22, 0);
                void PlaceArrow() => arrow.rectTransform.anchoredPosition = new Vector2(35.2f + WebInk.Long(large) * 1.028f + 9, 1);
                large.RegisterDirtyLayoutCallback(PlaceArrow);
                PlaceArrow();
                marks[i] = on => { usual.enabled = !on; light.enabled = large.enabled = arrow.enabled = on; };
                row.gameObject.AddComponent<Hover>().over = on => { if (on) Mark(mine); };
                WebUi.Box("Place", row, 35.2f, -0.4f, 416, 44.2f);
                row.GetComponent<PressSound>().tells = () => !light.enabled;
            }
            Mark(shortcutPointed ? 0 : Mathf.Min(shortcutAt, chosen.Length - 1));
            shortcutPointed = false;
        }

        /// <summary>As wide as the browser sets it: its sizes have fractions, some of its letters are spaced.</summary>
        static Text Wide(Text text, float wide)
        {
            text.rectTransform.localScale = new Vector3(wide, 1, 1);
            return text;
        }

        /// <summary>Its letters where the browser has them, as far as their widths are known; returns how long it is.</summary>
        static float Spaced(Text text, float wide)
        {
            Wide(text, wide);
            if (text.text.Any(letter => float.IsNaN(Sheet.Reach(letter, 16)))) return WebInk.Long(text) * wide;
            text.Letters().close = true;
            return text.Wide(text.text) * wide;
        }

        /// <summary>The browser's letters are a little thicker, above all small ones.</summary>
        static Text Thick(Text text, float more = 0.2f)
        {
            var again = text.gameObject.AddComponent<Shadow>();
            (again.effectColor, again.effectDistance) = (text.color, new Vector2(more, 0));
            return text;
        }

        static Text Edged(Text text, Color color)
        {
            var shade = text.gameObject.AddComponent<Shadow>();
            (shade.effectColor, shade.effectDistance) = (new Color(0, 0, 0, 0.3f), new Vector2(0, -2.5f));
            return text.Outlined(color, 1);
        }

        void ShowQuickSettings()
        {
            if (!AtLobby) { LeaveRooms(() => { Go("lobby"); if (AtLobby) ShowQuickSettings(); }); return; }
            if (dialog && dialog.name == "快速进入设置") { Shut(); return; }
            var offered = Offered();
            var chosen = Quicks().ToHashSet();
            var window = Dialog("快速进入设置", "home-quickset");
            var rows = WebUi.Box("Rows", window, 0, 0, 1600, 900);
            void Fill()
            {
                foreach (Transform old in rows) UnityEngine.Object.Destroy(old.gameObject);
                int high = (offered.Length + 1) / 2;
                for (int i = 0; i < offered.Length; i++)
                {
                    string id = offered[i];
                    bool on = chosen.Contains(id), closed = !on && chosen.Count >= MostQuick;
                    float x = 602 + i / high * 205, y = 257 + i % high * 32;
                    var row = WebUi.Press(rows, "☐" + quicks.First(quick => quick.id == id).title, x, y, 195, 30, () =>
                    {
                        if (closed || on && chosen.Count == 1) return;
                        if (!chosen.Remove(id)) chosen.Add(id);
                        Fill();
                    });
                    WebUi.Draw(row, on ? "ui/home-check-on" : "ui/home-check-off", 0, 7, 17, 17);
                    WebUi.Say(row, row.name[1..], 24, -1.8f, 171, 30, 15, closed ? 0x969ca8 : on ? 0x1e6ed2 : Navy);
                }
            }
            Fill();
            void Close() { Shut(); onPage.name = Gear; }
            WebUi.Press(window, "完成", 664, 668, 132, 40, () =>
            {
                PlayerPrefs.SetString(Server.Place + QuickKey, string.Join(",", offered.Where(chosen.Contains)));
                PlayerPrefs.Save();
                WebFocus.byKey = WebFocus.typed;
                Close();
                ShowShortcuts();
            }, "home-quick-ok");
            WebUi.Press(window, "恢复默认", 804, 668, 132, 40, () => { chosen = offered.Where(firstQuicks.Contains).ToHashSet(); Fill(); }, "home-quick-default");
            // Each mode is a place twice, its box and its name; a closed one is none.
            var focus = WebFocus.Add(window, new FocusOn { name = "完成", lit = true }, () => Named(window, "完成", "恢复默认").Concat(offered.Where(id => chosen.Contains(id) || chosen.Count < MostQuick)
                .Select(id => rows.Find("☐" + quicks.First(quick => quick.id == id).title)).SelectMany(row => new[] { "", "·" }.Select(half => new Stop { name = row.name + half, place = (RectTransform)row }))));
            window.gameObject.AddComponent<HomeKeys>().Set(Close, () => focus.Press());
        }

        /// <summary>A window of the web client over the page. The page behind it takes no clicks and is not darkened.</summary>
        RectTransform Dialog(string name, string plate = null)
        {
            var window = Over();
            window.name = name;
            WebUi.Fill(window, 0, 0, 1600, 900, Color.clear, true);
            if (plate != null) WebUi.Page(window, plate);
            return window;
        }

        /// <summary>Escape leaves a window, Enter and Space do what it is for.</summary>
        sealed class HomeKeys : MonoBehaviour
        {
            Action leave, enter;
            static int taken = -1;
            static bool Elsewhere => Writing || Dropped.Open || City.OverPages;
            /// <summary>A window has the Escape of this moment, or waits for it.</summary>
            public static bool Has(Transform window) => taken == Time.frameCount || Elsewhere || window && window.GetComponentInChildren<HomeKeys>();
            public void Set(Action leave, Action enter) => (this.leave, this.enter) = (leave, enter);
            /// <summary>The key of this moment has been answered.</summary>
            public static void Take() => taken = Time.frameCount;
            void Update()
            {
                var keys = Keyboard.current;
                if (keys == null) return;
                bool no = keys.escapeKey.wasPressedThisFrame, yes = enter != null && (keys.enterKey.wasPressedThisFrame || keys.spaceKey.wasPressedThisFrame);
                // One key closes one window: the uppermost.
                if (!no && !yes || taken == Time.frameCount || Elsewhere || GetComponentsInChildren<HomeKeys>().Length > 1) return;
                taken = Time.frameCount;
                if (no) leave(); else enter();
            }
        }

        // ---- pictures and boards at the right

        void SetBanners()
        {
            if (promos?.carousel is not { Length: > 0 })
            {
                var now = Enumerable.Range(0, WebUi.Data.home.banners).Select(i => new Poster { file = $"home-banner{i}" })
                    .Concat(Shown(WebUi.Data.home.promo, SeasonNow).Select(one => new Poster { file = one.picture, film = one.name == PandaPromotion && Announcement != null })).ToArray();
                if (!now.Select(one => one.file).SequenceEqual(banners.Select(one => one.file))) posterAt = 0;
                (banners, bannerSeconds) = (now, 5);
            }
            ShowBanner(posterAt);
        }

        void ShowBanner(int index)
        {
            if (banners.Length == 0) return;  // logged out while they turn
            foreach (Transform old in carousel) UnityEngine.Object.Destroy(old.gameObject);
            Heard.Of(carousel, false, true);
            var frame = WebUi.Box("Frame", carousel, 0, 0, 292, 168);
            UiKit.Round(frame, WebUi.Hex(0x16305e), WebUi.Hex(0x16305e), 4.2f);
            frame.gameObject.AddComponent<Mask>();
            posterAt = (index % banners.Length + banners.Length) % banners.Length;
            var one = banners[posterAt];
            string behind = $"ui/{one.file}-behind.jpg";
            if (one.picture) Covering(frame, one.picture, 292, 168);
            else if (!File.Exists(WebUi.PathOf(behind))) Cover(WebUi.Draw(frame, $"ui/{one.file}.jpg", 0, 0, 292, 168, false));
            else
            {
                // A strip stands whole before itself.
                WebUi.Draw(frame, behind, 0, 0, 292, 168, false);
                var strip = WebUi.Draw(frame, $"ui/{one.file}.jpg", 0, 0, 292, 168, false);
                float high = 292f * strip.texture.height / strip.texture.width;
                (strip.rectTransform.anchoredPosition, strip.rectTransform.sizeDelta) = (new Vector2(0, (high - 168) / 2), new Vector2(292, high));
            }
            if (one.film || one.link != null || !string.IsNullOrEmpty(one.title))
            {
                var place = WebUi.Press(carousel, one.film ? "Film" : one.link != null ? "Link" : "Titled", 0, 0, 292, 168, () => { if (one.film) Replay(); else if (one.link != null) Application.OpenURL(one.link); });
                if (!string.IsNullOrEmpty(one.title)) Titled.Add(place, menus.Safe, () => one.title);
            }
            for (int i = 0; i < banners.Length && banners.Length > 1; i++)
            {
                int mine = i;
                var dot = WebUi.Press(carousel, $"Picture {i + 1}", 146 + (i - (banners.Length - 1) / 2f) * 15.85f - 7.9f, 148, 15.8f, 16, () => { ShowBanner(mine); turning.Again(); });
                if (i == posterAt) Disc(dot, 7.9f, 8, 10.9f, Color.white);
                Disc(dot, 7.9f, 8, 8.4f, i == posterAt ? WebUi.Hex(0x1f8fff) : new Color(1, 1, 1, 0.55f));
                WebUi.Box("Place", dot, 3.73f, 4.2f, 8.33f, 8.33f);
            }
        }

        /// <summary>A picture over a whole place; what is too wide or too high for it is cut off.</summary>
        static RawImage Covering(Transform parent, Texture2D picture, float width, float height) => Cover(WebUi.Draw(parent, picture, 0, 0, width, height));

        static RawImage Cover(RawImage image)
        {
            var (size, picture) = (image.rectTransform.sizeDelta, image.texture);
            float scale = Mathf.Min(picture.width / size.x, picture.height / size.y), w = size.x * scale / picture.width, h = size.y * scale / picture.height;
            image.uvRect = new Rect((1 - w) / 2, (1 - h) / 2, w, h);
            return image;
        }

        /// <summary>The thin light line around a board with a picture of its own.</summary>
        static Texture2D BoardLine()
        {
            const int width = 584, height = 130;
            const float radius = 7.2f, line = 2.7f;
            var texture = new Texture2D(width, height, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp };
            for (int i = 0; i < width * height; i++)
            {
                var from = new Vector2(Mathf.Abs(i % width + 0.5f - width / 2f) - width / 2f + radius, Mathf.Abs(i / width + 0.5f - height / 2f) - height / 2f + radius);
                float inside = radius - Vector2.Max(from, Vector2.zero).magnitude - Mathf.Min(0, Mathf.Max(from.x, from.y));
                texture.SetPixel(i % width, i / width, new Color(1, 1, 1, 0.55f * Mathf.Clamp01(inside + 0.5f) * Mathf.Clamp01(line - inside + 0.5f)));
            }
            texture.Apply(false, true);
            return texture;
        }

        static Texture2D boardLine;
        static Material brighter;

        void ShowBoards()
        {
            foreach (Transform old in boards) UnityEngine.Object.Destroy(old.gameObject);
            for (int i = 0; i < 2; i++)
            {
                string title = boardTitles[i];
                var set = promos?.boards?.Length > i ? promos.boards[i] : null;
                string link = set == null ? null : Link(set.link), own = Short(set?.title);
                if (!boardPictures[i] && string.IsNullOrEmpty(own) && string.IsNullOrEmpty(set?.link))
                {
                    WebUi.Draw(boards, $"ui/home-board{i}", 0, i * 72, 292, 65);
                    Titled.Add(WebUi.Press(boards, "▣" + title, 0, i * 72, 292, 65, () => { if (title == ContestTitle) OpenContest(); else OpenSeason("pass"); }, $"home-board{i}"), menus.Safe, () => title);
                    if (i == 1 && status.claimable.Contains("pass")) Waiting(boards, 292 * 0.94f - 13.6f, 73.7f);
                    continue;
                }
                var board = WebUi.Press(boards, "Board", 0, i * 72, 292, 65, () => { if (link != null) Application.OpenURL(link); else Tell("敬请期待"); });
                RawImage face;
                if (boardPictures[i])
                {
                    var frame = WebUi.Box("Frame", board, 0, 0, 292, 65);
                    UiKit.Round(frame, Color.white, Color.white, 3.6f);
                    frame.gameObject.AddComponent<Mask>().showMaskGraphic = false;
                    face = Covering(frame, boardPictures[i], 292, 65);
                    Shine(board, boardLine ? boardLine : boardLine = BoardLine(), 0, 0, 292, 65);
                }
                else
                {
                    face = WebUi.Draw(board, $"ui/home-board{i}-blank", 0, 0, 292, 65);
                    Wide(Thick(WebUi.Say(board, string.IsNullOrEmpty(own) ? "COMING SOON" : own, 13, -0.6f, 270, 65, 24, 0xffffff)), 1.02f).gameObject.AddComponent<Shadow>().effectColor = new Color(0, 0, 0, 0.35f);
                }
                if (!brighter)
                {
                    brighter = new Material(Canvas.GetDefaultCanvasMaterial());
                    brighter.SetColor("_Color", new Color(1.08f, 1.08f, 1.08f));
                }
                board.gameObject.AddComponent<Touched>().show = state => face.material = state > 0 ? brighter : null;
                if (!string.IsNullOrEmpty(own)) Titled.Add(board, menus.Safe, () => own);
            }
        }

        /// <summary>The red dot of what can be taken.</summary>
        static void Waiting(Transform parent, float x, float y)
        {
            Disc(parent, x + 6.2f, y + 6.2f, 12, Color.white);
            Disc(parent, x + 6.2f, y + 6.2f, 9.5f, WebUi.Hex(0xff4242));
        }

        void ShowEvents(int index)
        {
            foreach (Transform old in eventBox) UnityEngine.Object.Destroy(old.gameObject);
            var now = events.Where(one => one.id is not ("promise" or "wish" or "wishReady") || one.id == status.returning).ToArray();
            int pages = (now.Length + 2) / 3;
            eventPage = (index % pages + pages) % pages;
            var ground = WebUi.Box("Ground", eventBox, 0, 0, 292, 142);
            UiKit.Round(ground, WebUi.Hex(0x0a162c, 0.72f), WebUi.Hex(0x0a162c, 0.72f), 4.2f).raycastTarget = true;
            ground.gameObject.AddComponent<EventsWheel>().turn = step => { if (Time.unscaledTime - eventsTurned < 0.26f) return; eventsTurned = Time.unscaledTime; ShowEvents(eventPage + step); };
            Shadowed(WebUi.Say(ground, "活动", 11.1f, 4.1f, 80, 26, 17, 0xffffff));
            WebUi.Fill(ground, 0, 34.8f, 292, 1.25f, new Color(1, 1, 1, 0.25f));
            Shadowed(WebUi.Say(ground, $"{eventPage + 1}/{pages}", 222.3f, 5.2f, 40, 26, 14, 0xffffff, TextAnchor.MiddleCenter));
            foreach (var (name, sign, x, step) in new[] { ("上一页", "‹", 206f, -1), ("下一页", "›", 262.5f, 1) })
            {
                var arrow = WebUi.Press(ground, name, x, 8, 16, 22, () => ShowEvents(eventPage + step));
                Shadowed(Thick(WebUi.Say(arrow, sign, 0, -2.7f, 16, 22, 18, 0xffffff, TextAnchor.MiddleCenter)));
                WebUi.Box("Place", arrow, -1.8f, 1.3f, 18.8f, 16.7f);
            }
            foreach (var ((id, title), i) in now.Skip(eventPage * 3).Take(3).Select((one, i) => (one, i)))
            {
                var place = WebUi.Press(ground, title, 8.3f + i * 94, 44.4f, 87.3f, 87, () => { if (id == "duel") Quick("trackDuel"); else OpenSeason(id); });
                string look = "ui/home-event-" + id;
                var picture = WebUi.Draw(place, look, 8.6f, 0, 70, 68.4f);
                place.gameObject.AddComponent<Touched>().show = state => picture.texture = WebUi.Picture(look + (state == 0 ? "" : state == 1 ? "-over" : "-down"));
                Shadowed(WebUi.Say(place, title, -10.6f, 70.7f, 107.3f, 16, 13, 0xffffff, TextAnchor.MiddleCenter));
                if (id == "online") Titled.Add(place, menus.Safe, () => status.onlineHint);
                if (status.claimable.Contains(id)) Waiting(place, 87.3f * 0.94f - 12.4f, 1.7f);
            }
        }

        static void Shadowed(Text text)
        {
            var shade = text.gameObject.AddComponent<Shadow>();
            (shade.effectColor, shade.effectDistance) = (new Color(0, 0, 0, 0.6f), new Vector2(0, -1.2f));
        }

        sealed class EventsWheel : MonoBehaviour, IScrollHandler
        {
            public Action<int> turn;
            public void OnScroll(PointerEventData data) { if (data.scrollDelta.y != 0) turn(data.scrollDelta.y < 0 ? 1 : -1); }
        }

        // ---- the language, over the pictures while no window is open but the one for a new driver, and on any other page whose login has ended

        /// <summary>Looks at every moment whether the box should be there.</summary>
        void ShowLanguages()
        {
            bool wanted = server.Ended != null ? !AtLobby : AtLobby && !menu && (!dialog || dialog.name == Creation) && !(tipsOpen && tipsAt == page) && !(asides && asides.childCount > 0);
            if (wanted == (bool)languageBox) return;
            if (!wanted)
            {
                UnityEngine.Object.Destroy(languageBox.gameObject);
                languageBox = null;
                return;
            }
            languageBox = LanguageBox(page);
        }

        RectTransform LanguageBox(Transform parent)
        {
            // Leave room for “Language” and “English” independently of the current selection.
            const int width = 166, field = 80;
            var box = WebUi.Box("Languages", parent, 0, 0, width, 35);
            box.gameObject.AddComponent<Pinned>();
            Heard.Of(box, false, false);
            // Above the black bars beside the stage: in a high window it lies on the upper one.
            var above = box.gameObject.AddComponent<Canvas>();
            (above.overrideSorting, above.sortingOrder) = (true, 2);
            box.gameObject.AddComponent<GraphicRaycaster>();
            WebUi.Draw(box, boxGround ? boxGround : boxGround = BoxGround(width + 24, 59, Mathf.CeilToInt(Startup.Point)), -12, -12, width + 24, 59);
            var inside = WebUi.Fill(box, 1, 1, width - 2, 33, Color.clear, true).rectTransform;
            WebUi.Say(inside, "语言", 0, 0, 76, 33, 13, 0xffffff, TextAnchor.MiddleCenter, false);
            var now = WebUi.Press(inside, "Language", 76, 5, field, 23, () => ListLanguages(inside));
            UiKit.Round(WebUi.Box("Ground", now, 0, 0, field, 23), Color.white, Color.white, 4);
            var ring = WebUi.Box("Ring", now, -2, -2, field + 4, 27);
            UiKit.Round(ring, Color.white, Color.white, 5.5f);
            Focus(ring, 1, 1, field + 2, 25);
            var clicked = now.gameObject.AddComponent<Clicked>();
            clicked.show = ring.gameObject.SetActive;
            WebPush.Plain(now).Mark(ring.gameObject.SetActive);
            clicked.current = WebUi.Say(now, GameLanguage.Names[GameLanguage.Index], 8, 0, field - 24, 23, 13, 0x3f485c, heavy: false).Literal();
            foreach (int side in new[] { -1, 1 })
                WebUi.Middle(WebUi.Fill(now, field - 10 + side * 2, 8.6f, 1.5f, 6.4f, WebUi.Hex(0x172238)).rectTransform).localRotation = Quaternion.Euler(0, 0, side * -45);
            return box;
        }

        static Texture2D boxGround;

        /// <summary>
        /// The ground of that box with its light edge (over the ground, which goes on below it), and its soft shadow, 12 pixels wider on
        /// every side (box-shadow: 0 2px 8px #0006): there is none under the box itself. It is `fine` times as large.
        /// </summary>
        static Texture2D BoxGround(int width, int height, int fine)
        {
            var texture = new Texture2D(width * fine, height * fine, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp };
            // How far a point lies outside of the box, or inside with a minus.
            float Away(float x, float y)
            {
                var from = new Vector2(Mathf.Abs(x - width / 2f) - width / 2f + 20, Mathf.Abs(y - height / 2f) - height / 2f + 20);
                return Vector2.Max(from, Vector2.zero).magnitude + Mathf.Min(0, Mathf.Max(from.x, from.y)) - 8;
            }
            static Color Over(Color above, Color below)
            {
                float all = above.a + below.a * (1 - above.a);
                if (all == 0) return Color.clear;
                var mixed = Color.Lerp(below, above, above.a / all);
                mixed.a = all;
                return mixed;
            }
            for (int i = 0; i < width * height * fine * fine; i++)
            {
                int column = i % (width * fine), row = i / (width * fine);
                float x = (column + 0.5f) / fine, y = (row + 0.5f) / fine, away = Away(x, y);
                float whole = Mathf.Clamp01(0.5f - away * fine), inner = Mathf.Clamp01(0.5f - (away + 1) * fine);
                var color = new Color(0, 0, 0, 0.4f * (1 - whole) / (1 + Mathf.Exp(1.7f * Away(x, y + 2) / 4)));
                texture.SetPixel(column, row, Over(new Color(1, 1, 1, 0.3f * (whole - inner)), Over(WebUi.Hex(0x081325, 0.88f * whole), color)));
            }
            texture.Apply(false, true);
            return texture;
        }

        /// <summary>The blue line of a browser around what was clicked last.</summary>
        static RectTransform Focus(Transform parent, float x, float y, float width, float height)
        {
            var line = WebUi.Box("Focus", parent, x, y, width, height);
            UiKit.Round(line, WebUi.Hex(0x005fcc), WebUi.Hex(0x005fcc), 4);
            UiKit.Round(WebUi.Box("Inside", line, 2, 2, width - 4, height - 4), Color.white, Color.white, 2);
            return line;
        }

        /// <summary>Tells whether the last click was on this place.</summary>
        sealed class Clicked : MonoBehaviour
        {
            public Action<bool> show;
            public Text current;
            bool on;
            void OnEnable() { GameLanguage.Changed += Refresh; Refresh(); }
            void OnDisable() => GameLanguage.Changed -= Refresh;
            void Refresh() { if (current) current.text = GameLanguage.Names[GameLanguage.Index]; }
            void Start() => show(false);
            void Update()
            {
                if (Mouse.current?.leftButton.wasPressedThisFrame == true) show(on = RectTransformUtility.RectangleContainsScreenPoint((RectTransform)transform, Mouse.current.position.ReadValue()));
                else if (on && Keyboard.current?.tabKey.wasPressedThisFrame == true && !Dropped.Open) show(on = false);
            }
        }

        /// <summary>The web's box for the language is no part of its stage: it keeps its size and its place in the corner of the window.</summary>
        sealed class Pinned : MonoBehaviour
        {
            const float Right = 12, Top = 52;
            void LateUpdate()
            {
                float point = Startup.Point;
                var rect = (RectTransform)transform;
                rect.localScale = Vector3.one * (point / rect.parent.lossyScale.x);
                rect.position = new Vector3(Screen.width - (Right + rect.rect.width) * point, Screen.height - Top * point);
            }
        }

        void ListLanguages(RectTransform box)
        {
            if (box.Find("List") is { } open) { UnityEngine.Object.Destroy(open.gameObject); return; }
            const int width = 88;
            int height = GameLanguage.Names.Length * 24;
            var names = WebUi.Fill(box, 66, 30, width + 2, height + 2, WebUi.Hex(0xc3c7cf), true).rectTransform;
            names.name = "List";
            names.gameObject.AddComponent<Dropped>().from = (RectTransform)box.Find("Language");
            WebUi.Fill(names, 1, 1, width, height, WebUi.Hex(0xf7f7f8));
            foreach (var (name, i) in GameLanguage.Names.Select((name, i) => (name, i)))
            {
                var row = WebUi.Press(names, "◦" + name, 1, 1 + i * 24, width, 24, () =>
                {
                    UnityEngine.Object.Destroy(names.gameObject);
                    GameLanguage.Select(i);
                });
                var light = WebUi.Fill(row, 0, 0, width, 24, WebUi.Hex(0x2f7cf6));
                light.enabled = false;
                if (i == GameLanguage.Index) WebUi.Say(row, "✓", 6, 0, 14, 24, 13, 0x172238, heavy: false);
                var word = WebUi.Say(row, name, 22, 0, width - 24, 24, 13, 0x172238, heavy: false).Literal();
                row.gameObject.AddComponent<Hover>().over = on => (light.enabled, word.color) = (on, on ? Color.white : WebUi.Hex(0x172238));
            }
        }

        /// <summary>The open list of a browser: a press anywhere else closes it, and so does a key, which then does nothing more.</summary>
        sealed class Dropped : MonoBehaviour
        {
            static Dropped one;
            /// <summary>Until the end of the frame in which it closes.</summary>
            public static bool Open => one;
            /// <summary>What opened it closes it by itself.</summary>
            public RectTransform from;
            void Awake() => one = this;

            void Update()
            {
                bool On(Transform place) => RectTransformUtility.RectangleContainsScreenPoint((RectTransform)place, Mouse.current.position.ReadValue());
                var keys = Keyboard.current;
                if (Mouse.current?.leftButton.wasPressedThisFrame == true && !On(transform) && !On(from)
                    || keys != null && (keys.escapeKey.wasPressedThisFrame || keys.enterKey.wasPressedThisFrame || keys.spaceKey.wasPressedThisFrame || keys.tabKey.wasPressedThisFrame)) Destroy(gameObject);
            }
        }

        // ---- what the season shows after the login

        static string SeenKey => Server.Place + ".promotion";
        string Mark(WebShow one) => $"{one.from}.{server.Me.account.username}\n";

        /// <summary>The announcement of these days, once for every account.</summary>
        void Announce()
        {
            if (Announcement is not { } one || dialog || menu || PlayerPrefs.GetString(SeenKey, "").Contains(Mark(one))) return;
            var window = Dialog("活动公告");
            WebUi.Fill(window, 0, 0, 1600, 900, new Color(0, 0, 0, 0.784f), true);
            WebUi.Fill(window, 303, 115, 994, 584, Color.white);
            WebUi.Draw(window, $"ui/{one.picture}.jpg", 311, 123, 978, 568, false);
            string seen = Mark(one);  // the login may be over when it closes
            void Leave()
            {
                PlayerPrefs.SetString(SeenKey, PlayerPrefs.GetString(SeenKey, "") + seen);
                PlayerPrefs.Save();
                Shut();
            }
            var ok = WebUi.Press(window, "确认", 676, 719, 248, 64, Leave, "home-pop-ok");
            WebUi.Draw(ok, "ui/home-pop-ok", 0, 0, 248, 64).transform.SetAsFirstSibling();
            var up = ok.anchoredPosition;
            ok.gameObject.AddComponent<Touched>().show = state => ok.anchoredPosition = state > 1 ? up + Vector2.down : up;
            window.gameObject.AddComponent<HomeKeys>().Set(Leave, Leave);
        }

        /// <summary>The film of these days, once on every computer before the login. The screen of the start stands until its first picture is there.</summary>
        bool Premiere(Action after)
        {
            string key = Server.Place + ".intro", now = Announcement?.from.ToString();
            if (now == null || PlayerPrefs.GetString(key, "") == now) return false;
            if (startLanguages) startLanguages.gameObject.SetActive(false);
            Film(startup.Stage, () => { PlayerPrefs.SetString(key, now); PlayerPrefs.Save(); }, () => { if (startLanguages) startLanguages.gameObject.SetActive(true); after(); });
            return true;
        }

        void Replay()
        {
            Dialog("活动公告");
            Film(menus.Safe, null, () => { Shut(); if (Announcement is { } one) PlayerPrefs.SetString(SeenKey, PlayerPrefs.GetString(SeenKey, "").Replace(Mark(one), "")); Announce(); });
        }

        void Film(Transform on, Action begun, Action after)
        {
            var screen = WebUi.Press(on, "Intro", 0, 0, 1600, 900, () => { });
            (screen.anchorMin, screen.anchorMax, screen.offsetMin, screen.offsetMax) = (Vector2.zero, Vector2.one, Vector2.zero, Vector2.zero);
            var picture = UiKit.Stretch("Picture", screen).gameObject.AddComponent<RawImage>();
            (picture.raycastTarget, picture.enabled) = (false, false);
            var film = new RenderTexture(1600, 900, 0);
            var glass = picture.material = new Material(Graphic.defaultGraphicMaterial);
            var player = screen.gameObject.AddComponent<VideoPlayer>();
            (player.playOnAwake, player.source, player.url) = (false, VideoSource.Url, Path.Combine(WebUi.Folder, "intro.webm"));
            (player.renderMode, player.targetTexture, player.audioOutputMode) = (VideoRenderMode.RenderTexture, film, VideoAudioOutputMode.None);
            bool over = false;
            void Leave()
            {
                if (over) return;
                over = true;
                UnityEngine.Object.Destroy(screen.gameObject);
                film.Release();
                UnityEngine.Object.Destroy(film);
                UnityEngine.Object.Destroy(glass);
                after();
            }
            player.loopPointReached += _ => Leave();
            player.errorReceived += (_, error) => { Debug.LogWarning($"no film: {error}"); Leave(); };
            player.sendFrameReadyEvents = true;
            player.frameReady += (_, frame) =>
            {
                // While it fades the web client's canvas lets up to a quarter of what is behind it through; the film's colours have that share already.
                float dark = Mathf.Clamp01(frame < 300 ? 1 - (frame - 1) / 40f : (frame - 541) / 20f), full = 1 - dark + dark * dark;
                glass.color = new Color(1 / full, 1 / full, 1 / full, full);
                if (picture.enabled) return;
                (picture.texture, picture.enabled) = (film, true);
                begun?.Invoke();
                screen.GetComponent<Button>().onClick.AddListener(Leave);
                screen.gameObject.AddComponent<HomeKeys>().Set(Leave, Leave);
            };
            Repeats.Add(screen, 8.5f, () => { if (!picture.enabled) Leave(); });
            player.Play();
        }

        // ---- the bar on top

        void Purse()
        {
            var me = server.Me;
            if (me == null) return;
            var bar = UiKit.Shape(WebUi.Box("Top", page, 0, 0, 1600, 39.2f), WebUi.Hex(0x061024, 0.82f), WebUi.Hex(0x061024, 0.62f)).transform;
            var owner = WebUi.Press(bar, "Account", 11, 3, 200, 33, ShowOwner);
            var light = WebUi.Box("Ground", owner, 0, 0, 200, 33);
            UiKit.Round(light, new Color(1, 1, 1, 0.14f), new Color(1, 1, 1, 0.14f), 3.3f);
            light.gameObject.SetActive(false);
            Titled.Add(owner, menus.Safe, () => "账号信息");
            int glove = Array.IndexOf(WebUi.Data.home.gloves, me.progress.glove);
            if (glove >= 0)
            {
                var hand = WebUi.Draw(owner, $"ui/home-glove{glove}", 2.05f, 2, 30, 30);
                float share = (float)hand.texture.width / hand.texture.height;
                hand.uvRect = share > 1 ? new Rect(0, (1 - share) / 2, 1, share) : new Rect((1 - 1 / share) / 2, 0, 1 / share, 1);
                var sign = WebUi.Press(owner, "Glove", 1.8f, 1.5f, 30, 30, ShowOwner);
                Heard.Of(sign, false, true);
                Titled.Add(sign, menus.Safe, () => me.progress.gloveName);
            }
            var level = WebUi.Say(owner, $"Lv.{me.progress.level}", 36.8f, 0.1f, 10, 33, 16, 0xaef42e);
            float x = 41.9f + Spaced(level, 1.0164f);
            Shadowed(Thick(level, 0.35f));
            // The browser has thin letters for Korean.
            foreach (System.Text.RegularExpressions.Match run in System.Text.RegularExpressions.Regex.Matches(me.account.nickname, "[\uac00-\ud7a3]+|[^\uac00-\ud7a3]+"))
            {
                bool heavy = !Sheet.Hangul(run.Value[0]);
                var name = WebUi.Say(owner, run.Value, x, 0.1f, 10, 33, 16, 0xffffff, heavy: heavy).Literal();
                x += Spaced(name, 1.0164f);
                Shadowed(heavy ? Thick(name, 0.35f) : name);
            }
            x = Mathf.Round(x + 9.2f);
            var exp = WebUi.Press(owner, "Exp", x, 10, 136, 13, ShowOwner);
            Heard.Of(exp, false, true);
            var edge1 = UiKit.Round(WebUi.Box("Edge", exp, 0, 0, 136, 13), Color.black, Color.black, 6.5f);
            var empty = UiKit.Round(WebUi.Box("Empty", exp, 1, 1, 134, 11), Color.black, Color.black, 5.5f);
            // The light behind it shines through.
            void Touch(int state)
            {
                light.gameObject.SetActive(state > 0);
                edge1.top = edge1.bottom = WebUi.Hex(state > 0 ? 0x7e8186 : 0x75787e);
                empty.top = empty.bottom = WebUi.Hex(state > 0 ? 0x141822 : 0x030713);
                edge1.SetVerticesDirty();
                empty.SetVerticesDirty();
            }
            Touch(0);
            owner.gameObject.AddComponent<Touched>().show = Touch;
            long done = me.progress.exp - me.progress.levelExp, whole = me.progress.nextLevelExp - me.progress.levelExp;
            float full = me.progress.nextLevelExp > 0 && whole > 0 ? Mathf.Clamp01((float)done / whole) : 1;
            if (full > 0)
            {
                var inside = WebUi.Box("Fill", exp, 1, 1, 134, 11);
                UiKit.Round(inside, Color.white, Color.white, 5.5f);
                inside.gameObject.AddComponent<Mask>().showMaskGraphic = false;
                Shine(inside, expLight ? expLight : expLight = Ramp((0, WebUi.Hex(0x3fb2ff)), (1, WebUi.Hex(0x7ef0ff))), 0, 0, 134 * full, 11);
            }
            string share1 = me.progress.nextLevelExp > 0 ? $"{done:N0} / {whole:N0}" : $"{me.progress.exp:N0} (MAX)";
            // The lower ends of the commas are cut off.
            var cut = WebUi.Box("Cut", exp, 1, 1, 134, 11);
            cut.gameObject.AddComponent<RectMask2D>();
            Thick(Wide(WebUi.Say(cut, share1, -7.4f, 1, 136, 13, 9, 0xffffff, TextAnchor.MiddleCenter), 1.1f), 0.4f).Outlined(new Color(0, 0, 0, 0.55f), 0.7f);
            Titled.Add(exp, menus.Safe, () => "经验 " + share1);
            foreach (var part in new[] { owner, light }) part.sizeDelta = new Vector2(x + 136 + 5, 33);

            const float load = 1494;
            var wallet = WebUi.Box("Wallet", bar, 0, 0, 1600, 39.2f);
            float right = load - 49.8f;
            foreach (var (id, picture) in new[] { ("koin", "koin"), ("lucci", "lucci"), ("coupon", "cash") })
            {
                var amount = WebUi.Say(wallet, Amount(id).ToString("N0"), right - 101.6f, 3.1f, 100, 33, 16, 0xffffff, TextAnchor.MiddleRight);
                float width = Mathf.Max(51.2f, Spaced(amount, 1.016f));
                Shadowed(Thick(amount, 0.35f));
                var coin = WebUi.Draw(wallet, "ui/home-coin-" + picture, right - width - 27.5f, 8.3f, 22.5f, 22.5f);
                float share = (float)coin.texture.width / coin.texture.height;
                coin.uvRect = share > 1 ? new Rect(0, (1 - share) / 2, 1, share) : new Rect((1 - 1 / share) / 2, 0, 1 / share, 1);
                if (id == "coupon") Titled.Add(WebUi.Press(wallet, "Batteries", right - width - 27.5f, 3, width + 27.5f, 33, () => { }), menus.Safe, () => Batteries(me.batteries));
                right -= width + 27.5f + 27.5f;
            }
            PackStore.Look();
            var fetch = WebUi.Press(bar, "资源下载", load, 7, 93, 26, ShowResources);
            Heard.Of(fetch, false, true);
            var edge = WebUi.Box("Edge", fetch, 0, 0, 93, 26);
            UiKit.Round(edge, WebUi.Hex(0x90949f), WebUi.Hex(0x90949f), 4);
            var inner = WebUi.Box("Ground", fetch, 1, 1, 91, 24);
            var ground = UiKit.Round(inner, WebUi.Hex(0x09112a), WebUi.Hex(0x09112a), 3);
            fetch.gameObject.AddComponent<Touched>().show = state => { ground.top = ground.bottom = state > 0 ? WebUi.Hex(0x343b4c) : WebUi.Hex(0x09112a); ground.SetVerticesDirty(); };
            WebUi.Draw(fetch, "ui/home-load", 10, 5, 16, 15);
            var says = Thick(Wide(WebUi.Say(fetch, "资源下载", 30.4f, -1, 62, 26, 13, 0xffffff), 1.03f), 0.3f);
            // It grows with its words to the left and is gone once everything is here; the money moves with it.
            float usual = WebInk.Long(says);
            void Tells()
            {
                string text = ResourceLabel();
                fetch.gameObject.SetActive(text != null);
                says.text = text ?? "";
                float more = text == null ? -142 : (WebInk.Long(says) - usual) * 1.03f;
                wallet.anchoredPosition = new Vector2(-more, 0);
                if (text == null) return;
                fetch.anchoredPosition = new Vector2(load - more, -7);
                fetch.sizeDelta = new Vector2(93 + more, 26);
                // The browser has the frame on whole pixels.
                float scale = fetch.lossyScale.y, line = Mathf.Max(1, Mathf.Floor(scale + 0.01f)) / scale;
                Vector2 Whole(float x, float y) { var at = fetch.TransformPoint(x, y, 0); return fetch.InverseTransformPoint(Mathf.Round(at.x), Mathf.Round(at.y), at.z); }
                Vector2 from = Whole(0, 0), size = Whole(93 + more, -25) - from;
                (edge.anchoredPosition, edge.sizeDelta) = (from, new Vector2(size.x, -size.y));
                (inner.anchoredPosition, inner.sizeDelta) = (from + new Vector2(line, -line), new Vector2(size.x - 2 * line, -size.y - 2 * line));
            }
            Tells();
            Repeats.Add(bar, 0.5f, Tells);
        }

        /// <summary>The line on top anew: what it tells of the account has changed.</summary>
        void Renew()
        {
            asked = -60;  // the events are read again as well: what was taken there has no mark any more
            if (!page || !server.LoggedIn || page.Find("Top") is not { } old) return;
            int at = old.GetSiblingIndex();
            UnityEngine.Object.DestroyImmediate(old.gameObject);
            Purse();
            page.Find("Top").SetSiblingIndex(at);
        }

        static Texture2D expLight;

        static string Batteries(Batteries own)
        {
            if (own == null) return null;
            string text = $"活动 {own.activity:N0} / 付费 {own.paid:N0}";
            if (own.expiring == 0 || own.expiresAt == 0) return text;
            var end = DateTimeOffset.FromUnixTimeMilliseconds(own.expiresAt - 1).ToOffset(TimeSpan.FromHours(8));
            return $"{GameLanguage.Translate(text)}\n其中有{own.expiring:N0}个活动电池到期删除时间为{end.Year}/{end.Month}/{end.Day} 23:59:59，请提前使用";
        }

        // ---- the account

        void ShowOwner()
        {
            var window = Dialog("账号信息", "home-account");
            var live = WebUi.Box("Live", window, 0, 0, 1600, 900);
            void Fill()
            {
                foreach (Transform old in live) UnityEngine.Object.Destroy(old.gameObject);
                var me = server.Me;
                long done = Math.Max(0, me.progress.exp - me.progress.levelExp), whole = Math.Max(1, me.progress.nextLevelExp - me.progress.levelExp);
                string[] values =
                {
                    me.account.username, $"Lv.{me.progress.level} {GameLanguage.Translate(me.progress.gloveName)}".Trim(),
                    me.progress.nextLevelExp > 0 ? $"{done:N0} / {whole:N0}（累计 {me.progress.exp:N0}）" : $"{me.progress.exp:N0}（已满级）",
                    me.wallet.coupon.ToString("N0"), me.wallet.lucci.ToString("N0"), me.wallet.koin.ToString("N0"),
                    $"比赛 {me.stats.races:N0} 场 · 冠军 {me.stats.wins:N0} · 前三 {me.stats.podiums:N0} · 积分 {me.stats.points:N0}",
                    me.account.createdAt > 0 ? DateTimeOffset.FromUnixTimeMilliseconds(me.account.createdAt).LocalDateTime.ToString("yyyy-MM-dd") : "未知",
                };
                for (int i = 0; i < values.Length; i++)
                {
                    var value = WebUi.Say(live, "", 684, 274 + i * 30, 334, 24, 15, Navy);
                    Wrap(value.Literal(i == 0), i == 0 ? values[i] : GameLanguage.Translate(values[i]), 334);
                    value.lineSpacing = 19 / (value.font.lineHeight * 15f / value.font.fontSize);
                }
            }
            Fill();
            WebUi.Fill(window, 684, 533, 188, 30, WebUi.Hex(0xa6b2c0));
            WebUi.Fill(window, 685, 534, 186, 28, Color.white);
            var focus = Focus(window, 683, 532, 190, 32);
            var name = WebUi.Type(window, "昵称", 684, 533, 188, 30, 16, 0x486aa3, limit: 16);
            (name.stays, name.inset) = (true, 4);
            Heard.Of(name, false, false);
            name.textComponent.fontStyle = FontStyle.Bold;
            name.textComponent.rectTransform.anchoredPosition = new Vector2(4, 0);
            name.text = server.Me.account.nickname;
            name.show = focus.gameObject.SetActive;
            var word = WebUi.Say(window, "", 684, 568, 334, 22, 13, 0xcd2d23);
            void Answer(string text, bool good) => (word.text, word.color) = (text, WebUi.Hex(good ? 0x289640 : 0xcd2d23));
            bool renaming = false;
            async void Rename()
            {
                if (renaming) return;
                string wanted = name.text;
                if (wanted == "" || wanted != wanted.Trim()) { Answer("昵称不能为空，且首尾不能有空格。", false); return; }
                if (new System.Globalization.StringInfo(wanted).LengthInTextElements > 16) { Answer("昵称最多 16 个字。", false); return; }
                if (wanted.Any(one => char.IsControl(one) || one is '<' or '>')) { Answer("昵称不能包含控制字符或尖括号。", false); return; }
                if (wanted == server.Me.account.nickname) { Answer("昵称没有变化。", false); return; }
                renaming = true;
                name.interactable = false;
                Answer("正在修改…", true);
                string text = "昵称已修改。";
                bool good = false;
                try { await server.Rename(wanted); good = true; }
                catch (ServerException refused) { text = refused.Code == "NICKNAME_TAKEN" ? "昵称已被使用。" : refused.Message; }
                renaming = false;
                if (!server.LoggedIn) { home(); return; }
                if (!window) return;
                name.interactable = true;
                Answer(text, good);
                if (!good) return;
                Fill();
                Renew();
            }
            name.onSubmit.AddListener(_ => { PageSounds.Play(PageSounds.Kind.click); Rename(); });
            // The browser gives nothing the focus back here; Tab begins anew.
            void Leave() { Shut(); Renew(); (onPage.name, onPage.next) = (null, PlayField); }
            WebUi.Press(window, "修改昵称", 882, 532, 132, 30, Rename, "home-acc-name");
            WebUi.Press(window, "关闭", 664, 617, 132, 40, Leave, "home-acc-close");
            WebUi.Press(window, "退出登录", 804, 617, 132, 40, LogOut, "home-acc-out");
            var keys = WebFocus.Add(window, new FocusOn { name = "关闭", first = "昵称", lit = true }, () => Named(window, "关闭", "退出登录", "昵称", "修改昵称"));
            window.gameObject.AddComponent<HomeKeys>().Set(Leave, () => keys.Press());
        }

        // ---- logging out: the login comes over the page, which stays

        RectTransform behind;

        void LogOut() => LeaveRooms(() => Run(async () =>
        {
            await server.Leave();
            CloseMenu();
            Shut();
            LoginOver();
        }));

        /// <summary>The page goes on behind the login: its pictures turn, the tips stay.</summary>
        void LoginOver()
        {
            Rest();
            behind = page;
            Gate();
        }
    }
}
