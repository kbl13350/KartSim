using System;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>邮件 (奖励箱 of the computer) and the card of a rider on the phone.</summary>
    partial class OnlinePages
    {
        void OpenPost()
        {
            if (NeedsStarter()) return;
            Run(async () =>
            {
                var from = page;
                await SocialBook.Open();
                var box = await Box();
                if (box != null && page == from) ShowPost(box);
            });
        }

        async Awaitable<BoxEntry[]> Box()
        {
            try { return (await server.RewardBox()).entries; }
            catch (ServerException refused) when (!refused.EndsLogin) { Tell(SocialBook.Refusal(refused)); return null; }
        }

        void ShowPost(BoxEntry[] entries)
        {
            const int most = 8;  // the server gives no more at once
            Begin("邮件", home);
            Money(-24);
            Label(Lines(SocialBook.Word("helpMessage")), page, TopLeft, new Vector2(Left, -92), new Vector2(page.rect.width - 2 * Left - 280, 96), 22, TextAnchor.MiddleLeft, Soft).Fitted();
            Push(page, "全部领取", TopRight, new Vector2(-24, -104), new Vector2(240, 76), entries.Length > 0 ? Look.Main : Look.Off, 32, () => Claim(entries));
            long now = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();

            void Claim(BoxEntry[] some)
            {
                if (some.Length == 0) return;
                Run(async () =>
                {
                    var got = Array.Empty<BoxEntry>();
                    string title = "成功领取道具", words = null;
                    try { for (int i = 0; i < some.Length; i += most) got = got.Concat((await server.ClaimRewards(some.Skip(i).Take(most).Select(one => one.id))).got).ToArray(); }
                    catch (ServerException refused) when (!refused.EndsLogin) { if (got.Length == 0) (title, words) = ("领取道具失败", SocialBook.Refusal(refused)); }
                    if (await Box() is { } left) ShowPost(left);
                    Ask(title, Lines(words ?? SocialBook.Claimed(got)), "确定", null);
                });
            }

            void Picture(RectTransform on, BoxEntry one, float size)
            {
                if (string.IsNullOrEmpty(one.currency)) ItemPicture.Show(on, Center, Vector2.zero, new Vector2(size, size), one.category, one.itemId, "etc");
                else Coin(on, Center, Vector2.zero, size * 0.7f, one.currency);
            }

            void Look1(BoxEntry one)
            {
                var card = Window(SocialBook.Title(one), Over(shade, shade), new Vector2(820, 520));
                var place = At("Picture", card, TopLeft, new Vector2(36, -100), new Vector2(230, 230));
                Framed(place, Pale, new Color(0.3f, 0.46f, 0.86f), new Color(0.17f, 0.24f, 0.55f), 8);
                Picture(place, one, 200);
                float y = -96;
                foreach (var (head, words) in new[] { ("奖励获得时间", SocialBook.Came(one)), ("奖励来源", one.message), ("道具说明", Lines(SocialBook.About(one))) })
                {
                    Label(head, card, TopLeft, new Vector2(294, y), new Vector2(480, 34), 23, TextAnchor.MiddleLeft, SkyDeep);
                    Label(words, card, TopLeft, new Vector2(294, y - 34), new Vector2(480, head == "道具说明" ? 76 : 42), 27, TextAnchor.UpperLeft, Ink).Fitted();
                    y -= 88;
                }
                Push(card, "领取", Bottom, new Vector2(0, 30), new Vector2(330, 88), UiKit.Look.Main, 36, () => { Close(); Claim(new[] { one }); });
            }

            Grid(entries.Length, "没有可以领取的道具。", 206, 150, (card, i) =>
            {
                var one = entries[i];
                Clickable(Framed(card, new Color(0.6f, 0.78f, 1), Color.white, new Color(0.89f, 0.93f, 1), 8, 2).parent.GetComponent<Slant>(), () => Look1(one));
                var place = At("Picture", card, new Vector2(0, 0.5f), new Vector2(12, 0), new Vector2(112, 112));
                Round(place, new Color(0.3f, 0.46f, 0.86f), new Color(0.17f, 0.24f, 0.55f), 8);
                Picture(place, one, 104);
                float wide = card.sizeDelta.x - 140 - 160;
                Label(SocialBook.Title(one), card, TopLeft, new Vector2(140, -12), new Vector2(wide, 46), 29, TextAnchor.MiddleLeft, Ink).Fitted();
                Label("保管时间  " + SocialBook.Left(one, now), card, TopLeft, new Vector2(140, -58), new Vector2(wide, 34), 23, TextAnchor.MiddleLeft, SkyDeep).Fitted();
                Label(SocialBook.Kept(one), card, TopLeft, new Vector2(140, -92), new Vector2(wide, 34), 23, TextAnchor.MiddleLeft, Dim).Fitted();
                Push(card, "领取", new Vector2(1, 0.5f), new Vector2(-16, 0), new Vector2(134, 70), Look.Main, 29, () => Claim(new[] { one }));
            }, Left, 560);
        }

        // ---- 车手信息

        void LookAtRider(string nickname, bool upon = false) => Run(async () =>
        {
            await SocialBook.Open();
            await MyRoomBook.Open();
            RiderCard card;
            try { card = await server.Rider(nickname); }
            catch (ServerException refused) when (!refused.EndsLogin) { Tell(SocialBook.Refusal(refused)); return; }
            if (upon) Upon(() => ShowRider(card)); else ShowRider(card);
        });

        /// <summary>With `seat` it is somebody's in the room: nothing leads out of it, and the host has what he can do with a seat.</summary>
        private protected virtual void ShowRider(RiderCard rider, RoomMember seat = null)
        {
            var card = Window("车手信息", Over(shade, shade), new Vector2(1080, 700));
            Sign(card, TopLeft, new Vector2(36, -88), new Vector2(60, 60), "g-" + rider.progress.glove);
            Label($"Lv.{rider.progress.level}  {rider.nickname}", card, TopLeft, new Vector2(108, -88), new Vector2(380, 60), 33, TextAnchor.MiddleLeft, Ink).Literal().Fitted().Marked(seat, beside: true).supportRichText = false;
            for (int i = 0; i < 2; i++) if (rider.mainEmblems.ElementAtOrDefault(i) is > 0 and var emblem) Sign(card, TopLeft, new Vector2(500 + i * 74, -84), new Vector2(66, 66), "e-" + emblem);
            var rows = SocialBook.Record(rider);
            for (int i = 0; i < rows.Length; i++)
            {
                var row = At("Row", card, TopLeft, new Vector2(36, -158 - i * 49), new Vector2(620, 46));
                Round(row, new Color(0.3f, 0.5f, 0.9f, i % 2 == 0 ? 0.12f : 0.05f), new Color(0.3f, 0.5f, 0.9f, i % 2 == 0 ? 0.12f : 0.05f), 6);
                Label(rows[i].label, row, TopLeft, new Vector2(18, 0), new Vector2(160, 46), 25, TextAnchor.MiddleLeft, Dim);
                Label(rows[i].value, row, TopLeft, new Vector2(190, 0), new Vector2(414, 46), 26, TextAnchor.MiddleLeft, i == 0 && rider.presence != "offline" ? Here : Ink).Literal(rider.club != null && rows[i].label == "俱乐部").Fitted().supportRichText = false;
            }
            var club = At("Club", card, TopRight, new Vector2(-36, -90), new Vector2(354, 460));
            Framed(club, Pale, new Color(0.3f, 0.46f, 0.86f), new Color(0.17f, 0.24f, 0.55f), 8);
            Label("俱乐部", club, new Vector2(0.5f, 1), new Vector2(0, -8), new Vector2(330, 44), 28, TextAnchor.MiddleCenter, Color.white);
            if (rider.club is { } own)
            {
                ClubSign(club, new Vector2(0.5f, 1), new Vector2(0, -80), 160, own.mark, own.frame);
                Label(own.name, club, new Vector2(0.5f, 1), new Vector2(0, -286), new Vector2(320, 52), 33, TextAnchor.MiddleCenter, Color.white).Literal().Fitted().supportRichText = false;
                Label($"俱乐部等级 Lv.{own.level}\n会员等级：{GameLanguage.Translate(Clubs.GradeName(own.grade))}", club, new Vector2(0.5f, 1), new Vector2(0, -346), new Vector2(320, 84), 25, TextAnchor.MiddleCenter, Soft);
            }
            else Label("该车手尚未加入俱乐部。", club, Center, Vector2.zero, new Vector2(320, 60), 26, TextAnchor.MiddleCenter, Soft);

            var friend = talks?.State?.friends.FirstOrDefault(one => one.nickname == rider.nickname);
            bool host = seat != null && Host && !rider.self;
            var ways = new (string name, Look look, Action pressed)[]
            {
                host ? ("移交房主", Look.Second, () => { Close(); HandOver(seat); }) : default, host ? ("发起移出投票", Look.Second, () => { Close(); Kick(seat); }) : default,
                ("驾照", Look.Second, () => Ask("车手信息", Lines(SocialBook.LicenceNotice(rider)), "确定", null)), seat != null ? default : ("访问小屋", Look.Second, () => { Close(); OpenHouse(rider.self ? null : rider.nickname); }),
                rider.self || talks == null || friend != null && seat != null ? default : friend != null ? ("对话", Look.Main, () => { Close(); OpenSocial(); TalkWith(friend); }) : ("申请好友", Look.Main, () => Social(async () => { var mine = dialog; string words = await Befriend(rider.nickname); if (dialog == mine) Close(); Tell(words); })),
            }.Where(one => one.name != null).ToArray();
            for (int i = 0; i < ways.Length; i++) Push(card, ways[i].name, BottomRight, new Vector2(-36 - (ways.Length - 1 - i) * 250, 28), new Vector2(234, 82), ways[i].look, 32, ways[i].pressed);
        }

        /// <summary>The sign of a club in its frame, half as large again.</summary>
        static void ClubSign(Transform on, Vector2 corner, Vector2 at, float size, int mark, int frame)
        {
            var place = At("Club", on, corner, at, new Vector2(size, size));
            foreach (var (name, wide) in new[] { ("mark-" + mark, size), ("frame-" + frame, size * 1.5f) })
            {
                if (SocialBook.Sign(name) is not { } picture) continue;
                float scale = name[0] == 'm' ? Mathf.Min(wide / picture.width, wide / picture.height) : wide / picture.width;
                var image = At(name, place, Center, Vector2.zero, new Vector2(picture.width, picture.height) * scale).gameObject.AddComponent<RawImage>();
                (image.texture, image.raycastTarget) = (picture, false);
            }
        }
    }
}
