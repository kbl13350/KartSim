#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem;
using UnityEngine.InputSystem.LowLevel;
using UnityEngine.UI;

namespace KartClient
{
    public sealed partial class Server
    {
        /// <summary>Development builds only: asks a player to be a friend.</summary>
        internal async Awaitable DevBefriend(string nickname) => await Ask("/api/messenger/friends/request", new JObject { ["nickname"] = nickname }.ToString(Formatting.None));

        /// <summary>Development builds only: as if the server had told of a higher level.</summary>
        internal void DevRise()
        {
            var risen = JsonUtility.FromJson<Account>(JsonUtility.ToJson(me));
            risen.progress.level++;
            Me = risen;
        }

        /// <summary>Development builds only: another room, as the web's room editor would choose it.</summary>
        internal async Awaitable DevRoom(int id)
        {
            profile["myRoom"] ??= new JObject { ["displayName"] = "我的小屋", ["message"] = "" };
            profile["myRoom"]["environmentId"] = id;
            await Ask("/api/account/profile", profile.ToString(Formatting.None), "PUT");
        }
    }

    /// <summary>What belongs to the home page and the bar in the walk through the desktop's pages.</summary>
    static partial class DevOnline
    {
        static int Count(string name) => UnityEngine.Object.FindObjectsByType<RectTransform>().Count(one => one.name == name && one.gameObject.activeInHierarchy);

        /// <summary>A real key, down and up.</summary>
        static async Awaitable Hit(Key key)
        {
            InputSystem.settings.backgroundBehavior = InputSettings.BackgroundBehavior.IgnoreFocus;
            var board = Keyboard.current ?? InputSystem.AddDevice<Keyboard>();
            if (!board.enabled) InputSystem.EnableDevice(board);  // off while another window is in front
            InputSystem.QueueStateEvent(board, new KeyboardState(key));
            for (int i = 0; i < 3; i++) await Awaitable.NextFrameAsync();
            InputSystem.QueueStateEvent(board, new KeyboardState());
            for (int i = 0; i < 3; i++) await Awaitable.NextFrameAsync();
        }

        /// <summary>The mouse on a place within others: all of them are told, the innermost is hit.</summary>
        static void On(string name, GameObject told)
        {
            var place = (RectTransform)UnityEngine.Object.FindObjectsByType<Button>().First(b => b.isActiveAndEnabled && b.name == name).transform;
            ExecuteEvents.Execute(told, new PointerEventData(EventSystem.current) { position = place.TransformPoint(place.rect.center), pointerCurrentRaycast = new RaycastResult { gameObject = place.gameObject } }, ExecuteEvents.pointerEnterHandler);
        }

        static string friend;

