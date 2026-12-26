using System;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>The windows of 情侣 (couple-window.ts), in 小屋 and when a letter or the ring is used in the garage.</summary>
    sealed partial class DesktopPages
    {
        sealed class CoupleWindows
        {
            readonly DesktopPages of;
            readonly MyRoomCouple couple;
            readonly WebWindows windows = WebWindows.Of("myroom");
            RectTransform pair;

            /// <summary>`here` tells whether they may still come up; they lie over whatever is open then.</summary>
            public CoupleWindows(DesktopPages of, Func<bool> here)
            {
                this.of = of;
                couple = new MyRoomCouple(of.server)
                {
                    Here = here, Tell = of.Banner, Ask = Asked, Letter = Requested, Write = Letter, Open = () => pair,
                    News = (good, words) => Told(good ? "coupleAccept" : "coupleBroken", words), Shut = () => { of.Lower(pair); pair = null; },
                };
            }

            Awaitable<bool> Asked(string title, string words, string yes, string no)
            {
                of.Spare();
                var answer = of.Asked(title, words, yes, no);
                pair = of.stack[^1];
                return answer;
            }

            public void Take(JObject news, string rider) => couple.Take(news, rider);
            public void Break(Action broken) { couple.Broken = broken; couple.Break(); }

            Easel On(Action<Easel> draw)
            {
                var board = Easel.On(pair, "Window", draw);
                board.from = windows;
                return board;
            }

            void Told(string tree, string words)
            {
                void Shut() => of.Lower(pair);
                of.Spare();
                pair = of.Raise("情侣", Shut, Shut);
                On(b => b.Tree(windows[tree], new Easel.Hooks
                {
                    draw = (_, node, at) => { if (node.kind != "ItemWindow") return false; float side = Mathf.Min(at.width, at.height); b.Thing(23, 5, at.center.x - side / 2, at.center.y - side / 2, side, side); return true; },
                    label = name => name == "lblMsg" ? words : null,
                    button = name => name == "okButton" ? (Shut, false, false, "确定") : null,
                })).Now();
            }

            void Requested(CoupleOffer offer)
            {
                bool busy = false;
                Easel board = null;
                void Answer(bool yes)
                {
                    if (busy) return;
                    busy = true;
                    board.Again();
                    couple.Answer(offer, yes);
                }
                of.Spare();
                pair = of.Raise("情书内容", () => Answer(false), () => Answer(true));
                board = On(b => b.Tree(windows["coupleRequest"], new Easel.Hooks
                {
                    label = name => name == "lblMsg" ? MyRoomCouple.Asked(offer) : null,
                    button = name => name switch { "okButton" => (() => Answer(true), busy, false, "接受告白"), "cancelButton" => (() => Answer(false), busy, false, "拒绝告白"), _ => null },
                })).Now();
            }

            void Letter(CoupleRider[] riders, CoupleRider chosen)
            {
                bool busy = false;
                InputField words = null;
                Easel board = null;
                var drops = new Drops { most = 6, row = 22, look = "ComboSelectButton", below = true };
                void Shut() { if (!busy) of.Lower(pair); }
                async void Send()
                {
                    if (busy) return;
                    (busy, words.interactable) = (true, false);
                    board.Again();
                    var mine = pair;
                    if (await couple.Send(chosen, words.text.Trim(), () => mine && mine == pair) || !board) return;
                    (busy, words.interactable) = (false, true);
                    board.Again();
                }
                pair = of.Raise("使用情书", () => { if (drops.Open) drops.Close(board); else Shut(); });
                board = On(b =>
                {
                    b.Tree(windows["coupleSelect"], new Easel.Hooks
                    {
                        draw = (name, _, at) =>
                        {
                            if (name != "cmbItemList") return false;
                            b.Frame("DefaultEdit", 0, at.x, at.y, at.width, at.height);
                            b.From(chosen.nickname, at.x + 7, at.center.y, 14, Ink);
                            b.Frame("ComboInnerDropDownButton", b.StateOf("选择车手", busy), at.xMax - 21, at.y + 1, 20, 20);
                            b.Art("dropDownButton", at.xMax - 19, at.y + 3, 16, 16, new Rect(0, 0, 16, 16));
                            drops.Offer(b, "选择车手", at, riders.Select(one => one.nickname).ToArray(), Array.IndexOf(riders, chosen), to => chosen = riders[to], busy);
                            return true;
                        },
                        button = name => name switch { "okButton" => (Send, busy, false, "爱的告白"), "cancelButton" => (Shut, busy, false, "取消"), _ => null },
                    });
                    drops.Over(b);
                    // The field would lie over the list.
                    if (words && words.gameObject.activeSelf == drops.Open) words.gameObject.SetActive(!drops.Open);
                });
                board.wheel = (_, by) => drops.Turn(board, by);
                float[] place = WebWindows.Find(windows["coupleSelect"], "message").at;
                words = WebUi.Type(pair, "爱的告白", place[0], place[1], place[2], place[3], 14, Ink, limit: 100, anchor: TextAnchor.UpperLeft);
                words.lineType = InputField.LineType.MultiLineNewline;
                words.textComponent.horizontalOverflow = HorizontalWrapMode.Wrap;
                words.textComponent.rectTransform.anchoredPosition = new Vector2(6, -6);
                words.ActivateInputField();
                board.Now();
            }
        }
    }
}
