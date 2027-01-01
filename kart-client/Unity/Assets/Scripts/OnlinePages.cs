using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>The pages that need the server: account, shop and inventory here; title, login, new driver and lobby in Lobby.cs.</summary>
    public partial class OnlinePages
    {
        const float Left = Menus.Left, Inner = Menus.SideWidth + 30;
        static readonly (string id, string name, string sign, Color color)[] currencies =
            { ("coupon", "点券", "券", new Color(0.25f, 0.55f, 1)), ("lucci", "金币", "金", new Color(0.98f, 0.68f, 0.08f)), ("koin", "K币", "K", new Color(0.95f, 0.38f, 0.42f)) };
        // Taking these off would leave the driver without a kart, a body or a colour.
        static readonly int[] always = { 1, 2, Server.KartSlot, 70 };

        private protected readonly Menus menus;
        private protected readonly Action home;
        private protected readonly Server server = new();
        internal Server DevAccount => server;
        private protected RectTransform page, dialog, toast;
        bool busy;
        ScrollRect grid;
        Action showRows;
        private protected string tab = "recommand", sub = "new", search = "";
        private protected int kind;  // the inventory's category, 0 for all

        public static OnlinePages Create(Menus menus, Action home) => menus is DesktopMenus ? new DesktopPages(menus, home) : new OnlinePages(menus, home);

        private protected OnlinePages(Menus menus, Action home)
        {
            this.menus = menus;
            this.home = home;
            menus.Lobby = StartScreen;
            WatchTalks();
            server.Raised += Risen;
        }

        // ---- plumbing

        /// <summary>One request at a time; a refusal is told and an ended login leads to the login page.</summary>
        private protected async void Run(Func<Awaitable> work)
        {
            if (busy) return;
            busy = true;
            try { await work(); }
            catch (ServerException refused)
            {
                if (refused.EndsLogin) home();  // which is the title now
                Tell(refused.Message);
            }
            catch (Exception error) { Debug.LogException(error); Tell("出错了，请重试"); }
            finally { busy = false; }
        }

        RectTransform Begin(string title, Action backTo, bool literal = false)
        {
            dialog = null;
            page = menus.Begin(title, WindowFirst(backTo), Menus.Behind.Page, literal);
            if (toast) toast.SetAsLastSibling();
            return page;
        }

        /// <summary>The way back, which is also the phone's own key: out of an open window before out of the page.</summary>
        Action WindowFirst(Action backTo) => () => { if (dialog) Close(); else backTo(); };

        private protected virtual async void Tell(string text)
        {
            if (toast) UnityEngine.Object.Destroy(toast.gameObject);
            var mine = toast = At("Toast", menus.Safe, menus.InLobby ? new Vector2(0.5f, 1) : Bottom, new Vector2(0, menus.InLobby ? -110 : 28), new Vector2(Mathf.Max(360, text.Length * 32 + 80), 72));
            Round(mine, new Color(0.08f, 0.12f, 0.26f, 0.96f), new Color(0.08f, 0.12f, 0.26f, 0.96f), 12);
            Label(text, mine, Center, Vector2.zero, mine.sizeDelta, 28, TextAnchor.MiddleCenter, Color.white);
            await Awaitable.WaitForSecondsAsync(3);
            if (mine) UnityEngine.Object.Destroy(mine.gameObject);
        }

        /// <summary>What went wrong with a room or a race.</summary>
        private protected virtual void Trouble(string text) => Tell(text);

        private protected virtual void Risen(Progress now) => Higher(now, Tell);

        /// <summary>A new level is told on the page, or over the race that hides the pages.</summary>
        private protected void Higher(Progress now, Action<string> tell)
        {
            string text = $"升级啦！Lv.{now.level}{(string.IsNullOrEmpty(now.gloveName) ? "" : $" · {GameLanguage.Translate(now.gloveName)}")}";
            if (menus.Safe.gameObject.activeInHierarchy) tell(text); else GameWindow.Toast(RaceGame.Current.Hud.transform, text, 5);
        }

        private protected void Hush() { if (toast) UnityEngine.Object.Destroy(toast.gameObject); }

        /// <summary>Takes up the login of the last time.</summary>
        /// <summary>Whether F6 to F8 switch the sounds on what is shown now.</summary>
        internal virtual bool SoundKeys => false;

        public virtual async Awaitable Resume()
        {
            if (!server.HasToken) return;
            // Reconnecting and downloading the last track are independent of installing an update.
            ShowTitle();
            var shade = new Color(0.04f, 0.07f, 0.18f, 0.68f);
            var wait = Over(shade, shade, false);
            Label("正在恢复登录…", wait, Center, Vector2.zero, new Vector2(520, 80), 34, TextAnchor.MiddleCenter, Color.white);
            RaceGame.Current.FirstPageReady();
            try { await Arrive(); }
            catch (ServerException refused) { Tell(refused.Message); }
            finally { if (wait) UnityEngine.Object.Destroy(wait.gameObject); }
        }

        private protected async Awaitable Arrive()
        {
            await server.Refresh();
            if (server.Me.onboarded) await server.LoadOwned();
        }

        /// <summary>Hands in a finished time attack for experience and lucci.</summary>
        public async void Settle(string track, SoloMode mode, int finishMs, string kart, int crashes, int boosters) =>
            await HandIn(new Run { requestId = Guid.NewGuid().ToString() }, track, mode, new SoloOutcome { ms = finishMs, crashes = crashes, boosters = boosters }, kart);

        private protected async Awaitable<SettledRace> HandIn(Run run, string track, SoloMode mode, SoloOutcome outcome, string kart)
        {
            if (!server.LoggedIn) return null;
            int worn = Worn(Server.KartSlot);
            (run.trackId, run.elapsedMs, run.crashCount, run.boosterCount, run.speed, run.booster) = (track, outcome.ms, outcome.crashes, outcome.boosters, mode.speed, mode.team ? 1 : 0);
            run.kart = new RunKart { itemId = worn, systemKey = worn == 0 ? "practiceKart" : "", name = kart };
            for (int attempt = 0; attempt < 3; attempt++)
            {
                try
                {
                    var settled = await server.Settle(run);
                    menus.ShowReward(settled.exp + settled.lucci > 0 ? $"获得 经验 +{settled.exp}  金币 +{settled.lucci}" : "今天的奖励已领满", settled.exp, settled.lucci);
                    return settled;
                }
                catch (ServerException refused) when (refused.Retry && refused.Code != "TOO_MANY_ATTEMPTS") { menus.ShowReward("正在重试领取奖励…"); }
                catch (ServerException refused) { menus.ShowUnpaid(Unpaid(refused)); return null; }
                await Awaitable.WaitForSecondsAsync(2);
            }
            menus.ShowUnpaid("数据服务暂时不可用，请稍后再试。");
            return null;
        }

        /// <summary>Why nothing was given for a run (timeattack/timeattack-settle.ts of the web client), null where nothing is said.</summary>
        static string Unpaid(ServerException refused) => refused.Code switch
        {
            "TOO_MANY_ATTEMPTS" or "INVALID_TRACK" => null,
            "INVALID_ELAPSED_MS" => "成绩时间无效，本次不发放奖励。",
            "NO_RANKED_ENTRY" => "本局没有排位入场记录，成绩不计入排名。",
            "INVALID_COMPETITIVE_RUN" => "本局不符合竞争排位赛条件，成绩未计入排行。",
            "SEASON_CLOSED" => "本周竞争排位赛已结束，成绩未计入排行。",
            "INVALID_REPLAY" => "录像无效，本局成绩未能上传。",
            "INVALID_REQUEST_ID" => "结算请求无效，请重新完成一次比赛。",
            "REQUEST_ID_CONFLICT" => "结算请求编号冲突，本次不发放奖励。",
            _ => refused.Message,
        };

        // ---- the money on top of the pages

        private protected int Worn(int category) => server.Equipped.TryGetValue(category, out int item) ? item : 0;

        static void Coin(Transform parent, Vector2 corner, Vector2 position, float size, string currency)
        {
            var (_, _, sign, color) = Currency(currency);
            var disc = At("Coin", parent, corner, position, new Vector2(size, size));
            Framed(disc, Color.Lerp(color, Color.white, 0.55f), Color.Lerp(color, Color.white, 0.2f), color, size / 2, Mathf.Max(2, size * 0.08f));
            Label(sign, disc, Center, Vector2.zero, disc.sizeDelta, (int)(size * 0.56f), TextAnchor.MiddleCenter, Color.white);
        }

        void Money(float right)
        {
            if (!server.LoggedIn) return;
            for (int i = 0; i < 3; i++)
            {
                string id = currencies[2 - i].id;
                var one = At(currencies[2 - i].name, page, TopRight, new Vector2(right - i * 176, -20), new Vector2(166, 46));
                Coin(one, new Vector2(0, 0.5f), Vector2.zero, 40, id);
                Label(Amount(id).ToString("N0"), one, TopLeft, new Vector2(48, 0), new Vector2(118, 46), 27, TextAnchor.MiddleLeft, Color.white).Fitted().Outlined(new Color(0.08f, 0.14f, 0.32f, 0.9f), 1.5f);
            }
        }

        private protected long Amount(string currency) => currency == "coupon" ? server.Me.wallet.coupon : currency == "lucci" ? server.Me.wallet.lucci : server.Me.wallet.koin;
        static (string id, string name, string sign, Color color) Currency(string id) => id == "rp" ? (id, "RP", "RP", new Color(0.45f, 0.4f, 0.95f)) : currencies.First(currency => currency.id == id);

        // ---- account

        /// <summary>Also available before signing in. Each language keeps its own name.</summary>
        static void PhoneLanguages(Transform parent, Vector2 corner, Vector2 at, Action redraw)
        {
            var row = At("Languages", parent, corner, at, new Vector2(484, 72));
            for (int i = 0; i < GameLanguage.Names.Length; i++)
            {
                int index = i;
                Push(row, GameLanguage.Names[i], TopLeft, new Vector2(166 * i, 0), new Vector2(152, 72),
                    i == GameLanguage.Index ? Look.Main : Look.Second, 30, () =>
                    {
                        if (index == GameLanguage.Index) return;
                        GameLanguage.Select(index);
                        redraw();
                    });
            }
        }

        void ShowAccount()
        {
            var screen = Begin("我的账号", home);
            Money(-24);
            var me = server.Me;
            var both = At("Both", screen, Center, new Vector2(0, 20), new Vector2(1074, 552));
            var card = At("Card", both, TopLeft, Vector2.zero, new Vector2(330, 552));
            Body(card, Pale, new Color(0.3f, 0.5f, 0.95f));
            Label(me.account.nickname, card, new Vector2(0.5f, 1), new Vector2(0, -4), new Vector2(310, 40), 28, TextAnchor.MiddleCenter, Color.white).Literal().Fitted();
            ItemPicture.Show(card, Center, new Vector2(0, 0), new Vector2(290, 330), 1, Worn(1) > 0 ? Worn(1) : 2, "person");
            Tag(card, $"Lv. {me.progress.level}");
            var lines = new[]
            {
                ("账号名", me.account.username), ("手套", me.progress.gloveName),
                ("经验", me.progress.nextLevelExp > 0 ? $"{me.progress.exp:N0} / {me.progress.nextLevelExp:N0}" : $"{me.progress.exp:N0}"),
                ("联机战绩", $"{me.stats.races} 场，{me.stats.wins} 胜，{me.stats.podiums} 次前三"), ("服务器", server.Address),
            };
            var sheet = Menus.Sheet(both, "车手资料", TopRight, Vector2.zero, new Vector2(720, 552));
            for (int i = 0; i < lines.Length; i++)
            {
                Label(lines[i].Item1, sheet, TopLeft, new Vector2(36, -66 - i * 62), new Vector2(150, 60), 26, TextAnchor.MiddleLeft, new Color(0.4f, 0.47f, 0.68f));
                Label(lines[i].Item2, sheet, TopLeft, new Vector2(200, -66 - i * 62), new Vector2(490, 60), 29, TextAnchor.MiddleLeft, Ink).Literal(i == 0).Fitted();
            }
            Push(sheet, "修改昵称", TopLeft, new Vector2(36, -382), new Vector2(212, 70), Look.Main, 28, EditNickname);
            Push(sheet, "设置", TopLeft, new Vector2(262, -382), new Vector2(188, 70), Look.Second, 28, ShowPhoneSettings);
            Push(sheet, "删除账号", TopRight, new Vector2(-36, -382), new Vector2(220, 70), Look.Second, 26, RemoveAccount);
            Label("语言", sheet, TopLeft, new Vector2(36, -460), new Vector2(150, 72), 26, TextAnchor.MiddleLeft, Dim);
            PhoneLanguages(sheet, TopLeft, new Vector2(200, -460), ShowAccount);
            // All four actions fit beside one another on a 4:3 tablet as well as a wide phone.
            float width = Mathf.Min(240, (screen.rect.width - 2 * Left - 54) / 4.8f);
            float petWidth = DriveInput.HasTouch ? 1.8f * width : 500;
            if (DriveInput.HasTouch)
                Push(screen, "自定义按键", BottomLeft, new Vector2(Left + petWidth + 18, 36), new Vector2(width, 88), Look.Main, 31, () => menus.ShowTouchLayout(ShowAccount));
            Push(screen, $"局内显示自己的飞行宠物：{(RiderWear.PetInRace ? "开" : "关")}", BottomLeft, new Vector2(Left, 36), new Vector2(petWidth, 88), Look.Second, 28, () =>
            {
                TogglePet();
                ShowAccount();
            });
            if (!me.onboarded) Push(screen, "领取礼包", BottomRight, new Vector2(-Left - width - 18, 36), new Vector2(width, 88), Look.Main, 32, ShowCreate);
            else Push(screen, "刷新", BottomRight, new Vector2(-Left - width - 18, 36), new Vector2(width, 88), Look.Second, 32, () => Run(async () => { await server.Refresh(); ShowAccount(); }));
            Push(screen, "退出登录", BottomRight, new Vector2(-Left, 36), new Vector2(width, 88), Look.Second, 32, () => Run(async () => { await server.Leave(); home(); Tell("已退出登录"); }));
        }

        // ---- cards

        /// <summary>The blue body of a card with its dots, and the coloured strip for the name.</summary>
        static Slant Body(RectTransform card, Color border, Color head)
        {
            var inside = Framed(card, border, new Color(0.3f, 0.46f, 0.86f), new Color(0.17f, 0.24f, 0.55f), 7, 2.5f);
            Cover(inside, Pattern.Kind.Dots, 11, new Color(0.65f, 0.85f, 1, 0.22f), Pattern.Fade.Up, 0, 4);
            var strip = At("Strip", card, TopLeft, new Vector2(2.5f, -2.5f), new Vector2(card.sizeDelta.x - 5, 42));
            Shape(strip, head, Color.Lerp(head, new Color(0.17f, 0.24f, 0.55f), 0.45f));
            return card.GetComponent<Slant>();
        }

        /// <summary>The slanted tag in the lower right corner: how long it is owned.</summary>
        static void Tag(RectTransform card, string text)
        {
            var tag = At("Tag", card, BottomRight, new Vector2(-2.5f, 2.5f), new Vector2(Mathf.Max(80, text.Length * 19 + 34), 36));
            Shape(tag, new Color(0.35f, 0.65f, 1), new Color(0.25f, 0.5f, 0.95f), 0, 16);
            Label(text, tag, Center, new Vector2(5, 0), tag.sizeDelta, 22, TextAnchor.MiddleCenter, Color.white);
        }

        /// <summary>The yellow flag under the name: new, popular.</summary>
        static Text Flag(RectTransform card, string text)
        {
            var flag = At("Flag", card, TopLeft, new Vector2(2.5f, -48), new Vector2(text.Length * 23 + 32, 32));
            Shape(flag, new Color(1, 0.95f, 0.45f), new Color(1, 0.86f, 0.2f), 14);
            return Label(text, flag, TopLeft, new Vector2(10, 0), flag.sizeDelta, 21, TextAnchor.MiddleLeft, Brown);
        }

        static void InUse(RectTransform card)
        {
            var strip = At("InUse", card, Bottom, new Vector2(0, 46), new Vector2(150, 34));
            Shape(strip, new Color(1, 0.62f, 0.1f, 0.95f), new Color(0.95f, 0.42f, 0.05f, 0.95f), 14, 14);
            Label("使用中", strip, Center, Vector2.zero, strip.sizeDelta, 23, TextAnchor.MiddleCenter, Color.white, true);
        }

        static Color Rank(ShopItem item) => item.engineGrade switch
        {
            9 => new Color(0.66f, 0.32f, 0.88f), 8 => new Color(0.86f, 0.52f, 0.16f), >= 6 => new Color(0.28f, 0.52f, 0.98f), > 0 => new Color(0.42f, 0.55f, 0.72f),
            _ => new Color(0.26f, 0.5f, 0.95f),
        };

        /// <summary>The name on the strip of a card; a long one in two lines rather than in tiny letters.</summary>
        static void CardName(RectTransform card, string name, int size)
        {
            float width = card.sizeDelta.x - 14;
            var text = Label(name, card, new Vector2(0.5f, 1), new Vector2(0, -3), new Vector2(width, 40), size, TextAnchor.MiddleCenter, Color.white);
            if (text.preferredWidth / size * 19 > width) (text.rectTransform.anchoredPosition, text.rectTransform.sizeDelta, text.lineSpacing) = (new Vector2(0, 5), new Vector2(width, 56), 0.75f);
            text.Fitted();
        }

        static Slant ItemCard(RectTransform card, ShopItem item, float below, string name = null)
        {
            var size = card.sizeDelta;
            var body = Body(card, Pale, Rank(item));
            CardName(card, name ?? item.name, 24);
            ItemPicture.Show(card, new Vector2(0.5f, 1), new Vector2(0, -50), new Vector2(size.x - 24, size.y - 58 - below), item.category, item.itemId, item.kind);
            return body;
        }

        // ---- shop

        private protected bool NeedsStarter()
        {
            if (server.Me.onboarded) return false;
            ShowCreate();
            Tell("先领取新车手礼包");
            return true;
        }

        private protected virtual void OpenShop()
        {
            if (NeedsStarter()) return;
            Run(async () =>
            {
                var from = page;
                if (server.Catalog == null) Tell("正在读取商城…");
                await server.LoadCatalog();
                await server.LoadOwned();
                if (page == from) { Hush(); ShowShop(); }
            });
        }

        private protected IEnumerable<ShopItem> Goods(ShopTab shown, string sub)
        {
            var part = shown.subTabs?.FirstOrDefault(s => s.id == sub);
            string[] cards = part != null ? part.cardItems : shown.subTabs is { Length: > 0 } ? shown.subTabs.SelectMany(s => s.cardItems).ToArray() : shown.cardItems;
            // The original's own cards come first, in their order; its recommendation page has nothing else.
            var first = (cards ?? Array.Empty<string>()).Distinct().Where(server.Items.ContainsKey).Select(key => server.Items[key]).ToList();
            if (shown.id == "recommand") return first;
            var known = first.ToHashSet();
            return first.Concat(server.Catalog.items.Where(item => item.shopCategory == shown.id && !known.Contains(item)
                && (part == null || item.shopSubCategory == sub || item.shopSubCategories?.Contains(sub) == true)));
        }

        private protected static bool Matches(string name, string wanted) => name.IndexOf(wanted, StringComparison.OrdinalIgnoreCase) >= 0;

        private protected virtual void ShowShop()
        {
            var screen = Begin("商城", home);
            Money(-24);
            var tabs = server.Catalog.shopTabs.Where(t => t.id != "package").ToArray();  // packages are not sold
            var shown = tabs.FirstOrDefault(t => t.id == tab) ?? tabs[0];
            menus.Sidebar(tabs.Select(t => (t.id, t.name)).ToArray(), search == "" ? shown.id : null, id =>
            {
                search = "";
                tab = id;
                sub = tabs.First(t => t.id == id).defaultSubTab ?? "";
                ShowShop();
            });
            Push(screen, "领取点券", BottomLeft, new Vector2(18, 24), new Vector2(174, 62), Look.Main, 27, ClaimFree);

            var parts = new List<(string id, string name)>();
            if (!string.IsNullOrEmpty(shown.allSubTab)) parts.Add(("", shown.allSubTab));
            parts.AddRange((shown.subTabs ?? Array.Empty<ShopSubTab>()).Where(s => Goods(shown, s.id).Any()).Select(s => (s.id, s.name)));
            if (parts.Count == 0) parts.Add(("", "全部"));
            Parts(parts, search == "" ? sub : null, id => { search = ""; sub = id; ShowShop(); });
            Find(search, text => { search = text; ShowShop(); });

            var goods = (search != "" ? server.Catalog.items.Where(item => Matches(item.name, search)) : Goods(shown, sub)).ToArray();
            ShowShopGrid(goods);
        }

        static string ShopMark(ShopItem item) => item.marks == null ? null : item.marks.Contains("new") ? "新品"
            : item.marks.Contains("hot") ? "热门" : item.marks.Contains("discount") ? "折扣" : null;

        static Text ShopPrice(RectTransform card, string currency)
        {
            var price = At("Price", card, Bottom, new Vector2(0, 2.5f), new Vector2(card.sizeDelta.x - 5, 48));
            if (currency == null)
            {
                Shape(price, new Color(0.4f, 0.7f, 1), new Color(0.28f, 0.55f, 0.98f));
                return Label("已拥有", price, Center, Vector2.zero, price.sizeDelta, 26, TextAnchor.MiddleCenter, Color.white);
            }
            Shape(price, Yellow, YellowDeep);
            Cover(price, Pattern.Kind.Stripes, 44, new Color(1, 1, 1, 0.16f), Pattern.Fade.None);
            Coin(price, new Vector2(0, 0.5f), new Vector2(12, 0), 34, currency);
            return Label("", price, Center, new Vector2(14, 0), price.sizeDelta, 29, TextAnchor.MiddleCenter, Brown);
        }

        /// <summary>The row of parts under the bar, over a line.</summary>
        void Parts(List<(string id, string name)> parts, string chosen, Action<string> choose)
        {
            Canvas.ForceUpdateCanvases();
            // Wide enough for the words; closer together where the screen is narrow, and smaller where that is not enough. The search stands beside them.
            static float Wide(string words) => words.Sum(letter => letter < 0x2e80 ? 0.56f : 1);
            float at = Inner, room = page.rect.width - Inner - 18 - 260, all = parts.Sum(part => Wide(part.name));
            int px = Mathf.Min(25, Mathf.FloorToInt((room - 8 * parts.Count) / all));
            float space = Mathf.Clamp((room - all * px) / parts.Count, 8, 56);
            foreach (var (id, name) in parts)
            {
                float wide = Wide(name) * px + space;
                var part = At("Part", page, TopLeft, new Vector2(at, -96), new Vector2(wide - 2, 54));
                at += wide;
                bool on = id == chosen;
                Clickable(on ? Round(part, Paper, PaperDeep, 6) : Shape(part, Color.clear, Color.clear), () => choose(id));
                Label(name, part, Center, Vector2.zero, new Vector2(wide, 54), px, TextAnchor.MiddleCenter, on ? Ink : Color.white);
            }
            var line = At("Line", page, TopLeft, new Vector2(Inner, -152), new Vector2(0, 2));
            line.anchorMax = Vector2.one;
            line.offsetMin = new Vector2(Inner, -154); line.offsetMax = new Vector2(-18, -152);
            Shape(line, new Color(1, 1, 1, 0.3f), new Color(1, 1, 1, 0.3f));
        }

        void Find(string now, Action<string> search)
        {
            var find = Field(page, TopRight, new Vector2(-18, -96), new Vector2(240, 50), "搜索名字", limit: 20);
            find.text = now;
            find.onEndEdit.AddListener(text => { if (text.Trim() != now && find) search(text.Trim()); });
        }

        private protected virtual void ClaimFree() => Run(async () =>
        {
            var gift = await server.FreeCoupons();
            if (!gift.enabled) throw new ServerException("SHOP_CLAIM_CLOSED");
            var from = page;
            string request = Guid.NewGuid().ToString();
            try { await server.ClaimFreeCoupons(request); }
            catch (ServerException refused) when (refused.Code == "NETWORK_ERROR") { await server.ClaimFreeCoupons(request); }
            if (page == from) { if (menus.AtHome) home(); else ShowShop(); }
            Tell("已领取 " + string.Join("  ", new[] { (gift.coupon, "点券"), (gift.lucci, "金币"), (gift.koin, "K币") }.Where(g => g.Item1 > 0).Select(g => $"{GameLanguage.Translate(g.Item2)} +{g.Item1:N0}")));
        });

        static RectTransform GridView(RectTransform parent, float left, float below, float under)
        {
            var view = Stretch("Grid", parent);
            view.offsetMin = new Vector2(left, under);
            view.offsetMax = new Vector2(-18, -below);
            view.gameObject.AddComponent<RectMask2D>();
            Shape(view, Color.clear, Color.clear).raycastTarget = true;  // also drag between the cards
            return view;
        }

        static RectTransform GridContent(RectTransform view, int count, float height, float least, out int columns, out int rows, out float cell)
        {
            Canvas.ForceUpdateCanvases();
            float width = view.rect.width - 8;
            columns = Mathf.Max(1, Mathf.FloorToInt((width + 14) / least));
            rows = (count + columns - 1) / columns;
            cell = (width + 14) / columns;
            return At("Content", view, TopLeft, Vector2.zero, new Vector2(width, rows * height + 30));
        }

        /// <summary>A scrolling field of cards. Only the rows in sight exist, as a tab may hold thousands. The `main` one of a page is what Again keeps the place of.</summary>
        void Grid(int count, string empty, float below, float height, Action<RectTransform, int> fill, float left = Inner, float least = 234, RectTransform into = null, float under = 0, bool main = false)
        {
            main |= !into;
            if (main) grid = null;
            var view = GridView(into ? into : page, left, below, under);
            if (count == 0) { Label(empty, view, Center, Vector2.zero, new Vector2(700, 60), 32, TextAnchor.MiddleCenter, Soft); return; }
            var content = GridContent(view, count, height, least, out int columns, out int rows, out float cell);
            float width = content.sizeDelta.x;
            var scroll = view.gameObject.AddComponent<ScrollRect>();
            scroll.content = content;
            scroll.viewport = view;
            scroll.horizontal = false;
            scroll.scrollSensitivity = 40;
            var shown = new Dictionary<int, GameObject>();
            void Show()
            {
                int from = Mathf.Max(0, Mathf.FloorToInt(content.anchoredPosition.y / height)), to = Mathf.Min(rows - 1, from + Mathf.CeilToInt(view.rect.height / height));
                foreach (int gone in shown.Keys.Where(row => row < from || row > to).ToArray()) { UnityEngine.Object.Destroy(shown[gone]); shown.Remove(gone); }
                for (int row = from; row <= to; row++)
                {
                    if (shown.ContainsKey(row)) continue;
                    var line = At("Row", content, TopLeft, new Vector2(0, -row * height), new Vector2(width, height));
                    shown[row] = line.gameObject;
                    for (int i = row * columns; i < Mathf.Min(count, (row + 1) * columns); i++)
                        fill(At("Card", line, TopLeft, new Vector2(i % columns * cell, -6), new Vector2(cell - 14, height - 14)), i);
                }
            }
            scroll.onValueChanged.AddListener(_ => Show());
            Show();
            if (main) (grid, showRows) = (scroll, Show);
        }

        /// <summary>Draws a page with cards again at the place it was scrolled to.</summary>
        void Again(Action show)
        {
            float at = grid ? grid.content.anchoredPosition.y : 0;
            show();
            if (!grid) return;
            grid.content.anchoredPosition = new Vector2(0, Mathf.Clamp(at, 0, Mathf.Max(0, grid.content.rect.height - grid.viewport.rect.height)));
            showRows();
        }

        // ---- one item: buying, putting on, taking off

        private protected void Close()
        {
            if (submitting) return;
            if (dialog) UnityEngine.Object.Destroy(dialog.gameObject);
            (dialog, beneath) = (beneath, null);
            if (dialog) dialog.gameObject.SetActive(true);
            else if (looked != null) { looked = null; Fresh(); }
        }

        RectTransform beneath;
        /// <summary>Opens a window that gives the place back to the one of now when it is closed.</summary>
        void Upon(Action open)
        {
            if (dialog) dialog.gameObject.SetActive(false);
            (beneath, dialog) = (dialog, null);
            open();
        }

        /// <summary>A darkened page, also over the bar and the notch's margins. A press beside what is put on it closes it, unless that would lose what was typed.</summary>
        RectTransform Over(Color above, Color below, bool closes = true)
        {
            if (dialog) UnityEngine.Object.Destroy(dialog.gameObject);
            dialog = Stretch("Dialog", page);
            dialog.gameObject.AddComponent<Foremost>();
            dialog.offsetMin = new Vector2(-400, -200); dialog.offsetMax = new Vector2(400, 200);
            var shade = Shape(Stretch("Shade", dialog), above, below);
            shade.raycastTarget = true;
            if (closes) Clickable(shade, Close);
            return dialog;
        }

        /// <summary>A light card with a dark head and a cross.</summary>
        RectTransform Window(string title, RectTransform stage, Vector2 size, bool literalTitle = false)
        {
            var card = At("Item", stage, Center, new Vector2(0, -20), size);
            card.localScale *= Mathf.Min(1, (page.rect.width - 24) / size.x);
            Framed(card, new Color(0.5f, 0.75f, 1), Paper, PaperDeep, 12).GetComponent<Slant>().raycastTarget = true;
            Cover(card, Pattern.Kind.Checker, 110, new Color(0.3f, 0.5f, 0.9f, 0.05f), Pattern.Fade.Up, 0.4f, 4);
            var head = At("Head", card, TopLeft, new Vector2(3, -3), new Vector2(size.x - 6, 72));
            Shape(head, new Color(0.2f, 0.3f, 0.6f), Navy);
            Cover(head, Pattern.Kind.Checker, 60, new Color(1, 1, 1, 0.05f), Pattern.Fade.ToLeft, 0.4f);
            Label(title, head, TopLeft, new Vector2(30, 0), new Vector2(size.x - 190, 72), 38, TextAnchor.MiddleLeft, Color.white, true).Literal(literalTitle).Fitted();
            var cross = At("Close", head, TopRight, Vector2.zero, new Vector2(90, 72));
            Clickable(Shape(cross, Color.clear, Color.clear), Close);
            Label("×", cross, Center, new Vector2(0, 3), cross.sizeDelta, 60, TextAnchor.MiddleCenter, Color.white);
            return card;
        }

        /// <summary>Some uniforms fit only a few characters. Keep the account's character when previewing on a compatible one.</summary>
        private protected Outfit PreviewUniform(Outfit chosen, out string notice)
        {
            notice = null;
            if (chosen.Uniform <= 0) return chosen;
            int model = Content.UniformModel(chosen.Uniform, chosen.character);
            if (model == chosen.character) return chosen;
            if (model <= 0) { notice = "该道具暂时无法试穿预览"; return chosen; }
            var name = server.Items.GetValueOrDefault($"1:{model}")?.name ?? ItemPicture.Name(1, model);
            notice = string.IsNullOrWhiteSpace(name) || name.EndsWith($" ({model})", StringComparison.Ordinal)
                ? "当前角色不能穿这套服装，已用其他角色试穿"
                : $"当前角色不能穿这套服装，试穿角色为{name}";
            return chosen.With(1, model);
        }

        void ShowItem(ShopItem item, OwnedItem owned, Action refresh)
        {
            bool inventoryKart = owned != null && owned.category == Server.KartSlot && owned.itemId > 0 && owned.source != "starter";
            owned ??= server.Own(item.category, item.itemId);
            var shade = new Color(0.04f, 0.07f, 0.18f, 0.78f);
            var card = Window(item.name, Over(shade, shade), new Vector2(1090, 680));

            var show = At("Show", card, TopLeft, new Vector2(28, -98), new Vector2(400, 290));
            var inside = Framed(show, Pale, new Color(0.35f, 0.58f, 0.98f), new Color(0.18f, 0.26f, 0.6f), 8);
            Cover(inside, Pattern.Kind.Dots, 12, new Color(0.7f, 0.9f, 1, 0.25f), Pattern.Fade.Up, 0, 4);
            ItemPicture.Show(show, Center, Vector2.zero, new Vector2(360, 240), item.category, item.itemId, item.kind);
            string notice = null;
            if (item.category is RiderWear.UniformSlot or RiderWear.GroundPetSlot && show.Find("Picture") is RectTransform fallback)
            {
                var look = Dressed.With(item.category, item.itemId);
                if (item.category == RiderWear.UniformSlot) look = PreviewUniform(look, out notice);
                show.gameObject.AddComponent<LiveCards>().Inspect(fallback, item, look, server.Address);
            }
            bool forever = owned != null && owned.expiresAt == 0 && !item.isAdditional;
            if (owned != null) Tag(show, owned.expiresAt > 0 ? Remaining(owned.expiresAt) : item.isAdditional ? $"{owned.quantity} 个" : "永久");
            var text = Label((item.desc ?? "").Replace("|", "\n"), card, TopLeft, new Vector2(30, -404), new Vector2(396, 250), 21, TextAnchor.UpperLeft, new Color(0.33f, 0.4f, 0.6f));
            text.supportRichText = false;
            text.Fitted();

            if (notice != null)
            {
                Label(notice, card, TopLeft, new Vector2(30, -396), new Vector2(396, 64), 22, TextAnchor.MiddleLeft, Ink).Fitted();
                text.rectTransform.anchoredPosition = new Vector2(30, -464);
                text.rectTransform.sizeDelta = new Vector2(396, 190);
            }
            if (inventoryKart)
            {
                text.rectTransform.sizeDelta = new Vector2(396, 155);
                Push(card, "删除车辆", BottomLeft, new Vector2(30, 26), new Vector2(396, 88), Look.Second, 30, () => RemoveKart(item, owned));
            }

            var offers = forever || item.offers == null ? Array.Empty<Offer>() : item.offers;
            var chosen = offers.FirstOrDefault(offer => offer.offerId == item.displayOfferId) ?? offers.FirstOrDefault();
            string request = Guid.NewGuid().ToString();
            Label(offers.Length > 0 ? owned == null ? "选择期限" : "已拥有，可以续期或加购" : owned != null ? "已永久拥有" : "现在买不到", card, TopLeft, new Vector2(460, -92), new Vector2(600, 44), 26, TextAnchor.MiddleLeft, new Color(0.33f, 0.4f, 0.6f));
            var list = At("Offers", card, TopLeft, new Vector2(460, -142), new Vector2(600, 420));
            var deal = At("Deal", card, BottomRight, new Vector2(-30, 26), new Vector2(600, 88));
            void Prices()
            {
                foreach (Transform old in list) UnityEngine.Object.Destroy(old.gameObject);
                foreach (Transform old in deal) UnityEngine.Object.Destroy(old.gameObject);
                float high = Mathf.Min(72, 420f / Mathf.Max(1, offers.Length));
                for (int i = 0; i < offers.Length; i++)
                {
                    var offer = offers[i];
                    var row = At("Offer", list, TopLeft, new Vector2(0, -i * high), new Vector2(600, high - 8));
                    bool on = offer == chosen;
                    Framed(row, on ? new Color(1, 0.72f, 0.1f) : new Color(0.68f, 0.77f, 0.94f), Color.white, on ? new Color(1, 0.96f, 0.8f) : new Color(0.93f, 0.95f, 1), 8, on ? 4 : 2);
                    Clickable(row.GetComponent<Slant>(), () => { chosen = offer; request = Guid.NewGuid().ToString(); Prices(); });
                    float middle = high - 8;
                    Label(offer.Term, row, TopLeft, new Vector2(24, 0), new Vector2(150, middle), 28, TextAnchor.MiddleLeft, Ink);
                    if (offer.minExp > 0) Label($"需经验 {offer.minExp:N0}", row, TopLeft, new Vector2(180, 0), new Vector2(200, middle), 21, TextAnchor.MiddleLeft, new Color(0.8f, 0.35f, 0.2f));
                    else if (!string.IsNullOrEmpty(offer.discountLabel)) Label($"{GameLanguage.Translate(offer.discountLabel)}  原价 {offer.originalPrice:N0}", row, TopLeft, new Vector2(180, 0), new Vector2(200, middle), 21, TextAnchor.MiddleLeft, new Color(0.9f, 0.4f, 0.1f));
                    Coin(row, new Vector2(1, 0.5f), new Vector2(-150, 0), 36, offer.currency);
                    Label($"{offer.price:N0}", row, TopRight, new Vector2(-24, 0), new Vector2(120, middle), 30, TextAnchor.MiddleRight, Ink);
                }
                bool enough = chosen != null && Amount(chosen.currency) >= chosen.price;
                if (chosen != null)
                    Push(deal, enough ? owned != null && !item.isAdditional ? "续期" : "购买" : "余额不足", TopRight, Vector2.zero, new Vector2(300, 88), enough ? Look.Main : Look.Off, 38, () => { if (enough) Buy(); else Tell("余额不足"); });
                if (owned != null && Usable(owned)) Push(deal, "使用", chosen != null ? TopLeft : TopRight, Vector2.zero, new Vector2(270, 88), Look.Second, 36, () => Use(item, owned, refresh));
                if (owned == null || !server.Equipped.TryGetValue(item.category, out int worn)) return;
                bool wearing = worn == item.itemId, removable = !always.Contains(item.category);
                Push(deal, !wearing ? "装备" : removable ? "卸下" : "使用中", chosen != null ? TopLeft : TopRight, Vector2.zero, new Vector2(270, 88),
                    wearing && !removable ? Look.Off : Look.Second, 36, () => { if (!wearing || removable) Wear(item, owned, !wearing, refresh); });
            }
            void Buy()
            {
                var offer = chosen;
                string id = request;  // the next press after a failure repeats the same request
                Run(async () =>
                {
                    await server.Buy(offer, id);
                    // Paid. A failure to read the inventory after this must not look like a failed purchase.
                    try { await server.LoadOwned(); }
                    catch (ServerException) { Close(); Tell("购买成功，但仓库没有刷新，请重新打开"); return; }
                    refresh();
                    Congratulate(item, offer, refresh);
                });
            }
            Prices();
        }

        void Wear(ShopItem item, OwnedItem owned, bool on, Action refresh) => Run(async () =>
        {
            await server.Equip(item.category, on ? item.itemId : 0, owned.systemKey);
            refresh();
            Tell(on ? $"已装备 {item.name}" : $"已卸下 {item.name}");
        });

        void Congratulate(ShopItem item, Offer offer, Action refresh)
        {
            var stage = Over(new Color(0.13f, 0.03f, 0.3f, 0.97f), new Color(0.3f, 0.08f, 0.55f, 0.97f));
            var glow = new Color(0.75f, 0.35f, 1);
            for (int side = -1; side <= 1; side += 2)
                for (int i = 0; i < 3; i++)
                {
                    // Arrows from both sides, pointing at what was bought.
                    var color = new Color(glow.r, glow.g, glow.b, 0.85f - i * 0.25f);
                    // The halves meet in the middle, which is the end nearest to the item.
                    const float width = 120, lean = 90;
                    float near = 210 + i * 175, away = side * lean;
                    float left = side > 0 ? near : -near - width;
                    void Half(float y, float from, float to, float slant) =>
                        Shape(At("Arrow", stage, Center, new Vector2((from + to) / 2, y), new Vector2(to - from, 150)), color, color, slant, slant);
                    Half(75, left, left + width + away, away);
                    Half(-75, left + away, left + width, -away);
                }
            var disc = At("Disc", stage, Center, Vector2.zero, new Vector2(330, 330));
            Round(disc, new Color(1, 0.9f, 1, 0.95f), new Color(0.75f, 0.5f, 1, 0.75f), 165);
            ItemPicture.Show(stage, Center, Vector2.zero, new Vector2(340, 240), item.category, item.itemId, item.kind);
            Label("恭喜获得", stage, Center, new Vector2(0, 280), new Vector2(900, 120), 84, TextAnchor.MiddleCenter, Color.white, true).Outlined(new Color(0.15f, 0.55f, 1), 4);
            Label($"{GameLanguage.Translate(item.name)}（{GameLanguage.Translate(offer.Term)}）", stage, Center, new Vector2(0, -210), new Vector2(900, 50), 34, TextAnchor.MiddleCenter, Color.white);
            var owned = server.Own(item.category, item.itemId);
            if (owned != null && server.Equipped.TryGetValue(item.category, out int worn) && worn != item.itemId)
                Push(stage, "立即装备", Center, new Vector2(0, -286), new Vector2(250, 76), Look.Main, 32, () => Wear(item, owned, true, refresh));
            Label("点击空白处继续", stage, Center, new Vector2(0, -376), new Vector2(900, 40), 25, TextAnchor.MiddleCenter, new Color(1, 1, 1, 0.75f));
        }

        private protected static string Remaining(long expiresAt)
        {
            double hours = (DateTimeOffset.FromUnixTimeMilliseconds(expiresAt) - DateTimeOffset.UtcNow).TotalHours;
            return hours >= 24 ? $"剩 {Math.Floor(hours / 24):0} 天" : $"剩 {Math.Max(1, Math.Ceiling(hours)):0} 小时";
        }

        // ---- inventory

        private protected virtual void OpenInventory()
        {
            if (NeedsStarter()) return;
            Run(async () =>
            {
                var from = page;
                if (server.Catalog == null) Tell("正在读取仓库…");
                await server.LoadCatalog();  // for the names
                await server.LoadOwned();
                if (page == from) { Hush(); ShowInventory(); }
            });
        }

        /// <summary>The practice kart and things no longer sold are not in the shop's list.</summary>
        private protected ShopItem Named(OwnedItem owned) => server.Items.TryGetValue($"{owned.category}:{owned.itemId}", out var item) ? item : new ShopItem
        {
            category = owned.category, itemId = owned.itemId, kind = owned.category == Server.KartSlot ? "kart" : "etc",
            name = owned.systemKey == "practiceKart" ? "练习用卡丁车 V1" : ItemPicture.Name(owned.category, owned.itemId) ?? $"物品 {owned.category}-{owned.itemId}", kartType = owned.systemKey == "practiceKart" ? 2 : 0,
        };

        private protected bool Wearing(OwnedItem o) => server.Equipped.TryGetValue(o.category, out int worn) && worn == o.itemId;

        private protected virtual void ShowInventory()
        {
            Begin("仓库", home);
            Money(-24);
            var present = server.Owned.Select(o => o.category).ToHashSet();
            var side = new List<(string id, string name)> { ("0", "全部") };
            side.AddRange(InventoryTabs.Kinds.Where(k => present.Contains(k.category)).Select(k => (k.category.ToString(), k.name)));
            if (present.Any(category => InventoryTabs.Shelf(category) < 0)) side.Add(("-1", "其他"));
            if (side.All(s => s.id != kind.ToString())) kind = 0;
            menus.Sidebar(side, kind.ToString(), id => { kind = int.Parse(id); ShowInventory(); }, 80);
            Label("装备会同步到网页版。服装需搭配适用角色，宠物与飞行宠物可以同时装备。", page, TopLeft, new Vector2(Inner, -92), new Vector2(900, 40), 22, TextAnchor.MiddleLeft, Soft);
            if (!Abroad) Push(page, "车库", BottomLeft, new Vector2(18, 24), new Vector2(174, 62), Look.Main, 27, ShowGarage);
            var items = server.Owned.Where(o => kind == 0 || o.category == kind || kind == -1 && InventoryTabs.Shelf(o.category) < 0).OrderByDescending(Wearing).ToArray();
            Grid(items.Length, "这里还是空的", 136, 262, (card, i) =>
            {
                var one = items[i];
                var item = Named(one);
                Clickable(ItemCard(card, item, 42), () => ShowItem(item, one, ShowInventory));
                if (Wearing(one)) InUse(card);
                Tag(card, one.expiresAt > 0 ? Remaining(one.expiresAt) : one.quantity > 1 ? $"{one.quantity} 个" : "永久");
            });
        }
    }

    /// <summary>Stays above what is added to the page later, when the server has answered.</summary>
    sealed class Foremost : MonoBehaviour { void LateUpdate() => transform.SetAsLastSibling(); }
}