        /// <summary>In the lobby, no window open.</summary>
        static async Awaitable Bar(string[] parts, Func<float, Awaitable> wait, Func<string, Awaitable> picture)
        {
            Debug.Log($"Dev test: window {Screen.width}x{Screen.height}, {Screen.dpi} dpi");
            await Season(wait, picture);
            // A notice stands for 2.6 s.
            await PressName("地图工坊", 0);
            Must(Count("Toast") == 1, "no notice");
            float from = Time.realtimeSinceStartup;
            await Until(() => Count("Toast") == 0, "the end of the notice");
            Must(Mathf.Abs(Time.realtimeSinceStartup - from - 2.6f) < 0.3f, $"the notice stood {Time.realtimeSinceStartup - from} s");

            Must(Has("Language"), "the box of the language cannot be reached");
            await picture("language-box.png");

            // Settings: Escape closes them; the box of the language is away meanwhile, and behind the open menu.
            await PressName("设置", 0);
            await wait(0.3f);
            Must(Has("按键设定") && !Has("Language") && Count("Language") == 0, "the language beside the settings");
            await picture("settings-lobby.png");
            await PressName("English", 0);
            Must(GameLanguage.Index == 0, "a language choice was applied before confirmation");
            await Hit(Key.Escape);
            Must(GameLanguage.Index == 0 && !Has("按键设定") && Has("Account"), "Escape should cancel the settings");
            await PressName("设置", 0);
            await PressName("한국어", 0);
            await PressName("变更设置", 0);
            await PressName("确定", 0);
            await Until(() => GameLanguage.Index == 2 && Sees("한국어") && Sees("언어"), "Korean in the lobby");
            await PressName("设置", 0);
            await picture("settings-ko.png");
            await PressName("中文", 0);
            await PressName("确定", 0);
            Must(GameLanguage.Index == 0, "back to Chinese from the settings");
            await wait(0.1f);
            Must(Has("Language"), "no box for the language after the settings");

            // Escape closes the menu, with its languages too.
            await PressName("全部菜单", 0);
            Must(Has("≡快速进入设置"), "no shortcuts in the lobby's menu");
            await Hit(Key.Escape);
            Must(!Has("Outside"), "Escape leaves the menu open");
            await PressName("全部菜单", 0);
            await PressName("≡语言", 0);
            await Hit(Key.Escape);
            Must(!Has("Outside") && Has("Language"), "Escape leaves the languages open");

            // The question at the end: no by its button and by Escape.
            await PressName("全部菜单", 0);
            await PressName("≡结束", 0);
            Must(Sees("退出游戏并返回登录界面？"), "no question at the end");
            await picture("quit.png");
            Touch("取消");
            await picture("quit-no.png");
            await PressName("取消", 0);
            Must(!Sees("退出游戏并返回登录界面？"), "the question stays");
            await PressName("全部菜单", 0);
            await PressName("≡结束", 0);
            await Hit(Key.Escape);
            Must(!Sees("退出游戏并返回登录界面？"), "Escape leaves the question open");

            // Signs of places within each other: only one.
            var owner = UnityEngine.Object.FindObjectsByType<Button>().First(b => b.name == "Account").gameObject;
            On("Account", owner);
            await wait(0.8f);
            Must(Count("Title") == 1 && Sees("账号信息"), "no sign at the account");
            On("Glove", UnityEngine.Object.FindObjectsByType<Button>().First(b => b.name == "Glove").gameObject);
            await wait(0.8f);
            Must(Count("Title") == 1 && !Sees("账号信息"), "two signs at once");
            await picture("one-sign.png");
            Touch("Glove", false);

            // A friend's request: the red sign on every page.
            RawImage Alert() => UnityEngine.Object.FindObjectsByType<RawImage>().FirstOrDefault(one => one.name == "ui/home-alert" && one.isActiveAndEnabled);
            Must(!Alert(), "the red sign without a request");
            friend = parts[1][..8] + "f" + UnityEngine.Random.Range(100, 1000);
            string place = Server.Place;
            // Its login is kept elsewhere; the lobby, which goes on meanwhile, must still find the announcement seen.
            Server.Place += ".friend";
            PlayerPrefs.SetString(Server.Place + ".promotion", PlayerPrefs.GetString(place + ".promotion"));
            var other = new Server();
            await other.DevGo(parts[0]).Enter(friend, parts[2], friend);
            foreach (string key in new[] { "address", "token", "promotion" }) PlayerPrefs.DeleteKey($"{Server.Place}.{key}");
            Server.Place = place;
            await other.DevBefriend(parts[1]);
            await Until(() => Alert(), "the red sign of a request");
            await picture("alert.png");
            await PressName("单人游戏", 0);
            Must(Alert(), "no red sign on another page");
            await PressName("全部菜单", 0);
            Must(!Has("≡快速进入设置") && Has("≡单人游戏"), "shortcuts in the menu away from the lobby");
            await picture("single-menu.png");
            await Hit(Key.Escape);
            Must(!Has("Outside") && Has("›计时赛"), "Escape does more than close the menu");
            await PressName("大厅", 0);

            await Resources(wait, picture);
        }

        /// <summary>The player's own room, from the server, and the usual one again.</summary>
        static async Awaitable Rooms(Server server, Func<float, Awaitable> wait, Func<string, Awaitable> picture)
        {
            foreach (int id in new[] { 3, 0 })
            {
                await server.DevRoom(id);
                await PressName("单人游戏", 0);
                await PressName("大厅", 0);
                await Until(() => HomeRoom.Current, "the room " + id);
                await wait(1.5f);
                await picture($"room{id}.png");
            }
        }

