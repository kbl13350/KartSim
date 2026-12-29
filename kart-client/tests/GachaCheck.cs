// Stand-ins for the engine clock, network and page. Run with test_gacha.py.
using System;
using System.Threading.Tasks;
using Newtonsoft.Json;

namespace UnityEngine
{
    static class Time { public static float unscaledTime; }
    static class Mathf
    {
        public static int Clamp(int n, int low, int high) => Math.Max(low, Math.Min(high, n));
        public static float Clamp01(float n) => Math.Max(0, Math.Min(1, n));
        public static float Lerp(float a, float b, float t) => a + (b - a) * t;
    }
}

namespace KartClient
{
    static class LotteryStage { public static void Tested(object play) { } public static float Out(float n) => n; }
    static class GameLanguage { public static string Translate(string text) => text; }
    class Wallet { public long coupon, lucci, koin; }
    class ServerException : Exception { public bool EndsLogin; public string Code; }

    sealed class Server
    {
        public int draws, lists, details, accounts;
        public Task<LotteryResult> response;
        public GachaDetail fresh;
        public Task<LotteryResult> UseGacha(int id, int count) { draws++; return response; }
        public Task<GachaList> Gachas() { lists++; return Task.FromResult(new GachaList { lotteries = new GachaEntry[0] }); }
        public Task<GachaDetail> Gacha(int id) { details++; return Task.FromResult(fresh); }
        public Task Refresh() { accounts++; return Task.CompletedTask; }
        public Task<LotteryItem[]> ClaimDaily(string activity) => throw new Exception();
    }

    sealed class GachaCheck : ILotteryView
    {
        public bool Here { get; set; } = true;
        public bool Asking => false;
        public void Again() { }
        public void Notice(string text, float seconds) { }
        public void Quietly(Func<Task> work) => work().GetAwaiter().GetResult();
        public void Refused(ServerException refused, string before, float seconds) => throw refused;
        public Task<bool> Ask(string title, string words, string yes) => throw new Exception();
        public Task<bool> Packs(LotteryPack[] packs, Action bought) => throw new Exception();
        public Task<int> Dialog(BingoAsk ask) => throw new Exception();

        static void Check(bool good, string why) { if (!good) throw new Exception(why); }
        static LotteryStuff Key() => new() { category = 24, itemId = 862, owned = 500 };
        static GachaDetail Detail() => new()
        {
            activity = new() { open = true }, lottery = new() { itemId = 1241 },
            owned = 500, key = Key()
        };
        static LotteryResult Draw(int n) => new()
        {
            wallet = new(), holdings = new() { ["24:1241"] = 500 - n, ["24:862"] = 500 - n },
            draws = new[] { new LotteryDraw { items = new[] { new LotteryItem { name = "item" + n } } } }
        };

        static void Main()
        {
            var view = new GachaCheck();
            var server = new Server();
            var play = new GachaPlay(server, view, 1241) { current = 1241, detail = Detail(),
                entries = new[] { new GachaEntry { itemId = 1241, owned = 500, key = Key() },
                                  new GachaEntry { itemId = 1242, owned = 12, key = Key() } } };
            var pending = new TaskCompletionSource<LotteryResult>();
            server.response = pending.Task;
            play.Use(1);
            play.Use(10);
            Check(play.busy && server.draws == 1, "second request while busy");
            pending.SetResult(Draw(1));
            for (int i = 2; i <= 300; i++)
            {
                server.response = Task.FromResult(Draw(i));
                play.Use(1);
                Check(!play.busy && play.obtained == i && play.won.Count == Math.Min(i, 60), "history cap or count");
            }
            Check(play.won[0].text == "获得item300！" && play.won[59].text == "获得item241！", "history order");
            Check(play.entries[0].owned == 200 && play.entries[1].key.owned == 200 && play.entries[1].owned == 12, "shared key");

            var duplicate = Draw(300);
            duplicate.draws = Array.Empty<LotteryDraw>();
            duplicate.stopped = new() { code = "ALREADY_OWNED" };
            server.response = Task.FromResult(duplicate);
            play.Use(10);
            Check(play.obtained == 300 && play.last == null && play.detail.owned == 200, "duplicate");

            play.detail.mileage = new() { points = 499 };
            var partial = JsonConvert.DeserializeObject<LotteryResult>(@"{""draws"":[{""items"":[{""name"":""one""}]}],
                ""prizes"":[{""items"":[{""name"":""bonus""}]}],""stopped"":{""code"":""ALREADY_OWNED""},
                ""wallet"":{},""holdings"":{""24:1241"":199,""24:862"":2},""counters"":{""mileage:1241"":0}}");
            server.response = Task.FromResult(partial);
            play.Use(10);
            Check(play.obtained == 302 && play.won[0].marked && play.last?.item.name == "bonus", "partial draw with prize");
            Check(play.detail.Many == 2 && play.detail.mileage.points == 0, "authoritative holdings and reset");
            Check(server.draws == 302 && server.lists + server.details + server.accounts == 0, "unexpected extra requests");

            void Reload(LotteryResult reply)
            {
                int lists = server.lists, details = server.details;
                server.fresh = Detail();
                server.response = Task.FromResult(reply);
                play.Use(1);
                Check(play.detail == server.fresh && server.details == details + 1 && server.lists == lists + 1, "missing reload");
            }
            Reload(Draw(302)); // mileage omitted
            var missing = Draw(303);
            missing.holdings.Remove("24:862");
            Reload(missing);
            Reload(new LotteryResult { holdings = null });
            Check(server.accounts == 1, "missing wallet");
            var box = Draw(304);
            box.draws[0].items[0].category = 24;
            Reload(box);
            play.detail.limited = new[] { new GachaDetail.Stock() };
            Reload(Draw(305));
            Reload(Draw(500)); // depleted
            server.fresh = Detail();
            server.fresh.windows = new[] { new GachaDetail.Span { until = 1000 } };
            play.Look(1241);
            UnityEngine.Time.unscaledTime = 2;
            Reload(Draw(306));
            int reads = server.details;
            play.Tick();
            Check(server.details == reads, "expired window caused another reload");
        }
    }
}
