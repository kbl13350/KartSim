using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>What a race with others has to tell, whatever draws it: who arrived, how it ends, what is said.</summary>
    sealed class RaceNews
    {
        internal static void Register()
        {
            Parts.NewDisplay = () => WebUi.Wanted ? new DesktopRaceDisplay() : new MobileRaceDisplay();
            Parts.NewItemDisplay = () => WebUi.Wanted ? new DesktopItemDisplay() : new MobileItemDisplay();
        }

        public struct Line { public string text; public int color; public float until; public bool phone; }

        IRaceView race;
        readonly HashSet<long> heard = new();
        readonly List<Line> lines = new();
        bool finished, retired, over, sending;

        /// <summary>The banner that began last: winner, finish, retire or raceOver; null when none did.</summary>
        public string Banner { get; private set; }
        public float BannerAt { get; private set; }
        /// <summary>When this player's race ended.</summary>
        public float EndedAt { get; private set; }

        public void Begin(IRaceView race)
        {
            this.race = race;
            heard.Clear(); lines.Clear();
            (Banner, finished, retired, over, sending) = (null, false, false, false, false);
            race.Link.Chat += Hear;
            foreach (var line in race.Race.chat ?? Array.Empty<ChatLine>()) Hear(line);
        }

        public void End()
        {
            if (race != null) race.Link.Chat -= Hear;
            race = null;
        }

        void Hear(ChatLine line)
        {
            if (line.text is null or "" || !heard.Add(line.sequence)) return;
            Tell($"{line.name} : {line.text}", line.playerId == race.Link.PlayerId ? 0xa3ff2a : 0xffffff, line.phone);
        }

        void Tell(string text, int color, bool phone = false)
        {
            lines.Add(new Line { text = text, color = color, until = Time.unscaledTime + 5, phone = phone });
            if (lines.Count > 32) lines.RemoveAt(0);
        }

        /// <summary>A line of the game's own.</summary>
        public void Notice(string text) => Tell(text, 0xffd200);

        /// <summary>What is said now, the newest last.</summary>
        public IReadOnlyList<Line> Lines { get { lines.RemoveAll(line => line.until <= Time.unscaledTime); return lines; } }

        /// <summary>How many have loaded, while the race waits for them.</summary>
        public string Waiting => race.Race.startAt == null ? $"已加载 {race.Race.loadedIds?.Length ?? 0}/{race.Race.roster.Length} 人，等待统一起跑" : null;

        void Raise(string banner)
        {
            if (Banner == null) EndedAt = Time.time;
            (Banner, BannerAt) = (banner, Time.time);
        }

        /// <summary>`all`: also who won, arrived or gave up, not only that the race is over.</summary>
        public void Update(bool all = true)
        {
            var own = race.Own;
            double now = race.Link.ServerNow;
            // The first to arrive finds no deadline yet: that arrival sets it.
            if (own.finished && !finished && !retired) { finished = true; if (all) Raise(race.Race.finishDeadline == null || own.rank == 1 ? "winner" : "finish"); }
            if (!own.finished && !retired && race.Race.finishDeadline is { } deadline && now >= deadline) { retired = true; if (all) Raise("retire"); }
            if (!over && race.Race.raceOverAt is { } end && now >= end) { over = true; Raise("raceOver"); }
        }

        /// <summary>Milliseconds of the last ten seconds that have passed, or -1: the first has arrived and the player has not.</summary>
        public float LastSeconds
        {
            get
            {
                if (race.Own.finished || retired || race.Race.finishDeadline is not { } deadline) return -1;
                double passed = race.Link.ServerNow - (deadline - 10000);
                return passed is >= 0 and < 10000 ? (float)passed : -1;
            }
        }

        /// <summary>While the lights count up to the last, and again once the player has arrived.</summary>
        public bool MayTalk => race.Race.startAt != null && race.RaceMs < -1000 || race.Own.finished || retired;

        public async void Say(string text, Action<string> refused)
        {
            text = text.Trim();
            if (text == "" || sending || !MayTalk) return;
            sending = true;
            try { await race.Link.Say(text); }
            catch (LobbyException error)
            {
                refused(error.Message switch { "CHAT_RATE_LIMIT" or "CHAT_MUTED" => "发送过快，请稍后重试。", "RACE_CHAT_CLOSED" => "当前阶段不能发送文字消息。", _ => $"比赛聊天发送失败：{error.Message}" });
            }
            finally { sending = false; }
        }

        public static string[] Reward(RaceReward of) => new[] { $"+{of.exp}经验", $"+{of.lucci}金币" + (of.coupon > 0 ? $" +{of.coupon}点券" : "") + (of.koin > 0 ? $" +{of.koin}K币" : "") };

        public const string Nobody = "kartsim";
        public static bool Unnamed(IRaceView race, Racer racer) => !racer.own && RoomGames.Contest(race.Link.Room);

        /// <summary>A racer's name in the rank list: with the way to the service in ms, as far as it is known, or that nothing is heard.</summary>
        public string Name(Racer racer)
        {
            if (Unnamed(race, racer)) return Nobody;
            if (racer.silent) return racer.member.name + " [dis]";
            return race.Link.LatencyOf(racer.member.playerId) is { } ms ? $"{racer.member.name}（{(int)ms}ms）" : racer.member.name;
        }

        /// <summary>The colour of a racer's row and mark on the map: that of what the driver wears in this room.</summary>
        public static int Color(IRaceView race, Racer racer) => RaceArt.Data.dyes.TryGetValue(MultiRaceRules.RiderDye(race.Link.Room, racer.member), out int color) ? color & 0xffffff : 0xffffff;

        public static string Clock(long ms) => $"{ms / 60000:00}:{ms / 1000 % 60:00}:{ms / 10 % 100:00}";

        /// <summary>The original atlas has Chinese lettering. Keep its digits and use live captions for the other languages.</summary>
        public static string BannerText(string name, int row = 0) => name switch
        {
            "start" when row == 3 => "比赛开始！", "lap2" => "第二圈", "lap3" => "第三圈", "lap4" => "第四圈", "lap5" => "第五圈",
            "finalLap" => "最后一圈", "newRecord" => "新纪录！", "winner" => "胜利", "finish" => "完赛", "retire" => "未完成",
            "raceOver" => "比赛结束", _ => null,
        };

        public static void DrawBanner(Sheet sheet, string name, Rect from, float x, float y, float scale, float grow, float alpha)
        {
            if (GameLanguage.Index == 0)
            {
                float w = from.width * scale, h = from.height * scale;
                sheet.Draw(RaceArt.Picture("banner"), x - w / 2, y - h / 2, w, h, from, alpha, grow: grow);
                return;
            }
            bool gold = name is "winner" or "finish";
            sheet.Write(GameLanguage.Translate(BannerText(name)), x - 300 * scale, y - 55 * scale, 600 * scale, 110 * scale,
                Mathf.Max(1, Mathf.RoundToInt(76 * scale * grow)), gold ? 0xffed88 : 0xffffff, gold ? 0xab5609 : 0x242d4a, 0, alpha, 4 * scale * grow);
        }

        /// <summary>The atlas rectangle and animation shared by both layouts.</summary>
        public static (Rect from, float grow, float alpha) BannerFrame(string banner, float ms)
        {
            var (from, stay, fade) = banner switch
            {
                "winner" => (new Rect(210, 322, 210, 110), 700, 1000),
                "finish" => (new Rect(0, 322, 210, 110), 700, 300),
                "retire" => (new Rect(0, 106, 292, 110), 2700, 350),
                _ => (new Rect(0, 0, 374, 106), 2700, 350),
            };
            float grow = Mathf.Clamp01(ms / 100);
            return (from, grow, ms <= 100 + stay ? grow : 1 - (ms - 100 - stay) / fade);
        }
    }

    /// <summary>One line to write in during a race. Enter opens and sends, Esc closes; the kart's keys rest meanwhile.</summary>
    sealed class RaceTalk : MonoBehaviour
    {
        InputField field;
        Func<bool> may;
        Action<string> say;

        public bool Open => field.gameObject.activeSelf;
        /// <summary>The keys of this moment are for it: it is open, or one of them has just closed it.</summary>
        public bool Took => Open || shutIn == Time.frameCount;
        int shutIn = -1;

        public static RaceTalk Create(InputField field, GameObject on, Func<bool> may, Action<string> say)
        {
            var talk = on.AddComponent<RaceTalk>();
            (talk.field, talk.may, talk.say) = (field, may, say);
            field.lineType = InputField.LineType.SingleLine;
            field.gameObject.SetActive(false);
            // A phone's own keyboard has no Enter that the game sees.
            if (TouchScreenKeyboard.isSupported) field.onSubmit.AddListener(text => { talk.Close(); say(text); });
            return talk;
        }

        public void Begin()
        {
            if (Open || !may()) return;
            field.text = "";
            field.gameObject.SetActive(true);
            field.ActivateInputField();
        }

        public void Close()
        {
            if (!Open) return;
            shutIn = Time.frameCount;
            field.DeactivateInputField();
            field.gameObject.SetActive(false);
            if (EventSystem.current && EventSystem.current.currentSelectedGameObject == field.gameObject) EventSystem.current.SetSelectedGameObject(null);
        }

        void Update()
        {
            if (Open && !may()) Close();
            if (Keyboard.current is not { } keys) return;
            if (keys.enterKey.wasPressedThisFrame || keys.numpadEnterKey.wasPressedThisFrame)
            {
                if (!Open) { Begin(); return; }
                string text = field.text;
                Close();
                say(text);
            }
            else if (keys.escapeKey.wasPressedThisFrame) Close();
        }
    }
}
