using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>The web client's window 设置 (ui/settings-window.ts), over the page it was opened from.</summary>
    sealed partial class DesktopPages
    {
        /// <summary>Its check marks by the option they change; the others always stand as they are.</summary>
        static readonly Dictionary<string, string> optionOf = new()
        {
            ["bgmMute"] = "bgmEnabled", ["fxMute"] = "fxEnabled", ["enableRoadSound"] = "enableRoadSound", ["verticalSync"] = "verticalSync", ["boostBlur"] = "boostBlur",
            ["setDualBoostAuto"] = "dualBoostAuto", ["toonLine"] = "toonLine", ["shadow"] = "shadow", ["inGameFlyingPetVisible"] = "inGameFlyingPetVisible", ["raceAnonymous"] = "raceAnonymous",
            ["raceTimeGap"] = "raceTimeGap", ["classicHud"] = "classicHud", ["xmasHud"] = "xmasHud", ["onAutoReady"] = "autoReady", ["itemStateNotice"] = "itemStateNotice",
            ["itemStateTotalNotice"] = "itemStateTotalNotice", ["dispIngameItemInfoCard"] = "dispIngameItemInfoCard",
        };
        static readonly string[] alwaysOn = { "dispIngameStressMirror", "dispIngameName", "dispIngameTeamColor" };
        /// <summary>The key list in its own order: each action with its second key below.</summary>
        static readonly int[] keyRows = { 2, 12, 1, 11, 0, 10, 3, 13, 4, 14, 5, 15, 6, 16, 7, 17, 8, 20, 9, 21, 22 };

        GameOptions draft;
        readonly Dictionary<int, int> newKeys = new();
        int settingsTab, comboFrom, musicFrom, keysFrom, keyWanted, draftLanguage;
        string combo, refusal;
        /// <summary>确定 has it first and is lit until the mouse is on anything else.</summary>
        readonly FocusOn onSettings = new();
        WebFocus settingsFocus;
        /// <summary>For the arrow keys: takes the next or the row before in the list that is open.</summary>
        Action<int> stepCombo;

        void ShowSettings()
        {
            (draft, settingsTab, keysFrom) = (GameOptions.Current.Copy(), 0, 0);
            draftLanguage = GameLanguage.Index;
            musicFrom = Mathf.Max(0, Array.IndexOf(Content.SongChoices.ToArray(), draft.music) - 3);
            (onSettings.name, onSettings.next, onSettings.shown, onSettings.lit) = ("确定", null, false, true);
            (draft.version, draft.speed) = (SoloMode.Version, SoloMode.Setting);
            newKeys.Clear();
            Settle();
        }

        /// <summary>The window anew, without what was open in it.</summary>
        void Settle() { (combo, refusal, keyWanted) = (null, null, -1); DrawSettings(); }

        /// <summary>With the row that was clicked in a list the browser's focus is gone, and the window hears no key before the mouse is pressed again.</summary>
        bool Deaf => onSettings.next != null;

        void KeepSettings()
        {
            bool other = draft.music != GameOptions.Current.music;
            draft.Keep();
            if (other && multi && Room == null) Music.Lobby();
            ShutSettings();
            if (draftLanguage != GameLanguage.Index) GameLanguage.Select(draftLanguage);
            if ((draft.version, draft.speed) == (SoloMode.Version, SoloMode.Setting)) return;
            (SoloMode.Version, SoloMode.Setting) = (draft.version, draft.speed);
            if (view == "ready" && within == "single") ShowReady();
        }

        /// <summary>What was only tried out is heard no more.</summary>
        void ShutSettings() { SoundMix.Take(); Shut(); }

        void DrawSettings()
        {
            var data = Solo.Data.settings;
            var over = Raised(OpenWindow(() => { if (refusal != null || combo != null) Settle(); else if (!Deaf) ShutSettings(); }));
            SoundMix.Try(draft);
            over.gameObject.AddComponent<WebKeys>().Set(SettingsKey, button => { if (keyWanted >= 0) NewButton(button); });
            WebUi.Fill(over, 0, 0, 1600, 900, new Color(0, 0, 0, 100 / 255f), true);
            Solo.Page(over, "settings" + settingsTab);
            WebUi.Press(over, "Ground", 0, 0, 1600, 900, () => { if (combo != null || keyWanted >= 0) Settle(); });
            var places = data.places[settingsTab.ToString()];
            float[] At(string name) => places.TryGetValue(name, out var at) ? at : null;
            void Button(string name, string id, string look, Action pressed)
            {
                if (At(id) is { } at) WebParts.Button(over, name, WebParts.Looks("solo/settings-" + look), at[0], at[1], at[2], at[3], pressed);
            }
            string[] tabs = { "显示/音量", "变更设置", "按键设定", "快速回复" };
            for (int i = 0; i < 4; i++)
            {
                int tab = i;
                if (i == settingsTab) { WebUi.Box(tabs[i], over, 354 + i * 223, 90, 223, 36); continue; }
                var at = data.places["0"].First(place => place.Key.StartsWith("drawButton:view_") && Mathf.Approximately(place.Value[0], 354 + tab * 223)).Value;
                WebParts.Button(over, tabs[i], WebParts.Looks("solo/settings-tab" + i), at[0], at[1], at[2], at[3], () => { settingsTab = tab; Settle(); });
            }
            foreach (var (place, at) in places)
                if (place.StartsWith("drawCheck:")) Check(over, place[10..], at);
            if (settingsTab == 0) Pictures(over, At, Button);
            if (settingsTab == 1)
            {
                Combo(over, "速度版本", At("drawCombo:raceSpeedVersion"), draft.version, "version", data.speeds.Keys.Select(name => (name, true)).ToArray(),
                    i => (draft.version, draft.speed, combo) = (data.speeds.Keys.ElementAt(i), data.speeds.Values.ElementAt(i)[0].speed, null));
                var speeds = data.speeds[draft.version];
                Combo(over, "速度频道", At("drawCombo:raceSpeedChannel"), speeds.First(speed => speed.speed == draft.speed).name, "speed", speeds.Select(speed => (speed.name, speed.available)).ToArray(),
                    i => draft.speed = speeds[i].speed);
                Button("资源下载", "drawButton:openResources", "openResources", () => NotYet("资源下载"));
            }
            if (settingsTab == 2)
            {
                KeyList(over);
                Button("恢复默认按键", "drawButton:defaultKeyMap", "defaultKeyMap", () =>
                {
                    foreach (var key in data.keys) if (key.index is not (18 or 19)) newKeys[key.index] = draft.keyMap[key.index] = key.code;
                    DrawSettings();
                });
            }
            Button("确定", "drawButton:ok", "ok", KeepSettings);
            Button("取消", "drawButton:cancel", "cancel", ShutSettings);
            if (At("drawImageButton:cancel") is { } close) WebParts.Button(over, "Close", state => "solo/close" + state, close[0], close[1], close[2], close[3], ShutSettings);
            openCombo?.Invoke();
            openCombo = null;
            if (refusal == null) { settingsFocus = WebFocus.Add(over, onSettings, () => SettingsStops(over), () => combo == null, OnButton); return; }
            WebUi.Fill(over, 0, 0, 1600, 900, Color.clear, true);
            Solo.Page(over, "settings-refused-" + refusal);
            WebParts.Button(over, "知道了", WebParts.Looks("solo/settings-ok"), data.refused[0], data.refused[1], data.refused[2], data.refused[3], Settle);
        }

        /// <summary>The web's order of the places; the settings of the first page come before 取消, those of the others after it. A mark of the setting by its box and its name is a place twice.</summary>
        IEnumerable<Stop> SettingsStops(Transform over)
        {
            string[][] pages =
            {
                new[] { "低配选项", "低配选项", "普配选项", "普配选项", "恢复默认图像", "toonLine", "shadow", "boostBlur", "verticalSync", "bgmMute", "bgmVolumeScroll", "bgmVolumeScroll−", "bgmVolumeScroll+", "主界面音乐",
                    "fxMute", "fcVolumeScroll", "fcVolumeScroll−", "fcVolumeScroll+", "enableRoadSound", "恢复默认声音" },
                new[] { "onAutoReady", "itemStateNotice", "dispIngameItemInfoCard", "setDualBoostAuto", "itemStateTotalNotice", "速度版本", "速度频道", "inGameFlyingPetVisible", "raceAnonymous", "raceTimeGap", "classicHud", "xmasHud", "资源下载" },
                Array.Empty<string>(), Array.Empty<string>(),
            };
            var own = Named(over, pages[settingsTab]).ToList();
            if (settingsTab == 0) own.AddRange(Named(over, GameLanguage.Names));
            if (settingsTab == 2)
            {
                own.AddRange(over.Find("Keys/Content").Cast<Transform>().Where(key => key.GetComponent<Button>()).Select(key => new Stop { name = "Key " + key.GetSiblingIndex(), place = (RectTransform)key, reached = () => key.GetComponent<Button>().onClick.Invoke() }));
                own.AddRange(Named(over, "恢复默认按键"));
            }
            for (int i = 1; i < own.Count; i++) if (own[i].place == own[i - 1].place) own[i].name += "·";
            var ends = Named(over, "取消", "Close");
            return Named(over, "显示/音量", "变更设置", "按键设定", "快速回复").Concat(settingsTab == 0 ? own.Concat(ends) : ends.Concat(own)).Concat(Named(over, "确定"));
        }

        /// <summary>Enter keeps, F6 to F8 switch the sounds; for a new key the next one is taken.</summary>
        void SettingsKey(int code)
        {
            const int enter = 28, numEnter = 156, f6 = 64, up = 200, down = 208, tab = 15, space = 57;
            if (Deaf) return;
            if (refusal != null) { if (code is enter or numEnter) Settle(); return; }
            if (combo != null && code is enter or numEnter) { Settle(); return; }
            if (combo != null && code is up or down) { stepCombo(code == down ? 1 : -1); return; }
            if (code is enter or numEnter) { KeepSettings(); return; }
            if (code is >= f6 and <= f6 + 2)
            {
                string name = code == f6 ? "enableRoadSound" : code == f6 + 1 ? "fxEnabled" : "bgmEnabled";
                draft.on[name] = !draft.on[name];
                DrawSettings();
            }
            else if (keyWanted >= 0) NewKey(code);
            else if (code == tab) settingsFocus.Step(Keyboard.current.shiftKey.isPressed ? -1 : 1);
            else if (code == space) settingsFocus.Press();
        }

        void Check(Transform over, string name, float[] at)
        {
            string option = optionOf.GetValueOrDefault(name);
            bool on = option != null ? draft.on[option] : alwaysOn.Contains(name);
            WebUi.Draw(over, "solo/settings-check" + (on ? 1 : 0), at[0], at[1], at[2], at[3]);
            var area = Solo.Data.settings.controls[settingsTab.ToString()][name];
            if (option != null) Heard.Of(WebUi.Press(over, name, area[0], area[1], area[2], area[3], () => { draft.on[option] = !on; DrawSettings(); }), false, false);
        }

        void Pictures(RectTransform over, Func<string, float[]> at, Action<string, string, string, Action> button)
        {
            string preset = draft.on["boostBlur"] || draft.on["toonLine"] != draft.on["shadow"] ? "userMachine" : draft.on["toonLine"] ? "normMachine" : "poorMachine";
            foreach (var (name, id, second) in new[] { ("低配选项", "poorMachine", "poorM"), ("普配选项", "normMachine", "normM"), ("自定义", "userMachine", null) })
            {
                var spot = at("drawRadio:" + id);
                WebUi.Draw(over, "solo/settings-radio" + (id == preset ? 1 : 0), spot[0], spot[1], 16, 16);
                WebParts.Word(over, name, spot[0] + (second == null ? 34 : 38), 275, 16, 0);
                if (second == null) continue;
                var words = at("drawButton:" + second);
                WebUi.Press(over, name, spot[0], spot[1] - 3, words[0] + words[2] - spot[0], 20, () =>
                {
                    draft.on["toonLine"] = draft.on["shadow"] = id == "normMachine";
                    draft.on["boostBlur"] = false;
                    DrawSettings();
                });
            }
            void Fixed(float[] box, string text)
            {
                WebParts.Frame(over, "solo/settings-edit", box[0], box[1], box[2], box[3], 6);
                WebParts.Word(over, text, box[0] + box[2] / 2, box[1] + 19, 16, 0x838383, TextAnchor.MiddleCenter);
            }
            Fixed(at("drawCombo:resol"), "1600 X 900 (16:9)");
            var window = at("drawCombo:windowed");
            Fixed(window, Screen.fullScreen ? "全屏模式" : "窗口模式");
            WebUi.Press(over, "窗口模式", window[0], window[1], window[2], window[3], async () =>
            {
                DesktopHud.SetFull(!Screen.fullScreen);
                await Awaitable.NextFrameAsync();
                if (over) DrawSettings();
            });
            var blur = Solo.Data.settings.blur;
            if (draft.on["boostBlur"]) WebUi.Draw(over, "solo/settings-blur", blur[0], blur[1], blur[2], blur[3]);
            button("恢复默认图像", "drawButton:defaultGraphic", "defaultGraphic", () => { draft.on["boostBlur"] = false; DrawSettings(); });
            button("恢复默认声音", "drawButton:defaultSound", "defaultSound", () =>
            {
                var usual = Solo.Data.settings.defaults;
                foreach (string name in new[] { "bgmEnabled", "fxEnabled", "enableRoadSound" }) draft.on[name] = usual.on[name];
                foreach (string name in usual.volume.Keys) draft.volume[name] = usual.volume[name];
                DrawSettings();
            });
            foreach (var (name, field) in new[] { ("bgmVolumeScroll", "bgmVolume"), ("fcVolumeScroll", "fxVolume") })
            {
                var spot = at("drawVolume:" + name);
                var slider = WebSlider.Create(over, spot[0], spot[1], draft.volume[field], value => { draft.volume[field] = value; SoundMix.Try(draft); });
                slider.name = name;
                foreach (var (sign, look, x, by) in new[] { ("−", "less", spot[0], -500), ("+", "more", spot[0] + spot[2] - 20, 500) })
                {
                    var arrow = WebParts.Button(over, name + sign, WebParts.Looks("solo/settings-" + look), x, spot[1] - 3, 20, 20, () => { });
                    arrow.gameObject.AddComponent<WebHeld>().step = () => slider.Step(by);
                    Heard.Of(arrow, false, false);
                }
            }
            var music = new[] { Solo.Data.settings.words["defaultBgm"] }.Concat(Content.SongChoices).ToArray();
            Combo(over, "主界面音乐", at("drawCombo:mainMenuBgm"), draft.music == "" ? music[0] : draft.music, "music", music.Select(name => (name, true)).ToArray(), i => draft.music = i == 0 ? "" : music[i]);

            // Below the sound controls, in line with the three graphics presets.
            WebUi.Fill(over, 356, 704, 888, 1, WebUi.Hex(0xa4b0c5));
            WebParts.Word(over, "语言", 382, 745, 16, 0);
            foreach (var (name, i) in GameLanguage.Names.Select((name, i) => (name, i)))
            {
                float x = 597 + 208 * i;
                WebUi.Draw(over, "solo/settings-radio" + (draftLanguage == i ? 1 : 0), x, 732, 16, 16);
                var label = WebParts.Word(over, name, x + 38, 745, 16, 0);
                WebParts.Stated(over, name, x - 10, 721, 154, 38, () => { draftLanguage = i; Settle(); },
                    state => label.color = WebUi.Hex(state == 0 ? 0 : state == 1 ? 0x0069bd : Navy));
            }
        }

        /// <summary>The mouse is on something to press.</summary>
        static bool OnButton()
        {
            var under = new List<RaycastResult>();
            EventSystem.current.RaycastAll(new PointerEventData(EventSystem.current) { position = Mouse.current.position.ReadValue() }, under);
            return under.Count > 0 && under[0].gameObject.TryGetComponent<Button>(out var button) && button.name != "Ground";
        }

        // ---- lists to choose from

        Action openCombo;

        /// <summary>A field that opens a list over it, eight rows at most; the list is drawn last, over everything.</summary>
        void Combo(RectTransform over, string name, float[] at, string text, string id, (string name, bool free)[] rows, Action<int> choose)
        {
            const float High = 21;
            WebParts.Frame(over, "solo/settings-edit", at[0], at[1], at[2], at[3], 6);
            WebParts.Word(over, text, at[0] + 6, at[1] + 24, 16, Navy);
            WebUi.Press(over, name, at[0], at[1], at[2], at[3], () => { (combo, comboFrom, keyWanted) = (combo == id ? null : id, id == "music" ? musicFrom : 0, -1); DrawSettings(); });
            if (combo != id) return;
            stepCombo = by =>
            {
                int now = Array.FindIndex(rows, row => row.name == text);
                if (id == "music")
                {
                    choose(now = Mathf.Clamp(now + by, 0, rows.Length - 1));
                    musicFrom = comboFrom = Mathf.Clamp(comboFrom, now - 7, now);
                }
                else
                {
                    do now = (now + by + rows.Length) % rows.Length; while (!rows[now].free);
                    choose(now);
                }
                DrawSettings();
            };
            openCombo = () =>
            {
                int count = Mathf.Min(8, rows.Length);
                float width = at[2] - 12, height = count * High, y = at[1] + Mathf.Min(0, 900 - (at[1] + height + 12) - 12);
                var list = WebParts.Frame(over, "solo/settings-edit", at[0], y, at[2], height + 12, 6);
                list.name = "List";
                list.gameObject.AddComponent<Image>().color = Color.clear;
                var cells = WebUi.Box("Rows", list, 6, 6, width, height);
                void Fill()
                {
                    WebParts.Clear(cells);
                    for (int row = comboFrom; row < Mathf.Min(comboFrom + count, rows.Length); row++)
                    {
                        int chosen = row;
                        var (label, free) = rows[row];
                        var cell = WebUi.Box("Row", cells, 0, (row - comboFrom) * High, width, High);
                        var lit = new[] { WebParts.Frame(cell, "solo/settings-row1", 0, 0, width, High, 5).gameObject, WebParts.Frame(cell, "solo/settings-row2", 0, 0, width, High, 5).gameObject };
                        WebParts.Word(cell, label, 4, 18, 16, free ? Navy : 0xbfbfbf);
                        void Light(int state) { lit[0].SetActive(state == 1); lit[1].SetActive(state == 2); }
                        if (free) WebParts.Stated(cell, label, 0, 0, width, High, () => { choose(chosen); (onSettings.name, onSettings.next) = (null, PlayField); Settle(); }, Light); else Light(0);
                    }
                }
                Fill();
                if (rows.Length > count) list.gameObject.AddComponent<WebWheel>().turned = by => { musicFrom = comboFrom = Mathf.Clamp(comboFrom + by, 0, rows.Length - count); Fill(); };
            };
        }

        // ---- keys

        void KeyList(RectTransform over)
        {
            var data = Solo.Data.settings;
            var places = data.places["2"];
            var view = data.keyView;
            var mask = WebUi.Box("Keys", over, view[0], view[1], view[2], view[3]);
            mask.gameObject.AddComponent<RectMask2D>();
            mask.gameObject.AddComponent<Image>().color = Color.clear;
            var content = WebUi.Box("Content", mask, 0, -WebParts.Whole(mask, keysFrom), view[2], view[4]);
            foreach (int action in keyRows)
            {
                float[] now = places["drawKeyEdit:orgKey" + action], anew = places["drawKeyEdit:modKey" + action];
                void Field(float[] at, string text)
                {
                    WebParts.Frame(content, "solo/settings-edit", at[0] - view[0], at[1] - view[1], at[2], at[3], 6);
                    WebParts.Word(content, text, at[0] - view[0] + at[2] / 2, at[1] - view[1] + 19, 16, Navy, TextAnchor.MiddleCenter, width: at[2] - 12);
                }
                var title = data.keys.FirstOrDefault(key => key.index == action)?.title ?? "";
                if (action is < 10 or > 20) WebParts.Word(content, title, 442 - view[0], now[1] - view[1] + 18, 16, Navy, TextAnchor.MiddleCenter, width: 132);
                string pad = PadName(draft.gamepadMap.GetValueOrDefault(action, -1));
                Field(now, Joined(KeyName(GameOptions.Current.keyMap.GetValueOrDefault(action)), pad));
                bool wanted = keyWanted == action;
                Field(anew, wanted ? "" : Joined(KeyName(newKeys.GetValueOrDefault(action)), pad));
                if (action == 17) continue;
                if (wanted) WebUi.Fill(content, anew[0] - view[0] + anew[2] / 2, anew[1] - view[1] + 7, 2, 12, Color.black).gameObject.AddComponent<KeyCursor>();
                Heard.Of(WebUi.Press(content, "新按键 " + title, anew[0] - view[0], anew[1] - view[1], anew[2], anew[3], () => { keyWanted = action; DrawSettings(); }), false, false);
            }
            var bar = places["drawKeyScroll:"];
            var slide = WebBar.Create(over, "solo/settings-bar", "solo/settings-bar-thumb", bar[0], bar[1], bar[2], bar[3], view[4], keysFrom, data.minimum, at => content.anchoredPosition = new Vector2(0, WebParts.Whole(mask, keysFrom = (int)at)));
            mask.gameObject.AddComponent<WebWheel>().turned = by => slide.Turn(by * 30);
        }

        static string Joined(string key, string pad) => pad == "" ? key : key == "" ? pad : $"{key} / {pad}";
        static string KeyName(int code) => Solo.Data.settings.names.FirstOrDefault(name => name.code == code)?.name ?? "";
        static string PadName(int code) => code < 0 ? "" : code < 64 ? Solo.Data.settings.pads[code] : $"摇杆{(code - 64) / 2 + 1}{(code % 2 == 0 ? "←/↑" : "→/↓")}";

        void NewKey(int code)
        {
            refusal = BindKey(Solo.Data.settings, draft.keyMap, newKeys, keyWanted, code);
            keyWanted = -1;
            DrawSettings();
        }

        /// <summary>A primary can take any alternate. An alternate can swap back with its own primary.</summary>
        internal static string BindKey(SoloSettings settings, Dictionary<int, int> map, Dictionary<int, int> changes, int slot, int code)
        {
            static int PrimaryOf(int index) => index switch { >= 10 and <= 16 => index - 10, 20 => 8, _ => -1 };
            if (!settings.names.Any(name => name.code == code && name.allowed)) return "invalidKey";
            int other = -1;
            foreach (var key in settings.keys)
            {
                if (key.index == slot || key.index is 18 or 19 || map[key.index] != code) continue;
                if (other >= 0 || map[slot] == code) return "alreadyUsedKey";
                other = key.index;
            }
            if (other >= 0)
            {
                int primary = PrimaryOf(slot);
                if (primary >= 0 ? other != primary : PrimaryOf(other) < 0) return "alreadyUsedKey";
                changes[other] = map[other] = map[slot];
            }
            changes[slot] = map[slot] = code;
            return null;
        }

        void NewButton(int button)
        {
            if (draft.gamepadMap.Any(pair => pair.Key != keyWanted && pair.Value == button)) refusal = "alreadyUsedKey"; else draft.gamepadMap[keyWanted] = button;
            DrawSettings();
        }
    }

    /// <summary>The web client's volume slider: 0 to 4778 of 5000, a press beside the thumb goes on by steps.</summary>
    sealed class WebSlider : MonoBehaviour, IPointerDownHandler, IPointerUpHandler, IDragHandler
    {
        const float Wide = 182, Most = 4778, Whole = 5000;
        float at, grab, pointer, next;
        int direction;
        RawImage gauge;
        RectTransform thumb;
        Action<float> changed;

        public static WebSlider Create(Transform parent, float x, float y, float value, Action<float> changed)
        {
            var box = WebUi.Box("Volume", parent, x + 20, y - 3, Wide, 20);
            box.gameObject.AddComponent<Image>().color = Color.clear;
            WebParts.Frame(box, "solo/settings-track", 0, 3, Wide, 14, 6);
            var slider = box.gameObject.AddComponent<WebSlider>();
            slider.gauge = WebUi.Draw(box, "solo/settings-gauge", 1, 4, 0, 12);
            (slider.at, slider.changed) = (value * Most, changed);
            slider.Show(false);
            return slider;
        }

        float Thumb => (int)(Wide * at / Whole);

        void Show(bool held)
        {
            gauge.rectTransform.sizeDelta = new Vector2(Thumb, 12);
            if (thumb) Destroy(thumb.gameObject);
            thumb = WebUi.Draw(transform, "solo/settings-thumb" + (held ? 2 : 3), Thumb, 0, 8, 20).rectTransform;
        }

        void Move(float to, bool held) { at = Mathf.Clamp(to, 0, Most); changed(at / Most); Show(held); }
        public void Step(int by) => Move(at + by, false);

        float Place(PointerEventData e)
        {
            RectTransformUtility.ScreenPointToLocalPointInRectangle((RectTransform)transform, e.position, e.pressEventCamera, out var local);
            return local.x;
        }

        public void OnPointerDown(PointerEventData e)
        {
            if (e.button != PointerEventData.InputButton.Left) return;
            pointer = Place(e);
            if (pointer >= Thumb && pointer <= Thumb + 8) { (direction, grab) = (2, pointer - Thumb); Show(true); return; }
            direction = pointer < Thumb ? -1 : 1;
            next = Time.unscaledTime + 0.3f;
            Step(direction * 222);
        }

        public void OnDrag(PointerEventData e) { pointer = Place(e); if (direction == 2) Move(Whole * (pointer - grab) / Wide, true); }
        public void OnPointerUp(PointerEventData _) { direction = 0; Show(false); }

        void Update()
        {
            if (direction is 0 or 2 || Time.unscaledTime < next) return;
            next = Time.unscaledTime + 0.077f;
            if (pointer >= Thumb && pointer <= Thumb + 8) direction = 0; else Step(direction * 500);
        }
    }

    sealed class KeyCursor : MonoBehaviour
    {
        void Update() => GetComponent<Image>().enabled = Time.unscaledTime % 1.002f < 0.501f;
    }
}
