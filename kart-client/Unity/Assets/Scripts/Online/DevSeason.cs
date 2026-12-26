#if DEVELOPMENT_BUILD || UNITY_EDITOR
using System;
using UnityEngine;
using UnityEngine.InputSystem;

namespace KartClient
{
    /// <summary>The part of the walk through the desktop's pages that opens the windows of the season.</summary>
    static partial class DevOnline
    {
        /// <summary>In the lobby, no window open.</summary>
        static async Awaitable Season(Func<float, Awaitable> wait, Func<string, Awaitable> picture)
        {
            async Awaitable Away(string button)
            {
                await Strike(Key.Escape);
                await Until(() => !Seen(button), "the end of the window with " + button);
            }
            await PressName("▣跑跑通行证", 0);
            await Until(() => Seen("领取所有奖励"), "the pass");
            await wait(1);
            await picture("season-pass.png");
            await Away("领取所有奖励");
            await PressName("任务详情", 0);
            await Until(() => Seen("进入跑跑通行证系统"), "the tasks");
            await wait(0.5f);
            await picture("season-tasks.png");
            await PressName("进入跑跑通行证系统", 0);
            await Until(() => Seen("领取所有奖励"), "the pass, from the tasks");
            await Away("领取所有奖励");

            int opened = 0;
            for (int turn = 0; turn < 4; turn++)
            {
                foreach (var (button, window) in new[] { ("签到任务", "签到任务"), ("在线有礼", "在线有礼"), ("天降财神", "天降财神"), ("合成", "合成"), ("像素娃娃机", "像素娃娃机"), ("繁荣兑换所", "繁荣兑换所"), ("约定", "回归任务"), ("心愿", "回归任务") })
                {
                    if (!Has(button)) continue;
                    int before = Count(window);
                    await PressName(button, 0);
                    await Until(() => Count(window) > before, "the window " + window);
                    await wait(0.8f);
                    await picture($"season-{++opened}.png");
                    await Strike(Key.Escape);
                    await Until(() => Count(window) == before, "the end of the window " + window);
                }
                await PressName("下一页", 0);
            }
            Must(opened >= 6, $"only {opened} events opened");
        }
    }
}
#endif
