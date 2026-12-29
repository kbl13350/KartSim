using System.Collections.Generic;
using System.IO;
using System.Text;
using Newtonsoft.Json;
using UnityEngine;

namespace KartClient
{
    /// <summary>Pictures that come with the app in one file: the length of the index, the index (name: place and length) and the pictures one after the other.</summary>
    sealed class PicturePak
    {
        readonly string file;
        Dictionary<string, int[]> places;
        FileStream source;
        long start;
        readonly Dictionary<string, Texture2D> known = new();

        public PicturePak(string file) => this.file = file;

        public async Awaitable Open()
        {
            if (source != null) return;
            var path = await GamePack.LocalFile(file);
            if (source != null) return;
            var opened = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read);
            using var reader = new BinaryReader(opened, Encoding.UTF8, true);
            places = JsonConvert.DeserializeObject<Dictionary<string, int[]>>(Encoding.UTF8.GetString(reader.ReadBytes(reader.ReadInt32())));
            (start, source) = (opened.Position, opened);
        }

        public bool Has(string name) => places != null && places.ContainsKey(name);

        public byte[] Read(string name)
        {
            if (source == null || !places.TryGetValue(name, out var at)) return null;
            var bytes = new byte[at[1]];
            source.Position = start + at[0];
            for (int read = 0; read < bytes.Length;)
                read += source.Read(bytes, read, bytes.Length - read) is > 0 and var got ? got : throw new EndOfStreamException(file);
            return bytes;
        }

        /// <summary>Null for what is not in it.</summary>
        public Texture2D this[string name]
        {
            get
            {
                if (known.TryGetValue(name, out var picture)) return picture;
                var bytes = Read(name);
                if (bytes == null) return null;
                picture = new Texture2D(2, 2, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp, name = name };
                LocaleArt.Fill(picture, "mobile/" + Path.GetFileNameWithoutExtension(file) + "/" + name, bytes);
                return known[name] = picture;
            }
        }

        /// <summary>Frees the memory; what is asked for again is read again.</summary>
        public void Forget()
        {
            foreach (var picture in known.Values) Object.Destroy(picture);
            known.Clear();
        }
    }
}
