using System.Collections.Generic;
using System.IO;
using Newtonsoft.Json;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in from solo.json (tools/webui_solo.py)
    /// <summary>A word of a page: the left end of its base line, `apart` more pixels between the letters, `rim` its dark edge.</summary>
    public sealed class SoloWord { public string text; public float x, line, px, apart, rim; public int color; }
    public sealed class SoloButton { public string key, label, picture; public float[] at; }
    public sealed class SoloGroup
    {
        public string id, type, token;
        public bool item;
        public int card, level;
        public string[] tracks, shown;
        /// <summary>The name of a room's own card; null: by its kind.</summary>
        [JsonIgnore] public string named;
        /// <summary>As ui/track-picker-window.ts names them.</summary>
        public string Title => named ?? (token == "speedAllRandom_TimeAttack@zz" ? "竞速随机" : type switch
        {
            "hot1" => "人气随机（极易）", "hot2" => "人气随机（简单）", "hot3" => "人气随机（普通）", "hot4" => "人气随机（困难）", "hot5" => "人气随机（极难）",
            "all" => "全部随机", "speedAll" => "竞速随机", "clubSpeed" => "专业竞速随机", "new" => "新图随机", "reverse" => "反方向随机", "crazy" => "疯狂随机",
            _ => $"{type}:{level}",
        });
    }
    public sealed class SoloKey { public int index, code, pad; public string title; }
    /// <summary>`key` is Unity's name of it.</summary>
    public sealed class SoloKeyName { public int code; public string name, key; public bool allowed; }
    public sealed class SoloSpeed { public int speed; public string name; public bool available; }
    public sealed class SoloSettings
    {
        /// <summary>By page: the places of what is live on it, by kind and name, and those where it is pressed.</summary>
        public Dictionary<string, Dictionary<string, float[]>> places, controls;
        public Dictionary<string, string> words;
        public string[] pads;
        public SoloKey[] keys;
        public SoloKeyName[] names;
        public Dictionary<string, SoloSpeed[]> speeds;
        public GameOptions defaults;
        /// <summary>The key list's place, and how high all of it is.</summary>
        public float[] keyView, refused;
        /// <summary>The place of the sample picture, which 加速模糊效果 blurs.</summary>
        public float[] blur;
        public float minimum;
    }
    public sealed class SoloData
    {
        public Dictionary<string, float[]> plates;
        public Dictionary<string, SoloWord[]> words;
        public Dictionary<string, SoloButton[]> menus;
        public Dictionary<string, float[]> notice;
        /// <summary>The colours of 确认 and 取消 at rest, under the mouse, pressed.</summary>
        public Dictionary<string, int[]> ink;
        public float[] banner;
        /// <summary>The least height of a random card's list of tracks.</summary>
        public float described;
        public ThemeEntry[] themes;
        public SoloGroup[] groups;
        public Dictionary<string, string> said;
        public float[] minimum;
        public SoloSettings settings;
    }
#pragma warning restore 0649

    /// <summary>The single player pages' parts and words, taken from the web client.</summary>
    static class Solo
    {
        static SoloData data;
        public static SoloData Data => data ??= JsonConvert.DeserializeObject<SoloData>(File.ReadAllText(Path.Combine(WebUi.Folder, "solo/solo.json")));

        /// <summary>The menus are there in both sizes: the browser paints its small pictures as they are as long as the window is not larger than the stage.</summary>
        public static string Menu(Transform on, string name) => $"solo/{(on.lossyScale.x < 1.001f ? "1/" : "")}menu-{name}";

        /// <summary>A page's picture where it stands, gone with it; it takes the clicks. Its words are drawn over it.</summary>
        public static RectTransform Page(Transform parent, string name, bool words = true, string picture = null)
        {
            var at = Data.plates[name];
            var image = WebUi.Draw(parent, (picture ?? "solo/" + name) + ".png", at[0], at[1], at[2], at[3], false);
            image.raycastTarget = true;
            if (words && Data.words.TryGetValue(name, out var all))
                foreach (var word in all)
                {
                    var text = WebParts.Word(parent, word.text, word.x, word.line, word.px, word.color, apart: word.apart);
                    if (word.rim > 0) text.Rimmed(word.rim);
                }
            return image.rectTransform;
        }
    }
}
