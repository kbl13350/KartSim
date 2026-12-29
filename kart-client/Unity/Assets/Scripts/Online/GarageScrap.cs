using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using UnityEngine;

namespace KartClient
{
    public partial class OnlinePages
    {
        private protected abstract partial class Bench
        {
            /// <summary>分解: what can be taken to pieces and what the fragments buy (client/src/season/garage.ts).</summary>
            protected abstract class Scrapyard
            {
                protected const int Most = 16;
                protected static readonly string[] qualities = { "", "终极", "稀有", "高级", "普通" };
                protected static Dictionary<string, string> Words => Book.trees["scrap"].strings;
                protected static Dictionary<string, string> Changing => Book.trees["exchange"].strings;

                readonly Bench bench;
                readonly OnlinePages pages;
                protected readonly HashSet<int> filter = new() { 1, 2, 3, 4 };
                protected readonly Dictionary<string, ScrapItem> chosen = new();
                /// <summary>What was asked of the server and not answered for certain: it is asked again under the same number.</summary>
                readonly Dictionary<string, string> unsettled = new();
                protected Server.Scrap data;
                /// <summary>What came of the last pieces.</summary>
                protected Server.ScrapGain[] gains = Array.Empty<Server.ScrapGain>();
                protected bool parts, busy;

                protected Scrapyard(Bench bench, bool parts) => (this.bench, pages, this.parts) = (bench, bench.pages, parts);

                public abstract void Again();
                /// <summary>Whether its page is still there.</summary>
                protected abstract bool Shown { get; }
                protected abstract Awaitable<bool> Sure(string title, string words);
                protected abstract void HowMany(ScrapItem one);
                /// <summary>The server has done it; `bought`: fragments were given for a part.</summary>
                protected abstract void Settled(bool bought);

                public async Awaitable Load()
                {
                    data = await pages.server.LoadScrap();
                    int driven = pages.server.Equipped.TryGetValue(Server.KartSlot, out int worn) ? worn : 0;
                    data.items = (data.items ?? Array.Empty<ScrapItem>()).Where(one => one.category != Server.KartSlot || one.itemId != bench.kart.itemId && one.itemId != driven).ToArray();
                }

                protected ScrapItem[] Items() => data.items.Where(one => one.category == Server.KartSlot != parts && filter.Contains(one.quality)).ToArray();
                protected static string Key(ScrapItem one) => $"{one.category}:{one.itemId}";
                protected int Pieces(int engine) => data.pieces.TryGetValue(engine.ToString(), out int count) ? count : 0;

                protected virtual void Side(bool to)
                {
                    (parts, gains) = (to, Array.Empty<Server.ScrapGain>());
                    chosen.Clear();
                }

                protected void Toggle(ScrapItem one)
                {
                    if (chosen.Remove(Key(one))) return;
                    if (chosen.Count >= Most) { pages.Tell("最多选择16项"); return; }
                    if (one.category != Server.KartSlot && one.count > 1) HowMany(one); else Pick(one, 1);
                }

                /// <summary>False when there are not so many of it.</summary>
                protected bool Pick(ScrapItem one, string typed)
                {
                    if (!int.TryParse(typed, out int many) || many < 1 || many > one.count) { pages.Tell(Words["errorDisassembleCount"].Replace('|', '\n')); return false; }
                    Pick(one, many);
                    return true;
                }

                void Pick(ScrapItem one, int count) { one.chosen = count; chosen[Key(one)] = one; Again(); }

                /// <summary>The picture of a part or fragment, or null where another way shows it: the films of 迅 parts and all other things.</summary>
                protected static Texture2D Picture(int category, int itemId, int engine, int quality)
                {
                    string picture = category switch
                    {
                        >= 63 and <= 66 => $"parts{new[] { "Engine", "Handle", "Wheel", "Booster" }[category - 63]}_{engine - 6}{quality}",
                        68 => "partsCoating_" + itemId, 76 => "partsCoating12_" + itemId, 69 => "partsTailLamp_" + itemId, 77 => "partsTailLamp12_" + itemId,
                        67 when itemId <= 2 => "partsPiece_" + itemId,
                        _ => null,
                    };
                    return picture == null ? null : Garage.Art(Garage.Spelled("parts:" + picture)) ?? Garage.Art(picture);
                }
                protected static GaragePart XunPart(int category, int itemId) =>
                    category is >= 72 and <= 75 ? Array.Find(Book.parts, one => one.family == "xun" && one.slot == Garage.Slots[category - 72] && one.itemId == itemId) : null;

