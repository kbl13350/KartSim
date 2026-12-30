using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>社交 on the phone: the friends, requests and talks of 好友聊天系统 and the open channels of 聊天 (Messenger).</summary>
    partial class OnlinePages
    {
        const string SocialTitle = "社交";
        string socialTab = "friends", socialPart = "", socialWords = "", channel = "all";
        RectTransform socialPage, socialLive;
        InputField socialSay;
        /// <summary>Draws anew what is said; the line in which one types stays.</summary>
        Action socialLines;
        int socialTurn;
        /// <summary>On the home page, while somebody wrote or asks to be a friend.</summary>
        Image talkMark;
        bool News => talks != null && talks.Unread + talks.Waiting > 0;

        void OpenSocial(string tab = "friends")
        {
            if (NeedsStarter()) return;
            if (talks == null) { Tell("好友聊天系统：正在连接，请稍后再试。"); return; }
            talks.watching = room => socialPage && page == socialPage && page.gameObject.activeInHierarchy && socialTab == "talks" && talks.active == room.peer && Application.isFocused;
            ShowSocial(tab);
        }

        /// <summary>In every frame, after the news of the messenger.</summary>
        private protected virtual void Talked()
        {
            if (talkMark) talkMark.enabled = News;
            if (!socialPage || page != socialPage || talks == null || dialog || talks.Turn == socialTurn) return;
            if (UnityEngine.EventSystems.EventSystem.current is { } now && now.currentSelectedGameObject is { } at && at && at != (socialSay ? socialSay.gameObject : null) && at.TryGetComponent<InputField>(out var typed) && typed.isFocused) return;  // the search
            if (socialLines != null && socialSay && socialSay.isFocused) { socialTurn = talks.Turn; socialLines(); } else Again(() => ShowSocial(socialTab));
        }

        static string Presence(Contact one) => one.presence switch { "offline" => "离线", "away" => "离开", _ => "在线" };

        /// <summary>One wish at a time; a refusal is told in the messenger's words.</summary>
        void Social(Func<Awaitable> work) => Run(async () =>
        {
            try { await work(); }
            catch (ServerException refused) when (!refused.EndsLogin) { Tell(Messenger.Text(refused).Replace("|", "")); }
        });

        async void Sure(string title, string words, Func<Awaitable> work) { if (await Answer(title, words, "确定", "取消")) Social(work); }

        void ShowSocial(string tab)
        {
            string draft = socialSay ? socialSay.text : "";
            bool same = socialPage && page == socialPage && socialTab == tab;
            if (!same) socialPart = socialWords = "";
            (socialTab, socialLines, socialSay) = (tab, null, null);
            Begin(SocialTitle, home);
            socialPage = page;
            socialTurn = talks.Turn;
            var state = talks.State;
            menus.Sidebar(new[] { ("friends", "好友"), ("mails", talks.Waiting > 0 ? $"申请 ({talks.Waiting})" : "申请"), ("talks", talks.Unread > 0 ? $"对话 ({talks.Unread})" : "对话"), ("chat", "聊天"), ("blocks", "屏蔽管理"), ("set", "设置") }, tab, ShowSocial, 80);
            Push(page, "查找车手", BottomLeft, new Vector2(18, 24), new Vector2(174, 62), Look.Main, 27, FindRiderCard);
            var me = At("Me", page, TopRight, new Vector2(-24, -18), new Vector2(560, 48));
            string about = talks.replaced ? "已在其他窗口登录" : !talks.Online ? "连接中…" : state?.settings.invisible == true ? "离线" : "在线";
            Label($"{state?.me.nickname}   {about}", me, Center, Vector2.zero, me.sizeDelta, 28, TextAnchor.MiddleRight, Color.white).Outlined(new Color(0.08f, 0.14f, 0.32f, 0.9f)).supportRichText = false;
            switch (tab)
            {
                case "friends": Friends(); break;
                case "mails": Mails(); break;
                case "talks": Talks(same ? draft : null); break;
                case "chat": Channels(same ? draft : ""); break;
                case "blocks": Blocked(); break;
                default: SocialSettings(); break;
            }
        }

        /// <summary>A light card with a rider: the glove, level and name, and a line below them.</summary>
        void Rider(RectTransform card, Contact one, string below, Color ink, Action pressed = null)
        {
            Framed(card, new Color(0.6f, 0.78f, 1), Color.white, new Color(0.89f, 0.93f, 1), 8, 2);
            if (pressed != null) { var ground = card.GetComponent<Slant>(); Clickable(ground, pressed); }
            Sign(card, new Vector2(0, 0.5f), new Vector2(16, 0), new Vector2(62, 62), "g-" + one.glove);
            Label($"Lv.{one.level}  {one.nickname}", card, TopLeft, new Vector2(92, -10), new Vector2(card.sizeDelta.x - 106, 44), 28, TextAnchor.MiddleLeft, Ink).Literal().Fitted().supportRichText = false;
            Label(below, card, TopLeft, new Vector2(92, -54), new Vector2(card.sizeDelta.x - 106, 36), 23, TextAnchor.MiddleLeft, ink).Fitted().supportRichText = false;
        }

        static readonly Color Here = new(0.22f, 0.66f, 0.25f);

        // ---- 好友

        void Friends()
        {
            var groups = talks.Groups(socialWords);
            var parts = groups.Select(one => (one.key, one.title)).Prepend(("", $"全部好友 ({groups.Sum(one => one.friends.Length)})")).ToList();
            if (parts.All(one => one.Item1 != socialPart)) socialPart = "";
            Parts(parts, socialPart, id => { socialPart = id; ShowSocial("friends"); });
            Find(socialWords, wanted => { socialWords = wanted; ShowSocial("friends"); });
            Push(page, "添加好友", BottomRight, new Vector2(-24, 24), new Vector2(240, 76), Look.Main, 32, () => AddFriend());
            var shown = groups.Where(one => socialPart == "" || one.key == socialPart).SelectMany(one => one.friends).ToArray();
            Grid(shown.Length, talks.State == null ? "连接中…" : socialWords == "" ? "还没有好友" : "没有这样的好友", 168, 116, (card, i) =>
            {
                var one = shown[i];
                Rider(card, one, Presence(one), one.Here ? Here : Dim, () => ShowFriend(one));
                if (one.favorite) Label("★", card, TopRight, new Vector2(-14, -8), new Vector2(44, 44), 34, TextAnchor.MiddleCenter, Gold);
                if (talks.Room(one.accountId) is { unread: > 0 } room) Count(card, room.unread);
            }, least: 420, under: 112);
        }

        static void Count(RectTransform card, int number)
        {
            var mark = At("Count", card, BottomRight, new Vector2(-12, 12), new Vector2(number > 9 ? 56 : 40, 40));
            Round(mark, Red, Red, 20);
            Label(number.ToString(), mark, Center, Vector2.zero, mark.sizeDelta, 25, TextAnchor.MiddleCenter, Color.white);
        }

        // Stay on the room page so that starts, kicks and departures still reach the player.
        void InviteFriends()
        {
            if (!Free) return;
            if (Room.members.Length >= Room.capacity) { Tell(Lobby.Tell("ROOM_FULL")); return; }
            if (talks?.State == null) { Tell("好友聊天系统：正在连接，请稍后再试。"); return; }
            var friends = talks.Groups().SelectMany(group => group.friends)
                .Where(one => one.Here && !Room.members.Any(member => member.name == one.nickname)).ToArray();
            if (friends.Length == 0) { Tell("暂无可邀请的在线好友。"); return; }
            var card = Window("邀请好友", Over(shade, shade), new Vector2(890, Mathf.Min(page.rect.height - 60, 612)));
            Grid(friends.Length, "", 92, 112, (row, i) =>
            {
                var friend = friends[i];
                Rider(row, friend, "邀请游戏", Here, () => { Close(); InviteFriend(friend); });
            }, left: 26, least: 400, into: card);
        }

        private protected virtual async Awaitable<bool> AcceptInvite(string words, Func<bool> current)
        {
            bool agreed = false;
            var card = Ask("游戏邀请", words.Replace('|', '\n'), "加入游戏", () => agreed = true, "拒绝");
            var window = dialog;
            while (card && current()) await Awaitable.NextFrameAsync();
            if (window && window == dialog) Close();
            return agreed;
        }

        void ShowFriend(Contact one)
        {
            var card = Window(one.nickname, Over(shade, shade), new Vector2(760, 470));
            Label($"Lv.{one.level}   {Presence(one)}", card, TopLeft, new Vector2(40, -88), new Vector2(680, 44), 27, TextAnchor.MiddleLeft, one.Here ? Here : Dim);
            var ways = new (string name, Look look, Action pressed)[]
            {
                ("对话", Look.Main, () => TalkWith(one)), ("查看信息", Look.Second, () => LookAtRider(one.nickname)), ("访问小屋", Look.Second, () => OpenHouse(one.nickname)),
                (one.favorite ? "取消特别关注" : "特别关注", Look.Second, () => Social(async () => await talks.Do("friends/favorite", ("accountId", one.accountId), ("favorite", !one.favorite)))),
                ("屏蔽好友", Look.Second, () => Sure("屏蔽好友", "要屏蔽好友吗？", async () => await talks.Block(one.accountId))),
                ("删除好友", Look.Second, () => Sure("删除好友", "要删除好友吗？", async () => await talks.Do("friends/remove", ("accountId", one.accountId)))),
            };
            for (int i = 0; i < ways.Length; i++)
            {
                var (name, look, pressed) = ways[i];
                Push(card, name, TopLeft, new Vector2(40 + i % 2 * 350, -144 - i / 2 * 98), new Vector2(330, 82), look, 31, () => { Close(); pressed(); });
            }
        }

        /// <summary>Asks for a name; the window stays while the answer is no.</summary>
        void AskName(string title, string hint, string yes, Func<string, Awaitable> take, int limit = 20)
        {
            var card = Window(title, Over(shade, shade, false), new Vector2(780, 330));
            var who = Field(card, TopLeft, new Vector2(60, -110), new Vector2(660, 72), hint, limit: limit);
            void Go() { string name = who.text.Trim(); if (name != "") Social(async () => await take(name)); }
            who.onSubmit.AddListener(_ => Go());
            Push(card, yes, BottomRight, new Vector2(-60, 30), new Vector2(310, 88), Look.Main, 36, Go);
            Push(card, "取消", BottomLeft, new Vector2(60, 30), new Vector2(310, 88), Look.Second, 36, Close);
        }

        void AddFriend() => AskName("加为好友", "请在此输入车手名或账号。", "申请好友", async name => { string words = await Befriend(name); Close(); Tell(words); });

        void FindRiderCard() => AskName("查找车手", "请输入车手名称", "确定", async name =>
        {
            RiderCard card;
            try { card = await server.Rider(name); }
            catch (ServerException refused) when (!refused.EndsLogin) { Tell(SocialBook.Refusal(refused)); return; }
            ShowRider(card);
        });

        // ---- 申请

        void Mails()
        {
            bool sent = socialPart == "send";
            Parts(new() { ("", $"收件箱 ({talks.Waiting})"), ("send", "发件箱") }, sent ? "send" : "", id => { socialPart = id; ShowSocial("mails"); });
            string Until(Contact one, string key) => Lines(SocialBook.Word(key)).Replace("%d", talks.DaysLeft(one.expiresAt).ToString());
            string Words(Contact one, string key) => Lines(SocialBook.Word(key)).Replace("%s", one.nickname);
            var all = sent ? talks.Sent() : talks.State?.incoming ?? Array.Empty<Contact>();
            Grid(all.Length, sent ? "没有发出的好友申请" : "没有收到的好友申请", 168, 134, (card, i) =>
            {
                var one = all[i];
                Framed(card, new Color(0.6f, 0.78f, 1), Color.white, new Color(0.89f, 0.93f, 1), 8, 2);
                string words = Words(one, !sent ? "receiveFriendRequestStr" : one.state switch { "accepted" => "acceptFriendStr", "refused" => "refuseFriendStr", _ => "sendFriendRequestStr" });
                float room = !sent ? 330 : one.state == "pending" ? 260 : 30;
                Label(words, card, TopLeft, new Vector2(24, -10), new Vector2(card.sizeDelta.x - 24 - room, 62), 26, TextAnchor.MiddleLeft, Ink).Fitted().supportRichText = false;
                Label(Until(one, !sent || one.state == "pending" ? "autoRefuseStr" : "autoDeleteStr"), card, TopLeft, new Vector2(24, -74), new Vector2(card.sizeDelta.x - 24 - room, 36), 22, TextAnchor.MiddleLeft, Dim).Fitted();
                if (sent && one.state == "pending") Push(card, "撤回好友请求", new Vector2(1, 0.5f), new Vector2(-18, 0), new Vector2(230, 66), Look.Second, 26, () => Social(async () => await talks.Do("friends/cancel", ("accountId", one.accountId))));
                if (sent) return;
                void Reply(bool yes) => Social(async () => await talks.Do("friends/respond", ("accountId", one.accountId), ("accept", yes)));
                Push(card, "同意", new Vector2(1, 0.5f), new Vector2(-172, 0), new Vector2(146, 66), Look.Main, 28, () => Reply(true));
                Push(card, "拒绝", new Vector2(1, 0.5f), new Vector2(-18, 0), new Vector2(146, 66), Look.Second, 28, () => { if (!busy) Sure("拒绝", SocialBook.Word("refuseConfirm"), async () => await talks.Do("friends/respond", ("accountId", one.accountId), ("accept", false))); });
            }, least: 700, under: sent ? 112 : 0);
            bool done = all.Any(one => one.state != "pending");
            if (sent) Push(page, "整理发件箱", BottomRight, new Vector2(-24, 24), new Vector2(240, 76), done ? Look.Main : Look.Off, 30, () => { if (done) Sure("整理发件箱", SocialBook.Word("bulkDeleteConfirm"), async () =>
            {
                int gone = (int?)(await talks.Do("outbox/clear"))["deleted"] ?? 0;
                Tell($"已删除{gone}条信息。");
            }); });
        }

        // ---- 对话

        void TalkWith(Contact friend)
        {
            if (talks.Enter(friend) == null) { Tell("聊天对象或我的聊天房间已达最大数量，无法再创建房间。"); return; }
            (socialSay, socialTab) = (null, "");
            ShowSocial("talks");
        }

        void Talks(string draft)
        {
            const float wide = 250, high = 74;
            void Pick(TalkRoom room) { if (talks.Active is { } old && socialSay) old.draft = socialSay.text; talks.Select(room); socialSay = null; ShowSocial("talks"); }
            if (talks.Active == null && talks.rooms.Count > 0) talks.Select(talks.rooms[0]);
            if (talks.Active is not { } now)
            {
                Label("还没有对话。在好友中选择一位好友开始对话。", page, Center, new Vector2(100, 0), new Vector2(900, 60), 30, TextAnchor.MiddleCenter, Soft);
                return;
            }
            float left = Inner + wide + 14;
            var plate = Plate(left, 108);
            Label($"好友 {now.nickname} 的对话", page, TopLeft, new Vector2(left + 6, -92), new Vector2(500, 60), 28, TextAnchor.MiddleLeft, Color.white).Fitted().supportRichText = false;
            Push(page, "退出", TopRight, new Vector2(-18, -96), new Vector2(120, 52), Look.Second, 25, () => { if (talks.Active is { } room) { socialSay = null; Social(async () => await talks.Leave(room)); } });
            Push(page, "清空", TopRight, new Vector2(-148, -96), new Vector2(120, 52), Look.Second, 25, () => { if (talks.Active is { } room) talks.Erase(room); });
            socialLines = () =>
            {
                if (socialLive) UnityEngine.Object.Destroy(socialLive.gameObject);
                socialLive = Stretch("Live", page);
                for (int i = 0; i < talks.rooms.Count; i++)
                {
                    var room = talks.rooms[i];
                    var entry = At("Room", socialLive, TopLeft, new Vector2(Inner, -96 - i * high), new Vector2(wide, high - 8));
                    Clickable(room == now ? Round(entry, Sky, SkyDeep, 8) : Round(entry, Dark, Dark, 8), () => Pick(room));
                    Label(room.nickname, entry, TopLeft, new Vector2(16, 0), new Vector2(wide - 70, high - 8), 27, TextAnchor.MiddleLeft, Color.white).Literal().Fitted().supportRichText = false;
                    if (room.unread > 0) Count(entry, room.unread);
                }
                string own = talks.State?.me.accountId, mine = talks.State?.me.nickname;
                Said(Inside(plate), now.lines.Select(one => one.from == null ? ("", one.text, one.warning ? Red : Dim) : (one.from == own ? mine : now.nickname, one.text, one.id == 0 && !one.failed ? Dim : one.failed ? Red : Ink)),
                    mine, now.more ? () => talks.Older(now) : null);
                if (talks.watching(now)) talks.Read(now);
            };
            Say(left, "和好友聊聊天吧。", string.IsNullOrEmpty(draft) ? now.draft : draft, text => { talks.Write(now, text); return now.draft; });
            socialLines();
        }

        // ---- 聊天

        void Channels(string draft)
        {
            talks.Listen();
            Parts(new() { ("all", "全部聊天"), ("club", "俱乐部聊天") }, channel, id => { channel = id; ShowSocial("chat"); });
            var plate = Plate(Inner, 108);
            plate.offsetMax = new Vector2(-18, -166);
            socialLines = () =>
            {
                if (socialLive) UnityEngine.Object.Destroy(socialLive.gameObject);
                socialLive = Stretch("Live", page);
                Said(Inside(plate), (channel == "club" ? talks.club : talks.all).Select(one => (one.from ?? "", one.text, one.from == null ? new Color(0.8f, 0.52f, 0.05f) : Ink)), talks.State?.me.nickname);
            };
            Say(Inner, "请输入聊天内容", draft, text => talks.Call(channel, text) ? "" : text);
            socialLines();
        }

        /// <summary>The light plate on which is written, above the line to type in.</summary>
        RectTransform Plate(float left, float under)
        {
            var plate = Stretch("Plate", page);
            (plate.offsetMin, plate.offsetMax) = (new Vector2(left, under), new Vector2(-18, -158));
            Round(plate, Paper, PaperDeep, 10);
            return plate;
        }

        RectTransform Inside(RectTransform plate)
        {
            var view = Stretch("Lines", socialLive);
            (view.offsetMin, view.offsetMax) = (plate.offsetMin + new Vector2(6, 6), plate.offsetMax - new Vector2(6, 6));
            return view;
        }

        /// <summary>The line to type in with the faces beside it; `send` gives back what stays in it.</summary>
        void Say(float left, string hint, string draft, Func<string, string> send)
        {
            socialSay = Field(page, BottomLeft, new Vector2(left, 24), new Vector2(page.rect.width - left - 18 - 270, 70), hint, limit: Messenger.MostLetters);
            var line = socialSay;
            line.text = draft;
            void Go()
            {
                if (line.text.Trim() == "") return;
                line.text = send(line.text.Trim());
                if (!UnityEngine.Application.isMobilePlatform) line.ActivateInputField();
            }
            line.onSubmit.AddListener(_ => Go());
            var face = At("Faces", page, BottomRight, new Vector2(-198, 24), new Vector2(76, 70));
            Clickable(Round(face, Sky, SkyDeep, 10), () => PickFace(line));
            Face(face, SocialBook.Faces[0], Center, Vector2.zero, 48);
            Push(page, "发送", BottomRight, new Vector2(-18, 24), new Vector2(170, 70), Look.Main, 31, Go);
        }

        static void Face(RectTransform on, SocialBook.Face face, Vector2 corner, Vector2 at, float size)
        {
            var image = At(face.text, on, corner, at, new Vector2(size, size)).gameObject.AddComponent<RawImage>();
            image.texture = SocialBook.Sign("faces");
            float wide = SocialBook.Sheet[0], high = SocialBook.Sheet[1], w = SocialBook.Cell[0], h = SocialBook.Cell[1];
            image.uvRect = new Rect(face.x / wide, 1 - (face.y + h) / high, w / wide, h / high);
            image.raycastTarget = false;
        }

        void PickFace(InputField line)
        {
            var faces = SocialBook.Faces;
            const int across = 8;
            const float cell = 92;
            int rows = (faces.Length + across - 1) / across;
            var card = Window("表情", Over(shade, shade), new Vector2(across * cell + 60, rows * cell + 120));
            for (int i = 0; i < faces.Length; i++)
            {
                var face = faces[i];
                var place = At("Face", card, TopLeft, new Vector2(30 + i % across * cell, -94 - i / across * cell), new Vector2(cell - 8, cell - 8));
                Clickable(Round(place, Color.white, PaperDeep, 8), () => { if (line && line.text.Length + face.text.Length <= Messenger.MostLetters) line.text += face.text; Close(); });
                Face(place, face, Center, Vector2.zero, 58);
            }
        }

        /// <summary>How wide a letter is.</summary>
        static float Letter(string letters, int px)
        {
            UiKit.Font.RequestCharactersInTexture(letters, px, FontStyle.Bold);
            float wide = 0;
            foreach (char one in letters) wide += UiKit.Font.GetCharacterInfo(one, out var info, px, FontStyle.Bold) ? info.advance : px;
            return wide;
        }

        /// <summary>What was said, the newest at the lower edge; faces stand between the words.</summary>
        void Said(RectTransform view, IEnumerable<(string from, string text, Color ink)> lines, string own, Action older = null)
        {
            const int px = 26;
            const float step = 40, face = 36, edge = 14;
            view.gameObject.AddComponent<RectMask2D>();
            Shape(view, Color.clear, Color.clear).raycastTarget = true;
            Canvas.ForceUpdateCanvases();
            float width = view.rect.width, x = edge, y = 6;
            var content = At("Said", view, TopLeft, Vector2.zero, new Vector2(width, 0));
            void Down() { x = edge; y += step; }
            void Words(string text, Color ink)
            {
                var run = new StringBuilder();
                float from = x;
                void Flush()
                {
                    if (run.Length > 0) Label(run.ToString(), content, TopLeft, new Vector2(from, -y), new Vector2(x - from, step), px, TextAnchor.MiddleLeft, ink).Literal().supportRichText = false;
                    run.Clear();
                }
                foreach (string piece in Easel.Letters(text))
                {
                    if (piece == "") continue;
                    float wide = piece == "|" ? 0 : Letter(piece, px);
                    if (piece == "|" || x + wide > width - edge && x > edge) { Flush(); Down(); from = x; }
                    if (piece == "|") continue;
                    run.Append(piece);
                    x += wide;
                }
                Flush();
            }
            if (older != null) { Push(content, "查看更早的消息", new Vector2(0.5f, 1), new Vector2(0, -6), new Vector2(260, 48), Look.Second, 24, older); y += 58; }
            foreach (var (from, text, ink) in lines)
            {
                if (from != "") Words(from + " : ", from == own ? new Color(0.33f, 0.58f, 0.05f) : SkyDeep);
                foreach (var (words, one) in SocialBook.Pieces(from == "" ? GameLanguage.Translate(text) : text))
                {
                    if (one == null) { Words(words, ink); continue; }
                    if (x + face > width - edge) Down();
                    Face(content, one, TopLeft, new Vector2(x, -y - 2), face);
                    x += face + 2;
                }
                Down();
            }
            content.sizeDelta = new Vector2(width, y + 8);
            var scroll = view.gameObject.AddComponent<ScrollRect>();
            (scroll.content, scroll.viewport, scroll.horizontal, scroll.scrollSensitivity) = (content, view, false, 40);
            content.anchoredPosition = new Vector2(0, Mathf.Max(0, content.sizeDelta.y - view.rect.height));
        }

        // ---- 屏蔽管理 and 设置

        void Blocked()
        {
            var all = (talks.State?.blocks ?? Array.Empty<Contact>()).OrderBy(one => one.nickname, SocialBook.Names).ToArray();
            Label($"屏蔽管理 ({all.Length})", page, TopLeft, new Vector2(Inner, -96), new Vector2(600, 54), 28, TextAnchor.MiddleLeft, Color.white);
            Grid(all.Length, "没有屏蔽的车手", 164, 116, (card, i) =>
            {
                var one = all[i];
                Rider(card, one, "已屏蔽", Dim);
                Push(card, "解除屏蔽", new Vector2(1, 0.5f), new Vector2(-16, 0), new Vector2(170, 62), Look.Second, 26, () => Sure("解除屏蔽", "要解除屏蔽吗？", async () => await talks.Do("blocks/remove", ("accountId", one.accountId))));
            }, least: 520);
        }

        void SocialSettings()
        {
            var set = talks.State?.settings ?? new TalkSettings();
            var sheet = Menus.Sheet(page, "设置", TopLeft, new Vector2(Inner, -110), new Vector2(Mathf.Min(860, page.rect.width - Inner - 24), 440));
            void Row(string title, float y, string yes, string no, bool on, Action<TalkSettings, bool> change)
            {
                Label(title, sheet, TopLeft, new Vector2(34, y), new Vector2(300, 60), 28, TextAnchor.MiddleLeft, Ink);
                float x = 340;
                foreach (var (name, value) in new[] { (yes, true), (no, false) }) x = Chip(sheet, name, x, y - 2, on == value, () => { if (on != value) Social(async () => await talks.Keep(one => change(one, value))); }, 190);
            }
            Row("我的状态", -90, "在线", "离线", !set.invisible, (one, on) => one.invisible = !on);
            Row("不接收好友请求", -180, "是", "否", set.blockFriendRequests, (one, on) => one.blockFriendRequests = on);
            Row("不接收游戏邀请", -270, "是", "否", set.blockGameInvites, (one, on) => one.blockGameInvites = on);
        }
    }
}
