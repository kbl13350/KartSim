using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>像素娃娃机 on the phone (DesktopPixel.cs on the computer): the same round, played with three large buttons.</summary>
    partial class OnlinePages
    {
        static readonly string[] pixelLevels = { "简单", "普通", "困难" };
        static readonly Dictionary<string, string> pixelKept = new();
        static readonly int[] pixelLanes = { 479, 629, 774 };
        static readonly int[][] pixelBoxes = { new[] { 76, 65, 0 }, new[] { 76, 66, 0 }, new[] { 76, 66, 0 }, new[] { 76, 66, 0 }, new[] { 73, 74, -5 } };

        void PixelPart()
        {
            var pixel = Events.pixel;
            float scale = Mathf.Min((EventsWide - 20) / 1290, (page.rect.height - 116) / 700);
            var board = At("Board", page, TopLeft, new Vector2(Inner + (EventsWide - 1290 * scale) / 2, -104), new Vector2(1290, 700));
            board.localScale = new Vector3(scale, scale, 1);
            SeasonPak.Show(board, TopLeft, Vector2.zero, new Vector2(848, 656), "claw-intro");
            Said(board, "游戏说明", 170, -250, 190, 30, 20, Color.white, TextAnchor.MiddleCenter);
            Said(board, "奖励", 475, -250, 190, 30, 20, Color.white, TextAnchor.MiddleCenter);
            Said(board, "点左移、右移移动皮蛋夹子，|点抓取放下皮蛋夹子抓取像素礼盒。|在60秒内抓到更多的礼盒吧！", 132, -452, 280, 68, 17, Color.white);
            Said(board, SeasonPak.Word("pixelIntro.blockInfo"), 464, -452, 265, 68, 17, Color.white);
            Said(board, SeasonPak.Word("pixelIntro.myBlockKoin") + "　" + season.Held(pixel.cost), 164, -604, 520, 34, 21, Color.white, TextAnchor.MiddleCenter);
            var side = At("Side", board, TopLeft, new Vector2(870, 0), new Vector2(420, 656));
            Round(side, Dark, DarkBelow, 8);
            Said(side, "活动时间　" + pixel.Dates, 24, -16, 372, 60, 25, Soft);
            for (int i = 0; i < 3; i++)
            {
                int level = i + 1;
                Push(side, $"{pixelLevels[i]}　{pixel.cost.name} ×{pixel.cost.count}", TopLeft, new Vector2(24, -86 - i * 92), new Vector2(372, 80), Look.Main, 27, () => PixelStart(level));
            }
            string[] points = { "0~999：无奖励", "1000~2999：青铜像素礼盒", "3000~4999：白银像素礼盒", "5000~5999：黄金像素礼盒", "6000分以上：钻石像素礼盒" };
            for (int i = 0; i < points.Length; i++) Said(side, points[i], 24, -380 - i * 44, 372, 40, 24, Color.white);
            if (Mine.pixel is { } round && season.Now <= round.end + 90000) PixelPlay(round);
        }

        void PixelStart(int level)
        {
            var pixel = Events.pixel;
            if (season.Busy) return;
            if (Mine.pixel is { } round && season.Now <= round.end + 90000) PixelPlay(round);
            else if (!pixel.Open(season.Now)) Tell("活动时间 " + pixel.Dates);
            else if (season.Held(pixel.cost) < pixel.cost.count) Tell("像素代币不足！参与活动或完成任务可获得像素代币哦！");
            else
            {
                SeasonDo("pixelStart", null, level, null, true, given => { if (given.round != null) PixelPlay(given.round); });
            }
        }

        void PixelPlay(PixelRound round)
        {
            PixelStage stage = null;
            async void Leave()
            {
                if (dialog) Close();
                else if (await Answer("确认", "离开后倒计时仍会继续，重新打开可以接着玩。|确定退出游戏吗？", "确定", "取消")) { stage.enabled = false; home(); }
            }
            Begin(null, Leave);
            seasonPage = null;
            stage = page.gameObject.AddComponent<PixelStage>();
            stage.Open(page, round, season, pixelKept, Leave, given =>
            {
                ShowEvents("pixel");
                if (given == null) return;
                var reward = season.Reward(given.stocks?.FirstOrDefault() ?? 0);
                var card = Window("游戏结束", Over(shade, shade), new Vector2(820, 560));
                Said(card, "我的分数", 40, -100, 350, 44, 30, Quiet, TextAnchor.MiddleCenter);
                Label(given.score.ToString("0000"), card, TopLeft, new Vector2(40, -170), new Vector2(350, 130), 90, TextAnchor.MiddleCenter, SkyDeep, true);
                Said(card, "获得道具", 430, -100, 350, 44, 30, Quiet, TextAnchor.MiddleCenter);
                if (reward != null) Prize(card, TopLeft, new Vector2(525, -152), 160, reward.items[0], reward.items.Told());
                Said(card, reward?.name ?? "无奖励", 430, -318, 350, 50, 28, Ink, TextAnchor.MiddleCenter);
                Said(card, "获得的奖励道具可以在[奖励箱]中确认。", 40, -384, 740, 44, 24, Quiet, TextAnchor.MiddleCenter);
                Push(card, "确定", Bottom, new Vector2(0, 28), new Vector2(330, 84), Look.Main, 36, Close);
            });
        }

        /// <summary>The picture of a round, laid out as on the computer (1400x900) and as large as the screen allows.</summary>
        sealed class PixelStage : MonoBehaviour
        {
            RectTransform stage, crane;
            RawImage ground, machine, boss, claw, line, sign;
            RawImage[] rails;
            readonly List<RawImage> boxes = new();
            Text seconds, score;
            Text[] tallies;
            PixelGame game;
            SeasonDesk desk;
            Dictionary<string, string> kept;
            Action<SeasonReceipt> over;
            bool sending;
            float retry;

            public void Open(RectTransform page, PixelRound round, SeasonDesk desk, Dictionary<string, string> kept, Action leave, Action<SeasonReceipt> over)
            {
                Canvas.ForceUpdateCanvases();
                (this.desk, this.kept, this.over) = (desk, kept, over);
                kept.TryGetValue(round.key, out string before);
                game = new PixelGame(round, () => desk.Now, before) { keep = now => kept[round.key] = now };
                Shape(Stretch("Dark", page), new Color(0.02f, 0.02f, 0.05f), new Color(0.02f, 0.02f, 0.05f)).raycastTarget = true;
                float under = 116, scale = Mathf.Min(page.rect.width / 1400, (page.rect.height - under) / 900);
                stage = At("Stage", page, new Vector2(0.5f, 1), new Vector2(0, -(page.rect.height - under - 900 * scale) / 2), new Vector2(1400, 900));
                stage.localScale = new Vector3(scale, scale, 1);
                stage.gameObject.AddComponent<RectMask2D>();
                ground = Add("claw-ground", stage, 0, 0, 1400, 900);
                rails = pixelLanes.SelectMany(y =>
                {
                    var lane = At("Lane", stage, TopLeft, new Vector2(192, -y + 96), new Vector2(1080, 69 + 96));
                    lane.gameObject.AddComponent<RectMask2D>();
                    return new[] { Add("claw-rail", lane, 0, 96, 1080, 69), Add("claw-rail", lane, 0, 96, 1080, 69) };
                }).ToArray();
                line = Add("claw-line", stage, 0, 0, 7, 20);
                claw = Add("claw", stage, 0, 0, 148, 159);
                crane = claw.rectTransform;
                machine = Add("claw-machine", stage, 1270, 366, 130, 492);
                boss = Add("boss-1", stage, 0, 610, 254, 290);
                var bar = At("Bar", stage, TopLeft, Vector2.zero, new Vector2(1400, 89));
                Shape(bar, new Color(0.16f, 0.1f, 0.4f, 0.94f), new Color(0.09f, 0.06f, 0.26f, 0.94f));
                Text Told(float x, float wide, int size, Color color, TextAnchor anchor) => Label("", bar, TopLeft, new Vector2(x, 0), new Vector2(wide, 89), size, anchor, color, true);
                Label("剩余时间", bar, TopLeft, new Vector2(28, 0), new Vector2(120, 89), 25, TextAnchor.MiddleLeft, Soft);
                seconds = Told(150, 120, 56, Cyan, TextAnchor.MiddleLeft);
                float off = Mathf.Max(0, 684 - (page.rect.width / 2 - 136) / scale);  // on narrow screens the button to leave lies on the bar's end
                score = Told(560 - off * 0.8f, 280, 60, Yellow, TextAnchor.MiddleCenter);
                for (int i = 0; i < 5; i++) SeasonPak.Show(bar, TopLeft, new Vector2(860 - off + i * 104, -24), new Vector2(42, 42), "box-" + (4 - i));
                tallies = Enumerable.Range(0, 5).Select(i => Told(908 - off + i * 104, 50, 28, Color.white, TextAnchor.MiddleLeft)).ToArray();
                sign = Add("claw-start", stage, 444, 306, 512, 128);
                string[] names = { "左移", "抓取", "右移" };
                for (int i = 0; i < 3; i++)
                {
                    int way = i - 1;
                    var zone = At(names[i], page, TopLeft, new Vector2(page.rect.width * i / 3, -100), new Vector2(page.rect.width / 3, page.rect.height - 100));
                    zone.gameObject.AddComponent<Slant>().color = Color.clear;
                    zone.gameObject.AddComponent<PixelTouch>().press = () => game.Move(way);
                    var button = At("Button", zone, Bottom, new Vector2(0, 12), new Vector2(Mathf.Min(420, zone.sizeDelta.x - 40), 92));
                    Round(button, i == 1 ? Yellow : new Color(1, 1, 1, 0.9f), i == 1 ? YellowDeep : new Color(0.8f, 0.88f, 1, 0.9f), 16).raycastTarget = false;
                    Label(i == 0 ? "◀ 左移" : i == 1 ? "抓取" : "右移 ▶", button, Center, Vector2.zero, button.sizeDelta, 38, TextAnchor.MiddleCenter, i == 1 ? Brown : Ink);
                }
                Push(page, "退出", TopRight, new Vector2(-16, -14), new Vector2(110, 62), Look.Second, 28, leave);
                Update();
            }

            static RawImage Add(string name, Transform on, float x, float y, float wide, float high)
            {
                var image = At(name, on, TopLeft, new Vector2(x, -y), new Vector2(wide, high)).gameObject.AddComponent<RawImage>();
                (image.texture, image.raycastTarget) = (SeasonPak.Look(name), false);
                return image;
            }

            static void Set(RawImage image, string name) { var picture = SeasonPak.Look(name); if (image.texture != picture) image.texture = picture; }

            void Update()
            {
                if (game == null) return;
                var round = game.round;
                int ms = game.Elapsed, time = Math.Clamp(ms, 0, PixelGame.Duration);
                if (!sending && ms >= PixelGame.Duration + 200 && Time.unscaledTime >= retry) { Send(); return; }
                bool fever = time >= PixelGame.Duration - 10000;
                var caught = game.Until(time).ToArray();
                var (drop, held) = game.Claw(time);
                Set(ground, fever ? "claw-ground-fever" : "claw-ground");
                Set(machine, fever ? "claw-machine-fever" : "claw-machine");
                Set(boss, "boss-" + (held < 0 ? 1 : held > 0 ? 2 : 3));
                Set(claw, held < 0 ? "claw" : "claw-" + held);
                float x = 168 + game.Column * 120, y = 50 + drop;
                crane.anchoredPosition = new Vector2(x, -y);
                line.rectTransform.anchoredPosition = new Vector2(x + 109, 0);
                line.rectTransform.sizeDelta = new Vector2(7, y + 2);
                int used = 0;
                for (int lane = 0; lane < PixelGame.Lanes; lane++)
                {
                    float gone = (int)((long)time * PixelGame.Speed(round, lane) / 1000) % 1080, start = lane == 1 ? gone - 1080 : -gone;
                    for (int i = 0; i < 2; i++) rails[lane * 2 + i].rectTransform.anchoredPosition = new Vector2(start + i * 1080, -96);
                    foreach (var one in PixelGame.Belt(round, lane, time))
                    {
                        if (caught.Any(other => other.id == one.id)) continue;
                        if (used == boxes.Count) boxes.Add(Add("box-0", stage, 0, 0, 76, 65));
                        var box = boxes[used++];
                        var size = pixelBoxes[one.tier];
                        box.gameObject.SetActive(true);
                        Set(box, "box-" + one.tier);
                        box.transform.SetParent(rails[lane * 2].transform.parent, false);
                        box.rectTransform.sizeDelta = new Vector2(size[0], size[1]);
                        box.rectTransform.anchoredPosition = new Vector2(60 + one.x - size[0] / 2f, -(96 - size[1] + 4 + size[2]));
                    }
                }
                for (int i = used; i < boxes.Count; i++) boxes[i].gameObject.SetActive(false);
                seconds.text = ((PixelGame.Duration - time + 999) / 1000).ToString("00");
                seconds.color = fever ? new Color(1, 0.35f, 0.3f) : Cyan;
                score.text = PixelGame.Score(round, caught).ToString("0000");
                for (int i = 0; i < 5; i++) tallies[i].text = caught.Count(one => one.tier == 4 - i).ToString("00");
                bool shown = ms < 0 || time is >= 50000 and < 51500;
                sign.gameObject.SetActive(shown);
                if (shown) Set(sign, ms < 0 ? "claw-start" : "claw-fever");
            }

            async void Send()
            {
                sending = true;
                var played = game;
                var moves = new JArray(played.Moves.Select(one => new JObject { ["at"] = one.at, ["column"] = one.column }));
                SeasonReceipt given = null;
                try { given = await desk.Do(SeasonDesk.Action("pixelEnd", played.round.key, 0, new JObject { ["moves"] = moves }), null, true); }
                catch (Exception error) { Debug.LogException(error); }
                if (!this) return;
                if (given == null && desk.Now <= played.round.end + 90000) { (sending, retry) = (false, Time.unscaledTime + 4); return; }
                if (given != null) kept.Remove(played.round.key);
                game = null;
                over(given);
            }
        }

        /// <summary>Acts as soon as a finger comes down.</summary>
        sealed class PixelTouch : MonoBehaviour, IPointerDownHandler
        {
            public Action press;
            public void OnPointerDown(PointerEventData _) => press();
        }
    }
}
