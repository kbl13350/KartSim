using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>The two large windows of 小屋: 成就 (my-room-career.ts) and 道具图鉴 (my-room-dictionary.ts).</summary>
    sealed partial class DesktopPages
    {
        sealed partial class House
        {
            const int Line = 0x96a5be, Paper = 0xfafbfd, Under = 0xd6e4f8;

            /// <summary>The plain bar beside a list that moves by pixels; a click goes on by nine tenths of what is seen.</summary>
            void Scroller(Easel b, string name, Rect track, float shown, float all, float at, Action<float> by)
            {
                if (all <= shown) return;
                float thumb = Mathf.Max(50, track.height * shown / all), top = track.y + (track.height - thumb) * at / (all - shown);
                b.Fill(track.x, track.y, track.width, track.height, 0x2a3750, 0.18f);
                b.Fill(track.x + 2, top, track.width - 4, thumb, 0x546481, 0.75f);
                b.Press(name, track.x, track.y, track.width, track.height, () => by((ShopUi.Pointer(page).y < top + thumb / 2 ? -0.9f : 0.9f) * shown));
            }

            // ---- 成就

            async Awaitable Career()
            {
                const float step = 138, left = 431, top = 141, high = 527;
                var list = await visit.Look(server.Careers);
                if (list == null || !Here) return;
                var tree = windows["career"];
                int tab = 0, filter = 0;
                bool busy = false, choosing = false;
                float at = 0;
                await Open(done =>
                {
                    RectTransform window = null;
                    Easel board = null, rows = null, above = null;
                    void Again() { board.Again(); rows.Again(); above.Again(); }
                    (CareerInfo info, CareerState state)[] Now() => tab == 0 ? Array.Empty<(CareerInfo, CareerState)>() : MyRoomBook.CareersOf(list, tab, MyRoomBook.Filters[filter].id);
                    void By(float pixels) { at = Mathf.Clamp(at + pixels, 0, Mathf.Max(0, Now().Length * step - high)); rows.Again(); above.Again(); }
                    void Shut() { if (busy) return; of.Lower(window); done(); }
                    void Go(int to) { choosing = false; if (tab != to) (tab, at, filter) = (to, 0, 0); Again(); }
                    async void Complete(CareerInfo info)
                    {
                        if (busy) return;
                        (busy, choosing) = (true, false);
                        Again();
                        string words;
                        try
                        {
                            var gain = await server.CompleteCareer(info.id);
                            list = await server.Careers();
                            words = MyRoomBook.Gained(info, gain);
                        }
                        catch (ServerException refused) { words = refused.Code == "CAREER_ALREADY_COMPLETED" ? "成就已完成" : "发生了未知错误。"; }
                        busy = false;
                        if (!window) return;
                        By(0);
                        Again();
                        await of.Message("完成成就", words);
                    }
                    window = of.Raise("成就", () => { if (choosing) { choosing = false; above.Again(); } else Shut(); });
                    board = Paint(window, b =>
                    {
                        var totals = MyRoomBook.Totals(list);
                        b.Tree(tree, new Easel.Hooks
                        {
                            centred = true,
                            visible = (name, _) => name switch
                            {
                                "completePopupWnd" or "blinkLoadingWindow" or "tabNew" => false, "careerSummaryBg" => tab == 0, "careerDetailWindow" => tab != 0, "emptyTabBg" => tab != 0 && Now().Length == 0, _ => null,
                            },
                            label = name => name switch
                            {
                                "riderLvLabel" => "Lv." + list.progress.level, "riderNameLabel" => list.nickname, "careerPointLabel" => list.points.ToString(),
                                "tabDetailTitle" => MyRoomBook.CareerTabs.SelectMany(one => one.tabs).FirstOrDefault(one => one.sub == tab).name ?? "",
                                _ => name.StartsWith("SummaryLabel_") ? $"{totals[name[^1] - '1'].done} / {totals[name[^1] - '1'].all}" : null,
                            },
                            draw = (name, node, place) =>
                            {
                                if (name == "grove") { b.Draw(MyRoomBook.Sign("g-" + list.progress.glove), place.x, place.y, place.width, place.height); return true; }
                                if (!name.StartsWith("SummaryGaugePanel_")) return name is "careerList" or "careerScrollBar" or "tabDetailCombo";
                                var (made, all) = totals[name[^1] - '1'];
                                var bar = windows.Art(node.picture);
                                float share = all == 0 ? 0 : (float)made / all;
                                if (share > 0) b.Draw(bar, place.x, place.y, place.width * share, place.height, new Rect(0, 0, bar.width * share, bar.height));
                                return true;
                            },
                            after = (name, place) =>
                            {
                                if (name == "lastestSetCareerLabel") Recent(b, place);
                                if (name.StartsWith("tab_") && int.TryParse(name[4..], out int sub) && MyRoomBook.Waiting(list, sub)) b.Art("career_img_newICON", place.x - 14, place.y + 6, 32, 18);
                            },
                            button = name => name == "cancelButton" ? (Shut, false, false, "关闭") : name == "tab_SummaryButton" ? (() => Go(0), false, tab == 0, "成就概要")
                                : name.StartsWith("tab_") && int.TryParse(name[4..], out int sub) ? (() => Go(sub), false, tab == sub, "tab" + sub) : null,
                        });
                    }).Now();
                    rows = Paint(window, b =>
                    {
                        var all = Now();
                        for (int i = (int)(at / step); i < all.Length && i * step - at < high; i++) Row(b, all[i].info, all[i].state, top + i * step - at);
                    }, "Rows", true, left - 4, top, 980, high);
                    above = Paint(window, b =>
                    {
                        if (tab == 0) return;
                        Scroller(b, "滚动成就列表", new Rect(1411, 143, 12, high), high, Now().Length * step, at, By);
                        Rect box = new(1267, 118, 140, 24);
                        void Choice(string name, float y, int ground)
                        {
                            b.Edged(box.x, y, box.width, box.height, Line, ground);
                            b.From(name, box.x + 10, y + 12, 16, Ink);
                        }
                        Choice(MyRoomBook.Filters[filter].name, box.y, Paper);
                        for (int i = 0; i < 7; i++) b.Fill(box.xMax - 18 + i * 5 / 7f, box.y + 9, 10 - i * 10 / 7f, i + 1, Muted);
                        b.Press("筛选成就", box.x, box.y, box.width, box.height, () => choosing = !choosing);
                        if (!choosing) return;
                        for (int i = 0; i < MyRoomBook.Filters.Length; i++)
                        {
                            int one = i;
                            string name = "≡" + MyRoomBook.Filters[i].name;
                            float y = box.yMax + i * 24;
                            Choice(MyRoomBook.Filters[i].name, y, b.StateOf(name) > 0 ? Under : Paper);
                            b.Press(name, box.x, y, box.width, 24, () => { (filter, choosing, at) = (one, false, 0); Again(); });
                        }
                    }, "Above").Now();
                    rows.Now();
                    foreach (var one in new[] { board, rows, above }) one.rolled = (_, pixels) => { if (tab != 0) By(pixels); };

                    void Row(Easel b, CareerInfo info, CareerState state, float y)
                    {
                        var needs = MyRoomBook.Conditions(info, state, list);
                        int point = Mathf.Clamp(Mathf.RoundToInt(info.rewardPoint / 5f), 1, 10);
                        b.Tree(windows["careerRow"], new Easel.Hooks
                        {
                            centred = true,
                            visible = (name, _) => name switch
                            {
                                "completeCareerBg" => state.Done, "career_size1" => needs.Length <= 1, "career_size2" => needs.Length == 2, "career_size3" => needs.Length >= 3, "rewardContainer" => info.rewardEmblemId > 0,
                                "rewardStock" => false, "completeBtn" => list.owner && state.Ready, "careerHelpIcon" => !string.IsNullOrEmpty(info.help), _ => null,
                            },
                            picture = name => name == "careerPoint" ? $"career_img_point{(state.Done ? 3 : state.Ready ? 2 : 1)}_{point}" : name.StartsWith("careerInfoStar") ? "career_img_star_" + (Need(name).done ? 1 : 0) : null,
                            draw = (name, _, place) =>
                            {
                                string sign = name switch { "careerIcon" => "c-" + info.texture, "rewardEmblem" => "e-" + info.rewardEmblemId, _ => null };
                                if (sign != null) b.Draw(MyRoomBook.Sign(sign), place.x, place.y, place.width, place.height);
                                return sign != null;
                            },
                            label = name => name switch
                            {
                                "careerName" => info.title, "careerHelp" => state.untracked ? info.help + "（当前版本暂不统计）" : info.help ?? "", "careerCompleteDate" => MyRoomBook.Date(state.completedAt),
                                _ => name.StartsWith("careerInfo") ? Need(name).text ?? "" : null,
                            },
                            button = name => name == "completeBtn" ? (() => Complete(info), busy, false, "点击完成 " + info.title) : null,
                        }, left, y);
                        (string text, bool done) Need(string name) => needs.ElementAtOrDefault(name.Contains('_') ? name[^1] - '1' : 0);
                    }
                });

                void Recent(Easel b, Rect label)
                {
                    for (int i = 0; i < list.recent.Length && i < 6; i++)
                    {
                        if (!MyRoomBook.Careers.TryGetValue(list.recent[i].id, out var info)) continue;
                        string date = MyRoomBook.Date(list.recent[i].completedAt);
                        b.Tree(windows["careerDone"], new Easel.Hooks
                        {
                            centred = true,
                            label = name => name switch { "completeCareerName" => info.title, "completeCareerDate" => date, _ => null },
                            draw = (name, _, place) => { if (name != "completeCareerIcon") return false; b.Draw(MyRoomBook.Sign("c-s_" + info.texture), place.x, place.y, place.width, place.height); return true; },
                        }, label.x + i % 2 * 494, label.y + 34 + i / 2 * 104);
                    }
                }
            }

            // ---- 道具图鉴

            static readonly string[] tabButtons = { "kartTabBtn", "characterTabBtn", "equipTabBtn", "decoTabBtn" }, cardButtons = { "kartGroupBtn", "characterGroupBtn", "equipGroupBtn", "decoGroupBtn" };
            static readonly string[] gauges = { "totalKart", "speedKart", "itemKart", "character", "pet", "flyingPet", "balloon", "headBand", "goggle", "aura", "paint", "skidMark" };
            static readonly string[] countNames = { "Kart", "SpeedKart", "ItemKart", "Character", "Pet", "FlyingPet", "Balloon", "HeadBand", "Goggle", "Aura", "Paint", "SkidMark" };
            static readonly string[] figures = { "repItem3_0", "repItem3_2", "repItem3_1", "repItem1", "repItem21", "repItem52", "repItem9", "repItem11", "repItem8", "repItem26", "repItem2", "repItem27" };

            async Awaitable Dictionary()
            {
                const int columns = 9;
                const float wide = 146, high = 140, gap = 3, step = high + gap, left = 121, top = 224, seen = 4 * step + gap;
                var list = await visit.Look(server.Dictionary);
                if (list == null || !Here) return;
                var tree = windows["dictionary"];
                var held = new MyRoomDictionary(server, list, NameOf);
                bool main = true, busy = false, choosing = false;
                int group = 0, sub = 0, grade = 0;
                float at = 0;
                await Open(done =>
                {
                    RectTransform window = null;
                    Easel board = null, grid = null, above = null;
                    InputField search = null;
                    var rings = new List<Image>();
                    int Part() => group * 3 + sub;
                    MyRoomDictionary.Kept[] Now() => held.Of(Part(), grade, search ? search.text : "");
                    float Whole() => (Now().Length + columns - 1) / columns * step + gap;
                    void By(float pixels) { at = Mathf.Clamp(at + pixels, 0, Mathf.Max(0, Whole() - seen)); grid.Again(); above.Again(); }
                    void Show()
                    {
                        for (int i = 0; i < rings.Count; i++) { rings[i].fillAmount = held.shares[i]; rings[i].gameObject.SetActive(main && held.shares[i] > 0); }
                        search.gameObject.SetActive(!main);
                        grid.gameObject.SetActive(!main);
                        By(0);
                        board.Again();
                    }
                    void Shut() { if (busy) return; of.Lower(window); done(); }
                    void Go(int to, int part)
                    {
                        if (main || group != to) { grade = 0; search.text = ""; }
                        (main, group, sub, at, choosing) = (false, to, part, 0, false);
                        Show();
                    }
                    void Back() { (main, choosing) = (true, false); Show(); }
                    void To(int one) { (grade, at, choosing) = ((one + MyRoomDictionary.Grades) % MyRoomDictionary.Grades, 0, false); Show(); }
                    async void Claim()
                    {
                        if (busy) return;
                        choosing = false;
                        if (list.claimable <= 0) { await of.Message("道具图鉴", windows.Word("dictionary", "newDictionaryItemZero")); return; }
                        busy = true;
                        board.Again();
                        string words = null;
                        if (await Rewarded(list.claimable, list.claimable * list.reward.count))
                        {
                            try
                            {
                                var gain = await server.ClaimDictionary();
                                held = new MyRoomDictionary(server, list = gain.dictionary, NameOf);
                                words = windows.Word("dictionary", "getRewardSuccess").Replace("%s", "K币").Replace("%d", gain.koin.ToString());
                            }
                            catch (ServerException refused) { words = windows.Word("dictionary", refused.Code == "NOTHING_TO_CLAIM" ? "noMoreGetRewardItem" : "addRewardError"); }
                        }
                        busy = false;
                        if (!window) return;
                        Show();
                        if (words != null) await of.Message("道具图鉴", words);
                    }
                    window = of.Raise("道具图鉴", () => { if (choosing) { choosing = false; above.Again(); } else if (!main) Back(); else Shut(); });
                    board = Paint(window, b => b.Tree(tree, new Easel.Hooks
                    {
                        centred = true,
                        visible = (name, _) => name switch
                        {
                            "mainPage" => main, "itemTabGroup" => !main, "rewardBtn" => list.owner, "kartEngineGradeBar" => group == 0, "homBtn" => false,
                            _ => name.StartsWith("repItem") ? main : name.EndsWith("MaskOver") ? held.shares[Array.IndexOf(gauges, name[..^8])] >= 1 : name.Length > 5 && name[^5..^1] == "Mask" ? false : null,
                        },
                        draw = (name, node, place) =>
                        {
                            if (name is "itemSelector" or "itemListBar" or "gradeListBox" or "searchEdit" || name.EndsWith("Gauge")) return true;
                            if (name is "totalCollectPercent" or "curCollectPercent")
                            {
                                float share = name[0] == 't' ? list.total == 0 ? 0 : (float)list.collected / list.total : held.shares[Part()];
                                if (share > 0) b.Art(node.picture, place.x, place.y, (name[0] == 't' ? 1144 : place.width) * Mathf.Min(1, share), place.height);
                                return true;
                            }
                            if (name.StartsWith("repItem"))
                            {
                                if (held.all[Array.IndexOf(figures, name)].FirstOrDefault(one => one.here) is { } first) b.Thing(first.category, first.id, place.x, place.y, place.width, place.height, 1, place.width);
                                return true;
                            }
                            if (node.kind != "CharPanel") return false;
                            float x = place.xMax - 14;
                            foreach (char digit in ((int)(held.shares[Array.IndexOf(countNames, name[5..^3])] * 100 + 0.0001f)).ToString().Reverse()) { b.Art(node.picture, x, place.y, 14, 19, new Rect("1234567890".IndexOf(digit) * 14, 0, 14, 19)); x -= 13; }
                            return true;
                        },
                        picture = name => name.StartsWith("subTab_") ? $"collect_btn_2depthMenu{group + 1}{name[^1] - '0' + 1}_{(name[^1] - '0' == sub ? 3 : b.StateOf(name) + 1)}@zz" : null,
                        label = name =>
                        {
                            switch (name)
                            {
                                case "registedItemCount": return list.collected.ToString();
                                case "totalItemCount": return " / " + list.total;
                                case "curCnt": return held.all[Part()].Count(one => one.here).ToString();
                                case "totalCnt": return held.all[Part()].Length.ToString();
                                case "leftGrade": return MyRoomDictionary.Grade(grade - 1);
                                case "rightGrade": return MyRoomDictionary.Grade(grade + 1);
                            }
                            if (!name.EndsWith("Count")) return null;
                            bool here = name.StartsWith("registed");
                            int index = Array.IndexOf(countNames, name[(here ? 8 : 5)..^5]);
                            return index < 0 ? null : here ? held.all[index].Count(one => one.here).ToString() : " / " + held.all[index].Length;
                        },
                        button = name =>
                        {
                            int tab = Array.IndexOf(tabButtons, name), card = Array.IndexOf(cardButtons, name);
                            if (tab >= 0) return (() => Go(tab, 0), busy, tab == group, "图鉴" + MyRoomBook.Shelves[tab].name);
                            if (card >= 0) return (() => Go(card, 0), busy, false, MyRoomBook.Shelves[card].name);
                            if (name.StartsWith("subTab_")) { int part = name[^1] - '0'; return (() => Go(group, part), busy, false, null); }
                            return name switch
                            {
                                "close" => (Shut, busy, false, "关闭"), "rewardBtn" => (Claim, busy, false, "领取奖励"), "backBtn" => (Back, busy, false, "返回"),
                                "leftGrade" => (() => To(grade - 1), busy, false, null), "rightGrade" => (() => To(grade + 1), busy, false, null), _ => null,
                            };
                        },
                    }));
                    for (int i = 0; i < held.all.Length; i++)
                    {
                        var node = WebWindows.Find(tree, gauges[i] + "Gauge");
                        var ring = WebUi.Box("Ring", window, node.at[0], node.at[1], node.at[2], node.at[3]).gameObject.AddComponent<Image>();
                        var picture = windows.Art(node.picture);
                        ring.sprite = Sprite.Create(picture, new Rect(0, picture.height - node.uv[3], node.uv[2], node.uv[3]), new Vector2(0.5f, 0.5f));
                        (ring.type, ring.fillMethod, ring.fillOrigin, ring.fillClockwise, ring.raycastTarget) = (Image.Type.Filled, Image.FillMethod.Radial360, (int)Image.Origin360.Top, true, false);
                        rings.Add(ring);
                    }
                    grid = Paint(window, b =>
                    {
                        if (main) return;
                        var items = Now();
                        for (int i = (int)(at / step) * columns; i < items.Length && i / columns * step - at < seen; i++)
                        {
                            var one = items[i];
                            float x = left + gap + i % columns * (wide + gap), y = top + gap + i / columns * step - at;
                            string key = $"{one.category}:{one.id}";
                            bool under = b.Near(key);
                            b.Tree(windows["dictionaryCard"], new Easel.Hooks
                            {
                                centred = true,
                                visible = (name, _) => name switch { "mouseOver" or "itemName" => under, "registedStat" => !one.here, "itemNameContainer" or "kartLevel" or "selected" or "selected2" => false, _ => null },
                                label = name => name == "itemName" ? one.name : null,
                                draw = (name, _, place) =>
                                {
                                    if (name != "shopItemContainer") return false;
                                    if (b.Thing(one.category, one.id, place.x, place.y, place.width, place.height, 1, place.width)) return true;
                                    b.Mid(one.name, place.center.x, place.center.y, 14, Muted);
                                    return true;
                                },
                            }, x, y);
                            b.Press(key, x, y, wide, high, null);
                        }
                    }, "Grid", true, left, top, 1358, seen);
                    grid.keep = 160;
                    above = Paint(window, b =>
                    {
                        if (main) return;
                        Scroller(b, "滚动道具列表", new Rect(1461, 229, 12, 520), seen, Whole(), at, By);
                        if (group != 0) return;
                        Rect box = new(575, 199, 453, 26);
                        if (b.StateOf("引擎") > 0) b.Fill(box.x, box.y, box.width, box.height, 0x0077ff, 0.08f);
                        b.Mid(MyRoomDictionary.Grade(grade), box.center.x, box.center.y, 14, 0x1698f6);
                        b.Press("引擎", box.x, box.y, box.width, box.height, () => choosing = !choosing);
                        if (!choosing) return;
                        for (int i = 0; i < MyRoomDictionary.Grades; i++)
                        {
                            int one = i;
                            float y = box.yMax + i * 26;
                            b.Fill(box.x, y, box.width, 26, b.StateOf("≡" + MyRoomDictionary.Grade(i)) > 0 ? Under : i == grade ? 0xeaf2fc : Paper);
                            b.Ring(box.x, y, box.width, 26, 1, Line);
                            b.Mid(MyRoomDictionary.Grade(i), box.center.x, y + 13, 14, 0x1698f6);
                            b.Press("≡" + MyRoomDictionary.Grade(i), box.x, y, box.width, 26, () => To(one));
                        }
                    }, "Above");
                    foreach (var one in new[] { board, grid, above }) one.rolled = (_, pixels) => { if (!main && !choosing) By(pixels); };
                    var field = WebWindows.Find(tree, "searchEdit");
                    search = Field(window, field, false, 10, "", false, 0xffffff);
                    search.gameObject.name = "搜索图鉴";
                    var hint = WebUi.Say(search.transform, windows.Word("dictionary", "giveItemName"), 6, 0, field.at[2], field.at[3], 14, 0xb7bdc8);
                    search.placeholder = hint;
                    search.onValueChanged.AddListener(_ => { at = 0; grid.Again(); above.Again(); });
                    Show();
                    foreach (var one in new[] { board, grid, above }) one.Now();
                });
            }

            /// <summary>图鉴收藏奖励: whether it is to be taken.</summary>
            async Awaitable<bool> Rewarded(int items, int count)
            {
                bool? answer = null;
                var window = of.Raise("图鉴收藏奖励", () => answer = false, () => answer = true);
                string[] lines = { $"图鉴中新添道具数量为 {items}个，", $"可领取[K币] {count}个奖励。", "确认要领取奖励吗？" };
                Paint(window, b => b.Tree(windows["reward"], new Easel.Hooks
                {
                    draw = (name, _, place) =>
                    {
                        if (name == "rewardItemPanel")
                        {
                            b.Art("koinBox", place.center.x - 60, place.center.y - 50, 120, 120);
                            b.Upto("×" + count, place.center.x + 56, place.center.y + 54, 18, Ink);
                        }
                        else if (name == "rewardInfoLbl") for (int i = 0; i < lines.Length; i++) b.Mid(lines[i], place.center.x, place.y + 12 + i * 26, 16, Ink);
                        else return false;
                        return true;
                    },
                    button = name => name switch { "okButton" => (() => answer = true, false, false, "领取奖励"), "cancelButton" => (() => answer = false, false, false, "取消"), _ => null },
                })).Now();
                while (window && answer == null) await Awaitable.NextFrameAsync();
                of.Lower(window);
                return answer == true;
            }
        }
    }
}
