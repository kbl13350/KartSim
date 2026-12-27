using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    public sealed partial class ItemPicture
    {
        const float Whole = 250;
        static readonly Dictionary<(int, int), (Rect box, long place, int length, bool light)> squares = new();
        static FileStream squareFile;
        static Material sharp;

        /// <summary>Where an item is shown; the web client draws it anew for each, at the same or another moment.</summary>
        public enum Seen { OnCard, InTip, InWindow, AsGift }

        /// <summary>
        /// The item as large as the web client's camera sees it: in a square picture of `side` about the middle of the place, over which nothing reaches.
        /// Where it stands in the square, and pictures of what the cards of the shop cut off, are in places.pak (tools/item_pictures.py).
        /// False: there is no picture, and the sign of its kind stands there. The gifts show some that the shop does not. What looks different on a
        /// card or in the buying window has another picture under 200 or 100 more; there and in the tips a character stands, who sits on the cards.
        /// </summary>
        public static bool Square(Transform parent, float x, float y, float width, float height, float side, int category, int itemId, string kind, Seen seen = Seen.OnCard)
        {
            if (squareFile == null) OpenSquares();
            var rect = WebUi.Box("Picture", parent, x, y, width, height);
            int other = seen == Seen.OnCard ? 200 : seen == Seen.InWindow || seen == Seen.InTip && category == 1 ? 100 : 0;
            (Rect box, long place, int length, bool light) at = default;
            bool drawn = items.places.TryGetValue((category, itemId), out var card);
            if ((other == 0 || !squares.TryGetValue((other + category, itemId), out at)) && (!squares.TryGetValue((category, itemId), out at) || (seen != Seen.AsGift || at.length == 0) && !drawn))
            {
                string name = "item_" + kind switch { "headPhone" => "headBand", "ridColor" => "color", _ => kind };
                var icon = UiKit.Icon(KartBase.Art.Load<Texture2D>(name) ? name : "item_etc", rect, UiKit.Center, Vector2.zero, 53.33f);
                (icon.color, icon.rectTransform.sizeDelta) = (WebUi.Hex(0x7c8aa0, 0.8f), new Vector2(53.33f, 40));  // Unity made the picture square
                return false;
            }
            float scale = side / Whole;
            var image = Fill(rect, UiKit.Center, at.length > 0 ? Laid(squareFile, at.place, at.length, at.light) : Laid(items.file, card.place, card.length));
            if (!sharp) (sharp = new Material(GamePack.LoadShader("KartIcon"))).SetFloat("_From", (float)UnityEngine.Rendering.BlendMode.One);
            image.GetComponent<RawImage>().material = sharp;
            image.sizeDelta = at.box.size * scale;
            image.anchoredPosition = new Vector2(at.box.center.x - Whole / 2, Whole / 2 - at.box.center.y) * scale;
            if (at.box.height * scale > height || Mathf.Abs(image.anchoredPosition.y) + image.sizeDelta.y / 2 > height / 2) rect.gameObject.AddComponent<RectMask2D>();
            return true;
        }

        /// <summary>A picture whose colours are as strong as they cover, for smooth edges; one with `light` is so in its file, and brighter where it only adds light.</summary>
        static Texture2D Laid(FileStream file, long place, int length, bool light = false)
        {
            var texture = Load(file, place, length, true, light);
            return light ? texture : Each(texture, one => one.a == 255 ? one : new Color32((byte)(one.r * one.a / 255), (byte)(one.g * one.a / 255), (byte)(one.b * one.a / 255), one.a));
        }

        static Texture2D Each(Texture2D texture, Func<Color32, Color32> change)
        {
            var pixels = texture.GetPixels32();
            for (int i = 0; i < pixels.Length; i++) pixels[i] = change(pixels[i]);
            texture.SetPixels32(pixels);
            texture.Apply(true, true);
            return texture;
        }

        /// <summary>For a page that knows only colours and how much they cover.</summary>
        static Color32 Solid(Color32 one)
        {
            int cover = Mathf.Max(1, one.a, one.r, one.g, one.b);
            return new Color32((byte)(one.r * 255 / cover), (byte)(one.g * 255 / cover), (byte)(one.b * 255 / cover), (byte)(cover > 1 ? cover : one.a));
        }

        static readonly Album stuff = new();

        /// <summary>The picture of an item for a page that draws itself, and where it stands in the web client's square picture; null if there is none.
        /// It belongs to the one who asked.</summary>
        internal static Texture2D Look(int category, int itemId, out Rect box)
        {
            if (squareFile == null) OpenSquares();
            box = default;
            if (!squares.TryGetValue((category, itemId), out var at)) return Gift(category, itemId, out box);
            box = at.box;
            if (at.light) return Each(Load(squareFile, at.place, at.length, true, false), Solid);
            if (at.length > 0) return Load(squareFile, at.place, at.length, true);
            return items.places.TryGetValue((category, itemId), out var own) ? Load(items.file, own.place, own.length, true) : null;
        }


        /// <summary>The sign of a box, a coin or another counted thing (webui/garage/stuff.pak).</summary>
        internal static Texture2D Sign(int category, int itemId)
        {
            if (stuff.file == null)
            {
                stuff.file = new FileStream(Path.Combine(WebUi.Folder, "garage/stuff.pak"), FileMode.Open, FileAccess.Read, FileShare.Read);
                var reader = new BinaryReader(stuff.file);
                for (int count = reader.ReadInt32(); count > 0; count--) stuff.places[(reader.ReadInt32(), reader.ReadInt32())] = (reader.ReadUInt32(), reader.ReadInt32());
            }
            return stuff.places.TryGetValue((category, itemId), out var at) ? Load(stuff.file, at.place, at.length) : null;
        }

        static void OpenSquares()
        {
            squareFile = new FileStream(Path.Combine(WebUi.Folder, "places.pak"), FileMode.Open, FileAccess.Read, FileShare.Read);
            var reader = new BinaryReader(squareFile);
            var rows = new (int category, int itemId, long place, int length)[reader.ReadInt32()];
            for (int i = 0; i < rows.Length; i++) rows[i] = (reader.ReadInt32(), reader.ReadInt32(), reader.ReadUInt32(), reader.ReadInt32());
            foreach (var (category, itemId, place, length) in rows)
            {
                squareFile.Position = place;
                int left = reader.ReadUInt16();
                squares[(category, itemId)] = (new Rect(left & 0x7fff, reader.ReadUInt16(), reader.ReadUInt16(), reader.ReadUInt16()), place + 8, length - 8, left > 0x7fff);
            }
        }
    }
}
