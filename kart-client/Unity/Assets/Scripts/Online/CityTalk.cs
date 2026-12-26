using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>What is said on a line of 卡丁城 and what the game tells there (race-chat-overlay.ts with the scopes of city-connection.ts).</summary>
    sealed class CityTalk
    {
        const float Shown = 5;
        const int Kept = 32, Newest = 8, MostNotices = 3, MostLines = 5;
        public static readonly (string id, string label, string hint)[] Channels = { ("city", "全城", "发给当前线路的所有玩家"), ("near", "附近", "发给周围的玩家") };

        readonly List<(string text, int color, int sign, float until)> said = new(), notices = new();
        readonly List<(string text, int color, int sign)> shown = new();
        bool sending;

        public int Channel;

        public void Hear(string name, string text, bool own, string channel = null, bool phone = false)
        {
            text = RoomModes.Spoken(text, out _);
            if (text == "") return;
            string label = Channels.FirstOrDefault(one => one.id == channel).label is { } its ? $"[{its}] " : "";
            said.Add(($"{label}{name} : {text}", own ? 0xa3ff2a : 0xffffff, phone ? label.Length : -1, Time.unscaledTime + Shown));
            if (said.Count > Kept) said.RemoveAt(0);
        }

        public void Notice(string text)
        {
            notices.Add((text, 0xffd200, -1, Time.unscaledTime + Shown));
            if (notices.Count > MostNotices) notices.RemoveAt(0);
        }

        /// <summary>What stands there now, the game's own words last; `sign`: at which letter that of a player at a phone goes, -1 for none.</summary>
        public IReadOnlyList<(string text, int color, int sign)> Lines
        {
            get
            {
                float now = Time.unscaledTime;
                said.RemoveAll(line => line.until <= now);
                notices.RemoveAll(line => line.until <= now);
                shown.Clear();
                for (int i = Mathf.Max(0, said.Count - Newest); i < said.Count; i++) shown.Add((said[i].text, said[i].color, said[i].sign));
                foreach (var one in notices) shown.Add((one.text, one.color, -1));
                if (shown.Count > MostLines) shown.RemoveRange(0, shown.Count - MostLines);
                return shown;
            }
        }

        public async void Say(CityLink link, string text)
        {
            text = text.Trim();
            if (text == "" || sending) return;
            sending = true;
            try { await link.Ask("city-chat", new() { ["text"] = text, ["channel"] = Channels[Channel].id }); }
            catch (LobbyException refused) { Notice(refused.Message is "CHAT_RATE_LIMIT" or "CHAT_MUTED" ? "发送过快，请稍后重试。" : $"卡丁城聊天发送失败：{refused.Message}"); }
            finally { sending = false; }
        }
    }
}
