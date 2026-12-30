using System;
using System.Collections.Generic;
using System.Linq;
using static KartClient.InventoryTabs;

namespace KartClient
{
    class OwnedItem
    {
        public int category, itemId, quantity = 1, kartType = 0;
        public long expiresAt;
        public string systemKey = "";
    }

    class Server
    {
        public const int KartSlot = 3;
        public readonly List<OwnedItem> Owned = new();
        public bool Hidden(OwnedItem one) => false;
        public bool IsFavorite(OwnedItem one) => false;
    }

    static class GameLanguage
    {
        public static string Translate(string text) => text == "红色名字喷漆" ? "Red Name Paint" : text;
    }

    class InventoryCheck
    {
        const long Now = 1000;
        readonly Server server = new();
        readonly Dictionary<int, OwnedItem> changes = new();
        int shelf, part;
        string find = "";
        bool Wearing(OwnedItem one) => one.category == 31 && one.itemId == 1;
        OwnedItem Named(OwnedItem one) => one;
        string NameOf(OwnedItem one) => one.itemId == 1 ? "红色名字喷漆" : "特殊名字喷漆";
        bool Matches(string text, string word) => text.IndexOf(word, StringComparison.OrdinalIgnoreCase) >= 0;

        // DesktopThings filters

        static void Check(bool ok, string reason) { if (!ok) throw new Exception(reason); }
        static void Main() => new InventoryCheck().Run();

        void Run()
        {
            while (Console.ReadLine() is string row)
            {
                var pair = row.Split(' ');
                server.Owned.Add(new OwnedItem { category = int.Parse(pair[0]), itemId = int.Parse(pair[1]) });
            }
            var seen = new HashSet<OwnedItem>();
            for (shelf = 1; shelf < Shelves.Length; shelf++)
                if (shelf != Used) foreach (var one in Things())
                    Check(seen.Add(one), $"Duplicate {one.category}:{one.itemId}");
            foreach (var one in server.Owned)
            {
                Check(seen.Contains(one), $"No desktop tab for {one.category}:{one.itemId}");
                if (!IsCounted(one.category))
                    Check(Kinds.Count(k => k.category == one.category) == 1, $"Missing phone category {one.category}");
            }
            Check(Shelves[Shelf(21)].name == "角色" && Shelves[Shelf(12)].name == "装备", "Pet or headphones");
            shelf = Shelf(31);
            Check(Shelves[shelf].name == "装饰", "Name paint is a decoration");
            part = Array.FindIndex(Shelves[shelf].parts, tab => tab.name == "车手颜色");
            var paint = Things();
            Check(paint.Length > 0 && paint.All(o => o.category == 31), "Mixed name and kart paints");
            var red = paint.Single(o => o.itemId == 1);
            var special = paint.Single(o => o.itemId == 6);
            server.Owned.RemoveAll(o => o.category == 31 && o != red && o != special);
            red.expiresAt = Now + 1;
            find = "red paint";
            Check(Things().Single() == red, "Localized search");
            find = "";
            (shelf, part) = (Used, 0);
            Check(Things().Single() == red, "Equipped after login");
            changes[31] = special;
            Check(Things().Single() == special, "Preview replacement");
            changes[31] = null;
            Check(Things().Length == 0, "Preview removal");
            red.expiresAt = Now;
            shelf = Shelf(31);
            Check(Things().Where(o => o.category == 31).Single() == special, "Rental expired, permanent retained");
        }
    }
}
