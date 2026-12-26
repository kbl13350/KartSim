using System;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>The player's picture on the phone's home page: the head of the own driver, in its colour and with what it wears.</summary>
    static class FacePicture
    {
        const int Side = 256;
        /// <summary>Far below everything else, so that no other camera sees who stands there for a moment.</summary>
        static readonly Vector3 Booth = new(0, -4000, 0);

        static RenderTexture taken;
        static Outfit of;

        /// <summary>Puts it over what `place` shows; that stays until the picture is there, and for good if it cannot be taken.</summary>
        internal static async void Show(RectTransform place, float size, Outfit outfit, string server)
        {
            outfit = new Outfit(0, outfit.character, outfit.worn != null && outfit.worn.ContainsKey(52) ? outfit.paint : 0, outfit.dye, outfit.worn);
            try
            {
                if (!taken || !taken.IsCreated() || !of.Equals(outfit))
                {
                    var driver = await DriverOnFoot.Create(null, outfit, server, KartStage.Layer);
                    try
                    {
                        await driver.Dress(outfit.worn, server);
                        if (!place) return;
                        var picture = Take(driver);
                        if (taken) { taken.Release(); UnityEngine.Object.Destroy(taken); }
                        (taken, of) = (picture, outfit);
                    }
                    finally { driver.Dispose(); }
                }
                if (!place) return;
                foreach (Transform old in place) UnityEngine.Object.Destroy(old.gameObject);
                var image = UiKit.At("Face", place, UiKit.Center, Vector2.zero, new Vector2(size, size)).gameObject.AddComponent<RawImage>();
                (image.texture, image.material, image.raycastTarget) = (taken, KartStage.Laid, false);
            }
            catch (Exception error) { Debug.LogWarning("The player's picture: " + error.Message); }
        }

        static RenderTexture Take(DriverOnFoot driver)
        {
            driver.Place(Booth, Quaternion.identity);
            driver.Show(0);
            var picture = new RenderTexture(Side, Side, 24, RenderTextureFormat.ARGB32) { antiAliasing = 4 };
            var view = new GameObject("FaceCamera").AddComponent<Camera>();
            view.enabled = false;
            view.targetTexture = picture;
            view.clearFlags = CameraClearFlags.SolidColor;
            view.backgroundColor = Color.clear;
            view.cullingMask = 1 << KartStage.Layer;
            view.allowHDR = false;
            view.fieldOfView = 20;
            view.nearClipPlane = 0.3f;
            view.farClipPlane = 100;
            const float Seen = 1.4f, Middle = 0.92f;  // the head of a driver, 1.45 high in all
            view.transform.SetPositionAndRotation(Booth + new Vector3(0, Middle, Seen / 2 / Mathf.Tan(10 * Mathf.Deg2Rad)), Quaternion.Euler(0, 180, 0));
            view.Render();
            view.targetTexture = null;
            UnityEngine.Object.Destroy(view.gameObject);
            return picture;
        }
    }
}
