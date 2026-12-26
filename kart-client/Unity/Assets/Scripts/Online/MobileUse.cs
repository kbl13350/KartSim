using System;
using System.Linq;
using UnityEngine;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>What is used up in 仓库 of the phone: boxes, 情书 and 戒指.</summary>
    partial class OnlinePages
    {
        const int Couples = 23, Boxes = 24, LoveLetter = 4, Ring = 5;

        static bool Usable(OwnedItem owned) => owned.category == Boxes || owned.category == Couples && owned.itemId is LoveLetter or Ring;

        void Use(ShopItem item, OwnedItem owned, Action refresh)
        {
            Close();
            var on = page;
            if (owned.category == Couples)
            {
                var pair = Pair(() => page == on);
                pair.Broken = refresh;
                if (owned.itemId == Ring) pair.Break(); else pair.Take(null, null);
                return;
            }
            Run(async () =>
            {
                string request = Guid.NewGuid().ToString();
                if (!await Answer(item.name, "确定开启吗？\n开启时将消耗一个相应道具。", "开启", "取消")) return;
                BoxReward[] rewards;
                try { rewards = await server.OpenBox(owned.itemId, request); }
                catch (ServerException refused) when (refused.Code is "LOTTERY_NOT_IN_PERIOD" or "ITEM_NOT_ENOUGH" or "NEED_OTHER_ITEM")
                {
                    Tell(refused.Code == "LOTTERY_NOT_IN_PERIOD" ? "不在使用期之内" : $"{item.name}的数量不足，无法使用");
                    return;
                }
                await server.LoadOwned();
                if (page != on) return;
                refresh();
                var card = Window(item.name, Over(shade, shade), new Vector2(960, 560));
                float wide = 880f / Mathf.Max(1, rewards.Length);
                for (int i = 0; i < rewards.Length; i++)
                    ItemPicture.Show(card, TopLeft, new Vector2(40 + i * wide + (wide - 200) / 2, -100), new Vector2(200, 180), rewards[i].category, rewards[i].itemId, rewards[i].category == Server.KartSlot ? "kart" : "etc");
                Label($"恭喜你！获得了 {string.Join("、", rewards.Select(reward => reward.Text))}道具", card, TopLeft, new Vector2(40, -300), new Vector2(880, 110), 28, TextAnchor.MiddleCenter, Ink).Fitted();
                Push(card, "确定", Bottom, new Vector2(0, 30), new Vector2(300, 88), Look.Main, 36, Close);
            });
        }
    }
}
