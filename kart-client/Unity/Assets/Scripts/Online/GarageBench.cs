using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    public partial class OnlinePages
    {
        private protected bool Busy => busy;
        private protected static long Now => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();

        /// <summary>What is only tried on; it comes off with the page.</summary>
        private protected Outfit? trial;

        /// <summary>How many garages, also such that are left already, still write down a change; who changes the profile or reads it waits for them.</summary>
        int keeps;
        async Awaitable Kept() { while (keeps > 0) await Awaitable.NextFrameAsync(); }

        /// <summary>The name of an item; of what the shop does not sell, too.</summary>
        private protected static string NameOf(ShopItem item) => ItemPicture.Name(item.category, item.itemId) ?? item.name;

        /// <summary>What can be done to a kart in the garage, with the web client's rules, words and questions (client/src/ui/garage-*.ts), for the pages of the
        /// computer (DesktopGarage.cs) and of the phone (MobileGarage.cs).</summary>
        private protected abstract partial class Bench
        {
            protected enum Bay { Parts, Scrap, Level, Factory }
            protected const int Coating = 4, Lamp = 5, Effect = 6;
            protected const string NoChange = "练习车不支持部件、强化、改装或外观修改。", CoatingHint = "点击预览；确认装备后立即应用。取消预览恢复当前装备。";

            readonly OnlinePages pages;
            protected Bench(OnlinePages pages) => this.pages = pages;
            protected Server server => pages.server;
            protected ShopItem Named(OwnedItem one) => pages.Named(one);
            protected static GarageBook Book => Garage.Book;

            protected Bay bay;
            /// <summary>The filter of the list of karts: 0 all, 2 speed, 1 items.</summary>
            protected int filter;
            /// <summary>The slot whose parts are listed: 0 to 3 as in Garage.Slots, then Coating, Lamp and Effect.</summary>
            protected int spot;
            /// <summary>What is only looked at.</summary>
            protected GaragePart tried;
            protected GarageLook look;
            /// <summary>Whether the kart is asked to open, and whether there is no kart at all for 升级.</summary>
            protected bool opened, empty;
            protected string remark = "", sought = "";

            protected OwnedItem kart;
            protected ShopItem item;
            protected GarageKart about;
            protected GarageBuild build;

            // ---- what the two kinds of pages do each in its way

            protected abstract void Again();
            /// <summary>Whether the page is still there.</summary>
            protected abstract bool Shown { get; }
            /// <summary>The kart opens, with its flames, or closes; `turns`: it shows its back then, or its front again.</summary>
            protected abstract void Open(bool on, bool turns = true);
            /// <summary>Asks; without `no` it only tells.</summary>
            protected abstract void Ask(string title, string words, string yes, string no, Action then);
            /// <summary>Another kart is driven now; `lent`: whether 车辆改装 was open to the one before.</summary>
            protected virtual void Ridden(bool lent) { }
            /// <summary>The list of parts begins at its top again.</summary>
            protected virtual void Upwards() { }
            /// <summary>The page keeps the look of before while something is done with a kart that was only just chosen.</summary>
            protected virtual void Freeze(bool on) { }
            /// <summary>The server has not taken a change.</summary>
            protected virtual void Undone() => Again();

            // ---- the kart

            protected OwnedItem Driven => server.Owned.FirstOrDefault(one => one.category == Server.KartSlot && pages.Wearing(one)) ?? new OwnedItem { category = Server.KartSlot, itemId = pages.Worn(Server.KartSlot), systemKey = "practiceKart" };

            protected virtual void Take(OwnedItem one)
            {
                (kart, item, about) = (one, Named(one), Garage.Kart(one.itemId, one.systemKey) ?? new GarageKart { locks = new int[6], defaults = new int[4], functions = Array.Empty<string>() });
                build = server.Build(one.itemId);
                (tried, look, opened) = (null, null, false);
                if (spot >= Coating && !Spots.Contains(spot)) spot = 0;
            }

            protected bool Practice => kart.itemId == 0;
            protected string Title => NameOf(item);

            /// <summary>Puts the coating, lamp or flame that is only looked at on the kart, or what it has for good.</summary>
            protected void Wear()
            {
                pages.trial = look == null ? null : pages.Dressed.With(spot switch
                {
                    Coating => about.Xun ? KartDriving.XunCoatSlot : KartDriving.CoatSlot, Lamp => about.Xun ? KartDriving.XunLampSlot : KartDriving.LampSlot, _ => KartDriving.FlameSlot,
                }, look.id);
                pages.Redress();
            }

            protected bool keeping;

            /// <summary>Shows the change at once and keeps it; of several in a row the last is what counts.</summary>
            protected async void Keep(GarageBuild next, string said = "")
            {
                (build, remark, tried, look, Easel.Last) = (next, said, null, null, null);
                server.Change(kart.itemId, next);
                Again();
                if (keeping) return;
                keeping = true;
                pages.keeps++;
                int id = kart.itemId;
                try
                {
                    while (pages.Busy) await Awaitable.NextFrameAsync();
                    while (server.Changing) await server.Keep();
                }
                catch (ServerException ended) when (ended.EndsLogin)
                {
                    pages.home();  // which is the title now
                    pages.Tell(ended.Message);
                    return;
                }
                catch (Exception error)
                {
                    if (error is not ServerException) Debug.LogException(error);
                    pages.Tell(error is ServerException ? error.Message : "出错了，请重试");
                    server.TakeBack();
                    if (kart.itemId == id) build = server.Build(id);
                    Undone();
                }
                finally
                {
                    keeping = false;
                    pages.keeps--;
                }
                if (Shown) Wear();
            }

            /// <summary>Whenever the coatings are listed anew.</summary>
            protected void Hint() { if (bay == Bay.Parts && spot == Coating && !Practice) remark = CoatingHint; }

            /// <summary>A kart that is chosen here is driven from now on; `then` something is done with it at once, before the page shows it.</summary>
            protected void Ride(OwnedItem one, Action then = null)
            {
                if (one.itemId == kart.itemId && one.systemKey == kart.systemKey)
                {
                    bool worn = look != null;
                    (tried, look) = (null, null);
                    Upwards();
                    Open(false);
                    if (worn) Wear();
                    Hint();
                    Again();
                    return;
                }
                if (Content.Kart(one.itemId) == null) { pages.Tell($"{NameOf(Named(one))} 的模型还不能在这里用"); return; }
                pages.Run(async () =>
                {
                    await pages.Kept();
                    var before = kart;
                    bool lent = about.factory;
                    if (then != null) Freeze(true);
                    Take(one);
                    Open(false);
                    pages.trial = null;
                    Hint();
                    Again();
                    then?.Invoke();
                    try { await server.Equip(new Dictionary<int, OwnedItem> { [Server.KartSlot] = one }); }
                    catch { server.TakeBack(); Take(before); Undone(); throw; }
                    build = server.Build(one.itemId);
                    if (pages.menus.Dress != null) await pages.menus.Dress();
                    Ridden(lent);
                    Again();
                });
            }

            bool Lasts(OwnedItem one) => one.category == Server.KartSlot && (one.expiresAt == 0 || one.expiresAt > Now) && !server.Hidden(one);

            /// <summary>The karts of the page: the newest first, the practice kart last; `all` of them, whatever is searched.</summary>
            protected OwnedItem[] Karts(bool all = false)
            {
                string find = bay != Bay.Factory && !all ? sought.Trim().ToLowerInvariant() : "";
                return server.Owned.Where(one => Lasts(one)
                        && (bay != Bay.Level || one.itemId != 0 && Garage.Kart(one.itemId) is { Upgradable: true }) && (bay != Bay.Factory || one.itemId != 0 && Garage.Kart(one.itemId) is { factory: true })
                        && (all || bay == Bay.Factory || filter == 0 || Named(one).kartType == filter) && $"{NameOf(Named(one))} {Garage.Kart(one.itemId, one.systemKey)?.inside} {one.itemId}".ToLowerInvariant().Contains(find))
                    .OrderByDescending(one => one.itemId).ToArray();
            }

            /// <summary>How far a kart was raised; 0 also for those that cannot be.</summary>
            protected int LevelOf(OwnedItem one) => one.itemId != 0 && Garage.Kart(one.itemId, one.systemKey) is { Upgradable: true } ? (one.itemId == kart.itemId ? build : server.Build(one.itemId)).Level : 0;

            // ---- its values

            /// <summary>The five values as the page names them.</summary>
            protected static readonly string[] valueNames = { "加速度", "弯道", "漂移", "加速时间", "集气速度" };
            protected static readonly int[] shownAt = { 0, 2, 1, 3, 4 };

            /// <summary>The five values in the page's order: as they are, with the part that is looked at, and without any in its slot.</summary>
            protected (int[] now, int[] then, int[] without) Compared()
            {
                int[] Shown(int[] scores) => shownAt.Select(at => scores[at]).ToArray();
                var with = build.Copy();
                if (tried != null) with.parts[spot] = tried;
                return (Shown(Garage.Scores(about, build)), Shown(Garage.Scores(about, with)), Shown(Garage.Scores(about, build, about.Xun && tried != null ? spot : -1)));
            }

            protected static string Added(int by) => by >= 0 ? $"(+{by})" : $"({by})";

            /// <summary>The pictures of what a kart can do, by the keys of GarageKart.functions.</summary>
            protected static string FunctionSign(string key) => Garage.Spelled("tooltip_icon_" + functionSigns[key[(key.IndexOf('_') + 1)..]]);
            static readonly Dictionary<string, string> functionSigns = new()
            {
                ["draftMulAccelFactor"] = "드래프트발동", ["dualBoosterTickMax"] = "듀얼부스터", ["chargeBoostBySpeed"] = "부스터자동충전", ["wallCollGaugeMaxVelLoss"] = "벽충돌게이지증가", ["chargerSystemboosterUseCount"] = "차저시스템",
                ["chargerSystemForItemType"] = "차저시스템", ["SpeedSlotCapacity"] = "스피드전슬롯개수3", ["ItemSlotCapacity"] = "아이템전슬롯개수3", ["SpecialSlotCapacity"] = "배틀팀필살기2개", ["UseExtendedAfterBooster"] = "탈출순간부스터",
            };

            // ---- its parts and looks

            static readonly string[] spotNames = { "引擎", "方向盘", "车轮", "加速器", "车膜", "车灯", "加速器特效" };
            protected string SpotName(int at) => at < Coating ? Garage.SlotName(at, about.Family) : spotNames[at];
            protected int[] Spots => about.Xun ? new[] { 0, 1, 2, 3, Coating, Lamp, Effect } : about.Family == "v1" ? new[] { 0, 1, 2, 3, Coating, Lamp } : new[] { 0, 1, 2, 3 };
            /// <summary>Whose parts they are.</summary>
            protected string FamilyName => about.Family switch { "xun" => "迅引擎", "v1" => "V1引擎", "x" => "X引擎", _ => "车辆部件" };
            protected GarageLook[] Looks(int at) => (at == Coating ? Book.coatings : at == Lamp ? Book.lamps : Book.effects.Reverse()).Where(one => one.family == (about.Xun ? "xun" : "classic")).ToArray();
            protected int Worn(int at) => at == Coating ? build.coating : at == Lamp ? build.lamp : build.effect;
            protected GarageLook WornLook(int at) => Looks(at).FirstOrDefault(one => one.id == Worn(at));
            protected bool Locked(int at) => at < Coating ? about.Locked(at) : at == Coating ? about.CoatingLocked || about.Grade is not (8 or 9) : at == Lamp ? about.LampLocked : about.EffectLocked;
            protected GaragePart[] Stock() => about.Family == null || spot >= Coating || Practice ? Array.Empty<GaragePart>() : Garage.Parts(about.Family, spot);
            /// <summary>Nothing of one's own sits in the slot.</summary>
            protected bool Bare => Practice || (spot < Coating ? build.parts[spot] == null : Worn(spot) == 0);
            /// <summary>What 部件强化 of a 迅 leads to, or null.</summary>
            protected GaragePart Better => Array.Find(Stock(), part => part.itemId == Garage.In(about, build, spot)?.itemId + 1);

            protected static string LookIcon(GarageLook one) => Garage.Spelled($"parts:{one.icon[14..^4]}");
            protected string DefaultLamp => about.Xun ? "parts~3apartsTailLamp12_0" : "parts~3apartsTailLamp_0";

            protected virtual void Choose(int at)
            {
                (spot, tried, look) = (at, null, null);
                if (at == Coating) remark = CoatingHint;
                Wear();
                Open(false, opened);
                Again();
            }

            protected void TryLook(GarageLook one)
            {
                look = one;
                remark = spot == Coating ? $"试穿：{one.title}。可拖动车辆或开启变形预览，不会写入装备。" : $"预览：{one.title}，尚未装备。";
                Wear();
                if (spot != Coating) Open(true);
                Again();
            }

            /// <summary>The end of every trial.</summary>
            protected void Drop()
            {
                if (look != null && spot != Coating) Open(false);
                (tried, look) = (null, null);
                Wear();
            }

            /// <summary>The lamp of a V1 is seen on the open kart only.</summary>
            protected void LampPreview()
            {
                var worn = WornLook(Lamp);
                look = opened ? null : worn;
                remark = opened ? "已取消车灯预览。" : $"预览：{worn?.title ?? "基础车灯"}，尚未装备。";
                Wear();
                Open(!opened);
            }

            // ---- what is asked before something is changed

            protected void Fit(GaragePart part)
            {
                var next = build.Copy();
                next.parts[spot] = part;
                Keep(next);
            }

            protected void AskPart(GaragePart part)
            {
                if (part != null) Ask("装备强化部件", $"装备[{Garage.NameOf(part)}]时，将消耗1个该部件，\n且当前已装备的部件将消失。\n确定装备吗?", "是", "否", () => Fit(part));
                else Ask("确认", $"将{SpotName(spot)}恢复为原装配置并立即生效？", "确定", "取消", () => Fit(null));
            }

            protected void AskLook(int at, GarageLook one)
            {
                string question = at != Coating ? one != null ? $"确定装备「{one.title}」并立即生效？\n不消耗库存。" : "确定恢复此外观槽的原装效果并立即生效？\n不消耗库存。"
                    : one != null ? $"确定装备「{one.title}」并立即生效？" : "确定卸下车膜，恢复车辆原有材质并立即生效？";
                Ask("确认", question, "确定", "取消", () =>
                {
                    var next = build.Copy();
                    int id = one?.id ?? 0;
                    if (at == Coating) next.coating = id; else if (at == Lamp) next.lamp = id; else next.effect = id;
                    Open(false, false);
                    Keep(next, at == Coating ? CoatingHint : "外观部件已更新并立即生效。");
                });
            }

            /// <summary>拆除: what sits in the slot comes off.</summary>
            protected void AskOff() { if (spot < Coating) AskPart(null); else AskLook(spot, null); }

            protected void AskReset()
            {
                if (Practice) { remark = NoChange; return; }
                Ask("确认", "部件、强化、改装和外观记录将清除并立即生效。\n是否确认恢复原装？", "确定", "取消", () =>
                {
                    if (look != null && spot != Coating || build.Raised || build.coating + build.lamp + build.effect > 0) Open(false, false);
                    Keep(new GarageBuild(), "已恢复原装并立即生效。");
                });
            }
        }
    }
}
