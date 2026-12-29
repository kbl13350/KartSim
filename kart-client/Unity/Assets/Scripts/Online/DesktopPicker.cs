using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>The web client's track picker (ui/track-picker-window.ts), over the ready page.</summary>
    sealed partial class DesktopPages
    {
        const string Starred = "favorite", AllTracks = "0", ByChance = "1024", DuelTracks = "1025";
        const int Quiet = 0x8792a7, Light = 0x8ec4f3, CardInk = 0x151d2c, CardOver = 0x518300;

        /// <summary>The theme that is shown; none while searching.</summary>
        string pickTheme;
        string pickFind = "", pickTrack;
        bool pickItem, pickSpeed;
        SoloGroup pickGroup;
        RectTransform pickThemes, pickRest;
        WebField pickSearch;
        int pickThemeRow;

        /// <summary>The random card that was taken instead of a track; its track is drawn at the start.</summary>
        SoloGroup chance;
        readonly HashSet<string> chanceUsed = new();

        /// <summary>With a random card taken there are no duels to choose, nor for a room.</summary>
        string[] PickDuels => chance == null && !forRoom && pickOnly == null ? server.DuelTracks : Array.Empty<string>();

        /// <summary>The only tracks there are to choose, and who hears of the choice (null for none); usually there are all, for the ready page.</summary>
        (string[] ids, Action<TrackEntry> taken)? pickOnly;

        ThemeEntry[] PickThemes(ICollection<string> duels) => Solo.Data.themes.Where((theme, at) => theme.id == ByChance && pickOnly != null ? false : theme.id == DuelTracks ? duels.Count > 0
            : pickOnly == null && !OnlyItems && !(forRoom && RoomGames.Tracks(Room.gameplay) != null) || at <= Array.FindIndex(Solo.Data.themes, one => one.id == "xyy") || Content.Everything.Any(track => (pickOnly is { } only ? only.ids.Contains(track.id) : RoomModes.Fits(Room.gameplay, track)) && (track.theme == theme.id || track.category == theme.id))).ToArray();

        private protected override void OpenTracks()
        {
            forRoom = forRanking = forReplays = false;
            (pickItem, pickSpeed) = (chance?.item != false, chance?.item != true);
            Pick(picked, chance);
        }

        void Pick(TrackEntry track, SoloGroup group, (string[] ids, Action<TrackEntry> taken)? only = null)
        {
            pickOnly = only;
            (pickFind, pickTrack, pickGroup) = ("", track?.id, group);
            pickTheme = group != null ? ByChance : track == null ? AllTracks : track.category is { Length: > 0 } category ? category : track.theme;
            var themes = PickThemes(PickDuels);
            int at = Mathf.Max(0, Array.FindIndex(themes, theme => theme.id == pickTheme));
            pickThemeRow = at / 15 * 15;
            ShowTracks();
        }

        private protected override void ShowTracks()
        {
            Action leave = pickOnly is { } only ? () => { Shut(); only.taken(null); } : forRoom ? ShowRooms : forRanking ? OpenRanking : Shut;
            var over = Raised(OpenWindow(leave));
            Heard.Of(over, false, false);
            loose = true;
            over.gameObject.AddComponent<WebKeys>().Set(code => { if (code is 28 or 156) ConfirmSearch(); });
            WebUi.Fill(over, 0, 0, 1600, 900, new Color(0, 0, 0, 160 / 255f), true);
            Solo.Page(over, "picker");
            pickThemes = WebUi.Box("Themes", over, 0, 0, 1600, 900);
            pickRest = WebUi.Box("Tracks", over, 0, 0, 1600, 900);
            (pickSearch = WebUi.Type(over, "搜索赛道", 1235, 96, 243, 30, 16, 0xffffff, limit: 14)).stays = true;
            pickSearch.placeholder = WebUi.Say(pickSearch.transform, Solo.Data.said["fvrTrack_helpstring"], 6, 0, 231, 30, 16, 0x757575, heavy: false);
            Push("确认", "confirm", 648, ConfirmTrack);
            Push("取消", "cancel", 806, leave);
            void Push(string name, string look, float x, Action pressed)
            {
                var ground = WebUi.Draw(over, $"solo/picker-{look}0", x, 795, 146, 48);
                var word = WebParts.Word(over, name, x + 73, 825, 16, 0, TextAnchor.MiddleCenter);
                WebParts.Stated(over, name, x, 795, 146, 48, pressed, state => (ground.texture, word.color) = (WebUi.Picture($"solo/picker-{look}{state}"), WebUi.Hex(Solo.Data.ink[look][state])));
            }
            WebParts.Button(over, "Close", state => "solo/picker-close" + state, 1448, 49, 32, 32, leave);
            pickRest.SetAsLastSibling();  // the lists of the random cards reach over the buttons
            ShowThemes();
            ShowRest();
            if (WebFocus.typed) Outline(over, pickSearch);
        }

        void ShowThemes()
        {
            WebParts.Clear(pickThemes);
            void Theme(Transform parent, float x, float y, string id, string title, string normal, string chosen, Texture2D icon)
            {
                bool on = pickTheme == id;
                var ground = WebUi.Draw(parent, (on ? chosen : normal) + 0, x, y, 190, 43);
                if (icon) WebUi.Draw(parent, "solo/picker-icon0", x + 10, y + 6, 30, 30).texture = icon;
                var word = WebUi.Say(parent, title, x + 48, y, 142, 43, 16, Quiet);
                word.rectTransform.anchoredPosition += new Vector2(0, 0.5f);
                WebParts.Stated(parent, "主题 " + title, x, y, 190, 43, () => PickTheme(id), state =>
                {
                    ground.texture = WebUi.Picture((on ? chosen : normal) + state);
                    word.color = WebUi.Hex(state == 1 ? Light : on || state == 2 ? 0xffffff : Quiet);
                });
            }
            Theme(pickThemes, 111, 90, Starred, "星标赛道", "solo/picker-star", "solo/picker-star-chosen", null);
            var themes = PickThemes(PickDuels);
            WebRows.Create(pickThemes, new Rect(112, 133, 190, 645), themes.Length, 1, 15, 190, 43, pickThemeRow, (cell, i) =>
                Theme(cell, 0, 0, themes[i].id, themes[i].title, "solo/picker-theme", "solo/picker-theme-chosen", WebUi.Picture("solo/picker-icon" + Array.FindIndex(Solo.Data.themes, theme => theme.id == themes[i].id))),
                new Rect(289, 137, 12, 640), Solo.Data.minimum[0], row => pickThemeRow = row);
        }

        void PickTheme(string id)
        {
            if (id == ByChance && pickTheme != ByChance)
            {
                bool item = OnlyItems || Content.Known(pickTrack)?.item == true;
                (pickItem, pickSpeed) = (item, !item);
            }
            (pickTheme, pickFind, pickSearch.text) = (id, "", "");
            pickSearch.DeactivateInputField();
            ShowThemes();
            ShowRest();
        }

        /// <summary>Enter searches in all tracks; nothing typed shows the theme again.</summary>
        void ConfirmSearch()
        {
            string text = pickSearch.text.Trim();
            if (text == "") { pickSearch.text = ""; pickSearch.DeactivateInputField(); if (pickTheme != null) PickTheme(pickTheme); return; }
            (pickTheme, pickFind) = (null, text);
            ShowThemes();
            ShowRest();
        }

        void PickKind(bool item)
        {
            if (pickTheme == ByChance)
            {
                (pickItem, pickSpeed) = (item, !item);
                if (pickGroup != null) pickGroup = Groups.FirstOrDefault(group => group.item == item && group.token == pickGroup.token && group.type == pickGroup.type && group.level == pickGroup.level) ?? pickGroup;
            }
            else if (item) pickItem = !pickItem; else pickSpeed = !pickSpeed;
            if (pickTheme != null) PickTheme(pickTheme); else { pickFind = pickSearch.text; ShowRest(); }
        }

        /// <summary>The kinds above the cards, and the cards.</summary>
        void ShowRest()
        {
            WebParts.Clear(pickRest);
            bool byChance = pickTheme == ByChance;
            void Check(string name, float x, bool item, bool on)
            {
                var mark = WebUi.Draw(pickRest, "solo/picker-check0", x, 101, 20, 20);
                if (byChance) WebParts.Word(pickRest, name, x + 28, 119, 16, 0xe6f0f5);
                else WebParts.Word(pickRest, name, x + 33, 117, 16, 0xd8dde6);
                if (OnlyItems && !item || item && DeathOnly) { mark.texture = WebUi.Picture(byChance ? "solo/picker-radio0" : "solo/picker-check0"); WebUi.Fill(pickRest, x - 2, 98, 92, 28, WebUi.Hex(0x202c42, 0.55f)); return; }
                WebParts.Stated(pickRest, name, x, 101, 20, 20, () => PickKind(item), state => mark.texture = WebUi.Picture((byChance ? "solo/picker-radio" : "solo/picker-check") + ((on ? 1 : 0) + (state > 0 ? 2 : 0))));
            }
            Check(byChance ? "道具赛" : "道具", byChance ? 414 : 318, true, pickItem);
            Check(byChance ? "竞速赛" : "竞速", byChance ? 508 : 406, false, pickSpeed);
            if (byChance) { ShowChances(); return; }

            var duels = PickDuels;
            var words = pickFind.Split(' ', StringSplitOptions.RemoveEmptyEntries);
            var tracks = Content.Everything.Where(track => (pickOnly == null || pickOnly.Value.ids.Contains(track.id)) && (OnlyItems ? pickItem : track.item ? pickItem : pickSpeed) && (!forRoom || RoomModes.Fits(Room.gameplay, track)) && (pickTheme switch
            {
                null => words.All(word => $"{track.title} {track.id}".IndexOf(word, StringComparison.OrdinalIgnoreCase) >= 0 ||
                    GameLanguage.Translate(track.title).IndexOf(word, StringComparison.OrdinalIgnoreCase) >= 0),
                DuelTracks => duels.Contains(track.id),
                Starred => server.IsFavorite(track),
                AllTracks => true,
                _ => track.theme == pickTheme || track.category == pickTheme,
            })).OrderBy(track => pickOnly == null ? 0 : Array.IndexOf(pickOnly.Value.ids, track.id)).ToArray();
            GameObject chosen = null;
            WebRows.Create(pickRest, new Rect(315, 147, 1164, 624), tracks.Length, 4, 3, 291, 206, 0, (cell, i) =>
            {
                var track = tracks[i];
                if (!ItemPicture.ShowCut(cell, 6, 30, 277, 136, track.card) && track.category is { Length: > 0 })
                    NoCard(cell, track, 6, 30, 277, 136);
                var frame = WebUi.Draw(cell, "solo/picker-card0", 0, 0, 289, 204);
                var mark = WebUi.Draw(cell, "solo/picker-chosen", 0, 0, 289, 204).gameObject;
                mark.SetActive(track.id == pickTrack);
                if (track.id == pickTrack) chosen = mark;
                if (track.reverse) Placed(cell, "solo/picker-reverse", 242, 125);
                if (duels.Contains(track.id)) Placed(cell, "solo/picker-duel", 6, 24);
                Difficulty(cell, 6, 8, track.difficulty, 36, 3);
                var title = WebParts.Word(cell, track.title, 144, 189, 16, CardInk, TextAnchor.MiddleCenter);
                WebParts.Stated(cell, track.title, 0, 0, 289, 204, () =>
                {
                    (pickTrack, pickGroup) = (track.id, null);
                    if (chosen) chosen.SetActive(false);
                    (chosen = mark).SetActive(true);
                }, state =>
                {
                    frame.texture = WebUi.Picture("solo/picker-card" + state);
                    title.color = WebUi.Hex(state == 1 ? CardOver : CardInk);
                });
                Star(cell, track);
            }, new Rect(1476, 140, 12, 622), Solo.Data.minimum[^1], pages: true);
        }

        static void Placed(Transform parent, string picture, float x, float y)
        {
            var image = WebUi.Draw(parent, picture, x, y, 0, 0);
            image.rectTransform.sizeDelta = new Vector2(image.texture.width, image.texture.height);
        }

        /// <summary>难度 and its six bars.</summary>
        internal static void Difficulty(Transform parent, float x, float y, int difficulty, float barX = 38, float barY = 2)
        {
            WebUi.Draw(parent, "solo/picker-difficulty", x, y, 40, 18);
            for (int i = 0; i < 6; i++) WebUi.Draw(parent, "solo/picker-bars", x + barX + i * 10, y + barY, 13, 15).Cut(i < difficulty ? 13 : 0, 0, 13, 15);
        }

        internal static void ThemeIcon(Transform parent, string theme, float x, float y, float size)
        {
            int at = Array.FindIndex(Solo.Data.themes, one => one.id == theme);
            if (at >= 0) WebUi.Draw(parent, "solo/picker-icon" + at, x, y, size, size);
        }

        /// <summary>0 no star, 1 a star, 2 pressed to set it, 3 pressed to take it away; the mouse on none shows no other.</summary>
        void Star(Transform cell, TrackEntry track)
        {
            bool on = server.IsFavorite(track);
            var mark = WebUi.Draw(cell, "solo/picker-mark0", 9, 140, 24, 24);
            WebParts.Stated(cell, "★", 9, 140, 24, 24, () => Run(async () =>
            {
                if (track.favoriteTheme < 0) return;
                if (!on && server.FavoriteTracks >= 50) { Notice("AddFavoriteTrackError2", track.title); return; }
                await server.Favorite(track, !on);
                on = !on;
                Notice(on ? "AddFavoriteTrack" : "DeleteFavoriteTrack", track.title);
                if (pickTheme == Starred && pickRest) PickTheme(Starred);
                else if (mark) mark.texture = WebUi.Picture("solo/picker-mark" + (on ? 1 : 0));
            }), state => mark.texture = WebUi.Picture("solo/picker-mark" + (state == 2 ? on ? 3 : 2 : on ? 1 : 0)));
        }

        /// <summary>The web client's small window that tells one thing for two seconds.</summary>
        void Notice(string said, string title) => Told(Solo.Data.said[said].Replace("%s", title));

        async void Told(string words)
        {
            if (toast) UnityEngine.Object.Destroy(toast.gameObject);
            const float High = 23, Bottom = 30;
            var (window, message) = (Solo.Data.notice["window"], Solo.Data.notice["message"]);
            var mine = toast = WebUi.Box("Notice", menus.Safe, window[0], window[1], window[2], window[3]);
            Text Line(int number) => WebUi.Say(mine, "", message[0] - window[0], message[1] - 1 - window[1] + High * number, message[2], message[3], 16, Navy, TextAnchor.MiddleCenter);
            WebUi.Say(mine, "提示", 6, 6, 412, 32, 20, 0xffffff, TextAnchor.MiddleCenter);
            // The web breaks it after any letter; the window grows by its lines, up and down.
            var text = Line(0);
            int lines = 0;
            foreach (char letter in words)
            {
                string line = text.text;
                text.text += letter;
                if (line == "" || WebInk.Long(text) <= message[2]) continue;
                text.text = line;
                (text = Line(++lines)).text = letter == ' ' ? "" : letter.ToString();
            }
            float more = High * lines, top = window[3] - Bottom;
            mine.anchoredPosition += Vector2.up * Mathf.Ceil(more / 2);
            foreach (var (from, high, at, size) in new[] { (0, top, 0, top), (top - 1, 1, top, more), (top, Bottom, top + more, Bottom) })
            {
                var part = WebUi.Draw(mine, "solo/picker-notice", 0, at, window[2], size);
                part.uvRect = new Rect(0, 1 - (from + high) / window[3], 1, high / window[3]);
                part.transform.SetAsFirstSibling();
            }
            await Awaitable.WaitForSecondsAsync(2);
            if (mine) UnityEngine.Object.Destroy(mine.gameObject);
        }

        // ---- cards that draw a track by chance

        static readonly string[] chanceOrder = { "hot1", "hot2", "hot3", "hot4", "hot5", "all", "speedAll", "clubSpeed", "new", "reverse" };

        static int ChancePlace(SoloGroup group)
        {
            int at = Array.IndexOf(chanceOrder, group.token.StartsWith("speedAll") ? "speedAll" : group.type == "all" && group.token.StartsWith("allRandom") ? "all" : group.type);
            return at < 0 ? 99 : at;
        }

        void ShowChances()
        {
            var cards = new Dictionary<string, SoloGroup>();
            foreach (var group in Groups)
            {
                if (group.type == "all" ? group.item == pickSpeed : group.type != "speedAll" && !(group.item ? pickItem : pickSpeed)) continue;
                if (!cards.TryGetValue(group.token, out var known) || !group.item && known.item) cards[group.token] = group;
            }
            var groups = cards.Values.OrderBy(ChancePlace).Take(12).ToArray();
            const float wide = 281, high = 164, whole = 195;
            int rows = Mathf.Max(1, (groups.Length + 3) / 4);
            float left = 315 + Mathf.Max(0, Mathf.Floor((1162 - 4 * wide - 30) / 2)), top = 147 + Mathf.Max(0, Mathf.Floor((615 - rows * whole - (rows - 1) * 10) / 2));
            Action again = null;
            RectTransform list = null;
            for (int i = 0; i < groups.Length; i++)
            {
                var group = groups[i];
                float x = left + i % 4 * (wide + 10), y = top + i / 4 * (whole + 10);
                WebUi.Draw(pickRest, group.type == "crazy" ? "ui/room-random20" : "solo/picker-random" + group.card, x, y, wide, high);
                var ground = WebUi.Fill(pickRest, x, y + high, wide, whole - high, Color.white);
                var edges = new Image[4];
                for (int side = 0; side < 4; side++) edges[side] = WebUi.Fill(pickRest, x, y, wide, whole, Color.black);
                var title = WebParts.Word(pickRest, group.Title, x + 140, y + 186, 16, CardInk, TextAnchor.MiddleCenter);
                int now = 0;
                void Show()
                {
                    bool on = now == 1, lit = on || pickGroup?.id == group.id;
                    ground.color = on ? new Color32(188, 255, 77, 255) : new Color32(245, 245, 245, 255);
                    title.color = WebUi.Hex(on ? CardOver : CardInk);
                    float edge = lit ? 4 : 2;
                    foreach (var line in edges) line.color = lit ? new Color32(154, 224, 35, 255) : new Color32(50, 50, 50, 255);
                    edges[0].rectTransform.sizeDelta = edges[1].rectTransform.sizeDelta = new Vector2(wide, edge);
                    edges[1].rectTransform.anchoredPosition = new Vector2(x, -(y + whole - edge));
                    edges[2].rectTransform.sizeDelta = edges[3].rectTransform.sizeDelta = new Vector2(edge, whole);
                    edges[3].rectTransform.anchoredPosition = new Vector2(x + wide - edge, -y);
                }
                again += Show;
                WebParts.Stated(pickRest, group.Title, x, y, wide, whole, () => { pickGroup = group; again(); }, state =>
                {
                    now = state;
                    Show();
                    if (list) UnityEngine.Object.Destroy(list.gameObject);
                    if (state > 0 && group.type is not ("all" or "speedAll" or "reverse")) list = Described(group, x + wide, x, y);
                });
            }
        }

        /// <summary>The tracks behind a random card, beside it.</summary>
        RectTransform Described(SoloGroup group, float right, float left, float y)
        {
            int columns = group.type == "new" ? 1 : 2, rows = (group.shown.Length + columns - 1) / columns;
            float width = 220 * columns, height = Mathf.Max(Solo.Data.described, 46 + rows * 22);
            float x = right + width <= 1600 ? right : left - width;
            y = Mathf.Clamp(y, 0, 900 - height);
            var box = WebParts.Frame(pickRest, "solo/picker-list", x, y, width, height, 1, 1);
            WebParts.Frame(box, "solo/picker-list-title", 0, 0, width, 32, 1, 1);
            WebUi.Say(box, group.Title, 12, 4, width - 24, 30, 14, 0xffff00, TextAnchor.MiddleCenter);
            for (int i = 0; i < group.shown.Length; i++) WebUi.Say(box, group.shown[i], 15 + i % columns * 220, 40 + i / columns * 22, 210, 22, 14, 0xffffff);
            return box;
        }

        void ConfirmTrack()
        {
            if (pickOnly is { } only)
            {
                if (pickTrack == null) return;
                Shut();
                only.taken(Content.Track(pickTrack));
                return;
            }
            if (forRoom) { TakeForRoom(); return; }
            var group = pickTheme == ByChance ? pickGroup : null;
            var track = group == null ? Content.Known(pickTrack) : Content.Everything.FirstOrDefault(one => group.tracks.Contains(one.id));
            if (track == null) { Shut(); return; }
            if (forReplays)
            {
                if (group != null) { Tell("其他回放不能选择随机赛道。"); return; }
                otherTrack = track;
                Shut();
                AskReplays();
                return;
            }
            if (forRanking)
            {
                if (group != null) { Tell("排位计时赛不能选择随机赛道。"); return; }
                rankTrack = track;
                OpenRanking();
                return;
            }
            if (group?.id != chance?.id) chanceUsed.Clear();
            (chance, picked) = (group, track);
            if (group != null) SoloGhost.Wanted = false;
            ShowReady();
        }

        /// <summary>One of the card's tracks that was not driven yet, until all were.</summary>
        TrackEntry DrawTrack()
        {
            var all = Content.Tracks.Where(track => chance.tracks.Contains(track.id)).ToArray();
            if (all.Length == 0) return null;
            var left = all.Where(track => !chanceUsed.Contains(track.id)).ToArray();
            if (left.Length == 0) { chanceUsed.Clear(); left = all; }
            var drawn = left[UnityEngine.Random.Range(0, left.Length)];
            chanceUsed.Add(drawn.id);
            return drawn;
        }
    }
}
