using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.InputSystem;

namespace KartClient
{
    /// <summary>
    /// The windows of the season (client/src/season): 跑跑通行证, 繁荣兑换所, 合成, 签到任务, 回归任务, 在线有礼, 天降财神 and 像素娃娃机. They come over
    /// the page that is open, drawn out of the original's own descriptions (tools/season.py); each page is a class of its own.
    /// </summary>
    sealed partial class DesktopPages
    {
        static readonly Dictionary<string, string> sections = new()
        {
            ["season"] = "任务", ["pass"] = "跑跑通行证", ["exchange"] = "繁荣兑换所", ["mix"] = "合成", ["attendance"] = "签到任务", ["return"] = "回归任务", ["online"] = "在线有礼", ["jackpot"] = "天降财神", ["pixel"] = "像素娃娃机",
        };
        SeasonHall hall;

        /// <summary>Opens one of the windows by the name that the web client gives it; one that only other pages have is told to be closed.</summary>
        void OpenSeason(string section)
        {
            if (section is "promise" or "wish" or "wishReady") section = "return";
            if (section == "season") OpenQuests();
            else if (section == "battle") OpenBattle();
            else if (section is "treasureHunt" or "gacha" or "bingo") OpenLottery(section);
            else if (sections.ContainsKey(section)) Run(async () => { if (hall is { Closed: false }) return; hall = new SeasonHall(this); await hall.Open(section); });
        }

        /// <summary>Where a wish of 回归任务 is fulfilled.</summary>
        void FollowWish(string page, string at)
        {
            switch (page)
            {
                case "competitive": LeaveRooms(OpenContest); break;
                case "ranked": LeaveRooms(() => { Go("ready"); OpenRanking(); }); break;
                case "practice": LeaveRooms(() => Go("ready")); break;
                case "story": LeaveRooms(() => OpenStory(at == null ? null : int.Parse(at))); break;
                case "license": LeaveRooms(() => OpenSchool(at == null ? null : int.Parse(at))); break;
                case "friends": ToggleFriends(); break;
                case "club": OpenClub(); break;
                case "house": OpenHouse(); break;
                case "garage": Change(() => OpenGarage(at)); break;
                case "multiplayer": OpenRooms(at); break;
                case "battle": OpenBattle(); break;
            }
        }

        /// <summary>One page of the season; its methods have the names of the web client's (window.ts).</summary>
        abstract class SeasonPage
        {
            public SeasonHall hall;
            protected SeasonDesk Desk => hall.desk;
            protected SeasonState State => hall.desk.State;
            protected SeasonCatalog Book => hall.desk.Book;
            protected bool Busy => hall.desk.Busy;
            protected long Now => hall.desk.Now;
            public virtual void Begin() { }
            public abstract void Paint(SeasonHall u);
            public virtual void Leave() => hall.Close();
            public virtual void Key(Keyboard keys) { }
            public virtual void Turn(int step, Vector2 at) { }
            /// <summary>Once a second.</summary>
            public virtual void Tick() { }
            public virtual void End() { }
        }

        /// <summary>What the windows of the season have in common: screen.ts and the drawing of original.ts.</summary>
        sealed class SeasonHall
        {
            readonly DesktopPages of;
            public readonly SeasonDesk desk;
            RectTransform window;
            Easel board;
            SeasonPage page;
            string section;
            public bool Closed { get; private set; }

            public SeasonHall(DesktopPages of)
            {
                this.of = of;
                desk = new SeasonDesk(of.server)
                {
                    changed = Again, paid = of.Renew, tell = words => { if (!Closed) of.Tell(words, 3.2f); }, ended = of.home,
                    ask = words => of.Asked(sections[section], words, "确定", "取消", 0.45f),
                };
            }

            static WebWindows Windows => WebWindows.Of("events");
            public Easel Board => board;
            public DesktopPages Of => of;
            public void Again() { if (board) board.Again(); }
            public void Tell(string words) => desk.tell(words);

