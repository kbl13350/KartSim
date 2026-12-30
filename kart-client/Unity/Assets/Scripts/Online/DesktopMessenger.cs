using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>好友聊天系统 beside the pages (client/src/ui/messenger-window.ts, messenger-styles.ts), and what it has in common with 聊天.</summary>
    sealed partial class DesktopPages
    {
        /// <summary>Holds 好友聊天系统 and 聊天 over the page and below its windows; both stay open from page to page.</summary>
        RectTransform asides;
        FriendsWindow friendsWindow;
        ChatWindow chatWindow;

        static int typedAt = -9;
        /// <summary>Somebody writes in one of them: the keys are not for the page.</summary>
        internal static bool Writing => Time.frameCount - typedAt <= 1;

        /// <summary>For every page with the bar.</summary>
        void ShowAsides()
        {
            if (asides) UnityEngine.Object.Destroy(asides.gameObject);
            asides = WebUi.Box("Asides", page, 0, 0, 1600, 900);
            asides.gameObject.AddComponent<Front>().Set(() => dialog ? dialog : menu ? menu : behind ? page : null);
            friendsWindow?.Place(asides);
            chatWindow?.Place(asides);
        }

        private protected override void Talked()
        {
            if (alert) alert.enabled = talks?.Alert == true;
            if (talks == null) (friendsWindow, chatWindow) = (friendsWindow?.Gone(), chatWindow?.Gone());
            if (!asides || !asides.gameObject.activeInHierarchy) return;
            friendsWindow?.Tick();
            chatWindow?.Tick();
        }

        private protected override bool CanInterrupt => !Writing && !desk.ToRace && !menu && !giftBox;

        private protected override Awaitable<bool> AcceptInvite(string words, Func<bool> current) =>
            Message("游戏邀请", words, "加入游戏", "拒绝", current);

        void ToggleFriends()
        {
            if (talks == null) { Tell("好友聊天系统：正在连接，请稍后再试。"); return; }
            (friendsWindow ??= new FriendsWindow(this, talks)).Toggle(asides);
        }

        void ToggleChat()
        {
            if (talks == null) { Tell("聊天：正在连接，请稍后再试。"); return; }
            (chatWindow ??= new ChatWindow(this, talks)).Toggle(asides);
        }

        /// <summary>A field of one of these windows: letters two pixels from its edge.</summary>
        InputField Written(RectTransform on, string name, float[] at, int limit, int color, float inset, Action<string> changed)
        {
            var field = WebUi.Type(on, name, at[0] + inset - 6, at[1], at[2] - 2 * inset + 12, at[3], 14, color, limit: limit);
            field.onValueChanged.AddListener(text => changed(text));
            return field;
        }

        /// <summary>Rows that roll under the wheel, with the original's bar beside them; `at` and `bar` are the page's places.</summary>
        sealed class Rolling
        {
            const float LeastThumb = 50;
            public readonly Easel board;
            readonly Easel side;
            readonly Rect at;
            readonly List<(float high, Action<float> draw)> rows = new();
            float whole;
            public float Top { get; private set; }
            float End => Mathf.Max(0, whole - at.height);
            public bool Low => Top > End - 8;

            public Rolling(Transform on, string name, Rect at, Rect? bar, Action<Easel, List<(float high, Action<float> draw)>> fill)
            {
                this.at = at;
                board = Board(on, name, b =>
                {
                    rows.Clear();
                    fill(b, rows);
                    float was = whole;
                    whole = rows.Sum(one => one.high);
                    Top = Mathf.Min(Top, End);
                    if (was != whole && side) side.Again();
                    b.Press("≡" + name, at.x, at.y, at.width, at.height, null);
                    float y = at.y - Top;
                    foreach (var (high, draw) in rows)
                    {
                        if (y + high > at.y && y < at.yMax) draw(y);
                        y += high;
                    }
                }, true, at.x, at.y, at.width, at.height);
                board.rolled = (_, pixels) => To(Top + pixels);
                if (bar is not { } place) return;
                float grip = float.NaN;
                side = Board(on, name + "Bar", b =>
                {
                    b.Frame("MixVerticalScrollArea", 0, place.x, place.y, place.width, place.height);
                    if (whole <= at.height + 1) return;
                    float thumb = Mathf.Round(Mathf.Min(place.height, Mathf.Max(LeastThumb, place.height * at.height / whole))), way = place.height - thumb, y = place.y + Mathf.Round(way * Top / End);
                    var zone = b.Press("Bar", place.x, place.y, place.width, place.height, null);
                    zone.drag = mouse =>
                    {
                        if (!zone.gripped)
                        {
                            zone.gripped = true;
                            grip = mouse.y < y || mouse.y > y + thumb ? float.NaN : mouse.y - y;
                            if (float.IsNaN(grip)) To(Top + (mouse.y < y ? -1 : 1) * at.height);
                        }
                        else if (!float.IsNaN(grip)) To((mouse.y - place.y - grip) * End / Mathf.Max(1, way));
                    };
                    b.Frame("MixVerticalScrollButton", zone.over || zone.held ? 1 : 0, place.x, y, place.width, thumb);
                }, false, place.x, place.y, place.width, place.height);
            }

            public void To(float top)
            {
                top = Mathf.Clamp(top, 0, End);
                if (top == Top) return;
                Top = top;
                board.Again();
                if (side) side.Again();
            }
            /// <summary>To the end of what is written now.</summary>
            public void Down() { board.Now(); To(End); board.Now(); }
            public float Whole => whole;
        }

        sealed class FriendsWindow
        {
            const string Title = "好友聊天系统";
            const float X = 1174, Y = 155, Wide = 406, High = 670, AtLeft = 20 - X, Slot = 40, LogWide = 297;
            const int Paper = 0x2a3750, NameInk = 0x0d99e1, OwnInk = 0x5fa000, SaidInk = 0x8792a7, WarnInk = 0xe52925;
            static readonly Rect LogAt = new(1270, 318, 307, 468), FacesAt = new(1394, 650, 218, 122);
            static readonly HashSet<string> tabs = new() { "friendPage", "chatPage", "friendListPage", "mailBoxPage", "settingPage", "receivePage", "sendPage", "normalSettingPage", "blockSettingPage" };

            readonly DesktopPages of;
            readonly Messenger talks;
            readonly WebNode tree = Social["messenger"], friendRow = Social["friend"], mailRow = Social["mail"], optionRow = Social["setting"], slot = Social["chatRoom"], inviteRow = Social["invite"];
            readonly HashSet<string> closed = new();
            /// <summary>Which of its pages are shown: 好友 or 对话, below that the list, the mails or the settings, and of these the first or the second.</summary>
            string main = "friendPage", friends = "friendListPage", mails = "receivePage", settings = "normalSettingPage";
            string search = "", invited, logged;
            bool open, left, status, faces, inviting, asking, stick = true;
            Contact menuOf;
            Vector2 menuAt;
            int seen = -1;
            bool wrote, sought;
            RectTransform window;
            Easel board, over;
            InputField find, say;
            Rolling list, log;
            string listed;

            public FriendsWindow(DesktopPages of, Messenger talks)
            {
                (this.of, this.talks) = (of, talks);
                talks.watching = Watched;
            }

            bool Watched(TalkRoom room) => open && window && window.gameObject.activeInHierarchy && main == "chatPage" && talks.active == room.peer && Application.isFocused;
            public FriendsWindow Gone() { if (window) UnityEngine.Object.Destroy(window.gameObject); return null; }

            public void Toggle(RectTransform on)
            {
                open = !open;
                Popups();
                if (open) { Place(on); window.SetAsLastSibling(); } else Gone();
            }

            void Popups() { (menuOf, status, faces) = (null, false, false); if (over) over.Again(); }
            void Blur() { if (find) find.DeactivateInputField(); if (say) say.DeactivateInputField(); }

            // ---- what it does

            /// <summary>Asks the server for something; a refusal is told.</summary>
            async Awaitable<bool> Do(Func<Awaitable> work)
            {
                try { await work(); return true; }
                catch (ServerException refused) { await Tell(Messenger.Text(refused)); return false; }
            }

            async Awaitable<bool> Tell(string text) => window && window.gameObject.activeInHierarchy && await of.Message(Title, text);
            async Awaitable<bool> Sure(string title, string text) { Blur(); return window && await of.Message(title, text, "确定", "取消"); }

            async void Answer(Contact one, bool yes) { if (yes || await Sure("拒绝", SocialBook.Word("refuseConfirm"))) await Do(async () => await talks.Do("friends/respond", ("accountId", one.accountId), ("accept", yes))); }
            async void Withdraw(Contact one) => await Do(async () => await talks.Do("friends/cancel", ("accountId", one.accountId)));
            async void Star(Contact one, bool on) => await Do(async () => await talks.Do("friends/favorite", ("accountId", one.accountId), ("favorite", on)));
            async void Block(Contact one) { if (await Sure("屏蔽好友", "要屏蔽好友吗？")) await Do(async () => await talks.Block(one.accountId)); }
            async void Unblock(Contact one) { if (await Sure("解除屏蔽", "要解除屏蔽吗？")) await Do(async () => await talks.Do("blocks/remove", ("accountId", one.accountId))); }
            async void Remove(Contact one) { if (await Sure("删除好友", "要删除好友吗？")) await Do(async () => await talks.Do("friends/remove", ("accountId", one.accountId))); }
            async void Keep(Action<TalkSettings> change) => await Do(async () => await talks.Keep(change));

            async void Clear()
            {
                if (!await Sure("整理发件箱", SocialBook.Word("bulkDeleteConfirm"))) return;
                int gone = 0;
                if (await Do(async () => gone = (int?)(await talks.Do("outbox/clear"))["deleted"] ?? 0)) await Tell($"已删除{gone}条信息。");
            }

            void Show(bool hidden)
            {
                status = false;
                over.Again();
                if (talks.State is { } state && state.settings.invisible != hidden) Keep(one => one.invisible = hidden);
            }

            async void Talk(Contact friend)
            {
                if (talks.Enter(friend) == null) { await Tell("聊天对象或我的聊天房间已达最大数量，|无法再创建房间。"); return; }
                (main, stick) = ("chatPage", true);
                Popups();
                Page();
                say.ActivateInputField();
            }

            void Select(TalkRoom room) { talks.Select(room); say.text = room?.draft ?? ""; stick = true; }

            async void Exit()
            {
                if (talks.Active is not { } room) return;
                await Do(async () => { var work = talks.Leave(room); say.text = talks.Active?.draft ?? ""; stick = true; await work; });
            }

            void Send(string text)
            {
                if (text.Trim() == "") { Blur(); return; }
                if (talks.Active is not { } room) return;
                talks.Write(room, text);
                say.text = room.draft;
                stick = true;
                say.ActivateInputField();
            }

            void Add(SocialBook.Face face)
            {
                int at = Mathf.Min(say.caretPosition, say.text.Length);
                string text = say.text.Insert(at, face.text);
                if (text.Length > Messenger.MostLetters) return;
                (say.text, faces) = (text, false);
                over.Again();
                say.ActivateInputField();
            }

            void Invite()
            {
                var friend = invited == null ? null : talks.Friend(invited);
                (inviting, invited) = (false, null);
                Page();
                if (friend != null) Talk(friend);
            }

            // ---- its parts

            public void Place(RectTransform on)
            {
                if (window) Gone();
                if (!open) return;
                window = WebUi.Box(Title, on, left ? AtLeft : 0, 0, 1600, 900);
                board = Board(window, "Window", Draw);
                (list, log, listed, logged, seen) = (null, null, null, null, -1);
                find = of.Written(window, "搜索我的好友", WebWindows.Find(tree, "friendSearchEdit").at, 0, 0x546481, 2, text => { search = text; board.Again(); list?.board.Again(); });
                find.text = search;
                find.onSubmit.AddListener(_ => Blur());
                say = of.Written(window, "聊天内容", WebWindows.Find(tree, "chatInput").at, Messenger.MostLetters, Paper, 2, text => { if (talks.Active is { } room) room.draft = text; board.Again(); });
                say.text = talks.Active?.draft ?? "";
                say.onSubmit.AddListener(Send);
                over = Board(window, "Over", DrawOver);
                Page();
            }

            public void Tick()
            {
                if (!window) return;
                if (find.isFocused || say.isFocused) typedAt = Time.frameCount;
                if (find.isFocused != sought || say.isFocused != wrote) { (sought, wrote) = (find.isFocused, say.isFocused); board.Again(); }
                if ((Mouse.current?.leftButton.wasPressedThisFrame == true || Mouse.current?.rightButton.wasPressedThisFrame == true) && (menuOf != null || status || faces))
                {
                    var under = Easel.Zone.Under;
                    if (!under || under.board != over && !(status && under.name == "myInfo") && !(faces && under.name == "emoticon")) Popups();
                }
                if (Keyboard.current?.escapeKey.wasPressedThisFrame == true && (menuOf != null || status || faces)) { Popups(); HomeKeys.Take(); }
                if (talks.Turn != seen) { seen = talks.Turn; Page(); }
                if (talks.Active is { } room && Watched(room)) talks.Read(room);
                if (log != null && log.Top < 24 && talks.Active is { loaded: true, more: true, loading: false } early) { float under = log.Whole - log.Top; talks.Older(early); keep = under; }
                else if (keep is { } from && talks.Active is { loading: false }) { log.Down(); log.To(log.Whole - from); keep = null; }
            }
            /// <summary>How far the first line in sight was from the end when older ones were asked for.</summary>
            float? keep;

            /// <summary>After another page of it was chosen, or some news.</summary>
            void Page()
            {
                if (!window) return;
                bool chat = main == "chatPage";
                if (talks.rooms.Count > 0) (inviting, invited) = (false, null);
                if (chat && talks.rooms.Count > 0 && talks.Active == null) Select(talks.rooms[0]);
                find.gameObject.SetActive(!chat && friends == "friendListPage");
                say.gameObject.SetActive(chat && talks.rooms.Count > 0);
                board.Again();
                over.Again();
                string wanted = chat ? inviting ? "addInviteList" : null : friends switch
                {
                    "friendListPage" => "friendList", "mailBoxPage" => mails == "receivePage" ? "receiveList" : "sendList", _ => settings == "normalSettingPage" ? "normalOptList" : "blockOptList",
                };
                if (wanted != listed)
                {
                    if (list != null) UnityEngine.Object.Destroy(list.board.transform.parent.gameObject);
                    (list, listed) = (null, wanted);
                    if (wanted != null) list = Made(wanted, Rows(wanted), WebWindows.Find(tree, wanted.Replace("List", "") + (wanted == "addInviteList" ? "ListScrollBar" : "ScrollBar")));
                }
                else list?.board.Again();
                string room = chat ? talks.Active?.peer : null;
                if (room != logged)
                {
                    if (log != null) UnityEngine.Object.Destroy(log.board.transform.parent.gameObject);
                    (log, logged, stick, keep) = (null, room, true, null);
                    laid.Clear();
                    if (room != null) log = new Rolling(Under("Log"), "Log", LogAt, null, DrawLog);
                }
                if (log == null) return;
                bool low = stick || log.Low;
                log.board.Again();
                if (low) log.Down();
                stick = false;
            }

            RectTransform Under(string name)
            {
                var box = WebUi.Box(name, window, 0, 0, 1600, 900);
                box.SetSiblingIndex(over.transform.GetSiblingIndex());
                return box;
            }

            Rolling Made(string name, Action<Easel, List<(float, Action<float>)>> rows, WebNode bar)
            {
                float[] at = WebWindows.Find(tree, name).at, side = bar.at;
                return new Rolling(Under(name), name, new Rect(at[0], at[1], at[2], at[3]), new Rect(side[0], side[1], side[2], side[3]), rows);
            }

            void Draw(Easel b)
            {
                b.Press("≡Window", X, Y, Wide, High, null);
                var state = talks.State;
                bool here = talks.Online && state?.settings.invisible != true, some = talks.rooms.Count > 0;
                (Action, bool, bool, string)? Tab(string name) => name switch
                {
                    "friendPage" or "chatPage" => (() => { (main, inviting) = (name, false); Popups(); Page(); }, false, main == name, null),
                    "friendListPage" or "mailBoxPage" or "settingPage" => (() => { friends = name; Page(); }, false, friends == name, null),
                    "receivePage" or "sendPage" => (() => { mails = name; Page(); }, false, mails == name, null),
                    _ => (() => { settings = name; Page(); }, false, settings == name, null),
                };
                b.Tree(tree, new Easel.Hooks
                {
                    boxes = true,
                    visible = (name, node) => node.kind == "TabPage" ? name == main || main == "friendPage" && (name == friends || friends == "mailBoxPage" && name == mails || friends == "settingPage" && name == settings) : name switch
                    {
                        "leftMoveBtn" => !left, "rightMoveBtn" => left, "friend_alert" or "mail_alert" or "receive_alert" => talks.Waiting > 0, "chat_alert" => talks.Unread > 0, "existChat" => some, "notExistChat" => !some,
                        "AddInviteChat" => inviting, "searchGuideStr" => search == "" && !find.isFocused, "guideStr" => say.text == "" && !say.isFocused, "mainBlock" => false,
                        _ => name.StartsWith("quickMenu") || name == "statusDropBox" ? false : null,
                    },
                    label = name => name switch
                    {
                        "myLevelStr" => state == null ? "" : $"Lv.{state.me.level}", "myRid" => state?.me.nickname ?? (talks.replaced ? "已在其他窗口登录" : "连接中…"), "myStatusStr" => here ? "在线" : "离线", "chatPage" => $"对话({talks.rooms.Count})",
                        "fullRoomName" => talks.Active is { } room ? $"好友[color:255 0 221 254]{room.nickname}[/color]的对话" : "", "enableInviteNum" => "1人", _ => null,
                    },
                    picture = name => name switch { "messenger_bg" => main == "chatPage" ? "msg_tab_message_bg" : "msg_tab_friends_bg", "myStatusMark" => here ? "msg_condition_online" : "msg_condition_offline", _ => null },
                    after = (name, at) => { if (name == "myLevelMark" && state != null) b.Fit(MyRoomBook.Sign("g-" + state.me.glove), at.x, at.y, at.width, at.height, 9); },
                    button = name => tabs.Contains(name) ? Tab(name) : name switch
                    {
                        "hideBtn" => (() => Toggle(null), false, false, null), "leftMoveBtn" => (() => Dock(true), false, false, null), "rightMoveBtn" => (() => Dock(false), false, false, null),
                        "myInfo" => (() => { bool now = !status; Popups(); status = now; }, false, false, null), "addFriendBtn" => (Ask, false, false, null), "bulkDeleteBtn" => (Clear, state?.outgoing.Any(one => one.state != "pending") != true, false, null),
                        "exitChat" => (Exit, false, false, null), "eraseChat" => (() => { if (talks.Active is { } room) talks.Erase(room); }, false, false, null), "emoticon" => (() => { bool now = !faces; Popups(); faces = now; }, false, false, null),
                        "initCreateChat" => (() => { (inviting, invited) = (true, null); Page(); }, false, false, null), "AddInviteChat" => (null, false, false, null),
                        "addInviteOk" => (Invite, invited == null, false, null), "addInviteCancel" => (() => { (inviting, invited) = (false, null); Page(); }, false, false, null), _ => null,
                    },
                    draw = (name, _, at) =>
                    {
                        if (name != "chatList") return false;
                        for (int i = 0; i < talks.rooms.Count; i++) Room(b, talks.rooms[i], at.x, at.y + i * Slot);
                        return true;
                    },
                });
                over.Again();
            }

            void Room(Easel b, TalkRoom room, float x, float y)
            {
                string key = "≡" + room.peer;
                bool now = room.peer == talks.active, near = b.Near(key);
                b.Tree(slot, new Easel.Hooks
                {
                    boxes = true,
                    visible = (name, _) => name switch { "selected" => now, "new" => !now && room.unread > 0, "notice_alert" => room.unread > 0, "mouseOn" => near, "chatHistory" => false, _ => null },
                    label = name => name == "shortRoomName" ? room.nickname + "的对话" : null,
                }, x, y);
                b.Press(key, x, y, 93, 39, () => { Select(room); Page(); });
            }

            void Dock(bool to) { left = to; window.anchoredPosition = new Vector2(left ? AtLeft : 0, 0); }

            // ---- the lists

            Action<Easel, List<(float, Action<float>)>> Rows(string name) => name switch
            {
                "friendList" => (b, rows) =>
                {
                    foreach (var (key, title, all) in talks.Groups(search))
                        if (Head(b, rows, friendRow, "friendSubtitle", 388, "friends:" + key, title)) foreach (var one in all) rows.Add((34, y => Friend(b, one, y)));
                },
                "receiveList" => (b, rows) =>
                {
                    foreach (var one in talks.State?.incoming ?? Array.Empty<Contact>()) rows.Add((60, y => Mail(b, "friendReceiveComponent", one, "receiveFriendRequestStr", "autoRefuseStr", 0, 1179, y)));
                },
                "sendList" => (b, rows) =>
                {
                    foreach (var one in talks.Sent())
                        rows.Add((60, y => Mail(b, "friendSendComponent", one, one.state switch { "accepted" => "acceptFriendStr", "refused" => "refuseFriendStr", _ => "sendFriendRequestStr" }, one.state == "pending" ? "autoRefuseStr" : "autoDeleteStr", one.state switch { "accepted" => 1, "refused" => 2, _ => 0 }, 1179, y)));
                },
                "normalOptList" => (b, rows) =>
                {
                    rows.Add((34, y => Option(b, "optTitle0", y, false, null)));
                    rows.Add((34, y => Option(b, "optTitle1", y, talks.State?.settings.blockFriendRequests == true, one => one.blockFriendRequests = !one.blockFriendRequests)));
                    rows.Add((34, y => Option(b, "optTitle2", y, talks.State?.settings.blockGameInvites == true, one => one.blockGameInvites = !one.blockGameInvites)));
                    foreach (var (key, title, all) in talks.Groups())
                        if (Head(b, rows, optionRow, "optSubtitle", 388, "settings:" + key, title, 1183)) foreach (var one in all) rows.Add((34, y => Kept(b, "normalOptCompoenet", one, y)));
                },
                "blockOptList" => (b, rows) =>
                {
                    var all = (talks.State?.blocks ?? Array.Empty<Contact>()).OrderBy(one => one.nickname, SocialBook.Names).ToArray();
                    if (Head(b, rows, optionRow, "optSubtitle", 388, "blocks:all", $"屏蔽管理 ({all.Length})", 1183)) foreach (var one in all) rows.Add((34, y => Kept(b, "blockOptComponent", one, y)));
                },
                _ => (b, rows) =>
                {
                    var all = (talks.State?.friends ?? Array.Empty<Contact>()).OrderBy(one => one.nickname, SocialBook.Names).ToArray();
                    foreach (var (title, some) in new[] { ("在线好友", all.Where(one => one.Here).ToArray()), ("离线好友", all.Where(one => !one.Here).ToArray()) })
                    {
                        rows.Add((34, y => Row(b, inviteRow, "chatInviteSubtitleOpen", 1198, y, _ => $"{title} ({some.Length})", _ => (null, false, false, title))));
                        foreach (var one in some)
                            rows.Add((34, y => Row(b, inviteRow, "chatInviteComponent", 1198, y, name => Person(one, name), name => name == "chatInviteComponent" ? (() => invited = one.accountId, false, false, "≡" + one.accountId) : null, one,
                                picture: name => name == "chatInviteComponent" && invited == one.accountId ? "msg_tab_message_popup_selected1" : null, zone: (name, zone) => { if (name == "chatInviteComponent") zone.twice = () => { invited = one.accountId; Invite(); }; })));
                    }
                    board.Again();
                },
            };

            /// <summary>One row by the original's description of it.</summary>
            static void Row(Easel b, WebNode of, string part, float x, float y, Func<string, string> label, Func<string, (Action, bool, bool, string)?> button, Contact one = null, Func<string, bool?> visible = null, Func<string, string> picture = null, Action<string, Easel.Zone> zone = null) =>
                b.Tree(WebWindows.Find(of, part), new Easel.Hooks
                {
                    boxes = true, visible = (name, _) => name == part ? true : visible?.Invoke(name), label = label, button = button, picture = picture, zone = zone,
                    after = (name, at) => { if (name == "friendLevelMark" && one != null) b.Fit(MyRoomBook.Sign("g-" + one.glove), at.x, at.y, at.width, at.height, 9); },
                }, x, y);

            /// <summary>The line above a group, which folds it; true while it is open.</summary>
            bool Head(Easel b, List<(float, Action<float>)> rows, WebNode of, string part, float wide, string key, string title, float x = 1180)
            {
                bool shown = !closed.Contains(key);
                string name = shown ? part + "Open" : part;
                rows.Add((34, y => Row(b, of, name, x, y, _ => title, _ => (() => { if (!closed.Remove(key)) closed.Add(key); }, false, false, "≡" + key))));
                return shown;
            }

            static string Person(Contact one, string name) => name switch { "friendLevelStr" => $"Lv.{one.level}", "friendRid" => one.nickname, _ => null };

            void Friend(Easel b, Contact one, float y) => Row(b, friendRow, "friendComponent", 1180, y,
                name => name == "friendStatusStr" ? one.presence switch { "online" => "在线", "offline" => "离线", "away" => "离开", _ => "在线" } : Person(one, name),
                name => name == "friendComponent" ? (null, false, false, "≡" + one.accountId) : null, one,
                picture: name => name == "friendStatusMark" ? "msg_condition_" + one.presence.ToLowerInvariant() : null,
                zone: (name, zone) =>
                {
                    zone.twice = () => Talk(one);
                    zone.other = at => { Popups(); (menuOf, menuAt) = (one, at); };
                });

            void Mail(Easel b, string part, Contact one, string words, string until, int icon, float x, float y) => Row(b, mailRow, part, x, y,
                name => name switch { "infoStr" => SocialBook.Word(words).Replace("%s", one.nickname), "expireTime" => SocialBook.Word(until).Replace("%d", talks.DaysLeft(one.expiresAt).ToString()), _ => null },
                name => name switch
                {
                    "acceptBtn" => (() => Answer(one, true), false, false, "同意"), "refuseBtn" => (() => Answer(one, false), false, false, "拒绝"), "addCancelBtn" => (() => Withdraw(one), false, false, "撤回好友请求"),
                    "friendReceiveComponent" or "friendSendComponent" => (null, false, false, "≡" + one.accountId), _ => null,
                },
                visible: name => name == "addCancelBtn" ? one.state == "pending" : null, picture: name => name == "icon" ? "msg_icon_friend_" + icon : null);

            void Option(Easel b, string part, float y, bool on, Action<TalkSettings> change) => Row(b, optionRow, part, 1183, y, _ => null,
                name => name is "blockFriendRequest" or "blockGameInvite" ? (() => Keep(change), talks.State == null, false, null) : null,
                picture: name => name is not ("blockFriendRequest" or "blockGameInvite") ? null : "list_check_0" + (talks.State == null ? 5 : (on, b.Near(name)) switch { (false, false) => 1, (true, false) => 2, (true, true) => 3, _ => 4 }));

            void Kept(Easel b, string part, Contact one, float y) => Row(b, optionRow, part, 1183, y, name => Person(one, name),
                name => name switch
                {
                    "addFavoriteOpt" => (() => Star(one, true), false, false, "特别关注"), "deleteFavoriteOpt" => (() => Star(one, false), false, false, "取消特别关注"), "addBlockOpt" => (() => Block(one), false, false, "屏蔽"),
                    "deleteBlockOpt" => (() => Unblock(one), false, false, "解除屏蔽"), "normalOptCompoenet" or "blockOptComponent" => (null, false, false, "≡" + one.accountId), _ => null,
                }, one,
                visible: name => name switch { "addFavoriteOpt" => !one.favorite, "deleteFavoriteOpt" => one.favorite, "addBlockOpt" => part[0] == 'n', "deleteBlockOpt" => part[0] == 'b', _ => null });

            // ---- what a talk says

            sealed class Laid { public int lines; public readonly List<(string text, int line, float x, int color)> words = new(); public readonly List<(SocialBook.Face face, int line, float x)> faces = new(); }
            readonly Dictionary<TalkLine, Laid> laid = new();

            void DrawLog(Easel b, List<(float high, Action<float> draw)> rows)
            {
                const float line = 19;
                if (talks.Active is not { } room) return;
                rows.Add((2, _ => { }));
                if (room.more)
                    rows.Add((26, y =>
                    {
                        const string words = "查看更早的消息";
                        b.Mid(words, LogAt.x + 4 + LogWide / 2, y + 11, 13, b.StateOf(words) > 0 ? NameInk : SaidInk);
                        b.Press(words, LogAt.x + 4, y + 2, LogWide, 18, () => { log.To(0); }, room.loading);
                    }));
                foreach (var one in room.lines)
                {
                    if (!laid.TryGetValue(one, out var made)) laid[one] = made = Lay(b, one, room);
                    rows.Add((made.lines * line + 3, y =>
                    {
                        float alpha = one.from != null && one.id == 0 && !one.failed ? 0.6f : 1;
                        foreach (var (text, at, x, color) in made.words) b.From(text, LogAt.x + 4 + x, y + (at + 0.5f) * line, 14, one.failed && color == Paper ? WarnInk : color, Sheet.NoRim, 0.6f, alpha, literal: one.from != null);
                        foreach (var (face, at, x) in made.faces) Face(b, face, LogAt.x + 4 + x, y + at * line + 1, alpha);
                    }));
                }
                rows.Add((4, _ => { }));
            }

            static void Face(Easel b, SocialBook.Face face, float x, float y, float alpha = 1)
            {
                var (cell, sheet) = (SocialBook.Cell, SocialBook.Sheet);
                b.Draw(SocialBook.Sign("faces"), x, y, cell[0], cell[1], new Rect(face.x, face.y, cell[0], cell[1]), alpha);
            }

            Laid Lay(Easel b, TalkLine line, TalkRoom room)
            {
                var made = new Laid { lines = 1 };
                float x = 0;
                string run = "";
                float from = 0;
                int ink = Paper;
                void End() { if (run != "") made.words.Add((run, made.lines - 1, from, ink)); (run, from) = ("", x); }
                void Next() { End(); (x, from) = (0, 0); made.lines++; }
                void Words(string text, int color)
                {
                    End();
                    ink = color;
                    foreach (string piece in Easel.Letters(text))
                    {
                        if (piece == "|") { Next(); continue; }
                        float wide = b.Wide(piece, 14);
                        if (x > 0 && x + wide > LogWide) Next();
                        run += piece;
                        x += wide;
                    }
                    End();
                }
                if (line.from == null) { Words(line.text, line.warning ? WarnInk : SaidInk); return made; }
                bool own = line.from == talks.State?.me.accountId;
                Words((own ? talks.State.me.nickname : room.nickname) + " : ", own ? OwnInk : NameInk);
                foreach (var (text, face) in SocialBook.Pieces(line.text))
                {
                    if (face == null) { Words(text.Replace('|', '｜'), Paper); continue; }
                    if (x > 0 && x + SocialBook.Cell[0] > LogWide) Next();
                    made.faces.Add((face, made.lines - 1, x));
                    x += SocialBook.Cell[0];
                    from = x;
                }
                return made;
            }

            // ---- over it: the small menus, the faces and the signs beside its buttons

            void DrawOver(Easel b)
            {
                if (status)
                    b.Tree(WebWindows.Find(tree, "statusDropBox"), new Easel.Hooks
                    {
                        boxes = true, visible = (name, _) => name == "statusDropBox" ? true : null,
                        button = name => name switch { "selctOnline" => (() => Show(false), false, false, "在线"), "selectOffline" => (() => Show(true), false, false, "离线"), _ => null },
                    });
                if (menuOf is { } friend)
                {
                    var rows = new (string text, Action act)[] { ("对话", () => Talk(friend)), ("邀请游戏", () => of.InviteFriend(friend)), friend.favorite ? ("取消特别关注", () => Star(friend, false)) : ("特别关注", () => Star(friend, true)), ("屏蔽", () => Block(friend)), ("删除好友", () => Remove(friend)) };
                    float high = rows.Length * 28 + 2, x = Mathf.Clamp(menuAt.x, X, X + Wide - 136), y = Mathf.Clamp(menuAt.y, Y, Y + High - high);
                    b.Frame("DropBoxBg", 0, x, y, 136, high);
                    for (int i = 0; i < rows.Length; i++)
                    {
                        var (text, act) = rows[i];
                        float top = y + 1 + i * 28;
                        b.Frame("MsgrQuickMenuButton", b.StateOf(text), x + 1, top, 134, 28);
                        b.From(text, x + 11, top + 14, 14, Paper);
                        b.Press(text, x + 1, top, 134, 28, () => { Popups(); act(); });
                    }
                }
                if (faces)
                {
                    b.Art("emoticonPopup_bg", FacesAt.x, FacesAt.y, FacesAt.width, FacesAt.height);
                    b.Press("≡Faces", FacesAt.x, FacesAt.y, FacesAt.width, FacesAt.height, null);
                    for (int i = 0; i < Mathf.Min(32, SocialBook.Faces.Length); i++)
                    {
                        var face = SocialBook.Faces[i];
                        float x = FacesAt.x + 10 + i % 8 * 24, y = FacesAt.y + 5 + i / 8 * 22;
                        if (b.StateOf(face.text) > 0) b.Fill(x, y, 24, 22, 0xffffff, 0.25f);
                        Face(b, face, x + 2, y + 2);
                        b.Press(face.text, x, y, 24, 22, () => Add(face));
                    }
                }
                var (sign, near) = Easel.Zone.Under is { } under && under && under.board == board ? under.name switch { "friendListPage" => ("好友", under), "mailBoxPage" => ("邮箱", under), "settingPage" => ("管理", under), "addFriendBtn" => ("添加好友", under), "exitChat" => ("退出聊天房间", under), _ => (null, null) } : (null, null);
                if (sign == null) return;
                float wide = Mathf.Ceil(b.Wide(sign, 14)) + 18;
                Vector2 place = ((RectTransform)near.transform).anchoredPosition;
                float left = Mathf.Clamp(place.x, X, X + Wide - wide), top1 = -place.y - 28;
                b.Frame("DefaultTooltipNew", 0, left, top1, wide, 26);
                b.From(sign, left + 9, top1 + 12, 14, 0xf1f4f8);
            }

            // ---- 加为好友

            void Ask()
            {
                if (asking) return;
                asking = true;
                Blur();
                of.AskFriend(async name =>
                {
                    try { await talks.Do("friends/request", ("nickname", name)); }
                    catch (ServerException refused) { await of.Message(Title, Messenger.Text(refused)); return false; }
                    of.Quietly(async () => { await Awaitable.NextFrameAsync(); await of.Message(Title, "已完成好友申请。"); });
                    return true;
                }, () => asking = false);
            }
        }

        /// <summary>加为好友 (messenger-dialogs.ts): asks for a name; it stays while the name is not taken.</summary>
        void AskFriend(Func<string, Awaitable<bool>> take, Action done)
        {
            var tree = Social["addFriend"];
            bool busy = false, was = false;
            RectTransform window = null;
            InputField who = null;
            Easel board = null;
            void Shut() { if (busy) return; Lower(window); done(); }
            async void Go()
            {
                string name = who.text.Trim();
                if (busy || name == "") return;
                (busy, who.interactable) = (true, false);
                board.Again();
                bool there = await take(name);
                busy = false;
                if (!window) { done(); return; }
                if (there) { Shut(); return; }
                who.interactable = true;
                board.Again();
            }
            window = Raise("加为好友", Shut, Go);
            board = Board(window, "Window", b => b.Tree(tree, new Easel.Hooks
            {
                common = true, visible = (name, _) => name == "guideStr" ? who && who.text == "" && !who.isFocused : null,
                draw = (name, node, at) =>
                {
                    if (name == "guideStr") { b.Mid(node.text, at.center.x, at.y + 13, 16, 0xb7bac2); return true; }
                    if (node.kind != "Label") return false;
                    Lined(b, node.text, at, 16, Ink, 0);
                    return true;
                },
                button = name => name switch { "okButton" => (Go, busy || !who || who.text.Trim() == "", false, "申请好友"), "cancelButton" => (Shut, busy, false, "取消"), "close" => (Shut, busy, false, "关闭"), _ => null },
            }));
            who = Field(window, WebWindows.Find(tree, "IdEdit"), false, 16, "", false, Ink);
            who.onValueChanged.AddListener(_ => board.Again());
            who.gameObject.AddComponent<Ticking>().tick = () => { if (who.isFocused == was) return; was = who.isFocused; board.Again(); };
            who.ActivateInputField();
            board.Now();
        }
    }
}
