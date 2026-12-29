using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>幸运城 of the phone: 寻宝活动, 精品道具, BINGO2 with the logic of the desktop's (LotteryPlay.cs), and 概率; 福利 gives out the things of the day.</summary>
    partial class OnlinePages
    {
        static readonly (string id, string name)[] luckTabs = { ("treasureHunt", "寻宝活动"), ("gacha", "精品道具"), ("bingo", "BINGO2"), ("odds", "概率") };
        const string LuckTitle = "幸运城";
        static readonly Color Lit = new(1, 0.96f, 0.66f), Mint = new(0.55f, 0.95f, 0.75f);

        void OpenLuck(string tab, int itemId = 0)
        {
            if (NeedsStarter()) return;
            Close();
            Luck made = tab switch { "gacha" => new LuckGacha(this, itemId), "bingo" => new LuckBingo(this), "odds" => new LuckOdds(this), _ => new LuckHunt(this) };
            made.Load();
        }

        static (Color light, Color deep) Shades(string rarity) => rarity switch
        {
            "rare" => (new(0.36f, 0.66f, 1), new(0.14f, 0.34f, 0.82f)), "epic" => (new(0.76f, 0.5f, 1), new(0.4f, 0.16f, 0.72f)), "unique" => (new(1, 0.72f, 0.36f), new(0.82f, 0.36f, 0.08f)),
            "legend" => (new(1, 0.86f, 0.4f), new(0.84f, 0.5f, 0.06f)), "special" => (new(0.5f, 0.92f, 0.66f), new(0.1f, 0.54f, 0.4f)), "ultimate" => (new(1, 0.56f, 0.72f), new(0.76f, 0.12f, 0.36f)),
            _ => (new(0.52f, 0.66f, 0.9f), new(0.22f, 0.34f, 0.64f)),
        };

        static void Prize(Transform on, Vector2 corner, Vector2 position, Vector2 size, LotteryItem item)
        {
            if (item == null) return;
            if (!string.IsNullOrEmpty(item.currency)) Coin(At("Picture", on, corner, position, size), Center, Vector2.zero, Mathf.Min(size.x, size.y) * 0.7f, item.currency);
            else ItemPicture.Show(on, corner, position, size, item.category, item.itemId, LotteryStage.Kind(item.category));
        }
        static RawImage Bundled(string name, Transform on, Vector2 corner, Vector2 position, Vector2 size)
        {
            var picture = At(name, on, corner, position, size).gameObject.AddComponent<RawImage>();
            (picture.texture, picture.raycastTarget) = (KartBase.Art.Load<Texture2D>("lottery/" + name), false);
            return picture;
        }

        async void LuckSay(string text, float seconds)
        {
            Hush();
            float wide = Mathf.Min(menus.Safe.rect.width - 40, text.Length * 30 + 80);
            // At the top as in the web client: the buttons are at the foot of these pages.
            var mine = toast = At("Toast", menus.Safe, new Vector2(0.5f, 1), new Vector2(0, -92), new Vector2(wide, 76));
            Round(mine, new Color(0.08f, 0.12f, 0.26f, 0.96f), new Color(0.08f, 0.12f, 0.26f, 0.96f), 12);
            Label(text, mine, Center, Vector2.zero, new Vector2(wide - 36, 68), 27, TextAnchor.MiddleCenter, Color.white).Fitted();
            await Awaitable.WaitForSecondsAsync(seconds);
            if (mine) UnityEngine.Object.Destroy(mine.gameObject);
        }

        /// <summary>One line whose letters shrink to `least`; what is too long even then ends with dots.</summary>
        static Text Cut(Text text, int least)
        {
            float room = text.rectTransform.sizeDelta.x;
            string whole = text.text;
            while (text.fontSize > least && text.preferredWidth > room) text.fontSize--;
            for (int length = whole.Length; length > 1 && text.preferredWidth > room;)
            {
                length = Mathf.Clamp(Mathf.FloorToInt(text.text.Length * room / text.preferredWidth), 1, length - 1);
                text.text = whole[..length].TrimEnd(' ', '+') + "…";
            }
            return text;
        }

        /// <summary>One of its pages. What changes is drawn anew at most once a picture.</summary>
        abstract class Luck : ILotteryView
        {
            sealed class Beat : MonoBehaviour { public Action act, gone; void Update() => act(); void OnDestroy() => gone(); }

            protected readonly OnlinePages of;
            protected readonly Server server;
            protected readonly RectTransform page, root;
            protected readonly float wide, high;
            int asking;
            bool stale = true;
            object seen;
            (long?, long?, long?) money;
            (long?, long?, long?) Balance => (server.Me?.wallet.coupon, server.Me?.wallet.lucci, server.Me?.wallet.koin);

            protected Luck(OnlinePages of, string tab)
            {
                (this.of, server) = (of, of.server);
                page = of.Begin(LuckTitle, of.home);
                of.Money(-24);
                money = Balance;
                of.menus.Sidebar(luckTabs, tab, id => of.OpenLuck(id));
                Canvas.ForceUpdateCanvases();
                (wide, high) = (page.rect.width - Inner - 18, page.rect.height - 84 - 26);
                root = At("Luck", page, TopLeft, new Vector2(Inner, -96), new Vector2(wide, high));
                var beat = root.gameObject.AddComponent<Beat>();
                beat.act = Tick;
                beat.gone = () => { Leaving(); Quietly(server.LoadOwned); };
            }

            public bool Here => root;
            public bool Asking => asking > 0;
            public void Again() => stale = true;
            public void Notice(string text, float seconds) { if (Here) of.LuckSay(text, seconds); }
            protected void Notice(string text) => Notice(text, 3.2f);
            public void Refused(ServerException refused, string before, float seconds)
            {
                if (refused.EndsLogin) { if (Here) { of.home(); of.Tell(refused.Message); } } else Notice(before + LotteryWords.Refusal(refused), seconds);
            }
            public async void Quietly(Func<Awaitable> work)
            {
                if (!server.LoggedIn) return;
                try { await work(); Again(); }
                catch (ServerException) { }
            }

            public abstract void Load();
            protected abstract void Draw();
            /// <summary>While there is nothing to show: that it is being read, or why it was not, and how to try again.</summary>
            protected void Unread(string failed)
            {
                if (failed == null) { Say("正在读取…", root, 0, high / 2 - 30, wide, 60, 30, Soft, TextAnchor.MiddleCenter); return; }
                float room = Mathf.Min(wide, 760);
                var card = Panel((wide - room) / 2, high / 2 - 110, room, 220);
                Say(failed, card, 20, 24, room - 40, 60, 30, Color.white, TextAnchor.MiddleCenter);
                Button("重试", room / 2 - 130, 110, 260, 84, UiKit.Look.Main, 34, Load, on: card);
            }
            /// <summary>What the page depends on: it is drawn again when this is another than before.</summary>
            protected virtual object Look => null;
            protected virtual void Refresh() { }
            protected virtual void Leaving() { }
            protected virtual void Move() { }

            void Tick()
            {
                if (stale)
                {
                    stale = false;
                    if (money != Balance)
                    {
                        money = Balance;
                        foreach (var (_, name, _, _) in currencies) if (page.Find(name) is { } old) { old.name = "Before"; UnityEngine.Object.Destroy(old.gameObject); }
                        of.Money(-24);
                    }
                    var look = Look;
                    if (look == null || !look.Equals(seen))
                    {
                        seen = look;
                        foreach (Transform old in root) UnityEngine.Object.Destroy(old.gameObject);
                        Draw();
                    }
                    Refresh();
                    if (of.dialog) of.dialog.SetAsLastSibling();
                }
                Move();
            }

            protected async Awaitable<T> Over<T>(Func<Awaitable<T>> ask)
            {
                asking++;
                Again();
                try { return await ask(); }
                finally { asking--; Again(); }
            }
            public Awaitable<bool> Ask(string title, string words, string yes) => Over(() => of.Answer(title, words, yes, "取消"));
            public virtual Awaitable<int> Dialog(BingoAsk ask) => throw new NotSupportedException();

            protected Text Say(string text, Transform on, float x, float y, float width, float height, int px, Color color, TextAnchor side = TextAnchor.MiddleLeft)
            {
                var made = Label(text, on, TopLeft, new Vector2(x, -y), new Vector2(width, height), px, side, color);
                return made.Fitted();
            }
            protected RectTransform Button(string text, float x, float y, float width, float height, UiKit.Look look, int px, Action pressed, bool off = false, Transform on = null) =>
                Push(on ? on : root, text, TopLeft, new Vector2(x, -y), new Vector2(width, height), off ? UiKit.Look.Off : look, px, () => { if (!off) pressed(); });
            protected RectTransform Panel(float x, float y, float width, float height)
            {
                var made = At("Panel", root, TopLeft, new Vector2(x, -y), new Vector2(width, height));
                Round(made, Dark, DarkBelow, 10).raycastTarget = true;
                return made;
            }

            // ---- 兑换

            async Awaitable<bool> Buy(LotteryPack pack)
            {
                if (LotteryWords.Of(server.Me.wallet, pack.currency) < pack.price) { Notice(LotteryWords.Refusal("INSUFFICIENT_FUNDS")); return false; }
                try
                {
                    var items = await server.BuyPack(pack);
                    Quietly(server.Refresh);
                    string got = LotteryWords.List(items.Where(item => !item.owned));
                    Notice($"兑换成功！获得 {(got == "" ? pack.name : got)}");
                    return true;
                }
                catch (ServerException refused) { Refused(refused, "", 3.2f); return false; }
            }

            public Awaitable<bool> Packs(LotteryPack[] packs, Action bought) => Over(async () =>
            {
                bool any = false, buying = false;
                float width = Mathf.Min(1120, page.rect.width - 40);
                var card = of.Window("兑换", of.Over(shade, shade), new Vector2(width, 740));
                var purse = At("Purse", card, TopRight, new Vector2(-110, -14), new Vector2(560, 54));
                var list = At("List", card, TopLeft, new Vector2(24, -92), new Vector2(width - 34, 630));
                void Coins()
                {
                    foreach (Transform old in purse) UnityEngine.Object.Destroy(old.gameObject);
                    for (int i = 0; i < 3; i++)
                    {
                        string id = currencies[2 - i].id;
                        var one = At("Coin", purse, TopRight, new Vector2(-i * 180, 0), new Vector2(172, 54));
                        Coin(one, new Vector2(0, 0.5f), Vector2.zero, 36, id);
                        Label($"{of.Amount(id):N0}", one, TopLeft, new Vector2(44, 0), new Vector2(126, 54), 25, TextAnchor.MiddleLeft, Color.white).Fitted();
                    }
                }
                Coins();
                async void Get(LotteryPack pack)
                {
                    if (buying) return;
                    buying = true;
                    if (await Buy(pack)) { any = true; bought?.Invoke(); }
                    buying = false;
                    if (purse) Coins();
                }
                if (packs.Length == 0) Label("暂时没有可兑换的礼包。", list, Center, Vector2.zero, new Vector2(700, 60), 32, TextAnchor.MiddleCenter, Dim);
                else of.Grid(packs.Length, "", 0, 146, (place, i) =>
                {
                    var pack = packs[i];
                    Framed(place, new Color(0.6f, 0.78f, 1), Color.white, new Color(0.89f, 0.93f, 1), 8, 2);
                    var picture = At("Place", place, new Vector2(0, 0.5f), new Vector2(10, 0), new Vector2(92, 92));
                    Round(picture, new Color(0.3f, 0.46f, 0.86f), new Color(0.17f, 0.24f, 0.55f), 8);
                    Prize(picture, Center, Vector2.zero, new Vector2(84, 84), pack.items.FirstOrDefault());
                    float room = place.sizeDelta.x - 118 - 176;
                    Label(pack.name, place, TopLeft, new Vector2(118, -8), new Vector2(room, 38), 26, TextAnchor.MiddleLeft, Ink).Fitted();
                    var what = Label(LotteryWords.Lines(pack.items), place, TopLeft, new Vector2(118, -48), new Vector2(room, 78), 20, TextAnchor.UpperLeft, Dim);
                    what.horizontalOverflow = HorizontalWrapMode.Wrap;
                    what.Fitted();
                    var buy = Push(place, "", new Vector2(1, 0.5f), new Vector2(-10, 0), new Vector2(158, 84), UiKit.Look.Main, 28, () => Get(pack));
                    buy.name = "兑换 " + pack.name;
                    Label("兑换", buy, TopLeft, new Vector2(0, -6), new Vector2(158, 38), 28, TextAnchor.MiddleCenter, Brown);
                    Coin(buy, TopLeft, new Vector2(16, -46), 28, pack.currency);
                    Label($"{pack.price:N0}", buy, TopLeft, new Vector2(48, -44), new Vector2(102, 32), 25, TextAnchor.MiddleLeft, Brown).Fitted();
                }, 0, 500, list);
                while (card) await Awaitable.NextFrameAsync();
                return any;
            });
        }

        // ---- 寻宝活动

        sealed class LuckHunt : Luck
        {
            readonly HuntPlay play;
            readonly Slant[] lights = new Slant[HuntPlay.Slots];
            HuntPlay.Found shown;
            RectTransform layer;
            readonly List<(RectTransform at, CanvasGroup seen, float after, float length)> rising = new();
            RectTransform ring;

            public LuckHunt(OnlinePages of) : base(of, "treasureHunt") => play = new HuntPlay(server, this);
            public override void Load() => Quietly(play.Load);
            protected override void Leaving() => play.Leave();
            protected override object Look => (play.state, play.failed, play.busy, play.auto, play.Skip, play.state == null ? "" : $"{play.state.Magnifiers} {play.state.materials.other.owned} " + string.Join(" ", play.state.slots.Select(slot => slot.remaining)));

            protected override void Draw()
            {
                Array.Clear(lights, 0, lights.Length);
                var state = play.state;
                if (state == null) { Unread(play.failed); return; }
                bool open = state.activity.open;
                // What comes for certain.
                var sure = state.Sure.ToArray();
                const float gap = 10, top = 112, foot = 92;
                float one = (wide - gap * Mathf.Max(0, sure.Length - 1)) / Mathf.Max(1, sure.Length);
                for (int i = 0; i < sure.Length; i++)
                {
                    var slot = sure[i];
                    var (light, deep) = Shades(slot.rarity);
                    var card = At("Sure", root, TopLeft, new Vector2(i * (one + gap), 0), new Vector2(one, top));
                    Framed(card, light, Color.Lerp(light, deep, 0.45f), deep, 8, 2.5f);
                    Prize(card, new Vector2(0, 0.5f), new Vector2(6, 0), new Vector2(96, 96), slot.items.FirstOrDefault());
                    Say(slot.items.FirstOrDefault()?.name ?? "", card, 106, 8, one - 114, 44, 25, Color.white);
                    Say($"<color=#ffef6a>{slot.Left}</color>次以内可获得", card, 106, 54, one - 114, 40, 23, Color.white);
                }
                // The board.
                float rest = high - top - foot - 60 - 3 * gap, cell = (wide - 4 * gap) / 5, tall = (rest - gap) / 2;
                for (int number = 1; number <= HuntPlay.Slots; number++)
                {
                    var slot = state.slots.FirstOrDefault(slot => slot.slot == number);
                    bool cube = number == HuntPlay.Slots;
                    var (light, deep) = Shades(cube ? null : slot?.rarity);
                    var place = At("Slot" + number, root, TopLeft, new Vector2((number - 1) % 5 * (cell + gap), -(top + gap + (number - 1) / 5 * (tall + gap))), new Vector2(cell, tall));
                    var inside = Framed(place, light, Color.Lerp(light, deep, 0.4f), deep, 10, 3);
                    Cover(inside, Pattern.Kind.Dots, 11, new Color(1, 1, 1, 0.12f), Pattern.Fade.Up, 0, 4);
                    var picture = new Vector2(cell - 30, tall - 76);
                    if (cube) { float side = Mathf.Min(picture.x, picture.y) * 0.86f; Bundled("cube", place, new Vector2(0.5f, 1), new Vector2(0, -14), new Vector2(side, side)); }
                    else Prize(place, new Vector2(0.5f, 1), new Vector2(0, -8), picture, slot?.items.FirstOrDefault());
                    Label(cube ? "寻宝神秘魔方" : slot?.items.FirstOrDefault()?.name ?? "", place, Bottom, new Vector2(0, 32), new Vector2(cell - 14, 34), 23, TextAnchor.MiddleCenter, Color.white).Fitted();
                    Label("概率 " + LotteryWords.Chance(cube ? state.others.chance : slot?.chance ?? 0), place, Bottom, new Vector2(0, 6), new Vector2(cell - 14, 28), 20, TextAnchor.MiddleCenter, Soft).Fitted();
                    var shine = Round(Stretch("Light", place), Lit, Lit, 10);
                    (lights[number - 1], shine.color, shine.raycastTarget) = (shine, Color.clear, false);
                    Clickable(place.GetComponent<Slant>(), () => About(cube ? null : slot));
                }
                float y = high - foot - 60;
                Say(Lines(LotteryWords.Tinted("消耗[color:255 0 221 254]%s[/color]", state.materials.material.name) + LotteryWords.Tinted("和[color:255 0 221 254]%s[/color]，", state.materials.other.name) + "活动放大镜不参与保底次数变更。|获得保底奖励时，只重置已获得道具的保底获得计数。", true), root, 0, y, wide - 216, 56, 21, Soft);
                Button((play.Skip ? "✓ " : "") + "跳过动画", wide - 206, y + 4, 206, 48, play.Skip ? UiKit.Look.Main : UiKit.Look.Second, 24, play.TurnSkip);
                y = high - foot;
                float room = Mathf.Min(330, wide * 0.27f), push = (wide - room - 4 * gap) / 4;
                var panel = Panel(0, y, room, foot);
                Say($"{state.materials.material.name}  <color=#ffef6a>{state.Magnifiers}</color> 个", panel, 14, 4, room - 24, 30, 21, Color.white);
                Say($"{state.materials.other.name}  <color=#ffef6a>{state.materials.other.owned}</color> 个", panel, 14, 32, room - 24, 30, 21, Color.white);
                Say(open ? $"可使用{state.Uses}次" : "活动当前未开放", panel, 14, 60, room - 24, 28, 20, open ? Mint : Lit);
                bool off = play.busy || play.auto;
                Button("兑换", room + gap, y, push, foot, UiKit.Look.Second, 32, play.OpenPacks);
                Button("使用1个", room + push + 2 * gap, y, push, foot, UiKit.Look.Main, 32, async () => await play.Hunt(1), off);
                Button("使用10个", room + 2 * push + 3 * gap, y, push, foot, UiKit.Look.Main, 32, async () => await play.Hunt(10), off);
                if (play.auto) Button("停止连抽", room + 3 * push + 4 * gap, y, push, foot, UiKit.Look.Second, 30, play.Stop);
                else Button("连续使用", room + 3 * push + 4 * gap, y, push, foot, UiKit.Look.Main, 30, play.HuntOn, off);
            }

            async void About(HuntSlot slot)
            {
                var state = play.state;
                if (play.busy || play.auto || Asking) return;
                if (slot == null) await Over(() => of.Answer("寻宝神秘魔方", $"寻宝时发现的充满疑团的箱子。\n虽然有时出现普通的赛车道具，但偶尔也会弹出高价值的隐藏宝物。\n共 {state.others.rewards} 种道具，合计概率 {LotteryWords.Chance(state.others.chance)}", "确定", null));
                else await Over(() => of.Answer(slot.items.FirstOrDefault()?.name ?? "道具", $"{LotteryWords.Lines(slot.items)}\n概率 {LotteryWords.Chance(slot.chance)}" + (slot.acquireCount > 0 ? $"\n{slot.acquireCount}次以内必得（还需{slot.Left}次）" : ""), "确定", null));
            }

            protected override void Move()
            {
                for (int i = 0; i < lights.Length; i++) if (lights[i]) lights[i].color = new Color(1, 1, 1, 0.75f * play.Shine(i));
                if (play.found != shown) Reveal(play.found);
                foreach (var (at, seen, after, length) in rising)
                {
                    float part = play.Pop(after, length);
                    (at.localScale, seen.alpha) = (Vector3.one * (0.3f + 0.7f * part), part);
                }
                if (ring) ring.localEulerAngles = new Vector3(0, 0, play.Skip ? 0 : -(Time.unscaledTime - shown.since) % 6 * 60);
            }

            void Reveal(HuntPlay.Found found)
            {
                shown = found;
                rising.Clear();
                ring = null;
                if (layer) UnityEngine.Object.Destroy(layer.gameObject);
                if (found == null) return;
                layer = Stretch("Found", page);
                (layer.offsetMin, layer.offsetMax) = (new Vector2(-400, -200), new Vector2(400, 200));
                var ground = Shape(layer, new Color(0.02f, 0.03f, 0.12f, 0.82f), new Color(0.1f, 0.05f, 0.25f, 0.82f));
                ground.raycastTarget = true;
                Clickable(ground, play.Dismiss);
                RectTransform Rising(Vector2 at, float side, float after, float length)
                {
                    var made = At("Prize", layer, Center, at, new Vector2(side, side));
                    rising.Add((made, made.gameObject.AddComponent<CanvasGroup>(), after, length));
                    return made;
                }
                var first = found.draws[0];
                string Glow(LotteryDraw draw) => "glow-" + (draw.rarity ?? "normal");
                if (found.kind == "multiReward")
                {
                    int columns = Mathf.Min(5, found.draws.Length), rows = (found.draws.Length + 4) / 5;
                    float step = Mathf.Min(250, page.rect.width / 5.4f);
                    for (int i = 0; i < found.draws.Length; i++)
                    {
                        var draw = found.draws[i];
                        var at = new Vector2((i % 5 - (Mathf.Min(columns, found.draws.Length - i / 5 * 5) - 1) / 2f) * step, ((rows - 1) / 2f - i / 5) * 290 + 40);
                        var glow = Rising(at, step * 1.2f, i * 0.06f, 0.35f);
                        Bundled(Glow(draw), glow, Center, Vector2.zero, glow.sizeDelta);
                        var item = Rising(at, 150, i * 0.06f, 0.35f);
                        Prize(item, Center, Vector2.zero, item.sizeDelta, draw.items.FirstOrDefault());
                        Label((draw.pity ? "保底 " : "") + LotteryWords.Lines(draw.items), layer, Center, at + new Vector2(0, -118), new Vector2(step - 12, 60), 23, TextAnchor.MiddleCenter, draw.pity ? Lit : Color.white).Fitted();
                    }
                }
                else
                {
                    bool due = found.kind == "fixedReward";
                    if (due)
                    {
                        ring = Bundled("glow-legend", layer, Center, new Vector2(0, 40), new Vector2(620, 620)).rectTransform;
                        Label("保底奖励", layer, Center, new Vector2(0, 330), new Vector2(700, 90), 62, TextAnchor.MiddleCenter, Lit, true).Outlined(new Color(0.7f, 0.3f, 0.05f), 3);
                    }
                    var glow = Rising(new Vector2(0, 40), 560, 0, 0.4f);
                    Bundled(Glow(first), glow, Center, Vector2.zero, glow.sizeDelta);
                    Prize(layer, Center, new Vector2(0, 40), new Vector2(260, 230), first.items.FirstOrDefault());
                    Label((due ? "保底获得：" : "") + LotteryWords.Lines(first.items), layer, Center, new Vector2(0, -210), new Vector2(1000, 60), 34, TextAnchor.MiddleCenter, Color.white).Fitted();
                }
                if (play.auto) Push(layer, "停止连抽", Bottom, new Vector2(0, 236), new Vector2(300, 84), UiKit.Look.Second, 34, play.Stop);
                else if (found.kind == "fixedReward") Push(layer, "确定", Bottom, new Vector2(0, 236), new Vector2(300, 84), UiKit.Look.Main, 36, play.Dismiss);
                else Label("点击空白处继续", layer, Bottom, new Vector2(0, 240), new Vector2(900, 40), 25, TextAnchor.MiddleCenter, new Color(1, 1, 1, 0.75f));
            }
        }

        // ---- 精品道具

        sealed class LuckGacha : Luck
        {
            readonly GachaPlay play;
            Action refresh;
            CanvasGroup popping;

            public LuckGacha(OnlinePages of, int wanted) : base(of, "gacha")
            {
                play = new GachaPlay(server, this, wanted);
                // The moving scene of the 精品道具场 behind the page.
                sky = (RectTransform)of.menus.Backdrop;
                star = At("Scene", sky, TopLeft, Vector2.zero, new Vector2(1600, 900));
                scene = new CoverPlayer("Ground", star);
                Shine(new Vector2(sky.rect.width / 2, sky.rect.height / 2));
                began = Time.unscaledTime;
            }
            readonly CoverPlayer scene;
            readonly RectTransform sky, star;
            readonly float began;

            /// <summary>The scene's star at a place of the screen, the scene still over all of it.</summary>
            void Shine(Vector2 at)
            {
                float x = 800, y = 423, grown = Mathf.Max(at.x / x, (sky.rect.width - at.x) / (1600 - x), at.y / y, (sky.rect.height - at.y) / (900 - y));
                star.localScale = new Vector3(grown, grown, 1);
                star.anchoredPosition = new Vector2(at.x - x * grown, y * grown - at.y);
            }

            public override void Load() => Quietly(play.Load);
            // Only a new pool needs a new layout. Keep both scrolling panels and
            // the buttons alive throughout a run, including while awaiting a draw.
            protected override object Look => (play.detail, play.failed, play.entries.Length > 1);
            protected override void Refresh() => refresh?.Invoke();

            protected override void Draw()
            {
                refresh = null;
                popping = null;
                var detail = play.detail;
                if (detail == null) { Unread(play.failed); return; }
                var lottery = detail.lottery;
                const float gap = 12, foot = 92;
                float side = Mathf.Clamp(wide * 0.25f, 236, 330), middle = wide - 2 * (side + gap), left = side + gap, tall = high - foot - gap;
                bool open = detail.activity.open;

                var list = Panel(0, 0, side, tall);
                bool limited = play.First != null;
                Say(limited ? "限量道具" : "可获得道具", list, 16, 6, side - 32, 40, 25, Lit);
                Say($"共 {lottery.rewards} 种" + (lottery.sets > 1 ? $"，{lottery.sets} 个奖池各得 1 种" : ""), list, 16, 42, side - 32, 28, 19, Soft);
                var rows = detail.limited.Select(stock => (text: LotteryWords.Lines(stock.items), best: true, stock)).Concat(detail.summary.Select(row => (text: LotteryWords.Lines(row.items), best: row.notice, stock: (GachaDetail.Stock)null))).ToArray();
                of.Grid(rows.Length, "", 76, limited ? 62 : 40, (card, i) =>
                {
                    var (text, best, stock) = rows[i];
                    Whole(card, text, Cut(Label(text, card, TopLeft, new Vector2(8, 2), new Vector2(card.sizeDelta.x - 8, 30), 21, TextAnchor.MiddleLeft, best ? Lit : Color.white), 16));
                    if (stock != null) Label(stock.left > 0 ? $"剩 {stock.left}/{stock.count}　{stock.weight / 100f:0.##}%" : $"售罄　{stock.weight / 100f:0.##}%", card, TopLeft, new Vector2(8, -26), new Vector2(card.sizeDelta.x - 8, 26), 18, TextAnchor.MiddleLeft, stock.left > 0 ? Soft : Red);
                    else if (limited) Label("不限量", card, TopLeft, new Vector2(8, -26), new Vector2(card.sizeDelta.x - 8, 26), 18, TextAnchor.MiddleLeft, Soft);
                }, 8, 2000, list, 6);

                refresh = History(Panel(wide - side, 0, side, tall), side);

                RectTransform Control(string text, float x, float y, float width, float height, UiKit.Look style, int size, Action click)
                {
                    var rect = Button(text, x, y, width, height, style, size, click);
                    var button = rect.GetComponent<UnityEngine.UI.Button>();
                    var plate = (Slant)button.targetGraphic;
                    var pattern = rect.GetComponentInChildren<Pattern>();
                    var label = rect.GetComponentInChildren<UnityEngine.UI.Text>();
                    var (top, bottom, ink) = (plate.top, plate.bottom, label.color);
                    var colors = button.colors;
                    colors.disabledColor = Color.white;
                    button.colors = colors;
                    refresh += () =>
                    {
                        if (button.interactable == !play.busy) return;
                        button.interactable = pattern.enabled = !play.busy;
                        plate.top = play.busy ? new Color(0.62f, 0.66f, 0.74f) : top;
                        plate.bottom = play.busy ? new Color(0.52f, 0.56f, 0.65f) : bottom;
                        plate.SetVerticesDirty();
                        label.color = play.busy ? Color.white : ink;
                    };
                    return rect;
                }

                Say(string.IsNullOrEmpty(lottery.caption) ? lottery.name : lottery.caption, root, left + 60, 0, middle - 120, 50, 34, Color.white, TextAnchor.MiddleCenter).Outlined(new Color(0.1f, 0.1f, 0.35f, 0.9f), 2);
                Say(LotteryWords.Schedule(detail), root, left, 48, middle, 30, 21, open ? Soft : Lit, TextAnchor.MiddleCenter);
                if (play.entries.Length > 1)
                    foreach (var (sign, x, by) in new[] { ("‹", left, -1), ("›", left + middle - 60, 1) })
                    {
                        var arrow = Control(sign, x, tall * 0.34f, 60, 110, UiKit.Look.Second, 56, () => play.Turn(by));
                        arrow.name = by < 0 ? "上一个扭蛋" : "下一个扭蛋";
                    }
                Control("选择扭蛋", left + middle / 2 - 100, 84, 200, 52, UiKit.Look.Second, 26, Choose);

                float below = detail.mileage != null ? 172 : 60, size = Mathf.Min(260, middle - 150, tall - 146 - 104 - below);
                refresh += Preview(detail, left, middle, size);
                float y = tall - below;
                if (detail.mileage != null)
                {
                    int points = -1;
                    float top = y;
                    RectTransform panel = null;
                    refresh += () =>
                    {
                        if (points == detail.mileage.points) return;
                        points = detail.mileage.points;
                        if (panel) UnityEngine.Object.Destroy(panel.gameObject);
                        panel = Mileage(detail.mileage, left, top, middle);
                    };
                    y += 112;
                }
                var held = Say("", root, left, y, middle, 30, 22, Color.white, TextAnchor.MiddleCenter);
                Say(detail.key != null ? $"使用时消耗1个{lottery.name}和{detail.key.name}。" : $"使用时{lottery.name}消耗1个。", root, left, y + 28, middle, 28, 19, Soft, TextAnchor.MiddleCenter);

                bool buys = detail.packs.Length > 0;
                float push = (wide - (buys ? 2 : 1) * gap) / (buys ? 3 : 2);
                if (buys) Control("兑换", 0, high - foot, push, foot, UiKit.Look.Second, 34, play.OpenPacks);
                float from = buys ? push + gap : 0;
                Control("使用1个", from, high - foot, push, foot, UiKit.Look.Main, 34, () => play.Use(1));
                var multi = Control("", from + push + gap, high - foot, push, foot, UiKit.Look.Main, 34, () => play.Use(detail.Many));
                var caption = multi.GetComponentInChildren<UnityEngine.UI.Text>();
                int owned = -1, keys = -1;
                refresh += () =>
                {
                    if (owned == detail.owned && keys == (detail.key?.owned ?? 0)) return;
                    (owned, keys) = (detail.owned, detail.key?.owned ?? 0);
                    held.text = $"持有 {lottery.name}  <color=#ffef6a>{owned}</color> 个" + (detail.key != null ? $"　{detail.key.name}  <color=#ffef6a>{keys}</color> 个" : "");
                    multi.name = caption.text = $"使用{detail.Many}个";
                };
            }

            Action Preview(GachaDetail detail, float left, float width, float size)
            {
                var place = At("Preview", root, TopLeft, new Vector2(left + (width - size) / 2, -146), new Vector2(size, size));
                Vector2 center = sky.InverseTransformPoint(place.TransformPoint(place.rect.center));
                Shine(new Vector2(center.x - sky.rect.xMin, sky.rect.yMax - center.y));
                var box = Stretch("Box", place);
                ItemPicture.Show(box, Center, Vector2.zero, place.sizeDelta, 24, detail.lottery.itemId, "etc");
                Say(detail.owned == 0 ? "因没有道具无法开启" : LotteryWords.Gives(detail), box, (size - width) / 2, size + 4,
                    width, 40, detail.owned == 0 ? 25 : 24, detail.owned == 0 ? Lit : Color.white, TextAnchor.MiddleCenter);
                var prize = Stretch("Prize", place);
                var group = prize.gameObject.AddComponent<CanvasGroup>();
                var got = Say("", root, left, 150 + size, width, 40, 27, Lit, TextAnchor.MiddleCenter);
                var sure = Say("", root, left, 188 + size, width, 32, 23, Color.white, TextAnchor.MiddleCenter);
                LotteryItem shown = null;
                return () =>
                {
                    if (shown == play.last?.item) return;
                    shown = play.last?.item;
                    box.gameObject.SetActive(shown == null);
                    foreach (Transform old in prize) UnityEngine.Object.Destroy(old.gameObject);
                    popping = null;
                    got.text = play.last?.got ?? "";
                    sure.text = play.last?.sure is string words ? Lines(words, true) : "";
                    if (shown == null) return;
                    Prize(prize, Center, Vector2.zero, place.sizeDelta, shown);
                    popping = group;
                };
            }

            /// <summary>Only the visible lines plus one clipped line. Each award keeps
            /// its label as newer ones push it down, even after the 60th award.</summary>
            Action History(RectTransform log, float side)
            {
                const float step = 40;
                var title = Say("获得记录", log, 16, 6, side - 32, 40, 23, Lit);
                var view = GridView(log, 8, 50, 6);
                var empty = Label(side < 300 ? "还没有\n获得道具" : "还没有获得道具", view, Center, Vector2.zero, new Vector2(700, 60), 32, TextAnchor.MiddleCenter, Soft);
                var content = At("Content", view, TopLeft, Vector2.zero, new Vector2(view.rect.width - 8, 0));
                var scroll = view.gameObject.AddComponent<UnityEngine.UI.ScrollRect>();
                scroll.content = content;
                scroll.viewport = view;
                scroll.horizontal = false;
                scroll.scrollSensitivity = step;
                var rows = new HistoryRow[Mathf.CeilToInt(view.rect.height / step) + 1];
                int previous = -1, total = -1;
                void Show()
                {
                    int first = Mathf.Clamp(Mathf.FloorToInt(content.anchoredPosition.y / step), 0, Math.Max(0, play.won.Count - rows.Length));
                    if (previous == first) return;
                    previous = first;
                    for (int i = first; i < Math.Min(first + rows.Length, play.won.Count); i++)
                    {
                        int number = play.obtained - i;
                        var row = rows[number % rows.Length] ??= new HistoryRow(this, content, step);
                        row.Show(i, number, play.won[i]);
                    }
                }
                scroll.onValueChanged.AddListener(_ => Show());
                return () =>
                {
                    if (total == play.obtained) return;
                    total = play.obtained;
                    title.text = "获得记录" + (total > 0 ? $"　已获得{total}个道具" : "");
                    empty.enabled = total == 0;
                    scroll.StopMovement();
                    content.sizeDelta = new Vector2(content.sizeDelta.x, play.won.Count * step + 30);
                    content.anchoredPosition = Vector2.zero;
                    previous = -1;
                    Show();
                };
            }

            sealed class HistoryRow
            {
                readonly RectTransform card;
                readonly UnityEngine.UI.Text label;
                readonly Slant ground;
                readonly float step;
                int shown;
                string whole;

                public HistoryRow(LuckGacha page, RectTransform content, float step)
                {
                    this.step = step;
                    card = At("Card", content, TopLeft, Vector2.zero, new Vector2(content.sizeDelta.x, step - 14));
                    ground = Shape(card, Color.clear, Color.clear);
                    Clickable(ground, () => page.About(whole));
                    label = Label("", card, TopLeft, new Vector2(8, 0), new Vector2(card.sizeDelta.x - 12, card.sizeDelta.y), 20, TextAnchor.MiddleLeft, Color.white);
                }

                public void Show(int index, int number, (string text, bool marked) item)
                {
                    card.anchoredPosition = new Vector2(0, -index * step - 6);
                    if (shown == number) return;
                    shown = number;
                    label.text = whole = item.text;
                    label.fontSize = 20;
                    label.color = item.marked ? Lit : Color.white;
                    ground.top = item.marked ? new Color(1, 0.8f, 0.2f, 0.4f) : Color.clear;
                    ground.bottom = item.marked ? new Color(1, 0.6f, 0.1f, 0.25f) : Color.clear;
                    ground.SetVerticesDirty();
                    ground.raycastTarget = Cut(label, 16).text != whole;
                }
            }

            /// <summary>A row that was cut tells all of it when it is pressed.</summary>
            void Whole(RectTransform card, string text, Text shown)
            {
                if (shown.text == text) return;
                var ground = Shape(Stretch("Ground", card), Color.clear, Color.clear);
                ground.raycastTarget = true;
                Clickable(ground, () => About(text));
            }

            async void About(string text) { if (!play.busy && !Asking) await Over(() => of.Answer("道具", text.Replace(" + ", "\n"), "确定", null)); }

            /// <summary>What is given for certain, and how far it is.</summary>
            RectTransform Mileage(GachaDetail.Mileage mileage, float x, float y, float width)
            {
                var panel = Panel(x, y, width, 106);
                var next = play.Next;
                Prize(panel, new Vector2(0, 0.5f), new Vector2(8, 0), new Vector2(90, 90), next.items.FirstOrDefault());
                Say(LotteryWords.Lines(next.items), panel, 106, 4, width - 118, 34, 23, Color.white);
                Say(mileage.special ? "[活动]道具不累计保底次数" : $"<color=#ffef6a>{next.points - mileage.points}</color>次以内必得", panel, 106, 36, width - 118, 30, 21, Soft);
                float room = width - 130, most = mileage.prizes[^1].points;
                Gauge(panel, new Vector2(106, -76), room, Mathf.Min(1, mileage.points / most), 16);
                foreach (var one in mileage.prizes) Label(mileage.points >= one.points ? "✓" : $"{one.points}", panel, TopLeft, new Vector2(106 + room * one.points / most - 60, -72), new Vector2(60, 24), 18, TextAnchor.MiddleRight, Lit);
                return panel;
            }

            async void Choose()
            {
                if (play.busy || play.entries.Length == 0 || Asking) return;
                int chosen = await Over(async () =>
                {
                    int answer = 0;
                    float width = Mathf.Min(1120, page.rect.width - 40);
                    var card = of.Window("选择扭蛋", of.Over(shade, shade), new Vector2(width, 760));
                    var list = At("List", card, TopLeft, new Vector2(24, -92), new Vector2(width - 34, 654));
                    of.Grid(play.entries.Length, "暂时没有可以使用的扭蛋。", 0, 262, (place, i) =>
                    {
                        var one = play.entries[i];
                        Clickable(Body(place, one.itemId == play.current ? Yellow : Pale, new Color(0.35f, 0.4f, 0.95f)), () => { answer = one.itemId; of.Close(); });
                        Label(one.name, place, new Vector2(0.5f, 1), new Vector2(0, -3), new Vector2(place.sizeDelta.x - 16, 40), 23, TextAnchor.MiddleCenter, Color.white).Fitted();
                        ItemPicture.Show(place, new Vector2(0.5f, 1), new Vector2(0, -50), new Vector2(120, 112), 24, one.itemId, "etc");
                        Label(!one.open ? "未开放" : one.owned > 0 ? "可使用" : "可兑换", place, TopLeft, new Vector2(12, -50), new Vector2(90, 28), 19, TextAnchor.MiddleLeft, one.open ? Mint : Soft);
                        if (one.key != null) Label($"需 {one.key.name}（持有 {one.key.owned} 个）", place, Bottom, new Vector2(0, 44), new Vector2(place.sizeDelta.x - 16, 30), 18, TextAnchor.MiddleCenter, Soft).Fitted();
                        Tag(place, $"持有 {one.owned} 个");
                    }, 0, 240, list);
                    while (card) await Awaitable.NextFrameAsync();
                    return answer;
                });
                if (chosen != 0 && chosen != play.current && Here) play.Look(chosen);
            }

            protected override void Move()
            {
                play.Tick();
                if (LotteryArt.Ground is { durationMs: > 0 } ground) scene.Show(ground, (Time.unscaledTime - began) * 1000 % ground.durationMs, 1);
                if (!popping || play.last == null) return;
                var (alpha, grow, turn) = play.Pop;
                var prize = popping.transform;
                (prize.localScale, prize.localEulerAngles, popping.alpha) = (Vector3.one * grow, new Vector3(0, 0, -turn), alpha);
                if (Time.unscaledTime - play.last.Value.since >= GachaPlay.Popping) popping = null;
            }
        }

        // ---- BINGO2

        sealed class LuckBingo : Luck
        {
            readonly BingoPlay play;
            readonly Dictionary<int, RectTransform> balls = new();
            RectTransform lastBall;
            readonly List<RawImage> circles = new();
            float ringsSince, burstSince;
            RawImage burst;

            public LuckBingo(OnlinePages of) : base(of, "bingo") => play = new BingoPlay(server, this);
            public override void Load() => play.Load();
            protected override void Leaving() => play.Leave();
            protected override object Look => (play.state, play.failed, play.busy, play.running, Asking);

            static RectTransform Ball(Transform on, Vector2 at, float size, int number, bool marked)
            {
                var ball = At("Ball" + number, on, TopLeft, at, new Vector2(size, size));
                Framed(ball, marked ? new Color(1, 0.8f, 0.7f) : Color.white, marked ? new Color(1, 0.42f, 0.36f) : Paper, marked ? new Color(0.8f, 0.08f, 0.14f) : new Color(0.72f, 0.79f, 0.93f), size / 2, size * 0.05f);
                Label(number > 0 ? number.ToString() : "?", ball, Center, Vector2.zero, ball.sizeDelta, (int)(size * 0.46f), TextAnchor.MiddleCenter, marked ? Color.white : Ink, true);
                return ball;
            }

            protected override void Draw()
            {
                balls.Clear();
                circles.Clear();
                lastBall = null;
                var state = play.state;
                Say(play.Told, root, 0, 0, wide, 34, 23, Soft);
                if (state == null) { Button("重试", wide / 2 - 130, high / 2, 260, 84, UiKit.Look.Main, 34, play.Load, !play.CanRetry); return; }
                var chosen = state.Chosen;
                float side = Mathf.Clamp(wide * 0.34f, 336, 440), cell = Mathf.Min((high - 44) / 6, (wide - side - 14) / 7), top = 42;
                float left = (wide - side - 14 - cell * 7) / 2;
                Vector2 Spot(int column, int row) => new(left + column * cell, -(top + row * cell));
                var ground = Panel(left + cell - 4, top - 4, cell * 5 + 8, cell * 5 + 8);
                foreach (var ball in state.board.cells) balls[ball.index] = Ball(root, Spot(1 + ball.index % 5, ball.index / 5) + new Vector2(4, -4), cell - 8, ball.number, ball.marked);
                foreach (var line in state.board.lines)
                {
                    int i = line.index;
                    var at = i < 5 ? Spot(0, i) : i < 10 ? Spot(i - 4, 5) : i == 10 ? Spot(6, 5) : Spot(0, 5);
                    var gift = At("Line" + i, root, TopLeft, at + new Vector2(5, -5), new Vector2(cell - 10, cell - 10));
                    Clickable(Framed(gift, line.rewarded ? Yellow : Pale, new Color(0.35f, 0.5f, 0.95f), new Color(0.17f, 0.24f, 0.6f), 10, line.rewarded ? 4 : 2.5f).parent.GetComponent<Slant>(), () => About(line));
                    Prize(gift, Center, Vector2.zero, new Vector2(cell - 22, cell - 22), line.rewards.FirstOrDefault());
                    if (line.rewarded) { Shape(At("Done", gift, Bottom, new Vector2(0, 4), new Vector2(cell - 18, 28)), new Color(1, 0.6f, 0.1f, 0.95f), new Color(0.95f, 0.42f, 0.05f, 0.95f)); Label("已获得", gift, Bottom, new Vector2(0, 4), new Vector2(cell - 18, 28), 19, TextAnchor.MiddleCenter, Color.white); }
                    if (!line.complete) continue;
                    // The bar through the numbers of a full line, which stay readable.
                    var middle = Spot(1, 0) + new Vector2(cell * 2.5f, -cell * 2.5f);
                    if (i < 5) middle.y = -(top + (i + 0.5f) * cell); else if (i < 10) middle.x = left + (i - 3.5f) * cell;
                    var bar = At("Bar", root, new Vector2(0, 1), Vector2.zero, new Vector2(cell * (i < 10 ? 4.8f : 6.5f), cell * 0.3f));
                    (bar.pivot, bar.anchoredPosition, bar.localEulerAngles) = (Center, middle, new Vector3(0, 0, i < 5 ? 0 : i < 10 ? 90 : i == 10 ? -45 : 45));
                    Round(bar, new Color(1, 0.93f, 0.55f, 0.3f), new Color(1, 0.8f, 0.3f, 0.3f), 10).raycastTarget = false;
                }

                float x = wide - side, y = top - 4;
                var prize = Panel(x, y, side, 168);
                Prize(prize, TopLeft, new Vector2(10, -34), new Vector2(150, 126), chosen.rewards.FirstOrDefault());
                Say("最终奖励", prize, 14, 4, 200, 34, 23, Lit);
                Say(LotteryWords.Lines(chosen.rewards), prize, 166, 40, side - 178, 40, 25, Color.white);
                Say($"已核对 {state.board.cells.Count(ball => ball.marked)}/25 个数字", prize, 166, 78, side - 178, 32, 21, Soft);
                Button("更换面板", 166, 112, Mathf.Min(170, side - 178), 48, UiKit.Look.Second, 23, play.OpenPicker, !play.CanChange, prize);

                y += 178;
                bool close = side < 440;  // the button then lies under the numbers of things
                var stuff = Panel(x, y, side, close ? 182 : 128);
                Say("获得的数字", stuff, 14, 4, 130, 28, 19, Soft);
                lastBall = Ball(stuff, new Vector2(28, -34), 86, state.board.lastNumber ?? 0, state.board.lastNumber != null);
                Say($"普通宝石  <color=#ffef6a>{state.materials.regular.owned}</color>", stuff, 144, 6, side - 156, 30, 21, Color.white);
                Say($"活动宝石  <color=#ffef6a>{state.materials.special.owned}</color>", stuff, 144, 34, side - 156, 30, 21, Color.white);
                Say($"{state.materials.key.name}  <color=#ffef6a>{state.materials.key.owned}</color>", stuff, 144, 62, side - 156, 30, 21, Color.white);
                Button("兑换", close ? 14 : side - 122, close ? 126 : 8, close ? side - 28 : 112, close ? 48 : 50, UiKit.Look.Second, 24, play.OpenPacks, play.busy || state.packs.Length == 0 || !state.activity.open, stuff);
                Say($"下次使用 {play.Gem.name}", stuff, 144, 92, side - 156, 28, 18, Soft);

                y += close ? 192 : 138;
                var points = Panel(x, y, side, 132);
                Say($"积分 {state.points}/{chosen.mileagePoints}　剩余 <color=#ffef6a>{Mathf.Max(0, chosen.mileagePoints - state.points)}</color> 次", points, 14, 4, side - 90, 34, 22, Color.white);
                Button("?", side - 62, 6, 50, 44, UiKit.Look.Second, 28, play.Rules, !play.CanTell, points).name = "BINGO规则";
                Gauge(points, new Vector2(14, -52), side - 28, Mathf.Min(1, state.points / Mathf.Max(1f, chosen.mileagePoints)), 16);
                Button("领取奖励", 14, 76, side - 28, 48, UiKit.Look.Main, 25, play.Claim, !play.CanClaim, points);

                float push = Mathf.Min(88, (high - y - 142 - 10) / 2);
                y = high - 2 * push - 10;
                Button("单次抽取", x, y, side, push, UiKit.Look.Main, 34, () => play.Take(1), !play.CanDraw);
                if (play.running) Button("停止连抽", x, y + push + 10, side, push, UiKit.Look.Second, 34, play.Stop); else Button("连续抽取", x, y + push + 10, side, push, UiKit.Look.Main, 34, () => play.Take(10), !play.CanDraw);
            }

            async void About(BingoState.Line line) { if (!play.busy && !Asking) await Over(() => of.Answer($"第 {line.index + 1} 条连线奖励", LotteryWords.Lines(line.rewards) + (line.rewarded ? "\n（已获得）" : ""), "确定", null)); }

            protected override void Move()
            {
                if (burst)
                {
                    if (LotteryArt.Burst(Time.unscaledTime - burstSince) is { } now) { burst.texture = now.sheet; burst.Cut(now.piece.x, now.piece.y, now.piece.width, now.piece.height); }
                    else UnityEngine.Object.Destroy(burst.gameObject);
                }
                if (play.rings is not { } rings) { foreach (var circle in circles) if (circle) UnityEngine.Object.Destroy(circle.gameObject); circles.Clear(); return; }
                if (circles.Count == 0 || ringsSince != rings.since)
                {
                    foreach (var circle in circles) if (circle) UnityEngine.Object.Destroy(circle.gameObject);
                    circles.Clear();
                    ringsSince = rings.since;
                    void Around(RectTransform ball, string name) { if (!ball) return; float size = ball.sizeDelta.x * 200 / 90; ball.SetAsLastSibling(); circles.Add(Bundled(name, ball, Center, Vector2.zero, new Vector2(size, size))); }
                    Around(lastBall, "ring-last");
                    if (rings.cell >= 0 && balls.TryGetValue(rings.cell, out var there)) Around(there, "ring-check");
                }
                int frame = Mathf.Clamp(Mathf.FloorToInt((Time.unscaledTime - rings.since) / 0.04f), 0, 10);
                foreach (var circle in circles) if (circle) circle.uvRect = new Rect(frame / 11f, 0, 1 / 11f, 1);
            }

            public override Awaitable<int> Dialog(BingoAsk ask) => Over(async () =>
            {
                int answer = BingoPlay.Nothing;
                void Take(int given) { answer = given; of.Close(); }
                var state = play.state;
                RectTransform Card(string title, float width, float height) => of.Window(title, of.Over(shade, shade, ask.kind is not ("reward" or "mileage")), new Vector2(Mathf.Min(width, page.rect.width - 30), height));
                void Words(RectTransform on, string text, float y, float height, int px = 27) => Label(Lines(text, true), on, new Vector2(0.5f, 1), new Vector2(0, -y), new Vector2(on.sizeDelta.x - 60, height), px, TextAnchor.MiddleCenter, Ink).Fitted();
                void Buttons(RectTransform on, params (string name, UiKit.Look look, int given)[] all)
                {
                    float push = Mathf.Min(290, (on.sizeDelta.x - 60) / all.Length - 14);
                    for (int i = 0; i < all.Length; i++) { var (name, look, given) = all[i]; Push(on, name, Bottom, new Vector2((i - (all.Length - 1) / 2f) * (push + 14), 28), new Vector2(push, 86), look, 34, () => Take(given)); }
                }
                RectTransform card;
                if (ask.kind == "start") { card = Card("BINGO活动", 860, 480); Words(card, LotteryArt.Word("startBody"), 92, 250); Buttons(card, ("确定", UiKit.Look.Main, BingoPlay.Yes)); }
                else if (ask.kind is "reward" or "mileage")
                {
                    card = Card(ask.kind == "mileage" ? "积分奖励" : "BINGO活动", 860, 600);
                    if (ask.kind == "mileage") (burst, burstSince) = (Bundled("confetti-0", card, new Vector2(0.5f, 1), new Vector2(0, -60), new Vector2(716, 520)), Time.unscaledTime);
                    Prize(card, new Vector2(0.5f, 1), new Vector2(0, -96), new Vector2(260, 200), ask.items[0]);
                    Words(card, LotteryWords.Lines(ask.items), 306, 48, 32);
                    Words(card, ask.kind == "mileage" ? LotteryWords.Tinted("获得%s道具。", LotteryWords.Lines(ask.items)) + "|" + LotteryArt.Word("mileagePrizeDlgMsg2") : LotteryArt.Word(ask.message), 356, 110, 25);
                    Buttons(card, ("确定", UiKit.Look.Main, BingoPlay.Yes));
                }
                else if (ask.kind == "alert") { card = Card("提示", 780, 380); Words(card, $"{ask.missing}持有数量不足。|是否使用{ask.next}？", 100, 130, 30); Buttons(card, ("取消", UiKit.Look.Second, BingoPlay.Nothing), ("确定", UiKit.Look.Main, BingoPlay.Yes)); }
                else if (ask.kind == "warning") { card = Card("BINGO", 900, 500); Words(card, LotteryArt.Word("warnChangeBingoSet"), 92, 260, 26); Buttons(card, ("更换面板", UiKit.Look.Second, BingoPlay.Change), ("使用", UiKit.Look.Main, BingoPlay.Yes)); }
                else if (ask.kind == "select")
                {
                    card = Card("选择BINGO面板", 780, 560);
                    Words(card, "是否以当前BINGO面板开始？", 88, 44);
                    Prize(card, new Vector2(0.5f, 1), new Vector2(0, -140), new Vector2(260, 180), ask.set.rewards.FirstOrDefault());
                    Words(card, $"{LotteryWords.Lines(ask.set.rewards)}|所需积分 {ask.set.mileagePoints}", 326, 86, 28);
                    Buttons(card, ("取消", UiKit.Look.Second, BingoPlay.Nothing), ("确定", UiKit.Look.Main, BingoPlay.Yes));
                }
                else
                {
                    bool choose = ask.kind == "choose";
                    card = Card(choose ? "选择BINGO面板" : "BINGO面板最终奖励", 1240, choose ? 560 : 640);
                    if (choose) Words(card, $"选择要进行的BINGO面板。　已累计积分 {state.points}", 84, 40, 26);
                    float width = card.sizeDelta.x - 48, one = width / state.sets.Length;
                    for (int i = 0; i < state.sets.Length; i++)
                    {
                        var set = state.sets[i];
                        var place = At("Set" + set.id, card, TopLeft, new Vector2(24 + i * one, -(choose ? 134 : 96)), new Vector2(one - 10, 270));
                        var body = Body(place, choose && set.id == state.setId ? Yellow : Pale, new Color(0.35f, 0.4f, 0.95f));
                        if (choose) Clickable(body, () => Take(set.id));
                        Label(LotteryWords.Lines(set.rewards), place, new Vector2(0.5f, 1), new Vector2(0, -3), new Vector2(one - 24, 40), 23, TextAnchor.MiddleCenter, Color.white).Fitted();
                        Prize(place, new Vector2(0.5f, 1), new Vector2(0, -52), new Vector2(one - 40, 156), set.rewards.FirstOrDefault());
                        Label($"所需积分 {set.mileagePoints}", place, Bottom, new Vector2(0, 10), new Vector2(one - 20, 36), 23, TextAnchor.MiddleCenter, Lit).Fitted();
                    }
                    Words(card, LotteryArt.Word(choose ? "selectBingoSetTip" : "selectBingoSetTip2"), choose ? 420 : 376, choose ? 110 : 136, 22);
                    if (!choose) Buttons(card, ("确定", UiKit.Look.Main, BingoPlay.Yes));
                }
                while (card) await Awaitable.NextFrameAsync();
                return answer;
            });
        }

        // ---- 概率

        /// <summary>What the service tells of the chances: those of 寻宝, the limited prizes of a 扭蛋, and the rules by which something comes for certain.</summary>
        sealed class LuckOdds : Luck
        {
            HuntBoard hunt;
            GachaEntry[] entries;
            GachaDetail detail;
            BingoState bingo;
            string part = "hunt", failed;
            int asked;

            public LuckOdds(OnlinePages of) : base(of, "odds") { }
            protected override object Look => (hunt, entries, detail, bingo, part, failed);

            public override void Load() => Quietly(async () =>
            {
                failed = null;
                Again();
                try
                {
                    hunt = await server.TreasureHunt();
                    Again();
                    entries = (await server.Gachas()).lotteries;
                    if (entries.Length > 0) detail = await server.Gacha(entries[asked = 0].itemId);
                    Again();
                    bingo = await server.Bingo();
                }
                catch (ServerException refused) { failed = "概率读取失败：" + LotteryWords.Refusal(refused); Refused(refused, "", 3.2f); }
            });

            /// <summary>From the one that was asked for last, whose answer may still be on its way.</summary>
            async void Turn(int by)
            {
                int mine = asked = (asked + by + entries.Length) % entries.Length;
                try
                {
                    var read = await server.Gacha(entries[mine].itemId);
                    if (mine != asked) return;
                    detail = read;
                }
                catch (ServerException refused)
                {
                    if (mine != asked) return;
                    asked = Array.FindIndex(entries, one => one.itemId == detail.lottery.itemId);
                    Refused(refused, "", 3.2f);
                }
                Again();
            }

            protected override void Draw()
            {
                float x = 0;
                foreach (var (id, name) in new[] { ("hunt", "寻宝活动"), ("gacha", "精品道具"), ("bingo", "BINGO2") }) { Button(name, x, 0, 200, 56, part == id ? UiKit.Look.Main : UiKit.Look.Second, 26, () => { part = id; Again(); }); x += 212; }
                var rows = new List<(LotteryItem item, string name, string odds, string note)>();
                string told = "";
                if (part == "hunt" && hunt != null)
                {
                    told = "每次寻宝获得 1 种道具；标有次数的道具在该次数以内必得，使用活动放大镜不累计。";
                    foreach (var slot in hunt.slots.Where(slot => slot.slot < HuntPlay.Slots).OrderBy(slot => slot.slot)) rows.Add((slot.items.FirstOrDefault(), LotteryWords.Lines(slot.items), LotteryWords.Chance(slot.chance), slot.acquireCount > 0 ? $"{slot.acquireCount}次以内必得（还需{slot.Left}次）" : ""));
                    rows.Add((null, "寻宝神秘魔方", LotteryWords.Chance(hunt.others.chance), $"其他 {hunt.others.rewards} 种道具合计"));
                }
                else if (part == "gacha" && detail != null)
                {
                    told = $"{detail.lottery.name}：共 {detail.lottery.rewards} 种道具" + (detail.lottery.sets > 1 ? $"，每次从 {detail.lottery.sets} 个奖池各获得 1 种" : "，每次获得 1 种");
                    if (detail.mileage != null) foreach (var prize in detail.mileage.prizes) rows.Add((prize.items.FirstOrDefault(), LotteryWords.Lines(prize.items), "必得", $"累计 {prize.points} 次（已累计 {detail.mileage.points} 次）"));
                    foreach (var stock in detail.limited) rows.Add((stock.items.FirstOrDefault(), LotteryWords.Lines(stock.items), $"{stock.weight / 100f:0.##}%", $"限量 剩 {stock.left}/{stock.count}"));
                    foreach (var row in detail.summary) rows.Add((row.items.FirstOrDefault(), LotteryWords.Lines(row.items), row.notice ? "精品" : "", ""));
                    if (entries.Length > 1) { Button("‹", wide - 130, 0, 60, 56, UiKit.Look.Second, 40, () => Turn(-1)).name = "上一个扭蛋"; Button("›", wide - 60, 0, 60, 56, UiKit.Look.Second, 40, () => Turn(1)).name = "下一个扭蛋"; }
                }
                else if (part == "bingo" && bingo != null)
                {
                    told = "每次抽取 1 个数字；使用普通宝石累计积分，积分达标后必得最终奖励，活动宝石不累计积分。";
                    foreach (var set in bingo.sets) rows.Add((set.rewards.FirstOrDefault(), LotteryWords.Lines(set.rewards), "最终奖励", $"收集 25 个数字，或积分达到 {set.mileagePoints}" + (set.id == bingo.setId ? $"（当前 {bingo.points}）" : "")));
                    foreach (var line in bingo.board.lines) rows.Add((line.rewards.FirstOrDefault(), LotteryWords.Lines(line.rewards), "连线奖励", $"第 {line.index + 1} 条连线" + (line.rewarded ? "（已获得）" : "")));
                }
                else { Unread(failed ?? (part == "gacha" && entries?.Length == 0 ? "暂时没有可以使用的扭蛋。" : null)); return; }
                Say(told, root, 0, 62, wide, 40, 23, Soft);
                var list = At("List", root, TopLeft, new Vector2(0, -106), new Vector2(wide + 18, high - 106 + 14));
                of.Grid(rows.Count, "", 0, 104, (card, i) =>
                {
                    var (item, name, odds, note) = rows[i];
                    Framed(card, new Color(0.6f, 0.78f, 1), Color.white, new Color(0.89f, 0.93f, 1), 8, 2);
                    var place = At("Place", card, new Vector2(0, 0.5f), new Vector2(8, 0), new Vector2(76, 76));
                    Round(place, new Color(0.3f, 0.46f, 0.86f), new Color(0.17f, 0.24f, 0.55f), 8);
                    if (item == null) Bundled("cube", place, Center, Vector2.zero, new Vector2(64, 64)); else Prize(place, Center, Vector2.zero, new Vector2(70, 70), item);
                    float room = card.sizeDelta.x - 96;
                    Cut(Label(name, card, TopLeft, new Vector2(94, -8), new Vector2(room - 140, 40), 25, TextAnchor.MiddleLeft, Ink), 17);
                    Label(odds, card, TopRight, new Vector2(-14, -8), new Vector2(130, 40), 26, TextAnchor.MiddleRight, SkyDeep).Fitted();
                    Label(note, card, TopLeft, new Vector2(94, -48), new Vector2(room - 10, 34), 21, TextAnchor.MiddleLeft, Dim).Fitted();
                }, 0, 460, list);
            }
        }

        // ---- 福利

        /// <summary>The things that the lotteries give out free of charge every day.</summary>
        void OpenPerks()
        {
            if (NeedsStarter()) return;
            var from = page;
            Run(async () =>
            {
                HuntBoard hunt;
                GachaList gachas;
                try { (hunt, gachas) = (await server.TreasureHunt(), await server.Gachas()); }
                catch (ServerException refused) when (!refused.EndsLogin) { Tell(LotteryWords.Refusal(refused)); return; }
                if (page == from) Show();

                void Show()
                {
                    var card = Window("福利  每日免费道具", Over(shade, shade), new Vector2(980, 460));
                    float y = -100;
                    foreach (var (id, name, daily) in new[] { ("treasureHunt", "寻宝活动", hunt.daily), ("gacha", "精品道具 · BINGO2", gachas.daily) })
                    {
                        var row = At("Row", card, TopLeft, new Vector2(30, y), new Vector2(920, 150));
                        Framed(row, new Color(0.6f, 0.78f, 1), Color.white, new Color(0.89f, 0.93f, 1), 8, 2);
                        for (int i = 0; i < Mathf.Min(2, daily.items.Length); i++)
                        {
                            var place = At("Place", row, new Vector2(0, 0.5f), new Vector2(12 + i * 122, 0), new Vector2(112, 112));
                            Round(place, new Color(0.3f, 0.46f, 0.86f), new Color(0.17f, 0.24f, 0.55f), 8);
                            Prize(place, Center, Vector2.zero, new Vector2(100, 100), daily.items[i]);
                        }
                        Label(name, row, TopLeft, new Vector2(266, -14), new Vector2(430, 44), 30, TextAnchor.MiddleLeft, Ink).Fitted();
                        var what = Label(LotteryWords.List(daily.items), row, TopLeft, new Vector2(266, -58), new Vector2(430, 78), 23, TextAnchor.UpperLeft, Dim);
                        what.horizontalOverflow = HorizontalWrapMode.Wrap;
                        what.Fitted();
                        var push = Push(row, daily.available ? "领取" : daily.claimed ? "已领取" : "未开放", new Vector2(1, 0.5f), new Vector2(-18, 0), new Vector2(180, 80), daily.available ? Look.Main : Look.Off, 32, () => { if (daily.available) Take(id); });
                        push.name = "领取 " + name;
                        y -= 164;
                    }
                }
                void Take(string id) => Run(async () =>
                {
                    try
                    {
                        var given = await server.ClaimDaily(id);
                        (hunt, gachas) = (await server.TreasureHunt(), await server.Gachas());
                        if (page == from && dialog) Show();
                        Tell("已领取免费道具：" + LotteryWords.List(given));
                        await server.LoadOwned();
                    }
                    catch (ServerException refused) when (!refused.EndsLogin) { Tell(LotteryWords.Refusal(refused)); }
                });
            });
        }
    }
}
