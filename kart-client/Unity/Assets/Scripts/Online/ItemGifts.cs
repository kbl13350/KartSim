using System.IO;
using UnityEngine;

namespace KartClient
{
    public sealed partial class ItemPicture
    {
        const int Head = 8;

        /// <summary>What can be won or found but is not sold, as the web client's rewards show it (gifts.pak, tools/item_pictures.py); before each picture is its place in the square of 250.</summary>
        static Texture2D Gift(int category, int itemId, out Rect box)
        {
            box = default;
            if (!gifts.places.TryGetValue((category, itemId), out var at)) return null;
            gifts.file.Position = at.place - Head;
            var reader = new BinaryReader(gifts.file);
            box = new Rect(reader.ReadUInt16(), reader.ReadUInt16(), reader.ReadUInt16(), reader.ReadUInt16());
            return Load(gifts.file, at.place, at.length, true);
        }
    }
}
