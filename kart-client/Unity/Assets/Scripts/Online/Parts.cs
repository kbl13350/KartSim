using System;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// Where the parts of the multiplayer game find each other. Each part puts its own factory in, from a method of its own with
    /// [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]; a part that is missing stays null.
    /// </summary>
    public static class Parts
    {
        /// <summary>net: the way into the lobby. Made once, see <see cref="Lobby"/>.</summary>
        public static Func<ILobby> NewLobby;
        /// <summary>hud: what a race shows over the picture. Begin comes when the loading is over, End when the player goes back to the room.</summary>
        public static Func<IRaceDisplay> NewDisplay;
        /// <summary>hud: the slots, warnings and cards of an item race.</summary>
        public static Func<IItemDisplay> NewItemDisplay;
        /// <summary>scene: the items in the scene; made after the track is built.</summary>
        public static Func<IRaceView, TrackView, IItemScene> NewItemScene;
        /// <summary>scene: fetches what the items of a race on this track (its id, the server's address, progress) need, before the scene is made.</summary>
        public static Func<string, string, Action<float>, Awaitable> LoadItemScene;
        /// <summary>item: the item race of this player; made after the physics and the scene. The display may be null.</summary>
        public static Func<IRaceView, IItemPhysics, IItemScene, IItemDisplay, IItemRace> NewItemRace;
        /// <summary>lobby: shows the room (or the lobby, when the player is in no room) again after a race; the text tells why it ended, or null.</summary>
        public static Action<string> BackToRoom;
        /// <summary>race: what is under way, or null. For what does not get it handed over.</summary>
        public static IRaceView Race;

        static ILobby lobby;
        /// <summary>The one way into the lobby, null without the net part.</summary>
        public static ILobby Lobby => lobby ??= NewLobby?.Invoke();
    }
}
