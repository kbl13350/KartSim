using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;

namespace KartClient
{
    /// <summary>Tab, Enter and the blank in the lotteries and their windows, whose places are told in the order in which they are drawn.</summary>
    sealed partial class DesktopPages
    {
        static IEnumerable<Stop> Places(RectTransform window, Func<RectTransform, GameObject> rim) => window.GetComponentsInChildren<Easel.Zone>()
            .Where(one => one.button.interactable && one.name is not ("Ground" or "Rows" or "Shade"))
            .GroupBy(one => one.name).SelectMany(same => same.Select((one, i) => (one, name: i == 0 ? one.name : one.name + "·" + i)))  // two packs can have one name
            .OrderBy(it => it.one.transform.GetSiblingIndex()).Select(it => new Stop { name = it.name, place = (RectTransform)it.one.transform, rim = rim });

        /// <summary>The stage's yellow line, a pixel away from the place.</summary>
        static GameObject StageRim(RectTransform place)
        {
            const float Line = 2 * LotteryStage.Zoom, More = 3 * LotteryStage.Zoom;
            var around = WebUi.Box("Rim", place, -More, -More, place.sizeDelta.x + 2 * More, place.sizeDelta.y + 2 * More);
            Rim(around, Line, 0xffe66b);
            return around.gameObject;
        }

        /// <summary>The stage hears the keys while no window is open over it, and begins anew after one.</summary>
        void StageFocus(RectTransform window, FocusOn now, Action leave)
        {
            var focus = WebFocus.Add(window, now, () => Places(window, StageRim), () => !Dropped.Open && stack.Count > 0 && stack[^1] == window);
            window.GetComponent<HomeKeys>().Set(leave, () => focus.Press());
        }

        /// <summary>In a window the button is lit that has the focus, at first the one of that name; `enter` is what Enter does, whichever has it.</summary>
        WebFocus WindowFocus(RectTransform window, string first, Action leave, Action enter = null, Func<bool> heard = null)
        {
            var focus = WebFocus.Add(window, new FocusOn { name = first, lit = true }, () => Places(window, null), heard);
            window.GetComponent<HomeKeys>().Set(leave, () => { if (enter == null || Keyboard.current.spaceKey.wasPressedThisFrame) focus.Press(); else enter(); });
            return focus;
        }
    }
}
