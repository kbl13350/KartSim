using System;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;
using static KartClient.UiKit;

namespace KartClient
{
    public sealed partial class Server
    {
        public async Awaitable RenameDriver(string nickname)
        {
            var body = new JObject { ["nickname"] = nickname };
            var result = Read<Account>(await Ask("/multiplayer/auth/nickname", body.ToString(Formatting.None)));
            if (string.IsNullOrEmpty(result.account?.nickname)) throw new ServerException("INVALID_RESPONSE");
            Me.account.nickname = result.account.nickname;
            Records.BelongTo(Me.account);
        }

        async Awaitable DeleteConfirmed(string path, JObject body)
        {
            body["confirm"] = "DELETE";
            var result = Read<JObject>(await Ask(path, body.ToString(Formatting.None)));
            if (result["ok"]?.Type != JTokenType.Boolean || !(bool)result["ok"]) throw new ServerException("INVALID_RESPONSE");
        }

        public async Awaitable DeleteAccount(string username, string password)
        {
            await DeleteConfirmed("/api/account/delete", new JObject { ["username"] = username, ["password"] = password });
            Forget();
            Empty();
            change = null;
            profile = null;
            received = null;
        }

        public async Awaitable DeleteKart(OwnedItem kart)
        {
            if (Changing) throw new ServerException("GARAGE_CHANGED");
            if (kart.category != KartSlot || kart.itemId <= 0 || kart.source == "starter") throw new ServerException("KART_PROTECTED");
            await DeleteConfirmed("/api/inventory/delete-kart", new JObject { ["itemId"] = kart.itemId, ["quantity"] = kart.quantity });
        }
    }

    public partial class OnlinePages
    {
        // Keep the confirmation on screen while the request is in flight, including on Android Back.
        bool submitting;
        void SubmitChange(Func<Awaitable> send, Action done) => Run(async () =>
        {
            var hold = Stretch("Sending", dialog);
            Shape(hold, shade, shade).raycastTarget = true;
            Label("正在提交…", hold, Center, Vector2.zero, new Vector2(740, 80), 32, TextAnchor.MiddleCenter, Color.white);
            submitting = true;
            try { await send(); }
            finally
            {
                submitting = false;
                if (hold) UnityEngine.Object.Destroy(hold.gameObject);
            }
            Close();
            done();
        });

        void EditNickname()
        {
            var card = Window("修改昵称", Over(shade, shade, false), new Vector2(780, 370));
            var name = Field(card, TopLeft, new Vector2(48, -126), new Vector2(684, 78), "最多 16 个字", limit: 16);
            name.text = server.Me.account.nickname;
            Push(card, "取消", BottomLeft, new Vector2(48, 36), new Vector2(310, 82), Look.Second, 32, Close);
            Push(card, "保存", BottomRight, new Vector2(-48, 36), new Vector2(310, 82), Look.Main, 32, () =>
            {
                string nickname = name.text.Trim();
                if (nickname == "") { Tell("请填写昵称"); return; }
                if (nickname == server.Me.account.nickname) { Close(); return; }
                SubmitChange(() => server.RenameDriver(nickname), () => { ShowAccount(); Tell("昵称已修改"); });
            });
        }

        void RemoveAccount()
        {
            var account = server.Me.account;
            if (account.admin) { Tell("此账号受保护，无法自行删除"); return; }
            var card = Window("永久删除账号", Over(shade, shade, false), new Vector2(860, 610));
            Label(account.username, card, TopLeft, new Vector2(40, -88), new Vector2(780, 50), 32, TextAnchor.MiddleCenter, Ink).Literal().Fitted();
            Label("账号、车辆、余额和进度将永久删除，无法恢复。共享聊天、战绩、已发布地图和审计记录会保留。",
                card, TopLeft, new Vector2(40, -140), new Vector2(780, 126), 27, TextAnchor.MiddleCenter, new Color(0.78f, 0.16f, 0.2f)).Fitted();
            var name = Field(card, TopLeft, new Vector2(50, -282), new Vector2(760, 76), "输入当前账号名以确认", limit: 24);
            name.keyboardType = TouchScreenKeyboardType.ASCIICapable;
            var password = Field(card, TopLeft, new Vector2(50, -376), new Vector2(760, 76), "密码", true, 128);
            Push(card, "取消", BottomLeft, new Vector2(50, 36), new Vector2(345, 84), Look.Main, 32, Close);
            Push(card, "永久删除账号", BottomRight, new Vector2(-50, 36), new Vector2(345, 84), Look.Second, 30, () =>
            {
                if (name.text.Trim() != account.username || password.text == "") { Tell("请确认当前账号名并输入密码"); return; }
                string secret = password.text;
                password.text = "";
                SubmitChange(() => server.DeleteAccount(account.username, secret), () => { home(); Tell("账号已永久删除"); });
            });
        }

        void RemoveKart(ShopItem item, OwnedItem owned)
        {
            if (Abroad || multi || Room != null || house != null) { Tell("请回到主界面后再删除车辆"); return; }
            if (Wearing(owned)) { Tell("请先装备另一辆车"); return; }
            var card = Window("删除车辆", Over(shade, shade), new Vector2(820, 432));
            string title = owned.quantity > 1 ? $"{GameLanguage.Translate(item.name)}  × {owned.quantity}" : item.name;
            Label(title, card, TopLeft, new Vector2(40, -96), new Vector2(740, 68), 34, TextAnchor.MiddleCenter, Ink).Fitted();
            Label("永久删除其中一辆车，无法恢复，也不会返还材料或货币。", card, TopLeft, new Vector2(40, -168),
                new Vector2(740, 116), 28, TextAnchor.MiddleCenter, new Color(0.78f, 0.16f, 0.2f)).Fitted();
            Push(card, "取消", BottomLeft, new Vector2(48, 36), new Vector2(330, 84), Look.Main, 32, Close);
            Push(card, "删除一辆", BottomRight, new Vector2(-48, 36), new Vector2(330, 84), Look.Second, 32, () =>
            {
                bool refreshed = false;
                SubmitChange(async () =>
                {
                    await server.DeleteKart(owned);
                    try { await server.LoadOwned(); refreshed = true; }
                    catch (ServerException refused) when (!refused.EndsLogin) { }
                }, () =>
                {
                    if (refreshed) ShowInventory(); else home();
                    Tell(refreshed ? "已删除一辆车" : "车辆已删除，请重新打开仓库");
                });
            });
        }
    }
}
