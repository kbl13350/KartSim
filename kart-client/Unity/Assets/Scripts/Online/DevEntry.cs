#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Linq;
using System.Net;
using System.Text;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    public sealed partial class Server
    {
        /// <summary>Development builds only: as if this were the server of the last time.</summary>
        internal Server DevGo(string address)
        {
            address = address.Contains("://") ? address : "http://" + address;
            if (address != Address) (Address, Catalog) = (address, null);
            return this;
        }
    }

    sealed partial class DesktopPages
    {
        internal void DevGate() => Gate();
    }

    /// <summary>What comes before the lobby in the walk through the desktop's pages.</summary>
    static partial class DevOnline
    {
        /// <summary>A server that only answers to the login, in the way it is told to.</summary>
        sealed class Stand : IDisposable
        {
            /// <summary>A port of its own, for two walks may run at the same time.</summary>
            public readonly string Address = "http://127.0.0.1:" + (20000 + System.Diagnostics.Process.GetCurrentProcess().Id % 20000);
            public string registration = "open";
            /// <summary>Nothing, or why it refuses: OLD without a word, else the code.</summary>
            public string trouble, reason = "测试原因";
            /// <summary>It lets everybody in, but then knows nothing of the account.</summary>
            public bool open;
            /// <summary>Then it knows a new driver, but cannot read what they have.</summary>
            public bool player;
            public float slow;
            readonly HttpListener listener = new();

            public Stand()
            {
                listener.Prefixes.Add(Address + "/");
                listener.Start();
                Serve();
            }

            async void Serve()
            {
                while (listener.IsListening)
                {
                    HttpListenerContext asked;
                    try { asked = await listener.GetContextAsync(); }
                    catch (Exception) { return; }  // it is closed
                    Answer(asked);
                }
            }

            async void Answer(HttpListenerContext asked)
            {
                for (float end = Time.realtimeSinceStartup + slow; Time.realtimeSinceStartup < end;) await Awaitable.NextFrameAsync();
                string path = asked.Request.Url.AbsolutePath;
                if (player && path.StartsWith("/api/"))
                {
                    Say(asked, path == "/api/account" ? 200 : 503, path != "/api/account" ? "{\"error\":\"DATA_SERVICE_UNAVAILABLE\"}"
                        : "{\"account\":{\"username\":\"kc_stand\",\"nickname\":\"kc_stand\"},\"progress\":{\"level\":1},\"wallet\":{},\"stats\":{},\"onboarded\":false}");
                    return;
                }
                bool config = path.EndsWith("/config"), enters = open && path.EndsWith("/login");
                string text = enters ? "{\"token\":\"stand\"}" : open && !config ? "{\"error\":\"LOGIN_REQUIRED\"}" : config && trouble == null ? $"{{\"loginRequired\":true,\"registration\":\"{registration}\"}}"
                    : trouble == "OLD" ? "404 page not found" : trouble == null ? "{\"error\":\"ACCOUNT_BANNED\",\"until\":1893456000000,\"reason\":\"" + reason + "\"}" : $"{{\"error\":\"{trouble}\"}}";
                Say(asked, enters || config && trouble == null ? 200 : open ? 401 : trouble switch { "OLD" => 404, null => 403, _ => 429 }, text);
            }

            static void Say(HttpListenerContext asked, int code, string text)
            {
                asked.Response.StatusCode = code;
                var bytes = Encoding.UTF8.GetBytes(text);
                asked.Response.OutputStream.Write(bytes, 0, bytes.Length);
                asked.Response.Close();
            }

            public void Dispose() => listener.Close();
        }

        static InputField Field(string name) => UnityEngine.Object.FindObjectsByType<InputField>().FirstOrDefault(field => field.isActiveAndEnabled && field.name == name);

        /// <summary>The login of a new player: what the page refuses by itself, what the server does, the three kinds of registration. It ends with a new driver.</summary>
        static async Awaitable Login(string[] parts, Func<float, Awaitable> wait, Func<string, Awaitable> picture)
        {
            async Awaitable Refused(string button, string words, string name = null)
            {
                await PressName(button, 0);
                await Until(() => Sees(words), "the refusal " + words);
                if (name != null) await picture(name);
            }
            await Until(() => Field("账号名"), "the login");
            await wait(0.6f);
            await picture("login.png");
            Must(Sees("正在连接账号服务，请完成登录") && Sees("40%") && Count("Language") == 1, "the screen of the start is not behind the login");
            await Point("登录", 0);
            await picture("login-over.png");
            await Point("登录", 0, down: true);
            await picture("login-down.png");
            await Point("登录", 0, false);
            // The list of the languages, over the screen of the start.
            Type("账号名", "test_rider");
            await PressName("Language", 0);
            await PressName("◦English", 0);
            Must(GameLanguage.Index == 1 && Sees("English") && !Sees("正在连接账号服务，请完成登录"), "English login");
            Must(Field("账号名").text == "test_rider", "changing languages discarded the account name");
            await picture("login-language.png");
            await PressName("Language", 0);
            await PressName("◦中文", 0);
            Must(GameLanguage.Index == 0 && Sees("正在连接账号服务，请完成登录"), "Chinese login");
            Type("账号名", "");
            await PressName("Language", 0);
            Must(Count("List") == 1, "the list of the languages");
            await Click(300, 300);
            await Point(0f, 900f);
            Must(Count("List") == 0, "a click elsewhere leaves the list open");
            await PressName("Language", 0);
            await Hit(Key.Escape);
            Must(Count("List") == 0 && Has("登录"), "Escape leaves the list open, or the login too");
            // The keyboard alone: from the password over the first button to the second.
            Field("密码").Select();
            await wait(0.1f);
            await Hit(Key.Tab);
            await picture("login-tab.png");
            await Hit(Key.Tab);
            await Hit(Key.Enter);
            Must(Has("已有账号，去登录"), "Enter does not press the button that Tab has come to");
            await PressName("已有账号，去登录", 0);
            await Refused("登录", "请输入账号名。", "login-empty.png");
            Type("账号名", parts[1]);
            await Hit(Key.Enter);
            await Until(() => Sees("请输入密码。"), "Enter tries to log in");
            var game = UnityEngine.Object.FindAnyObjectByType<RaceGame>();
            async Awaitable At(string address)
            {
                game.DevAccount.DevGo(address);
                ((DesktopPages)game.DevOnlinePages).DevGate();
                for (int i = 0; i < 3; i++) await Awaitable.NextFrameAsync();
                await Until(() => Field("账号名"), "the login of the server " + address);
                Type("账号名", parts[1]);
                Type("密码", parts[2]);
            }

            using (var stand = new Stand { registration = "invite" })
            {
                await At(stand.Address);
                Must(Has("用邀请码注册"), "a server that wants to be asked");
                await picture("login-invite.png");
                await PressName("用邀请码注册", 0);
                Must(Field("邀请码") && !Has("有邀请码？") && Field("账号名").text == parts[1], "the registration with an invitation");
                await picture("register-invite.png");
                stand.registration = "closed";
                await At(stand.Address);
                Must(!Has("用邀请码注册") && !Has("注册新账号") && !Field("邀请码") && Sees("请使用已有账号登录后进入游戏。"), "a server that takes nobody more");
                await picture("login-closed.png");
                stand.slow = 0.7f;
                await PressName("登录", 0);
                Must(Sees("正在登录…") && !Field("账号名").interactable, "nothing tells that the server is asked");
                await picture("login-busy.png");
                await Until(() => Sees("账号已被封禁，解封时间：2030-01-01 08:00（原因：测试原因）"), "the ban");
                await picture("login-ban.png");
                stand.reason = "使用第三方程序修改车辆速度并在排位赛中多次获胜，经人工复核录像后确认，如有异议请联系管理员并提供比赛时间和房间名称";
                await PressName("登录", 0);
                await Until(() => Sees("比赛时间和房间名称）"), "the end of a long refusal");
                Must(UnityEngine.Object.FindObjectsByType<RectTransform>().Single(one => one.name == "Said").childCount == 3, "a long refusal does not take three lines");
                await picture("login-banlong.png");
                (stand.slow, stand.open) = (1.2f, true);
                await PressName("登录", 0);
                await Until(() => Sees("正在读取账号…"), "a word while the account is read");
                Must(!Field("账号名"), "the login stays while the account is read");
                await picture("login-reading.png");
                await Until(() => Field("账号名"), "the login again when the server does not know it any more");
                Type("账号名", parts[1]);
                Type("密码", parts[2]);
            }

            await At(parts[0]);
            Must(Has("注册新账号"), "the open server");
            await Refused("登录", "账号或密码错误。", "login-wrong.png");
            await PressName("注册新账号", 0);
            Must(!Sees("账号或密码错误。") && Field("密码").text == parts[2], "what was typed is kept, what was told is not");
            await picture("register.png");
            Type("确认密码", "something else");
            await Refused("注册并登录", "两次输入的密码不一致。", "register-wrong.png");
            Type("确认密码", parts[2]);
            await Refused("注册并登录", "昵称不能为空，且首尾不能有空格。");
            await PressName("有邀请码？", 0);
            Must(Field("邀请码") && !Has("有邀请码？"), "the line for an invitation");
            Must(Sees("昵称不能为空，且首尾不能有空格。"), "what was refused is not told any more with that line");
            await picture("register-code.png");
            await PressName("已有账号，去登录", 0);
            await PressName("注册新账号", 0);
            Type("游戏昵称", parts[1][..10]);
            await PressName("注册并登录", 0);
        }

        /// <summary>The new driver: every kind of cell, a name that is taken, and what comes afterwards.</summary>
        static async Awaitable NewDriver(string[] parts, Func<float, Awaitable> wait, Func<string, Awaitable> picture)
        {
            await Until(() => Sees("请输入您所需要的角色名称") && Sees("加载完成"), "the new driver, which comes with the lobby");
            await picture("entering.png");
            await Until(() => Sees("有正在进行的任务。"), "the tips behind the new driver");
            await Until(() => !Sees("加载完成"), "the lobby");
            Must(!UnityEngine.Object.FindObjectsByType<Canvas>().Any(one => one.name == "创建车手"), "the new driver still lies over everything");
            Must(Count("Room") == 1 && Count("Carousel") == 1 && Count("Language") == 1 && !Has("Account"), "no darkened lobby behind the new driver");
            await Hit(Key.Escape);
            Must(Sees("创建车手") && Field("角色名称").text == parts[1][..10], "Escape leaves the new driver");
            await wait(1);
            await picture("create.png");
            // Marked letters, then Tab: to the button without a look, to the languages with their ring, and back.
            var typedName = Field("角色名称");
            (typedName.selectionAnchorPosition, typedName.selectionFocusPosition) = (1, 4);
            await wait(0.1f);
            await picture("create-marked.png");
            await Hit(Key.Tab);
            Must(!typedName.isFocused && Count("Ring") == 0, "Tab does not leave the name");
            await Hit(Key.Tab);
            Must(Count("Ring") == 1, "Tab does not come to the languages");
            await picture("create-tab.png");
            await Hit(Key.Tab);
            Must(typedName.isFocused && Count("Ring") == 0, "Tab does not come back to the name");
            await Point("黑妞", 0, down: true);
            await picture("create-pressed.png");
            await Point("黑妞", 0, false);
            await PressName("黑妞", 0); await PressName("蓝色染色剂", 0); await PressName("紫色喷漆", 0);
            await Point("黑妞", 0); await Point("青绿色染色剂", 0); await Point("进行下一阶段", 0);
            await wait(1);
            await picture("create-other.png");
            await Point("黑妞", 0, false); await Point("皮蛋", 0); await Point("青绿色染色剂", 0, false); await Point("进行下一阶段", 0, down: true); await Point("紫色喷漆", 0);
            await picture("create-over.png");
            await Point("皮蛋", 0, false); await Point("进行下一阶段", 0, false); await Point("紫色喷漆", 0, false);
            // The same driver as in the pictures of the web client.
            await PressName("皮蛋", 0); await PressName("绿色染色剂", 0); await PressName("绿色喷漆", 0);
            Type("角色名称", "  ");
            await PressName("进行下一阶段", 0);
            Must(Has("进行下一阶段"), "a driver without a name");
            Type("角色名称", "<b>");
            await PressName("进行下一阶段", 0);
            await PressName("确定", 0);
            await Until(() => Has("重新填写"), "the refusal of the name");
            await wait(0.5f);
            await picture("create-refused.png");
            Must(Count("Language") == 0 && Sees("昵称 1–16 字"), "the words of the refusal");
            Must(HomeRoom.Current && !KartStage.Current, "the lobby has its kart while a new driver is made");
            await Hit(Key.Enter);
            Must(Field("角色名称").text == "<b>", "the refused name is not there again");
            Type("角色名称", parts[1]);
            await PressName("进行下一阶段", 0);
            await wait(1);
            await picture("create2.png");
            await PressName("确定", 0);
            await Until(() => Sees("新手礼包已放入车库"), "the words about the starter's gift");
            await picture("starter.png");
        }

        /// <summary>After a logout from a server that is not well: its windows, and the login when it is well again.</summary>
        static async Awaitable Unwell(RaceGame game, Func<float, Awaitable> wait, Func<string, Awaitable> picture, Func<Awaitable> leave)
        {
            using var stand = new Stand { slow = 1.2f, trouble = "OLD" };
            game.DevAccount.DevGo(stand.Address);
            await leave();
            await Until(() => Sees("正在连接数据服务…"), "a word while the server is asked");
            await picture("gate-waiting.png");
            await Until(() => Sees("数据服务尚未更新到账号版本"), "the old server");
            await wait(0.3f);
            await picture("gate-old.png");
            (stand.slow, stand.trouble) = (0, "RATE_LIMITED");
            await PressName("重试", 0);
            await Until(() => Sees("请求过于频繁"), "the second try");
            await picture("gate-many.png");
            Must(!Has("更换服务器"), "another server is offered");
            stand.trouble = null;
            await PressName("重试", 0);
            await Until(() => Field("账号名"), "the login when the server is well again");
        }

        /// <summary>What a new driver has cannot be read: told before the lobby, until the server does not know the login any more.</summary>
        static async Awaitable Unread(string[] parts, RaceGame game, Func<float, Awaitable> wait, Func<string, Awaitable> picture, Func<Awaitable> leave)
        {
            using var stand = new Stand { open = true, player = true };
            game.DevAccount.DevGo(stand.Address);
            await leave();
            await Until(() => Field("账号名"), "the login of the other server");
            Type("账号名", "kc_stand");
            Type("密码", "kc_stand");
            await PressName("登录", 0);
            async Awaitable Told()
            {
                await Until(() => Sees("无法读取账号档案：数据服务暂时不可用，请稍后再试。") && Has("重试"), "the words about the profile");
                Must(Sees("正在读取车手档案") && Sees("50%") && !Sees("创建车手") && !Has("Account"), "the profile is not read before the lobby");
            }
            await Told();
            await wait(0.3f);
            await picture("profile.png");
            await PressName("重试", 0);
            await Told();
            stand.player = false;
            await PressName("重试", 0);
            await Until(() => Sees("登录已失效，请重新登录。") && Has("重新登录"), "the end of the login");
            await wait(0.3f);
            await picture("profile-ended.png");
            await PressName("重新登录", 0);
            await Until(() => Field("账号名"), "the login over the screen of the start");
            game.DevAccount.DevGo(parts[0]);
            Type("账号名", parts[1]);
            Type("密码", parts[2]);
            await PressName("登录", 0);
            await Until(() => Has("Account"), "the login to the first server again");
            Must(!Sees("加载完成") || Count("Start") == 1, "two screens of the start");
        }
    }
}
#endif
