using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>What the quests show beside their words (tools/city.py): the marks and the signs of a result lie in the game, the people of the talks come when somebody is talked to.</summary>
    static class CityArt
    {
#pragma warning disable 0649
        sealed class Book { public Cover[] covers; public ArtNode[] timer; }
#pragma warning restore 0649
        static Book book;
        static PackData pack;
        static readonly Dictionary<string, Texture2D> pictures = new();
        static AudioClip[] sounds;

        static Book Data
        {
            get
            {
                if (book != null) return book;
                book = JsonConvert.DeserializeObject<Book>(KartBase.Art.Load<TextAsset>("city/city").text);
                foreach (var cover in book.covers) { cover.home = "city"; RaceArt.Learn(cover); }
                foreach (string name in new[] { "panel0", "panel1" }) RaceArt.Learn("city-" + name, KartBase.Art.Load<Texture2D>("city/" + name));
                return book;
            }
        }

        /// <summary>A golden !, ? or ★ that stands on a point, `size` as its letter's (city-quest-markers.ts paintMark).</summary>
        public static void Sign(Sheet on, char sign, float x, float foot, float size, float alpha = 1) =>
            on.Draw(Mark(sign), x - size, foot - size * 1.4f, size * 2, size * 2, null, alpha);
        public static Texture2D Mark(char sign) => KartBase.Art.Load<Texture2D>(sign switch { '!' => "city/offer", '?' => "city/target", _ => "city/stop" });

        /// <summary>The clock of a mission, red in its last ten seconds (missionTimer.bml), on the stage of 1600 x 900.</summary>
        public static void Clock(Sheet on, double left, float dx, float dy)
        {
            int total = (int)Math.Floor(Math.Max(0, left) / 10);
            string[] digits = { Math.Min(99, total / 6000).ToString("00"), (total / 100 % 60).ToString("00"), (total % 100).ToString("00") };
            var nodes = Data.timer;
            int shown = Array.FindIndex(nodes, node => node.name == (left <= 10000 ? "lefttimered" : "lefttime"));
            foreach (var node in nodes)
            {
                if (node.parent != shown || node.picture == null) continue;
                float x = node.at[0] + dx, y = node.at[1] + dy;
                if (node.characters != null) on.Count("city-" + node.picture, node.characters, digits[node.name == "min" ? 0 : node.name == "sec" ? 1 : 2], x, y);
                else on.Draw("city-" + node.picture, x, y, node.at[2], node.at[3], new Rect(node.part[0], node.part[1], node.part[2] - node.part[0], node.part[3] - node.part[1]));
            }
        }

        /// <summary>The sign 成功 or 失败, to be played by a CoverPlayer.</summary>
        public static string Result(bool good) { _ = Data; return good ? "city-success" : "city-fail"; }

        public static async Awaitable Load(string server)
        {
            if (sounds != null) return;
            pack ??= await Content.Get("items", Content.Item("citystory") ?? throw new InvalidDataException("这个版本还没有卡丁城任务，请把游戏更新到最新版本"), server);
            sounds = await ItemSounds.Open(pack);
        }

        public static void Ring(bool good) { if (sounds != null && sounds[good ? 0 : 1] is { } clip) Mixed.Once("Result", clip); }

        /// <summary>figure-, ground- or mission-; null when there is none.</summary>
        public static Texture2D Picture(string name)
        {
            if (pictures.TryGetValue(name, out var known) && known) return known;
            if (Array.Find(pack.Document.files, file => file.name[..file.name.LastIndexOf('.')] == name) is not { } found) return null;
            var picture = new Texture2D(2, 2, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp };
            picture.LoadImage(pack.Bytes(found.data).ToArray(), true);
            return pictures[name] = picture;
        }

        public static void Drop() { foreach (var picture in pictures.Values) UnityEngine.Object.Destroy(picture); pictures.Clear(); }
    }

    /// <summary>The quests of 卡丁城 (city-quests.ts): who has one, the talk about it, the one under way and what comes of it.</summary>
    sealed class CityQuests
    {
        const string DoneKey = "city.questsDone";
        const double TryAgain = 800;
        /// <summary>How long the sign of a result stands, and when the windows after it come.</summary>
        public const double SignMs = 2400, Afterwards = 2500;

        /// <summary>A page of a talk; people stand at 0 to 15 across the picture.</summary>
        public sealed class Page { public string ground, speaker, text; public (string figure, float x, bool turned)[] cast; }

        static Dictionary<string, CityQuestPerson> people;
        static CityQuestRules rules;
        static CityQuest[] all;
        static ILookup<string, CityQuest> byGiver;
        /// <summary>Drivers who also stand in the talks of 故事模式.</summary>
        static readonly Dictionary<int, string> drivers = new()
            { [1] = "bazzi", [2] = "dao", [3] = "dizini", [4] = "ethi", [5] = "kephi", [6] = "marid", [7] = "mos", [8] = "uni", [9] = "lodumani", [15] = "mobi", [16] = "brodi", [18] = "tutu", [25] = "wenwen" };

        static void Read()
        {
            if (all != null) return;
            var data = CityData.Quests;
            rules = data["rules"].ToObject<CityQuestRules>();
            people = data["npcs"].ToObject<Dictionary<string, CityQuestPerson>>();
            byGiver = (all = data["quests"].ToObject<CityQuest[]>()).ToLookup(quest => quest.giver);
        }
        public static Dictionary<string, CityQuestPerson> People { get { Read(); return people; } }
        public static CityQuestRules Rules { get { Read(); return rules; } }
        public static CityQuest[] All { get { Read(); return all; } }
        static IEnumerable<CityQuest> Of(string person) { Read(); return byGiver[person]; }

        readonly City city;
        readonly HashSet<string> told = new();
        bool busy, gone;
        bool? answer;
        double resultAt = double.NegativeInfinity;

        public CityQuestRun Run { get; private set; }
        /// <summary>Who can be talked to here.</summary>
        public string Nearest { get; private set; }

        // What the open window shows.
        IReadOnlyList<Page> pages;
        int page;
        string last;
        public Page Now => pages[page];
        /// <summary>What the button of the talk says, and that of the cross.</summary>
        public string NextWord => page < pages.Count - 1 ? "下一句" : last;
        public string SkipWord { get; private set; }
        public CityQuest Offered { get; private set; }
        public CityVerdict Verdict { get; private set; }

        /// <summary>The sign of a result that plays now, and since when.</summary>
        public (bool good, double ms)? Result => MultiRace.Now - resultAt is var ms && ms < SignMs ? (good, ms) : null;
        bool good;

        public CityQuests(City city) => this.city = city;

        // ---- windows

        public static bool Has(string window) => window is "talk" or "mission" or "abandon" or "reward" or "failure";

        async Awaitable<bool> Shown(string window)
        {
            answer = null;
            city.Cover(window);
            while (answer == null && city.Window == window && !gone) await Awaitable.NextFrameAsync();
            return answer == true && !gone;
        }

        /// <summary>The button of the open window, or the cross and Escape.</summary>
        public void Answer(bool yes)
        {
            if (yes && city.Window == "talk" && page < pages.Count - 1) { page++; return; }
            answer = yes;
        }

        async Awaitable<bool> Talk(IReadOnlyList<Page> about, string lastWord, string skipWord)
        {
            (pages, page, last, SkipWord) = (about, 0, lastWord, skipWord);
            return await Shown("talk");
        }

        /// <summary>A task that has the windows for its time.</summary>
        async void Do(Func<Awaitable> what, Func<Exception, string> trouble)
        {
            busy = true;
            try { await what(); }
            catch (Exception error) when (!gone) { Debug.LogWarning($"quest: {error}"); city.Notice(trouble(error)); }
            catch (Exception) { }  // the city is left
            finally
            {
                busy = false;
                if (!gone) city.Uncover();
            }
        }

        // ---- the talk

        /// <summary>Somebody here would answer.</summary>
        public bool Talks => Nearest != null && !busy;

        /// <summary>T, or the button on the phone.</summary>
        public void Greet()
        {
            if (Nearest is not { } person || busy || city.Window != null) return;
            if (Run is { } run)
            {
                var quest = run.quest;
                if (person == quest.receiver && run.Ready) Deliver();
                else if (person == quest.giver) Do(Abandon, error => $"放弃失败：{Trouble(error)}");
                else city.Say(person, person == quest.receiver ? $"{quest.item}还没{(quest.type == "collect" ? "收齐" : "找到")}呢，加油！" : $"你还有「{quest.title}」没做完呢，{quest.To.Short}在等你！");
                return;
            }
            if (Next(person) is { } next) { Do(() => Offer(person, next), error => $"任务对话打开失败：{Lobby.Tell(error)}"); return; }
            if (city.Seated || !Of(person).Any()) return;
            city.Say(person, "你得开着车来接我呀！");
            city.Notice("载客任务要坐在驾驶座上才能接。");
        }

        /// <summary>The one that was done the least here; rides only for who drives.</summary>
        CityQuest Next(string person)
        {
            var done = Done();
            return Of(person).Where(quest => city.Seated || quest.type != "passenger").OrderBy(quest => done.GetValueOrDefault(quest.id)).FirstOrDefault();
        }

        static Dictionary<string, int> Done()
        {
            try { return JsonConvert.DeserializeObject<Dictionary<string, int>>(PlayerPrefs.GetString(DoneKey)) ?? new(); }
            catch (JsonException) { return new(); }
        }

        async Awaitable Offer(string person, CityQuest quest)
        {
            await CityArt.Load(city.Address);
            if (gone) return;
            var from = quest.From;
            string me = drivers.GetValueOrDefault(city.Character);
            Page Of(string who, string text) => new()
            {
                ground = from.background, speaker = who == "me" ? city.Name : from.Short, text = text,
                cast = who == "me" && me != null ? new[] { (from.sprite, 4.5f, false), (me, 11f, true) } : new[] { (from.sprite, 4.5f, false) },
            };
            var talk = quest.offer.Select(line => Of(line.who, line.text));
            if (told.Add(person)) talk = talk.Prepend(Of("npc", from.story));
            if (!await Talk(talk.ToArray(), "查看委托", "不了，下次吧")) return;
            Offered = quest;
            if (!await Shown("mission")) return;
            try
            {
                var reply = await city.Link.Ask("city-quest-accept", new JObject { ["quest"] = quest.id });
                if (gone) return;
                Run = new CityQuestRun { quest = quest, deadline = (double)reply["deadline"] };
                Take(Run, reply);
                if (quest.type != "passenger") city.Say(quest.giver, "拜托你啦，路上小心！");
                city.Notice(quest.Accepted);
            }
            catch (LobbyException refused) { city.Notice($"接任务失败：{Trouble(refused)}"); }
        }

        static void Take(CityQuestRun run, JObject from)
        {
            run.collisions = (int?)from["collisions"] ?? 0;
            if (from["collected"] is JArray collected) run.collected = collected.Select(one => (bool)one).ToArray();
            run.found = (bool?)from["found"] ?? run.found;
            run.signal = (double?)from["signal"] ?? run.signal;
            run.satisfaction = (double?)from["satisfaction"] ?? run.satisfaction;
        }

        async Awaitable Abandon()
        {
            var run = Run;
            if (!await Shown("abandon") || Run != run) return;
            await city.Link.Ask("city-quest-abandon");
            if (gone) return;
            Run = null;
            city.Notice($"已放弃任务「{run.quest.title}」。");
        }

        // ---- the end of it

        async void Deliver()
        {
            var run = Run;
            if (run.delivering) return;
            (run.delivering, run.triedAt) = (true, MultiRace.Now);
            CityQuest.Pay pay;
            try
            {
                pay = (await city.Link.Ask("city-quest-deliver")).ToObject<CityQuest.Pay>();
                if (gone || Run != run) return;
            }
            catch (LobbyException refused)
            {
                run.delivering = false;
                // What the node knows of the way may be a moment old: the next try will do.
                if (!gone && refused.Message != "TOO_FAR") city.Notice($"交付失败：{Trouble(refused)}");
                return;
            }
            var quest = run.quest;
            Run = null;
            var done = Done();
            done[quest.id] = done.GetValueOrDefault(quest.id) + 1;
            PlayerPrefs.SetString(DoneKey, JsonConvert.SerializeObject(done));
            if (quest.type != "passenger") city.Say(quest.receiver, quest.thanks);
            Sign(true);
            if (!await Wait()) return;
            while (busy) { await Awaitable.NextFrameAsync(); if (gone) return; }  // somebody was spoken to meanwhile
            Do(async () =>
            {
                await CityArt.Load(city.Address);
                var who = quest.type == "passenger" ? quest.From : quest.To;
                await Talk(new[] { new Page { ground = who.background, speaker = who.Short, text = quest.thanks, cast = new[] { (who.sprite, 7.5f, false) } } }, "领取报酬", "领取报酬");
                if (gone) return;
                Verdict = quest.Success(pay);
                await Shown("reward");
            }, _ => $"「{quest.title}」完成！获得 金币 {pay.lucci}、经验 {pay.exp}。");
        }

        async void Sign(bool well)
        {
            try { await CityArt.Load(city.Address); }
            catch (Exception missing) when (missing is IOException or InvalidDataException or UnauthorizedAccessException) { Debug.LogWarning($"quest: {missing.Message}"); }
            if (gone) return;
            (good, resultAt) = (well, MultiRace.Now);
            CityArt.Ring(well);
        }

        async Awaitable<bool> Wait()
        {
            await Awaitable.WaitForSecondsAsync((float)Afterwards / 1000);
            return !gone;
        }

        async void Failed(CityQuest quest, string reason, int collisions)
        {
            if (Run?.quest == quest) Run = null;
            Sign(false);
            city.Notice($"任务失败：{CityQuest.Failure(quest, reason)}");
            if (!await Wait() || busy) return;
            Do(async () => { Verdict = CityQuest.Failed(quest, reason, collisions); await Shown("failure"); }, error => error.Message);
        }

        // ---- news

        public void Heard(string type, JObject of)
        {
            string id = (string)of["quest"];
            if (type == "city-quest-failed") Failed(Array.Find(All, one => one.id == id), (string)of["reason"], (int?)of["collisions"] ?? 0);
            else if (type == "city-quest-progress" && Run is { } run && run.quest.id == id) Progressed(run, of);
        }

        void Progressed(CityQuestRun run, JObject of)
        {
            var quest = run.quest;
            var (hits, got, mood, had, found) = (run.collisions, run.Got, run.satisfaction, run.collected, run.found);
            Take(run, of);
            bool hit = run.collisions > hits;
            if (hit && quest.kind == "collision")
            {
                int left = quest.maxCollisions - run.collisions;
                city.Notice(left > 0 ? $"小心！碰撞 {run.collisions}/{quest.maxCollisions} 次，再撞 {left + 1} 次{(quest.type == "passenger" ? quest.item : "货物")}就受不了了。" : $"碰撞已经 {run.collisions}/{quest.maxCollisions} 次，不能再撞了！");
            }
            if (quest.type == "passenger" && of["satisfaction"] != null && mood is { } before && run.satisfaction is { } now)
            {
                // For a hit, and whenever the mood falls below another fifth.
                if (hit && quest.kind != "collision") city.Notice($"{quest.item}：哎哟！慢点开～（满意度 {now:0.##}%）");
                else if (Math.Floor(now / 20) < Math.Floor(before / 20)) city.Notice($"{quest.item}：开太快啦，我有点怕……（满意度 {now:0.##}%）");
            }
            if (quest.type == "collect" && run.Got > got)
            {
                int stop = Array.FindIndex(run.collected, one => one);
                for (int i = 0; i < run.collected.Length; i++) if (run.collected[i] && (had == null || i >= had.Length || !had[i])) { stop = i; break; }
                city.Notice(run.Got >= run.collected.Length ? $"收齐了！把{quest.item}交给{quest.To.name}。" : $"拿到了「{(stop < quest.stops.Length ? quest.stops[stop].name : quest.item)}」（{run.Got}/{run.collected.Length}）。");
            }
            if (quest.type == "search" && run.found == true && found != true) city.Notice($"找到{quest.item}了！把它交给{quest.To.name}。");
        }

        // ---- each picture

        /// <summary>What is left of the time of the quest, null without a limit.</summary>
        public double? Left => Run is { quest: { kind: "time" } } run ? Math.Max(0, run.deadline - city.NodeNow) : null;
        /// <summary>The line under the status.</summary>
        public string Line { get; private set; }

        public void Frame(double now)
        {
            Nearest = null;
            var here = city.Here is { } at ? ((double x, double z)?)(at.x, at.z) : null;
            if (here is { } me)
            {
                double best = Rules.talkRadius;
                foreach (var (id, person) in People)
                    if (CityData.Apart(person.x, person.z, me.x, me.z) is var apart && apart <= best) (best, Nearest) = (apart, id);
                if (Run is { delivering: false, Ready: true } run && now - run.triedAt > TryAgain && CityData.Apart(run.quest.To.x, run.quest.To.z, me.x, me.z) <= Rules.arriveRadius) Deliver();
            }
            Line = Run is { } going ? going.quest.Line(going, here, city.Speed, Left ?? 0) : WebUi.Wanted && Talks ? $"T 与{People[Nearest].Short}对话" : null;
        }

        /// <summary>The marks over heads and stops, the picture's own places from the top left; none while a window of the quests is open.</summary>
        public IEnumerable<(char sign, Vector2 at, float size, string person)> Marks(double now)
        {
            if (busy) yield break;
            float bob = Mathf.Sin((float)(now / 320 % (2 * Math.PI))) * 4;
            if (Run is { } run)
                foreach (var mark in run.quest.Marks(run))
                {
                    var feet = mark.person == null ? CityData.World(mark.x, mark.y ?? 10, mark.z) : city.People.Feet(mark.person) ?? CityData.World(mark.x, 10, mark.z);
                    if (city.SeenAt(feet + Vector3.up * (mark.person == null ? 2.2f : 0.8f), 400) is { } seen) yield return (mark.sign, seen.at + Vector2.down * (bob / 900), Large(seen.far), mark.person);
                }
            else
                foreach (string person in People.Keys)
                    if (Of(person).Any() && city.People.Feet(person) is { } feet && city.SeenAt(feet + Vector3.up * 0.8f, 200) is { } seen) yield return ('!', seen.at + Vector2.down * (bob / 900), Large(seen.far), person);
        }

        static float Large(float far) => Mathf.Clamp(900 / Mathf.Max(far, 1), 24, 64);

        public void Dispose() { gone = true; CityArt.Drop(); }

        static string Trouble(Exception error) => error is not LobbyException ? error.Message : error.Message switch
        {
            "TOO_FAR" => "离人物太远了，再靠近一点。",
            "QUEST_ACTIVE" => "你已经有一个任务了。",
            "PASSENGER" => "坐在后座不能接任务。",
            "NOT_DRIVING" => "载客任务要坐在驾驶座上才能接。",
            "SEAT_TAKEN" => "后座已经有人了，载不了乘客。",
            "NOT_COLLECTED" => "还没收集齐。",
            "NOT_FOUND" => "还没找到东西。",
            "CITY_QUESTS_OFF" => "城市任务暂时关闭。",
            "NO_QUEST" => "现在没有任务。",
            "QUEST_FAILED" => "任务已经失败了。",
            _ => Lobby.Tell(error),
        };

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        /// <summary>Takes a quest without a talk, or plays what follows one.</summary>
        internal void DevDo(string what, string id)
        {
            var quest = Array.Find(All, one => one.id == id);
            if (what == "sign") Sign(id == "good");
            else if (what == "take") Do(async () =>
            {
                Run = new CityQuestRun { quest = quest };
                var reply = await city.Link.Ask("city-quest-accept", new JObject { ["quest"] = id });
                Run.deadline = (double)reply["deadline"];
                Take(Run, reply);
                city.Notice(quest.Accepted);
            }, error => { Run = null; return Trouble(error); });
        }
        /// <summary>Everything that is said about every quest, one line each, for tools/city/words.py.</summary>
        internal static string DevWords()
        {
            var lines = new List<string>();
            foreach (var quest in All)
            {
                var run = new CityQuestRun { quest = quest, collisions = 1, collected = quest.stops.Select((_, i) => i == 0).ToArray(), signal = 3, satisfaction = 64 };
                var pay = new CityQuest.Pay { elapsedMs = 61234, collisions = 1, exp = quest.exp, lucci = quest.lucci, walletLucci = 12345, satisfaction = 64, tip = 12, capped = true, levelUps = new[] { new CityQuest.Pay.LevelUp { level = 7, lucci = 500, coupon = 3 } } };
                string Rows(CityVerdict of) => $"{of.heading}|{string.Join(";", of.rows.Select(row => $"{row.label}={row.value}#{row.color:x6}"))}|{of.note}";
                lines.Add(string.Join("\t", quest.id, quest.Kind, quest.Goal, quest.ShortLimit, quest.Reward, quest.Accepted, quest.Line(run, (-600, 0), 91.4, 45678), Rows(quest.Success(pay)),
                    string.Join("|", new[] { "SPEED", "COLLISION", "TIMEOUT", "TELEPORT", "UNHAPPY", "EXITED", "OTHER" }.Select(reason => Rows(CityQuest.Failed(quest, reason, 4)))),
                    string.Join(";", quest.Marks(run).Select(mark => $"{mark.sign}{mark.label}"))));
            }
            return string.Join("\n", lines);
        }
#endif
    }

    /// <summary>An NPC on the back seat of who carries him (city-quest-passenger.ts), in the pose of a driver.</summary>
    sealed class CityRider
    {
        readonly string server;
        RiderView figure;
        Transform holder;
        bool gone;
        public readonly string person;

        public CityRider(string person, string server) { (this.person, this.server) = (person, server); Load(); }

        async void Load()
        {
            var who = CityQuests.People[person];
            try
            {
                var data = await Content.Get("riders", Content.Rider(who.character, 0) ?? Content.Rider(2, 0), server);
                if (gone) return;
                holder = new GameObject($"Passenger {person}").transform;
                figure = new RiderView(new GamePack(data, Content.Dye(who.dye, who.character)), holder, false, false);
            }
            catch (Exception missing) when (missing is IOException or InvalidDataException or UnauthorizedAccessException) { Debug.LogWarning($"passenger {person}: {missing.Message}"); }
        }

        public void Show(KartView on, Vector3 place, float seconds)
        {
            if (figure == null) return;
            var seat = on ? on.Mount : null;
            if (holder.gameObject.activeSelf != (bool)seat) holder.gameObject.SetActive(seat);
            if (!seat) { holder.SetParent(null, false); return; }
            if (holder.parent != seat) holder.SetParent(seat, false);
            (holder.localPosition, holder.localRotation, holder.localScale) = (place, Quaternion.identity, on.Driver ? on.Driver.localScale : Vector3.one);
            figure.Show(new RiderFrame(), seconds);
        }

        public void Dispose() { gone = true; if (holder) UnityEngine.Object.Destroy(holder.gameObject); }
    }

    sealed partial class City
    {
        CityQuests quests;
        readonly Dictionary<int, CityRider> riders = new();

        internal CityQuests Quests => quests;
        /// <summary>The driver one plays.</summary>
        internal int Character => worn.itemIds.GetValueOrDefault(1) is > 0 and var chosen ? chosen : 2;
        /// <summary>In kilometres an hour; nothing on foot.</summary>
        internal double Speed => Seated ? state.velocity.magnitude * 3.6 : 0;
        /// <summary>Where the quest under way leads.</summary>
        internal IEnumerable<CityMark> QuestMarks => quests?.Run is { } run ? run.quest.Marks(run) : Array.Empty<CityMark>();
        internal (double x, double z, double radius, string name)? QuestArea =>
            quests?.Run is { quest: { type: "search", area: { } area } } run && run.found != true ? (area.x, area.z, area.radius, $"寻物范围 · {area.name}") : null;

        /// <summary>Words over somebody at the side of the road.</summary>
        internal void Say(string person, string text) => Said(CityPeople.Label(person), text);

        /// <summary>Where a point of the city is in the picture, from its top left, and how far.</summary>
        internal (Vector2 at, float far)? SeenAt(Vector3 point, float most)
        {
            var eye = game.Camera.transform;
            var way = point - eye.position;
            if (Vector3.Dot(way, eye.forward) <= 0 || way.sqrMagnitude > most * most) return null;
            var at = game.Camera.WorldToViewportPoint(point);
            return (new Vector2(at.x, 1 - at.y), way.magnitude);
        }

        void Carry(float seconds)
        {
            people.away.Clear();
            foreach (var its in vehicles.Values)
            {
                if (its.rider == null || !CityQuests.People.ContainsKey(its.rider)) continue;
                people.away.Add(its.rider);
                if (!riders.TryGetValue(its.id, out var one) || one.person != its.rider) { one?.Dispose(); one = riders[its.id] = new CityRider(its.rider, Address); }
                one.Show(its.driver == 0 ? null : its.driver == Me ? view : fleet.Of(its.driver)?.view, backSeat, seconds);
            }
            foreach (int id in riders.Keys.Where(id => vehicles.GetValueOrDefault(id)?.rider == null).ToArray()) { riders[id].Dispose(); riders.Remove(id); }
        }

        void CloseQuests()
        {
            foreach (var one in riders.Values) one.Dispose();
            quests?.Dispose();
        }
    }
}
