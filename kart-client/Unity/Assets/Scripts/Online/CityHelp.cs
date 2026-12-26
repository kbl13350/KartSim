using System.Collections.Generic;
using UnityEngine.InputSystem;

namespace KartClient
{
    /// <summary>What 操作说明 says (city-help-window.ts): three pages of keys, or on the phone of buttons, and what they do.</summary>
    static class CityHelp
    {
        public sealed class Row { public string[] keys; public string text; public bool topic; }
        public sealed class Page { public string title, note; public Row[] rows; }

        static Row Of(string text, params string[] keys) => new() { keys = keys, text = text };
        static Row Topic(string topic, string text) => new() { keys = new[] { topic }, text = text, topic = true };

        static readonly Row[] works =
        {
            Topic("送货", "把东西送到收件人那里，收件人头顶有金色“?”，到旁边自动交货"),
            Topic("载客", "乘客坐进你的后座：别撞车、别开太快，满意度越高小费越多；中途下车或乘客不满就失败"),
            Topic("收集", "开到 M 地图上标“★”的地方自动收集，收齐后交给收件人"),
            Topic("寻物", "在 M 地图的圆圈范围里找，信号格越多离东西越近，开到旁边就找到，再交给收件人"),
            Topic("限制", "限速、小心驾驶（碰撞次数）、限时：限制越难，报酬倍率越高；违反限制屏幕中间会弹出“失败”"),
        };
        const string Pay = "报酬按路程算，完成后结算金币和经验，每天前 50 个任务有报酬。传送、拖车或离开卡丁城会让任务作废。";
        const string Tank = "开车会耗油，右下角显示油量和还能开多远；城里有 7 个加油站，地图上的油泵图标就是。";

        /// <summary>`bound`: the name of the key for one of the 22 things one can do in a race.</summary>
        public static Page[] Pages(System.Func<int, string> bound) => new[]
        {
            new Page
            {
                title = "驾驶",
                rows = new[]
                {
                    Of("前进 / 刹车、倒车", bound(2), bound(3)), Of("左右转向", bound(0), bound(1)), Of("漂移：转弯时按住，攒氮气", bound(4)), Of("使用氮气加速（氮气条攒满后）", bound(5)),
                    Of("EX 瞬间加速", bound(8), bound(20)), Of("复位：回到最近的路上（卡住、掉进水里时用）", bound(9)), Of("打开聊天框，和同一线路的玩家说话", "Enter"), Of("连按两次 Esc，离开卡丁城回到大厅", "Esc ×2"),
                },
                note = "驾驶键位按“设置 → 按键”里的设置显示，可以随时修改。卡丁城没有终点，随便开；城里的 NPC 都遵守交通规则。",
            },
            new Page
            {
                title = "城市",
                rows = new[]
                {
                    Of("下车步行（车速低于 12 km/h）；走到车旁按 E 上车，别人的车有空位也能坐后座", "E"), Of("步行时走路（也可以用方向键），按住 Shift 跑步，R 回到路上", "W", "A", "S", "D"),
                    Of("给自己的车上锁 / 解锁，上锁后别人不能上车", "L"), Of("卡丁城地图：滚轮或 ＋/－ 缩放、拖动平移，点击地图自动导航，小地图显示绿色路线", "M"),
                    Of("打开车库换车、换装（要坐在自己车的驾驶座上）", "G"), Of("在加油站停车后加油；油箱空了在原地叫道路救援", "F"),
                    Of("收音机：光线飞车电台的 22 首韩国歌曲，点歌、开关、随机播放（音量跟设置里的背景音乐）", "P"), Of("开车时直接换收音机的下一首 / 上一首", "N", "B"), Of("打开这页操作说明", "H", "F1"),
                },
                note = Tank,
            },
            new Page
            {
                title = "任务",
                rows = new List<Row>(works) { Of("任务中再找委托人按 T 可以放弃任务", "T") }.Prepended(Of("走近任务点人物（头顶金色“!”）按 T 对话，听完委托后在任务卡上按“开始”接任务", "T")),
                note = Pay,
            },
        };

        /// <summary>The same for the phone, which has buttons in the place of the keys.</summary>
        public static readonly Page[] Touch =
        {
            new()
            {
                title = "驾驶",
                rows = new[]
                {
                    Of("起步后车会自动前进；左边的箭头转向，右边是漂移、氮气和刹车", "按钮"), Of("停车 / 起步（刹停后也会停着，用氮气也能起步）", "停车"), Of("复位：回到最近的路上（卡住、掉进水里时用）", "复位"), Of("和同一线路的玩家说话", "聊天"), Of("打开卡丁城菜单，从那里离开卡丁城", "菜单"),
                },
                note = "卡丁城没有终点，随便开；城里的 NPC 都遵守交通规则。",
            },
            new()
            {
                title = "城市",
                rows = new[]
                {
                    Of("下车步行（车速低于 12 km/h）；走到车旁按“上车”，别人的车有空位也能坐后座", "下车"), Of("步行时推摇杆走路，推到底跑步", "摇杆"), Of("给自己的车上锁 / 解锁，上锁后别人不能上车", "上锁"),
                    Of("卡丁城地图：双指缩放、拖动平移，点击地图自动导航，小地图显示绿色路线", "地图"), Of("打开车库换车、换装（要坐在自己车的驾驶座上）", "车库"), Of("在加油站停车后加油；油箱空了在原地叫道路救援", "加油"),
                    Of("收音机：光线飞车电台的 22 首韩国歌曲，点歌、开关、随机播放", "收音机"),
                },
                note = Tank,
            },
            new()
            {
                title = "任务",
                rows = new List<Row>(works).ToArray().Prepended(Of("走近任务点人物（头顶金色“!”）按“对话”，听完委托后在任务卡上按“接受任务”", "对话")),
                note = Pay,
            },
        };

        static Row[] Prepended(this IEnumerable<Row> rows, Row first) { var all = new List<Row> { first }; all.AddRange(rows); return all.ToArray(); }

        /// <summary>A key on a cap (keyboardLabel, SHORT).</summary>
        public static string Cap(Key key) => key switch
        {
            Key.UpArrow => "↑", Key.DownArrow => "↓", Key.LeftArrow => "←", Key.RightArrow => "→", Key.LeftShift => "Shift", Key.RightShift => "右 Shift", Key.LeftCtrl => "Ctrl", Key.RightCtrl => "右 Ctrl",
            Key.LeftAlt => "Alt", Key.RightAlt => "右 Alt", Key.Space => "空格", _ => key.ToString(),
        };
    }
}
