using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// What the web client shows before its lobby: the screen of the start, the way to a login (account/login-gate.ts,
    /// ui/game-login.ts) and the new driver (timeattack/first-rider-dialog.ts).
    /// </summary>
    sealed partial class DesktopPages
    {
        const string NameLine = "账号名", NicknameLine = "游戏昵称", PasswordLine = "密码", AgainLine = "确认密码", InviteLine = "邀请码";

        Startup startup;
        RectTransform startLanguages;
        /// <summary>The game comes up, or someone else has logged in; later nothing stands between the pages.</summary>
        bool entering = true;
        /// <summary>Who may register: open, invite or closed.</summary>
        string registration = "open";
        bool registering, invited;
        readonly Dictionary<string, string> typed = new();

        // ---- the screen of the start

        void Starting(string text, float done)
        {
            if (!entering) return;
            Start();
            if (Entered) startup.Reach("正在初始化音频与游戏场景", 60 + Mathf.Max(1, Mathf.Floor(done * 4)) * 10);
            else if (text == "正在登录") startup.Reach("正在加载车辆与赛道目录", 30);
            else startup.Reach("正在读取资源清单", 0);
        }

        void Start()
        {
            if (startup) return;
            startup = Startup.Create(menus.Safe);
            if (!server.LoggedIn) startLanguages = LanguageBox(startup.Stage);
        }

        bool Broken(string text)
        {
            if (!entering || !startup) return false;
            if (page) UnityEngine.Object.Destroy(page.gameObject);
            page = desk.Open(null);
            startup.Fail(text);
            return true;
        }

        /// <summary>The lobby is there; the screen of the start fades away over it.</summary>
        void Started()
        {
            entering = false;
            if (!startup) return;
            if (toast) toast.SetParent(menus.Safe, false);
            startup.Finish();
            startup = null;
        }

        // ---- the way to a login

        /// <summary>The film comes first; see Gate.</summary>
        public override async Awaitable Resume() => await Awaitable.NextFrameAsync();

        /// <summary>Asks the server first, then for the login of the last time, then the player.</summary>
        async void Gate()
        {
            while (true)
            {
                var over = Layer(0);
                Waiting(over, "正在连接数据服务…");
                try
                {
                    registration = await server.Registration();
                    if (!server.HasToken) break;
                    await server.Refresh();
                    if (over) Arrive(over);
                    return;
                }
                catch (ServerException refused)
                {
                    if (!over) return;
                    if (refused.EndsLogin) { server.Ended = null; break; }
                    await Asked(Layer(), "账号服务", AtGate(refused), "重试");
                }
            }
            typed.Clear();
            registering = invited = false;
            ShowLogin();
        }

        /// <summary>Someone is logged in: what they have, then what is needed for the lobby.</summary>
        async void Arrive(RectTransform over)
        {
            if (behind)  // the web client reads its page anew
            {
                ForgetHome();
                if (startup) UnityEngine.Object.Destroy(behind.gameObject);
                behind = null;
            }
            ForgetReady();
            (view, trial) = ("lobby", null);
            if (startLanguages) UnityEngine.Object.Destroy(startLanguages.gameObject);
            entering = true;
            if (page) UnityEngine.Object.Destroy(page.gameObject);
            page = desk.Open(null);
            Start();
            startup.Reach("正在读取车手档案", 50);
            await Own();
            Hush();
            home();
        }

        async Awaitable Own()
        {
            while (server.LoggedIn)
                try { await server.LoadOwned(); return; }
                catch (ServerException refused)
                {
                    if (refused.EndsLogin || refused.Code == "PROFILE_NOT_FOUND" && !server.Me.onboarded) return;  // a new driver has none yet
                    await Asked(Layer(0), "账号档案", "无法读取账号档案：" + Refusal(refused), "重试");
                }
        }

        /// <summary>The ground of the windows here, mostly darkened: over the screen of the start, or over the page of who was here.</summary>
        RectTransform Layer(float dark = 0.45f)
        {
            if (!behind && !startup)  // the new driver's lobby is up
            {
                var over = Dialog("Login");
                WebUi.Fill(over, 0, 0, 1600, 900, new Color(0, 0, 0, dark), true);
                return over;
            }
            if (page && page != behind) UnityEngine.Object.Destroy(page.gameObject);
            desk.AtHome = false;
            page = WebUi.Box("Login", behind ? behind : startup.Stage, 0, 0, 1600, 900);
            dialog = null;
            WebUi.Fill(page, -1600, -900, 4800, 2700, new Color(0, 0, 0, dark), true);  // beside the stage too
            if (toast) toast.SetAsLastSibling();
            return page;
        }

        static RectTransform Pane(Transform parent, string title, float top, float width, float height, float line)
        {
            var pane = WebParts.Frame(parent, "entry/window", 800 - width / 2, top, width, height, 41, 1);
            WebParts.Word(parent, title, 800, top + line, 20, 0xffffff, TextAnchor.MiddleCenter);
            return pane;
        }

        /// <summary>The line over the buttons, from one whole pixel of the browser's canvas to the next: in a small window both may be the same, and there is none.</summary>
        static void Line(Transform over, float x, float y, float width)
        {
            float scale = over.lossyScale.y, left = over.position.x, top = Screen.height - over.position.y;
            static float Whole(float at, float from, float scale) => (Mathf.Floor(from + 0.01f) + Mathf.Floor(at * scale + 0.501f) - from) / scale;
            float upper = Whole(y, top, scale), lower = Whole(y + 1, top, scale), start = Whole(x, left, scale);
            if (lower - upper > 0.01f) WebUi.Draw(over, "entry/line", start, upper, Whole(x + width, left, scale) - start, lower - upper);
        }

        /// <summary>Shown only when it takes longer than a moment.</summary>
        async void Waiting(RectTransform over, string text)
        {
            for (float end = Time.realtimeSinceStartup + 0.3f; Time.realtimeSinceStartup < end;) await Awaitable.NextFrameAsync();
            if (!over) return;
            over.GetComponentInChildren<Image>().color = new Color(0, 0, 0, 0.45f);
            Pane(over, "账号服务", 365, 464, 170, 32);
            Plain(over, text, 800, 473, 16, Navy, TextAnchor.MiddleCenter, true);
        }

        // The inks of a button's word: at rest, with the mouse on it, pressed, not to be used.
        static readonly int[] mainInks = { 0xffffff, 0xffffff, 0x183768, 0xdcdcdc }, otherInks = { 0x404b5f, 0x6a7893, 0x232934, 0x838383 }, whiteInks = { 0xffffff, 0xffffff, 0xffffff, 0xffffff };

        /// <summary>A message with one button, or with a second one for another way; the answer is whether it was the first.</summary>
        static async Awaitable<bool> Asked(RectTransform over, string title, string text, string yes, string no = null)
        {
            var words = WebUi.Say(over, "", 596, 0, 408, 30, 16, Navy);
            Wrap(words, text, 408);
            string[] lines = words.text.Split('\n');
            UnityEngine.Object.Destroy(words.gameObject);
            float more = 12 * (lines.Length - 1), top = 340 - more;
            Pane(over, title, top, 464, 219 + 2 * more, 31);
            WebUi.Draw(over, "entry/sign", 778, top + 53, 44, 44);
            for (int i = 0; i < lines.Length; i++)
                WebParts.Word(over, lines[i], 800, Mathf.Floor(top + 120 + more + 27 * (i - (lines.Length - 1) / 2f) + 0.5f), 16, Navy, TextAnchor.MiddleCenter);
            Line(over, 596, top + 142 + 2 * more, 408);
            var answer = new AwaitableCompletionSource<bool>();
            void Say(bool first) => answer.TrySetResult(first);
            float low = top + 158 + 2 * more;
            var pushes = new List<WebPush> { WebPush.Create(over, yes, no == null ? 734 : 663, low, 132, 42, true, () => Say(true), mainInks) };
            if (no != null) pushes.Add(WebPush.Create(over, no, 805, low, 132, 42, false, () => Say(false), otherInks));
            var keys = over.gameObject.AddComponent<Fields>();
            keys.Set(new InputField[0], null, 0, pushes);
            over.gameObject.AddComponent<HomeKeys>().Set(() => Say(no == null), keys.Go);
            return await answer.Awaitable;
        }

        /// <summary>The login or the registration. What was typed stays when the one turns into the other; `told` is what was refused before.</summary>
        void ShowLogin(string focus = null, string told = "")
        {
            bool asks = registering && registration == "open" && !invited, two = registration != "closed";
            var rows = new List<string> { NameLine };
            if (registering) rows.Add(NicknameLine);
            rows.Add(PasswordLine);
            if (registering) rows.Add(AgainLine);
            if (registering && !asks && two) rows.Add(InviteLine);
            float high = 208 + 44 * rows.Count + (registering ? 24 : 0) + (asks ? 28 : 0), top = 450 - high / 2, y = top + 101, low = top + high;
            var over = Layer();
            Pane(over, registering ? "跑跑卡丁车 · 注册新账号" : "跑跑卡丁车 · 账号登录", top, 540, high, 32);
            Plain(over, two ? "登录或注册账号后进入游戏，等级、金币和车库都保存在账号中。" : "请使用已有账号登录后进入游戏。", 808, top + 75, 13, Navy, TextAnchor.MiddleCenter);

            Action enter = null;
            var fields = new List<WebField>();
            var pushes = new List<WebPush>();
            foreach (string row in rows)
            {
                WebParts.Word(over, row, 686, y + 22, 15, 0x486aa3, TextAnchor.MiddleRight, width: 125);
                WebParts.Frame(over, "entry/field", 698, y, 330, 32, 6, 1);
                var ring = Focus(over, 697, y - 1, 332, 34);
                bool secret = row is PasswordLine or AgainLine;
                var field = WebUi.Type(over, row, 699, y + 1, 328, 30, 16, 0x486aa3, secret, row switch { NameLine => 24, NicknameLine => 16, _ => 128 });
                field.textComponent.fontStyle = FontStyle.Bold;
                field.textComponent.rectTransform.anchoredPosition = new Vector2(3, 0);
                field.asteriskChar = '•';
                (field.stays, field.inset) = (true, 3);
                Heard.Of(field, false, false);
                field.text = typed.GetValueOrDefault(row, "");
                field.onValueChanged.AddListener(text => typed[row] = text);
                field.show = ring.gameObject.SetActive;
                fields.Add(field);
                y += 44;
            }
            if (registering)
            {
                Plain(over, "账号名 3–24 位字母、数字或下划线；游戏昵称 1–16 字；密码至少 8 位。", 808, y + 8, 12, 0x6e788c, TextAnchor.MiddleCenter);
                y += 24;
            }
            if (asks)
            {
                pushes.Add(WebPush.Plain(WebUi.Press(over, "有邀请码？", 698, y, 96, 22, () => { invited = true; ShowLogin(InviteLine, told); })));
                WebParts.Word(over, "有邀请码？", 698, y + 17, 14, 0x1e6ed2);
                y += 28;
            }
            var said = WebUi.Box("Said", over, 0, 0, 1600, 900);
            void Say(string text, bool now)
            {
                told = text;
                WebParts.Clear(said);
                var all = Plain(said, text, 568, y + 14.5f, 13, now ? Navy : 0xcd2d23, TextAnchor.MiddleLeft, !now);
                Wrap(all, text, 480);
                string[] lines = all.text.Split('\n');
                all.text = lines[0];
                all.rectTransform.anchoredPosition += new Vector2(0, 8.5f * (lines.Length - 1));
                for (int i = 1; i < lines.Length; i++) Plain(said, lines[i], 568, y + 14.5f + 17 * (i - (lines.Length - 1) / 2f), 13, 0xcd2d23, TextAnchor.MiddleLeft, true);
            }
            Say(told, false);
            Line(over, 555, low - 77, 490);
            var ok = WebPush.Create(over, registering ? "注册并登录" : "登录", two ? 641 : 725, low - 63, 150, 38, true, () => enter());
            var other = two ? WebPush.Create(over, registering ? "已有账号，去登录" : registration == "invite" ? "用邀请码注册" : "注册新账号", 809, low - 63, 150, 38, false, () => { registering = !registering; ShowLogin(); }) : null;
            pushes.Add(ok);
            if (other) pushes.Add(other);

            bool busy = false;
            void Show(string text, bool now)
            {
                busy = now;
                Say(text, now);
                foreach (var field in fields) field.interactable = !now;
                foreach (var push in pushes) push.Off = now;
            }
            string Problem()
            {
                string Typed(string row) => typed.GetValueOrDefault(row, "");
                if (!registering) return Typed(NameLine) == "" ? "请输入账号名。" : Typed(PasswordLine) == "" ? "请输入密码。" : null;
                string nickname = Typed(NicknameLine), password = Typed(PasswordLine);
                return Typed(AgainLine) != password ? "两次输入的密码不一致。" : !Regex.IsMatch(Typed(NameLine), "^[A-Za-z0-9_]{3,24}$") ? "账号名须为 3–24 位字母、数字或下划线。"
                    : nickname == "" || nickname != nickname.Trim() ? "昵称不能为空，且首尾不能有空格。" : nickname.Any(one => char.IsControl(one) || one is '<' or '>') ? "昵称不能包含控制字符或尖括号。"
                    : password.Length < 8 ? "密码至少 8 位。" : registration == "invite" && Typed(InviteLine) == "" ? "请输入邀请码。" : null;
            }
            enter = async () =>
            {
                if (busy) return;
                if (Problem() is { } problem) { Show(problem, false); return; }
                Show(registering ? "正在注册…" : "正在登录…", true);
                bool entered = false;
                void Reads()
                {
                    if (!over) return;
                    entered = true;
                    Waiting(over = Layer(0), "正在读取账号…");
                }
                try { await server.Enter(typed[NameLine], typed[PasswordLine], registering ? typed[NicknameLine] : null, typed.GetValueOrDefault(InviteLine), Reads); }
                catch (ServerException refused)
                {
                    if (!over) return;
                    if (entered) { server.Ended = null; Gate(); }
                    else Show(refused.Code == "INVALID_INVITE" && registration == "open" ? "该账号名需要有效的邀请码，请点击「有邀请码？」填写后再注册。" : Refusal(refused), false);
                    return;
                }
                if (over) Arrive(over);
            };
            int first = Mathf.Max(0, focus != null ? rows.IndexOf(focus) : fields.FindIndex(field => field.text == ""));
            over.gameObject.AddComponent<Fields>().Set(fields.ToArray(), () => enter(), first, pushes);
        }

        /// <summary>Words of the page's own font: the web client reads it only for the lobby and has the system's until then.</summary>
        Text Plain(Transform over, string text, float x, float line, float px, int color, TextAnchor anchor, bool heavy = false) =>
            behind || !startup ? WebParts.Word(over, text, x, line, px, color, anchor) : Startup.Word(over, text, x, line, px, WebUi.Hex(color), anchor, heavy);

        /// <summary>
        /// Tab goes round through the fields and then the buttons, Enter does what the page is for or presses the button it has come
        /// to, Space only that. Such a button looks as with the mouse on it until the mouse moves, or has a mark of its own.
        /// </summary>
        sealed class Fields : MonoBehaviour
        {
            InputField[] fields;
            IReadOnlyList<WebPush> pushes;
            /// <summary>What Tab comes to after the buttons, if it is there.</summary>
            public Func<WebPush> last;
            Action enter;
            WebPush at;
            Vector2 mouse;
            /// <summary>A field had the keys when the last picture was drawn: Enter takes them from it.</summary>
            bool typing;
            /// <summary>What had the keys last, the buttons after the fields: Tab goes on from there, also when that was switched off meanwhile.</summary>
            int was = -1;
            static int struck = -1;

            /// <summary>Without `enter` a window has the other keys itself, see Go; without fields its first button is lit from the start.</summary>
            public void Set(InputField[] fields, Action enter, int first = 0, IReadOnlyList<WebPush> pushes = null)
            {
                (this.fields, this.enter, this.pushes) = (fields, enter, pushes ?? Array.Empty<WebPush>());
                if (fields.Length == 0) To(this.pushes[was = first]);
                else if (!Application.isBatchMode) fields[first].Select();
            }

            public static Vector2 Pointer => Mouse.current?.position.ReadValue() ?? default;

            void To(WebPush push)
            {
                if (at) at.Lit = false;
                at = push;
                if (push) (push.Lit, mouse) = (true, Pointer);
            }

            void Step(int by)
            {
                var pushes = last?.Invoke() is { } more && more ? this.pushes.Append(more).ToList() : this.pushes.ToList();
                int count = fields.Length + pushes.Count, now = was;
                if (now < 0 && by < 0) now = 0;
                for (int i = 1; i <= count; i++)
                {
                    int next = ((now + by * i) % count + count) % count;
                    if (next == now || !(next < fields.Length ? fields[next].interactable : !pushes[next - fields.Length].Off)) continue;
                    was = next;
                    To(next < fields.Length ? null : pushes[next - fields.Length]);
                    if (at) EventSystem.current.SetSelectedGameObject(null); else fields[next].Select();
                    return;
                }
            }

            /// <summary>Enter, or Space on a button.</summary>
            public void Go() { if (at) at.Pushed(); else if (typing) enter?.Invoke(); }

            void LateUpdate()
            {
                int now = Array.FindIndex(fields, field => field.isFocused);
                if (typing = now >= 0) was = now;
            }

            void Update()
            {
                if (at && (at.Off || fields.Any(field => field.isFocused))) To(null);
                if (at && !at.Marked && Pointer != mouse) at.Lit = false;
                if (Mouse.current?.leftButton.wasPressedThisFrame == true)
                {
                    var all = pushes.ToList();
                    int touched = all.FindIndex(push => push.Touched);
                    was = touched < 0 ? -1 : fields.Length + touched;
                    if (touched >= 0) (at, mouse) = (all[touched], Pointer);
                }
                var keys = Keyboard.current;
                if (keys == null || Dropped.Open) return;
                if (keys.tabKey.wasPressedThisFrame) Step(keys.shiftKey.isPressed ? -1 : 1);
                if (enter != null && (keys.enterKey.wasPressedThisFrame || keys.numpadEnterKey.wasPressedThisFrame || at && keys.spaceKey.wasPressedThisFrame) && struck != Time.frameCount)
                {
                    struck = Time.frameCount;  // what comes up now does not have this key too
                    Go();
                }
            }
        }

        /// <summary>A button of the game's windows: blue for what the window is for, white for the other way.</summary>
        sealed class WebPush : MonoBehaviour
        {
            static readonly int[] onBlue = { 0xffffff, 0xffffff, 0xd4edfe, 0xd2d2d2 }, onWhite = { 0x3c3c3c, 0x005096, 0x356180, 0x5a5a5a };
            static readonly string[] looks = { "", "-over", "-down", "-off" };
            RawImage face;
            Text word;
            string look;
            int[] inks;
            int state;
            bool off, lit, still;
            Vector2 mouse;
            Action<bool> mark;

            public static WebPush Create(Transform parent, string text, float x, float y, float width, float height, bool main, Action pressed, int[] inks = null)
            {
                WebPush push = null;
                var place = WebParts.Stated(parent, text, x, y, width, height, pressed, state => { if (push) push.Show(state); });
                push = Plain(place);
                (push.look, push.inks) = ($"entry/{(main ? "main" : "second")}-{height}", inks ?? (main ? onBlue : onWhite));
                push.face = WebUi.Draw(place, push.look, 0, 0, width, height);
                push.word = WebParts.Word(place, text, width / 2, Mathf.Round(height / 2 + 6), 16, 0xffffff, TextAnchor.MiddleCenter, width: width - 12);
                push.Show(0);
                return push;
            }

            /// <summary>Words that are pressed, with one look.</summary>
            public static WebPush Plain(RectTransform place) => place.gameObject.AddComponent<WebPush>();

            /// <summary>Shows in another way than with the mouse on it that Tab has come to it, or not at all.</summary>
            public WebPush Mark(Action<bool> mark) { this.mark = mark; return this; }
            public bool Marked => mark != null;

            /// <summary>When it can be used again a browser does not know of the mouse on it before that moves.</summary>
            public bool Off { get => off; set { if (off && !value) (still, mouse) = (true, Fields.Pointer); off = value; GetComponent<Button>().interactable = !value; Show(state); } }
            public bool Lit { set { if (lit == value) return; lit = value; if (mark != null) mark(value); else Show(state); } }
            /// <summary>The mouse is on it.</summary>
            public bool Touched => state > 0;
            public void Pushed() { if (!off) GetComponent<Button>().onClick.Invoke(); }

            void Update() { if (still && Fields.Pointer != mouse) { still = false; Show(state); } }

            void Show(int now)
            {
                state = now;
                if (!face) return;
                int shown = off ? 3 : now == 1 && still ? 0 : now == 0 && lit && mark == null ? 1 : now;
                (face.texture, word.color) = (WebUi.Picture(look + looks[shown]), WebUi.Hex(inks[shown]));
            }
        }

        // ---- what the server refuses, in the web client's words

        /// <summary>Before anybody is logged in.</summary>
        static string AtGate(ServerException refused) => refused.Code switch
        {
            "ACCOUNT_BANNED" => Banned(refused),
            "NETWORK_ERROR" or "DATA_SERVICE_UNAVAILABLE" or "INTERNAL_ERROR" => "无法连接数据服务。请确认数据服务（kart-data）已经启动、网络正常，然后重试。",
            "NOT_FOUND" or "INVALID_RESPONSE" => "数据服务尚未更新到账号版本，请更新服务端后重试。",
            "RATE_LIMITED" or "TOO_MANY_ATTEMPTS" => "请求过于频繁，请稍后重试。",
            _ => "无法登录：" + Refusal(refused),
        };

        static string Refusal(ServerException refused) => refused.Code switch
        {
            "ACCOUNT_BANNED" => Banned(refused),
            "NETWORK_ERROR" => "无法连接数据服务，请检查网络后重试。",
            "INVALID_RESPONSE" or "NOT_FOUND" => "数据服务尚未更新到账号版本，请更新服务端后重试。",
            "INVALID_ACCOUNT_FIELDS" => "账号名须为 3–24 位字母、数字或下划线；昵称 1–16 字；密码至少 8 位。",
            "INVALID_NICKNAME" => "昵称须为 1–16 字，且不能包含尖括号或控制字符。",
            "INVALID_INVITE" => "邀请码无效或已被使用。",
            "USERNAME_TAKEN" => "账号名已被使用。",
            "NICKNAME_TAKEN" => "昵称已被使用。",
            "INVALID_CREDENTIALS" => "账号或密码错误。",
            "TOO_MANY_ATTEMPTS" => "尝试过于频繁，请稍后再试。",
            "RATE_LIMITED" => "操作过于频繁，请稍后再试。",
            "ACCOUNTS_UNAVAILABLE" => "账号服务尚未启用。",
            "DATA_SERVICE_UNAVAILABLE" or "INTERNAL_ERROR" => "数据服务暂时不可用，请稍后再试。",
            "REGISTRATION_CLOSED" => "当前服务器已关闭注册，请联系管理员。",
            "ACCOUNT_ONLINE" => "该账号已在其他地方在线，请先退出另一处登录。",
            "STARTER_ALREADY_CLAIMED" => "新手礼包已经领取过了。",
            "INVALID_STARTER" => "新手礼包只能选择皮蛋或黑妞，以及蓝、绿、青绿、紫色。",
            _ => refused.Message,
        };

        /// <summary>The end in Beijing's time, not before the real one; from 2099 on it is none.</summary>
        internal static string Banned(ServerException refused)
        {
            string why = string.IsNullOrWhiteSpace(refused.Reason) ? "" : $"（原因：{refused.Reason.Trim()}）";
            if (refused.Until <= 0) return why == "" ? "账号已被封禁。" : "账号已被封禁" + why;
            var end = DateTimeOffset.FromUnixTimeMilliseconds((refused.Until + 59999) / 60000 * 60000).ToOffset(TimeSpan.FromHours(8));
            return refused.Until >= 4070908800000 ? "账号已被永久封禁" + why : $"账号已被封禁，解封时间：{end:yyyy-MM-dd HH:mm}{why}";
        }

        // ---- a new driver

        const string Creation = "创建车手";
        static readonly Outfit First = new(0, 2, 4, 4);

        /// <summary>The window lies over the lobby, and over the screen of the start as long as that fades away.</summary>
        private protected override async void ShowCreate()
        {
            var fading = startup;
            ShowLobby();
            ShowCreate(server.Me.account.nickname, First.character, First.dye, First.paint);
            Started();
            if (!fading) return;
            var window = dialog;
            var above = window.gameObject.AddComponent<Canvas>();
            (above.overrideSorting, above.sortingOrder) = (true, 1);
            var clicks = window.gameObject.AddComponent<GraphicRaycaster>();
            while (fading && window) await Awaitable.NextFrameAsync();
            if (!window) return;
            UnityEngine.Object.Destroy(clicks);
            UnityEngine.Object.Destroy(above);
        }

        void ShowCreate(string name, int character, int dye, int paint)
        {
            var window = Dialog(Creation);
            WebUi.Fill(window, 0, 0, 1600, 900, new Color(0, 0, 0, 0.4f), true);
            WebParts.Frame(window, "entry/window", 322, 121, 956, 658, 41, 1);
            WebUi.Draw(window, "entry/back", 329, 161, 944, 617);
            WebParts.Word(window, Creation, 800, 152, 20, 0xffffff, TextAnchor.MiddleCenter);
            var model = Model.Show(window, server.Address);
            void Dress() => model.Dress(character, dye, paint);
            Dress();

            // First who it is.
            var first = WebUi.Box("First", window, 0, 0, 1600, 900);
            WebUi.Draw(first, "entry/info", 406, 179, 20, 20);
            WebParts.Word(first, "注意！在以下情况下，无需GM的事先通知，角色名称也将被更改。", 440, 196, 16, 0xffffff);
            foreach (var (rule, x, line) in new[] { ("- 有自称管理员意图的角色名称", 444, 227), ("- 角色名称中包含淫秽、反动的词汇，或脏话", 444, 257), ("- 有以道具，车手（账号）来换取 其它服务器或游戏账号意图的角色名称", 779, 227), ("- 违背社会传统观念的角色名称", 779, 257) })
                WebParts.Word(first, rule, x, line, 14, 0xff4545);
            foreach (var (sign, text, y) in new[] { ("driver", "角色", 291), ("dye", "染色剂", 406), ("paint", "喷漆", 496) })
            {
                WebUi.Draw(first, "entry/" + sign, 359, y, 32, 32);
                WebParts.Word(first, text, 396, y + 20, 16, 0xbbc6d7);
            }
            Action show = null;
            void Cell(string title, float x, float y, float size, Func<bool> on, string picture, Action choose)
            {
                var image = picture == null ? null : WebUi.Draw(first, $"entry/{picture}-off", x, y, size, size);
                var word = picture == null ? WebParts.Word(first, title, x + size / 2, y + 22, 12, 0xffffff, TextAnchor.MiddleCenter) : null;
                bool over = false;
                void Show()
                {
                    if (image) image.texture = WebUi.Picture($"entry/{picture}-{(on() ? over ? "on-over" : "on" : over ? "over" : "off")}");
                    if (word) word.color = WebUi.Hex(on() ? 0xffffff : 0x929eb2);
                }
                show += Show;
                void Pick() { if (on()) return; choose(); show(); Dress(); }
                WebParts.Stated(first, title, x, y, size, size, Pick, state => { over = state > 0; if (state == 2) Pick(); Show(); });
            }
            Cell("皮蛋", 368, 330, 52, () => character == 2, "face2", () => character = 2);
            Cell("黑妞", 430, 330, 52, () => character == 3, "face3", () => character = 3);
            // The game's files have no picture for blue; the web client writes its name.
            foreach (var (id, color, x) in new[] { (6, "蓝色", 368), (4, "绿色", 416), (5, "青绿色", 464), (7, "紫色", 512) })
            {
                string picture = id == 6 ? null : "color" + id;
                Cell(color + "染色剂", x, 445, 38, () => dye == id, picture, () => dye = id);
                Cell(color + "喷漆", x, 535, 38, () => paint == id, picture, () => paint = id);
            }
            WebParts.Word(first, "请输入您所需要的角色名称", 811, 648, 16, 0xffffff, TextAnchor.MiddleCenter, 2).Rimmed(1, Navy);
            WebParts.Frame(first, "entry/field", 681, 664, 240, 32, 6, 1);
            var field = WebUi.Type(first, "角色名称", 681, 664, 240, 32, 14, Navy, limit: 16, anchor: TextAnchor.MiddleCenter);
            field.stays = true;
            Heard.Of(field, false, false);
            field.textComponent.fontStyle = FontStyle.Bold;
            field.text = name;
            field.selectionColor = Color.black;
            field.textComponent.gameObject.AddComponent<MarkedLetters>().field = field;

            // Then once more all together.
            var second = WebUi.Box("Second", window, 0, 0, 1600, 900);
            second.gameObject.SetActive(false);
            WebParts.Word(second, "新手", 801, 207, 14, 0xdde8ff, TextAnchor.MiddleCenter);
            var whole = WebParts.Word(second, "", 800, 239, 20, 0xffffff, TextAnchor.MiddleCenter);
            var keys = window.gameObject.AddComponent<HomeKeys>();
            keys.Set(() => { }, null);  // there is no way back
            void Next()
            {
                if (field.text.Trim() == "" || second.gameObject.activeSelf) return;
                whole.text = name = field.text.Trim();
                first.gameObject.SetActive(false);
                second.gameObject.SetActive(true);
            }
            // Tab goes to the button, which does not show it, and on to the box for the language.
            void Keys(Transform on, string text, Action pressed, params InputField[] fields)
            {
                var push = WebPush.Create(on, text, 726, 713, 150, 35, true, pressed, whiteInks).Mark(_ => { });
                var tab = on.gameObject.AddComponent<Fields>();
                tab.last = () => languageBox ? languageBox.GetComponentInChildren<WebPush>() : null;
                tab.Set(fields, pressed, 0, new[] { push });
            }
            Keys(first, "进行下一阶段", Next, field);
            Keys(second, "确定", () => Create(name, character, dye, paint));
        }

        async void Create(string name, int character, int dye, int paint)
        {
            var over = Dialog(Creation);  // the lobby stands there, but cannot be used yet
            try
            {
                if (name != server.Me.account.nickname) await server.Rename(name);
                await server.TakeStarter(character, paint, dye);
            }
            catch (ServerException refused)
            {
                if (refused.EndsLogin) { home(); return; }
                if (refused.Code is "STARTER_ALREADY_CLAIMED" or "ALREADY_OWNED")
                    try { await server.Refresh(); }
                    catch (ServerException) { }
                if (!over) return;
                if (!server.Me.onboarded)
                {
                    over.name = "Refused";
                    await Asked(over, "新车手注册", Refusal(refused), "重新填写");
                    ShowCreate(name, character, dye, paint);
                    return;
                }
            }
            await Own();
            view = "lobby";
            home();
            Tell("新手礼包已放入车库：练习用卡丁车、角色与喷漆染色。", 5);
        }

        /// <summary>The letters that are marked in a field are white there.</summary>
        sealed class MarkedLetters : BaseMeshEffect
        {
            public InputField field;
            (int from, int to) marked;

            void LateUpdate()
            {
                int one = field.selectionAnchorPosition, other = field.selectionFocusPosition;
                var now = field.isFocused ? (Mathf.Min(one, other), Mathf.Max(one, other)) : (0, 0);
                if (now == marked) return;
                marked = now;
                graphic.SetVerticesDirty();
            }

            public override void ModifyMesh(VertexHelper helper)
            {
                UIVertex vertex = default;
                string text = field.textComponent.text;
                for (int i = 0, at = 0; i < Mathf.Min(marked.to, text.Length); i++)
                {
                    if (char.IsWhiteSpace(text[i])) continue;  // has no letter
                    for (int end = Mathf.Min(at + 4, helper.currentVertCount); at < end; at++)
                    {
                        if (i < marked.from) continue;
                        helper.PopulateUIVertex(ref vertex, at);
                        vertex.color = Color.white;
                        helper.SetUIVertex(vertex, at);
                    }
                }
            }
        }

        /// <summary>What was picked, before a camera of its own: the lobby behind the window keeps the kart it began with. The browser draws it pixel by pixel, without soft edges.</summary>
        sealed class Model : MonoBehaviour
        {
            static readonly Vector3 place = new(0, -700, 0);
            string address;
            int asked;
            KartView kart;
            Camera view;
            RenderTexture picture;
            RawImage image;

            public static Model Show(Transform parent, string address)
            {
                var model = WebUi.Box("Kart", parent, 626, 294, 350, 350).gameObject.AddComponent<Model>();
                model.address = address;
                model.image = model.gameObject.AddComponent<RawImage>();
                (model.image.raycastTarget, model.image.enabled, model.image.material) = (false, false, new Material(GamePack.LoadShader("KartLaid")));
                var view = model.view = new GameObject("KartCamera").AddComponent<Camera>();
                (view.clearFlags, view.backgroundColor, view.cullingMask, view.allowHDR) = (CameraClearFlags.SolidColor, Color.clear, 1 << KartStage.Layer, false);
                (view.fieldOfView, view.nearClipPlane, view.farClipPlane) = (75 / 1.6f, 1, 30);
                view.transform.position = place + new Vector3(1.1697f, 0.8101f, 4.1588f);
                view.transform.LookAt(place + Vector3.up * 1.2f);
                return model;
            }

            public async void Dress(int character, int dye, int paint)
            {
                int mine = ++asked;
                try
                {
                    var entry = Content.Kart(0);
                    var chassis = await Content.Get("karts", entry, address);
                    var driver = await Content.Get("riders", Content.Rider(character, entry.pose), address);
                    if (!this || mine != asked) return;
                    if (kart) Destroy(kart.gameObject);
                    kart = KartView.Create(new GamePack(chassis, Content.Paint(paint)), new GamePack(driver, Content.Dye(dye, character)));
                    foreach (var part in kart.GetComponentsInChildren<Transform>(true)) part.gameObject.layer = KartStage.Layer;
                }
                catch (Exception error) { Debug.LogWarning($"no picture of the new driver: {error.Message}"); }
            }

            void LateUpdate()
            {
                int size = Mathf.RoundToInt(350 * transform.lossyScale.y);
                if (!picture || picture.width != size)
                {
                    Release();
                    view.targetTexture = picture = new RenderTexture(size, size, 24, RenderTextureFormat.ARGB32);
                    image.texture = picture;
                }
                if (!kart) return;
                kart.Show(new KartState { position = place, forward = Vector3.forward, up = Vector3.up, right = Vector3.right, wheelNormal = Vector3.up, visualScale = Vector3.one, wheelCompression = Vector4.one * 0.5f }, 0, Time.deltaTime);
                kart.transform.Find("Shadow").gameObject.SetActive(false);
                image.enabled = true;
            }

            void Release()
            {
                view.targetTexture = null;
                if (picture) { picture.Release(); Destroy(picture); }
            }

            void OnDestroy()
            {
                if (view) { Release(); Destroy(view.gameObject); }
                if (kart) Destroy(kart.gameObject);
                Destroy(image.material);
            }
        }
    }

    public sealed partial class Server
    {
        /// <summary>Who may register: open, invite or closed.</summary>
        public async Awaitable<string> Registration()
        {
            var config = Read<AuthConfig>(await Ask("/multiplayer/auth/config"));
            return config.loginRequired ? config.registration : throw new ServerException("INVALID_RESPONSE");
        }
    }
}
