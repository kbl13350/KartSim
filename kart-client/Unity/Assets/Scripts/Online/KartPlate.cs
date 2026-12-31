using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// The number plate in a kart's picture. The web client lays the worn one into it (`vw` in its formats.js); in our packs the
    /// plain one, "SIM", lies there already, but not on karts with a plate of their own.
    /// </summary>
    static class KartPlate
    {
        public const int Slot = 4;
        const int Width = 45, Height = 20, Columns = 16;

        /// <summary>The plates by the shop's numbers, the plain one as 0 (tools/webui_garage.py); null without the web client's pictures.</summary>
        static Dictionary<int, Color32[]> plates;

        public static async Awaitable Prepare()
        {
            if (WebUi.Wanted || plates != null) return;
            try
            {
                await Garage.Open();
                if (plates == null) Open(Garage.PlateSheet());
            }
            catch (Exception error) when (error is IOException or InvalidDataException)
            {
                Debug.LogWarning($"plates: {error.Message}");
            }
        }

        static void Open(byte[] png)
        {
            // Older mobile bundles lack both the sheet and its index. Keep the plain plate on those builds.
            plates = new();
            if (png == null || Garage.Book.plates == null) return;
            var sheet = new Texture2D(2, 2, TextureFormat.RGBA32, false, true);
            if (!sheet.LoadImage(png, false) || sheet.width < Width * Columns || sheet.height < (Garage.Book.plates.Length / Columns + 1) * Height)
            {
                UnityEngine.Object.Destroy(sheet);
                return;
            }
            var pixels = sheet.GetPixels32();
            for (int i = 0; i <= Garage.Book.plates.Length; i++)
            {
                var one = plates[i == 0 ? 0 : Garage.Book.plates[i - 1]] = new Color32[Width * Height];
                int first = (sheet.height - (i / Columns + 1) * Height) * sheet.width + i % Columns * Width;
                for (int row = 0; row < Height; row++) Array.Copy(pixels, first + row * sheet.width, one, row * Width, Width);
            }
            UnityEngine.Object.Destroy(sheet);
        }

        public static void Lay(Texture2D picture, int plate)
        {
            if (plates == null && WebUi.Wanted) Open(WebUi.Has("garage/plates") ? File.ReadAllBytes(WebUi.PathOf("garage/plates.png")) : null);
            if (plate == 0 || plates == null || !plates.TryGetValue(plate, out var worn)) return;
            var (pixels, plain, width) = (picture.GetPixels32(), plates[0], picture.width);
            bool Plain(int first)
            {
                for (int row = 0; row < Height; row++)
                    if (!pixels.AsSpan(first + row * width, Width).SequenceEqual(plain.AsSpan(row * Width, Width))) return false;
                return true;
            }
            for (int y = 0; y + Height <= picture.height; y++)
                for (int x = 0; x + Width <= width; x++)
                    if (Plain(y * width + x))
                        for (int row = 0; row < Height; row++) Array.Copy(worn, row * Width, pixels, (y + row) * width + x, Width);
            picture.SetPixels32(pixels);
        }
    }
}
