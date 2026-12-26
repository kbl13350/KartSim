using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// What a race of 随机车 shows before it loads: a box that bursts, then the window with the kart and the things that were drawn
    /// (rp-result-notice.ts), on computers and phones.
    /// </summary>
    sealed class RpNotice : MonoBehaviour
    {
        const float BoxMs = 2500, WindowMs = 3500;
        static readonly Vector3 Far = new(0, -900, 0);

        ArtPage page;
        Sheet sheet;
        RectTransform field;
        RaceRules.Draw draw;
        ItemPlayer player;
        KartView kart;
        Camera view;
        RenderTexture picture;
        RawImage image;
        float begun, opened = -1;
        string effect, things;
        AwaitableCompletionSource done;

        public static async Awaitable Show(Transform over, RaceRules.Draw draw, string server)
        {
            await ArenaFiles.Load(server);
            if (!over) return;
            var field = UiKit.Stretch("RpNotice", over);
            var notice = field.gameObject.AddComponent<RpNotice>();
            (notice.field, notice.draw, notice.page, notice.player, notice.done) = (field, draw, new ArtPage("rp"), new ItemPlayer(4), new AwaitableCompletionSource());
            notice.sheet = new Sheet(UiKit.Stretch("Window", field));
            var words = ArenaArt.Data.rp;
            notice.effect = words.effects.GetValueOrDefault(draw.kart, "").Replace('|', '\n');
            var found = new List<string>();
            if (draw.pet != 0 && words.pets.TryGetValue(draw.pet, out string pet)) found.Add(pet);
            foreach (var (slot, item) in draw.items ?? new Dictionary<int, int>())
                if (slot is not (3 or 52) && words.things.TryGetValue(slot, out var titles) && titles.TryGetValue(item, out string title)) found.Add(title);
            notice.things = found.Count > 0 ? string.Join("\n", found) : "无";
            await notice.Preview(server);
            if (!notice) return;
            notice.begun = Time.unscaledTime;
            ArenaFiles.Play(notice.player, ArenaFiles.Sound.Box);
            await notice.done.Awaitable;
        }

        /// <summary>The kart alone, before a camera of its own.</summary>
        async Awaitable Preview(string server)
        {
            try
            {
                var chassis = await Content.Get("karts", Content.Kart(draw.kart) ?? Content.Kart(0), server);
                if (!this) return;
                kart = KartView.Create(new GamePack(chassis, Content.Paint(0)), null);
                foreach (var part in kart.GetComponentsInChildren<Transform>(true)) part.gameObject.layer = KartStage.Layer;
                kart.ResetPose();
            }
            catch (Exception error) when (error is IOException or InvalidDataException) { Debug.LogWarning($"the drawn kart cannot be shown: {error.Message}"); return; }
            var at = page["main"].at;
            // The web client's picture has the page's own pixels, unsmoothed.
            int sharp = WebUi.Wanted ? 1 : Mathf.Max(1, Mathf.CeilToInt(Screen.height / 900f));
            picture = new RenderTexture((int)at[2] * sharp, (int)at[3] * sharp, 24, RenderTextureFormat.ARGB32) { antiAliasing = WebUi.Wanted ? 1 : 4 };
            view = new GameObject("RpCamera").AddComponent<Camera>();
            (view.targetTexture, view.clearFlags, view.backgroundColor, view.cullingMask, view.allowHDR) = (picture, CameraClearFlags.SolidColor, Color.clear, 1 << KartStage.Layer, false);
            (view.nearClipPlane, view.farClipPlane) = (1, 100);
            view.fieldOfView = 2 * Mathf.Atan(Mathf.Tan(75 / 1.4f * Mathf.Deg2Rad / 2) * at[3] / at[2]) * Mathf.Rad2Deg;
            view.transform.position = Far + new Vector3(-3.6f, 2.25f, 5);
            view.transform.LookAt(Far + Vector3.up * 0.3f);
            image = UiKit.At("Kart", field, UiKit.TopLeft, Vector2.zero, new Vector2(at[2], at[3])).gameObject.AddComponent<RawImage>();
            (image.texture, image.material, image.enabled) = (picture, KartStage.Laid, false);
        }

        void Update()
        {
            if (begun == 0) return;
            float ms = (Time.unscaledTime - begun) * 1000;
            if (kart) kart.Show(new KartState { position = Far, forward = Vector3.forward, up = Vector3.up, right = Vector3.right, wheelNormal = Vector3.up, visualScale = Vector3.one, wheelCompression = Vector4.one * 0.5f }, 0, Time.unscaledDeltaTime);
            if (opened < 0 && ms > BoxMs)
            {
                opened = ms;
                player.StopAll();
                ArenaFiles.Play(player, draw.lucky ? ArenaFiles.Sound.Lucky : ArenaFiles.Sound.Unlucky);
            }
            if (opened >= 0 && ms - opened > WindowMs) { Destroy(gameObject); return; }
            float width = field.rect.width, height = field.rect.height;
            Vector2 moved = new((width - 1600) / 2, (height - 900) / 2);
            sheet.Begin();
            page.Paint(sheet, node => State(node, ms, moved), moved);
            sheet.End();
            if (!image) return;
            image.enabled = opened >= 0;
            var at = page["main"].at;
            image.rectTransform.anchoredPosition = new Vector2(at[0] + moved.x, -at[1] - moved.y);
        }

        ArtState State(ArtNode node, float ms, Vector2 moved)
        {
            switch (node.name)
            {
                case "boxOpen": return new ArtState { shown = opened < 0, paint = (_, _) => sheet.Fill(0, 0, field.rect.width, field.rect.height, 0x141414, 150 / 255f) };
                case "noticeDlg": return new ArtState { shown = opened >= 0 };
                case "당첨": return new ArtState { shown = draw.lucky };
                case "꽝": return new ArtState { shown = !draw.lucky };
                case "카트이름": return new ArtState { ink = 0, text = ArenaArt.Data.rp.karts.GetValueOrDefault(draw.kart, "") };
                case "카트설명": return new ArtState { paint = (one, at) => Lines(effect, at, one.at[2], one.at[3], 14, 4) };
                case "기타 아이템": return new ArtState { paint = (one, at) => Lines(things, at, one.at[2], 140, 16, 6) };
                case "main": return new ArtState { paint = (_, _) => { } };
            }
            if (node.kind != "Play1SPanel") return default;
            return new ArtState { paint = (one, _) => { if (one.parent == 1) ArenaArt.Film(sheet, "rp-box", ms, moved); else ArenaArt.Film(sheet, "rp-sparkle", ms - opened, moved); } };
        }

        /// <summary>Lines in the middle of a field, broken where it ends and drawn together where there are too many.</summary>
        void Lines(string text, Vector2 at, float width, float most, int size, int apart)
        {
            var lines = new List<string>();
            foreach (string part in text.Split('\n'))
            {
                string line = "";
                foreach (char letter in part)
                {
                    if (line != "" && sheet.Wide(line + letter, size) > width) { lines.Add(line); line = ""; }
                    line += letter;
                }
                lines.Add(line);
            }
            int high = (int)(1.448f * size);
            float pitch = Mathf.Min(high + apart, most / lines.Count);
            for (int i = 0; i < lines.Count; i++) sheet.Write(lines[i], at.x, at.y + i * pitch, width, Mathf.Min(high, pitch), Mathf.Min(size, (int)(size * pitch / high)), 0, Sheet.NoRim, 0, shrink: false);
        }

        void OnDestroy()
        {
            if (kart) Destroy(kart.gameObject);
            if (view) { view.targetTexture = null; Destroy(view.gameObject); }
            if (picture) { picture.Release(); Destroy(picture); }
            player?.StopAll();
            player?.Dispose();
            done?.TrySetResult();
        }
    }
}
