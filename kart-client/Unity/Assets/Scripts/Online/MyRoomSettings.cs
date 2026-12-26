using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace KartClient
{
    /// <summary>管理: the settings of the own room while they are changed (my-room-admin.ts).</summary>
    sealed class MyRoomSettings
    {
        public bool locked, etcLocked, chat;
        /// <summary>Of Places and of Songs, which begin with the place's own.</summary>
        public int place, song;
        public readonly string word, etcWord;
        public readonly (string name, JObject entry)[] karts, chosen;
        public static string[] Places => MyRoomBook.Rooms.Select(one => one.title).ToArray();
        public static string[] Songs => MyRoomBook.Songs.Select(one => one.label).Prepend("默认").ToArray();

        public MyRoomSettings(Server server, Func<OwnedItem, string> nameOf)
        {
            var set = server.MyRoom;
            (word, etcWord) = ((string)set["roomPassword"] ?? "", (string)set["etcPassword"] ?? "");
            (locked, etcLocked, chat) = (word != "", etcWord != "", (bool?)set["chatAllowed"] != false);
            place = Array.IndexOf(MyRoomBook.Rooms, MyRoomBook.Room((int?)set["environmentId"] ?? 0));
            song = Math.Max(0, Array.FindIndex(MyRoomBook.Songs, one => one.id == ((int?)set["bgmId"] ?? 0)) + 1);
            // The names must differ; those of karts that are not shown any more are kept beside them.
            var all = server.RoomKarts();
            var names = new List<(string name, JObject entry)> { ("不选择", null) };
            foreach (var (kart, _) in all.Where(one => !server.Hidden(one.kart)))
            {
                string name = nameOf(kart);
                int same = names.Count(one => one.name == name || one.name.StartsWith(name + " ("));
                names.Add((same == 0 ? name : $"{name} ({same + 1})", Entry(kart)));
            }
            karts = names.ToArray();
            var saved = set["displayKarts"] is JArray given ? given.OfType<JObject>().ToArray() : all.Where(one => one.starred).Take(2).Select(one => Entry(one.kart)).ToArray();
            chosen = Enumerable.Range(0, 2).Select(i =>
            {
                if (i >= saved.Length) return karts[0];
                var there = karts.FirstOrDefault(one => one.entry != null && Same(one.entry, saved[i]));
                if (there.entry != null) return there;
                var own = all.FirstOrDefault(one => Same(Entry(one.kart), saved[i])).kart;
                return (name: $"{(own != null ? nameOf(own) : "#" + (int?)saved[i]["itemId"])}（当前保留 {i + 1}）", entry: saved[i]);
            }).ToArray();
        }

        static JObject Entry(OwnedItem kart)
        {
            var entry = new JObject { ["category"] = Server.KartSlot, ["itemId"] = kart.itemId, ["serial"] = 0 };
            if (kart.itemId == 0 && !string.IsNullOrEmpty(kart.systemKey)) entry["systemKart"] = kart.systemKey;
            return entry;
        }

        static bool Same(JToken one, JToken other) => (int?)one["itemId"] == (int?)other["itemId"] && ((string)one["systemKart"] ?? "") == ((string)other["systemKart"] ?? "");

        /// <summary>One of the karts at one of the two places; it does not stand at both.</summary>
        public void Show(int slot, int kart)
        {
            chosen[slot] = karts[kart];
            if (kart > 0 && chosen[1 - slot].name == karts[kart].name) chosen[1 - slot] = karts[0];
        }

        public JObject Changes(string typed, string etcTyped)
        {
            var shown = new JArray();
            foreach (var (_, entry) in chosen) if (entry != null && !shown.Any(one => Same(one, entry))) shown.Add(entry);
            return new JObject
            {
                ["environmentId"] = MyRoomBook.Rooms[place].id, ["chatAllowed"] = chat, ["bgmId"] = song == 0 ? 0 : MyRoomBook.Songs[song - 1].id, ["displayKarts"] = shown,
                ["roomPassword"] = locked ? typed : "", ["etcPassword"] = etcLocked ? etcTyped : "",
            };
        }
    }
}
