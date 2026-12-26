using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.InputSystem;

namespace KartClient
{
    /// <summary>像素娃娃机 (client/src/season/pixel-window.ts and pixel.ts).</summary>
    sealed partial class DesktopPages
    {
        sealed class PixelPage : SeasonPage
        {
            static readonly string[] levels = { "easy", "normal", "hard" }, boxes = { "꽝박스", "동박스", "은박스", "금박스", "다이아박스" };
            PixelGame game;
            SeasonReceipt result;
            float retry;
            bool sending;

            /// <summary>The grabs of a round are kept as long as the client runs, so that a closed window can be opened again.</summary>
            static readonly Dictionary<string, string> kept = new();

            public override void Begin() { if (State.pixel is { } round && Now <= round.end + 90000) Play(round); }

            void Play(PixelRound round)
            {
                if (game != null) return;
                kept.TryGetValue(round.key, out string before);
                (game, sending, retry) = (new PixelGame(round, () => Now, before) { keep = now => kept[round.key] = now }, false, 0);
                hall.Again();
            }

            public override void Leave()
            {
                if (game == null) hall.Close(); else hall.Quiet(Give());
                async Awaitable Give() { if (await hall.desk.ask("离开后倒计时仍会继续，重新打开可以接着玩。确定退出游戏吗？")) hall.Close(); }
            }

            void Start(int level)
            {
                if (Busy) return;
                var pixel = Book.pixel;
                if (State.pixel is { } round && Now <= round.end + 90000) Play(round);
                else if (!pixel.Open(Now)) hall.Tell("活动时间 " + pixel.Dates);
                else if (Desk.Held(pixel.cost) < pixel.cost.count) hall.Tell("像素代币不足！参与活动或完成任务可获得像素代币哦！");
                else hall.Do("pixelStart", null, level, null, true, given => { if (given.round != null) Play(given.round); });
            }

            async Awaitable Send()
            {
                sending = true;
                var played = game;
                var moves = new JArray(played.Moves.Select(one => new JObject { ["at"] = one.at, ["column"] = one.column }));
                var given = await Desk.Do(SeasonDesk.Action("pixelEnd", played.round.key, 0, new JObject { ["moves"] = moves }), null, true);
                if (given == null)
                {
                    (sending, retry) = (false, Time.unscaledTime + 4);
                    if (Now <= played.round.end + 90000) return;
                }
                else (result, _) = (given, kept.Remove(played.round.key));
                game = null;
                hall.Again();
            }

            public override void Key(Keyboard keys)
            {
                if (game == null) return;
                if (keys.leftArrowKey.Struck()) game.Move(-1);
                if (keys.rightArrowKey.Struck()) game.Move(1);
                if (keys.downArrowKey.Struck() || keys.spaceKey.Struck()) game.Move(0);
            }

            public override void Paint(SeasonHall u)
            {
                if (game != null) { Round(u); return; }
                if (result != null)
                {
                    var reward = Desk.Reward(result.stocks?.FirstOrDefault() ?? 0);
                    u.Draw("pixelResult", new Easel.Hooks
                    {
                        visible = (name, _) => name switch { "curScore" => true, "noResult" => reward == null, "rewardStockItem" or "rewardStockName" or "won" => reward != null, _ => null },
                        label = name => name switch { "curScore" => result.score.ToString("0000"), "rewardStockName" => reward?.name, _ => null },
                        after = (name, at) => { if (name == "rewardStockItem") u.Item(reward?.items[0], at); }, button = name => name == "ok" ? (() => { result = null; u.Again(); }, false, false, "确定") : null,
                    });
                    return;
                }
                var cost = Book.pixel.cost;
                u.Draw("pixelIntro", new Easel.Hooks
                {
                    label = name => name == "userItemCount" ? Desk.Held(cost).ToString() : name.EndsWith("ItemCount") ? cost.count.ToString() : null,
                    button = name => name == "closeButton" ? (Leave, false, false, "关闭") : Array.IndexOf(levels, name) is >= 0 and var level ? (() => Start(level + 1), Busy, false, u.Word("pixelIntro", name) is { Length: > 0 } told ? told : name) : null,
                });
            }

