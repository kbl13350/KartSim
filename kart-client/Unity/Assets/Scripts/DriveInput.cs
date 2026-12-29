using UnityEngine;
using UnityEngine.InputSystem;

namespace KartClient
{
    /// <summary>Keyboard, gamepad and the on-screen buttons, merged into the keys the physics knows.</summary>
    public static class DriveInput
    {
        /// <summary>Set by the on-screen buttons. TouchForward: the kart drives by itself, as in the mobile game;
        /// TouchSmallBoost: forward was pressed anew, which is what sets off the small boost after a drift.</summary>
        public static KartKeys Touch;
        public static bool TouchReset, TouchForward, TouchSmallBoost, TouchChange;

        internal static event System.Action<double> TouchChanged;

        internal static void SetTouch(KartKeys keys, double time)
        {
            if (Touch == keys) return;
            Touch = keys;
            TouchChanged?.Invoke(time);
        }

        public static KartKeys Read()
        {
            if (WebUi.Wanted) return Touch | GameOptions.Drive();
            var keys = Touch;
            if (Keyboard.current is { } k)
            {
                if (k.upArrowKey.isPressed || k.wKey.isPressed) keys |= KartKeys.Forward;
                if (k.downArrowKey.isPressed || k.sKey.isPressed) keys |= KartKeys.Reverse;
                if (k.leftArrowKey.isPressed || k.aKey.isPressed) keys |= KartKeys.Left;
                if (k.rightArrowKey.isPressed || k.dKey.isPressed) keys |= KartKeys.Right;
                if (k.leftShiftKey.isPressed || k.rightShiftKey.isPressed) keys |= KartKeys.Drift;
                if (k.leftCtrlKey.isPressed || k.rightCtrlKey.isPressed || k.spaceKey.isPressed) keys |= KartKeys.Boost;
                if (k.xKey.isPressed) keys |= KartKeys.Exceed;
                if (k.leftAltKey.isPressed || k.rightAltKey.isPressed) keys |= KartKeys.Swap;
            }
            if (Gamepad.current is { } pad)
            {
                float steer = pad.leftStick.x.ReadValue() + pad.dpad.x.ReadValue();
                if (steer < -0.4f) keys |= KartKeys.Left;
                if (steer > 0.4f) keys |= KartKeys.Right;
                if (pad.rightTrigger.isPressed) keys |= KartKeys.Forward;
                if (pad.leftTrigger.isPressed) keys |= KartKeys.Reverse;
                if (pad.buttonSouth.isPressed || pad.rightShoulder.isPressed) keys |= KartKeys.Drift;
                if (pad.buttonWest.isPressed || pad.leftShoulder.isPressed) keys |= KartKeys.Boost;
                if (pad.buttonNorth.isPressed) keys |= KartKeys.Exceed;
            }
            return keys;
        }

        public static bool ResetPressed()
        {
            bool pressed = TouchReset || (WebUi.Wanted ? GameOptions.Struck(9) : Keyboard.current?.rKey.wasPressedThisFrame == true || Gamepad.current?.selectButton.wasPressedThisFrame == true);
            TouchReset = false;
            return pressed;
        }

        /// <summary>Item races: another item into the first slot, for a card.</summary>
        public static bool ChangePressed()
        {
            bool pressed = TouchChange || (WebUi.Wanted ? GameOptions.KeyStruck(7) : Keyboard.current?.zKey.wasPressedThisFrame == true);
            TouchChange = false;
            return pressed;
        }

        public static bool PausePressed() =>
            Keyboard.current?.escapeKey.wasPressedThisFrame == true || Gamepad.current?.startButton.wasPressedThisFrame == true;

        /// <summary>On the desktop's pages only F5 starts.</summary>
        public static bool ConfirmPressed() => WebUi.Wanted ? Keyboard.current?.f5Key.wasPressedThisFrame == true :
            Keyboard.current?.enterKey.wasPressedThisFrame == true || Keyboard.current?.f5Key.wasPressedThisFrame == true || Gamepad.current?.buttonSouth.wasPressedThisFrame == true;

        /// <summary>Development only: show the touch buttons on a computer.</summary>
        internal static bool ForceTouch;
        public static bool HasTouch => ForceTouch || Application.isMobilePlatform || Touchscreen.current != null;
    }
}