            public async Awaitable Open(string which)
            {
                section = which;
                try { if (desk.View == null || which is "online" or "jackpot") await desk.Pulse(); }
                catch (ServerException refused) { Close(); if (refused.EndsLogin) throw; of.Tell(SeasonBook.Refusal(refused)); return; }
                if (Closed) return;
                page?.End();
                page = which switch { "pass" => new PassPage(), "exchange" => new ExchangePage(), "mix" => new MixPage(), "attendance" => new AttendPage(), "return" => new ReturnPage(), "online" => new OnlinePage(), "jackpot" => new JackpotPage(), _ => new PixelPage() };
                page.hall = this;
                if (!window)
                {
                    window = of.Raise(sections[which], Leave);
                    window.gameObject.AddComponent<Clockwork>().of = this;
                }
                if (board) UnityEngine.Object.DestroyImmediate(board.gameObject);
                window.name = sections[which];
                Heard.Of(window, false, true);
                board = Easel.On(window, "Window", Paint).Whole();
                board.from = Windows;
                board.wheel = (at, step) => page.Turn(step, at);
                page.Begin();
                board.Now();
            }

            public void Go(string which)
            {
                if (desk.Busy) return;
                if (which == "season") { Close(); of.OpenQuests(); }
                else if (which == "battle") { Close(); of.OpenBattle(); }
                else Quiet(Open(which));
            }

            public async void Quiet(Awaitable work)
            {
                try { await work; }
                catch (ServerException refused) { if (refused.EndsLogin) of.home(); else Tell(SeasonBook.Refusal(refused)); }
                catch (Exception error) { Debug.LogException(error); }
            }

            public void Do(string action, string key = null, int index = 0, string question = null, bool silent = false, Action<SeasonReceipt> done = null, JObject more = null) => Quiet(Done(action, key, index, question, silent, done, more));

            async Awaitable Done(string action, string key, int index, string question, bool silent, Action<SeasonReceipt> done, JObject more)
            {
                if (await desk.Do(SeasonDesk.Action(action, key, index, more), question, silent) is { } receipt && !Closed) { done?.Invoke(receipt); Again(); }
            }

            void Leave() { if (!desk.Busy) page.Leave(); }

            public void Close()
            {
                if (Closed) return;
                Closed = desk.closed = true;
                page?.End();
                of.Lower(window, true);
                of.Quietly(of.LookAfter);
            }

            /// <summary>Leads out of the window to where a wish is fulfilled.</summary>
            public void Follow(SeasonTask wish)
            {
                if (desk.Busy || SeasonBook.Way(wish) is not { } way) return;
                Close();
                of.FollowWish(way.page, way.at);
            }

            sealed class Clockwork : MonoBehaviour
            {
                public SeasonHall of;
                float next;
                Vector2 last;
                void Update()
                {
                    if (!of.board) return;
                    var now = of.board.Mouse;
                    if (now != last) of.board.Again();
                    last = now;
                    if (Keyboard.current is { } keys && of.of.stack.LastOrDefault() == transform && !of.desk.Busy) of.page.Key(keys);
                    if (Time.unscaledTime < next || of.desk.Busy) return;
                    next = Time.unscaledTime + 1;
                    of.page.Tick();
                    if (of.section is "online" or "jackpot" && of.desk.Due) of.Quiet(of.desk.Pulse());
                }
            }

            // ---- what a page is drawn with

            string note;
            /// <summary>Where the mouse is.</summary>
            public Vector2 Mouse { get; private set; }
            Dictionary<string, float> playing = new(), played = new();
            bool moves;

            void Paint(Easel b)
            {
                board = b;
                (note, moves) = (null, false);
                Mouse = b.Mouse;
                (played, playing) = (playing, new());
                page.Paint(this);
                b.beat = moves ? 0.033f : 0;
                if (string.IsNullOrEmpty(note)) return;
                var lines = b.Lines(note, 14, 340);
                float width = Mathf.Ceil(lines.Max(line => b.Wide(line, 14))) + 24, height = 18 + lines.Count * 20, x = Mathf.Min(1595 - width, Mouse.x + 14), y = Mathf.Min(895 - height, Mouse.y + 16);
                b.Frame("DefaultTooltip", 0, x, y, width, height);
                b.Rich(string.Join("|", lines), x + 12, y, width - 24, height, 14, 0xffffff, -1, true);
            }

