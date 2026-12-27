using System;
using System.Globalization;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// The original's stages of the lotteries as the web client makes them of a browser's own boxes and words, on a page of 1920 x 1080
    /// (shop-widgets.ts, shop-styles.ts, lottery-shell.ts). Their descriptions are in webui/lottery (tools/export/lottery.js).
    /// </summary>
    static partial class LotteryStage
    {
        /// <summary>For the tests, which look at what moves (DevLottery.cs).</summary>
        static partial void Watched(object play);
        internal static void Tested(object play) => Watched(play);

        public const float Wide = 1920, High = 1080, Zoom = 900 / High;

        /// <summary>What a view adds to its stage, control by control; `owner` is the name of the control around it.</summary>
        internal sealed class Hooks
        {
            public Func<string, string, WebNode, bool?> visible;
            public Func<string, string, string> label;
            public Func<string, string> picture;
            /// <summary>`off` answers nothing, `dim` looks grey but answers; `title` is what the browser tells after a while.</summary>
            public Func<string, (Action act, bool off, bool dim, string title)?> button;
            public Func<string, string, WebNode, Rect, bool> draw;
            /// <summary>After all that is in it.</summary>
            public Action<string, string, Rect> after;
        }

        public static void Show(Easel b, WebNode node, Hooks hooks, string owner = "")
        {
            string name = node.name ?? "";
            if (!(hooks.visible?.Invoke(name, owner, node) ?? !node.hidden)) return;
            var at = new Rect(node.at[0], node.at[1], node.at[2], node.at[3]);
            if (hooks.draw?.Invoke(name, owner, node, at) == true) return;
            var push = node.kind.EndsWith("Button") ? hooks.button?.Invoke(name) : null;
            int state = push is { } one ? b.StateOf(name, one.off) : 0;
            if (node.color != null) { var (rgb, cover) = Ink(node.color); b.Fill(at.x, at.y, at.width, at.height, rgb, cover); }
            if (node.frame != null) b.Frame(node.frame, state, at.x, at.y, at.width, at.height);
            string other = hooks.picture?.Invoke(name);
            if (other != null) b.Art(other, at.x, at.y, at.width, at.height);
            else if (node.series != null) Middle(b, (node.series[state] ?? node.series[0]) + (push is { dim: true } ? "~dim" : ""), at);
            else if (node.picture != null) b.Art(node.picture, at.x, at.y, at.width, at.height);
            string words = hooks.label?.Invoke(name, owner) ?? node.text;
            if (!string.IsNullOrEmpty(words)) Words(b, node, words, at, push is { dim: true } ? 0 : state, push is { dim: true } ? 0.55f : 1);
            if (push is { } press)
            {
                var zone = b.Press(name, at.x, at.y, at.width, at.height, press.act, press.off);
                zone.title = press.title;
            }
            foreach (var part in node.parts ?? Array.Empty<WebNode>()) Show(b, part, hooks, name == "" ? owner : name);
            hooks.after?.Invoke(name, owner, at);
        }

        /// <summary>A picture at its own size in the middle of a place.</summary>
        static void Middle(Easel b, string name, Rect at)
        {
            if (b.from.Art(name) is { } picture) b.Draw(picture, at.x + (at.width - picture.width) / 2f, at.y + (at.height - picture.height) / 2f, picture.width, picture.height);
        }

        /// <summary>The words of a control, each line 1.25 times its letters high; "|" begins a new one.</summary>
        public static void Words(Easel b, WebNode node, string words, Rect at, int state = 0, float alpha = 1)
        {
            int px = node.size ?? 12;
            var (rgb, cover) = Ink(node.colors?[state] ?? node.colors?[0]);
            string[] ways = node.align.Split(' ');
            float dx = node.shift?[0] ?? 0, dy = node.shift is { Length: > 1 } ? node.shift[1] : 0, step = px * 1.25f, apart = node.stroke > 0 ? 1.5f : 0;
            var room = new Rect(at.x + dx, at.y + dy, at.width - dx, at.height - dy);
            bool tinted = words.Contains("[color:");
            string[] lines = (node.wrap && !tinted ? b.Broken(words.Replace('\n', '|'), px, room.width) : words).Split('|', '\n');
            float top = ways[1] == "center" && !node.wrap ? room.y + (room.height - lines.Length * step) / 2 : room.y;
            if (ways[1] == "top") top += 2;
            int side = ways[0] switch { "center" => 0, "right" => 1, _ => -1 }, rim = node.stroke > 0 ? Ink(node.rim).rgb : Sheet.NoRim;
            for (int i = 0; i < lines.Length; i++)
                if (tinted) b.Rich(lines[i], room.x, top + i * step - 0.056f * px, room.width, step, px, rgb, side, true, rim, alpha * cover);
                else Say(b, lines[i], room.x, top + i * step, room.width, step, px, rgb, side, rim, alpha * cover, apart);
        }

        /// <summary>One line in the middle of its height; a rim is the browser's shadow of one pixel on every side.</summary>
        public static void Say(Easel b, string words, float x, float y, float width, float height, int px, int color, int side = -1, int rim = Sheet.NoRim, float alpha = 1, float apart = 0) =>
            b.Say(words, x, y, width, height, px, color, side, rim, 1.15f, alpha, apart);

        /// <summary>The name under a picture: it reaches 30 pixels over both sides.</summary>
        public static void Name(Easel b, string words, float x, float y, float width) => Say(b, b.Short(words, 15, width + 60), x - 30, y, width + 60, 18, 15, 0xffffff, 0, 0);

        public static (int rgb, float alpha) Ink(string text) =>
            text is { Length: 7 } && text[0] == '#' ? (int.Parse(text[1..], NumberStyles.HexNumber), 1) : string.IsNullOrEmpty(text) ? (0, 1) : Easel.Ink(text);

        // ---- things that are won

        static string Icon(int category, int itemId) => (category, itemId) switch
        {
            (34, 883) or (34, 884) => "newgacha_goodsicon_1", (34, 834) => "newgacha_goodsicon_2", (56, 1) => "common_icon_koin", (62, 1) => "common_icon_cash", _ => null,
        };

        public static string Kind(int category) => category switch
        {
            1 => "character", 2 => "color", 3 => "kart", 4 => "plate", 8 => "goggle", 9 => "balloon", 11 => "headBand", 16 => "handGearL", 18 => "uniform", 20 => "decal", 21 => "pet",
            26 => "aura", 27 => "skidMark", 52 => "flyingPet", 70 => "dye", 71 => "slotBg", _ => "etc",
        };

        static Texture2D Sign(int category) { string name = "item_" + Kind(category); return KartBase.Art.Load<Texture2D>(name) is { } own ? own : KartBase.Art.Load<Texture2D>("item_etc"); }

        static Rect Grown(Rect at, float grow) => new(at.center.x - at.width * grow / 2, at.center.y - at.height * grow / 2, at.width * grow, at.height * grow);
        static Rect Less(Rect at, float part) => new(at.x + at.width * part, at.y + at.height * part, at.width * (1 - 2 * part), at.height * (1 - 2 * part));

        /// <summary>A thing in a place of a stage: its own picture, or the sign of its kind.</summary>
        public static void Thing(Easel b, int category, int itemId, Rect at, float alpha = 1, float grow = 1, float turn = 0)
        {
            // The web client lays its pictures of 125 into the place and never makes them larger.
            float side = Mathf.Min(125, at.width, at.height) * grow;
            at = Grown(at, grow);
            string icon = Icon(category, itemId);
            if (icon == null && b.Thing(category, itemId, at.x, at.y, at.width, at.height, alpha, side, turn)) return;
            var inside = Less(at, 0.18f);
            if (icon != null || category == 24) { b.Fit(b.from.Art(icon ?? "limitedGacha_01"), inside.x, inside.y, inside.width, inside.height, 99, alpha); return; }
            float wide = Mathf.Min(at.width, at.height * 64 / 48) * 0.46f, high = wide * 0.75f;
            b.Draw(Sign(category), at.center.x - wide / 2, at.center.y - high / 2, wide, high, null, alpha * 0.85f, 0xffffff, turn);
        }
        public static void Thing(Easel b, LotteryItem item, Rect at, float alpha = 1, float grow = 1, float turn = 0) => Thing(b, item.category, item.itemId, at, alpha, grow, turn);

        /// <summary>The same in a window of the original: at most `most` times its size of 125.</summary>
        public static void InWindow(Easel b, int category, int itemId, Rect at, float most = 2)
        {
            string icon = Icon(category, itemId);
            float side = Mathf.Min(at.width, at.height, 125 * most);
            if (icon == null && b.Thing(category, itemId, at.x, at.y, at.width, at.height, 1, side)) return;
            if (icon != null || category == 24) { b.Fit(b.from.Art(icon ?? "limitedGacha_01"), at.x, at.y, at.width, at.height, most); return; }
            float wide = Mathf.Min(at.width, at.height * 64 / 48, 64 * most), high = wide * 0.75f;
            b.Draw(Sign(category), at.center.x - wide / 2, at.center.y - high / 2, wide, high, null, 1, 0x404b5f);
        }

        // ---- how things move in a browser

        /// <summary>cubic-bezier(x1, y1, x2, y2) at the part `t` of the time.</summary>
        static float Curve(float t, float x1, float y1, float x2, float y2)
        {
            static float At(float s, float a, float b) => 3 * a * s * (1 - s) * (1 - s) + 3 * b * s * s * (1 - s) + s * s * s;
            float low = 0, high = 1;
            for (int i = 0; i < 16; i++) { float middle = (low + high) / 2; if (At(middle, x1, x2) < t) low = middle; else high = middle; }
            return At((low + high) / 2, y1, y2);
        }
        public static float Out(float t) => t <= 0 ? 0 : t >= 1 ? 1 : Curve(t, 0, 0, 0.58f, 1);
        public static float Ease(float t) => t <= 0 ? 0 : t >= 1 ? 1 : Curve(t, 0.25f, 0.1f, 0.25f, 1);
    }
}
