using UnityEngine;

namespace KartClient
{
    /// <summary>The sign for who drives back along the course (wrong-way-warning.ts of the web client); when it is up tells RaceSounds, which beeps with it.</summary>
    sealed class WrongWay
    {
        readonly RectTransform root;
        readonly CoverPlayer sign;

        public WrongWay(Transform parent)
        {
            root = UiKit.Stretch("WrongWay", parent);
            sign = new CoverPlayer("Sign", root);
        }

        public void Show(bool racing)
        {
            if (!racing || RaceHud.WrongWayMs < 0) { sign.Hide(); return; }
            var size = root.rect.size;
            sign.Fit(size.x, size.y, true);
            sign.Show("wrongway", RaceHud.WrongWayMs % RaceArt.Cover("wrongway").durationMs, 1);
        }
    }
}