            /// <summary>One of the original's sentences; "" if there is none of that name.</summary>
            public string Word(string tree, string key) => Windows.Word(tree, key) is { } word && word != key ? word : "";
            public WebNode Tree(string tree) => Windows[tree];
            public WebNode Named(string tree, string name) => WebWindows.Find(Windows[tree], name);

            /// <summary>One of the original's windows, or a part of it; (x, y) is where the corner of its page goes.</summary>
            public void Draw(string tree, Easel.Hooks hooks, float x = 0, float y = 0, WebNode part = null)
            {
                var (own, press, look) = (hooks.draw, hooks.button, hooks.picture);
                hooks.plain = hooks.loose = true;
                hooks.draw = (name, node, at) =>
                {
                    if (own?.Invoke(name, node, at) == true) return true;
                    string given = node.kind is "CharPanel" or "Label" ? hooks.label?.Invoke(name) : null;
                    if (node.kind == "Play1SPanel") Film(tree, name, at);
                    else if (node.kind == "CharPanel") { if (!string.IsNullOrEmpty(given)) board.Digits(node, given, at); }
                    else if (node.kind == "Label" && node.wrap && at.height > 30 && (given ?? node.text) is { Length: > 0 } words && !words.Contains("[color:")) Write(node, words, at, true);
                    else return false;
                    return true;
                };
                if (look != null) hooks.picture = name => look(name) is { } picture ? Garage.Spelled(picture) : null;
                hooks.button = name => name == "captionClose" ? (Leave, desk.Busy, false, "关闭") : press?.Invoke(name);
                board.Tree(part ?? Windows[tree], hooks, x, y);
            }

            /// <summary>Words as a control has them, on another place or broken into lines there.</summary>
            public void Write(WebNode node, string words, Rect at, bool wrap = false) => board.Words(node, wrap ? string.Join("|", board.Lines(words, node.size ?? 14, at.width)) : words, at);
            public void Rich(string words, Rect at, int px, int color, int align, bool middle = true) => board.Rich(words, at.x, at.y, at.width, at.height, px, color, align, middle);
            public void Art(string name, Rect at) => board.Art(Garage.Spelled(name), at.x, at.y, at.width, at.height);
            public Texture2D Look(string name) => Windows.Art(Garage.Spelled(name));
            /// <summary>Figures out of another picture than the control's own.</summary>
            public void Figures(WebNode node, string picture, string words, Rect at)
            {
                string own = node.picture;
                node.picture = Garage.Spelled(picture);
                board.Digits(node, words, at);
                node.picture = own;
            }

            /// <summary>The part of a picture that lies in a place of the page.</summary>
            public void Cut(string name, Rect at, Rect within)
            {
                if (Look(name) is not { } picture) return;
                float left = Mathf.Max(at.x, within.x), top = Mathf.Max(at.y, within.y), right = Mathf.Min(at.xMax, within.xMax), bottom = Mathf.Min(at.yMax, within.yMax);
                if (right <= left || bottom <= top) return;
                float wide = picture.width / at.width, high = picture.height / at.height;
                board.Art(Garage.Spelled(name), left, top, right - left, bottom - top, new Rect((left - at.x) * wide, (top - at.y) * high, (right - left) * wide, (bottom - top) * high));
            }

            /// <summary>What lies below is there only to be seen from now on.</summary>
            public void Modal()
            {
                board.Press("Beside", 0, 0, 1600, 900, null);
                note = null;
            }

            public void Note(Rect at, string words) { if (at.Contains(Mouse)) note = words; }

            /// <summary>The picture of a reward (item-icons.ts) and what the mouse is told on it.</summary>
            public void Item(SeasonGoods one, Rect at, string words = null)
            {
                if (one == null) return;
                string own = one.category == 34 ? one.itemId switch { 883 or 884 => "newgacha_goodsicon_1", 834 => "newgacha_goodsicon_2", _ => null } : null;
                if (own != null) board.Fit(Look(own), at.x, at.y, at.width, at.height, 1.8f);
                else if (one.category == 77) board.Fit(Garage.Art(Garage.Spelled("parts:partsTailLamp12_" + one.itemId)), at.x, at.y, at.width, at.height, 1.8f);
                else board.Thing(one.category, one.itemId, at.x, at.y, at.width, at.height, 1, Mathf.Min(at.width, at.height, 450));
                Note(at, words ?? new[] { one }.Told());
            }