        static async Awaitable Resources(Func<float, Awaitable> wait, Func<string, Awaitable> picture)
        {
            // The folder may be a player's: only what this walk fetched is deleted again.
            PackStore.Look();
            var before = Content.Held();
            await PressName("资源下载", 0);
            Must(Sees("由游戏更新管理：界面"), "no window for the resources");
            await picture("fetch.png");
            await PressName("▤赛道", 0);
            await picture("fetch-tracks.png");
            var themes = PackStore.Groups[1].parts;
            int at = Enumerable.Range(0, themes.Length).Where(i => PackStore.Of(themes[i]).here == 0).OrderBy(i => themes[i].bytes).DefaultIfEmpty(-1).First();
            if (at < 0)
            {
                Debug.Log("Dev test: there are packs of every theme here already; fetching and deleting was not walked");
                await PressName("关闭", 0);
                return;
            }
            for (int i = 0; i < at / 10; i++) await PressName("下一页", 0);
            await PressName("▤" + themes[at].title, 0);
            await PressName("下载", 0);
            await wait(0.6f);
            await picture("fetch-going.png");
            await Until(() => PackStore.Of(themes[at]).Complete || PackStore.Failure != null, "the packs of a theme");
            Must(PackStore.Failure == null, "a download failed: " + PackStore.Failure);
            await wait(0.6f);
            await picture("fetch-done.png");
            await PressName("删除", 0);
            Must(Sees("已下载的资源，释放"), "no question before the packs are deleted");
            await picture("fetch-ask.png");
            await Hit(Key.Escape);
            Must(!Sees("已下载的资源，释放") && Has("▤赛道"), "Escape closes more than the question");
            Must(PackStore.Of(themes[at]).Complete, "deleted without a yes");
            await PressName("删除", 0);
            await PressName("删除确定", 0);
            Must(PackStore.Of(themes[at]).here == 0 && Sees("未下载"), "the packs are still here");
            await PressName("全部下载", 0);
            await wait(0.6f);
            await picture("fetch-all.png");
            await Hit(Key.Escape);
            Must(!Has("▤赛道") && Sees("下载中"), "no progress in the top line");
            await picture("fetch-label.png");
            await PressName("资源下载", 0);
            await PressName("暂停全部", 0);
            await Until(() => PackStore.Jobs.Count == 0 && PackStore.Loading.Count == 0, "the end of the downloads");
            await PressName("关闭", 0);
            await Until(() => Sees("资源下载"), "the old words in the top line");
            foreach (var pack in PackStore.Groups.SelectMany(group => group.packs))
                if (pack.hash != null && !before.Contains(pack.hash)) System.IO.File.Delete(Content.PlaceOf(pack));
            PackStore.Look();
        }

        /// <summary>Logs in again in the window over the darkened lobby.</summary>
        static async Awaitable Again(string[] parts, Func<string, Awaitable> picture, string name)
        {
            await Until(() => UnityEngine.Object.FindObjectsByType<InputField>().Any(f => f.name == "账号名"), "the login after the logout");
            Must(Has("登录") && Count("Room") == 1 && Count("Toast") == 0, "the lobby is gone behind the login");
            // Its pictures go on turning, longer than one of them stands.
            for (float end = Time.realtimeSinceStartup + 6; Time.realtimeSinceStartup < end;) await Awaitable.NextFrameAsync();
            Must(Count("Carousel") == 1 && UnityEngine.Object.FindObjectsByType<RectTransform>().First(one => one.name == "Carousel" && one.gameObject.activeInHierarchy).GetComponentInChildren<RawImage>(), "no pictures behind the login");
            Must(Count("Language") == 0, "the language behind the login");
            await picture(name);
            await Hit(Key.Escape);
            Must(Has("登录") && Count("Room") == 1, "Escape leaves the login");
            await PressName("注册新账号", 0);
            await PressName("已有账号，去登录", 0);
            UnityEngine.Object.FindAnyObjectByType<RaceGame>().DevAccount.DevGo(parts[0]);
            Type("账号名", parts[1]); Type("密码", parts[2]);
            await PressName("登录", 0);
            await Until(() => Has("Account"), "the login again");
        }
    }
}
#endif
