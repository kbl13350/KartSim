using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// The end of a race with a task (story/mission-result-action.ts of the web client): 成功 or 失败 with smoke over the race, and its
    /// sound. Both are still and empty for two seconds, while 完成 or 未完成 is shown.
    /// </summary>
    sealed class MissionShow : MonoBehaviour
    {
        public const float Seconds = 3;
        CoverPlayer player;
        string scene;
        PageSounds.Kind sound;
        float age;

        public static GameObject Show(RaceHud hud, bool won)
        {
            // The scene lies on the game's stage of 800 x 600 and is cut off at its edges, with the words in its upper left corner.
            var stage = WebUi.Box("Mission", hud.Front, 200, 0, 1200, 900);
            if (WebUi.Wanted) stage.gameObject.AddComponent<RectMask2D>();
            else
            {
                // On the phone the words are what is put in its place, larger, and nothing is cut.
                stage.anchorMin = stage.anchorMax = new Vector2(0.5f, 0.2f);
                stage.pivot = new Vector2(140 / 1200f, 1 - 65 / 900f);
                (stage.anchoredPosition, stage.localScale) = (Vector2.zero, new Vector3(2.2f, 2.2f, 1));
            }
            var show = stage.gameObject.AddComponent<MissionShow>();
            (show.scene, show.sound) = won ? ("mission-success", PageSounds.Kind.missionSuccess) : ("mission-fail", PageSounds.Kind.missionFail);
            show.player = new CoverPlayer(show.scene, WebUi.Box("Scene", stage, -200, 0, 1600, 900));
            PageSounds.Play(show.sound);
            return stage.gameObject;
        }

        void Update()
        {
            player.Show(scene, age * 1000, 1);
            if ((age += Time.deltaTime) > Seconds) Destroy(gameObject);
        }

        void OnDestroy() => PageSounds.Stop(sound);
    }
}
