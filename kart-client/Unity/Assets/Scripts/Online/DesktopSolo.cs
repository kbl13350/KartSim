using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>The web client's way to a race of one's own: the menus 单人游戏 and 计时赛, and the ready page with its goals.</summary>
    sealed partial class DesktopPages
    {
        // ---- the menus (ui/main-menu-view.ts)

        void ShowSingle()
        {
            ShowMenu("single");
            var at = Solo.Data.banner;
            WebUi.Box("Promotions", page, at[0], at[1], at[2], at[3]).gameObject.AddComponent<WebPromotions>().Set(SeasonArt.Promotions);
        }

        void ShowTimeAttack() => ShowMenu("timeattack");

        void ShowMenu(string name)
        {
            Open(() => { }, "single");  // Escape only shuts what is open over the page
            Solo.Page(page, "menu-" + name, picture: Solo.Menu(page, name));
            foreach (var button in Solo.Data.menus[name])
            {
                // The small row above has the names of the large cards.
                string label = (button.key.StartsWith("singleplay_cats") ? "›" : "") + button.label;
                WebParts.Button(page, label, WebParts.Looks(Solo.Menu(page, button.picture)), button.at[0], button.at[1], button.at[2], button.at[3], MenuPress(button));
            }
            Resting(page);
            // Tab comes to the cards of 计时赛 after the row above them, to those of 单人游戏 before it.
            var order = Solo.Data.menus[name].Select(button => (button.key.StartsWith("singleplay_cats") ? "›" : "") + button.label);
            PageFocus(() => BarStops().Concat(Named(page, (name == "single" ? order : order.Skip(3).Concat(order.Take(3))).ToArray())).Concat(Unseen()));
            if (toast) toast.SetAsLastSibling();
        }

        Action MenuPress(SoloButton button) => button.key switch
        {
            "singleplay_cats:cat_timeAttack" or "singleplay_subCats:cat_timeAttack" => () => Go("timeattack"),
            "singleplay_cats:cat_replay" or "singleplay_subCats:cat_replay" => () => Go("replays"),
            "singleplay_cats:cat_riderSchool" or "singleplay_subCats:cat_riderSchool" => () => Go("license"),
            "singleplay_cats:cat_scenario" or "singleplay_subCats:cat_scenario" => () => Go("story"),
            "cats:timeAttack_train" => () => Go("ready"),
            "cats:timeAttack_ranking" => OpenRanking,
            "cats:timeAttack_competitive" => OpenContest,
            "formula" => OpenFormula,
            _ => () => NotYet(button.label),
        };

        // ---- the ready page (stage_timeAttackReady, ui/ready-missions.ts)

        const int Chosen = 0x5a5a5a, Unchosen = 0x666e7a, HeldInk = 0x356180, Pale = 0xdce7f2;

        /// <summary>The track of the ready page; with each start and each login it is the first again.</summary>
        TrackEntry Picked => picked ??= Content.Track(RaceGame.FirstTrack);

        void ForgetReady() => (picked, chance, goalsOf, goals) = (null, null, null, null);

        /// <summary>The colour of a word on a tab or half of a switch by how the mouse stands to it.</summary>
        static Color OptionInk(int state) => WebUi.Hex(state switch { 0 => Unchosen, 1 => 0xffffff, _ => HeldInk });

        /// <summary>The browser moves this page and the windows over it up to the next whole pixel when the stage begins within one.</summary>
        static RectTransform Raised(Transform parent)
        {
            float scale = parent.lossyScale.y, above = (Screen.height - 900 * scale) / 2;
            return WebUi.Box("Raised", parent, 0, (Mathf.Floor(above + 0.01f) - above) / scale, 1600, 900);
        }

        /// <summary>The web client draws these pages itself and asks where the mouse is only when it moves.</summary>
        static void Resting(Transform page) { foreach (var part in page.GetComponentsInChildren<WebState>()) part.byMove = true; }

        /// <summary>`opened`: the page is come to, not only another tab of it.</summary>
        void ShowReady(bool opened = true)
        {
            if (opened) (dueling, duelStage, duelLevel) = (false, 0, 0);
            Open(() => { }, "single", false);
            desk.AtHome = true;
            var page = Raised(this.page);
            if (dueling) ShowDuel(page); else ShowPractice(page, opened);
            WebParts.Button(page, "Close", state => "solo/close" + state, 1428, 56, 26, 26, () => Go("single"));
            Resting(page);
            PageFocus(() => Unseen().Concat(BarStops()));
            if (toast) toast.SetAsLastSibling();
        }

        void ReadyTabs(RectTransform page)
        {
            void Tab(string name, float x, bool open)
            {
                var ground = WebUi.Draw(page, open ? "solo/ready-tab3" : "solo/ready-tab0", x, 97, 205, 40);
                var word = WebParts.Word(page, name, x + 62, 126, 20, open ? Chosen : Unchosen);
                if (!open) WebParts.Stated(page, name, x, 97, 205, 40, () => { dueling = !dueling; ShowReady(false); }, state => (ground.texture, word.color) = (WebUi.Picture("solo/ready-tab" + state), OptionInk(state)));
            }
            Tab("赛道对决", 1036, dueling);
            Tab("练习目标", 1243, !dueling);
        }

        void ReadyCard(RectTransform page, TrackEntry track)
        {
            if (!ItemPicture.ShowCut(page, 154, 613, 350, 205, track.card, true)) NoCard(page, track, 154, 613, 350, 205);
            if (track.reverse) WebUi.Draw(page, "solo/reverse", 154, 613, 350, 205);
            Difficulty(page, 163, 622, track.difficulty);
            ThemeIcon(page, track.theme, 159, 783, 30);
            WebParts.Word(page, (track.reverse ? "[反]" : "") + track.title, 199, 805, 16, 0xffffff, apart: 2).Rimmed(1);
        }

        void ReadyButtons(RectTransform page, Func<int, string> start, string name)
        {
            Func<int, string> Three(string name) => state => $"solo/ready-{name}{state}";
            WebParts.Button(page, name, start, 1200, 610, 248, 66, () => menus.StartRace?.Invoke()).GetComponent<PressSound>().kind = PageSounds.Kind.start;
            WebParts.Button(page, "我的物品", Three("items"), 1200, 682, 248, 66, OpenInventory);
            WebParts.Button(page, "选择赛道", Three("tracks"), 1200, 754, 248, 66, OpenTracks);
        }

        void ShowPractice(RectTransform page, bool opened)
        {
            Solo.Page(page, "ready");
            var track = Picked;
            var stage = KartStage.Show(page, 327, 110, 586, 480, 29.05f, 5.55f, 4.373f, 0.8f, true, 45.83f, -0.2f);
            stage.still = stage.floats = true;
            if (chance == null)
            {
                ReadyTabs(page);
                ShowGoals(page, track, opened);
                ReadyCard(page, track);
            }
            else
            {
                WebParts.Word(page, "练习目标", 1049, 126, 20, 0xffffff);
                WebUi.Draw(page, "solo/ready-random", 1034, 249, 416, 48);
                WebUi.Draw(page, "solo/picker-random" + chance.card, 154, 613, 350, 205);
            }
            Options(WebUi.Box("Options", page, 0, 0, 1600, 900), chance == null ? track : null);
            ReadyButtons(page, state => "solo/ready-start" + state, "开始");
        }

        /// <summary>目前记录 of the way that is chosen, and the switches that choose it; `track` is null when chance finds one.</summary>
        void Options(RectTransform mine, TrackEntry track)
        {
            WebParts.Clear(mine);
            var mode = SoloMode.Ready;
            if (!dueling) ShowRecord(mine, track, mode);

            // The two halves of a switch; the one that does not stand can be pressed.
            void Option(float y, float iconY, string icon, string left, string right, float leftX, float rightX, int lit, Action pressed)
            {
                pressed += () => { Options(mine, track); Resting(mine); };
                WebUi.Draw(mine, "solo/ready-" + icon, 865, iconY, 71, 52);
                void Half(string name, string side, float x, float wordX, bool stands)
                {
                    string look = "solo/ready-" + side;
                    var ground = WebUi.Draw(mine, look + (stands ? 3 : 0), x, y, 65, 22);
                    var word = WebParts.Word(mine, name, wordX, y + 17, 14, stands ? Chosen : Unchosen);
                    if (!stands) WebParts.Stated(mine, name, x, y, 65, 22, pressed, state => (ground.texture, word.color) = (WebUi.Picture(look + state), OptionInk(state)));
                }
                Half(left, "left", 1037, leftX, lit == 0);
                Half(right, "right", 1104, rightX, lit == 1);
            }
            int speed = SoloMode.Switch == SoloMode.Endless ? 1 : 0;
            Option(665, 650, "speed" + SoloMode.Switch, "标准速度", "无限", 1041, 1122, SoloMode.Switches ? speed : -1, () => { if (SoloMode.Switches) SoloMode.Switch = speed == 0 ? SoloMode.Endless : SoloMode.Standard; });
            Option(722, 707, mode.team ? "mode1" : "mode0", "个人赛", "组队赛", 1048, 1115, mode.team ? 1 : 0, () => SoloMode.Team = !SoloMode.Team);
            if (dueling) return;
            string icon = "ghost" + (SoloGhost.Wanted ? 1 : 2);
            if (track != null && menus.Best(track.id) > 0 && SoloGhost.Kept(mode.Key(track.id)))
            {
                Option(779, 763, icon, "ON", "OFF", 1058, 1122, SoloGhost.Wanted ? 0 : 1, () => SoloGhost.Wanted = !SoloGhost.Wanted);
                return;
            }
            WebUi.Draw(mine, "solo/ready-" + icon, 865, 763, 71, 52);
            WebParts.Word(mine, "无纪录", 1081, 795, 14, 0xffffff);
        }

        static Font browserFont;

        /// <summary>In place of the picture of a track that has none.</summary>
        static void NoCard(Transform parent, TrackEntry track, float x, float y, float width, float height)
        {
            // The web client draws it as a picture of 256x192 in the browser's plain letters.
            var card = WebUi.Fill(parent, x, y, 256, 192, WebUi.Hex(0xdbe7ef)).rectTransform;
            card.localScale = new Vector3(width / 256, height / 192, 1);
            const float Wider = 1.08f;  // PingFang SC
            Wide(WebUi.Say(card, track.folder ?? track.id, 0, 77, 256 / Wider, 24, 16, 0x42566b, TextAnchor.MiddleCenter, false), Wider).font = browserFont ? browserFont : browserFont = Font.CreateDynamicFontFromOSFont("Arial", 16);
        }

        /// <summary>目前记录; empty lines without one.</summary>
        void ShowRecord(Transform page, TrackEntry track, SoloMode mode)
        {
            int record = track == null ? 0 : menus.Best(track.id);
            if (record <= 0) return;
            var run = Records.Run(mode.Key(track.id));
            Values(page, mode.Label, Clock(record), run.kart, $"{run.crashes} 回", $"{run.boosters} 回");
        }

        static void Values(Transform page, params string[] values)
        {
            float[] lines = { 671, 707, 739, 773, 807 };
            for (int i = 0; i < 5; i++) WebParts.Word(page, values[i], 822.5f, lines[i], 14, 0x3c3c3c, TextAnchor.MiddleRight);
        }

        /// <summary>The window in which the web client's messenger tells something, or asks when there is a `no`.</summary>
        async void Inform(string title, string words, Action yes = null, string no = null) { if (await Message(title, words, "确定", no)) yes?.Invoke(); }

        static string Clock(int ms) => $"{ms / 60000:00}:{ms / 1000 % 60:00}:{ms / 10 % 100:00}";

        // ---- practice goals

        string goalsOf;
        Goal[] goals;

        static string SoloWords(ServerException refused) => refused.Code switch
        {
            "INVALID_TRACK" => "该赛道没有计时赛记录。",
            "GOAL_NOT_CLEARED" => "练习目标尚未完成。",
            "GOAL_CLAIMED" => "该奖励已经领取过了。",
            "INVALID_GOAL" => "练习目标无效。",
            "TOO_MANY_ATTEMPTS" => "操作过于频繁，请稍后再试。",
            _ => Refusal(refused),
        };

        /// <summary>The goals of the track with how far they are, from the server.</summary>
        async void ShowGoals(Transform page, TrackEntry track, bool opened)
        {
            var list = WebUi.Box("Goals", page, 1034, 144, 416, 440);
            if (!server.LoggedIn) { Note("登录后可查看练习目标与赛道对决。"); return; }
            if (goalsOf == track.id && goals != null) Fill();
            try
            {
                var found = await server.GoalsOf(track.id);
                (goalsOf, goals, duelTold) = (track.id, found, "当前没有进行中的赛道对决。");
                if (!list) return;
                if (opened && server.DuelTracks.Contains(track.id)) { dueling = true; ShowReady(false); }
                else Fill();
            }
            catch (ServerException refused) { duelTold = SoloWords(refused); if (list && goalsOf != track.id) Note(SoloWords(refused)); }

            void Note(string text) => WebUi.Say(list, text, 0, 20, 416, 40, 16, Pale, TextAnchor.MiddleCenter);
            void Fill()
            {
                WebParts.Clear(list);
                if (goals.Length == 0) Note("该赛道没有练习目标。");
                for (int i = 0; i < goals.Length; i++) Row(goals[i], WebUi.Box("Goal", list, 0, i * 110, 416, 110));
            }
            void Row(Goal goal, RectTransform row)
            {
                var stage = goal.stages[Mathf.Clamp(goal.current, 1, goal.stages.Length) - 1];
                WebUi.Draw(row, goal.hidden ? "solo/ready-goal-hidden" : "solo/ready-goal", 0, 0, 416, 110);
                if (stage.rewards is { Length: > 0 }) Reward(row, stage.rewards[0]);
                string title = goal.type == "crash" ? goal.title.Replace("%s", stage.requirement.ToString()) : goal.title;
                WebParts.Word(row, title, 11, goal.hidden ? 37 : 32, 16, 0xffffff, apart: 2).Rimmed(1);
                if (goal.hidden)
                {
                    WebParts.Word(row, "目标时间", 13, 87, 14, 0xffffff);
                    WebParts.Word(row, $"{Clock((int)stage.requirement)} 以内完成", 256.8f, 87, 14, 0xffffff, TextAnchor.MiddleRight);
                }
                else
                {
                    WebParts.Word(row, $"{stage.stage}阶段", 13, 74, 14, Pale);
                    WebParts.Word(row, Math.Min(stage.value, stage.count).ToString(), 278.3f, 74, 14, 0xfedc1e, TextAnchor.MiddleRight);
                    WebParts.Word(row, "/", 287, 74, 14, Pale);
                    WebParts.Word(row, stage.count.ToString(), 307.3f, 74, 14, Pale, TextAnchor.MiddleRight);
                    float part = Mathf.Clamp01((float)stage.value / Mathf.Max(1, stage.count));
                    if (part > 0) WebUi.Draw(row, "solo/ready-goal-bar", 13, 88, Mathf.Max(4, Mathf.Round(244 * part)), 6);
                }
                if (stage.cleared && !stage.claimed)
                {
                    string request = Guid.NewGuid().ToString();
                    var ground = WebUi.Draw(row, "solo/ready-reward0", 11, 55, 302, 42);
                    var word = WebParts.Word(row, "领取奖励", 162, 82, 16, 0x3c3c3c, TextAnchor.MiddleCenter);
                    WebParts.Stated(row, "领取奖励", 11, 55, 302, 42, () => Run(async () =>
                    {
                        try { goals = await server.ClaimGoal(track.id, goal.index, stage.stage, request); }
                        catch (ServerException refused) when (!refused.EndsLogin) { Tell("领取失败：" + SoloWords(refused)); return; }
                        if (list) Fill();
                        Tell("已领取练习目标奖励，请到奖励箱查收。");
                    }), state => (ground.texture, word.color) = (WebUi.Picture("solo/ready-reward" + state), WebUi.Hex(state switch { 0 => 0x3c3c3c, 1 => 0x005096, _ => HeldInk })));
                }
                if (goal.stages.All(one => one.claimed)) WebUi.Draw(row, goal.hidden ? "solo/ready-goal-hidden-clear" : "solo/ready-goal-clear", 0, 0, 416, 110);
            }
            static void Reward(RectTransform row, GoalReward gift)
            {
                string picture = gift.type is "lucci" or "rp" ? "solo/gift/" + gift.type : $"solo/gift/{gift.category}-{gift.itemId}";
                if (WebUi.Has(picture)) WebUi.Draw(row, picture, 328, 20, 68, 68);
                else ItemPicture.Show(row, UiKit.TopLeft, new Vector2(328, -20), new Vector2(68, 68), gift.category, gift.itemId, "etc");
                string caption = gift.type == "lucci" ? $"{gift.value}金币" : gift.type == "rp" ? $"RP {gift.value}" : gift.name;
                WebParts.Word(row, caption, 362, 94, 14, 0xffffff, TextAnchor.MiddleCenter);
            }
        }
    }

    /// <summary>Promotions one after another, each for five seconds, with a dot for each.</summary>
    sealed class WebPromotions : MonoBehaviour
    {
        const float Seconds = 5;
        string[] pictures;
        RectTransform picture, dots;
        int now;
        float next;

        public void Set(string[] pictures)
        {
            this.pictures = pictures;
            picture = WebUi.Box("Picture", transform, 0, 0, 0, 0);
            dots = WebUi.Box("Dots", transform, 0, 0, 0, 0);
            Show(0);
        }

        void Show(int which)
        {
            (now, next) = (which, Time.unscaledTime + Seconds);
            WebParts.Clear(picture);
            var size = ((RectTransform)transform).sizeDelta;
            var image = WebUi.Draw(picture, pictures[now], 0, 0, size.x, size.y, false);
            // As large as covers the place, the middle of it.
            float wide = image.texture.width, high = image.texture.height, scale = Mathf.Max(size.x / wide, size.y / high);
            image.Cut((wide - size.x / scale) / 2, (high - size.y / scale) / 2, size.x / scale, size.y / scale);
            WebParts.Clear(dots);
            if (pictures.Length < 2) return;
            for (int i = 0; i < pictures.Length; i++)
            {
                int one = i;
                float x = size.x / 2 + (i - (pictures.Length - 1) / 2f) * 22, y = size.y + 10;
                var ground = WebUi.Draw(dots, "solo/dot", x - 6, y - 6, 12, 12);
                WebParts.Stated(dots, "Dot " + (i + 1), x - 9, y - 9, 18, 18, () => Show(one), state =>
                    ground.color = one == now ? WebUi.Hex(0xffd84a) : new Color(1, 1, 1, state > 0 ? 0.9f : 0.45f));
            }
        }

        void Update() { if (pictures.Length > 1 && Time.unscaledTime >= next) Show((now + 1) % pictures.Length); }
    }
}