                protected static string Filled(string text, params object[] values) { int at = 0; return Regex.Replace(GameLanguage.Translate(text), "%[sd]", _ => values[at++].ToString()); }

                protected void Start()
                {
                    if (chosen.Count == 0) return;
                    var all = data.items.Where(one => chosen.ContainsKey(Key(one))).ToArray();
                    var checks = new List<string> { string.Join("、", all.Select(one => one.name + (one.chosen > 1 ? " × " + one.chosen : ""))) + "||" + Filled(Words["disassembleFeeMsg" + (parts ? 1 : 0)], all.Sum(one => one.chosen), 0, 0) };
                    if (all.Any(one => one.alert)) checks.Add(Words["disassembleLevelMsg"]);
                    string command = string.Join(",", all.Select(one => $"{one.Key}:{one.chosen}"));
                    Commit("分解", checks, command, id => pages.server.TakeApart(all, id), false);
                }

                protected int Price(int engine, int grade) => data.costs[engine.ToString()][grade - 1];

                protected void Buy(int engine, int grade)
                {
                    int price = Price(engine, grade);
                    if (Pieces(engine) < price) { pages.Tell(Changing["changeFailMsg"]); return; }
                    string kind = engine == 8 ? "V1" : "X";
                    Commit("兑换部件碎片", new[] { Filled(Changing["confirmPartsChange"], price, kind, kind, qualities[grade]) }, $"exchange {engine} {grade} {price}", id => pages.server.Exchange(engine, grade, price, id), true);
                }

                /// <summary>Asks one question after the other and then the server; meanwhile nothing on the page can be pressed.</summary>
                async void Commit(string title, IEnumerable<string> checks, string command, Func<string, Awaitable<Server.ScrapGain[]>> act, bool bought)
                {
                    if (busy) return;
                    busy = true;
                    Again();
                    try
                    {
                        foreach (string check in checks) if (!await Sure(title, check)) return;
                        if (!unsettled.TryGetValue(command, out string id)) unsettled[command] = id = Guid.NewGuid().ToString();
                        try { gains = await act(id); }
                        catch (ServerException error) when (!error.Retry) { unsettled.Remove(command); throw; }
                        unsettled.Remove(command);
                        chosen.Clear();
                        if (!Shown) return;
                        Settled(bought);
                        if (bought && gains.Length > 0) pages.Tell(Filled(Changing["resultMsg"], gains[0].name).Replace('|', '\n'));
                    }
                    catch (ServerException error) when (!error.EndsLogin) { if (Shown) pages.Tell(Refused(error.Code)); }
                    catch (ServerException error) { pages.home(); pages.Tell(error.Message); }
                    finally
                    {
                        try { if (Shown) await Load(); }
                        catch (ServerException) { if (Shown) pages.Tell("读取物品失败，请重新打开分解界面。"); }
                        foreach (string key in chosen.Keys.ToArray())
                        {
                            var now = Array.Find(data.items, one => Key(one) == key && one.updated == chosen[key].updated);
                            if (now == null) chosen.Remove(key); else { now.chosen = chosen[key].chosen; chosen[key] = now; }
                        }
                        busy = false;
                        Again();
                    }
                }

                static string Refused(string code) => code switch
                {
                    "SEASON_CLOSED" => "活动时间已过或还未开始", "GARAGE_CHANGED" => "车辆或部件状态已变化，请重新选择", "QUANTITY_LIMIT" => "超过部件碎片携带数量上限", "ITEM_NOT_ENOUGH" => "材料不足，请检查奖励箱",
                    "PRICE_CHANGED" => "价格已变化，请刷新后重试", "INVALID_SEASON_ACTION" => "操作无效，请刷新后重试", "REQUEST_ID_CONFLICT" => "请求冲突，请刷新重试",
                    "NETWORK_ERROR" or "INVALID_RESPONSE" => "无法连接活动服务，请重试", _ => "活动服务暂不可用 · " + code,
                };
            }
        }
    }
}
