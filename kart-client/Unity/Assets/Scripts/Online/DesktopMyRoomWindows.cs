using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>The smaller windows of 小屋: 管理, 寻找小屋, the passwords, the emblems and 情侣 (my-room-admin.ts, my-room-dialogs.ts, my-room-emblems.ts, couple-window.ts).</summary>
    sealed partial class DesktopPages
    {
        sealed partial class House
        {
            /// <summary>A window until it is left.</summary>
            async Awaitable Open(Action<Action> make)
            {
                bool shut = false;
                make(() => shut = true);
                while (!shut && page) await Awaitable.NextFrameAsync();
            }

            Easel Paint(RectTransform window, Action<Easel> draw, string name = "Window", bool clipped = false, float x = 0, float y = 0, float width = 1600, float height = 900)
            {
                var board = Easel.On(window, name, draw, clipped, x, y, width, height);
                board.from = windows;
                return board;
            }

            // ---- 管理

            Awaitable Admin() => Open(done =>
            {
                var set = new MyRoomSettings(server, kart => NameOf(of.Named(kart)));
                string[] places = MyRoomSettings.Places, songs = MyRoomSettings.Songs, names = set.karts.Select(one => one.name).ToArray();
                bool busy = false;
                var tree = windows["admin"];
                RectTransform window = null;
                InputField word = null, etcWord = null;
                Easel board = null;
                var drops = new Drops();
                void Shut() { if (busy) return; of.Lower(window); done(); }
                async void Save()
                {
                    if (busy) return;
                    busy = true;
                    bool kept = await visit.Keep(set.Changes(word.text, etcWord.text));
                    busy = false;
                    if (!window) return;
                    if (kept) Shut(); else board.Again();
                }
                window = of.Raise("管理", () => { if (drops.Open) drops.Close(board); else Shut(); }, Save);
                board = Paint(window, b =>
                {
                    b.Tree(tree, new Easel.Hooks
                    {
                        visible = (name, _) => name.StartsWith("searchBtn") ? false : null,
                        draw = (name, node, at) =>
                        {
                            switch (name)
                            {
                                case "passMyRoom" or "passEtc": b.Frame("DefaultEdit", 0, at.x, at.y, at.width, at.height); return true;
                                case "closeMyRoom": Check(b, "设置小屋访问密码", at, set.locked, () => { set.locked = !set.locked; Fit(); }, busy); return true;
                                case "closeEtc": Check(b, "设置车库等公开密码", at, set.etcLocked, () => { set.etcLocked = !set.etcLocked; Fit(); }, busy); return true;
                                case "btnMyRoomChat": Check(b, "允许聊天", at, set.chat, () => set.chat = !set.chat, busy); return true;
                                case "myRoomBgm": drops.Draw(b, "设置音乐", at, songs, set.song, to => set.song = to, busy); return true;
                                case "chatTrack": drops.Draw(b, "小屋环境设定", at, places, set.place, to => set.place = to, busy); return true;
                                case "reserveKart_1" or "reserveKart_2":
                                    int slot = name[^1] - '1';
                                    drops.Draw(b, $"代表卡丁车 {slot + 1}", at, names, Array.IndexOf(names, set.chosen[slot].name), to => set.Show(slot, to), busy, set.chosen[slot].name);
                                    return true;
                            }
                            return false;
                        },
                        button = name => name switch { "OK" => (Save, busy, false, "确定"), "Close" => (Shut, busy, false, "关闭"), _ => null },
                    });
                    drops.Over(b);
                });
                board.wheel = (_, by) => drops.Turn(board, by);
                void Fit() => (word.interactable, etcWord.interactable) = (set.locked, set.etcLocked);
                word = Field(window, WebWindows.Find(tree, "passMyRoom"), true, 12, set.word);
                etcWord = Field(window, WebWindows.Find(tree, "passEtc"), true, 12, set.etcWord);
                Fit();
                board.Now();
            });

            // ---- 寻找小屋

            Awaitable Find() => Open(done => of.AskRider(async name => await visit.Enter(name), done));

            async Awaitable<string> AskPassword(string what)
            {
                if (!Here) return null;
                var tree = windows["password"];
                string given = null;
                bool shut = false;
                InputField word = null;
                void Go() { if (word.text != "") (given, shut) = (word.text, true); }
                void No() => shut = true;
                var window = of.Raise("输入密码", No, Go);
                var board = Paint(window, b => b.Tree(tree, new Easel.Hooks
                {
                    draw = (name, _, at) => { if (name != "passwordEdit") return false; b.Frame("DefaultEdit", 0, at.x, at.y, at.width, at.height); return true; },
                    button = name => name switch { "okButton" => (Go, !word || word.text == "", false, "确定"), "cancelButton" => (No, false, false, "取消"), _ => null },
                }));
                word = Field(window, WebWindows.Find(tree, "passwordEdit"), true, 12);
                word.gameObject.name = what;
                word.onValueChanged.AddListener(_ => board.Again());
                word.ActivateInputField();
                board.Now();
                while (window && !shut) await Awaitable.NextFrameAsync();
                of.Lower(window);
                return given;
            }

            // ---- 徽章

            async Awaitable Emblems()
            {
                const int page = 12, columns = 6, card = 80, gap = 10;
                var list = await visit.Look(server.Emblems);
                if (list == null || !Here) return;
                var tree = windows[list.owner ? "emblems" : "otherEmblems"];
                var grid = WebWindows.Find(tree, "emblemList").at;
                string title = list.owner ? "查看我的徽章" : "查看徽章";
                int[] main = list.main.ToArray();
                int sheet = 0, pointed = -1;
                bool busy = false;
                await Open(done =>
                {
                    RectTransform window = null;
                    Easel board = null;
                    int Sheets() => Mathf.Max(1, (list.emblems.Length + page - 1) / page);
                    string Called(int id) => MyRoomBook.Emblems.TryGetValue(id, out var info) ? info.name : id.ToString();
                    void Shut() { if (busy) return; of.Lower(window); done(); }
                    async void Save()
                    {
                        if (busy) return;
                        if (!list.owner || main.SequenceEqual(list.main)) { Shut(); return; }
                        busy = true;
                        board.Again();
                        try
                        {
                            list = await server.ChooseEmblems(main[0], main[1]);
                            busy = false;
                            Shut();
                            await of.Message(title, "修改成功");
                        }
                        catch (ServerException refused) { busy = false; if (board) board.Again(); await of.Message(title, refused.Message); }
                    }
                    async void Pick(int id)
                    {
                        if (!list.owner) return;
                        if (main.Contains(id)) await of.Message(title, "已选择的徽章");
                        else if (main[0] == 0) main[0] = id;
                        else if (main[1] == 0) main[1] = id;
                        else await of.Message(title, "没有多余的徽章槽。");
                    }
                    window = of.Raise("徽章", Shut, Save);
                    board = Paint(window, b =>
                    {
                        pointed = -1;
                        for (int i = 0; i < page && sheet * page + i < list.emblems.Length; i++) if (b.Near("≡" + Called(list.emblems[sheet * page + i].id))) pointed = i;
                        b.Tree(tree, new Easel.Hooks
                        {
                            draw = (name, node, at) =>
                            {
                                if (name.StartsWith("mainEmblem"))
                                {
                                    int slot = name[^1] - '0';
                                    if (main[slot] == 0) return true;
                                    b.Draw(MyRoomBook.Sign("e-" + main[slot]), at.x, at.y, at.width, at.height);
                                    if (list.owner) b.Press("✕" + Called(main[slot]), at.x, at.y, at.width, at.height, () => { if (slot == 0) main[0] = main[1]; main[1] = 0; }, busy);
                                    return true;
                                }
                                if (node.kind == "Label" && name == "" && at.y < 280 && list.owner)
                                {
                                    string[] help = { "*可以通过点击拥有徽章，", "选择“代表徽章”", "*要想更换“代表徽章”，", "请点击相应徽章" };
                                    for (int i = 0; i < help.Length; i++) b.From(help[i], 733, 272.5f + i * 24, 16, Ink);
                                    return true;
                                }
                                if (name != "emblemList") return false;
                                for (int i = 0; i < page && sheet * page + i < list.emblems.Length; i++)
                                {
                                    int id = list.emblems[sheet * page + i].id;
                                    float x = grid[0] + i % columns * (card + gap), y = grid[1] + i / columns * (card + gap);
                                    b.Art("img_slotEmblemBG", x, y, card, card);
                                    b.Draw(MyRoomBook.Sign("e-" + id), x + 14, y + 14, 51, 51);
                                    b.Press("≡" + Called(id), x, y, card, card, () => Pick(id), busy);
                                }
                                return true;
                            },
                            label = name => name switch
                            {
                                "roomEmblemFrame" => list.owner ? title : $"{list.nickname} {title}", "emblemCount" => $"拥有徽章数量 ： {list.emblems.Length}个", "page" => "", _ => null,
                            },
                            after = (name, at) => { if (name == "page") b.Mid($"{sheet + 1} / {Sheets()}", at.center.x - 0.5f, at.y + 11.5f, 16, Ink); },
                            button = name => name switch
                            {
                                "prevPage" => (() => sheet--, sheet <= 0, false, "上一页"), "nextPage" => (() => sheet++, sheet >= Sheets() - 1, false, "下一页"),
                                "OK" => (Save, busy, false, "确定"), "Cancel" => (Shut, busy, false, "取消"), _ => null,
                            },
                        });
                        if (pointed >= 0 && MyRoomBook.Emblems.TryGetValue(list.emblems[sheet * page + pointed].id, out var info)) Told(b, info, grid[0] + pointed % columns * (card + gap), grid[1] + pointed / columns * (card + gap));
                    }).Now();
                });

                static void Told(Easel b, EmblemInfo info, float left, float top)
                {
                    const float width = 337;
                    var lines = b.Lines(info.desc, 14, 220).Take(6).ToArray();
                    float height = Mathf.Max(115, 60 + lines.Length * 20), x = left + card + 8;
                    if (x + width > 1600) x = left - width - 8;
                    float y = Mathf.Clamp(top, 0, 900 - height);
                    b.Fill(x, y, width, height, 0x262c38, 0.94f);
                    b.Fill(x, y, width, 30, 0xcacaca);
                    b.From(info.name, x + 14, y + 15, 18, Ink);
                    b.Draw(MyRoomBook.Sign("e-" + info.id), x + 24, y + 48, 51, 51);
                    for (int i = 0; i < lines.Length; i++) b.From(lines[i], x + 100, y + 51 + i * 20, 14, 0xcad3db);
                }
            }
        }
    }
}
