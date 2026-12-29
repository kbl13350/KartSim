using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>The slots, warnings and cards of an item race on a computer, where the web client draws them (item-hud-commands.ts, item-slot-hud.ts).</summary>
    sealed class DesktopItemDisplay : IItemDisplay
    {
        const int Black = 0;
        readonly DesktopHud hud = (DesktopHud)RaceHud.Current;
        readonly RectTransform root;
        readonly ItemCovers covers;
        readonly CoverPlayer flash;
        readonly Sheet slots, over;
        int card = -1;
        double cardAt;
        bool carded, firstCard;

        public DesktopItemDisplay()
        {
            covers = new ItemCovers(hud.Under);
            root = UiKit.Stretch("Items", hud.Over);
            slots = new Sheet("Slots", root);
            flash = new CoverPlayer("Flash", root);
            over = new Sheet("Notices", root);
        }

        public void Hide()
        {
            if (!root) return;  // the race display took all away at the end
            covers.Clear(); flash.Hide(); slots.Clear(); over.Clear();
        }

        public void Show(ItemFeed feed)
        {
            if (hud.Arrived) { Hide(); return; }
            covers.Show(feed);
            slots.Begin();
            Slots(feed);
            slots.End();
            if (feed.startItemFlash is { } at) flash.Show("flash", feed.now - at, 1, new Vector2((feed.slots.Length - 2) * 82, 0)); else flash.Hide();
            over.Begin();
            if (feed.warning != null)
            {
                over.Draw(feed.warning == "waterfly" ? "warning_waterfly" : "warning_rocket", 0, 0, 1600, 900, alpha: ItemShow.WarningAlpha(feed.now));
                over.Draw("crash_01", 762, 6, 75, 76);
                if ((long)(feed.now / 250) % 2 == 0) over.Draw("crash_02", 782, 20, 32, 32);
            }
            Scan(feed);
            Changer(feed, 0, feed.slotChangers, feed.slotUsable);
            Changer(feed, 38, feed.itemChangers, feed.itemUsable);
            Aim(feed);
            Card(feed);
            if (feed.tutorial != null) Tutorial(feed);
            Talisman(feed);
            Notices(feed);
            Log(feed);
            Gains(feed);
            over.End();
        }

        void Tutorial(ItemFeed feed)
        {
            bool team = feed.tutorial == "avoidTeamkill";
            if (GameLanguage.Index == 0)
            {
                over.Draw(team ? "avoidTeamTuto01" : feed.slotChangers == 0 ? "changerTuto01" : "changerTuto02", 9, 786, 223, 106);
                return;
            }
            over.Fill(9, 786, 282, 106, 0x0d1826, 0.8f);
            over.Fill(9, 786, 5, 106, 0xffd23f);
            void Key(int action, string text, float top)
            {
                over.Fill(24, top, 64, 32, 0xffc500);
                over.Write(GameOptions.CapOf(action), 27, top, 58, 32, 16, 0x301f00, align: 0);
                over.Write(text, 100, top, 182, 32, 16, 0xffffff);
            }
            if (team)
            {
                over.Write("组队赛中，飞碟类、导弹类道具", 24, 810, 252, 28, 17, 0xffffff, align: 0);
                over.Write("不会攻击到自己的队友。", 24, 838, 252, 28, 17, 0xffffff, align: 0);
            }
            else if (feed.slotChangers == 0)
            {
                Key(7, "使用道具更换卡", 798);
                over.Write("道具箱中获得的道具可以进行变更。", 24, 837, 252, 20, 14, 0xffffff);
                over.Write("一定几率出现特殊道具。", 24, 857, 252, 20, 14, 0xffffff);
            }
            else
            {
                Key(6, "使用道具换位卡", 800);
                Key(7, "使用道具更换卡", 846);
            }
        }

        // ---- the slots, the current one on the right

        /// <summary>The web's frames begin at half a pixel: a hair earlier, so that the first pixel whose middle is theirs is a whole one.</summary>
        internal static Rect FrameAt(int slot, int count) => new(23.49f + (count - slot - 1) * 82, 23.49f, slot == 0 ? 92 : 72, slot == 0 ? 92 : 72);
        /// <summary>The same from that pixel on, for what lies in them.</summary>
        internal static Rect SlotAt(int slot, int count, float scale)
        {
            var at = FrameAt(slot, count);
            float Whole(float from) => Mathf.Ceil(from * scale - 0.5f) / scale;
            at.position = new Vector2(Whole(at.x), Whole(at.y));
            return at;
        }
        internal static Rect Part(int slot) => slot == 0 ? new Rect(72, 0, 92, 92) : new Rect(0, 0, 72, 72);
        static Rect Inner(Rect of) => new(of.x + 4, of.y + 4, of.width - 8, of.height - 8);

        void Slots(ItemFeed feed)
        {
            int count = feed.slots.Length;
            Rect SlotAt(int slot, int count) => DesktopItemDisplay.SlotAt(slot, count, slots.Root.lossyScale.y);
            void Draw(Texture2D picture, Rect at, Rect? part = null) => slots.Draw(picture, at.x, at.y, at.width, at.height, part);
            for (int i = 0; i < count; i++) Draw(hud.Slots, FrameAt(i, count), Part(i));
            var icons = new Rect[count];
            for (int step = 0; step < count; step++)
            {
                int i = feed.reorder == null ? step : count - 1 - step;
                var at = Inner(SlotAt(i, count));
                if (feed.reorder is { } way && i < 2)
                {
                    var from = Inner(SlotAt(1 - i, count));
                    float part = 1 - Mathf.Pow(1 - Mathf.Clamp01(way), 3);
                    at = new Rect(Vector2.Lerp(from.position, at.position, part), Vector2.Lerp(from.size, at.size, part));
                }
                Draw(ItemShow.Slot(feed, i), icons[i] = at);
            }
            for (int i = 0; i < count; i++)
                if (ItemShow.Rounds(feed, i) is { } left) slots.Count("slot-timer", left, Mathf.Floor(icons[i].xMax) - 22, Mathf.Floor(icons[i].yMax) - 26, new Vector2(22, 26), "0123456789");
            if (feed.lockLeftMs > 0) for (int i = 0; i < count; i++) Draw(RaceArt.Picture("freeze_slot"), SlotAt(i, count), Part(i));
            if (ItemShow.Seconds(feed) is not { } seconds) return;
            var around = SlotAt(0, count);
            slots.Count("slot-timer", seconds, Mathf.Floor(around.x + (92 - seconds.Length * 22) / 2f), around.y + 33, new Vector2(22, 26), "0123456789");
        }

        /// <summary>What the others hold, beside their rows of the rank list.</summary>
        void Scan(ItemFeed feed)
        {
            foreach (var scan in feed.scan)
            {
                int row = hud.Board.RowOf(scan.playerId);
                if (row < 0 || scan.playerId == Parts.Race?.Link.PlayerId) continue;
                float x = 2 + 245 + 4, y = RankBoard.Top(row);
                foreach (int item in scan.slots)
                {
                    over.Draw(hud.Slots, x, y, 30, 30, new Rect(0, 98, 30, 30));
                    over.Draw("slot_scanning", x + 3, y + 3, 23, 23);
                    if (item >= 0) over.Draw($"small/{item}", x + 1, y + 1, 28, 28);
                    x += 32;
                }
            }
        }

        void Changer(ItemFeed feed, float down, int count, bool usable)
        {
            if (count == 0) return;
            float x = 24 + (feed.slots.Length - 1) * 82 + 92 + 8, y = 34 + down, row = down > 0 ? 34 : 0, off = usable ? 0 : 72;
            over.Draw("changer", x, y, 34, 34, new Rect(off, row, 34, 34));
            over.Draw("changer", x + 34, y, 34, 34, new Rect(34 + off, row, 38, 34));
            if (count < 0) over.Draw("changerItem_num_infinite", x + 70, y + 7, 32, 20);
            else over.Count("time_num", $"x{Mathf.Min(count, 999)}", x + 68, y + 6, new Vector2(18, 22), "0123456789x", 14);
        }

        void Aim(ItemFeed feed)
        {
            if (feed.aim == null) return;
            var picture = RaceArt.Picture(feed.aim switch { "aiming" => "crosshaira", "inrange" => "crosshairb", _ => "crosshairc" });
            var red = RaceArt.Picture("crosshairc");
            float closing = feed.aim == "inrange" ? feed.aimProgress : 0;
            float width = Mathf.Round(Mathf.Lerp(picture.width, red.width, closing)), height = Mathf.Round(Mathf.Lerp(picture.height, red.height, closing));
            over.Draw(picture, Mathf.Round(feed.aimAt.x - width / 2), Mathf.Round(feed.aimAt.y - height / 2), width, height);
        }

        void Card(ItemFeed feed)
        {
            if (feed.infoCard is not { } item) { card = -1; return; }
            if (card != item) (card, cardAt, firstCard, carded) = (item, feed.now, !carded, true);
            var data = RaceArt.Data.item;
            var words = firstCard ? data.prompt : data.descriptions.TryGetValue(item, out var known) ? known : null;
            if (words == null) return;
            over.Draw(feed.slots.Length == 3 ? "balloon3" : "balloon2", 25, 115, 256, 64);
            double age = feed.now - cardAt;
            if (age < 1500 && !string.IsNullOrEmpty(words.name))
            {
                over.Write(words.name, 37, 131, 121, 46, 14, 0xffffff, align: 0);
                if (firstCard) { over.Draw("wrench", 160, 131, 45, 45); return; }
                over.Draw(ItemShow.Notice(item), 160, 131, 45, 45);
                over.Draw("key_01", 213, 131, 51, 51, new Rect((int)(age / 300) % 2 * 51, 0, 51, 51));
                return;
            }
            var lines = words.description.Split('|').Where(line => line != "").ToArray();
            if (lines.Length == 0) lines = new[] { words.name };
            Lines(lines, 45, 123, 230, 56, 14, 0x1c3257, 1);
        }

        void Lines(string[] lines, float x, float y, float width, float height, int size, int rim, float alpha)
        {
            float step = size + 2, top = y + Mathf.Floor((height - lines.Length * step) / 2);
            for (int i = 0; i < lines.Length; i++) over.Write(lines[i], x, top + i * step, width, step, size, 0xffffff, rim, 0, alpha: alpha);
        }

        void Talisman(ItemFeed feed)
        {
            if (feed.talisman == null) return;
            for (int i = 0; i < Mathf.Min(5, feed.talisman.Length); i++)
            {
                bool next = i == feed.talismanDone;
                string picture = $"talisman_{feed.talisman[i]}_{(i < feed.talismanDone ? "press" : "normal")}{(next ? "_big" : "")}";
                if (next) over.Draw(picture, 411 + 154 * i, 161, 162, 248); else over.Draw(picture, 440 + 154 * i, 205, 104, 160);
            }
        }

        void Notices(ItemFeed feed)
        {
            foreach (bool good in new[] { false, true })
            {
                float x = good ? 955 : 460, y = 500;
                foreach (var notice in ItemShow.Live(feed.notices.Where(notice => notice.good == good), one => one.at, feed.now, ItemShow.NoticeMs))
                {
                    float alpha = ItemShow.NoticeAlpha(feed.now - notice.at);
                    over.Draw(ItemShow.Notice(notice.item), x, y, 45, 45, alpha: alpha);
                    float left = x + 47, wide = 196;
                    PhoneMark.Beside(over, notice.phone, notice.text, ref left, y - 2, ref wide, 20, 16, alpha: alpha);
                    over.Write(notice.text, left, y - 2, wide, 20, 16, good ? 0xbfe9ff : 0xffcdd4, Black, alpha: alpha);
                    if (GameLanguage.Index == 0) over.Draw(good ? "applied" : "attacked", x + 45, y + 22, 74, 22, alpha: alpha);
                    else over.Write(good ? "获得效果" : "已被攻击", x + 47, y + 22, 196, 22, 17, good ? 0x00dfff : 0xff8724, Black, alpha: alpha);
                    y += 50;
                }
            }
        }

        void Log(ItemFeed feed)
        {
            float y = 180;
            foreach (var line in ItemShow.Live(feed.log, one => one.at, feed.now, ItemShow.LogMs))
            {
                float alpha = ItemShow.LogAlpha(feed.now - line.at);
                over.Draw(ItemShow.Board(line.team), 1274, y, 326, 42, alpha: alpha);
                float left = 1279, wide = 126;
                PhoneMark.Beside(over, line.attackerPhone, line.attacker, ref left, y, ref wide, 42, 16, 1, alpha: alpha);
                over.Write(line.attacker, left, y, wide, 42, 16, ItemShow.Team(line.team, 0xa3ff2a, 0xffcdd4, 0xbfe9ff), Black, 1, alpha: alpha);
                (left, wide) = (1472, 126);
                PhoneMark.Beside(over, line.victimPhone, line.victim, ref left, y, ref wide, 42, 16, alpha: alpha);
                over.Write(line.victim, left, y, wide, 42, 16, ItemShow.Team(line.team, 0xe6e6e6, 0xbfe9ff, 0xffcdd4), Black, alpha: alpha);
                over.Draw(ItemShow.Notice(line.item), 1409, y - 2, 45, 45, alpha: alpha);
                if (line.failed) over.Draw("itemInfo_failIcon", 1441, y + 8, 25, 25, alpha: alpha);
                y += 46;
            }
        }

        void Gains(ItemFeed feed)
        {
            if (feed.lucciAt is { } at && ItemShow.NoticeAlpha(feed.now - at) is > 0 and var alpha)
            {
                if (GameLanguage.Index == 0 && RaceArt.Picture($"lucci/{feed.lucci}") is { } picture) over.Draw(picture, Mathf.Floor((1600 - picture.width) / 2f), 560, picture.width, picture.height, alpha: alpha);
                else over.Write($"+{feed.lucci} {GameLanguage.Translate("金币")}", 600, 560, 400, 32, 20, 0xffde00, Black, 0, alpha: alpha);
            }
            if (feed.abuseUntil is { } until && feed.now < until)
            {
                float left = Mathf.Min(1, (float)(until - feed.now) / 300);
                var ground = RaceArt.Picture("itemCubeAbusingMsgBg");
                float x = Mathf.Floor((1600 - ground.width) / 2f);
                over.Draw(ground, x, 300, ground.width, ground.height, alpha: left);
                Lines(RaceArt.Data.item.abuseText.Split('|'), x, 300, ground.width, ground.height, 14, Black, left);
            }
        }
    }
}
