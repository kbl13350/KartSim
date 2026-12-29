using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// The sign of a player at a phone, before the name: a white phone with a bright blue screen and a home dot in a thin dark edge, a little higher
    /// than the letters, drawn here and of the same shape as the web client's (client/src/ui/phone-mark.ts). Where there is free room before a name
    /// the name stays, else it makes room for the sign.
    /// </summary>
    static class PhoneMark
    {
        const int Across = 8, Down = 12, Fine = 8;
        static Texture2D picture;

        /// <summary>Whether this client tells the server that it is one: a phone or tablet, or the phone's pages in a test.</summary>
        public static bool Here => Application.isMobilePlatform || DriveInput.ForceTouch;

        /// <summary>Whether the server says so of a member, or of who said a line.</summary>
        public static bool Of(JToken from) => from["device"]?.ToString() == "mobile";

        static float High(int px) => Mathf.Max(Down, Mathf.Round(px * 1.1f));
        static float Wide(int px) => High(px) * Across / Down;
        /// <summary>From the sign's left edge to the name.</summary>
        public static float Step(int px) => Mathf.Ceil(Wide(px)) + 3;

        static Texture2D Picture
        {
            get
            {
                if (picture) return picture;
                picture = new Texture2D(Across * Fine, Down * Fine, TextureFormat.RGBA32, true) { name = "phone", filterMode = FilterMode.Trilinear, wrapMode = TextureWrapMode.Clamp, mipMapBias = -0.25f };
                var pixels = new Color32[Across * Fine * Down * Fine];
                Color32 edge = new(12, 22, 38, 255), body = new(255, 255, 255, 255), screen = new(55, 182, 255, 255);
                for (int i = 0; i < pixels.Length; i++)
                {
                    float x = (i % (Across * Fine) + 0.5f) / Fine, y = Down - (i / (Across * Fine) + 0.5f) / Fine;
                    // How far inside a rounded field the point lies, as cover.
                    float Within(float left, float top, float width, float height, float radius)
                    {
                        float across = Mathf.Abs(x - left - width / 2) - width / 2 + radius, down = Mathf.Abs(y - top - height / 2) - height / 2 + radius;
                        float away = new Vector2(Mathf.Max(across, 0), Mathf.Max(down, 0)).magnitude + Mathf.Min(Mathf.Max(across, down), 0) - radius;
                        return Mathf.Clamp01(0.5f - away * Fine);
                    }
                    var color = Color32.Lerp(edge, body, Within(1, 1, 6, 10, 1));
                    color = Color32.Lerp(Color32.Lerp(color, screen, Within(2, 2, 4, 6, 0)), edge, Within(3.25f, 8.75f, 1.5f, 1.5f, 0.75f));
                    color.a = (byte)(255 * Within(0, 0, Across, Down, 2));
                    pixels[i] = color;
                }
                picture.SetPixels32(pixels);
                picture.Apply(true, true);
                return picture;
            }
        }

        static void Put(Transform parent, Vector2 corner, float x, float y, int px)
        {
            var sign = UiKit.At("Phone", parent, corner, new Vector2(Mathf.Round(x), y), new Vector2(Wide(px), High(px))).gameObject.AddComponent<RawImage>();
            (sign.texture, sign.raycastTarget) = (Picture, false);
        }

        /// <summary>
        /// The sign before a name of one line, whose letters stand `apart`. A name that gets smaller to fit leaves room for it; one that fills
        /// its place in the middle has it under its beginning, `foot` below the middle of the letters. `beside`: there is no room before the place, so the
        /// name begins a little later.
        /// </summary>
        public static Text Marked(this Text name, RoomMember member, float apart = 0, bool beside = false, float foot = 0)
        {
            name.Literal();
            if (member is not { phone: true }) return name;
            var place = name.rectTransform;
            name.supportRichText = false;
            bool middle = name.alignment == TextAnchor.MiddleCenter;
            if (beside) place.offsetMin += new Vector2(Step(name.fontSize), 0);
            float Room() => place.rect.width - (middle && name.resizeTextForBestFit ? 2 * Step(name.fontSize) : 0);
            float Letters() => name.preferredWidth + name.text.Length * apart;
            if (name.resizeTextForBestFit)
            {
                while (name.fontSize > name.resizeTextMinSize && Letters() > Room()) name.fontSize--;
                (name.resizeTextForBestFit, name.horizontalOverflow, name.verticalOverflow) = (false, HorizontalWrapMode.Overflow, VerticalWrapMode.Overflow);
                // Still too long: smaller than others get, but with the sign before it as everywhere.
                while (middle && name.fontSize > 8 && Letters() + Step(name.fontSize) > place.rect.width) name.fontSize--;
            }
            int px = name.fontSize;
            float free = middle ? (place.rect.width - Letters()) / 2 : 0, left = free - Step(px);
            if (middle && left < 0 && free > 0)
            {
                // As far to the right as the place goes.
                float aside = Mathf.Min(-left, free);
                place.offsetMin += new Vector2(aside, 0); place.offsetMax += new Vector2(aside, 0);
                left += aside;
            }
            if (middle && left < 0) Put(name.transform, new Vector2(0, 0.5f), 3, -(foot > 0 ? foot : px / 2f + 1) - High(px) / 2, px);
            else Put(name.transform, new Vector2(0, 0.5f), left, -0.06f * px, px);
            return name;
        }

        /// <summary>The names of the computer's result pages go so far to the right, else the sign touches the place's figure.</summary>
        public const int Aside = 5;

        /// <summary>For a name that Sheet.Write sets into a field, when there is no free room before it: the field gets smaller by the sign's step.</summary>
        public static void Beside(Sheet sheet, bool phone, string name, ref float x, float y, ref float width, float height, int size, int align = -1, float alpha = 1)
        {
            if (!phone) return;
            x += Step(size);
            width -= Step(size);
            Before(sheet, true, name, x, y, width, height, size, align, alpha);
        }

        /// <summary>The same with free room before the field, for a name at its left or its right.</summary>
        public static void Before(Sheet sheet, bool phone, string name, float x, float y, float width, float height, int size, int align = -1, float alpha = 1)
        {
            if (!phone) return;
            // In the middle: before the letters, or under their beginning when they fill the field.
            float free = align < 0 ? 0 : width - Mathf.Min(width, sheet.Wide(name, size));
            if (align == 0 && free < 2 * Step(size)) (x, y) = (x + 2 + Step(size), y + (height + High(size)) / 2);
            else x += align == 0 ? free / 2 : free;
            sheet.Draw(Picture, Mathf.Round(x - Step(size)), Mathf.Round(y + (height - High(size)) / 2), Wide(size), High(size), alpha: alpha);
        }

        /// <summary>For a name in the middle of its place that another player takes over: its sign comes and goes.</summary>
        public static void Stand(Text name, bool phone)
        {
            var sign = (RectTransform)name.transform.Find("Phone");
            if (!sign && !phone) return;
            int px = name.fontSize;
            if (!sign) { Put(name.transform, UiKit.Center, 0, 0, px); sign = (RectTransform)name.transform.Find("Phone"); }
            sign.gameObject.SetActive(phone);
            sign.anchoredPosition = new Vector2(Mathf.Round(-name.preferredWidth / 2 - Step(px) + Wide(px) / 2), -0.06f * px);
        }

        /// <summary>Blanks as wide as the sign's step. Letters are whole pixels of the screen wide, so that sizes up to the letters' are tried.</summary>
        static string Room(Text words, TextGenerator counter)
        {
            var settings = words.GetGenerationSettings(Vector2.zero);
            settings.horizontalOverflow = HorizontalWrapMode.Overflow;
            float Wide(string text) => counter.GetPreferredWidth(text, settings) / words.pixelsPerUnit;
            float need = Step(words.fontSize), nothing = Wide("||"), nearest = float.MaxValue;
            string room = "";
            for (int size = words.fontSize; size > words.fontSize / 2; size--)
            {
                float one = (Wide($"|<size={size}>{new string('\u00a0', 10)}</size>|") - nothing) / 10;
                int count = one > 0 ? Mathf.RoundToInt(need / one) : 0;
                if (Mathf.Abs(count * one - need) >= nearest) continue;
                (nearest, room) = (Mathf.Abs(count * one - need), $"<size={size}>{new string('\u00a0', count)}</size>");
            }
            return room;
        }

        /// <summary>Fills a talk of many rows (with rich text) with what was said; what a player at a phone says begins with the sign.</summary>
        public static void Talk(Text words, IEnumerable<(string line, bool phone)> said)
        {
            words.Literal();
            var counter = new TextGenerator();
            var lines = said.ToArray();
            string room = lines.Any(one => one.phone) ? Room(words, counter) : null;
            for (int i = 0; i < lines.Length; i++) if (lines[i].phone) lines[i].line = room + lines[i].line;
            words.text = string.Join("\n", lines.Select(one => one.line));
            if (room == null) return;
            var settings = words.GetGenerationSettings(new Vector2(words.rectTransform.rect.width, 0));
            settings.verticalOverflow = VerticalWrapMode.Overflow;
            var rows = lines.Select(one => { counter.Populate(one.line, settings); return Mathf.Max(1, counter.lineCount); }).ToArray();
            bool rising = words.alignment == TextAnchor.LowerLeft;
            int px = words.fontSize, at = rising ? rows.Sum() - 1 : 0;
            float high = words.font.lineHeight * (float)px / words.font.fontSize, step = high * words.lineSpacing;
            for (int i = 0; i < lines.Length; i++)
            {
                if (lines[i].phone) Put(words.transform, rising ? Vector2.zero : UiKit.TopLeft, 0, rising ? at * step + (high - High(px)) / 2 - 0.06f * px : -(at * step + (high - High(px)) / 2 + 0.06f * px), px);
                at += rising ? -rows[i] : rows[i];
            }
        }
    }
}
