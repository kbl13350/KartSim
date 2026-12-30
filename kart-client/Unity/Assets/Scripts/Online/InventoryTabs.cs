using System.Collections.Generic;

namespace KartClient
{
    /// <summary>The desktop tabs and phone filters share the same equipment slots.
    /// A slot can be worn and saved even when it has no model in a race.</summary>
    static class InventoryTabs
    {
        public const int Karts = 1, Used = 4, Counted = 6;
        public static readonly (string name, (string name, int category, int type)[] parts)[] Shelves =
        {
            ("★星标道具", new[] { ("全部", 0, 0) }),
            ("卡丁车", new[] { ("全部", 0, 0), ("道具", Server.KartSlot, 1), ("竞速", Server.KartSlot, 2), ("经典测试", -1, 0) }),
            ("角色", new[] { ("全部", 0, 0), ("角色", 1, 0), ("宠物", 21, 0), ("飞行宠物", 52, 0) }),
            ("装备", new[] { ("全部", 0, 0), ("电磁波头带", 11, 0), ("气球", 9, 0), ("防尘眼镜", 8, 0), ("手杖", 16, 0),
                ("耳机", 12, 0), ("加成", 32, 0), ("贴花", 20, 0), ("道具皮肤卡", 58, 0), ("仪表盘", 61, 0) }),
            ("使用", new[] { ("全部", 0, 0) }),
            ("装饰", new[] { ("全部", 0, 0), ("炫光", 26, 0), ("喷漆", 2, 0), ("车手颜色", 31, 0), ("染色剂", 70, 0),
                ("漂移痕迹", 27, 0), ("车牌", 4, 0), ("服装", 18, 0), ("车手栏背景", 71, 0) }),
            ("精品道具", new[] { ("全部", 0, 0) }),
        };

        public static readonly (int category, string name)[] Kinds;
        static readonly Dictionary<int, int> byCategory = new();

        static InventoryTabs()
        {
            // Karts have one slot with several type filters on desktop.
            var kinds = new List<(int, string)> { (Server.KartSlot, Shelves[Karts].name) };
            byCategory.Add(Server.KartSlot, Karts);
            for (int i = 0; i < Shelves.Length; i++)
            {
                if (i == Karts) continue;
                foreach (var (name, category, _) in Shelves[i].parts)
                {
                    if (category <= 0) continue;
                    byCategory.Add(category, i);
                    kinds.Add((category, category switch { 11 => "头饰", 8 => "眼镜", _ => name }));
                }
            }
            Kinds = kinds.ToArray();
        }

        public static int Shelf(int category) => byCategory.TryGetValue(category, out int shelf) ? shelf : -1;
        public static bool IsCounted(int category) => category is 7 or 23 or 24 or 34 or 56 or 62 or 67;
    }
}
