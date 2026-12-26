using System;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// A field as a browser has it. Unity's own takes back with Escape what was typed, shows only whole letters and marks all of them when it
    /// gets the keys; here the caret comes where it was clicked, else as it was left, at first at the end.
    /// </summary>
    sealed class WebField : InputField
    {
        /// <summary>Enter and Escape leave the caret in it, as where the page does no more than hear them.</summary>
        public bool stays;
        /// <summary>How far from the edge the letters are cut off. All of them are there then and move until the caret is in sight; 0 leaves that to Unity.</summary>
        public float inset;
        /// <summary>The next time it gets the keys all of it is marked, as where the browser's own Tab goes.</summary>
        public bool whole;
        /// <summary>Whether it has the keys, told whenever that changes and once at the beginning.</summary>
        public Action<bool> show;
        readonly Event next = new();
        float? begin;
        float rolled;
        int? at;
        bool? had;
        (string text, int from, int to) left;

        public override void OnPointerDown(PointerEventData press)
        {
            if (!isFocused && RectTransformUtility.ScreenPointToLocalPointInRectangle(textComponent.rectTransform, press.position, press.pressEventCamera, out var spot))
                at = GetCharacterIndexFromPosition(spot) + m_DrawStart;
            base.OnPointerDown(press);
        }

        public override void OnUpdateSelected(BaseEventData data)
        {
            if (!isFocused) return;
            while (Event.PopEvent(next)) Strike(next);
            data.Use();
        }

        internal void Strike(Event key)
        {
            if (key.type is EventType.ValidateCommand or EventType.ExecuteCommand && key.commandName == "SelectAll") SelectAll();
            else if (key.rawType != EventType.KeyDown) return;
            else if (key.keyCode == KeyCode.Escape || KeyPressed(key) == EditState.Finish)
            {
                if (key.keyCode != KeyCode.Escape) SendOnSubmit();
                if (!stays) DeactivateInputField();
            }
            UpdateLabel();
        }

        protected override void LateUpdate()
        {
            Stretch();
            if (inset > 0) Roll();
            base.LateUpdate();
            if (isFocused != had)
            {
                had = isFocused;
                show?.Invoke(isFocused);
                if (isFocused && !whole)
                    (selectionAnchorPosition, selectionFocusPosition) = at is { } place ? (place, place) : left.text == text ? (left.from, left.to) : (text.Length, text.Length);
                if (isFocused) whole = false;
            }
            if (isFocused) (at, left) = (null, (text, selectionAnchorPosition, selectionFocusPosition));
        }

        /// <summary>What WebInk does for other words: Unity has letters only in whole pixels of height. The caret goes with them.</summary>
        void Stretch()
        {
            var words = textComponent.rectTransform;
            float before = words.localScale.x, more = WebInk.More(textComponent);
            if (Mathf.Approximately(before, more)) return;
            words.sizeDelta *= before / more;
            words.localScale = new Vector3(more, more, 1);
        }

        /// <summary>A caret out of sight comes to the middle, as far as there are letters.</summary>
        void Roll()
        {
            var words = textComponent.rectTransform;
            var mask = GetComponent<RectMask2D>();
            float width = ((RectTransform)transform).rect.width, seen = width - 2 * inset;
            begin ??= words.anchoredPosition.x;
            if (words.sizeDelta.x < 9999) { words.sizeDelta = new Vector2(9999, words.sizeDelta.y); UpdateLabel(); }
            var letters = cachedInputTextGenerator.characters;
            float At(int letter) => (letters[Mathf.Min(letter, letters.Count - 1)].cursorPos.x - letters[0].cursorPos.x) / textComponent.pixelsPerUnit * words.localScale.x;
            if (!isFocused || textComponent.text == "" || letters.Count == 0) rolled = 0;
            else
            {
                float caret = At(caretSelectPositionInternal);
                if (caret < rolled || caret + 1 > rolled + seen) rolled = Mathf.Round(caret - seen / 2);
                rolled = Mathf.Clamp(rolled, 0, Mathf.Max(0, Mathf.Ceil(At(letters.Count) + 1 - seen)));
            }
            words.anchoredPosition = new Vector2(begin.Value - rolled, words.anchoredPosition.y);
            var place = mask.canvasRect;
            float edge = inset * place.width / width;
            mask.padding = new Vector4(edge, 0, edge, 0);
            // What is marked is no part of the letters and not cut off with them.
            if (transform.Find(name + " Input Caret") is { } drawn)
                drawn.GetComponent<CanvasRenderer>().EnableRectClipping(new Rect(place.x + edge, place.y, place.width - 2 * edge, place.height));
        }
    }
}
