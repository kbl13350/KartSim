using System;
using UnityEngine;

namespace KartClient
{
    /// <summary>Entered exclusively by Kart.Base after it has chosen this assembly, its art and its physics.</summary>
    public static class GameStart
    {
        public static void Begin()
        {
            var camera = Camera.main;
            if (!camera) throw new InvalidOperationException("启动场景缺少主摄像机");
            GameLanguage.Start();
            Lobby.Register();
            OnlinePages.RegisterRooms();
            ItemScene.Register();
            ItemRace.Register();
            RaceNews.Register();
            KartStage.ClearPages();
            var game = new GameObject("Game").AddComponent<RaceGame>();
            game.SetCamera(camera);
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            DevReplay.Run();
            DevDisplay.Run();
            DevEffects.Run();
            DevItemRace.Begin();
            DevItems.Run();
            DevKsv.Run();
            DevLeave.Run();
            DevNet.Run();
            DevPortraits.Run();
            DevRace.Run();
            DevRiders.Run();
            DevRivals.Run();
            DevRoom.Run();
            DevSound.Begin();
            DevSounds.Run();
            DevSpeeds.Run();
            DevTacho.Run();
            DevTrackShow.Run();
            DevTracks.Run();
            DevWear.Run();
            // Screenshot tests may have removed the game along with the title page.
            if (KartBase.Files.DevFolder != null)
            {
                if (!game) KartBase.Updates.Running();
                else if (!game.isActiveAndEnabled) game.FirstPageReady();
            }
#endif
        }
    }
}
