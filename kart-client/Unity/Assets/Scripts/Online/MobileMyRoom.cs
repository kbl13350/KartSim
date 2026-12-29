using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>家园 on the phone: the player's room, or that of somebody else, with what can be done there. The rules are those of 小屋 on the computer (MyRoomVisit).</summary>
    partial class OnlinePages
    {
        MyRoomVisit house;
        MyRoomCouple couple;
        RectTransform housePage, houseLive;
        InputField houseTalk;
        RoomHeads heads;

        bool HouseShown => house != null && housePage && page == housePage && housePage.gameObject.activeInHierarchy;

        /// <summary>Opens the own room, or that of `visit`.</summary>
        private protected virtual void OpenHouse(string visit = null)
        {
            if (NeedsStarter()) return;
            Run(async () =>
            {
                await MyRoomBook.Open();
                await server.LoadCatalog();
                await server.LoadOwned();
                if (house != null)
                {
                    ShowHouse();
                    if (visit != null) await house.Enter(visit);
                    return;
                }
                MyRoomVisit mine = null;
                bool Here() => mine != null && house == mine;
                couple = Pair(Here);
                house = mine = new MyRoomVisit(server, () => Outfit, visit)
                {
                    Changed = FreshHouse, Password = AskWord, Couple = (news, rider) => couple.Take(news, rider),
                    Notice = async (title, words) => { await Undisturbed(); if (Here() && page) await Answer(title, words, "确定", null); },
                };
                house.Scene.Free = () => HouseShown && !dialog && !houseTalk.isFocused;
                house.Scene.Shown = () => { if (heads) heads.Place(house); };
                ShowHouse();
            });
        }

        private protected void LeaveHouse()
        {
            if (house == null) return;
            house.Leave();
            (house, couple) = (null, null);
        }

        void ShowHouse()
        {
            page = housePage = menus.Begin("家园", WindowFirst(() => { if (house.Busy) return; LeaveHouse(); home(); }), Menus.Behind.Page);
            menus.KartShown = false;
            dialog = null;
            Stretch("Behind", menus.Backdrop).gameObject.AddComponent<Image>().color = MyRoomScene.Behind;
            var view = Stretch("Room", menus.Backdrop);
            house.Scene.Picture = view.gameObject.AddComponent<RawImage>();
            view.gameObject.AddComponent<RoomPinch>().by = house.Scene.Zoom;
            heads = RoomHeads.On(view);

            var talk = At("Talk", page, TopLeft, new Vector2(Left, -100), new Vector2(430, 64));
            houseTalk = Field(talk, TopLeft, Vector2.zero, new Vector2(320, 60), "输入聊天内容", limit: 60);
            void Say() { string text = houseTalk.text; houseTalk.text = ""; house.Talk(text); }
            houseTalk.onSubmit.AddListener(_ => Say());
            Push(talk, "发送", TopLeft, new Vector2(330, 0), new Vector2(100, 60), Look.Main, 26, Say);
            RoomStick.On(page, new Vector2(Left, 40), to => { if (house != null) house.Scene.Stick = to; });
            houseLive = Stretch("Live", page);
            if (toast) toast.SetAsLastSibling();
            FreshHouse();
        }

        /// <summary>What changes while one is there; what is being typed stays.</summary>
        void FreshHouse()
        {
            if (!HouseShown) return;
            foreach (Transform old in houseLive) UnityEngine.Object.Destroy(old.gameObject);
            var dark = new Color(0.05f, 0.09f, 0.22f, 0.62f);
            houseTalk.transform.parent.gameObject.SetActive(house.MayTalk);

            var said = At("Said", houseLive, TopLeft, new Vector2(Left, house.MayTalk ? -170 : -100), new Vector2(430, 200));
            Round(said, dark, dark, 8);
            said.gameObject.SetActive(house.Lines.Any());
            said.gameObject.AddComponent<RectMask2D>();
            var lines = Label(string.Join("\n", house.Lines.TakeLast(8)), said, BottomLeft, new Vector2(12, 8), new Vector2(406, 0), 22, TextAnchor.LowerLeft, Color.white);
            (lines.horizontalOverflow, lines.supportRichText, lines.fontStyle) = (HorizontalWrapMode.Wrap, false, FontStyle.Normal);

            var riders = house.Riders;
            var list = At("Riders", houseLive, TopRight, new Vector2(-24, -100), new Vector2(330, 84 + riders.Length * 50));
            Round(list, dark, dark, 8);
            Label(house.Owner + "的小屋", list, TopLeft, new Vector2(14, -4), new Vector2(302, 40), 26, TextAnchor.MiddleLeft, Color.white).Fitted().supportRichText = false;
            Label($"目前有{riders.Length}名车手在小屋中", list, TopLeft, new Vector2(14, -42), new Vector2(302, 30), 20, TextAnchor.MiddleLeft, new Color(0.72f, 0.82f, 1));
            for (int i = 0; i < riders.Length; i++)
            {
                var one = riders[i];
                var row = At("Rider", list, TopLeft, new Vector2(8, -78 - i * 50), new Vector2(314, 46));
                bool own = house.Ours(one.id);
                var ground = Round(row, new Color(1, 1, 1, own ? 0.06f : 0.16f), new Color(1, 1, 1, own ? 0.06f : 0.16f), 6);
                if (!own) Clickable(ground, () => ShowGuest(one));
                Sign(row, new Vector2(0, 0.5f), new Vector2(8, 0), new Vector2(34, 34), "g-" + one.glove);
                Label(one.name, row, TopLeft, new Vector2(50, 0), new Vector2(256, 46), 24, TextAnchor.MiddleLeft, Color.white).Fitted().supportRichText = false;
            }

            if (house.Status != null)
            {
                var status = At("Status", houseLive, new Vector2(0.5f, 1), new Vector2(0, -100), new Vector2(Mathf.Min(620, page.rect.width - 860), 60));
                Round(status, new Color(0.5f, 0.12f, 0.16f, 0.9f), new Color(0.5f, 0.12f, 0.16f, 0.9f), 8);
                Label(house.Status, status, Center, Vector2.zero, status.sizeDelta - new Vector2(20, 0), 24, TextAnchor.MiddleCenter, Color.white).Fitted();
            }

            var ways = new List<(string name, string icon, Action pressed)> { ("仓库", "wheel", () => { if (!house.Busy) OpenInventory(); }), ("成就", "top", () => house.With(OpenCareers)), ("徽章", "badge", () => house.With(OpenEmblems)), ("道具图鉴", "board", () => house.With(OpenDictionary)) };
            if (house.Visiting) ways.Add(("回我的家", "house", house.GoHome));
            else ways.AddRange(new (string, string, Action)[] { ("探险队", "castle", () => house.With(OpenExpedition)), ("管理", "gear", () => { if (!house.Busy) ShowHouseSettings(new MyRoomSettings(server, kart => Named(kart).name)); }) });
            ways.AddRange(new (string, string, Action)[] { ("寻找小屋", "people", () => { if (!house.Busy) FindHouse(); }), ("随机进入", "lucky", () => house.With(async () => await house.Enter(random: true))) });
            float wide = Mathf.Min(112, (page.rect.width - Left - 300 - 24) / ways.Count);
            for (int i = 0; i < ways.Count; i++)
            {
                var (name, icon, pressed) = ways[i];
                var way = At(name, houseLive, BottomRight, new Vector2(-24 - (ways.Count - 1 - i) * wide, 28), new Vector2(wide - 8, 112));
                Clickable(Round(way, dark, new Color(0.12f, 0.27f, 0.6f, 0.8f), 10), pressed);
                Icon("home_" + icon, way, new Vector2(0.5f, 1), new Vector2(0, -10), 56).preserveAspect = true;
                Label(name, way, Bottom, new Vector2(0, 6), new Vector2(wide - 12, 38), 23, TextAnchor.MiddleCenter, Color.white).Fitted();
            }
        }

        /// <summary>A small picture of 小屋: an emblem, a career, a glove (MyRoomBook.Sign).</summary>
        static RawImage Sign(Transform parent, Vector2 corner, Vector2 position, Vector2 size, string name, float alpha = 1)
        {
            var image = At("Sign", parent, corner, position, size).gameObject.AddComponent<RawImage>();
            image.texture = MyRoomBook.Sign(name);
            (image.enabled, image.raycastTarget, image.color) = (image.texture, false, new Color(1, 1, 1, alpha));
            return image;
        }

        /// <summary>The original's sentences: their line breaks, and with `rich` their colours, as the phone's text has them.</summary>
        static string Lines(string words, bool rich = false) => (rich
            ? Regex.Replace(GameLanguage.Translate(words), @"\[color:(\d+) (\d+) (\d+) (\d+)\]", found => $"<color=#{int.Parse(found.Groups[2].Value):x2}{int.Parse(found.Groups[3].Value):x2}{int.Parse(found.Groups[4].Value):x2}>").Replace("[/color]", "</color>")
            : Regex.Replace(GameLanguage.Translate(words), @"\[/?color[^\]]*\]", "")).Replace("|", "\n");

        // ---- windows

        /// <summary>Asks and waits; false also when the window is gone.</summary>
        async Awaitable<bool> Answer(string title, string words, string yes, string no)
        {
            bool agreed = false;
            var card = Ask(title, Lines(words), yes, () => agreed = true, no, closes: false);
            while (card) await Awaitable.NextFrameAsync();
            return agreed;
        }

        /// <summary>One window is open at a time: what comes by itself waits until it is gone.</summary>
        async Awaitable Undisturbed() { while (dialog) await Awaitable.NextFrameAsync(); }

        async Awaitable<string> AskWord(string what)
        {
            string given = null;
            var card = Window("输入密码", Over(shade, shade, false), new Vector2(780, 330));
            var field = Field(card, TopLeft, new Vector2(60, -110), new Vector2(660, 72), what, true, 12);
            void Go() { if (field.text == "") return; given = field.text; Close(); }
            field.onSubmit.AddListener(_ => Go());
            Push(card, "确定", BottomRight, new Vector2(-60, 30), new Vector2(310, 88), Look.Main, 36, Go);
            Push(card, "取消", BottomLeft, new Vector2(60, 30), new Vector2(310, 88), Look.Second, 36, Close);
            while (card) await Awaitable.NextFrameAsync();
            return given;
        }

        void ShowGuest(MyRoomGuest guest)
        {
            var card = Window(guest.name, Over(shade, shade), new Vector2(700, 230));
            bool kicks = guest.slot > 0 && !house.Visiting;
            Push(card, "爱的告白", kicks ? BottomLeft : Bottom, new Vector2(kicks ? 40 : 0, 34), new Vector2(300, 88), Look.Main, 34, () => { Close(); couple.Take(null, guest.id); });
            if (kicks) Push(card, "请出小屋", BottomRight, new Vector2(-40, 34), new Vector2(300, 88), Look.Second, 34, () => { Close(); house.Kick(guest.id); });
        }

        void FindHouse()
        {
            var card = Window("寻找小屋", Over(shade, shade, false), new Vector2(860, 520));
            var who = Field(card, TopLeft, new Vector2(40, -100), new Vector2(780, 72), "请输入车手名称", limit: 16);
            void Go() { string name = who.text.Trim(); if (name == "") return; Close(); house.With(async () => await house.Enter(name)); }
            who.onSubmit.AddListener(_ => Go());
            Push(card, "确定", BottomRight, new Vector2(-60, 30), new Vector2(310, 88), Look.Main, 36, Go);
            Push(card, "取消", BottomLeft, new Vector2(60, 30), new Vector2(310, 88), Look.Second, 36, Close);
            Run(async () =>
            {
                var friends = await server.FriendNames();
                if (!card) return;
                if (friends.Length > 0) Label("好友", card, TopLeft, new Vector2(40, -184), new Vector2(200, 40), 26, TextAnchor.MiddleLeft, Dim);
                Grid(friends.Length, "", 230, 66, (chip, i) => Push(chip, friends[i], Center, Vector2.zero, chip.sizeDelta, Look.Second, 25, () => who.text = friends[i]), 34, into: card, under: 130);
            });
        }

        // ---- 情侣

        /// <summary>For 小屋 and for the letter and the ring in 仓库.</summary>
        private protected MyRoomCouple Pair(Func<bool> here)
        {
            RectTransform card = null;
            var pair = new MyRoomCouple(server)
            {
                Here = here, Tell = Tell, Free = Undisturbed, Open = () => card, Shut = () => { if (card) Close(); },
                Ask = (title, words, yes, no) => { var answer = Answer(title, words, yes, no); card = dialog; return answer; },
                News = (good, words) => card = Ask(good ? "告白成功" : "情侣", Lines(words), "确定", null),
            };
            pair.Letter = offer => card = Ask("情书内容", Lines(MyRoomCouple.Asked(offer)), "接受告白", () => pair.Answer(offer, true), "拒绝告白", () => pair.Answer(offer, false), false, 460);
            pair.Write = (riders, chosen) => card = WriteLetter(pair, riders, chosen);
            return pair;
        }

        RectTransform WriteLetter(MyRoomCouple pair, CoupleRider[] riders, CoupleRider chosen)
        {
            var card = Window("使用情书", Over(shade, shade, false), new Vector2(960, 640));
            var words = Field(card, TopLeft, new Vector2(40, -300), new Vector2(880, 190), "输入情书的内容", limit: 100);
            words.lineType = InputField.LineType.MultiLineNewline;
            words.textComponent.alignment = TextAnchor.UpperLeft;
            var choice = At("Riders", card, TopLeft, new Vector2(0, -90), new Vector2(960, 190));
            void Choices()
            {
                foreach (Transform old in choice) UnityEngine.Object.Destroy(old.gameObject);
                Label("请选择情书赠送的对象", choice, TopLeft, new Vector2(40, 0), new Vector2(600, 44), 26, TextAnchor.MiddleLeft, Dim);
                for (int i = 0; i < riders.Length; i++) { var one = riders[i]; Chip(choice, one.nickname, 40 + i % 4 * 222, -50 - i / 4 * 70, one == chosen, () => { chosen = one; Choices(); }, 212); }
            }
            Choices();
            bool busy = false;
            Push(card, "爱的告白", BottomRight, new Vector2(-60, 30), new Vector2(310, 88), Look.Main, 36, async () =>
            {
                if (busy) return;
                busy = true;
                await pair.Send(chosen, words.text.Trim(), () => card);
                busy = false;
            });
            Push(card, "取消", BottomLeft, new Vector2(60, 30), new Vector2(310, 88), Look.Second, 36, Close);
            return card;
        }

        // ---- 管理

        void ShowHouseSettings(MyRoomSettings set, string word = null, string etcWord = null)
        {
            Begin("管理", ShowHouse);
            float wide = Mathf.Min(760, (page.rect.width - 2 * Left - 24) / 2);
            InputField first = null, second = null;
            void Again() => ShowHouseSettings(set, first.text, second.text);
            RectTransform Part(string title, bool right) => Menus.Sheet(page, title, right ? TopRight : TopLeft, new Vector2(right ? -Left : Left, -110), new Vector2(wide, 620));
            void Caption(RectTransform on, string text, float y) => Label(text, on, TopLeft, new Vector2(30, y), new Vector2(wide - 60, 44), 25, TextAnchor.MiddleLeft, Dim).Fitted();

            var open = Part("开放设置", false);
            InputField Locked(string title, float y, bool on, Action turn, string given)
            {
                Caption(open, title, y);
                Chip(open, on ? "加密" : "不加密", 30, y - 52, on, () => { turn(); Again(); }, 170);
                var field = Field(open, TopLeft, new Vector2(214, y - 48), new Vector2(wide - 244, 64), "密码", true, 12);
                field.text = given;
                field.gameObject.SetActive(on);
                return field;
            }
            first = Locked("小屋是否设置访问密码", -80, set.locked, () => set.locked = !set.locked, word ?? set.word);
            second = Locked("车库/徽章/图鉴/成就是否公开", -230, set.etcLocked, () => set.etcLocked = !set.etcLocked, etcWord ?? set.etcWord);
            Caption(open, "我的小屋聊天设置", -380);
            Chip(open, set.chat ? "允许聊天" : "不允许聊天", 30, -432, set.chat, () => { set.chat = !set.chat; Again(); }, 220);
            Label("关闭允许聊天选项，将无法输入聊天内容", open, TopLeft, new Vector2(30, -500), new Vector2(wide - 60, 40), 22, TextAnchor.MiddleLeft, Dim).Fitted();

            var room = Part("小屋设置", true);
            var names = set.karts.Select(one => one.name).ToArray();
            void Row(string title, float y, string now, Action pressed)
            {
                Caption(room, title, y);
                Push(room, now, TopLeft, new Vector2(30, y - 48), new Vector2(wide - 60, 64), Look.Second, 27, pressed);
            }
            Row("设置代表卡丁车 1", -70, set.chosen[0].name, () => Choose("设置代表卡丁车", names, Array.IndexOf(names, set.chosen[0].name), one => { set.Show(0, one); Again(); }));
            Row("设置代表卡丁车 2", -198, set.chosen[1].name, () => Choose("设置代表卡丁车", names, Array.IndexOf(names, set.chosen[1].name), one => { set.Show(1, one); Again(); }));
            Row("小屋环境设定", -326, MyRoomSettings.Places[set.place], () => Choose("小屋环境设定", MyRoomSettings.Places, set.place, one => { set.place = one; Again(); }));
            Row("设置音乐", -454, MyRoomSettings.Songs[set.song], () => Choose("设置音乐", MyRoomSettings.Songs, set.song, one => { set.song = one; Again(); }));
            Push(page, "确定", Bottom, new Vector2(0, 36), new Vector2(340, 88), Look.Main, 36, () =>
            {
                var changes = set.Changes(first.text, second.text);
                Run(async () => { Tell("正在保存…"); bool kept = await house.Keep(changes); Hush(); if (kept) ShowHouse(); else Tell(house.Status ?? "保存失败"); });
            });
        }

        /// <summary>One of many names in a window.</summary>
        void Choose(string title, string[] names, int chosen, Action<int> pick)
        {
            var card = Window(title, Over(shade, shade), new Vector2(Mathf.Min(1160, page.rect.width - 40), 760));
            Grid(names.Length, "", 90, 74, (chip, i) => Push(chip, names[i], Center, Vector2.zero, chip.sizeDelta, i == chosen ? Look.Main : Look.Second, 25, () => { Close(); pick(i); }), 24, 330, card, 16);
        }

        // ---- 徽章

        async Awaitable OpenEmblems()
        {
            var list = await house.Look(server.Emblems);
            if (list != null && HouseShown) ShowEmblems(list, list.main.ToArray());
        }

        void ShowEmblems(EmblemList list, int[] main)
        {
            Begin(list.owner ? "我的徽章" : list.nickname + " 的徽章", ShowHouse);
            void Turn() => Again(() => ShowEmblems(list, main));
            string Called(int id) => MyRoomBook.Emblems.TryGetValue(id, out var info) ? info.name : id.ToString();
            Label(list.owner ? "要使用的代表徽章" : "代表徽章", page, TopLeft, new Vector2(Left, -104), new Vector2(260, 44), 28, TextAnchor.MiddleLeft, Color.white);
            for (int i = 0; i < 2; i++)
            {
                int slot = i;
                var place = At("Main", page, TopLeft, new Vector2(Left + 270 + i * 124, -98), new Vector2(112, 112));
                var ground = Framed(place, Pale, new Color(0.3f, 0.46f, 0.86f), new Color(0.17f, 0.24f, 0.55f), 8).GetComponent<Slant>();
                if (main[i] == 0) continue;
                Sign(place, Center, Vector2.zero, new Vector2(84, 84), "e-" + main[i]);
                if (list.owner) Clickable(ground, () => { if (slot == 0) main[0] = main[1]; main[1] = 0; Turn(); });
            }
            Label($"拥有徽章数量 ： {list.emblems.Length}个", page, TopLeft, new Vector2(Left, -150), new Vector2(260, 40), 24, TextAnchor.MiddleLeft, Soft).Fitted();
            Grid(list.emblems.Length, "还没有徽章", 226, 200, (card, i) =>
            {
                int id = list.emblems[i].id;
                Body(card, Pale, new Color(0.26f, 0.5f, 0.95f));
                Label(Called(id), card, new Vector2(0.5f, 1), new Vector2(0, -3), new Vector2(card.sizeDelta.x - 18, 40), 24, TextAnchor.MiddleCenter, Color.white).Fitted();
                Sign(card, Center, new Vector2(0, -18), new Vector2(102, 102), "e-" + id);
                if (main.Contains(id)) Tag(card, "代表");
                Clickable(card.GetComponent<Slant>(), () =>
                {
                    int free = Array.IndexOf(main, 0);
                    string words = MyRoomBook.Emblems.TryGetValue(id, out var info) ? info.desc : "";
                    bool offers = list.owner && !main.Contains(id);
                    Ask(Called(id), words, offers ? "设为代表" : "确定", () => { if (!offers) return; if (free < 0) { Tell("没有多余的徽章槽。"); return; } main[free] = id; Turn(); }, offers ? "取消" : null);
                });
            }, Left);
            if (!list.owner) return;
            Push(page, "确定", TopRight, new Vector2(-24, -110), new Vector2(220, 80), main.SequenceEqual(list.main) ? Look.Off : Look.Main, 32, () =>
            {
                if (!main.SequenceEqual(list.main)) Run(async () => { var kept = await server.ChooseEmblems(main[0], main[1]); ShowEmblems(kept, kept.main.ToArray()); Tell("修改成功"); });
            });
        }
    }

    /// <summary>The names over the heads in the room, and what is said.</summary>
    sealed class RoomHeads : MonoBehaviour
    {
        sealed class Head { public RectTransform at, balloon; public Text name, words; }
        readonly List<Head> heads = new();

        public static RoomHeads On(RectTransform view) => Stretch("Heads", view).gameObject.AddComponent<RoomHeads>();

        public void Place(MyRoomVisit house) => Place(house.Scene.Heads().Select(head => { var (name, words) = house.Label(head.id); return (name, words, head.at, false); }));

        public void Place(IEnumerable<(string name, string words, Vector2 at, bool phone)> places)
        {
            int used = 0;
            foreach (var (name, said, at, phone) in places)
            {
                string words = said;
                if (name == null) continue;
                if (used == heads.Count) heads.Add(New());
                var head = heads[used++];
                head.at.gameObject.SetActive(true);
                head.at.anchorMin = head.at.anchorMax = new Vector2(at.x, 1 - at.y);
                if (head.name.text != name) head.name.text = name;
                PhoneMark.Stand(head.name, phone);
                if (head.balloon.gameObject.activeSelf != (words != null)) head.balloon.gameObject.SetActive(words != null);
                if (words == null) continue;
                words = RoomModes.Wrapped(words);
                if (head.words.text == words) continue;
                head.words.text = words;
                head.balloon.sizeDelta = new Vector2(Mathf.Max(120, head.words.preferredWidth + 36), 24 + (words.Count(letter => letter == '\n') + 1) * 28);
            }
            for (; used < heads.Count; used++) heads[used].at.gameObject.SetActive(false);
        }

        Head New()
        {
            var at = At("Head", transform, Center, Vector2.zero, Vector2.zero);
            var balloon = At("Balloon", at, Bottom, new Vector2(0, 46), new Vector2(120, 50));
            Round(balloon, new Color(1, 1, 1, 0.95f), new Color(1, 1, 1, 0.95f), 10);
            var words = Label("", balloon, Center, Vector2.zero, Vector2.zero, 23, TextAnchor.MiddleCenter, Ink);
            words.fontStyle = FontStyle.Normal;
            var name = Label("", at, Bottom, new Vector2(0, 8), new Vector2(300, 34), 24, TextAnchor.MiddleCenter, Color.white).Outlined(new Color(0.2f, 0.37f, 0.5f), 2);
            words.supportRichText = name.supportRichText = false;
            return new Head { at = at, balloon = balloon, name = name, words = words };
        }
    }

    /// <summary>A round stick that lies where it is; it tells -1 to 1 both ways.</summary>
    sealed class RoomStick : MonoBehaviour, IPointerDownHandler, IDragHandler, IPointerUpHandler
    {
        const float Reach = 90;
        RectTransform knob;
        Action<Vector2> to;

        public static void On(RectTransform page, Vector2 at, Action<Vector2> to)
        {
            var ground = At("Stick", page, BottomLeft, at, new Vector2(250, 250));
            Round(ground, new Color(0.05f, 0.09f, 0.22f, 0.4f), new Color(0.05f, 0.09f, 0.22f, 0.4f), 125).raycastTarget = true;
            var stick = ground.gameObject.AddComponent<RoomStick>();
            stick.to = to;
            stick.knob = At("Knob", ground, Center, Vector2.zero, new Vector2(110, 110));
            Round(stick.knob, new Color(1, 1, 1, 0.75f), new Color(0.6f, 0.8f, 1, 0.75f), 55);
        }

        public void OnPointerDown(PointerEventData press) => Lead(press);
        public void OnDrag(PointerEventData press) => Lead(press);
        public void OnPointerUp(PointerEventData press) => Set(Vector2.zero);
        void OnDisable() => Set(Vector2.zero);

        void Lead(PointerEventData press)
        {
            RectTransformUtility.ScreenPointToLocalPointInRectangle((RectTransform)transform, press.position, press.pressEventCamera, out var at);
            Set(Vector2.ClampMagnitude((at - ((RectTransform)transform).rect.center) / Reach, 1));
        }

        void Set(Vector2 lean) { if (knob) knob.anchoredPosition = lean * Reach; to(lean); }
    }

    /// <summary>Two fingers on the room bring it nearer; `by` takes pixels of a wheel.</summary>
    sealed class RoomPinch : MonoBehaviour, IPointerDownHandler, IDragHandler, IPointerUpHandler, IScrollHandler
    {
        public Action<float> by;
        readonly Dictionary<int, Vector2> fingers = new();

        float Apart() { var two = fingers.Values.Take(2).ToArray(); return Mathf.Max(1, (two[0] - two[1]).magnitude); }
        public void OnPointerDown(PointerEventData press) => fingers[press.pointerId] = press.position;
        public void OnPointerUp(PointerEventData press) => fingers.Remove(press.pointerId);
        public void OnScroll(PointerEventData press) => by(-press.scrollDelta.y * 100);
        public void OnDrag(PointerEventData press)
        {
            if (!fingers.ContainsKey(press.pointerId)) return;
            float before = fingers.Count > 1 ? Apart() : 0;
            fingers[press.pointerId] = press.position;
            if (before > 0) by(Mathf.Log(before / Apart()) * 1000);
        }
    }
}
