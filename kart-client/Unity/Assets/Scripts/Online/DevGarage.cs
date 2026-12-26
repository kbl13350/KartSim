#if DEVELOPMENT_BUILD || UNITY_EDITOR
using System;
using System.Globalization;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    static partial class DevOnline
    {
        /// <summary>The window 我的物品 with a new account's few things.</summary>
        static async Awaitable WalkThings(Func<string, Awaitable> picture)
        {
            await PressName("我的物品", 0);
            await Until(() => Sees("没有登记在星标道具中的道具。"), "my things without a star");
            await Seconds(1);
            await picture("items-empty.png");
            string[] tabs = { "卡丁车", "角色", "装备", "使用", "装饰", "精品道具" };
            for (int i = 0; i < tabs.Length; i++)
            {
                await PressName(tabs[i], 0);
                await Until(() => Living() is var (there, all) && there == all, "the living things of " + tabs[i]);
                await Seconds(0.4f);
                await picture($"items-{i + 1}.png");
            }
            await PressName("卡丁车", 0);
            await PressName("★", 0);
            await Until(() => Sees("已在星标道具中添加。"), "the star on a thing");
            await picture("items-star.png");
            await PressName("★星标道具", 0);
            Must(Has("练习用卡丁车 V1") && !Has("皮蛋"), "only the thing with a star");
            await PressName("★", 0);
            await Until(() => Sees("已从星标道具中删除。") && !Has("★"), "the star taken off");
            await PressName("卡丁车", 0);
            await PressName("竞速", 0);
            Must(Has("练习用卡丁车 V1"), "the practice kart is one for speed");
            await PressName("道具", 0);
            Must(!Has("练习用卡丁车 V1"), "the practice kart is none for items");
            await PressName("全部", 0);
            await PressName("搜索", 0);
            Must(!Sees("请输入道具名称"), "no hint before the mouse is over the field");
            await Click(1400, 149);
            await Until(() => Sees("请输入道具名称"), "the hint at the search");
            await Point(Aside.x, Aside.y);
            Must(!Sees("请输入道具名称"), "the hint goes with the mouse");
            Type("搜索物品", "没有这个名字");
            await PressName("搜索", 0);
            Must(!Has("练习用卡丁车 V1"), "the search finds nothing");
            Type("搜索物品", "v1 练习");
            await PressName("搜索", 0);
            Must(Has("练习用卡丁车 V1"), "the search takes the words one by one");
            await picture("items-search.png");
            await PressName("取消", 0);
        }

        static (int there, int all) Living() => UnityEngine.Object.FindObjectsByType<LiveCards>().Select(one => one.Dev).Aggregate((there: 0, all: 0), (sum, one) => (sum.there + one.there, sum.all + one.all));

        /// <summary>The phone's garage (MobileGarage.cs) with a kart that may be changed: a part, the levels, the workshop, taking apart. Ends on the page it began with.</summary>
        static async Awaitable WalkBench(Func<string, Awaitable> picture)
        {
            void BackKey() => UnityEngine.Object.FindObjectsByType<Button>().First(button => button.name == "ui_back").onClick.Invoke();
            await Press("部件");
            await Until(() => Seen("已装引擎"), "the parts of the kart");
            await picture("garage-parts.png");
            await Press("迅 稀有 引擎 10");
            await Press("装备");
            await picture("garage-ask.png");
            BackKey();
            await Frames(3);
            Must(!Seen("是") && Seen("取消预览"), "the way back closes the question and stays with the part that is tried");
            await Press("装备");
            await Press("是");
            await Until(() => !Seen("取消预览") && Sees("1186"), "the part to be kept");
            await Press("拆除");
            await Press("确定");
            await Until(() => !Sees("1186"), "the kart's own engine again");
            await PressName("已装车膜", 0);
            await picture("garage-coats.png");
            await Press("更换车辆");
            Must(Sees("搜索车辆"), "the list of karts");
            await picture("garage-karts.png");
            await Strike(Key.Escape);
            Must(!Sees("搜索车辆") && Seen("已装引擎"), "Escape closes the list of karts and stays in the garage");
            await Press("升级");
            await Until(() => Seen("车辆强化"), "the levels");
            await picture("garage-level.png");
            await Press("车辆强化");
            await picture("garage-prepare.png");
            await Press("开始升级");
            await Until(() => Seen("确认"), "the result of the level");
            await picture("garage-result.png");
            await Press("确认");
            await Press("车辆改装");
            await Until(() => Sees("当前车辆未满足"), "the workshop, which is not for this kart");
            await picture("garage-factory.png");
            await Press("分解");
            await Until(() => Seen("开始分解"), "the karts to take apart");
            await picture("garage-scrap.png");
            await Press("兑换部件碎片");
            await picture("garage-exchange.png");
            await Strike(Key.Escape);
            await Press("部件列表");
            await picture("garage-scrap-parts.png");
            await Press("卡丁车");
            await Until(() => Sees("使用中"), "the karts again");
        }

        /// <summary>The garage's pages with a new account's karts: 疾影 迅 and the practice kart.</summary>
        static async Awaitable WalkGarage(Func<string, Awaitable> picture)
        {
            Must(Garage.Check() == 0, "the numbers of all karts as in the web client's garage");
            await PressName("车库", 0);
            await PressName("疾影 迅", 0);
            await Point(1290, 400, -1);  // the third row and on
            await Point(Aside.x, Aside.y);
            await Seconds(2);
            var part = Garage.In(Garage.Kart(1587), new GarageBuild(), 0);
            Must(Has("已装备 " + Garage.NameOf(part)), "the part that sits in the kart is marked without the mouse");
            await picture("garage.png");
            await Point(1115, 250);
            await Until(() => Has("取消预览"), "the comparison with the part under the mouse");
            await picture("garage-compare.png");
            await Point(1115, 308);
            Must(!Has("取消预览"), "no comparison from the button of the part");
            await Point(Aside.x, Aside.y);
            await PressName("变形预览", 0);
            bool Burning() => Shown().Burning;
            Must(!Burning(), "no flames before the kart is open");
            await Until(Burning, "the flames of the open kart");
            await Seconds(0.75f);
            await picture("garage-open.png");
            await Strike(Key.Escape);
            Must(Has("变形预览") && !Has("车膜"), "Escape neither leaves the garage nor closes the kart");
            await Until(() => !Burning(), "the end of the flames");
            await PressName("变形预览", 0);
            await PressName("竞速", 0);
            Must(Has("练习用卡丁车 V1"), "the practice kart is one for speed in the garage too");
            await PressName("全部", 0);
            await WalkLooks(picture, Burning);
            await PressName("练习用卡丁车 V1", 0);
            await Until(() => Sees("练习车不支持"), "the practice kart");
            await Seconds(0.5f);
            await picture("garage-practice.png");
            await PressName("疾影 迅", 0);
            Must(Sees("外观部件已更新并立即生效。"), "the last sentence stays when another kart is chosen");
            Type("搜索车辆", Garage.Kart(1587).inside);
            await Seconds(0.5f);
            Must(Has("疾影 迅") && !Has("练习用卡丁车 V1"), "the search knows a kart's inner name");
            Type("搜索车辆", "没有这个名字");
            await PressName("升级", 0);
            await Seconds(1.5f);
            Must(!Has("疾影 迅") && Sees("疾影 迅") && Has("车辆强化"), "the first kart that can be made better, though the search hides it");
            await picture("garage-level-hidden.png");
            await PressName("清除搜索", 0);
            await Seconds(0.5f);
            await picture("garage-level.png");
            await PressName("车辆强化", 0);
            await PressName("一键升满", 0);
            await Seconds(0.5f);
            await picture("garage-prepare.png");
            await PressName("开始升级", 0);
            await Until(() => Has("确认"), "the result of the levels");
            await Seconds(3);
            await picture("garage-result.png");
            await PressName("确认", 0);
            await Seconds(0.5f);
            Must(!UnityEngine.Object.FindObjectsByType<Button>().First(button => button.name == "车辆强化").interactable, "no way beyond level 5");
            for (int i = 1; i <= 3; i++) await PressName("增加" + i, 0);
            await Seconds(1);
            await picture("garage-level5.png");
            await PressName("更换1", 0);
            await Seconds(0.5f);
            await picture("garage-skills.png");
            await Strike(Key.Escape);
            await PressName("分解", 0);
            await Seconds(0.5f);
            await picture("garage-scrap.png");
            await PressName("兑换部件碎片", 0);
            await Seconds(0.5f);
            await PressName("V1普通部件", 0);
            await Until(() => Sees("因部件碎片不足兑换失败"), "no part without pieces");
            await picture("garage-exchange.png");
            await Strike(Key.Escape);
            await PressName("车辆改装", 0);
            await Seconds(1);
            await picture("garage-factory.png");
            await PressName("改装车间 教程", 0);
            await Seconds(0.5f);
            await picture("garage-tutorial.png");
            await Strike(Key.Escape);
            await PressName("部件", 0);
            await PressName("疾影 迅", 0);
            await PressName("恢复原装", 0);
            await Strike(Key.Escape);
            await Frames(3);
            Must(Easel.DevMarked == "恢复原装", "the frame around the button whose window a key has closed");
            await picture("garage-marked.png");
            await PressName("恢复原装", 0);
            await picture("garage-ask.png");
            await PressName("确定", 0);
            await Until(() => Sees("已恢复原装并立即生效。"), "the kart as it came");
            await Seconds(1);
            await picture("garage-reset.png");
            await PressName("大厅", 0);
        }

        /// <summary>The kart on the stage, not one of the cards.</summary>
        static KartView Shown() => UnityEngine.Object.FindObjectsByType<KartView>().FirstOrDefault(one => !one.OnCard);

        /// <summary>A coating, a lamp and a flame are tried on, taken off again and kept.</summary>
        static async Awaitable WalkLooks(Func<string, Awaitable> picture, Func<bool> burning)
        {
            (string tab, GarageLook[] looks, string file)[] kinds = { ("车膜", Garage.Book.coatings, "coating"), ("车灯", Garage.Book.lamps, "lamp"), ("加速器特效", Garage.Book.effects.Reverse().ToArray(), "flame") };
            foreach (var (tab, looks, file) in kinds)
            {
                bool coating = tab == "车膜";
                string title = looks.First(one => one.family == "xun").title;
                await PressName(tab, 0);
                var before = Shown();
                await PressName(title, 0);
                await Point(Aside.x, Aside.y);
                await Until(() => Sees(coating ? "试穿：" + title : $"预览：{title}，尚未装备。") && Shown() is var now && now && now != before, "the kart with " + title);
                if (!coating) { await Until(burning, "the flames with " + title); await Seconds(0.75f); }
                else Must(Has("装备 " + title), "the button stays on the card that is tried on");
                await picture($"garage-{file}.png");
                before = Shown();
                await PressName("取消预览", 0);
                await Until(() => Shown() is var now && now && now != before && !Has("取消预览"), "the kart without " + title);
                await PressName(title, 0);
                if (!coating) { await PressName("变形预览", 0); await Until(() => Has(title), "the list after the look"); Touch(title); await Frames(3); }
                await PressName("装备 " + title, 0);
                await PressName("确定", 0);
                await Point(Aside.x, Aside.y);
                await Until(() => Has("已装备 " + title) && Sees(coating ? "确认装备后立即应用" : "外观部件已更新并立即生效。"), title + " on the kart for good");
                await Seconds(1.5f);
                await picture($"garage-{file}-kept.png");
            }
            await PressName("引擎", 0);
        }

        /// <summary>-dev-online "steps address name password step…": the same steps as tools/webui/capture.mjs takes, to lay both pictures side by side.</summary>
        static async Awaitable WalkSteps(string[] parts, Func<string, Awaitable> picture, RaceGame game)
        {
            if (WebUi.Wanted) await LogIn(parts[0], parts[1], parts[2]);
            else
            {
                await Press("登录");
                Type("3–24", parts[1]); Type("至少", parts[2]);
                await Press("登录");
                await Until(() => Sees("开始游戏"), "the login");
            }
            foreach (string step in parts[3..])
            {
                string[] pair = step.Split(':', 2);
                float[] at = pair[1].Split(',').Select(one => float.TryParse(one, NumberStyles.Float, CultureInfo.InvariantCulture, out float number) ? number : 0).ToArray();
                switch (pair[0])
                {
                    case "wait": await Seconds(at[0]); break;
                    case "pace":
                        float longest = 0, from = Time.realtimeSinceStartup;
                        int first = Time.frameCount;
                        while (Time.realtimeSinceStartup < from + at[0]) { await Awaitable.NextFrameAsync(); longest = Mathf.Max(longest, Time.unscaledDeltaTime); }
                        Debug.Log($"Dev test: {(Time.realtimeSinceStartup - from) / (Time.frameCount - first) * 1000:0.0} ms a frame, the longest {longest * 1000:0} ms");
                        break;
                    case "click": await Click(at[0], at[1]); break;
                    case "move": await Point(at[0], at[1]); break;
                    case "menu": await Point(at[0], at[1]); await Point(at[0], at[1], menu: true); await Point(at[0], at[1]); break;
                    case "twice": await Click(at[0], at[1]); await Click(at[0], at[1]); break;
                    case "press": await Point(at[0], at[1], 0, true); break;
                    case "wheel": await Point(at[0], at[1], at[2] > 0 ? -1 : 1); await Point(at[0], at[1]); break;
                    case "drag":
                        for (int i = 0; i <= 10; i++) await Point(Mathf.Lerp(at[0], at[2], i / 10f), Mathf.Lerp(at[1], at[3], i / 10f), 0, true);
                        break;
                    case "fill": Type(pair[1].Split('=')[0], pair[1].Split('=')[1]); await Frames(3); break;
                    case "drive": Time.captureFramerate = at[0] > 1 ? (int)at[0] : 0; DevTrackShow.Along(UnityEngine.Object.FindAnyObjectByType<RaceGame>()); break;  // drive:1 in real time, where the server compares; else in so many pictures a second
                    case "key": await Tap(Enum.Parse<Key>(pair[1])); break;
                    case "hold":  // a key, or several joined by +, for so many seconds
                        int paced = Time.captureFramerate;
                        Time.captureFramerate = 0;
                        for (float end = Time.realtimeSinceStartup + at[1]; Time.realtimeSinceStartup < end; await Awaitable.NextFrameAsync()) InputSystem.QueueStateEvent(Keyboard.current, new UnityEngine.InputSystem.LowLevel.KeyboardState(pair[1].Split(',')[0].Split('+').Select(one => Enum.Parse<Key>(one)).ToArray()));
                        InputSystem.QueueStateEvent(Keyboard.current, new UnityEngine.InputSystem.LowLevel.KeyboardState());
                        Time.captureFramerate = paced;
                        await Frames(3);
                        break;
                    case "type": UnityEngine.Object.FindObjectsByType<InputField>().First(field => field.isFocused).text = pair[1].Replace('_', ' '); await Frames(3); break;
                    // The system tells a field of Enter by another way than the keys that are played here.
                    case "send": { var field = UnityEngine.Object.FindObjectsByType<InputField>().First(one => one.isFocused); field.onSubmit.Invoke(field.text); await Frames(3); break; }
                    case "tap": await Press(pair[1].Replace('_', ' ')); break;
                    case "name": await PressName(pair[1].Split(',')[0], at.Length > 1 ? (int)at[1] : 0); break;
                    case "field": Type(pair[1].Split('=')[0], pair[1].Split('=')[1].Replace('_', ' ')); await Frames(3); break;
                    case "roll":  // the largest list, to so many units below its beginning
                        var list = UnityEngine.Object.FindObjectsByType<ScrollRect>().OrderByDescending(one => ((RectTransform)one.transform).rect.size.sqrMagnitude).First();
                        list.content.anchoredPosition = new Vector2(list.content.anchoredPosition.x, at[0]);
                        await Frames(5);
                        break;
                    case "judge":  // a race whose task is won (1) or lost (0) whatever it takes
                        game.DevTask(new SoloTask { track = Content.Track("village_R01"), mode = SoloMode.Ready, Judge = _ => at[0] > 0, Back = _ => { } });
                        break;
                    case "until":  // a text or the name of an object, up to 200 s: also the end of a race
                        for (float end = Time.realtimeSinceStartup + 200; !Sees(pair[1].Replace('_', ' ')) && !GameObject.Find(pair[1]); await Awaitable.NextFrameAsync())
                            if (Time.realtimeSinceStartup > end) throw new Exception("Dev test: waited in vain for " + pair[1]);
                        await Frames(3);
                        break;
                    case "shot": await picture(pair[1] + ".png"); break;
                    case "watch": LotteryStage.Watch(at[0]); break;
                    case "words": Debug.Log($"Dev test: words {pair[1]}: " + string.Join(" | ", UnityEngine.Object.FindObjectsByType<Text>().Where(text => text.isActiveAndEnabled && text.text != "").Select(text => text.text.Replace("\n", "\\")))); break;
                    case "stands": Debug.Log($"Dev test: stands {pair[1]} {UnityEngine.Object.FindAnyObjectByType<MyRoomScene>().DevState}"); break;  // where the player is in 小屋
                    case "say": DevSound.Say("mark", pair[1].Replace('_', ' ')); break;
                    case "finish": game.DevFinish(); break;
                    case "reset": AudioSettings.Reset(AudioSettings.GetConfiguration()); break;  // as with another loudspeaker
                    case "lesson": DevSchool.Drive(game, pair[1]); break;
                    case "mission" or "battle" or "rooms": await DevSchool.Race(game, pair[0], pair[1].Split(','), picture); break;
                    default: throw new Exception("Dev test: no such step: " + step);
                }
            }
        }
    }
}
#endif
