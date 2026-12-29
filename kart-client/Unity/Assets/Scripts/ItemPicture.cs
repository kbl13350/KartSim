using System;
using System.Collections.Generic;
using System.IO;
using Newtonsoft.Json;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// The picture of one item out of items.pak or of a track out of cards.pak
    /// (tools/item_pictures.py), in memory only while it is on the screen.
    /// </summary>
    public sealed partial class ItemPicture : MonoBehaviour
    {
        sealed class Album
        {
            public FileStream file;
            public readonly Dictionary<(int, int), (long place, int length)> places = new();
        }

        static readonly Album items = new(), cards = new(), gifts = new();

        static Dictionary<string, string> names;
        Texture2D texture;

        /// <summary>What the shop does not sell; null if it is not known.</summary>
        public static string Name(int category, int itemId) => names != null && names.TryGetValue($"{category}:{itemId}", out string name) ? name : null;

        public static async Awaitable Open()
        {
            await Open(items, "items.pak");
            await Open(cards, "cards.pak");
            await Open(gifts, "gifts.pak", Head);
            names = JsonConvert.DeserializeObject<Dictionary<string, string>>(System.Text.Encoding.UTF8.GetString(await GamePack.Read("names.json")));
        }

        static async Awaitable Open(Album album, string name, int head = 0)
        {
            if (album.file != null) return;
            var source = new FileStream(await GamePack.LocalFile(name), FileMode.Open, FileAccess.Read, FileShare.Read);
            using var reader = new BinaryReader(source, System.Text.Encoding.ASCII, true);
            for (int count = reader.ReadInt32(); count > 0; count--)
            {
                int category = reader.ReadInt32(), itemId = reader.ReadInt32();
                album.places[(category, itemId)] = (reader.ReadUInt32() + head, reader.ReadInt32() - head);
            }
            album.file = source;
        }

        /// <summary>Puts the item's picture in the middle of `size`, or the line icon of its kind.</summary>
        public static void Show(Transform parent, Vector2 corner, Vector2 position, Vector2 size, int category, int itemId, string kind)
        {
            var rect = UiKit.At("Picture", parent, corner, position, size);
            // Small things are not blown up to the size of a kart.
            if (Put(rect, UiKit.Center, items, category, itemId, 1.5f) || Put(rect, UiKit.Center, gifts, category, itemId, 1.5f)) return;
            var icon = UiKit.Icon(KindIcon(kind), rect, UiKit.Center, Vector2.zero, Mathf.Min(size.x, size.y) * 0.8f);
            icon.preserveAspect = true;
        }

        internal static string KindIcon(string kind)
        {
            string name = "item_" + kind;
            return KartBase.Art.Load<Texture2D>(name) ? name : "item_etc";
        }

        /// <summary>The picture of a track, as large as fits; nothing if it has none.</summary>
        public static void ShowCard(Transform parent, Vector2 corner, Vector2 position, Vector2 size, int card) =>
            Put(UiKit.At("Track", parent, corner, position, size), UiKit.Center, cards, 0, card, 10);

        /// <summary>A track's picture as the web client puts it: the middle of it at its own size, or all of it, as also a smaller one. False if it has none.</summary>
        internal static bool ShowCut(Transform parent, float x, float y, float width, float height, int card, bool whole = false)
        {
            var place = WebUi.Box("Track", parent, x, y, width, height);
            if (!Put(place, UiKit.Center, cards, 0, card, 10)) return false;
            var image = place.GetComponentInChildren<RawImage>();
            image.rectTransform.sizeDelta = place.sizeDelta;
            if (!whole && image.texture.width >= width && image.texture.height >= height) image.Cut((image.texture.width - width) / 2, (image.texture.height - height) / 2, width, height);
            return true;
        }

        /// <summary>A track's picture, which whoever asks has to destroy; null if it has none.</summary>
        internal static Texture2D Card(int card) => cards.file != null && cards.places.TryGetValue((0, card), out var at) ? Load(cards.file, at.place, at.length) : null;

        /// <summary>The scrolling shop owns these textures and reuses them across cards.</summary>
        internal static Texture2D ShopThumbnail(int category, int id)
        {
            if (items.file != null && items.places.TryGetValue((category, id), out var at))
                return Load(items.file, at.place, at.length);
            return gifts.file != null && gifts.places.TryGetValue((category, id), out at)
                ? Load(gifts.file, at.place, at.length) : null;
        }

        static bool Put(RectTransform rect, Vector2 corner, Album album, int category, int itemId, float most)
        {
            if (album.file == null || !album.places.TryGetValue((category, itemId), out var at)) return false;
            var texture = Load(album.file, at.place, at.length);
            var size = rect.sizeDelta;
            Fill(rect, corner, texture).sizeDelta = new Vector2(texture.width, texture.height) * Mathf.Min(size.x / texture.width, size.y / texture.height, most);
            return true;
        }

        static Texture2D Load(FileStream file, long place, int length, bool small = false, bool closed = true)
        {
            var bytes = new byte[length];
            file.Position = place;
            for (int read = 0; read < bytes.Length;)
            {
                int got = file.Read(bytes, read, bytes.Length - read);
                if (got <= 0) throw new EndOfStreamException("the pictures end too early");
                read += got;
            }
            var texture = new Texture2D(2, 2, TextureFormat.RGBA32, small) { wrapMode = TextureWrapMode.Clamp, mipMapBias = -0.5f };
            texture.LoadImage(bytes, closed);
            return texture;
        }

        static RectTransform Fill(RectTransform rect, Vector2 corner, Texture2D texture)
        {
            var inside = UiKit.At("Image", rect, corner, Vector2.zero, Vector2.zero);
            inside.gameObject.AddComponent<ItemPicture>().texture = texture;
            var image = inside.gameObject.AddComponent<RawImage>();
            image.texture = texture;
            image.raycastTarget = false;
            return inside;
        }

        void OnDestroy() => Destroy(texture);
    }
}