            void Round(SeasonHall u)
            {
                u.Moving();
                var round = game.round;
                int ms = game.Elapsed, time = Math.Clamp(ms, 0, PixelGame.Duration);
                if (!sending && ms >= PixelGame.Duration + 200 && Time.unscaledTime >= retry) hall.Quiet(Send());
                bool fever = time >= PixelGame.Duration - 10000;
                var caught = game.Until(time).ToArray();
                int score = PixelGame.Score(round, caught);
                var (drop, held) = game.Claw(time);
                var stage = WebUiRect(u.Named("pixelStage", "inner"));

                void Lane(int lane, Rect at)
                {
                    var rail = new Rect(stage.x + 192, at.y, at.width, at.height);
                    float gone = (int)((long)time * PixelGame.Speed(round, lane) / 1000) % (int)rail.width, start = lane == 1 ? gone - rail.width : -gone;
                    foreach (float x in new[] { start, start + rail.width }) u.Cut("rail", new Rect(rail.x + x, rail.y, rail.width, rail.height), rail);
                    var strip = new Rect(rail.x, rail.y - 88, rail.width, 96);
                    foreach (var one in PixelGame.Belt(round, lane, time))
                    {
                        if (caught.Any(gone => gone.id == one.id)) continue;
                        var block = u.Tree("pixelBlock" + PixelGame.Names[one.tier]).parts[0];
                        var part = block.parts.First(node => node.picture != null);
                        u.Cut(boxes[one.tier], new Rect(rail.x + 60 + one.x - block.at[2] / 2 + part.at[0] - block.at[0], rail.y - block.at[3] + 4 + part.at[1] - block.at[1], part.at[2], part.at[3]), strip);
                    }
                }

                u.Draw("pixelStage", new Easel.Hooks
                {
                    visible = (name, _) => name.StartsWith("manager_") ? name == "manager_0" + (held < 0 ? 1 : held > 0 ? 2 : 3) : null,
                    picture = name => name.StartsWith("manager_") ? name.Replace("manager", "공장장") : name == "bg" && fever ? "블록캐치bg_fever" : name == "bg2" ? "선물기계" + (fever ? "_fever" : "") : null,
                    after = (name, at) => { if (name.Length == 8 && name.StartsWith("line") && name.EndsWith("Pos")) Lane(name[4] - '0', at); },
                    button = name => name == "goBackButton" ? (Leave, false, false, "退出") : null,
                });
                var crane = new Rect(stage.x + 168 + game.Column * 120, stage.y + 50 + drop, 148, 159);
                u.Art("크레인줄", new Rect(crane.x + 109, 0, 7, crane.y + 2));
                string pose = held >= 0 ? "catch" + PixelGame.Names[held] : "basic";
                var hung = u.Named("pixelCrane", pose);
                u.Draw("pixelCrane", new Easel.Hooks { visible = (name, _) => name == pose ? true : null }, crane.x - hung.at[0], crane.y - hung.at[1], hung);
                string left = ((PixelGame.Duration - time + 999) / 1000).ToString("00");
                u.Draw("pixelScore", new Easel.Hooks
                {
                    label = name => name switch { "secTimer" => left, "curScore" => score.ToString("0000"), _ => name.StartsWith("catched") ? caught.Count(one => "catched" + PixelGame.Names[one.tier] == name).ToString("00") : null },
                    draw = (name, node, at) =>
                    {
                        if (name != "secTimer" || !fever) return false;
                        u.Figures(node, "남은시간_02", left, at);
                        return true;
                    },
                }, stage.x, stage.y);
                if (ms < 0 || time is >= 50000 and < 51500) u.Art(ms < 0 ? "게임시작@zz" : "피버타임@zz", new Rect(stage.x + 444, stage.y + 306, 512, 128));
                for (int i = 0; i < 3; i++)
                {
                    int way = i - 1;
                    u.Board.Press(new[] { "左移", "抓取", "右移" }[i], stage.x + 1400f * i / 3, 90, 1400f / 3, 810, () => game?.Move(way));
                }
            }

            static Rect WebUiRect(WebNode node) => new(node.at[0], node.at[1], node.at[2], node.at[3]);
        }
    }
}
