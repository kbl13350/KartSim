using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in from school.json (tools/school2d.py)
    sealed class SchoolPictures
    {
        public Cover[] covers;
        /// <summary>The release's little windows: chase, speed, passed, bonus, count and timer.</summary>
        public Dictionary<string, ArtNode[]> panels;
        /// <summary>By course, which hint its events show.</summary>
        public Dictionary<string, Dictionary<string, string>> events;
        /// <summary>The written lines of the counter, with their left edge, width and height.</summary>
        public Dictionary<string, float[]> captions;
    }
#pragma warning restore 0649

    /// <summary>The pictures of the lessons and missions, from Resources/school. Computers and phones both use them.</summary>
    static class SchoolArt
    {
        static SchoolPictures data;
        public static SchoolPictures Data
        {
            get
            {
                if (data != null) return data;
                data = JsonConvert.DeserializeObject<SchoolPictures>(KartBase.Art.Load<TextAsset>("school/school").text);
                foreach (var cover in data.covers) cover.home = "school";
                return data;
            }
        }

        public static Cover Cover(string name) => Array.Find(Data.covers, cover => (cover.scene ?? cover.name) == name);
        /// <summary>The hint that a point of a course shows, or null.</summary>
        public static string Hint(string track, string name) => Data.events.TryGetValue(track, out var its) && its.TryGetValue(name, out string scene) ? scene : null;
        /// <summary>Made for the lessons alone, without rails.</summary>
        public static bool Alone(string track) => Data.events.ContainsKey(track);
    }

    /// <summary>
    /// What a mission shows over its race (license/mission-timer-panel.ts and story/chase-panel.ts of the web client): the time that is
    /// left, what is counted, prompts and hints. Its verdict is MissionShow's.
    /// </summary>
    sealed class MissionDisplay
    {
        const int WarnMs = 10_000;
        readonly RectTransform stage;
        readonly Sheet sheet;
        readonly CoverPlayer hint;
        readonly bool wide = WebUi.Wanted;
        double? left;
        readonly List<(string panel, int value, string caption)> counts = new();
        string playing;
        double playingSince;
        bool looped;

        public MissionDisplay(RaceHud hud)
        {
            if (wide) stage = WebUi.Box("Mission", hud.Over, 0, 0, 1600, 900);
            else
            {
                // The web's stage, whole and in the middle.
                stage = UiKit.At("Mission", hud.Over, UiKit.Center, Vector2.zero, new Vector2(1600, 900));
                var room = ((RectTransform)hud.Over).rect.size;
                float grown = Mathf.Min(room.x / 1600, room.y / 900);
                stage.localScale = new Vector3(grown, grown, 1);
            }
            sheet = new Sheet("Panels", stage);
            hint = new CoverPlayer("Hint", stage);
        }

        public void Remove() { if (stage) UnityEngine.Object.Destroy(stage.gameObject); }

        public void Clear()
        {
            (left, playing) = (null, null);
            counts.Clear();
        }

        /// <summary>null hides the timer.</summary>
        public void Time(double? left) => this.left = left;
        public void Count(string panel, double value, string caption = null) => counts.Add((panel, (int)Math.Clamp(Math.Round(value, MidpointRounding.AwayFromZero), 0, 999), caption));

        public static int LengthOf(string scene) => SchoolArt.Cover(scene)?.durationMs ?? 0;
        /// <summary>In place of what plays.</summary>
        public void Play(string scene, double at, bool looped = false) { if (scene != null && SchoolArt.Cover(scene) != null) (playing, playingSince, this.looped) = (scene, at, looped); }
        public string Playing => playing;
        public void Stop() => playing = null;

        static ArtNode[] Panel(string name) => SchoolArt.Data.panels[name];

        /// <summary>One of the release's little windows with its numbers; `picture`: another in place of a node's own.</summary>
        void Paint(string name, Func<string, bool> shown, Func<string, string> text, (string node, string picture, float[] at)? other = null)
        {
            var nodes = Panel(name);
            Span<bool> on = stackalloc bool[nodes.Length];
            for (int i = 0; i < nodes.Length; i++)
            {
                var node = nodes[i];
                if (!(on[i] = shown(node.name) && (i == 0 || node.parent < 0 || on[node.parent]))) continue;
                if (node.characters != null) sheet.Count(node.picture, node.characters, text(node.name), node.at[0], node.at[1]);
                else if (other is { } change && change.node == node.name) sheet.Draw(change.picture, change.at);
                else if (node.picture != null) sheet.Draw(node.picture, node.at[0], node.at[1], node.at[2], node.at[3], node.part is { } part ? new Rect(part[0], part[1], part[2] - part[0], part[3] - part[1]) : null);
            }
        }

        public void Show(double now)
        {
            sheet.Begin();
            if (left is { } ms)
            {
                int total = (int)Math.Floor(ms / 10);
                string[] digits = { Math.Min(99, total / 6000).ToString("00"), (total / 100 % 60).ToString("00"), (total % 100).ToString("00") };
                bool warn = ms <= WarnMs;
                Paint("timer", name => name != (warn ? "lefttime" : "lefttimered"), name => digits[name == "min" ? 0 : name == "sec" ? 1 : 2]);
            }
            foreach (var (panel, value, caption) in counts)
            {
                (string, string, float[])? line = null;
                if (caption != null && SchoolArt.Data.captions.TryGetValue(caption, out var at)) line = ("missionText", caption, new[] { at[0], Panel("count")[3].at[1], at[1], at[2] });
                Paint(panel, _ => true, _ => value.ToString(), line);
            }
            counts.Clear();
            sheet.End();
            if (playing != null && now - playingSince >= LengthOf(playing)) { if (looped) playingSince = now; else playing = null; }
            if (playing != null) hint.Show(playing, now - playingSince, 1); else hint.Hide();
        }
    }
}
