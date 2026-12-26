using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>小屋 on a computer: the room under the menus of the original (my-room-view.ts, my-room-hud.ts, my-room-labels.ts, ready-house.ts).</summary>
    sealed partial class DesktopPages
    {
        House house;
        /// <summary>What had the focus when it was opened, and has it again afterwards.</summary>
        string houseFrom;

        /// <summary>Opens 小屋, or that of somebody else. It lies over the page from which it was opened.</summary>
        private protected override void OpenHouse(string visit = null)
        {
            if (multi) return;
            if (house != null) { house.Visit(visit); return; }
            if (NeedsStarter()) return;
            string from = onPage.name;
            Run(async () =>
            {
                await server.LoadCatalog();
                await server.LoadOwned();
                if (house != null || multi) return;
                houseFrom = from;
                house = new House(this, visit);
                home();
            });
        }

        /// <summary>Leaves it, if it is open, for the ready page.</summary>
        void CloseHouse()
        {
            if (house == null) return;
            house.Leave();
            house = null;
            onPage.name = houseFrom;
            view = "ready";  // the web lays the room over that page, whichever it was opened from
            home();
        }

        sealed partial class House
        {
            /// <summary>The names over the heads are laid out for a picture as high as the window; the room leaves the bar free.</summary>
            const float High = 834, Names = High / 900;

            static readonly HashSet<string> ours = new() { "garageOpen", "myCareerOpen", "myEmblemOpen", "roomAdminOpen", "findRiderOpen", "randomVisitOpen", "itemDictionary", "expeditionOpen" };
            static readonly HashSet<string> visitors = new() { "garageOpen", "careerOpen", "emblemOpen", "findRiderOpen", "randomVisitOpen", "itemDictionaryVisit" };
            static readonly HashSet<string> never = new() { "render", "ScreenUI", "newItem", "userListButton", "info", "chatHistoryBar" };

            readonly DesktopPages of;
            readonly WebWindows windows = WebWindows.Of("myroom");
            readonly Outfit worn;
            readonly MyRoomVisit visit;
            readonly CoupleWindows couple;
            Easel menu, names;
            WebField talk;
            RectTransform page, banner;
            string told;
            bool open = true;
            int typed = -9;

            Server server => of.server;

            public House(DesktopPages of, string who)
            {
                (this.of, worn, couple) = (of, of.Outfit, new CoupleWindows(of, () => of.house == this));
                visit = new MyRoomVisit(server, () => of.Outfit, who)
                {
                    Changed = Fresh, Password = AskPassword, Couple = (news, rider) => couple.Take(news, rider),
                    Notice = async (title, words) => { of.Spare(); await of.Message(title, words); },
                };
                visit.Scene.Free = () => Here && !of.dialog && !of.menu && !Typing && !DesktopPages.Writing;
                visit.Scene.Shown = () => { if (names) names.Now(); };
            }

            bool Here => page && page == of.page && page.gameObject.activeInHierarchy;
            bool Typing => talk && talk.isFocused;

            public void Leave() => visit.Leave();
            /// <summary>The bar's 小屋: home from somebody else's room.</summary>
            public bool GoHome() { if (!visit.Visiting) return false; visit.GoHome(); return true; }
            public async void Visit(string who) { if (who != null) await visit.Enter(who); }

            public void Show()
            {
                if (!of.Outfit.Equals(worn))
                {
                    // Dressed anew one comes in again, as on the web.
                    visit.Leave();
                    of.house = new House(of, null);
                    of.house.Show();
                    return;
                }
                page = of.Open(() => { if (!visit.Busy && Time.frameCount - typed > 1) of.CloseHouse(); }, backdrop: false);
                Stage(page, true);
                page.gameObject.AddComponent<Ticking>().tick = Tick;
                if (of.toast) of.toast.SetAsLastSibling();
                Fresh();
            }

            /// <summary>The room with its menus on a page; behind a window over it they are only a picture.</summary>
            public void Stage(RectTransform on, bool alive)
            {
                WebUi.Fill(on, 0, 0, 1600, High, MyRoomScene.Behind);
                var room = WebUi.Box("Room", on, 0, 0, 1600, High).gameObject.AddComponent<RawImage>();
                room.raycastTarget = alive;
                visit.Scene.Picture = room;
                if (alive) room.gameObject.AddComponent<Rolled>().by = visit.Scene.Zoom;
                names = Easel.On(on, "Names", DrawNames, false, 0, 0, 1600 / Names, 900);
                names.from = windows;
                names.transform.localScale = new Vector3(Names, Names, 1);
                menu = Easel.On(on, "Menu", DrawMenu);
                menu.from = windows;
                menu.rolled = (_, pixels) => visit.Scene.Zoom(pixels);
                (talk, banner, told) = (null, null, null);
                if (!alive) { menu.gameObject.AddComponent<CanvasGroup>().blocksRaycasts = false; menu.Now(); return; }
                (talk = WebUi.Type(on, "小屋聊天", 66, 789, 326, 28, 14, 0xffffff, limit: 60)).stays = true;
                talk.onSubmit.AddListener(text => { talk.text = ""; Quiet(); visit.Talk(text); });
                talk.onValueChanged.AddListener(_ => menu.Again());
                menu.Now();
            }

            void Quiet() { talk.DeactivateInputField(); if (EventSystem.current) EventSystem.current.SetSelectedGameObject(null); menu.Again(); }

            void Fresh()
            {
                if (menu) menu.Again();
                if (!Here) return;
                Heard.Of(of.tray.Find(one => one.name == "小屋"), true, visit.Visiting);  // leaving one's own room is silent
                if (told == visit.Status) return;
                told = visit.Status;
                if (banner) UnityEngine.Object.Destroy(banner.gameObject);
                if (told == null) return;
                banner = WebUi.Draw(page, "ui/shop-banner", 476, 210, 648, 70).rectTransform;
                var words = WebUi.Say(banner, told, 24, 28, 620, 24, 18, 0xffffff, TextAnchor.MiddleCenter);
                (words.rectTransform.anchoredPosition, words.rectTransform.sizeDelta) = (new Vector2(14, -23), new Vector2(620, 24));
                var edge = words.gameObject.AddComponent<Lettering>();
                (edge.edge, edge.width) = (new Color(0, 0, 0, 0.8f), 1.5f);
                banner.Sharpen();
            }

            void Tick()
            {
                if (!talk || Keyboard.current is not { } keys) return;
                bool may = visit.MayTalk;
                if (talk.interactable != may) talk.interactable = may;
                if (Typing)
                {
                    if (Time.frameCount - typed > 1) menu.Again();
                    typed = Time.frameCount;
                    if (keys.escapeKey.wasPressedThisFrame) { talk.text = ""; Quiet(); }
                    return;
                }
                if (typed > 0 && Time.frameCount - typed == 1) { menu.Again(); return; }
                if (of.dialog || of.menu || DesktopPages.Writing || visit.Busy || !may || !(keys.enterKey.wasPressedThisFrame || keys.numpadEnterKey.wasPressedThisFrame)) return;
                open = true;
                talk.ActivateInputField();
                menu.Again();
            }

            // ---- the menus

            void DrawMenu(Easel b)
            {
                var riders = visit.Riders;
                bool visiting = visit.Visiting;
                MyRoomGuest card = null;
                b.Tree(windows["hud"], new Easel.Hooks
                {
                    centred = true,
                    visible = (name, node) =>
                    {
                        if (never.Contains(name) || node.kind == "ToolTipWindow") return false;
                        if (name.StartsWith("riderCard")) return (card = riders.ElementAtOrDefault(name[9] - '0')) != null;
                        bool empty = !talk || talk.text == "";
                        return name switch
                        {
                            "menuGroupOwner" => !visiting, "menuGroupVisiter" => visiting, "kick" => card is { slot: > 0 } && !visiting, "chatHistory" or "hideChat" => open, "openChat" => !open,
                            "focusLine" => Typing, "chatHelp1" => !Typing && empty, "chatHelp2" => Typing && empty, _ => null,
                        };
                    },
                    label = name => name switch { "riderList" => visit.Owner + "的小屋", "riderCount" => $"目前有{riders.Length}名车手在小屋中", "rid" => card.name, _ => null },
                    draw = (name, _, at) =>
                    {
                        if (name == "glove") b.Draw(MyRoomBook.Sign("g-" + card.glove), at.x, at.y, at.width, at.height);
                        if (name == "chatHistoryRgn") DrawTalk(b, at);
                        return name is "glove" or "chatHistoryRgn";
                    },
                    button = name =>
                    {
                        if (name.StartsWith("riderCard")) { string id = card.id; return visit.Ours(id) ? null : (() => couple.Take(null, id), false, false, "≡" + card.name); }
                        if (name == "kick") { string id = card.id; return (() => visit.Kick(id), false, false, null); }
                        if (name is "hideChat" or "openChat") return (() => { open = !open; menu.Again(); }, false, false, null);
                        return name.EndsWith("Open") || name.StartsWith("itemDictionary") ? (() => Press(name), !(visiting ? visitors : ours).Contains(name), false, null) : null;
                    },
                });
            }

            void DrawTalk(Easel b, Rect at)
            {
                const int px = 14, line = 22;
                float wide = at.width - 16;
                var rows = new List<string>();
                foreach (string whole in visit.Lines.Skip(visit.Lines.Count - 6))
                {
                    string row = "";
                    foreach (char letter in whole)
                    {
                        if (row != "" && b.Wide(row + letter, px) + 2 * (row.Length + 1) > wide) { rows.Add(row); row = letter == ' ' ? "" : letter.ToString(); }
                        else row += letter;
                    }
                    rows.Add(row);
                }
                rows = rows.Skip(rows.Count - (int)((at.height - 4) / line)).ToList();
                for (int i = 0; i < rows.Count; i++) b.Say(rows[i], at.x + 8, at.yMax - (rows.Count - i) * line - 4 + px * 0.056f, wide, line, px, 0xffffff, -1, 0, 0.55f, 1, 2);
            }

            void DrawNames(Easel b)
            {
                foreach (var (id, head) in visit.Scene.Heads())
                {
                    var (name, words) = visit.Label(id);
                    if (name == null) continue;
                    float x = head.x * 1600 / Names, y = head.y * 900;
                    b.Say(name, x - 100, y - 30 + 0.9f, 200, 22, 16, 0x345f80, 0, 0xffffff, 1.1f, 1, 4);
                    if (words == null) continue;
                    string[] lines = RoomModes.Wrapped(words).Split('\n');
                    float high = 9 + 23 + lines.Length * 19 + 10, top = y - 32 - high;
                    b.Live(windows.Balloon(140, (int)high), x - 20, top, 140, high);
                    for (int i = 0; i < lines.Length; i++) b.Say(lines[i], x - 10, top + 14 + i * 19 - 1, 200, 19, 14, 0);
                }
            }

            void Press(string name)
            {
                switch (name)
                {
                    case "garageOpen": if (!visit.Busy) of.OpenInventory(); break;
                    case "roomAdminOpen": visit.With(Admin); break;
                    case "myCareerOpen" or "careerOpen": visit.With(Career); break;
                    case "myEmblemOpen" or "emblemOpen": visit.With(Emblems); break;
                    case "itemDictionary" or "itemDictionaryVisit": visit.With(Dictionary); break;
                    case "expeditionOpen": visit.With(Expedition); break;
                    case "findRiderOpen": visit.With(Find); break;
                    case "randomVisitOpen": visit.With(async () => await visit.Enter(random: true)); break;
                }
            }

#if DEVELOPMENT_BUILD || UNITY_EDITOR
            internal MyRoomVisit DevVisit => visit;
#endif
        }
    }
}
