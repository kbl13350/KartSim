#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem;
using UnityEngine.InputSystem.LowLevel;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// Development builds only: goes through the online pages by their own buttons, against a test server.
    /// -dev-online "address name password": registers the account, takes the gift, buys, puts on, takes off, logs out and in.
    /// </summary>
    static partial class DevOnline
    {
        public static void Forget()
        {
            foreach (string key in new[] { "address", "token", "track", "intro", "promotion", "quick" }) PlayerPrefs.DeleteKey($"{Server.Place}.{key}");
            PlayerPrefs.DeleteKey(GameOptions.Place);
            SoloGhost.Forget();
            PlayerPrefs.Save();
        }

        static string Words(Component of) => string.Join(" ", of.GetComponentsInChildren<Text>().Select(text => text.text)).Replace('\u00a0', ' ');
        static bool Sees(string words) => UnityEngine.Object.FindObjectsByType<Text>().Any(text => text.isActiveAndEnabled && text.text.Replace('\u00a0', ' ').Contains(words));

        static bool Seen(string button) => UnityEngine.Object.FindObjectsByType<Button>().Any(b => b.isActiveAndEnabled && b.name == button);

        static async Awaitable Until(Func<bool> met, string what, float seconds = 20)
        {
            // The clock of the pages (Repeats): with the test's fixed picture rate it falls behind the real one when pictures are slow.
            for (float end = Time.unscaledTime + seconds; !met();)
            {
                if (Time.unscaledTime > end) throw new Exception("Dev test: waited in vain for " + what);
                await Awaitable.NextFrameAsync();
            }
            for (int i = 0; i < 3; i++) await Awaitable.NextFrameAsync();
        }

        /// <summary>Presses the button with these words, if a finger would reach it.</summary>
        static async Awaitable Press(string words)
        {
            Button Find() => UnityEngine.Object.FindObjectsByType<Button>().Where(b => b.isActiveAndEnabled && Words(b).Contains(words) && Reached(b))
                .OrderBy(b => Words(b).Length).FirstOrDefault();
            Button found;
            do await Until(() => Find(), "the button " + words); while (!(found = Find()));
            found.onClick.Invoke();
            for (int i = 0; i < 3; i++) await Awaitable.NextFrameAsync();
        }

        static async Awaitable PressName(string name, int index)
        {
            Button[] Find() => UnityEngine.Object.FindObjectsByType<Button>().Where(b => b.isActiveAndEnabled && b.name == name && Reached(b)).OrderBy(b => b.transform.position.x).ToArray();
            bool Met()
            {
                if (Find().Length > index) return true;
                // A reminder of the server that opened just now may lie over it.
                var over = UnityEngine.Object.FindObjectsByType<Button>().FirstOrDefault(b => b.isActiveAndEnabled && b.name == "关闭提示");
                if (over && UnityEngine.Object.FindObjectsByType<Button>().Any(b => b.isActiveAndEnabled && b.name == name)) over.onClick.Invoke();
                return false;
            }
            Button[] found;
            do await Until(Met, "the button " + name); while ((found = Find()).Length <= index);  // the pictures of the lobby take turns and may just have done so
            found[index].onClick.Invoke();
            for (int i = 0; i < 3; i++) await Awaitable.NextFrameAsync();
        }

        /// <summary>Puts the mouse on a thing, with its button held `down`, or takes it away.</summary>
        static async Awaitable Point(string name, int index, bool on = true, bool down = false)
        {
            var target = UnityEngine.Object.FindObjectsByType<Button>().Where(b => b.isActiveAndEnabled && b.name == name && Reached(b)).OrderBy(b => b.transform.position.x).ElementAt(index).gameObject;
            var mouse = new PointerEventData(EventSystem.current);
            if (on) ExecuteEvents.Execute(target, mouse, ExecuteEvents.pointerEnterHandler); else ExecuteEvents.Execute(target, mouse, ExecuteEvents.pointerExitHandler);
            if (down) ExecuteEvents.Execute(target, mouse, ExecuteEvents.pointerDownHandler); else ExecuteEvents.Execute(target, mouse, ExecuteEvents.pointerUpHandler);
            for (int i = 0; i < 3; i++) await Awaitable.NextFrameAsync();
        }

        /// <summary>Strikes a key of the keyboard.</summary>
        static async Awaitable Strike(Key key)
        {
            InputSystem.settings.backgroundBehavior = InputSettings.BackgroundBehavior.IgnoreFocus;
            // The system's own keyboard may speak in between, as when another window comes to the front.
            float end = Time.realtimeSinceStartup + 20;
            for (bool heard = false; !heard;)
            {
                if (Time.realtimeSinceStartup > end) throw new Exception($"Dev test: the key {key} was not heard");
                if (!Keyboard.current.enabled) InputSystem.EnableDevice(Keyboard.current);  // off when another window came to the front
                InputSystem.QueueStateEvent(Keyboard.current, new KeyboardState(key));
                for (int i = 0; i < 3; i++) { await Awaitable.NextFrameAsync(); heard |= Keyboard.current[key].isPressed; }
            }
            InputSystem.QueueStateEvent(Keyboard.current, new KeyboardState());
            for (int i = 0; i < 3; i++) await Awaitable.NextFrameAsync();
        }

        /// <summary>Turns the wheel over the list that is furthest to the left (or the last one), `by` rows or pages down.</summary>
        static async Awaitable Turn(int by, bool last = false)
        {
            var lists = UnityEngine.Object.FindObjectsByType<WebRows>().OrderBy(rows => rows.transform.position.x);
            var list = last ? lists.Last() : lists.First();
            for (int i = 0; i < Mathf.Abs(by); i++) list.OnScroll(new PointerEventData(EventSystem.current) { scrollDelta = new Vector2(0, by > 0 ? -1 : 1) });
            for (int i = 0; i < 3; i++) await Awaitable.NextFrameAsync();
        }

        static bool Has(string name) => UnityEngine.Object.FindObjectsByType<Button>().Any(b => b.isActiveAndEnabled && b.name == name && Reached(b));

        /// <summary>The mouse comes to a place, or leaves it.</summary>
        static void Touch(string name, bool on = true)
        {
            var place = (RectTransform)UnityEngine.Object.FindObjectsByType<Button>().First(b => b.isActiveAndEnabled && b.name == name).transform;
            var data = new PointerEventData(EventSystem.current) { position = place.TransformPoint(place.rect.center), pointerCurrentRaycast = new RaycastResult { gameObject = place.gameObject } };
            for (Transform one = place; one; one = one.parent)
                if (on) ExecuteEvents.Execute(one.gameObject, data, ExecuteEvents.pointerEnterHandler); else ExecuteEvents.Execute(one.gameObject, data, ExecuteEvents.pointerExitHandler);
        }

        static bool Reached(Button button)
        {
            var corners = new Vector3[4];
            (button.GetComponentInChildren<Text>()?.rectTransform ?? (RectTransform)button.transform).GetWorldCorners(corners);  // plates may reach past the screen
            var hits = new List<RaycastResult>();
            EventSystem.current.RaycastAll(new PointerEventData(EventSystem.current) { position = (corners[0] + corners[2]) / 2 }, hits);
            return hits.Count > 0 && hits[0].gameObject.GetComponentInParent<Button>() == button;
        }

        static void Type(string field, string text)
        {
            var input = UnityEngine.Object.FindObjectsByType<InputField>().OrderBy(f => f.name.Length).First(f => f.name.StartsWith(field));
            input.text = text;
            input.onEndEdit.Invoke(text);
        }

        /// <summary>The home page on a computer with all that belongs to it.</summary>
        static async Awaitable Lobby(bool season, Func<float, Awaitable> wait, Func<string, Awaitable> picture)
        {
            async Awaitable Announced(string name)
            {
                await Until(() => Has("确认"), "the announcement");
                await wait(1);
                await picture(name);
                await PressName("确认", 0);
                if (Has("确认")) throw new Exception("Dev test: the announcement stays");
            }
            if (season) await Announced("announcement.png");
            await Until(() => Has("关闭提示"), "the tips");
            await wait(2);
            await picture("lobby.png");
            for (int i = 2; i <= 6; i++) { await PressName("下一条", 0); await picture($"tips{i}.png"); }
            await PressName("关闭提示", 0);
            await PressName("迷你提示窗", 0);
            await Until(() => Sees("竞速与道具赛更新"), "the tips by their button");
            await PressName("迷你提示窗", 0);
            if (Has("关闭提示")) throw new Exception("Dev test: the tips stay");

            Touch("竞速个人赛");
            await picture("quick-over.png");
            Touch("竞速个人赛", false);
            await PressName("快速进入设置", 0);
            await picture("quickset.png");
            await PressName("☐赛道对决", 0);  // refused: seven are chosen
            await PressName("☐AI 大赛", 0);
            await picture("quickset-six.png");
            await PressName("☐赛道对决", 0);
            await picture("quickset-changed.png");
            await PressName("完成", 0);
            if (Has("AI 大赛") || !Has("赛道对决")) throw new Exception("Dev test: the shortcuts did not change");
            await picture("quick-changed.png");
            await PressName("地图工坊", 0);
            await Until(() => Sees("“地图工坊”还没有开放"), "the notice");
            await picture("notice.png");
            await PressName("快速进入设置", 0);
            await PressName("恢复默认", 0);
            await PressName("完成", 0);
            if (!Has("AI 大赛") || Has("赛道对决")) throw new Exception("Dev test: the shortcuts are not the first ones again");

            for (int i = 2; i <= 4; i++) { await PressName("下一页", 0); Touch(i == 2 ? "在线有礼" : i == 3 ? "合成" : "签到任务"); await wait(0.8f); await picture($"events{i}.png"); }
            Touch("签到任务", false);
            await PressName("下一页", 0);
            await Until(() => Sees("1/4") || Sees("1/3"), "the first events again");

            await PressName("Picture 9", 0);
            await picture("banner9.png");
            if (season)
            {
                for (int i = 5; i < 16 && !Has("Film"); i++) await PressName($"Picture {i}", 0);
                await picture("banner-film.png");
                await PressName("Film", 0);
                await wait(1);
                await PressName("Intro", 0);
                await Announced("announcement-again.png");
            }
            await PressName("Picture 1", 0);

            await PressName("全部菜单", 0);
            Touch("≡跑跑通行证");
            await picture("menu.png");
            await PressName("≡语言", 0);
            Touch("≡English");
            await picture("menu-languages.png");
            await PressName("≡English", 0);
            await Until(() => GameLanguage.Index == 1 && Sees("English") && Sees("Language"), "English in the lobby");
            await PressName("Language", 0);
            Touch("◦한국어");
            await picture("language.png");
            await PressName("◦中文", 0);
            Must(GameLanguage.Index == 0 && Sees("中文"), "back to Chinese from the lobby");
            await PressName("全部菜单", 0);
            await PressName("Outside", 0);
            if (Has("Outside")) throw new Exception("Dev test: the menu stays");
            foreach (string name in new[] { "多人游戏", "商店", "设置", "全部菜单" }) { Touch(name); }
            Touch("Batteries");
            await wait(0.8f);
            await picture("bar-over.png");
            foreach (string name in new[] { "多人游戏", "商店", "设置", "全部菜单", "Batteries" }) Touch(name, false);
        }

        /// <summary>The same against the desktop's pages.</summary>
        static async Awaitable RunDesktop(string[] parts, Func<string, Awaitable> picture, RaceGame game)
        {
            Time.captureFramerate = 0;  // the pages in real time, on a screen of 120 pictures a second and on a busy machine, too
            void Must(bool met, string what) { if (!met) throw new Exception("Dev test: not so: " + what); }
            // Neither leaves a page nor starts anything there.
            async Awaitable Deaf(string button)
            {
                await Strike(Key.Escape);
                await Strike(Key.Enter);
                Must(Seen(button) && game.DevAtHome, "the page with " + button + " stays at Escape and Enter");
            }
            async Awaitable Wait(float seconds) { for (float end = Time.realtimeSinceStartup + seconds; Time.realtimeSinceStartup < end;) await Awaitable.NextFrameAsync(); }
            bool season = Has("Intro");
            if (season)
            {
                Must(Count("Language") == 0, "the language can be chosen during the film");
                await Wait(1);
                await picture("intro1.png");
                await Wait(2);
                await picture("intro2.png");
                await PressName("Intro", 0);
            }
            if (Sees("开始")) throw new Exception("Dev test: a page without a login");
            await Login(parts, Wait, picture);
            await NewDriver(parts, Wait, picture);
            await Lobby(season, Wait, picture);
            // The whole walk takes minutes: a fourth word names one part of it, and the parts can walk at the same time.
            int only = parts.Length > 3 ? int.Parse(parts[3]) : 0;
            bool Part(int part) => only == 0 || only == part;
            if (Part(1))
            {
                await Bar(parts, Wait, picture);
                await Rooms(game.DevAccount, Wait, picture);
                if (only == 1) { Debug.Log("Dev test: desktop pages passed, part 1"); return; }
            }
            if (Part(2)) await Alone();
            if (only == 2) { Debug.Log("Dev test: desktop pages passed, part 2"); return; }
            if (only != 0) { await PressName("计时挑战赛", 0); await Until(() => Sees("完成赛道"), "the ready page"); }  // where part 2 ends
            await WalkThings(picture);
            await WalkShop(picture);
            if (Part(4)) await WalkGarage(picture);
            if (only == 4) { Debug.Log("Dev test: desktop pages passed, part 4"); return; }
            await Afterwards();
            Debug.Log("Dev test: desktop pages passed");

            async Awaitable Alone()
            {
            await PressName("单人游戏", 0);
            await picture("single.png");
            await PressName("地图工坊", 0);
            await Until(() => Sees("“地图工坊”还没有开放"), "the notice of what is not there yet");
            await Point("计时赛", 0);
            await picture("single-over.png");
            await Deaf("故事模式");
            await PressName("故事模式", 0);
            await Until(() => Seen("第一章车手的诞生"), "the chapters of the story");
            await picture("stories.png");
            await PressName("大厅", 0);
            await PressName("单人游戏", 0);
            await PressName("驾照考试", 0);
            await Until(() => Seen("1. 行驶练习"), "the lessons");
            await picture("licence.png");
            await PressName("大厅", 0);
            await picture("lobby-back.png");
            await PressName("单人游戏", 0);
            await PressName("计时赛", 0);
            await Point("练习计时赛", 0);
            await picture("timeattack.png");
            await Deaf("练习计时赛");
            await PressName("练习计时赛", 0);
            await Until(() => Sees("完成赛道"), "the ready page");
            await Wait(1);
            await picture("ready.png");
            await Point("赛道对决", 0, down: true);
            await Point("无限", 0, down: true);
            await picture("ready-held.png");
            await Point("赛道对决", 0, false);
            await Point("无限", 0, false);
            await Point(700, 68, 0, true);  // the buttons above were not clicked with the mouse, which takes the focus from the bar
            await Point(700, 68);
            await Deaf("开始");
            await PressName("Close", 0);
            Must(Seen("故事模式"), "the X of the ready page leads to 单人游戏");
            await Shortcut("故事模式");
            await PressName("Close", 0);
            await PressName("计时赛", 0);
            await Shortcut("练习计时赛");
            await PressName("大厅", 0);
            await Shortcut("计时挑战赛");
            await PressName("Close", 0);
            await PressName("计时赛", 0);
            await PressName("练习计时赛", 0);
            await PressName("选择赛道", 0);
            await picture("picker.png");
            Must(UnityEngine.Object.FindObjectsByType<InputField>().First(field => field.name.StartsWith("搜索赛道")).characterLimit == 14, "14 characters to search for");
            await Turn(-40);
            await PressName("主题 全部", 0);
            await Turn(3, true);
            await picture("picker-page3.png");
            await Turn(100, true);
            await picture("picker-last.png");
            await Search("fengshen_P01");
            await PressName(Content.Known("fengshen_P01").title, 0);
            await PressName("确认", 0);
            await picture("ready-nocard.png");
            Must(Sees("fengshen_P01"), "the number of a track without a picture");
            await PressName("选择赛道", 0);
            await Search("tomb_R06_rvs");
            await picture("picker-reverse.png");
            await PressName(Content.Known("tomb_R06_rvs").title, 0);
            await PressName("确认", 0);
            await Wait(1);
            await picture("ready-reverse.png");
            await PressName("选择赛道", 0);
            await PressName("主题 矿山", 0);
            await Point(Content.Track("mine_R02").title, 0);
            await picture("picker-mine.png");
            await Search("mine_R02");
            await PressName(Content.Track("mine_R02").title, 0);
            await PressName("★", 0);
            await Until(() => Sees("添加至星标赛道"), "the star");
            await picture("picker-star.png");
            await PressName("主题 星标赛道", 0);
            await picture("picker-starred.png");
            await Turn(-40);
            await picture("picker-top.png");
            await PressName("主题 随机", 0);
            await picture("picker-random.png");
            await PressName("道具赛", 0);
            await picture("picker-random-item.png");
            await PressName("竞速赛", 0);
            await Point("新图随机", 0);
            await picture("picker-random-new.png");
            await Point("新图随机", 0, false);
            await Point("人气随机（普通）", 0);
            await picture("picker-random-list.png");
            await Point("人气随机（普通）", 0, false);
            await PressName("全部随机", 0);
            await picture("picker-random-chosen.png");
            await Turn(40);
            await PressName("主题 矿山", 0);
            await PressName("确认", 0);
            await Until(() => Sees("完成赛道"), "a track, not the random card, after another theme");
            await PressName("选择赛道", 0);
            await Turn(-40);
            await PressName("主题 随机", 0);
            await PressName("全部随机", 0);
            await PressName("确认", 0);
            await Wait(1);
            await picture("ready-random.png");
            await PressName("选择赛道", 0);
            await picture("picker-again.png");
            await Search("mine_R02");
            await PressName(Content.Track("mine_R02").title, 0);
            await PressName("确认", 0);
            await Wait(1);
            await picture("ready-mine.png");
            await Settings();
            await PressName("开始", 0);
            await Until(() => game.DevRacing && game.DevState.raceMs > 100, "the race with the practice kart");
            await picture("race-practice.png");
            game.DevHome();
            }

            async Awaitable Afterwards()
            {
            // The start button leaves the shop and opens the lobby's menu.
            await PressName("商店", 0);
            await Until(() => Has("初始状态"), "the shop over the lobby");
            await PressName("商店", 0);
            Must(Has("初始状态"), "the shop's own button leaves it");
            await PressName("全部菜单", 0);
            await Until(() => Has("≡快速进入设置") && !Has("初始状态"), "the lobby's menu instead of the shop");
            await picture("shop-menu.png");
            await Hit(Key.Escape);
            await PressName("Account", 0);
            await picture("account.png");
            await Wait(0.3f);
            var field = UnityEngine.Object.FindObjectsByType<InputField>().First(f => f.name == "昵称");
            field.onSubmit.Invoke(field.text);
            await Until(() => Sees("昵称没有变化。"), "the refusal of the same name");
            Type("昵称", " a");
            await PressName("修改昵称", 0);
            await Until(() => Sees("首尾不能有空格"), "the refusal of a space");
            if (friend == null)  // the part with the friends' request made one
            {
                friend = parts[1][..8] + "f" + UnityEngine.Random.Range(100, 1000);
                string place = Server.Place;
                Server.Place += ".friend";
                try { await new Server().DevGo(parts[0]).Enter(friend, parts[2], friend); }
                finally { Server.Place = place; }
            }
            Type("昵称", friend);
            await PressName("修改昵称", 0);
            await Until(() => Sees("昵称已被使用。"), "the refusal of a name that is taken");
            await picture("account-taken.png");
            Type("昵称", parts[1][..8] + "名");
            await PressName("修改昵称", 0);
            await Until(() => Sees("昵称已修改。"), "the new name");
            await picture("account-renamed.png");
            await PressName("关闭", 0);
            if (!Sees(parts[1][..8] + "名")) throw new Exception("Dev test: the old name on top");
            await PressName("Account", 0);
            await Unwell(game, Wait, picture, () => PressName("退出登录", 0));
            await Again(parts, picture, "logout.png");
            await PressName("全部菜单", 0);
            await PressName("≡结束", 0);
            await Hit(Key.Enter);
            await Again(parts, picture, "quit-logout.png");
            await Until(() => Has("关闭提示"), "the tips after the second login");
            await PressName("关闭提示", 0);
            if (Has("确认")) throw new Exception("Dev test: the announcement a second time");
            await PressName("Account", 0);
            await Unread(parts, game, Wait, picture, () => PressName("退出登录", 0));
            await Until(() => Has("关闭提示"), "the tips after the third login");
            await PressName("关闭提示", 0);
            await PressName("计时挑战赛", 0);
            Must(Sees(Content.Track(RaceGame.FirstTrack).title), "the first track again after the login");
            await PressName("我的物品", 0);
            await PressName("卡丁车", 0);
            await PressName("★", 0);
            await Until(() => Sees("已在星标道具中添加。"), "the star on a thing");
            await PressName("★星标道具", 0);
            await PressName("卡丁车", 0);
            await PressName("疾影 迅", 0);
            await Wait(1);
            await picture("items-kart.png");
            await PressName("确定", 0);
            await Until(() => game.DevKart == "疾影 迅" && game.DevAtHome, "the kart from my things");
            await PressName("选择赛道", 0);
            await Search("mine_R02");
            await PressName(Content.Track("mine_R02").title, 0);
            await PressName("确认", 0);
            await PressName("开始", 0);
            await picture("race-loading.png");
            await Until(() => game.DevTrack == "mine_R02" && !game.DevAtHome && game.DevRacing, "the race on another track");
            await Strike(Key.Escape);
            Must(!Seen("Again"), "no pause in the countdown");
            await picture("race-start.png");
            await Until(() => game.DevState.raceMs > 1500, "the start of the race");
            await picture("race-mine.png");
            await Strike(Key.Escape);
            await Point("Again", 0);
            await picture("pause.png");
            await Strike(Key.Enter);
            Must(Seen("Again"), "the pause window stays at Enter");
            await Strike(Key.Escape);
            Must(!Seen("Again"), "Escape shuts the pause window");
            await Wait(4);
            // What was driven up to now counts as the best run, whose ghost then drives along.
            game.DevBest(150000);
            game.DevHome();
            await Until(() => Sees("完成赛道"), "the ready page with a record");
            if (Has("OFF")) await PressName("OFF", 0);  // it is off already where the random card was chosen before
            await picture("ready-ghost-off.png");
            await PressName("ON", 0);
            await Point("OFF", 0);
            await picture("ready-ghost-on.png");
            var keys = game.DevKeys;
            game.DevKeys = _ => KartKeys.None;  // the kart stays, its ghost drives away
            await Strike(Key.F5);
            await picture("race-loading-again.png");
            Must(!UnityEngine.Object.FindObjectsByType<Button>().Any(Reached), "nothing behind the loading window can be pressed");
            await Until(() => game.DevRacing && RaceHud.Ghosts.Length > 0, "the race with the ghost");
            await Until(() => game.DevState.raceMs > 300, "the start of the ghost");
            await picture("race-ghost.png");
            await Until(() => game.DevState.raceMs > 2000, "the ghost ahead");
            await picture("race-ghost2.png");
            Must(RaceHud.Ghosts[0].Distance > game.DevState.lapDistance, "the ghost drives");
            game.DevKeys = keys;
            // A finished run counts for the practice goals, whose rewards can then be taken.
            game.DevHandIn(150000);
            await Wait(2);
            game.DevHome();
            await Until(() => Sees("完成赛道"), "the ready page after a race");
            await Until(() => Sees("领取奖励"), "a practice goal with a reward");
            await picture("ready-after.png");
            await Point("领取奖励", 0);
            await picture("ready-claim-over.png");
            await PressName("领取奖励", 0);
            await Until(() => Sees("已领取练习目标奖励"), "the reward of a practice goal");
            await picture("ready-claimed.png");
            // The lines of a record, as a finished run leaves it.
            Records.Keep("mine_R02", 150000, "疾影 迅");
            await PressName("选择赛道", 0);
            await PressName("确认", 0);
            await picture("ready-record.png");
            Records.Forget("mine_R02");
            game.DevAccount.DevRise();
            Must(Sees("升级啦！Lv.2"), "nothing about the higher level");
            await Wait(4);
            Must(Sees("升级啦！Lv.2"), "the notice about the level is gone too soon");
            await picture("level-up.png");
            await Until(() => Count("Toast") == 0, "the end of the notice about the reward");
            await PressName("大厅", 0);
            // A login elsewhere ends this one, which the lobby finds out by itself.
            await new Server().DevGo(parts[0]).Enter(parts[1], parts[2]);
            await Until(() => Sees("您的账号已在其他地方登录"), "the end of the login after one elsewhere", 60);
            Must(Has("重新登录") && Count("Toast") == 0, "no window about the login's end");
            await picture("replaced.png");
            await Hit(Key.Enter);
            await Again(parts, picture, "replaced-login.png");
            await PressName("车库", 0);
            await new Server().DevGo(parts[0]).Enter(parts[1], parts[2]);
            await Until(() => Sees("您的账号已在其他地方登录"), "the end of the login in the garage", 60);
            Must(Has("重新登录") && Has("Language"), "the language on a page whose login has ended");
            await picture("replaced-garage.png");
            await Hit(Key.Enter);
            await Until(() => Has("注册新账号"), "the login over the garage");
            Must(Has("Language"), "the language beside the login over the garage");
            await picture("replaced-garage-login.png");
            }

            // F5 starts the practice race from each page on the way to it, but not from a window over the page.
            async Awaitable Shortcut(string page)
            {
                await PressName("设置", 0);
                await Strike(Key.F5);
                Must(Seen("恢复默认图像"), "the settings stay at F5");
                await Strike(Key.Escape);
                Must(!Seen("恢复默认图像") && game.DevAtHome, "the settings over the page with " + page + " shut at Escape");
                await Strike(Key.F5);
                await Until(() => game.DevRacing && game.DevTrack == RaceGame.FirstTrack, "the race by F5 from the page with " + page);
                await Wait(1);
                await picture("race-again.png");
                game.DevHome();
                await Until(() => Sees("完成赛道"), "the ready page after the race by F5");
            }

            async Awaitable Search(string track)
            {
                Type("搜索赛道", track);
                await Strike(Key.Enter);
                await Until(() => Sees(Content.Known(track).title), "the track " + track);
            }

            // Over the ready page: Enter must not start a race while the window is open.
            async Awaitable Settings()
            {
                await PressName("设置", 0);
                await picture("settings.png");
                await PressName("boostBlur", 0);
                await picture("settings-blur.png");
                await PressName("boostBlur", 0);
                await PressName("低配选项", 0);
                await PressName("主界面音乐", 0);
                await picture("settings-music.png");
                await Strike(Key.Escape);
                await PressName("变更设置", 0);
                await picture("settings-game.png");
                await PressName("速度频道", 0);
                await PressName("Ground", 0);
                Must(!Seen("真·无限"), "a click beside it shuts the list");
                await PressName("速度版本", 0);
                await Strike(Key.DownArrow);
                await Until(() => Sees("国服复古"), "the next version by the arrow key");
                await PressName("速度版本", 0);
                await Strike(Key.UpArrow);
                Must(!Seen("真·无限"), "no list after the arrow key");
                await PressName("速度频道", 0);
                await Point("真·无限", 0);
                await picture("settings-speed.png");
                await PressName("真·无限", 0);
                await PressName("速度频道", 0);
                await PressName("标准速度", 0);
                await Point(910, 108, 0, true);  // 按键设定 with the mouse: after a row was picked in a list the window hears no key before that
                await Point(910, 108);
                await picture("settings-keys.png");
                await PressName("新按键 漂移键", 0);
                await Strike(Key.K);
                await picture("settings-key-new.png");
                await PressName("新按键 前进键", 0);
                await Strike(Key.K);
                await picture("settings-key-used.png");
                await Strike(Key.Enter);
                await PressName("快速回复", 0);
                await picture("settings-reply.png");
                await PressName("确定", 0);
                if (!GameOptions.Current.keyMap.ContainsValue(37) || GameOptions.Current.on["shadow"]) throw new Exception("Dev test: the settings were not kept");
                await PressName("设置", 0);
                await PressName("按键设定", 0);
                await PressName("恢复默认按键", 0);
                await PressName("显示/音量", 0);
                await PressName("普配选项", 0);
                await Strike(Key.Enter);
                if (GameOptions.Current.keyMap.ContainsValue(37) || !GameOptions.Current.on["shadow"] || !game.DevAtHome) throw new Exception("Dev test: the settings are not the old ones again");
                await PressName("设置", 0);
                await Strike(Key.Escape);
                await Until(() => Sees("完成赛道"), "the page under the settings");
            }
        }

        public static async Awaitable Run(string account, Func<string, Awaitable> picture, RaceGame game)
        {
            // The walkthrough asserts Chinese captions. Keep the player's language even on a failed check.
            int before = GameLanguage.Index;
            try
            {
                if (before != 0) GameLanguage.Select(0);
                await Walk(account, picture, game);
            }
            finally { if (before != GameLanguage.Index) GameLanguage.Select(before); }
        }

        static async Awaitable Walk(string account, Func<string, Awaitable> picture, RaceGame game)
        {
            if (account.StartsWith("steps ")) { await WalkSteps(account.Split(' ')[1..], picture, game); return; }
            if (account.StartsWith("gifts ")) { await WalkGifts(account.Split(' ')[1..], picture, game); return; }
            if (WebUi.Wanted) { await RunDesktop(account.Split(' '), picture, game); return; }
            string First = Content.Track("village_R01").title, Other = Content.Track("mine_R02").title;
            var parts = account.Split(' ');
            if (Sees("开始游戏")) throw new Exception("Dev test: the start screen without a login");
            await PressName("English", 0);
            Must(GameLanguage.Index == 1 && !Sees("请先登录"), "English on the title page");
            await PressName("中文", 0);
            await Press("登录");
            await picture("login.png");
            Type("3–24", parts[1]); Type("至少", parts[2]);
            await Press("登录");
            await Until(() => Sees("账号名或密码不对"), "the refusal of an unknown account");
            await Press("没有账号");
            Type("至少", parts[2]); Type("最多", parts[1]);
            await picture("register.png");
            await Press("注册");
            await Until(() => Sees("创建角色"), "the new driver");
            if (Sees("开始游戏")) throw new Exception("Dev test: the start screen without a driver");
            await Awaitable.WaitForSecondsAsync(1);  // the drivers behind the page
            await picture("create.png");
            await PressName("Driver 2", 0);
            await PressName("赛车喷漆紫", 0); await PressName("车手颜色绿", 0);
            await Awaitable.WaitForSecondsAsync(1.5f);
            await picture("starter-violet-green.png");
            await PressName("Back", 0); await PressName("Driver 3", 0); await PressName("赛车喷漆蓝", 0);
            await Awaitable.WaitForSecondsAsync(1.5f);
            await picture("starter.png");
            await Press("创建");
            await Until(() => Sees("Lv."), "the start screen");
            await Awaitable.WaitForSecondsAsync(1);
            await picture("home-online.png");
            await Press("商城");
            await Until(() => Sees("热门商品"), "the shop");
            await picture("shop.png");
            await Press("卡丁车");
            await picture("shop-xun.png");
            await Press("其他引擎");
            var scroll = UnityEngine.Object.FindAnyObjectByType<ScrollRect>();
            scroll.verticalNormalizedPosition = 0.5f;
            await Until(() => true, "the scrolled cards");
            await picture("shop-karts.png");
            Type("搜索", "疾影");
            await Press("疾影 迅");
            await Press("30 天");
            await picture("item.png");
            await Press("购买");
            await Until(() => Sees("恭喜获得"), "the purchase");
            await picture("bought.png");
            await Press("立即装备");
            await Until(() => Sees("已装备 疾影"), "the kart to be put on");
            await Press("装备");  // the tab
            await Press("气球");
            await picture("shop-balloons.png");
            await Press("领取点券");
            await Until(() => Sees("已领取"), "the free coupons");
            menusBack();
            await Until(() => Sees("开始游戏"), "the start screen");
            await Press("仓库");
            await Until(() => Sees("装备会同步"), "the inventory");
            await picture("inventory.png");
            await Press("练习用卡丁车");
            await picture("practice.png");
            await Press("装备");
            await Until(() => Sees("已装备 练习用"), "the practice kart to be put on");
            menusBack();
            await Press("更多");
            await picture("account.png");
            await PressName("한국어", 0);
            Must(GameLanguage.Index == 2 && Sees("언어") && !Sees("我的账号"), "Korean on the account page");
            await picture("account-ko.png");
            await PressName("中文", 0);
            await Press("退出登录");
            await Until(() => Sees("请先登录"), "the logout");
            await Press("登录");
            Type("3–24", parts[1]); Type("至少", parts[2]);
            await Press("登录");
            await Until(() => Sees("Lv."), "the second login");
            await Press("仓库");
            await Until(() => Sees("疾影 迅"), "the bought kart after the second login");
            menusBack();
            // A login elsewhere ends this one: back to the title. Then in again, for the race.
            await new Server().DevGo(parts[0]).Enter(parts[1], parts[2]);
            await Press("仓库");
            await Until(() => Sees("在别处登录") && Sees("请先登录") && !Sees("开始游戏"), "the title after a login elsewhere");
            await Press("登录");
            Type("3–24", parts[1]); Type("至少", parts[2]);
            await Press("登录");
            await Until(() => Sees("开始游戏"), "the start screen after logging in again");
            // The garage: the kart in the view follows what is put on.
            await Press("仓库");
            await Press("车库");
            await Until(() => Sees("染色剂"), "the garage");
            await picture("garage-practice.png");
            await Press("疾影 迅");
            await Until(() => game.DevKart == "疾影 迅", "the kart in the view");
            await picture("garage.png");
            await Press("角色");
            await picture("garage-drivers.png");
            await Press("喷漆");
            await picture("garage-paints.png");
            await WalkBench(picture);
            menusBack();
            // The tracks: search, star, download, race, and back to the first one.
            await Press("开始游戏");
            await Until(() => Sees("★ 收藏"), "the tracks");
            await picture("tracks.png");
            await Press("矿山");
            await picture("tracks-mine.png");
            Type("搜索", Other);
            await Press(Other);
            await picture("track.png");
            await Press("收藏");
            await Until(() => Sees("已收藏"), "the star");
            menusBack();
            await Press("★ 收藏");
            await Press(Other);
            await Press("开始比赛");
            await Until(() => game.DevTrack == "mine_R02" && game.DevRacing, "the race on another track");
            for (int i = 0; i < 400; i++) await Awaitable.NextFrameAsync();
            await picture("other-race.png");
            game.DevHome();
            await Until(() => Sees("开始游戏"), "the start screen on another track");
            await picture("home-other.png");
            await Press("开始游戏");
            Type("搜索", First);
            await Press(First);
            await Press("开始比赛");
            await Until(() => game.DevTrack == "village_R01" && game.DevRacing, "the first track again");
            game.DevHome();
            await Until(() => Sees("开始游戏"), "the start screen at the end");
            Debug.Log("Dev test: online pages passed");

            static void menusBack() => UnityEngine.Object.FindObjectsByType<Button>().First(b => b.name == "ui_back").onClick.Invoke();
        }
    }
}
#endif
