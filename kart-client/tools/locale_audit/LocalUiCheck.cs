#if UNITY_EDITOR
using System;
using System.Linq;
using System.IO;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.EventSystems;
namespace KartClient
{
    public sealed partial class Server
    {
        public void TestFill() => me = new Account{ account = new AccountInfo{username="Settings", nickname="设置"}, progress = new Progress{level=1, gloveName="白手套"}, stats = new RaceStats(), wallet = new Wallet(), onboarded = true };
    }
    public partial class OnlinePages
    {
        public void TestAccount(){ server.TestFill(); ShowAccount(); }
        public void TestMobile() => ShowTitle();
    }
    sealed partial class DesktopPages
    {
        public void TestSettings() { if (!page) page=desk.Open(null); ShowSettings(); }
        public void TestSelector() => LanguageBox(page);
        public void TestLogin(){ Start(); ShowLogin(); }
        public void TestEscape() => closing();
    }
    public static class LocalUiCheck
    {
        public static void Begin()
        {
            UnityEditor.SceneManagement.EditorSceneManager.NewScene(UnityEditor.SceneManagement.NewSceneSetup.EmptyScene,UnityEditor.SceneManagement.NewSceneMode.Single);
            UnityEditor.EditorApplication.EnterPlaymode();
        }
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void CheckInPlay()
        {
            string root = Environment.GetEnvironmentVariable("KART_UI_SMOKE");
            if (!string.IsNullOrEmpty(root)) Run(root);
        }
        static void Snap(string file)
        {
            var canvas=root.GetComponent<Canvas>();
            var cam=new GameObject("Preview").AddComponent<Camera>();
            cam.orthographic=true;
            cam.backgroundColor=new Color(0.12f,0.23f,0.46f);
            cam.clearFlags=CameraClearFlags.SolidColor;
            var rt=RenderTexture.GetTemporary(1600,900,24);
            cam.targetTexture=rt;
            canvas.renderMode=RenderMode.ScreenSpaceCamera;
            canvas.worldCamera=cam;
            Canvas.ForceUpdateCanvases();
            cam.Render();
            var prior=RenderTexture.active;
            RenderTexture.active=rt;
            var image=new Texture2D(1600,900,TextureFormat.RGB24,false);
            image.ReadPixels(new Rect(0,0,1600,900),0,0);
            image.Apply();
            File.WriteAllBytes("../"+file+".png",image.EncodeToPNG());
            RenderTexture.active=prior;
            canvas.renderMode=RenderMode.ScreenSpaceOverlay;
            canvas.worldCamera=null;
            cam.targetTexture=null;
            RenderTexture.ReleaseTemporary(rt);
            UnityEngine.Object.Destroy(image);
            UnityEngine.Object.Destroy(cam.gameObject);
        }
        public static string Result = "init";
        static GameObject root;
        static void Check(bool valid,string label) { if(!valid)throw new Exception(label); Result += "\nOK " + label; }
        static async Awaitable Click(string key) {
            var button=root.GetComponentsInChildren<Button>().LastOrDefault(b=>b.name==key);
            if(!button)throw new Exception("button: "+key);
            button.onClick.Invoke();
            await Awaitable.NextFrameAsync();
            await Awaitable.NextFrameAsync();
        }
        static bool Has(string key) => root.GetComponentsInChildren<Text>().Any(t=>t.text==key);
        // Exercise the real window renderer. Count all captions including hidden states separately.
        static void Windows(string locale)
        {
            var rows = new System.Collections.Generic.List<string> { "Window\tText\tUntranslated\tRender" };
            var missing = new System.Collections.Generic.List<string>();
            foreach (string dir in Directory.GetDirectories(WebUi.Folder).OrderBy(s => s))
            {
                string name = Path.GetFileName(dir);
                string path = Path.Combine(dir, name + ".json");
                if (!File.Exists(path)) continue;
                var json = Newtonsoft.Json.Linq.JToken.Parse(File.ReadAllText(path));
                if (!(json is Newtonsoft.Json.Linq.JObject book) || !(book["trees"] is Newtonsoft.Json.Linq.JObject trees)) continue;
                var windows = WebWindows.Of(name);
                foreach (var prop in trees.Properties())
                {
                    string id = name + "/" + prop.Name;
                    int before = missing.Count, count = 0;
                    void Observe(string source)
                    {
                        if (source == null || !System.Text.RegularExpressions.Regex.IsMatch(source, @"[一-龥]")) return;
                        count++;
                        string translated = GameLanguage.Translate(source);
                        if (System.Text.RegularExpressions.Regex.IsMatch(translated, @"[一-龥]")) missing.Add(id + "\t" + source + "\t" + translated);
                    }
                    void Walk(WebNode node)
                    {
                        Observe(node.text);
                        if (node.strings != null) foreach (var text in node.strings.Values) Observe(text);
                        foreach (var child in node.parts ?? Array.Empty<WebNode>()) Walk(child);
                    }
                    var view = windows[prop.Name];
                    Walk(view);
                    var board = Easel.On(root.transform, id, b => b.Tree(view, new Easel.Hooks {
                        plain = true,
                        // DesktopGacha.Digits supplies the missing sprite metrics for both counters.
                        draw = (control, part, rect) =>
                        {
                            if (id != "lottery/gacha" || part.kind != "CharPanel") return false;
                            float x = rect.x;
                            foreach (char digit in part.text)
                            {
                                b.Art("num", x, rect.y, 16, 28, new Rect((digit - '0') * 16, 0, 16, 28));
                                x += 16;
                            }
                            return true;
                        }
                    }));
                    board.from = windows;
                    string result = "ok";
                    try { board.Now(); }
                    catch (Exception error) { result = error.GetType().Name; missing.Add(id + "\t" + error); }
                    board.gameObject.SetActive(false);
                    UnityEngine.Object.Destroy(board.gameObject);
                    rows.Add($"{id}\t{count}\t{missing.Count - before}\t{result}");
                }
            }
            if (rows.Count < 147) throw new InvalidDataException("Incomplete webui window export");
            File.WriteAllLines("../windows-" + locale + ".tsv", rows);
            File.WriteAllLines("../issues-" + locale + ".txt", missing);
            Result += $"\n{locale} windows {rows.Count - 1}, issues {missing.Count}";
        }

