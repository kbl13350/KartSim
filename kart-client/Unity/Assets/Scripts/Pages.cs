using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>Choosing the track, and the garage where kart, driver and colours are put on.</summary>
    public partial class OnlinePages
    {
        static readonly (int id, string name)[] trackKinds = { (0, "全部"), (1, "竞速"), (2, "道具"), (3, "反向") };

        private protected string theme = "", trackSearch = "";  // "" for all themes, "favorite" for the starred ones
        private protected int trackKind;

        /// <summary>The driver who is being made on the phone's page.</summary>
        Outfit? making;

        /// <summary>What the driver races with and looks like.</summary>
        public virtual Outfit Outfit => making ?? trial ?? Dressed;
        private protected Outfit Dressed => server.LoggedIn ? new Outfit(Worn(Server.KartSlot), Worn(1) > 0 ? Worn(1) : 2, Worn(2), Worn(70), server.Seen)
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            : DevOutfit;
#else
            : default;
#endif
        public string Address => server.Address;
        /// <summary>What the garage has done to a kart of the player's, or null; without its number the one that is worn, or the first.</summary>
        internal Newtonsoft.Json.Linq.JToken Kept(int kart, int? serial = null) => server.LoggedIn && making == null ? server.Kept(kart, serial) : null;
        internal Awaitable<string[]> LevelUps(string raceId) => server.LevelUps(raceId);
        internal void RaceOver() => server.RaceOver();
        public string DriverName => server.Me?.account.nickname ?? "测试";
        public virtual void Notice(string text) => Tell(text);

        // ---- tracks

        private protected static bool IsKind(TrackEntry track, int kind) => kind switch { 1 => !track.item, 2 => track.item, 3 => track.reverse, _ => true };
        private protected static string Megabytes(PackEntry entry) => $"{Mathf.Max(0.1f, entry.bytes / 1048576f):0.0} MB";

        private protected virtual void OpenTracks()
        {
            theme = trackSearch = "";
            trackKind = 0;
            (forRoom, soloPart) = (false, "practice");
            ShowTracks();
        }

        private protected virtual void ShowTracks()
        {
            Begin("选择赛道", forRoom ? ShowRooms : home);
            var side = new List<(string id, string name)> { ("", "全部"), ("favorite", "★ 收藏") };
            if (forRoom) side.Insert(0, ("random", "随机"));
            side.AddRange(Content.Themes.Select(t => (t.id, t.title)));
            menus.Sidebar(side, trackSearch == "" ? theme : null, id => { theme = id; trackSearch = ""; ShowTracks(); });
            if (forRoom && theme == "random" && trackSearch == "") { ShowRandoms(); return; }
            bool items = forRoom && Room.Items;
            string game = forRoom ? Room.gameplay : "";
            Parts(trackKinds.Where(k => !items || k.id is 0 or 3).Select(k => (k.id.ToString(), k.name)).ToList(), trackKind.ToString(), id => { trackKind = int.Parse(id); ShowTracks(); });
            Find(trackSearch, text => { trackSearch = text; ShowTracks(); });
            var tracks = Content.Tracks.Where(track => IsKind(track, trackKind) && (!forRoom || RoomModes.Fits(game, track))
                && (trackSearch != "" ? Matches(track.title, trackSearch) : theme == "" || (theme == "favorite" ? server.IsFavorite(track) : track.theme == theme))).ToArray();
            Grid(tracks.Length, trackSearch != "" ? "没有找到这个名字" : theme == "favorite" ? "还没有收藏的赛道" : "这一类没有赛道", 166, 250, (card, i) =>
            {
                var track = tracks[i];
                bool chosen = track.id == (forRoom ? Room?.trackId : menus.Track);
                Clickable(Body(card, chosen ? Yellow : Pale, chosen ? new Color(0.98f, 0.6f, 0.1f) : track.item ? new Color(0.62f, 0.36f, 0.9f) : new Color(0.26f, 0.5f, 0.95f)), () => ShowTrack(track));
                var size = card.sizeDelta;
                Label(track.title, card, new Vector2(0.5f, 1), new Vector2(0, -3), new Vector2(size.x - 18, 40), 24, TextAnchor.MiddleCenter, Color.white).Fitted();
                ItemPicture.ShowCard(card, new Vector2(0.5f, 1), new Vector2(0, -46), new Vector2(size.x - 10, size.y - 90), track.card);
                Stars(card, BottomLeft, new Vector2(10, 5), 24, track.difficulty);
                int best = menus.Best(track.id);
                Label(best > 0 ? RaceHud.Exact(best) : "", card, BottomRight, new Vector2(-10, 3), new Vector2(130, 36), 23, TextAnchor.MiddleRight, Gold);
                if (track.reverse) Flag(card, "反向");
                if (server.IsFavorite(track)) Label("★", card, TopRight, new Vector2(-10, -46), new Vector2(40, 40), 32, TextAnchor.MiddleRight, Gold).Outlined(Ground, 2);
                if (Content.Here(track)) return;
                var away = At("Away", card, BottomRight, new Vector2(-8, 46), new Vector2(98, 28));
                Round(away, new Color(0.05f, 0.1f, 0.25f, 0.75f), new Color(0.05f, 0.1f, 0.25f, 0.75f), 6);
                Label("↓ " + Megabytes(track), away, Center, Vector2.zero, away.sizeDelta, 18, TextAnchor.MiddleCenter, Color.white);
            });
        }

        static void Stars(Transform parent, Vector2 corner, Vector2 position, int size, int difficulty) =>
            Label(new string('★', Mathf.Clamp(difficulty, 0, 6)), parent, corner, position, new Vector2(150, size * 1.3f), size, TextAnchor.MiddleLeft, new Color(1, 0.75f, 0.2f));

        void ShowTrack(TrackEntry track)
        {
            if (!forRoom) { soloFrom = null; ShowSolo(track); return; }
            var shade = new Color(0.04f, 0.07f, 0.18f, 0.78f);
            var card = Window(track.title, Over(shade, shade), new Vector2(1090, 560));
            var show = At("Show", card, TopLeft, new Vector2(28, -98), new Vector2(520, 400));
            Framed(show, Pale, new Color(0.35f, 0.58f, 0.98f), new Color(0.18f, 0.26f, 0.6f), 8);
            ItemPicture.ShowCard(show, Center, Vector2.zero, new Vector2(510, 390), track.card);
            int best = menus.Best(track.id);
            var lines = new[]
            {
                ("主题", Content.Themes.FirstOrDefault(t => t.id == track.theme)?.title ?? "其他"), ("类型", (track.item ? "道具赛道" : "竞速赛道") + (track.reverse ? "，反向" : "")),
                ("圈数", $"{track.laps} 圈"), ("最好成绩", best > 0 ? RaceHud.Exact(best) : "还没有"), ("资源", Content.Here(track) ? "已经在本机" : $"开始时下载 {Megabytes(track)}"),
            };
            for (int i = 0; i < lines.Length; i++)
            {
                Label(lines[i].Item1, card, TopLeft, new Vector2(586, -98 - i * 52), new Vector2(130, 50), 25, TextAnchor.MiddleLeft, new Color(0.4f, 0.47f, 0.68f));
                Label(lines[i].Item2, card, TopLeft, new Vector2(726, -98 - i * 52), new Vector2(336, 50), 28, TextAnchor.MiddleLeft, Ink).Fitted();
            }
            Label("难度", card, TopLeft, new Vector2(586, -358), new Vector2(130, 50), 25, TextAnchor.MiddleLeft, new Color(0.4f, 0.47f, 0.68f));
            Stars(card, TopLeft, new Vector2(726, -364), 30, track.difficulty);
            Push(card, "选择", BottomRight, new Vector2(-30, 26), new Vector2(266, 88), Look.Main, 38, () => { Close(); TakeTrack(track.id, null); });
        }

        // ---- garage

        private protected virtual void OpenGarage()
        {
            if (server.Me == null || NeedsStarter()) return;
            Run(async () =>
            {
                var from = page;
                if (server.Catalog == null) Tell("正在读取车库…");
                await Kept();
                await server.LoadCatalog();
                await server.LoadOwned();
                if (page == from) { Hush(); ShowGarage(); }
            });
        }

        private protected virtual void ShowGarage()
        {
            Music.Garage();
            if (!int.TryParse(garagePart, out int category))
            {
                if (bench is not { Here: true }) bench = new PhoneBench(this);
                bench.Show(garagePart);
                return;
            }
            bench = null;
            GarageFrame(Menus.Behind.Lobby);
            menus.Showcase = true;
            float left = Mathf.Max(Inner + 380, page.rect.width * 0.55f);
            var panel = Stretch("Panel", page);
            panel.offsetMin = new Vector2(left - 16, -200); panel.offsetMax = new Vector2(400, -84);
            Shape(panel, new Color(0.08f, 0.14f, 0.34f, 0.72f), new Color(0.1f, 0.24f, 0.5f, 0.8f)).raycastTarget = true;
            var worn = Named(server.Own(Server.KartSlot, Worn(Server.KartSlot)) ?? new OwnedItem { category = Server.KartSlot, itemId = Worn(Server.KartSlot), systemKey = "practiceKart" });
            Label(NameOf(worn), page, BottomLeft, new Vector2(Inner, 26), new Vector2(left - Inner - 40, 60), 42, TextAnchor.MiddleLeft, Color.white, true).Fitted().Outlined(Ground, 2.5f);
            var items = server.Owned.Where(o => o.category == category).OrderByDescending(Wearing).ToArray();
            Grid(items.Length, "这里还是空的", 96, 236, (card, i) =>
            {
                var one = items[i];
                var item = Named(one);
                bool missing = one.category == Server.KartSlot && Content.Kart(one.itemId) == null || one.category == 1 && Content.Rider(one.itemId, 0) == null;
                Clickable(ItemCard(card, item, 42, NameOf(item)), () => PutOn(item, one, missing));
                if (Wearing(one)) InUse(card);
                Tag(card, missing ? "还不能用" : one.expiresAt > 0 ? Remaining(one.expiresAt) : "永久");
            }, left);
        }

        void PutOn(ShopItem item, OwnedItem owned, bool missing)
        {
            if (Wearing(owned)) return;
            if (missing) { Tell($"{item.name} 的模型还不能在这里用"); return; }
            Run(async () =>
            {
                var from = page;
                await Kept();
                await server.Equip(item.category, item.itemId, owned.systemKey);
                if (menus.Dress != null) await menus.Dress();
                if (page != from) return;
                Again(ShowGarage);
            });
        }
    }

    /// <summary>The kart and what its driver looks like, by item ids.</summary>
    public readonly struct Outfit : IEquatable<Outfit>
    {
        public readonly int kart, character, paint, dye;
        /// <summary>All that is worn, by slot; may be missing. See RiderWear.</summary>
        public readonly IReadOnlyDictionary<int, int> worn;
        internal int Uniform => RiderWear.Uniform(worn);
        internal int Plate => worn != null && worn.TryGetValue(KartPlate.Slot, out int plate) ? plate : 0;
        public Outfit(int kart, int character, int paint, int dye, IReadOnlyDictionary<int, int> worn = null) { this.kart = kart; this.character = character; this.paint = paint; this.dye = dye; this.worn = worn; }
        public bool Equals(Outfit other) => (kart, character, paint, dye) == (other.kart, other.character, other.paint, other.dye) && RiderWear.Same(worn, other.worn) && KartDriving.SameWorn(worn, other.worn) && Plate == other.Plate && Uniform == other.Uniform;
        /// <summary>The same with one thing put on, or taken off (0). What the garage put on this kart does not go to another.</summary>
        public Outfit With(int category, int item)
        {
            var next = new Dictionary<int, int>(worn ?? new Dictionary<int, int>()) { [category] = item };
            if (category == Server.KartSlot && item != kart) foreach (int slot in KartDriving.GarageSlots) next.Remove(slot);
            return new(category == Server.KartSlot ? item : kart, category != 1 ? character : item > 0 ? item : 2, category == 2 ? item : paint, category == 70 ? item : dye, next);
        }
    }
}