            /// <summary>The bar beside a list; `most` is the last place that it goes to.</summary>
            public void Bar(Rect at, int value, int most, int rows, Action<int> go, string style = "Default")
            {
                if (most <= 0) return;
                board.Frame(style + "VerticalScrollArea", 0, at.x, at.y, at.width, at.height);
                float height = Mathf.Max(16, Mathf.Floor(at.height * rows / (rows + most)));
                board.Frame(style + "VerticalScrollButton", board.StateOf("滚动"), at.x, at.y + Mathf.Floor(value * (at.height - height) / most), at.width, height);
                var zone = board.Press("滚动", at.x, at.y, at.width, at.height, null);
                Heard.Of(zone, false, false);
                zone.drag = mouse => go(Mathf.Clamp(Mathf.RoundToInt((mouse.y - at.y - height / 2) * most / (at.height - height)), 0, most));
            }

            /// <summary>One of the original's scenes, from the moment on in which it was first shown.</summary>
            void Film(string tree, string name, Rect at)
            {
                string which = (tree, name) switch { ("passUp", _) => "up", ("passReward", _) => "paper", (_, "now") => "now", ("passSlot0", "effect") => "ready0", (_, "effect") => "ready3", _ => null };
                if (which == null || !SeasonFilms.All.TryGetValue(which, out var film)) return;
                string key = tree + "/" + name;
                float since = playing[key] = playing.TryGetValue(key, out float now) ? now : played.TryGetValue(key, out float then) ? then : Time.unscaledTime;
                int moment = (int)((Time.unscaledTime - since) * 1000 / film.step);
                if (film.loops || moment < film.frames) moves = true;
                moment = film.loops ? moment % film.frames : Mathf.Min(moment, film.frames - 1);
                float wide = film.cell[0], high = film.cell[1];
                board.Art("film-" + which, at.x + film.at[0], at.y + film.at[1], film.at[2], film.at[3], new Rect(moment % film.columns * (wide + 2) + 1, moment / film.columns * (high + 2) + 1, wide, high));
            }

            public void Moving() => moves = true;

            // ---- the player's driver and kart, with something put on

            KartStage stage;
            bool dressed;

            public void Rider(Rect at)
            {
                if (!stage)
                {
                    // The camera of the web client's shop. It sees the same width in a place of any shape.
                    float half = 0.17698f * at.height / at.width;
                    stage = KartStage.Show(board.transform, at.x, at.y, at.width, at.height, 28.65f, 18.33f, 24.74f * half, 1.3f, true, 2 * Mathf.Rad2Deg * Mathf.Atan(half));
                    stage.Loosen();
                    stage.GetComponent<UnityEngine.UI.RawImage>().raycastTarget = false;
                }
                board.Over(stage.transform);
            }

            public void Wear(SeasonGoods one)
            {
                Outfit? next = one == null || one.category == Server.KartSlot && Content.Kart(one.itemId) == null || one.category == 1 && Content.Rider(one.itemId, 0) == null ? null : ((Outfit?)of.trial ?? of.Outfit).With(one.category, one.itemId);
                if (one != null && next == null || next == null && !dressed) return;
                (of.trial, dressed) = (next, next != null);
                of.Redress();
            }

            public void Undress() { if (dressed) Wear(null); }
        }

        static class SeasonFilms
        {
#pragma warning disable 0649
            public sealed class Film { public float[] at; public int step, frames, columns; public int[] cell; public bool loops; }
#pragma warning restore 0649
            static Dictionary<string, Film> all;
            public static Dictionary<string, Film> All => all ??= Newtonsoft.Json.JsonConvert.DeserializeObject<Dictionary<string, Film>>(System.IO.File.ReadAllText(System.IO.Path.Combine(WebUi.Folder, "events", "films.json")));
        }
    }
}
