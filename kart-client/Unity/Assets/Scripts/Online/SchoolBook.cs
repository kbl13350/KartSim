using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // tools/school_content.py
    [Serializable] public class PackText { public string name, text; }
    public partial class PackDocument
    {
        public PackRun[] files;
        public PackText[] texts;
        /// <summary>The chapters of 故事模式 as one JSON text (StoryBook.cs).</summary>
        public string story;
    }
#pragma warning restore 0649

    /// <summary>One of the packs of the lessons and the story: pictures (without the end of their file name), recordings and words by their names.</summary>
    sealed class SchoolPack
    {
        static readonly Dictionary<string, SchoolPack> open = new();

        public readonly PackData Data;
        readonly Dictionary<string, PackBlob> files = new();
        readonly Dictionary<string, string> texts = new();
        readonly Dictionary<string, Texture2D> pictures = new();

        readonly string folder;

        SchoolPack(string folder, PackData data)
        {
            this.folder = folder;
            Data = data;
            foreach (var file in data.Document.files ?? Array.Empty<PackRun>()) files[Path.GetExtension(file.name) is ".png" or ".jpg" ? Path.GetFileNameWithoutExtension(file.name) : file.name] = file.data;
            foreach (var text in data.Document.texts ?? Array.Empty<PackText>()) texts[text.name] = text.text;
        }

        public static async Awaitable<SchoolPack> Open(string name, string server)
        {
            if (open.TryGetValue(name, out var known)) return known;
            if (name == "chapters") await LocaleArt.OpenCards();
            var data = await Content.Get("solo", Content.Solo(name) ?? throw new InvalidDataException($"资源目录里没有 {name}"), server);
            return open.TryGetValue(name, out known) ? known : open[name] = new SchoolPack(name, data);
        }

        /// <summary>One that is there already, or null.</summary>
        public static SchoolPack Of(string name) => open.GetValueOrDefault(name);

        /// <summary>Its pictures go, when its page does.</summary>
        public static void Close(string name)
        {
            if (!open.Remove(name, out var pack)) return;
            foreach (var picture in pack.pictures.Values) UnityEngine.Object.Destroy(picture);
        }

        public bool Has(string name) => files.ContainsKey(name);
        public byte[] File(string name) => files.TryGetValue(name, out var file) ? Data.Bytes(file).ToArray() : throw new InvalidDataException($"缺少 {name}");
        public string Text(string name) => GameLanguage.Translate(texts.GetValueOrDefault(name, ""));

        /// <summary>null when there is none.</summary>
        public Texture2D Picture(string name)
        {
            if (name == null) return null;
            if (pictures.TryGetValue(name, out var known)) return known;
            if (!files.TryGetValue(name, out var file)) return pictures[name] = null;
            var picture = new Texture2D(2, 2, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp, name = name };
            LocaleArt.Fill(picture, "pack/" + folder + "/" + name, Data.Bytes(file).ToArray());
            return pictures[name] = picture;
        }
    }

    /// <summary>The pack of 驾照考试, which has also what every mission needs.</summary>
    static class SchoolBook
    {
        public const string Name = "school";
        public static async Awaitable<SchoolPack> Open(string server) => await SchoolPack.Open(Name, server);
        public static async Awaitable<PackData> Pack(string server) => (await Open(server)).Data;
        /// <summary>What a course has to shoot at; none on most.</summary>
        public static PackTarget[] Targets(string track) => Array.Find(SchoolPack.Of(Name).Data.Document.targets, one => one.track == track)?.targets ?? Array.Empty<PackTarget>();
    }
}
