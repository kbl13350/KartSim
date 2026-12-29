using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// The web client's window 资源下载 (its ui/resource-window.ts) for the packs of this client: the groups at the left, the
    /// chosen one at the right with its size, state and largest files, and for the tracks their themes, ten a page.
    /// </summary>
    sealed partial class DesktopPages
    {
        const int Cells = 10, FileRows = 6, Faint = 0x465064;
        const string ResourceTip = "首页资源会自动更新。赛道在比赛加载时下载，车辆与角色在第一次用到时下载。也可以在这里提前下载，或删除不用的资源。";

        /// <summary>What the button of the top line says; nothing once all is here.</summary>
        static string ResourceLabel()
        {
            var jobs = PackStore.Jobs;
            if (jobs.Count == 0) return PackStore.Groups.All(group => PackStore.Of(group).Complete) ? null : "资源下载";
            var now = jobs.Select(PackStore.Of).ToArray();
            return $"下载中 {now.Sum(one => one.done) * 100 / Math.Max(1, now.Sum(one => one.whole))}%";
        }

        void ShowResources()
        {
            PackStore.Look();
            var window = Raise("资源下载", null);
            WebUi.Fill(window, 0, 0, 1600, 900, new Color(0, 0, 0, 100 / 255f), true);
            WebUi.Page(window, "home-fetch");
            // Keep the vehicle across the twice-per-second rebuild of the list.
            var preview = DriftLoading.Attach(WebUi.Box("Download course", window, 438, 438, 298, 72), true);
            WebUi.Say(window, "资源下载", 416, 137, 768, 32, 20, 0xffffff, TextAnchor.MiddleCenter);
            WebUi.Say(window, $"资源分类（{PackStore.Groups.Length}）", 441, 177, 290, 26, 15, 0xffffff);
            PackStore.Group chosen = PackStore.Groups[0], theme = null;
            int themePage = 0;
            bool going = false;  // as it was drawn: the end of the downloads is drawn, too
            RectTransform live = null, question = null;
            var free = FreeSpace();

            // A row of the original at any width: its left box and its end as they are, the middle stretched.
            void Row(PackStore.Group group, bool on, float x, float y, float width, Action choose)
            {
                var state = PackStore.Of(group);
                string look = $"ui/home-fetch-row-{(state.Complete ? "done" : "part")}";
                var row = WebUi.Press(live, "▤" + group.title, x, y, width, 26, choose);
                var pieces = new RawImage[3];
                var picture = WebUi.Picture(look + (on ? 2 : 0));
                float scale = 26f / picture.height, left = Mathf.Min(72, picture.width / 2f), right = Mathf.Min(12, picture.width / 4f);
                (float x, float width, float from, float size)[] places = { (0, left * scale, 0, left), (left * scale, width - (left + right) * scale, left, picture.width - left - right), (width - right * scale, right * scale, picture.width - right, right) };
                for (int i = 0; i < 3; i++) pieces[i] = WebUi.Draw(row, look + (on ? 2 : 0), places[i].x, 0, places[i].width, 26).Cut(places[i].from, 0, places[i].size, picture.height);
                if (!on) row.gameObject.AddComponent<Hover>().over = over => { foreach (var piece in pieces) piece.texture = WebUi.Picture(look + (over ? 1 : 0)); };
                WebUi.Say(row, state.Complete ? "完成" : state.queued ? "下载中" : state.done > 0 ? state.Share : "未下载", 0, 0, 74, 27, 12, 0, TextAnchor.MiddleCenter);
                Shortened(WebUi.Say(row, group.title, 78, 0, 10, 27, 13, 0, heavy: false), width - 86 - (width > 200 ? 76 : 0));
                if (width > 200) WebUi.Say(row, PackStore.Size(group.bytes), width - 122, 0, 100, 27, 12, Faint, TextAnchor.MiddleRight, false);
            }
            void Button(string name, string look, float x, float y, float width, float height, int px, bool can, Action pressed)
            {
                if (can) WebUi.Draw(live, "ui/" + look, x, y, width, height); else WebUi.Draw(live, $"ui/{look}-off", x, y, width, height);
                if (can) WebUi.Press(live, name, x, y, width, height, () => { pressed(); Fill(); }, look);
                WebUi.Say(live, name, x, y, width, height, px, can ? 0x3c3c3c : 0x5a5a5a, TextAnchor.MiddleCenter);
            }
            void Fill()
            {
                if (live) UnityEngine.Object.Destroy(live.gameObject);
                live = WebUi.Box("Live", window, 0, 0, 1600, 900);
                live.SetSiblingIndex(question ? question.GetSiblingIndex() : window.childCount - 1);
                for (int i = 0; i < PackStore.Groups.Length; i++)
                {
                    var one = PackStore.Groups[i];
                    Row(one, one == chosen, 437, 208 + i * 29, 300, () => { (chosen, theme, themePage) = (one, null, 0); Fill(); });
                }
                var group = theme ?? chosen;
                var state = PackStore.Of(group);
                if (preview) preview.Set(null, state.whole > 0 ? (float)state.done / state.whole : 1);
                WebUi.Say(live, theme == null ? chosen.title : $"{chosen.title} · {theme.title}", 755, 176, 420, 32, 16, 0xffffff, TextAnchor.MiddleCenter);
                WebUi.Say(live, $"共 {PackStore.Size(group.bytes)} · {group.packs.Length} 个文件", 840, 212, 246, 19, 12, 0, TextAnchor.MiddleCenter);
                InLines(WebUi.Say(live, "", 768, 236.5f, 392, 17, 13, 0, TextAnchor.UpperLeft, false), group.about, 392, 17);
                WebUi.Say(live, "下载状态", 808, 288, 200, 21, 14, 0xffffff);
                WebUi.Say(live, state.Complete ? "已下载" : state.queued ? "下载中" : state.here > 0 ? "部分下载" : "未下载", 1054, 289, 76, 18, 12, 0xffffff, TextAnchor.MiddleCenter);
                string gauge = state.Complete && !state.queued ? "-off" : "";
                WebUi.Draw(live, "ui/home-fetch-empty" + gauge, 826, 320, 274, 22);
                float part = state.whole > 0 ? Mathf.Clamp01((float)state.done / state.whole) : 1;
                var full = WebUi.Draw(live, "ui/home-fetch-full" + gauge, 826, 320, 274 * part, 22);
                full.uvRect = new Rect(0, 0, part, 1);
                WebUi.Say(live, $"{PackStore.Size(state.done)} / {PackStore.Size(state.whole)}（{state.Share}）", 826, 320, 274, 22, 12, 0xffffff, TextAnchor.MiddleCenter).Outlined(new Color(0, 0, 0, 0.75f), 1);
                InLines(WebUi.Say(live, "", 803, 345.5f, 320, 15, 12, Navy, TextAnchor.UpperCenter, false), Coming(group, state), 320, 15);
                if (state.queued) Button("暂停", "home-fetch-do", 848, 386, 110, 28, 14, true, () => PackStore.Stop(group));
                else Button(state.Complete ? "已下载" : state.here > 0 ? "继续下载" : "下载", "home-fetch-do", 848, 386, 110, 28, 14, !state.Complete, () => PackStore.Want(group));
                long freed = group.folder == null ? 0 : PackStore.Freed(group);
                Button("删除", "home-fetch-do", 970, 386, 110, 28, 14, freed > 0 && !state.queued, () => Ask(group, freed, state.here - freed));
                var parts = chosen.parts;
                WebUi.Say(live, parts.Length > 0 ? $"按主题下载（{parts.Length} 个）" : $"主要文件（共 {group.packs.Length} 个，按大小）", 765, 428, 398, 29, 14, 0xffffff, TextAnchor.MiddleCenter);
                if (parts.Length == 0)
                {
                    for (int i = 0; i < Mathf.Min(FileRows, group.packs.Length); i++) Packed(group.packs[i], 464 + i * 19, i % 2 == 0);
                    InLines(WebUi.Say(live, "", 771, 587, 386, 13, 11, Faint, TextAnchor.UpperLeft, false), ResourceTip, 386, 13);
                }
                else
                {
                    for (int i = 0; i < Cells && themePage * Cells + i < parts.Length; i++)
                    {
                        var one = parts[themePage * Cells + i];
                        Row(one, one == theme, 765 + i % 2 * 202, 466 + i / 2 * 30, 196, () => { theme = theme == one ? null : one; Fill(); });
                    }
                    int pages = (parts.Length + Cells - 1) / Cells;
                    if (pages > 1)
                    {
                        Button("上一页", "home-fetch-page", 853, 616, 70, 24, 12, themePage > 0, () => themePage--);
                        WebUi.Say(live, $"{themePage + 1} / {pages}", 924, 616, 80, 24, 13, 0, TextAnchor.MiddleCenter);
                        Button("下一页", "home-fetch-page", 1005, 616, 70, 24, 12, themePage < pages - 1, () => themePage++);
                    }
                }
                var all = PackStore.Groups.Select(PackStore.Of).ToArray();
                var jobs = PackStore.Jobs;
                going = jobs.Count > 0;
                WebUi.Say(live, $"已下载 {PackStore.Size(all.Sum(one => one.here))} / {PackStore.Size(all.Sum(one => one.whole))}　{(free >= 0 ? $"磁盘可用空间 {PackStore.Size(free)}" : "")}", 434, 653, 520, 24, 13, Navy);
                Button("全部下载", "home-fetch-all", 974, 653, 96, 28, 14, true, () => { foreach (var one in PackStore.Groups) if (!PackStore.Of(one).Complete) PackStore.Want(one); });
                Button("暂停全部", "home-fetch-all", 1076, 653, 96, 28, 14, jobs.Count > 0, () => PackStore.Stop());
                string doing = jobs.Count > 0 ? "下载任务：" + string.Join(", ", jobs.Take(3).Select(job => { var now = PackStore.Of(job); return $"{job.title} {PackStore.Size(now.done)}/{PackStore.Size(now.whole)}"; })) + (jobs.Count > 3 ? $" 等 {jobs.Count} 个" : "")
                    : PackStore.Failure != null ? "下载失败：" + PackStore.Failure : "当前没有下载任务。";
                WebUi.Say(live, doing, 434, 685, 740, 20, 12, Navy, heavy: false);
                // What is under the mouse shows it at once, also while the window is drawn anew.
                if (!question && Mouse.current is { } mouse)
                    foreach (var one in live.GetComponentsInChildren<MonoBehaviour>())
                        if (one is WebLook or Hover && RectTransformUtility.RectangleContainsScreenPoint((RectTransform)one.transform, mouse.position.ReadValue())) ((UnityEngine.EventSystems.IPointerEnterHandler)one).OnPointerEnter(null);
            }
            void Packed(PackEntry entry, float y, bool light)
            {
                var row = WebUi.Box("File", live, 771, y, 386, 19);
                if (light) WebUi.Fill(row, 0, 0, 386, 19, new Color(1, 1, 1, 0.45f));
                bool here = PackStore.Here(entry), coming = PackStore.Loading.TryGetValue(entry, out long some);
                Shortened(WebUi.Say(row, chosen.folder == null ? entry.id : entry.id + (entry is SongEntry ? ".ogg" : ".kpk"), 8, 0, 10, 20, 12, 0, heavy: false), 236);
                WebUi.Say(row, PackStore.Size(entry.bytes), 184, 0, 120, 20, 12, Faint, TextAnchor.MiddleRight, false);
                WebUi.Say(row, here ? "已下载" : coming ? $"下载中 {some * 100 / Math.Max(1, entry.bytes)}%" : "未下载", 278, 0, 100, 20, 12, here ? 0x288c3c : coming ? 0x1e64c8 : 0x96503c, TextAnchor.MiddleRight);
            }
            static string Coming(PackStore.Group group, PackStore.State state)
            {
                var flying = PackStore.Loading.Where(one => group.packs.Contains(one.Key)).ToArray();
                if (flying.Length > 0)
                    return "正在下载：" + string.Join(", ", flying.Take(2).Select(one => $"{one.Key.id}.kpk {PackStore.Size(one.Value)}/{PackStore.Size(one.Key.bytes)}")) + (flying.Length > 2 ? $" 等 {flying.Length} 个" : "");
                return group.folder == null ? "由游戏更新管理，不能单独删除。" : state.Complete ? "已全部下载，可删除以释放空间（之后用到时会重新下载）。" : $"还需下载 {PackStore.Size(state.whole - state.done)}。";
            }
            void Ask(PackStore.Group group, long freed, long kept)
            {
                var box = question = Raise("删除资源", null);
                WebUi.Fill(box, 0, 0, 1600, 900, new Color(0, 0, 0, 100 / 255f), true);
                WebUi.Page(box, "home-fetch-ask");
                WebUi.Say(box, "删除资源", 586, 358, 428, 32, 20, 0xffffff, TextAnchor.MiddleCenter);
                string title = theme == null ? chosen.title : $"{chosen.title} · {theme.title}";
                WebUi.Say(box, $"删除“{title}”已下载的资源，释放 {PackStore.Size(freed)}？", 600, 421, 400, 20, 14, Navy, TextAnchor.MiddleCenter, false);
                WebUi.Say(box, "之后用到时会重新下载" + (kept > 0 ? $"；首页也要用的 {PackStore.Size(kept)} 会保留。" : "。"), 600, 443, 400, 20, 14, Navy, TextAnchor.MiddleCenter, false);
                void Close() { Lower(box); question = null; }
                WebUi.Press(box, "放弃", 806, 496, 100, 30, Close, "home-fetch-yes");
                WebUi.Press(box, "删除确定", 694, 496, 100, 30, () => { PackStore.Delete(group); Close(); Fill(); }, "home-fetch-yes");
                WebUi.Say(box, "确定", 694, 497, 100, 28, 14, 0x3c3c3c, TextAnchor.MiddleCenter);
                WebUi.Say(box, "取消", 806, 497, 100, 28, 14, 0x3c3c3c, TextAnchor.MiddleCenter);
                WebUi.Press(box, "放弃×", 976, 358, 30, 30, Close, "home-fetch-x");
                var focus = WebFocus.Add(box, new FocusOn { name = "放弃", lit = true }, () => Named(box, "删除确定", "放弃", "放弃×"));
                box.GetComponent<HomeKeys>().Set(() => Heardly(Close), () => focus.Press());
            }
            void Leave() { Lower(window); Renew(); }
            // A button goes by its place: what it says and is for changes.
            IEnumerable<Stop> Stops() => live.GetComponentsInChildren<Button>().Select(one => (RectTransform)one.transform).Concat(Named(window, "关闭", "关闭×").Select(one => one.place)).Select(one => new Stop { name = one.localPosition.ToString(), place = one });
            static void Heardly(Action close) { PageSounds.Play(PageSounds.Kind.click); close(); }  // Escape sounds as the button does
            Fill();
            WebUi.Press(window, "关闭×", 1153, 138, 30, 30, Leave, "home-fetch-x");
            WebUi.Press(window, "关闭", 753, 725, 94, 32, Leave, "home-fetch-ok");
            WebUi.Say(window, "关闭", 753, 725, 94, 31, 14, 0xffffff, TextAnchor.MiddleCenter);
            Repeats.Add(window, 0.5f, () => { if (Mouse.current?.leftButton.isPressed != true && going) Fill(); });
            Repeats.Add(window, 5, () => free = FreeSpace());
            BesideFocus(window, () => Heardly(Leave), Stops, Stops().First().name);
        }

        static long FreeSpace()
        {
            try { return new DriveInfo(Application.persistentDataPath).AvailableFreeSpace; }
            catch (Exception) { return -1; }
        }

        /// <summary>As much of a text as fits, with … behind it.</summary>
        static void Shortened(Text label, float width)
        {
            for (string text = label.text; text.Length > 1 && WebInk.Long(label) > width; label.text = text + "…") text = text[..^1];
        }

        /// <summary>A text in lines of the web's height.</summary>
        static void InLines(Text label, string text, float width, float height)
        {
            Wrap(label, text, width);
            label.lineSpacing = height / (label.font.lineHeight * (float)label.fontSize / label.font.fontSize);
        }
    }
}
