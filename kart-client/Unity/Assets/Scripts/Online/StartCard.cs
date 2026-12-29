using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in from race.json (tools/race2d.py)
    public sealed class CardBox { public float x, y, width, height; }
    public sealed class CardLabel { public CardBox rect; public string align; }
    public sealed class CardLayout
    {
        public float width, height, adjustX, adjustY, stripHeight, cardTop, cardHeight;
        public CardLabel gameSpeed, gameInfo, teamName;
        public CardBox trackRect, trackNameRect, bgmRect;
    }
    public sealed class CardBars { public CardBox labelRect, glyphRect; public float glyphWidth, glyphHeight, advance, emptySourceX, filledSourceX; }
    public sealed class CardData { public CardLayout layout; public CardBars difficulty; public System.Collections.Generic.Dictionary<string, string> modes; public string[] speeds, teams; }
#pragma warning restore 0649

    /// <summary>The desktop's card down on the right that names the track and the kind of race until GO, then slides out.</summary>
    sealed class StartCard
    {
        readonly RectTransform root, picture;
        readonly Sheet sheet, words;
        float gone;
        bool leaving;

        static CardLayout Layout => RaceArt.Data.card.layout;

        public StartCard(Transform parent)
        {
            var at = Layout;
            root = WebUi.Box("Card", parent, 1600 - at.adjustX - at.width, 900 - at.adjustY - at.height, at.width, at.height);
            sheet = new Sheet("Ground", root, at.width, at.height);
            picture = WebUi.Box("Picture", root, at.trackRect.x, at.cardTop + at.trackRect.y, at.trackRect.width, at.trackRect.height);
            picture.gameObject.AddComponent<Canvas>();
            words = new Sheet("Words", root, at.width, at.height);
        }

        /// <summary>`mode` is a key of the card's words (speed, itemTeam …) or one of the rooms' other games, `team` 0 without one.</summary>
        public void Set(TrackEntry track, int speed, string mode, int team)
        {
            var (at, data) = (Layout, RaceArt.Data.card);
            sheet.Begin();
            sheet.Draw("card/strips", 0, 0, at.width, at.stripHeight, new Rect(0, team * at.stripHeight, at.width, at.stripHeight));
            sheet.Draw("card/frame", 0, at.cardTop, at.width, at.cardHeight);
            sheet.End();
            foreach (Transform old in picture) Object.Destroy(old.gameObject);
            RoomCards.Track(picture, UiKit.Center, Vector2.zero, picture.sizeDelta, mode, track);
            // The web stretches the picture over its whole place.
            foreach (var image in picture.GetComponentsInChildren<UnityEngine.UI.RawImage>()) image.rectTransform.sizeDelta = picture.sizeDelta;
            if (track.reverse && RaceArt.Picture("card/reverse") is { } stamp) WebUi.Draw(picture, stamp, Mathf.Floor((at.width - 350) / 2) - at.trackRect.x, Mathf.Floor((at.cardHeight - 205) / 2) - at.trackRect.y, 350, 205);
            words.Begin();
            if (track.difficulty > 0)
            {
                var (bars, left, top) = (data.difficulty, at.trackRect.x, at.cardTop + at.trackRect.y);
                if (GameLanguage.Index == 0) words.Draw("card/difficulty", left + bars.labelRect.x, top + bars.labelRect.y, bars.labelRect.width, bars.labelRect.height);
                else
                {
                    words.Write("难度", left + bars.labelRect.x, top + bars.labelRect.y, 70, bars.labelRect.height, 13, 0xffffff, 0);
                    left += 36;
                }
                for (int i = 0; i < 6; i++) words.Draw("card/bars", left + bars.glyphRect.x + i * bars.advance, top + bars.glyphRect.y, bars.glyphWidth, bars.glyphHeight, new Rect(i < track.difficulty ? bars.filledSourceX : bars.emptySourceX, 0, bars.glyphWidth, bars.glyphHeight));
            }
            void Say(string text, CardBox box, float y, int color, string align) => words.Write(GameLanguage.Translate(text), box.x, y + box.y, box.width, box.height, 16, color, align: align == "right" ? 1 : align == "center" ? 0 : -1, shrink: GameLanguage.Index != 0);
            string how = speed >= 0 && speed < data.speeds.Length ? data.speeds[speed] : "", what = data.modes.TryGetValue(mode, out string usual) ? usual : ArenaArt.Data.cards[mode];
            Say(how != "" ? how : what, at.gameSpeed.rect, 0, 0xffffff, at.gameSpeed.align);
            if (how != "") Say(what, at.gameInfo.rect, 0, 0xffffff, at.gameInfo.align);
            if (team > 0 && team <= data.teams.Length) Say(data.teams[team - 1], at.teamName.rect, 0, 0xffffff, at.teamName.align);
            // Its name says it already; the web puts it before that once more.
            Say((track.id.EndsWith("_rvs", System.StringComparison.OrdinalIgnoreCase) ? GameLanguage.Translate("[反]") : "") + GameLanguage.Translate(track.title), at.trackNameRect, at.cardTop, 0x1cc2db, "left");
            Say(RaceHud.Song, at.bgmRect, 0, 0x9caebe, "left");
            words.End();
        }

        public void Show()
        {
            (leaving, gone) = (false, 0);
            Place();
            root.gameObject.SetActive(true);
        }

        public void Leave() => leaving = true;
        public void Hide() { leaving = false; root.gameObject.SetActive(false); }

        public void Update(float seconds)
        {
            if (!leaving) return;
            gone += 3 * Mathf.Min(4, seconds * 1000);
            Place();
            if (gone > Layout.adjustX + Layout.width) { leaving = false; root.gameObject.SetActive(false); }
        }

        void Place() => root.anchoredPosition = new Vector2(1600 - Layout.adjustX - Layout.width + gone, root.anchoredPosition.y);
    }
}
