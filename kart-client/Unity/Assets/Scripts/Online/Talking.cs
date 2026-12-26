using System;
using UnityEngine;

namespace KartClient
{
    /// <summary>The friends and chats (好友聊天系统, 聊天) of the account that is logged in: one connection from the login to the logout, for both interfaces.</summary>
    public partial class OnlinePages
    {
        /// <summary>null until they can be shown.</summary>
        private protected Messenger talks;
        string talker;

        void WatchTalks()
        {
            var lasting = new GameObject("Talks");
            UnityEngine.Object.DontDestroyOnLoad(lasting);
            lasting.AddComponent<Ticking>().tick = () =>
            {
                string name = server.LoggedIn && server.Me.onboarded ? server.Me.account.username : null;
                if (name != talker)
                {
                    talks?.Stop();
                    (talks, talker) = (null, name);
                    if (name != null) Open(name);
                }
                talks?.Pump();
                Talked();
            };

            async void Open(string name)
            {
                try { await SocialBook.Open(); await MyRoomBook.Open(); }
                catch (Exception error) { Debug.LogException(error); return; }
                if (name == talker) talks = new Messenger(server);
            }
        }

        /// <summary>Words by which a request to be friends is answered: at once when the other one had asked, too.</summary>
        private protected async Awaitable<string> Befriend(string nickname) =>
            (bool?)(await talks.Do("friends/request", ("nickname", nickname)))["accepted"] == true ? $"已和 {nickname} 成为好友。" : "完成申请好友";
    }
}
