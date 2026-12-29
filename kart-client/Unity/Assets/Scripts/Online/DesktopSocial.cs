using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>What the bar opens about rewards and other riders: 奖励箱 (reward-box-screen.ts), 查找车手 (ready-menus.ts) and 车手信息 (rider-card.ts).</summary>
    sealed partial class DesktopPages
    {
        const int Mist = 0xcfddf0;
        static WebWindows Social => WebWindows.Of("social");

        /// <summary>A canvas with the pictures of friends, chats and clubs.</summary>
        static Easel Board(Transform parent, string name, Action<Easel> draw, bool clipped = false, float x = 0, float y = 0, float width = 1600, float height = 900)
        {
            var board = Easel.On(parent, name, draw, clipped, x, y, width, height);
            board.from = Social;
            return board;
        }

        /// <summary>paintText of bml-kit.ts: lines that begin at the top of their place, broken where they get too long.</summary>
        static void Lined(Easel b, string text, Rect at, int px, int color, int align = -1, int gap = 4, bool middle = false, bool rimmed = false)
        {
            var lines = b.Lines(text, px, at.width);
            float y = (middle ? at.y + (at.height - lines.Count * (px + gap)) / 2 : at.y) + px * 0.425f;
            int rim = rimmed ? 0 : Sheet.NoRim;
            for (int i = 0; i < lines.Count; i++, y += px + gap)
                if (align < 0) b.From(lines[i], at.x, y, px, color, rim, 1.2f); else if (align == 0) b.Mid(lines[i], at.center.x, y, px, color, rim, 1.2f); else b.Upto(lines[i], at.xMax, y, px, color, rim, 1.2f);
        }

        // ---- 奖励箱

        RectTransform rewards;

        void OpenRewards() => Run(async () =>
        {
            if (rewards) return;
            const int page = 8, wide = 478, high = 94, step = 6, note = 216;
            const string title = "奖励箱";
            BoxEntry[] entries;
            await SocialBook.Open();
            try { entries = (await server.RewardBox()).entries; }
            catch (ServerException refused) when (!refused.EndsLogin) { Tell($"{title}：{SocialBook.Refusal(refused)}"); return; }
            var tree = Social["rewardBox"];
            WebNode card = Social["rewardCard"], told = WebWindows.Find(tree, "giftDesc");
            int sheet = 0, near = -1;
            bool busy = false;
            Easel board = null, notes = null;
            RectTransform window = null;
            int Sheets() => Math.Max(1, (entries.Length + page - 1) / page);
            BoxEntry One(int i) => entries.ElementAtOrDefault(sheet * page + i);
            Vector2 Place(int i) => new(316 + i % 2 * (wide + step), 289 + i / 2 * (high + step));
            void Close() => Lower(window);

            async void Claim(long[] ids)
            {
                if (busy || ids.Length == 0) return;
                busy = true;
                board.Again();
                string head = "成功领取道具", words;
                try
                {
                    var (got, left) = await server.ClaimRewards(ids);
                    (entries, words) = (left, SocialBook.Claimed(got));
                }
                catch (ServerException refused)
                {
                    (head, words) = ("领取道具失败", SocialBook.Refusal(refused));
                    // Taken elsewhere or expired: show what is left.
                    try { entries = (await server.RewardBox()).entries; } catch (ServerException) { }
                }
                busy = false;
                if (!window) return;
                sheet = Mathf.Min(sheet, Sheets() - 1);
                board.Again();
                Quietly(ReadNotices);
                await Message(head, words);
            }

            window = rewards = Raise(title, Close);
            Heard.Of(window, false, false);
            BesideFocus(window, Close, () => Places(window, null).Where(one => !one.name.StartsWith("≡")).OrderBy(one => one.name switch { "领取本页道具" => 0, "上一页" or "下一页" => 2, "关闭" => 3, _ => 1 }));
            board = Board(window, "Window", b =>
            {
                near = -1;
                b.Tree(tree, new Easel.Hooks
                {
                    common = true,
                    visible = (name, _) => name == "giftDesc" || name.StartsWith("reward") ? false : null,
                    draw = (name, node, at) => { if (node.kind != "Label" || name != "Label") return false; Lined(b, node.text.Trim(), at, 14, Mist, 0, 6, true, true); return true; },
                    label = name => name == "page" ? $"{sheet + 1} / {Sheets()}" : null,
                    button = name => name switch
                    {
                        "cancelButton" => (Close, false, false, "关闭"), "btnPageReceive" => (() => Claim(entries.Skip(sheet * page).Take(page).Select(one => one.id).ToArray()), busy || One(0) == null, false, "领取本页道具"),
                        "prevPage" => (() => sheet--, sheet == 0, false, "上一页"), "nextPage" => (() => sheet++, sheet == Sheets() - 1, false, "下一页"), _ => null,
                    },
                    zone = (name, place) => Heard.Of(place, false, name is "prevPage" or "nextPage"),
                });
                long now = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
                for (int i = 0; i < page && One(i) is { } one; i++)
                {
                    var at = Place(i);
                    string name = SocialBook.Title(one, display: false);
                    if (b.Near("≡" + name) || b.Near("领取 " + name)) near = i;
                    b.Press("≡" + name, at.x, at.y, wide, high, null);
                    b.Tree(card, new Easel.Hooks
                    {
                        common = true, visible = (part, _) => part == "wndGiftBox" ? true : null,
                        label = part => part switch { "lblGiftTitleBody" => SocialBook.Title(one), "lblRiderBody" => SocialBook.Left(one, now), "storageType" => SocialBook.Kept(one), _ => null },
                        after = (part, place) => { if (part == "pnlGiftBoxIcon") Icon(b, one, place); },
                        button = part => part == "btnReceive" ? (() => Claim(new[] { one.id }), busy, false, "领取 " + name) : null,
                    }, at.x, at.y);
                }
                notes.Again();
            });
            // What a card tells while the mouse is on it: under the upper rows, over the lower ones.
            notes = Board(window, "Note", b =>
            {
                if (near < 0 || One(near) is not { } one) return;
                var at = Place(near);
                float top = near < 4 ? at.y + high + 4 : at.y - note - 4;
                b.Put(at.x, top);
                b.Tree(told, new Easel.Hooks
                {
                    common = true, visible = (name, _) => name == "giftDesc" ? true : null,
                    draw = (name, _, place) => { if (name != "lblGiftDesc") return false; Lined(b, SocialBook.About(one), place, 14, 0xffffff); return true; },
                    label = name => name switch { "giftItemNameI" => SocialBook.Title(one), "lblReceivedTime" => SocialBook.Came(one), "lblMessage" => one.message, _ => null },
                }, at.x - told.at[0], top - told.at[1]);
            }, true, 0, 0, wide, note);
            notes.gameObject.AddComponent<CanvasGroup>().blocksRaycasts = false;
            board.Now();
        });

        static void Icon(Easel b, BoxEntry one, Rect at)
        {
            string own = one.currency switch
            {
                "rp" => "RP", "coupon" => "common_icon_cash", not (null or "") => "common_icon_" + one.currency,
                _ => (one.category, one.itemId) switch { (34, 883 or 884) => "newgacha_goodsicon_1", (34, 834) => "newgacha_goodsicon_2", _ => null },
            };
            if (own != null) b.Fit(Social.Art(own), at.x, at.y, at.width, at.height, one.currency is null or "" ? 1 : 2);
            else if (one.category == 77) b.Fit(Garage.Art(Garage.Spelled("parts:partsTailLamp12_" + one.itemId)), at.x, at.y, at.width, at.height, 1);
            else b.Thing(one.category, one.itemId, at.x, at.y, at.width, at.height, 1, at.width);
        }

        // ---- 查找车手

        void FindRider()
        {
            AskRider(async name =>
            {
                RiderCard card;
                try { card = await server.Rider(name); }
                catch (ServerException refused) { if (refused.EndsLogin) { home(); return true; } await Message("查找车手", SocialBook.Refusal(refused)); return false; }
                Quietly(async () => { await Awaitable.NextFrameAsync(); ShowRider(card); });
                return true;
            });
        }

        /// <summary>The window that asks for a rider's name, or one of the friends; it stays while the name is not taken.</summary>
        void AskRider(Func<string, Awaitable<bool>> take, Action done = null)
        {
            var windows = WebWindows.Of("myroom");
            var tree = windows["find"];
            const string none = "—";
            string[] friends = { none };
            int friend = 0;
            bool busy = false;
            RectTransform window = null;
            InputField who = null;
            Easel board = null;
            var drops = new Drops();
            void Shut() { if (busy) return; Lower(window); done?.Invoke(); }
            async void Go()
            {
                string name = who.text.Trim();
                if (busy || name == "") return;
                (busy, who.interactable) = (true, false);
                board.Again();
                bool there = await take(name);
                busy = false;
                if (!window) { done?.Invoke(); return; }
                if (there) { Shut(); return; }
                who.interactable = true;
                board.Again();
            }
            void Leave() { if (drops.Open) drops.Close(board); else Shut(); }
            window = Raise("查找车手", Leave);
            Heard.Of(window, false, false);
            board = Easel.On(window, "Window", b =>
            {
                b.Tree(tree, new Easel.Hooks
                {
                    draw = (name, node, at) =>
                    {
                        if (name == "confirm_text") b.From("请输入车手名称", at.x, at.y + 11.5f, 16, Ink);
                        else if (name == "RiderEdit") b.Frame("DefaultEdit", 0, at.x, at.y, at.width, at.height);
                        else if (name == "cmbFriendList") drops.Draw(b, "选择好友", at, friends, friend, to => { friend = to; if (to > 0) who.text = friends[to]; }, busy || friends.Length < 2);
                        else return false;
                        return true;
                    },
                    button = name => name switch { "okButton" => (Go, busy || !who || who.text.Trim() == "", false, "确定"), "cancelButton" => (Shut, busy, false, "取消"), _ => null },
                });
                drops.Over(b);
            });
            board.from = windows;
            board.wheel = (_, by) => drops.Turn(board, by);
            who = Field(window, WebWindows.Find(tree, "RiderEdit"), false, 16);
            BesideFocus(window, Leave, () => Places(window, null).Prepend(Typed(who)), who.name, Go);
            who.onValueChanged.AddListener(_ => board.Again());
            who.ActivateInputField();
            board.Now();
            Quietly(async () => { var known = await server.FriendNames(); if (board) { friends = (done == null ? known.OrderBy(one => one, SocialBook.Names).ToArray() : known).Prepend(none).ToArray(); board.Again(); } });
        }

        // ---- 车手信息

        private protected override void DropRider() => Lower(dialog);

        /// <summary>With `seat` it is somebody's in the room: one can only ask to be friends there.</summary>
        private protected override void ShowRider(RiderCard card, RoomMember seat = null)
        {
            const string title = "车手信息", cross = "关闭";
            var tree = Social["rider"];
            var alone = WebWindows.Find(tree, "addFriend").Moved("addAlone", 728, 707, 144, 40);  // in the middle, as there is no button beside it
            var rows = SocialBook.Record(card);
            bool busy = false;
            RectTransform window = null;
            Easel board = null;
            WebFocus focus = null;
            void Close()
            {
                Lower(window);
                if (seat != null && looked == seat) { looked = null; Fresh(); }
            }

            // The cross has the focus at first and after each message.
            async void Say(string words)
            {
                var told = Message(title, words);
                Heard.Of(stack[^1], false, false);
                await told;
                if (!window) return;
                window.GetComponent<Beside>().below = false;
                focus.Give(cross);
            }

            async void Ask()
            {
                busy = true;
                board.Again();
                string words;
                try { words = await Befriend(card.nickname); }
                catch (ServerException refused) { words = Messenger.Text(refused); }
                busy = false;
                if (!window) return;
                board.Again();
                Say(words);
            }

            void Badge(Easel b, string name, Rect at, float less) => b.Fit(SocialBook.Sign(name), at.x + less, at.y + less, at.width - 2 * less, at.height - 2 * less);

            void Club(Easel b, Rect at)
            {
                float middle = at.center.x;
                // The web client's rim lets some of the ground through: brighter on the bright one.
                void Line(string text, float y, int px, int color, bool literal = false) => b.Mid(text, middle, at.y + y + px * 0.425f, px, color, y > 210 ? 0x0e1a34 : 0x22304a, 1.7f, literal: literal);
                Line("俱乐部", 6, 18, 0xffffff);
                if (card.club is not { } club) { Line("该车手尚未加入俱乐部。", 200, 16, Mist); return; }
                b.Fit(SocialBook.Sign("mark-" + club.mark), middle - 50, at.y + 75, 100, 100);
                b.Fit(SocialBook.Sign("frame-" + club.frame), middle - 75, at.y + 50, 150, 150);
                Line(club.name, 222, 22, 0xffffff, literal: true);
                Line($"俱乐部等级 Lv.{club.level}", 262, 16, 0xaad2ff);
                Line("会员等级：" + GameLanguage.Translate(Clubs.GradeName(club.grade)), 290, 16, 0xaad2ff);
            }

            void Record(Easel b, Rect at)
            {
                b.Fill(at.x + 18, at.y + 56, at.width - 36, rows.Length * 34 + 20, 0x0a1830, 0.55f);
                for (int i = 0; i < rows.Length; i++)
                {
                    float y = at.y + 77 + i * 34;
                    b.From(rows[i].label, at.x + 40, y, 16, Mist);
                    b.From(rows[i].value, at.x + 160, y, 16, i == 0 && card.presence != "offline" ? 0xaef42e : 0xffffff, literal: card.club != null && rows[i].label == "俱乐部");
                }
            }

            window = Raise(title, Close);
            Heard.Of(window, false, true);
            Easel.Hooks hooks = null;
            board = Board(window, "Window", b => b.Tree(tree, hooks = new Easel.Hooks
            {
                common = true,
                visible = (name, node) => name switch
                {
                    "clubMark" => card.club != null, "clubFrame" => false, "mainEmblem1" => card.mainEmblems.ElementAtOrDefault(0) > 0, "mainEmblem2" => card.mainEmblems.ElementAtOrDefault(1) > 0, "addFriend" => seat == null && !card.self && talks != null, "joinGarage" => seat == null, _ => null,
                },
                label = name => name switch { "level" => $"Lv.{card.progress.level}", "rid" => card.nickname, "intro" => card.self ? SocialBook.Word("defaultIntro") : "这名车手还没有填写自我介绍。", _ => null },
                after = (name, at) =>
                {
                    switch (name)
                    {
                        case "glove": b.Fit(MyRoomBook.Sign("g-" + card.progress.glove), at.x, at.y, at.width, at.height); break;
                        case "clubMark": Badge(b, $"mark-{card.club.mark}_s", at, 6); Badge(b, $"frame-{card.club.frame}_s", at, 3); break;
                        case "mainEmblem1" or "mainEmblem2": b.Fit(MyRoomBook.Sign("e-" + card.mainEmblems[name[^1] - '1']), at.x, at.y, at.width, at.height); break;
                        case "tempShopPreview": Record(b, at); break;
                        case "userInfo1Right": Club(b, at); break;
                        case "userInfoButtons" when seat != null && !card.self && talks != null: b.Tree(alone, hooks); break;
                    }
                },
                button = name => name switch
                {
                    "exit" => (Close, false, false, cross), "licenseInfo" => (() => Say(SocialBook.LicenceNotice(card)), false, false, "驾照"),
                    "addFriend" or "addAlone" => (Ask, busy, false, "申请好友"), "joinGarage" => (() => { Close(); Visit(card.self ? null : card.nickname); }, false, false, "访问小屋"), _ => null,
                },
            }));
            focus = BesideFocus(window, Close, first: cross);
            board.Now();
            focus.Give(cross);
        }

        /// <summary>The room of a rider, or one's own.</summary>
        void Visit(string who)
        {
            if (house == null) OpenHouse(who); else if (who == null) house.GoHome(); else house.Visit(who);
        }
    }
}
