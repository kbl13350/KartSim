using System;
using System.Linq;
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
                if (!askingToJoin && talks?.HasInvite == true && CanAskToJoin() && talks.NextInvite() is { } invite) Consider(talks, invite);
            };

            async void Open(string name)
            {
                try { await SocialBook.Open(); await MyRoomBook.Open(); }
                catch (Exception error) { Debug.LogException(error); return; }
                if (name == talker) talks = new Messenger(server);
            }
        }

        private protected void InviteFriend(Contact friend)
        {
            if (Room == null) { Tell("请先进入多人房间。"); return; }
            if (RoomGames.Tier(Room.gameplay)) { Tell("等级赛房间不能邀请好友。"); return; }
            if (Room.phase != "open") { Tell(Lobby.Tell("ROOM_RACING")); return; }
            if (Room.members.Length >= Room.capacity) { Tell(Lobby.Tell("ROOM_FULL")); return; }
            if (talks?.Friend(friend.accountId)?.Here != true) { Tell("好友已离线。"); return; }
            string room = Room.roomId;
            Run(async () =>
            {
                try
                {
                    await server.Talk("room-invite", ("accountId", friend.accountId), ("roomId", room));
                    if (Room?.roomId == room) Tell("已发送邀请信息。");
                }
                catch (ServerException refused) when (!refused.EndsLogin)
                {
                    Tell(refused.Code switch
                    {
                        "FRIEND_OFFLINE" => "好友已离线。",
                        "GAME_INVITES_BLOCKED" => "对方不接收游戏邀请。",
                        "NOT_FRIENDS" => "对方已经不是你的好友。",
                        "ALREADY_IN_ROOM" => "该好友已在房间中。",
                        "TIER_MATCH_ONLY" => "等级赛房间不能邀请好友。",
                        "ROOM_FULL" or "ROOM_RACING" or "ROOM_NOT_FOUND" or "ROTATION_CLOSED" => Lobby.Tell(refused.Code),
                        _ => Messenger.Text(refused).Replace("|", ""),
                    });
                }
            });
        }

        // Hold a short-lived invitation until a menu is idle. Never replace another dialog, a race or a room.
        bool askingToJoin;
        bool CanAskToJoin() => page && page.gameObject.activeInHierarchy && !dialog && !busy && !working && !opening &&
            Room == null && !TierBlocked && (multi ? page == lobbyPage && lobby.Connected : menus.AtHome || page == socialPage) && CanInterrupt;

        private protected virtual bool CanInterrupt => !socialSay || !socialSay.isFocused;

        async void Consider(Messenger owner, RoomInvite invite)
        {
            askingToJoin = true;
            try
            {
                var origin = page;
                bool Valid() => owner == talks && owner.Current(invite) && origin && origin == page && page.gameObject.activeInHierarchy && Room == null;
                string name = invite.nickname.Replace('|', '｜'), room = invite.roomName.Replace('|', '｜');
                string question = GameLanguage.Translate($"{name} 邀请你加入房间|「{room}」");
                if (invite.locked) question += "|" + GameLanguage.Translate("需要输入房间密码");
                if (!await AcceptInvite(question, Valid) || !Valid() || !CanAskToJoin()) return;

                if (!multi)
                {
                    var category = RoomModes.All.FirstOrDefault(one => one.gameplay == invite.gameplay);
                    if (category?.Playable != true) { Tell(Lobby.Tell("CLIENT_UPDATE_REQUIRED")); return; }
                    OpenRooms(category.id);
                    var list = lobbyPage;
                    while (multi && opening && page == list) await Awaitable.NextFrameAsync();
                    if (!multi || page != list || owner != talks || !CanAskToJoin()) return;
                }
                Join(new RoomLine { roomId = invite.roomId, gameplay = invite.gameplay, locked = invite.locked }, invite);
            }
            finally { askingToJoin = false; }
        }

        /// <summary>Words by which a request to be friends is answered: at once when the other one had asked, too.</summary>
        private protected async Awaitable<string> Befriend(string nickname) =>
            (bool?)(await talks.Do("friends/request", ("nickname", nickname)))["accepted"] == true ? $"已和 {nickname} 成为好友。" : "完成申请好友";
    }
}
