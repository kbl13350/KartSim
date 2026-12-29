using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>An item race on a phone: the slots are the buttons of TouchPad; warnings, reticle, notices and cards stand where no thumb lies.</summary>
    sealed class MobileItemDisplay : IItemDisplay
    {
        readonly RaceHud hud = RaceHud.Current;
        readonly ItemCovers covers;
        readonly Sheet whole, sheet;
        int card = -1;
        double cardAt;
        bool carded, firstCard;

        public MobileItemDisplay()
        {
            covers = new ItemCovers(hud.Under);
            whole = new Sheet(UiKit.Stretch("Aim", hud.Under));
            sheet = new Sheet(UiKit.Stretch("Items", hud.Layer));
        }

        public void Hide()
        {
            if (!sheet.Root) return;  // the race display took all away at the end
            covers.Clear(); whole.Clear(); sheet.Clear();
            hud.Touch?.EndItems();
        }

        public void Show(ItemFeed feed)
        {
            if (Parts.Race?.Own.finished == true) { Hide(); return; }
            hud.Touch?.ShowItems(feed);
            var all = whole.Root.rect.size;
            covers.Fit(all.x, all.y);
            covers.Show(feed);
            whole.Begin();
            if (feed.warning != null) whole.Draw(feed.warning == "waterfly" ? "warning_waterfly" : "warning_rocket", 0, 0, all.x, all.y, alpha: ItemShow.WarningAlpha(feed.now));
            Aim(feed, all);
            whole.End();

            sheet.Begin();
            float width = sheet.Root.rect.width, middle = width / 2;
            // Squarish screens have the speed in the upper middle, so that more has to stand below it.
            bool narrow = width / sheet.Root.rect.height < 1.6f;
            if (feed.warning != null)
            {
                float y = narrow ? 210 : 24;
                sheet.Draw("crash_01", middle - 48, y, 96, 97);
                if ((long)(feed.now / 250) % 2 == 0) sheet.Draw("crash_02", middle - 22, y + 18, 41, 41);
            }
            Scan(feed);
            Log(feed, narrow ? middle - 150 : width - 610, narrow ? 215 : 84);
            Notices(feed, middle, narrow ? 345 : 330);
            Card(feed, width - 612, narrow ? 215 : 205);
            if (feed.tutorial != null && feed.infoCard == null) Say(width - 612, narrow ? 215 : 205, feed.tutorial == "avoidTeamkill" ? "组队赛中，飞碟类、导弹类道具\n不会攻击到自己的队友。" : "点击旁边的道具可以换位，\n点击 ? 可以变更道具。");
            Talisman(feed, narrow ? middle - 40 : middle, narrow ? 320 : 440);
            Gains(feed, middle);
            sheet.End();
        }

        void Scan(ItemFeed feed)
        {
            foreach (var scan in feed.scan)
            {
                float y = MobileRaceDisplay.Current?.RowOf(scan.playerId) ?? -1, x = MobileRaceDisplay.RowEnd + 4;
                if (y < 0 || scan.playerId == Parts.Race?.Link.PlayerId) continue;
                foreach (int item in scan.slots)
                {
                    sheet.Fill(x, y, 29, 29, 0x101c2e, 0.7f);
                    if (item >= 0) sheet.Draw($"small/{item}", x, y, 29, 29);
                    x += 32;
                }
            }
        }

        void Aim(ItemFeed feed, Vector2 all)
        {
            if (feed.aim == null) return;
            var picture = RaceArt.Picture(feed.aim switch { "aiming" => "crosshaira", "inrange" => "crosshairb", _ => "crosshairc" });
            var red = RaceArt.Picture("crosshairc");
            float closing = feed.aim == "inrange" ? feed.aimProgress : 0;
            float wide = Mathf.Lerp(picture.width, red.width, closing), high = Mathf.Lerp(picture.height, red.height, closing);
            whole.Draw(picture, feed.aimAt.x / 1600 * all.x - wide / 2, feed.aimAt.y / 900 * all.y - high / 2, wide, high);
        }

        void Say(float x, float y, string words)
        {
            var lines = words.Split('\n');
            sheet.Fill(x, y, 330, 74, 0x0d1826, 0.72f);
            sheet.Fill(x, y, 5, 74, 0xffd23f);
            for (int i = 0; i < lines.Length; i++) sheet.Write(lines[i], x + 16, y + 37 + (i - lines.Length / 2f) * 28, 306, 28, 20, 0xffffff);
        }

        void Card(ItemFeed feed, float x, float y)
        {
            if (feed.infoCard is not { } item) { card = -1; return; }
            if (card != item) (card, cardAt, firstCard, carded) = (item, feed.now, !carded, true);
            var data = RaceArt.Data.item;
            var words = firstCard ? data.prompt : data.descriptions.TryGetValue(item, out var known) ? known : null;
            if (words == null) return;
            bool name = feed.now - cardAt < 1500 && !string.IsNullOrEmpty(words.name);
            Say(x, y, name ? words.name : string.Join("\n", words.description.Split('|').Where(line => line != "").DefaultIfEmpty(words.name)));
            if (name && !firstCard) sheet.Draw(ItemShow.Notice(item), x + 262, y + 10, 54, 54);
        }

        void Talisman(ItemFeed feed, float middle, float height)
        {
            if (feed.talisman == null) return;
            int count = Mathf.Min(5, feed.talisman.Length);
            for (int i = 0; i < count; i++)
            {
                bool next = i == feed.talismanDone;
                string picture = $"talisman_{feed.talisman[i]}_{(i < feed.talismanDone ? "press" : "normal")}{(next ? "_big" : "")}";
                float x = middle + (i - (count - 1) / 2f) * 104;
                var (wide, high) = next ? (130, 199) : (83, 128);
                sheet.Draw(picture, x - wide / 2f, height - high / 2f, wide, high);
            }
        }

        void Notices(ItemFeed feed, float middle, float top)
        {
            foreach (bool good in new[] { false, true })
            {
                float x = middle + (good ? 20 : -270), y = top;
                foreach (var notice in ItemShow.Live(feed.notices.Where(notice => notice.good == good), one => one.at, feed.now, ItemShow.NoticeMs))
                {
                    float alpha = ItemShow.NoticeAlpha(feed.now - notice.at);
                    sheet.Draw(ItemShow.Notice(notice.item), x, y, 48, 48, alpha: alpha);
                    float left = x + 52, wide = 196;
                    PhoneMark.Beside(sheet, notice.phone, notice.text, ref left, y - 2, ref wide, 24, 20, alpha: alpha);
                    sheet.Write(notice.text, left, y - 2, wide, 24, 20, good ? 0xbfe9ff : 0xffcdd4, 0, alpha: alpha, thick: 2);
                    if (GameLanguage.Index == 0) sheet.Draw(good ? "applied" : "attacked", x + 52, y + 24, 81, 24, alpha: alpha);
                    else sheet.Write(good ? "获得效果" : "已被攻击", x + 52, y + 24, 196, 24, 20, good ? 0x00dfff : 0xff8724, 0, alpha: alpha, thick: 2);
                    y += 54;
                }
            }
        }

        void Log(ItemFeed feed, float x, float y)
        {
            foreach (var line in ItemShow.Live(feed.log, one => one.at, feed.now, ItemShow.LogMs))
            {
                float alpha = ItemShow.LogAlpha(feed.now - line.at);
                sheet.Draw(ItemShow.Board(line.team), x, y, 326, 38, alpha: alpha);
                float left = x + 5, wide = 128;
                PhoneMark.Beside(sheet, line.attackerPhone, line.attacker, ref left, y, ref wide, 38, 18, 1, alpha: alpha);
                sheet.Write(line.attacker, left, y, wide, 38, 18, ItemShow.Team(line.team, 0xa3ff2a, 0xffcdd4, 0xbfe9ff), 0, 1, alpha: alpha, thick: 1.5f);
                (left, wide) = (x + 194, 128);
                PhoneMark.Beside(sheet, line.victimPhone, line.victim, ref left, y, ref wide, 38, 18, alpha: alpha);
                sheet.Write(line.victim, left, y, wide, 38, 18, ItemShow.Team(line.team, 0xe6e6e6, 0xbfe9ff, 0xffcdd4), 0, alpha: alpha, thick: 1.5f);
                sheet.Draw(ItemShow.Notice(line.item), x + 140, y - 3, 44, 44, alpha: alpha);
                if (line.failed) sheet.Draw("itemInfo_failIcon", x + 170, y + 9, 24, 24, alpha: alpha);
                y += 41;
            }
        }

        void Gains(ItemFeed feed, float middle)
        {
            if (feed.lucciAt is { } at && ItemShow.NoticeAlpha(feed.now - at) is > 0 and var alpha)
            {
                if (GameLanguage.Index == 0 && RaceArt.Picture($"lucci/{feed.lucci}") is { } picture) sheet.Draw(picture, middle - picture.width / 2f, 600, picture.width, picture.height, alpha: alpha);
                else sheet.Write($"+{feed.lucci} {GameLanguage.Translate("金币")}", middle - 200, 600, 400, 36, 28, 0xffde00, 0, 0, alpha: alpha, thick: 2);
            }
            if (feed.abuseUntil is { } until && feed.now < until)
            {
                float left = Mathf.Min(1, (float)(until - feed.now) / 300);
                var lines = RaceArt.Data.item.abuseText.Split('|');
                sheet.Fill(middle - 260, 300, 520, 30 * lines.Length + 24, 0x0d1826, 0.75f * left);
                for (int i = 0; i < lines.Length; i++) sheet.Write(lines[i], middle - 250, 312 + i * 30, 500, 30, 20, 0xffffff, 0, 0, alpha: left);
            }
        }
    }
}
