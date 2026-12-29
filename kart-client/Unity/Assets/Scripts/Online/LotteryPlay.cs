using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>What a lottery asks of the page that shows it, on the desktop and on the phone.</summary>
    interface ILotteryView
    {
        /// <summary>The page is still there.</summary>
        bool Here { get; }
        /// <summary>A window is open over it, or is being opened.</summary>
        bool Asking { get; }
        /// <summary>Something is to be drawn anew.</summary>
        void Again();
        void Notice(string text, float seconds = 3.2f);
        void Refused(ServerException refused, string before = "", float seconds = 3.2f);
        Awaitable<bool> Ask(string title, string words, string yes = "确定");
        /// <summary>兑换; whether something was bought.</summary>
        Awaitable<bool> Packs(LotteryPack[] packs, Action bought = null);
        void Quietly(Func<Awaitable> work);
        /// <summary>One of BINGO's windows: Yes, Change, Nothing, or the number of the board that was chosen.</summary>
        Awaitable<int> Dialog(BingoAsk ask);
    }
    sealed class BingoAsk { public string kind, message, missing, next; public BingoState.Set set; public LotteryItem[] items; }

    /// <summary>寻宝 (treasure-hunt-view.ts): one, ten, or tens until it is stopped, with the light that runs over the board meanwhile.</summary>
    sealed class HuntPlay
    {
        const string SkipKey = "treasureHunt.skipAnimation";
        const float Spinning = 1.4f, Pause = 1.6f;
        const int MostDoubles = 20;
        public const int Slots = 10;

        /// <summary>What was found, over the board.</summary>
        public sealed class Found { public string kind; public LotteryDraw[] draws; public float since = Time.unscaledTime; }

        readonly Server server;
        readonly ILotteryView view;
        bool stopping;
        public HuntBoard state;
        public bool busy, auto;
        /// <summary>Why the board could not be read.</summary>
        public string failed;
        public Found found;
        public readonly (bool on, float since)[] lights = new (bool, float)[Slots];
        public bool Skip { get; private set; } = PlayerPrefs.GetInt(SkipKey) == 1;

        public HuntPlay(Server server, ILotteryView view) { (this.server, this.view) = (server, view); LotteryStage.Tested(this); }
        public void Leave() => (stopping, found) = (true, null);
        public void Stop() { stopping = true; view.Again(); }
        public void Dismiss() { found = null; view.Again(); }
        public void TurnSkip() { Skip = !Skip; PlayerPrefs.SetInt(SkipKey, Skip ? 1 : 0); view.Again(); }

        public async Awaitable Load()
        {
            failed = null;
            view.Again();
            try
            {
                var read = await server.TreasureHunt();
                if (read.daily.available)
                {
                    try
                    {
                        var given = await server.ClaimDaily("treasureHunt");
                        view.Notice($"今日免费寻宝道具已发放：{LotteryWords.List(given)}");
                        read = await server.TreasureHunt();
                    }
                    catch (ServerException refused) when (!refused.EndsLogin) { view.Refused(refused); }
                }
                Show(read);
            }
            catch (ServerException refused) { failed = "寻宝读取失败：" + LotteryWords.Refusal(refused); view.Refused(refused, "寻宝读取失败：", 6); }
        }

        void Show(HuntBoard read) { if (!view.Here) return; state = read; view.Again(); }

        async Awaitable Reload()
        {
            try { Show(await server.TreasureHunt()); }
            catch (ServerException refused) { view.Refused(refused); }
        }

        /// <summary>Everything is there for one draw, or it is asked whether the packs shall be opened.</summary>
        async Awaitable<bool> Ready()
        {
            if (state == null) return false;
            if (!state.activity.open) { view.Notice(LotteryWords.Refusal("LOTTERY_CLOSED")); return false; }
            var missing = state.Magnifiers < 1 ? state.materials.material : state.materials.other.owned < 1 ? state.materials.other : null;
            if (missing == null) return true;
            if (await view.Ask("提示", $"{missing.name}持有数量不足。\n要打开兑换吗？", "兑换") && await view.Packs(state.packs)) await Reload();
            return false;
        }

        public async void OpenPacks()
        {
            if (state == null || busy || auto || view.Asking) return;
            if (await view.Packs(state.packs)) await Reload();
        }

        void Light(int which)
        {
            float now = Time.unscaledTime;
            for (int i = 0; i < Slots; i++) if (lights[i].on != (i == which)) lights[i] = (i == which, now);
            view.Again();
        }

        async Awaitable Spin(Func<bool> failed)
        {
            if (Skip) return;
            float started = Time.unscaledTime;
            for (int at = 0; Time.unscaledTime - started < Spinning && !Skip && !stopping && !failed() && view.Here;)
            {
                Light(at % Slots);
                at += 1 + UnityEngine.Random.Range(0, 3);
                await Awaitable.WaitForSecondsAsync(0.07f + (Time.unscaledTime - started) / 12 - Time.unscaledDeltaTime / 2);  // or it takes half a picture too long
            }
            if (view.Here) Light(-1);
        }

        void Apply(LotteryResult result)
        {
            foreach (var stuff in new[] { state.materials.material, state.materials.other, state.materials.eventMaterial }) if (stuff != null && result.holdings.TryGetValue(stuff.Key, out int left)) stuff.owned = left;
            if (result.slots != null) state.slots = result.slots;
            view.Again();
            view.Quietly(server.Refresh);
        }

        public async Awaitable<LotteryResult> Hunt(int count, bool more = false)
        {
            if (busy || auto && !more || !view.Here || view.Asking) return null;
            if (!more) stopping = false;
            busy = true;
            view.Again();
            try
            {
                if (!await Ready() || !view.Here || more && stopping) return null;
                LotteryResult result = null;
                ServerException refusal = null;
                async Awaitable Request() { try { result = await server.Hunt(count); } catch (ServerException refused) { refusal = refused; } }
                var asked = Request();
                await Spin(() => refusal != null);
                await asked;
                if (refusal != null) throw refusal;
                if (!view.Here) return result;
                Apply(result);
                if (result.draws.Length > 0) await Shown(result, count, more);
                if (LotteryWords.Stopped(result) is { } why) view.Notice(why);
                return result;
            }
            catch (ServerException refused) { view.Refused(refused); return null; }
            finally { busy = false; view.Again(); }
        }

        /// <summary>Tens until it is stopped, something runs out or is in the way.</summary>
        public async void HuntOn()
        {
            if (busy || auto) return;
            (auto, stopping) = (true, false);
            view.Again();
            for (int doubles = 0; ;)
            {
                var result = await Hunt(10, true);
                if (result == null || stopping || !view.Here) break;
                if (result.stopped?.code == "ALREADY_OWNED")
                {
                    doubles = result.draws.Length > 0 ? 0 : doubles + 1;
                    if (doubles >= MostDoubles) { view.Notice($"连续{MostDoubles}次未获得新道具，连抽已暂停。未成功的次数不消耗道具。", 6); break; }
                }
                else
                {
                    doubles = 0;
                    if (result.stopped != null || result.draws.Length < 10) break;
                }
                await Awaitable.WaitForSecondsAsync(Pause);
                if (stopping || !view.Here) break;
            }
            // What the last ones brought stays until it is clicked away.
            auto = false;
            view.Again();
        }

        async Awaitable Shown(LotteryResult result, int count, bool more)
        {
            var sure = more ? null : result.draws.FirstOrDefault(draw => draw.pity);
            var mine = found = new Found { kind = sure != null ? "fixedReward" : count == 1 ? "singleReward" : "multiReward", draws = sure != null ? new[] { sure } : count == 1 ? result.draws[..1] : result.draws };
            view.Again();
            while (!more && view.Here && found == mine) await Awaitable.NextFrameAsync();
        }

        /// <summary>How bright the light on a slot is.</summary>
        public float Shine(int slot)
        {
            var (on, since) = lights[slot];
            float part = LotteryStage.Ease((Time.unscaledTime - since) / 0.12f);
            return on ? part : since > 0 ? 1 - part : 0;
        }
        /// <summary>Something moves on the board or among what was found.</summary>
        public bool Moves => lights.Any(light => Time.unscaledTime - light.since < 0.2f) || found != null && (found.kind == "fixedReward" || Time.unscaledTime - found.since < 1.1f);
        /// <summary>How far one of the things that were found has come up.</summary>
        public float Pop(float after, float length) => Skip || found == null ? 1 : LotteryStage.Out((Time.unscaledTime - found.since - after) / length);
    }

    /// <summary>精品道具场 (gacha-view.ts): one lottery at a time.</summary>
    sealed class GachaPlay
    {
        const int Kept = 60;
        public const float Popping = 0.45f;

        readonly Server server;
        readonly ILotteryView view;
        readonly int wanted;
        int revision;
        float reload = float.PositiveInfinity;
        public GachaEntry[] entries = { };
        public GachaDetail detail;
        public int current, obtained;
        public bool busy, drawn;
        /// <summary>Why nothing could be read.</summary>
        public string failed;
        /// <summary>What was won here, the latest first.</summary>
        public readonly List<(string text, bool marked)> won = new();
        /// <summary>What was drawn last, in the middle.</summary>
        public (LotteryItem item, string got, string sure, float since)? last;
        /// <summary>Another lottery is shown than before.</summary>
        public Action turned;

        public GachaPlay(Server server, ILotteryView view, int wanted) { (this.server, this.view, this.wanted) = (server, view, wanted); LotteryStage.Tested(this); }
        public GachaDetail.Stock First => detail?.limited.FirstOrDefault();
        /// <summary>The prize that comes next for certain.</summary>
        public GachaDetail.Prize Next => detail?.mileage is not { } mileage ? null : mileage.prizes.FirstOrDefault(prize => prize.points > mileage.points) ?? mileage.prizes.LastOrDefault();

        public async Awaitable Load()
        {
            failed = null;
            view.Again();
            try
            {
                var list = await server.Gachas();
                if (list.daily.available)
                {
                    try
                    {
                        var given = await server.ClaimDaily("gacha");
                        view.Notice($"今日免费扭蛋道具已发放：{LotteryWords.List(given)}");
                        list = await server.Gachas();
                    }
                    catch (ServerException refused) when (!refused.EndsLogin) { view.Refused(refused); }
                }
                if (!view.Here) return;
                entries = list.lotteries;
                var first = entries.FirstOrDefault(one => one.itemId == wanted) ?? entries.FirstOrDefault();
                if (first == null) view.Notice(failed = "暂时没有可以使用的扭蛋。", 6); else Look(first.itemId);
            }
            catch (ServerException refused) { failed = "精品道具场读取失败：" + LotteryWords.Refusal(refused); view.Refused(refused, "精品道具场读取失败：", 6); }
        }

        /// <summary>Its prizes change at some hours: then they are read again.</summary>
        public void Tick() { if (Time.unscaledTime > reload && !busy && current != 0) Look(current); }

        public void Look(int itemId) => view.Quietly(() => Read(itemId));

        async Awaitable Read(int itemId)
        {
            reload = float.PositiveInfinity;
            int mine = ++revision;
            current = itemId;
            try
            {
                var read = await server.Gacha(itemId);
                if (view.Here && mine == revision) Render(read);
            }
            catch (ServerException refused)
            {
                if (!view.Here || mine != revision) return;
                if (detail == null) failed = "精品道具场读取失败：" + LotteryWords.Refusal(refused);
                view.Refused(refused);
                current = detail?.lottery.itemId ?? 0;
            }
        }

        void Render(GachaDetail read)
        {
            if (detail?.lottery.itemId != read.lottery.itemId) turned?.Invoke();
            (detail, last) = (read, null);
            reload = read.Next is { } next ? Time.unscaledTime + (next - read.serverTime + 200) / 1000f : float.PositiveInfinity;
            view.Again();
        }

        public void Turn(int by)
        {
            if (busy || entries.Length < 2) return;
            Look(entries[(Array.FindIndex(entries, one => one.itemId == current) + by + entries.Length) % entries.Length].itemId);
        }

        public async void OpenPacks() { if (detail != null && !busy && !view.Asking) await Shop(); }

        async Awaitable Shop()
        {
            if (!await view.Packs(detail.packs) || !view.Here || current == 0) return;
            try { entries = (await server.Gachas()).lotteries; } catch (ServerException) { }
            await Read(current);
        }

        public async void Use(int count)
        {
            if (detail == null || current != detail.lottery.itemId || busy || view.Asking) return;
            if (!detail.activity.open) { view.Notice(LotteryWords.Refusal("LOTTERY_CLOSED")); return; }
            string missing = detail.owned < 1 ? detail.lottery.name : detail.key is { owned: < 1 } key ? key.name : null;
            if (missing != null)
            {
                string words = $"{missing}持有数量不足，无法使用。";
                if (detail.packs.Length == 0) view.Notice(words);
                else if (await view.Ask("提示", words + "\n要打开兑换吗？", "兑换")) await Shop();
                return;
            }
            revision++;
            busy = true;
            view.Again();
            try
            {
                int itemId = detail.lottery.itemId;
                var result = await server.UseGacha(itemId, count);
                if (!view.Here) return;
                Got(result);
                // Drawn already applied the server's wallet. A late account read could
                // otherwise overwrite the balance from the next draw.
                if (result.wallet == null) view.Quietly(server.Refresh);
                if (LotteryWords.Stopped(result) is { } why) view.Notice(why);
                if (!ApplyDraw(result))
                {
                    try { entries = (await server.Gachas()).lotteries; } catch (ServerException) { }
                    if (!view.Here || current != itemId) return;
                    var fresh = await server.Gacha(itemId);
                    if (!view.Here || current != itemId) return;
                    Render(fresh);
                }
                Showing(result);
            }
            catch (ServerException refused) { view.Refused(refused); }
            finally { busy = false; view.Again(); }
        }

        // The receipt includes the final quantities, even for a partial ten or a duplicate.
        // Only the list endpoint knows which depleted or newly won boxes to show and in
        // what order. Limited stock and changes of prize pool also require a fresh read.
        bool ApplyDraw(LotteryResult result)
        {
            if (detail.limited.Length != 0 || Time.unscaledTime >= reload || result.holdings == null ||
                !result.holdings.TryGetValue($"24:{current}", out int owned) || owned <= 0 ||
                result.Got.Any(item => item.category == 24)) return false;
            int keys = 0, points = 0;
            if (detail.key != null && !result.holdings.TryGetValue(detail.key.Key, out keys)) return false;
            if (detail.mileage != null && (result.counters == null || !result.counters.TryGetValue($"mileage:{current}", out points))) return false;

            foreach (var entry in entries)
                if (result.holdings.TryGetValue($"24:{entry.itemId}", out int left) && (entry.owned > 0) != (left > 0)) return false;

            detail.owned = owned;
            if (detail.key != null) detail.key.owned = keys;
            if (detail.mileage != null) detail.mileage.points = points;
            foreach (var entry in entries)
            {
                if (result.holdings.TryGetValue($"24:{entry.itemId}", out int left)) entry.owned = left;
                if (entry.key != null && result.holdings.TryGetValue(entry.key.Key, out int amount)) entry.key.owned = amount;
            }
            last = null;
            return true;
        }

        /// <summary>Writes down what was won and tells of the best.</summary>
        void Got(LotteryResult result)
        {
            foreach (var draw in result.draws) foreach (var item in draw.items) won.Insert(0, ($"获得{LotteryWords.Line(item)}！", draw.notice));
            foreach (var item in result.prizes.SelectMany(prize => prize.items)) won.Insert(0, ($"保底 {LotteryWords.Line(item)}", true));
            (drawn, obtained) = (true, obtained + result.Got.Count());
            if (won.Count > Kept) won.RemoveRange(Kept, won.Count - Kept);
            if (result.draws.Any(draw => draw.notice)) view.Notice($"恭喜你！获得了精品道具：{LotteryWords.Lines(result.draws.Where(draw => draw.notice).SelectMany(draw => draw.items))}");
            if (result.prizes.Length > 0) view.Notice($"保底奖励：{LotteryWords.Lines(result.prizes.SelectMany(prize => prize.items))}");
            view.Again();
        }

        void Showing(LotteryResult result)
        {
            if (result.Got.LastOrDefault() is not { } item) return;
            last = (item, $"获得{(result.draws.Length > 1 ? LotteryWords.Line(item) : LotteryWords.Lines(result.draws.FirstOrDefault()?.items ?? new[] { item }))}！",
                result.prizes.Length > 0 ? LotteryWords.Tinted(PrizeConfirmed, LotteryWords.Lines(result.prizes.SelectMany(prize => prize.items))) : null, Time.unscaledTime);
            view.Again();
        }
        const string PrizeConfirmed = "必得[color:255 255 87 21]%s[/color]";

        /// <summary>It comes up turning, a little too large, and settles: how much is seen of it, how large it is and how far it is turned.</summary>
        public (float alpha, float grow, float turn) Pop
        {
            get
            {
                float time = Mathf.Clamp01((Time.unscaledTime - (last?.since ?? 0)) / Popping), rise = LotteryStage.Out(time / 0.7f), fall = LotteryStage.Out((time - 0.7f) / 0.3f);
                return (rise, time < 0.7f ? Mathf.Lerp(0.2f, 1.08f, rise) : Mathf.Lerp(1.08f, 1, fall), -12 * (1 - rise));
            }
        }
    }

    /// <summary>BINGO2 (bingo-view.ts): gems draw numbers for a board of 25; every full line, the full board and enough points give something.</summary>
    sealed class BingoPlay
    {
        public const int Yes = -1, Change = -2, Nothing = 0;
        const float Ringing = 0.75f;

        readonly Server server;
        readonly ILotteryView view;
        bool first = true, cut;
        string warned;
        public BingoState state;
        public string failed;
        public bool busy, running;
        /// <summary>The rings around the number that was drawn: where it is on the board, or -1.</summary>
        public (int cell, float since)? rings;

        public BingoPlay(Server server, ILotteryView view) { (this.server, this.view) = (server, view); LotteryStage.Tested(this); }
        public void Leave() => (running, cut) = (false, true);
        /// <summary>The gem that is used next.</summary>
        public LotteryStuff Gem => state == null ? null : state.materials.special.owned > 0 ? state.materials.special : state.materials.regular;
        bool Locked => busy || view.Asking;
        public bool CanDraw => !Locked && state is { activity: { open: true }, board: { complete: false }, canClaimMileage: false } && (Gem.owned > 0 && state.materials.key.owned > 0 || state.packs.Length > 0);
        public bool CanRetry => state == null && !Locked;
        public bool CanChange => !Locked && state is { activity: { open: true }, canSelect: true };
        public bool CanClaim => !Locked && state is { activity: { open: true } } && (state.board.complete || state.canClaimMileage);
        public bool CanTell => !Locked && state != null;
        /// <summary>What is said over the board.</summary>
        public string Told => state == null ? failed ?? "正在读取BINGO面板…" : state.activity.open ? "不能再获得的道具将变更为其他道具。" : "活动当前未开放";

        public async void Load()
        {
            if (busy || !view.Here) return;
            busy = true;
            view.Again();
            try
            {
                var read = await server.Bingo();
                if (!view.Here) return;
                Show(read);
                if (read.activity.open && read.daily.available)
                {
                    var given = await server.ClaimDaily("bingo");
                    if (!view.Here) return;
                    read = await server.Bingo();
                    if (!view.Here) return;
                    Show(read);
                    view.Quietly(server.Refresh);
                    view.Notice($"已领取免费道具：{LotteryWords.Lines(given)}");
                }
                if (first && read.activity.open && read.board.round == 1 && read.board.lastNumber == null)
                {
                    first = false;
                    await view.Dialog(new BingoAsk { kind = "start" });
                }
            }
            catch (ServerException refused)
            {
                if (state != null) await Recover(refused);
                else if (refused.EndsLogin) view.Refused(refused);
                else failed = $"BINGO读取失败：{LotteryWords.Refusal(refused)}";
            }
            finally { busy = false; view.Again(); }
        }

        void Show(BingoState read) { (state, failed) = (read, null); view.Again(); }

        /// <summary>What was asked for may have been done although no answer came: the board is read again.</summary>
        async Awaitable Recover(ServerException refused)
        {
            if (!view.Here) return;
            if (!refused.EndsLogin)
                try { var read = await server.Bingo(); if (view.Here) Show(read); }
                catch (ServerException) { (state, failed) = (null, $"BINGO读取失败：{LotteryWords.Refusal(refused)}"); }
            if (!view.Here) return;
            view.Quietly(server.Refresh);
            view.Refused(refused);
        }

        public void Stop() { (running, cut) = (false, true); view.Again(); }

        async Awaitable Ring(LotteryResult result)
        {
            if (result.draws.FirstOrDefault()?.bingo is not { } ball || !view.Here) return;
            cut = false;
            float since = Time.unscaledTime;
            rings = (ball.duplicate ? -1 : result.bingo.board.cells.FirstOrDefault(cell => cell.number == ball.number)?.index ?? -1, since);
            view.Again();
            while (view.Here && !cut && Time.unscaledTime - since < Ringing) await Awaitable.NextFrameAsync();
            rings = null;
            view.Again();
        }

        async Awaitable Apply(LotteryResult result, string mode = null)
        {
            if (!view.Here) return;
            var chosen = state?.Chosen;
            Show(result.bingo);
            view.Quietly(server.Refresh);
            await Ring(result);
            if (!view.Here) return;
            var items = result.draws.SelectMany(draw => draw.items).ToArray();
            if (items.Length > 0) view.Notice($"获得：{LotteryWords.Lines(items)}");
            var lines = result.draws.SelectMany(draw => draw.bingo?.lines ?? Array.Empty<int>()).ToArray();
            for (int i = 0; i < result.prizes.Length && view.Here; i++)
            {
                var got = result.prizes[i].items;
                if (got.Length == 0) continue;
                var expected = mode != null ? chosen?.rewards : i < lines.Length ? result.bingo.board.lines.FirstOrDefault(line => line.index == lines[i])?.rewards : null;
                bool replaced = expected != null && !expected.Any(item => got.Any(one => one.Key == item.Key));
                await view.Dialog(new BingoAsk { kind = mode == "mileage" ? "mileage" : "reward", items = got, message = mode != null ? replaced ? "bingoCompleteReplaceRewardText" : "bingoCompleteRewardText" : replaced ? "replaceRewardText" : "rewardText" });
            }
            if (LotteryWords.Stopped(result) is { } why) view.Notice(why);
        }

        public async void Take(int count)
        {
            if (state is not { activity: { open: true }, board: { complete: false }, canClaimMileage: false } start || Locked || !view.Here) return;
            LotteryStuff gem = Gem, key = start.materials.key;
            if (gem.owned < 1 || key.owned < 1) { OpenPacks(); return; }
            string round = $"{start.eventId}:{start.setId}:{start.board.round}";
            busy = true;
            view.Again();
            bool change = false;
            try
            {
                if (start.canSelect && warned != round)
                {
                    int answer = await view.Dialog(new BingoAsk { kind = "warning" });
                    if (answer != Yes) { change = answer == Change; return; }
                    warned = round;
                }
                if (!view.Here) return;
                int uses = Mathf.Min(count, gem.owned, key.owned);
                if (count == 10)
                {
                    if (!await view.Ask("连续抽取", $"本次最多抽取 {uses} 次，消耗最多 {uses} 个「{gem.name}」和 {uses} 个「{key.name}」。完成面板或达到积分上限时立即停止。")) return;
                    running = true;
                    view.Again();
                }
                else if (gem == start.materials.regular && start.materials.special.owned == 0 && await view.Dialog(new BingoAsk { kind = "alert", missing = start.materials.special.name, next = gem.name }) != Yes) return;
                // One at a time, so that what is left stays when it is stopped.
                for (int i = 0; i < uses && view.Here && (count == 1 || running); i++)
                {
                    var result = await server.BingoDraw(gem.itemId, 1);
                    await Apply(result);
                    var after = result.bingo;
                    if (result.stopped != null || result.draws.Length == 0 || after.board.complete || after.canClaimMileage || !after.activity.open || after.materials.key.owned < 1
                        || Gem?.itemId != gem.itemId || Gem.owned < 1 || after.board.round != start.board.round || after.setId != start.setId) break;
                }
            }
            catch (ServerException refused) { await Recover(refused); }
            finally
            {
                busy = false;
                Stop();
                if (change) OpenPicker();
            }
        }

        public async void Claim()
        {
            if (!CanClaim || !view.Here) return;
            busy = true;
            view.Again();
            string mode = state.board.complete ? "board" : "mileage";
            try { await Apply(await server.BingoClaim(mode), mode); }
            catch (ServerException refused) { await Recover(refused); }
            finally { busy = false; view.Again(); }
        }

        public async void OpenPacks()
        {
            if (Locked || !view.Here || state is not { activity: { open: true }, packs: { Length: > 0 } }) return;
            await view.Packs(state.packs, Load);
        }

        public async void OpenPicker()
        {
            if (!CanChange || !view.Here) return;
            int choice = await view.Dialog(new BingoAsk { kind = "choose" });
            if (choice <= 0 || !view.Here || !CanChange || state.sets.FirstOrDefault(one => one.id == choice) is not { } set) return;
            busy = true;
            view.Again();
            try
            {
                if (await view.Dialog(new BingoAsk { kind = "select", set = set }) != Yes || !view.Here) return;
                var next = (await server.BingoSelect(choice)).bingo;
                warned = $"{next.eventId}:{next.setId}:{next.board.round}";
                Show(next);
            }
            catch (ServerException refused) { await Recover(refused); }
            finally { busy = false; view.Again(); }
        }

        public async void Rules() { if (CanTell) await view.Dialog(new BingoAsk { kind = "info" }); }
    }
}
