#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem;
using UnityEngine.InputSystem.LowLevel;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// Development builds only: several clients played from outside. -dev-steps folder: does the lines of folder/do.txt as they are added
    /// and answers each with a line in folder/log.txt. press words | name n words | type field=text | say text | key F5 | hover words | mouse x y [down] (on the web client's stage) | auto ms (the start by itself, so far on) | drive route | results seconds (as DevRace) | bots code (for the players of .work/bots.mjs) | wait 2 | see words |
    /// gone words | shot file | texts | quit. In a text $PASS is a password made up for this run.
    /// </summary>
    static class DevRoom
    {
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static async void Run()
        {
            var arguments = Environment.GetCommandLineArgs();
            int given = Array.IndexOf(arguments, "-dev-steps");
            if (given < 0) return;
            string folder = arguments[given + 1], secret = Environment.GetEnvironmentVariable("KART_DEV_SECRET") ?? Guid.NewGuid().ToString("N")[..12];
            string steps = Path.Combine(folder, "do.txt"), log = Path.Combine(folder, "log.txt");
            Server.Place = $"dev{System.Diagnostics.Process.GetCurrentProcess().Id}";
            Application.runInBackground = true;
            DriveInput.ForceTouch = Array.IndexOf(arguments, "-dev-touch") >= 0;
            InputSystem.settings.backgroundBehavior = InputSettings.BackgroundBehavior.IgnoreFocus;
            Application.logMessageReceived += (text, trace, kind) => { if (kind is LogType.Exception or LogType.Error) File.AppendAllText(log, $"ERROR {text} {trace.Split('\n')[0]}\n"); };
            for (int done = 0; ;)
            {
                await Awaitable.NextFrameAsync();
                var lines = File.Exists(steps) ? File.ReadAllLines(steps) : Array.Empty<string>();
                if (lines.Length <= done) continue;
                string line = lines[done++].Trim();
                // Without what a line with ! does the rest is no use.
                bool must = line.StartsWith("! ");
                if (must) line = line[2..];
                int gap = line.IndexOf(' ');
                string verb = gap < 0 ? line : line[..gap], rest = gap < 0 ? "" : line[(gap + 1)..].Replace("$PASS", secret), answer = "ok";
                try
                {
                    switch (verb)
                    {
                        case "press": await Press(rest); break;
                        case "name": { var parts = rest.Split(' ', 2); await PressName(parts[1], int.Parse(parts[0])); break; }
                        case "type": Type(rest[..rest.IndexOf('=')], rest[(rest.IndexOf('=') + 1)..]); break;
                        case "key": await Key(rest); break;
                        case "hover": Hover(rest); break;
                        case "mouse": { var at = rest.Split(' ').Select(float.Parse).ToArray(); InputSystem.QueueStateEvent(Mouse.current, new MouseState { position = new Vector2(at[0] * Screen.width / 1600, (900 - at[1]) * Screen.height / 900), buttons = (ushort)(at.Length > 2 ? 1 : 0) }); break; }
                        case "cut": ((System.Net.WebSockets.WebSocket)Hidden(Hidden(Parts.Lobby, "lobby"), "socket")).Abort(); break;
                        case "wheel": { var at = rest.Split(' ').Select(float.Parse).ToArray(); InputSystem.QueueStateEvent(Mouse.current, new MouseState { position = new Vector2(at[0] * Screen.width / 1600, (900 - at[1]) * Screen.height / 900), scroll = new Vector2(0, at[2]) }); break; }
                        case "say": { var input = UnityEngine.Object.FindObjectsByType<InputField>().First(one => one.name == "Talk"); input.text = rest; input.onSubmit.Invoke(rest); break; }
                        case "bots": answer = await (await new System.Net.Http.HttpClient().PostAsync("http://127.0.0.1:8990", new System.Net.Http.StringContent(rest))).Content.ReadAsStringAsync(); break;
                        case "drive": MultiRace.DevKeys = (Func<MultiRace, double, KartKeys>)typeof(DevRace).GetMethod("Driver", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static).Invoke(null, new object[] { rest }); break;
                        case "near": await Until(() => MultiRace.DevCurrent.DevNear() < float.Parse(rest), 200); answer = $"{MultiRace.DevCurrent.DevNear():0} m"; break;
                        case "where": answer = MultiRace.DevCurrent.DevWhere(); break;
                        case "auto": Parts.Lobby.Room.autoStartAt = Parts.Lobby.ServerNow + 9001 - double.Parse(rest); break;
                        case "wait": for (float end = Time.realtimeSinceStartup + float.Parse(rest); Time.realtimeSinceStartup < end;) await Awaitable.NextFrameAsync(); break;
                        // The lengths of the pictures of so many seconds: the middle one, the hundredth longest and the longest.
                        case "frames":
                        {
                            var spans = new List<float>();
                            for (float end = Time.realtimeSinceStartup + float.Parse(rest); Time.realtimeSinceStartup < end;) { await Awaitable.NextFrameAsync(); spans.Add(Time.unscaledDeltaTime * 1000); }
                            spans.Sort();
                            answer = $"{spans.Count} pictures, {spans[spans.Count / 2]:0.0} ms, {spans[^(spans.Count / 100 + 1)]:0.0} ms, {spans[^1]:0.0} ms";
                            break;
                        }
                        case "see": await Until(() => Sees(rest), 90); break;
                        case "race": await Until(() => MultiRace.DevCurrent?.RaceMs >= int.Parse(rest), 120); break;
                        case "results": await Until(() => MultiRace.DevOver, int.Parse(rest)); break;
                        case "gone": await Until(() => !Sees(rest), 90); break;
                        case "shot": await Awaitable.EndOfFrameAsync(); ScreenCapture.CaptureScreenshot(Path.Combine(folder, rest)); for (int i = 0; i < 4; i++) await Awaitable.NextFrameAsync(); break;
                        case "texts": answer = string.Join(" | ", UnityEngine.Object.FindObjectsByType<Text>().Where(text => text.isActiveAndEnabled && text.text != "").Select(text => text.text.Replace('\n', '/'))); break;
                        case "quit":
                            foreach (string key in new[] { ".address", ".token", ".track" }) PlayerPrefs.DeleteKey(Server.Place + key);
                            PlayerPrefs.Save();
                            Application.Quit();
                            break;
                        case "city": answer = await DevCity.Step(rest); break;
                        default: answer = "FAILED unknown step"; break;
                    }
                }
                catch (Exception error) { answer = "FAILED " + error.Message; if (error is NullReferenceException) File.AppendAllText(log, "ERROR " + error + "\n"); }
                File.AppendAllText(log, $"{done} {verb} {(verb == "type" ? rest.Split('=')[0] : rest)}: {answer}\n");
                if (must && answer.StartsWith("FAILED")) Application.Quit();
            }
        }

        static bool Sees(string words) => UnityEngine.Object.FindObjectsByType<Text>().Any(text => text.isActiveAndEnabled && text.text.Contains(words));
        static string Words(Component of) => string.Join(" ", of.GetComponentsInChildren<Text>().Select(text => text.text));

        static object Hidden(object from, string field) => from.GetType().GetField(field, System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance).GetValue(from);

        static async Awaitable Until(Func<bool> met, float seconds = 5)
        {
            for (float end = Time.realtimeSinceStartup + seconds; !met();)
            {
                if (Time.realtimeSinceStartup > end) throw new Exception("waited in vain");
                await Awaitable.NextFrameAsync();
            }
            for (int i = 0; i < 3; i++) await Awaitable.NextFrameAsync();
        }

        static IEnumerable<Button> Buttons => UnityEngine.Object.FindObjectsByType<Button>().Where(button => button.isActiveAndEnabled && button.interactable && Reached(button));

        static async Awaitable Press(string words)
        {
            Button Find() => Buttons.Where(button => button.name == words || Words(button).Contains(words)).OrderBy(button => button.name == words ? 0 : Words(button).Length).FirstOrDefault();
            // One of a long list is scrolled to first.
            if (!Find() && UnityEngine.Object.FindObjectsByType<Button>().FirstOrDefault(button => button.isActiveAndEnabled && Words(button) == words) is { } hidden && hidden.GetComponentInParent<ScrollRect>() is { content: { } content } scroll)
                content.position += Vector3.up * (((RectTransform)scroll.transform).TransformPoint(((RectTransform)scroll.transform).rect.center).y - hidden.transform.position.y);
            await Until(() => Find());
            Find().onClick.Invoke();
        }

        static async Awaitable PressName(string name, int index)
        {
            Button[] Find() => Buttons.Where(button => button.name == name).OrderBy(button => -Mathf.Round(button.transform.position.y)).ThenBy(button => button.transform.position.x).ToArray();
            await Until(() => Find().Length > index);
            Find()[index].onClick.Invoke();
        }

        static bool Reached(Button button)
        {
            var corners = new Vector3[4];
            ((RectTransform)button.transform).GetWorldCorners(corners);
            // Some reach beyond the edge of the screen.
            for (int i = 0; i < 4; i++) corners[i] = new Vector3(Mathf.Clamp(corners[i].x, 0, Screen.width), Mathf.Clamp(corners[i].y, 0, Screen.height));
            var hits = new List<RaycastResult>();
            EventSystem.current.RaycastAll(new PointerEventData(EventSystem.current) { position = (corners[0] + corners[2]) / 2 }, hits);
            return hits.Count > 0 && hits[0].gameObject.GetComponentInParent<Button>() == button;
        }

        static void Hover(string words)
        {
            var at = UnityEngine.Object.FindObjectsByType<Selectable>().Where(one => one.isActiveAndEnabled && (one.name == words || Words(one).Contains(words))).OrderBy(one => one.name == words ? 0 : Words(one).Length).First();
            var corners = new Vector3[4];
            ((RectTransform)at.transform).GetWorldCorners(corners);
            InputSystem.QueueStateEvent(Mouse.current, new MouseState { position = (Vector2)(corners[0] + corners[2]) / 2 });
        }

        static void Type(string field, string text)
        {
            var input = UnityEngine.Object.FindObjectsByType<InputField>().Where(one => one.isActiveAndEnabled && one.name.StartsWith(field)).OrderBy(one => one.name.Length).First();
            input.text = text;
            input.onEndEdit.Invoke(text);
        }

        static async Awaitable Key(string name)
        {
            var state = new KeyboardState();
            foreach (string one in name.Split('+')) state.Set(Enum.Parse<Key>(one), true);
            InputSystem.QueueStateEvent(Keyboard.current, state);
            for (int i = 0; i < 3; i++) await Awaitable.NextFrameAsync();
            InputSystem.QueueStateEvent(Keyboard.current, new KeyboardState());
            await Awaitable.NextFrameAsync();
        }
    }
}
#endif