        static int Pixels(Texture2D source)
        {
            var target = RenderTexture.GetTemporary(source.width, source.height);
            var prev = RenderTexture.active;
            Graphics.Blit(source, target);
            RenderTexture.active = target;
            var copy = new Texture2D(source.width, source.height, TextureFormat.RGBA32, false);
            copy.ReadPixels(new Rect(0, 0, copy.width, copy.height), 0, 0);
            int result = 17;
            unchecked { foreach (byte value in copy.GetRawTextureData()) result = 31 * result + value; }
            UnityEngine.Object.Destroy(copy);
            RenderTexture.active = prev;
            RenderTexture.ReleaseTemporary(target);
            return result;
        }
        static void Digest(string name){
            var labels=root.GetComponentsInChildren<Text>();
            File.WriteAllText("../"+name+".txt",string.Join("\n",labels.Select(t=>$"{t.text} | {t.font?.name} {t.fontSize}x{t.rectTransform.rect.width} / {t.preferredWidth}").ToArray()));
        }
        public static async void Run(string folder) {
            string prior=PlayerPrefs.GetString("kartsim.language",""); bool had=PlayerPrefs.HasKey("kartsim.language");
            try{
                Result = "testing";
                typeof(KartBase.Files).GetProperty("DevFolder").SetValue(null,folder);
                KartBase.Art.Open(null);
                Server.Place = "test.temporary.language";
                PlayerPrefs.DeleteKey("kartsim.language");
                GameLanguage.Start();
                Check(GameLanguage.Index==0,"default Chinese");
                await GameLanguage.Load();
                await LocaleArt.OpenCards();
                var badge = LocaleArt.Touch("race/applied");
                int originalBadge = Pixels(badge);
                var garage = new PicturePak("garage.pak");
                await garage.Open();
                var tutorial = garage["tutorial-img_floterPopup_01"];
                int originalTutorial = Pixels(tutorial);
                root=new GameObject("Test", typeof(RectTransform),typeof(Canvas));
                var canvas=root.GetComponent<Canvas>();
                canvas.renderMode=RenderMode.ScreenSpaceOverlay;
                root.AddComponent<CanvasScaler>().uiScaleMode=CanvasScaler.ScaleMode.ScaleWithScreenSize;
                root.GetComponent<CanvasScaler>().referenceResolution=new Vector2(1600,900);
                _ = new GameObject("Events",typeof(EventSystem));
                var menus=new DesktopMenus(root.transform);
                var desk = new DesktopPages(menus,()=>{});
                desk.TestSettings();
                await Awaitable.NextFrameAsync();
                Check(Has("语言") && Has("English") && Has("中文") && Has("한국어"),"three languages in desktop settings");
                Check(root.GetComponentsInChildren<Text>().First(t=>t.text=="한국어").font.HasCharacter('국'),"Korean font is bundled");
                Snap("settings-zh");
                var field = UiKit.Field(root.transform,UiKit.Center, Vector2.zero, new Vector2(240,44),"密码"); field.text = "设置";
                var word = WebUi.Say(root.transform,"登录",0,0,90,35,18,0xffffff);
                var shared = WebUi.Picture("solo/settings-ok");
                await Click("English");
                Check(GameLanguage.Index==0,"desktop selection pending");
                await Click("取消");
                Check(GameLanguage.Index==0 && !PlayerPrefs.HasKey("kartsim.language"),"cancel does not persist");
                desk.TestSettings(); await Click("한국어"); desk.TestEscape(); await Awaitable.NextFrameAsync();
                Check(GameLanguage.Index==0 && !PlayerPrefs.HasKey("kartsim.language"),"Escape cancels");
                desk.TestSettings(); await Click("English"); await Click("确定");
                Check(GameLanguage.Translate("3 场，2 胜，1 次前三") == "Races 3 · Wins 2 · Podiums 1","translated summary");
                Check(GameLanguage.Translate("<color=#fff>设置</color>")=="<color=#fff>Settings</color>","coloured label");
                Check(GameLanguage.Index==1 && word.text!= "登录" && word.text==GameLanguage.Translate("登录"),"English confirmation and live refresh");
                int englishBadge = Pixels(badge), englishTutorial = Pixels(tutorial);
                Check(englishBadge != originalBadge && englishTutorial != originalTutorial, "English HUD and tutorial pixels");
                Check(field.text=="设置" && field.textComponent.text=="设置","typing preserved");
                Check(shared == WebUi.Picture("solo/settings-ok") && WebUi.PathOf("solo/settings-ok.png").Contains("/en/"),"existing texture switches to English");
                desk.TestSettings(); await Awaitable.NextFrameAsync(); Digest("settings-en");
                field.gameObject.SetActive(false); word.gameObject.SetActive(false);
                Snap("settings-en");
                await Click("变更设置"); Snap("options-en");
                await Click("按键设定"); Snap("keys-en");
                await Click("快速回复"); Snap("replies-en");
                await Click("显示/音量");
                Check(Has("Language"), "All four English tabs returned to display");
                word.gameObject.SetActive(true);
                Check(Has("Language"),"English settings header");
                await Click("한국어"); await Click("变更设置"); await Click("确定");
                GameLanguage.Start();
                Check(GameLanguage.Index==2 && PlayerPrefs.GetString("kartsim.language")=="ko" && word.text=="로그인","restart with Korean");
                Check(Resources.Load<Font>("BootKorean").HasCharacter('중') && word.font.HasCharacter('인') && word.cachedTextGenerator.vertexCount>0,"Korean login renders");
                desk.TestSettings(); await Awaitable.NextFrameAsync(); Digest("settings-ko");
                word.gameObject.SetActive(false); Snap("settings-ko"); word.gameObject.SetActive(true);
                var title = GameLanguage.Translate("城镇 高速公路");
                Check(GameLanguage.Translate("城镇 高速公路   3 圈")==title+"   3바퀴", "Korean mobile track and laps");
                Check(GameLanguage.Translate("正在下载赛道  城镇 高速公路（3.5 MB）")=="트랙 다운로드 중: "+title+" (3.5 MB)", "Korean track download");
                Check(GameLanguage.Translate("撞晕 设置").Contains("设置"), "dynamic player names stay literal");
                Check(Pixels(badge) != englishBadge && Pixels(tutorial) != englishTutorial, "Korean HUD and tutorial pixels");
                Check(Has("언어"),"Korean settings header");
                await Click("变更设置"); Snap("options-ko");
                await Click("快速回复"); Snap("replies-ko");
                await Click("按键设定"); Digest("keys-ko"); word.gameObject.SetActive(false); Snap("keys-ko"); word.gameObject.SetActive(true);
                await Click("取消"); desk.TestSelector(); await Click("Language"); await Click("◦中文");
                Check(GameLanguage.Index==0 && word.text=="登录","desktop dropdown back to Chinese");
                Check(Pixels(badge) == originalBadge && Pixels(tutorial) == originalTutorial, "Original HUD and tutorial restored");
                desk.TestLogin(); await Awaitable.NextFrameAsync();
                var typed = root.GetComponentsInChildren<InputField>().First(x => x.name=="账号名");
                typed.text="a123";
                await Click("Language"); await Click("◦English"); Digest("login-en");
                Check(Has("Sign in") && typed.text == "a123", "English login without losing account");
                await Click("Language"); await Click("◦한국어"); Digest("login-ko");
                Check(Has("로그인") && typed.text == "a123", "Korean login without losing account");
                await Click("Language"); await Click("◦中文");
                Check(Has("登录") && typed.text=="a123", "Chinese login restored");
                UnityEngine.Object.Destroy(root); await Awaitable.NextFrameAsync();
                root=new GameObject("Mobile",typeof(RectTransform),typeof(Canvas));
                root.GetComponent<Canvas>().renderMode=RenderMode.ScreenSpaceOverlay;
                root.AddComponent<CanvasScaler>().uiScaleMode=CanvasScaler.ScaleMode.ScaleWithScreenSize;
                root.GetComponent<CanvasScaler>().referenceResolution=new Vector2(1600,900);
                var phone=OnlinePages.Create(new Menus(root.transform,true),()=>{});
                phone.TestMobile(); await Click("English"); Digest("phone-en");
                Check(GameLanguage.Index==1 && Has(GameLanguage.Translate("登录")),"English on mobile");
                phone.TestAccount(); await Click("한국어"); Digest("account-ko"); Snap("account-ko");
                Check(GameLanguage.Index==2 && Has("언어") && Has("设置"),"mobile account with unmodified nickname");
                await Click("English"); Snap("account-en"); await Click("中文");
                Check(GameLanguage.Index==0 && Has("我的账号"),"mobile back to Chinese");
                GameLanguage.Select(1); await Awaitable.NextFrameAsync(); Windows("en");
                GameLanguage.Select(2); await Awaitable.NextFrameAsync(); Windows("ko");
                GameLanguage.Select(0);
                Check(File.ReadAllText("../issues-en.txt") == "" && File.ReadAllText("../issues-ko.txt") == "", "Window checks");
                Result+="\nPASS";
            } catch(Exception e){Result+="\nFAIL "+e.ToString();}
            finally{ if(had)PlayerPrefs.SetString("kartsim.language",prior);else PlayerPrefs.DeleteKey("kartsim.language");PlayerPrefs.DeleteKey(GameOptions.Place);PlayerPrefs.Save(); }
            File.WriteAllText("../screen-test.txt",Result);
            UnityEditor.EditorApplication.Exit(Result.Contains("PASS") ? 0 : 1);
        }
    }
}
#endif
