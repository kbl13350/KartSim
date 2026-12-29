using System;
using System.Collections.Generic;
using System.Text;
using Newtonsoft.Json;
using UnityEngine;
using UnityEngine.UI;
#if UNITY_EDITOR || UNITY_STANDALONE
using Unity.Localization;
#endif

namespace KartClient
{
    /// <summary>The local preference is shared with the launcher, independent of the player's account.</summary>
    static class GameLanguage
    {
        const string Preference = "kartsim.language";
        public static readonly string[] Names = { "中文", "English", "한국어" };
        static readonly string[] codes = { "zh-CN", "en", "ko" };
        public static int Index { get; private set; }
        public static string Code => codes[Index];
        static LanguageTable table;
        public static event Action Changed;

        public static void Start()
        {
            int saved = Math.Max(0, Array.IndexOf(codes, PlayerPrefs.GetString(Preference, codes[0])));
#if UNITY_EDITOR || UNITY_STANDALONE
            // The shipping IL2CPP base predates this feature and strips LocalizationRuntimeModule.
            // Keep its hot assembly free of references to the stripped module.
            if (!LocalizationSettings.HasSettings)
                LocalizationSettings.Instance = ScriptableObject.CreateInstance<LocalizationSettings>();
            var settings = LocalizationSettings.Instance;
            for (int i = 0; i < codes.Length; i++)
                if (settings.GetLocale(codes[i]) == null) settings.AddLocale(new Locale(codes[i], Names[i]));
            LocalizationSettings.SelectedLocaleChanged -= Selected;
            LocalizationSettings.SelectedLocale = settings.GetLocale(codes[saved]);
            LocalizationSettings.SelectedLocaleChanged += Selected;
#endif
            Index = saved;
        }

        // Loaded from the same signed release as the code, before login, including offline starts.
        public static async Awaitable Load()
        {
            if (table != null) return;
            byte[] bytes = await GamePack.Read("languages.json");
            var data = await System.Threading.Tasks.Task.Run(() =>
                JsonConvert.DeserializeObject<Dictionary<string, string[]>>(Encoding.UTF8.GetString(bytes)));
            await LocaleArt.Open();
            table = new LanguageTable(data);
            if (Index != 0) RefreshLabels();
        }

        public static void Select(int index)
        {
            if (index < 0 || index >= codes.Length || index == Index) return;
#if UNITY_EDITOR || UNITY_STANDALONE
            LocalizationSettings.SelectedLocale = LocalizationSettings.Instance.GetLocale(codes[index]);
#else
            Apply(index);
#endif
        }

#if UNITY_EDITOR || UNITY_STANDALONE
        static void Selected(Locale locale) => Apply(Array.IndexOf(codes, locale?.Code));
#endif
        static void Apply(int index)
        {
            if (index < 0 || index == Index) return;
            string previous = Code;
            Index = index;
            PlayerPrefs.SetString(Preference, Code);
            PlayerPrefs.Save();
            LocaleArt.Refresh();
            WebUi.ChangeLanguage(previous);
            RefreshLabels();
            Changed?.Invoke();
        }

        static void RefreshLabels()
        {
            // Also refresh the hidden pages underneath a modal, without resetting focus or typed text.
            foreach (var label in Resources.FindObjectsOfTypeAll<GameLabel>())
                label.Refresh();
        }

        public static string Translate(string source) =>
            Index == 0 || table == null || string.IsNullOrEmpty(source) ? source : table.Get(source, Index - 1);

        /// <summary>Player input, room names, chat and similar content must not be treated as keys.</summary>
        public static Text Literal(this Text text, bool enabled = true)
        {
            if (text is GameLabel label) label.SetLiteral(enabled);
            return text;
        }
    }

    /// <summary>All UI is created at runtime. Keep the source even for labels overwritten by a counter or a live page.</summary>
    sealed class GameLabel : Text
    {
        string source = "";
        bool literal;
        Font original;
        static Font korean;

        public override string text
        {
            get => base.text;
            set
            {
                if (value == source) return;
                source = value ?? "";
                Refresh();
            }
        }

        public void SetLiteral(bool value)
        {
            if (value == literal) return;
            literal = value;
            Refresh();
        }

        public void Refresh()
        {
            string display = literal ? source : GameLanguage.Translate(source);
            bool hangul = false;
            foreach (char c in display)
                if (c is >= '\uac00' and <= '\ud7a3' or >= '\u3130' and <= '\u318f' or >= '\u1100' and <= '\u11ff') { hangul = true; break; }
            if (hangul)
            {
                if (!korean) korean = KartBase.Art.Load<Font>("Korean");
                if (korean && font != korean) { original = font; font = korean; }
            }
            else if (original) { font = original; original = null; }
            base.text = display;
        }

        // The artwork fixes most button widths. Keep a translated single line inside its own hit area.
        protected override void OnPopulateMesh(VertexHelper helper)
        {
            base.OnPopulateMesh(helper);
            if (literal || source == text || resizeTextForBestFit || horizontalOverflow != HorizontalWrapMode.Overflow
                || helper.currentVertCount == 0 || text.Contains('\n')) return;
            Rect rect = rectTransform.rect;
            if (rect.width < fontSize) return;
            float width = preferredWidth;
            if (width <= rect.width) return;
            float scale = rect.width / width;
            Vector2 pivot = rect.min + Vector2.Scale(rect.size, GetTextAnchorPivot(alignment));
            UIVertex vertex = default;
            for (int i = 0; i < helper.currentVertCount; i++)
            {
                helper.PopulateUIVertex(ref vertex, i);
                vertex.position = Vector3.Lerp(pivot, vertex.position, scale);
                helper.SetUIVertex(vertex, i);
            }
        }
    }
}
