using System;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    public partial class OnlinePages
    {
        /// <summary>The two volumes of the phone's interface, side by side.</summary>
        static void Volumes(RectTransform sheet, float y)
        {
            var (fx, bgm) = SoundMix.Phone;
            VolumeBar.Create(sheet, "音乐", new Vector2(36, y), bgm, value => SoundMix.Phone = (SoundMix.Phone.fx, value));
            VolumeBar.Create(sheet, "音效", new Vector2(364, y), fx, value => SoundMix.Phone = (value, SoundMix.Phone.bgm)).released = () => PageSounds.Play(PageSounds.Kind.click);
        }
    }

    /// <summary>A bar for the finger, from silent to full.</summary>
    sealed class VolumeBar : MonoBehaviour, IPointerDownHandler, IDragHandler, IPointerUpHandler
    {
        const float Wide = 130, High = 14, Knob = 40;
        static readonly Vector2 Left = new(0, 0.5f);
        RectTransform full, knob;
        Text says;
        Action<float> changed;
        public Action released;

        public static VolumeBar Create(RectTransform parent, string name, Vector2 at, float value, Action<float> changed)
        {
            Label(name, parent, TopLeft, at, new Vector2(70, 70), 26, TextAnchor.MiddleLeft, new Color(0.4f, 0.47f, 0.68f)).Fitted();
            var place = At(name, parent, TopLeft, at + new Vector2(66, 0), new Vector2(Wide + Knob, 70));
            place.gameObject.AddComponent<Image>().color = Color.clear;  // takes the finger
            var bar = place.gameObject.AddComponent<VolumeBar>();
            Round(At("Rail", place, Left, new Vector2(Knob / 2, 0), new Vector2(Wide, High)), new Color(0.78f, 0.84f, 0.95f), new Color(0.78f, 0.84f, 0.95f), High / 2);
            Round(bar.full = At("Full", place, Left, new Vector2(Knob / 2, 0), new Vector2(Wide, High)), new Color(0.3f, 0.65f, 1), new Color(0.2f, 0.5f, 0.98f), High / 2);
            Round(bar.knob = At("Knob", place, Left, Vector2.zero, new Vector2(Knob, Knob)), Color.white, new Color(0.86f, 0.91f, 1), Knob / 2);
            bar.says = Label("", parent, TopLeft, at + new Vector2(66 + Wide + Knob + 4, 0), new Vector2(64, 70), 24, TextAnchor.MiddleLeft, Ink).Fitted();
            bar.changed = changed;
            bar.Show(value);
            return bar;
        }

        void Show(float value)
        {
            full.sizeDelta = new Vector2(Mathf.Max(High, value * Wide), High);
            knob.anchoredPosition = new Vector2(value * Wide, 0);
            says.text = $"{value * 100:0}%";
        }

        void Take(PointerEventData data)
        {
            var rect = (RectTransform)transform;
            RectTransformUtility.ScreenPointToLocalPointInRectangle(rect, data.position, data.pressEventCamera, out var at);
            float value = Mathf.Round(Mathf.Clamp01((at.x - rect.rect.xMin - Knob / 2) / Wide) * 20) / 20;
            changed(value);
            Show(value);
        }

        public void OnPointerDown(PointerEventData data) => Take(data);
        public void OnDrag(PointerEventData data) => Take(data);
        public void OnPointerUp(PointerEventData data) { PlayerPrefs.Save(); released?.Invoke(); }
    }
}
