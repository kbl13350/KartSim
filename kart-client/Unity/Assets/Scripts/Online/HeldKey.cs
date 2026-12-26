using UnityEngine;
using UnityEngine.InputSystem.Controls;

namespace KartClient
{
    /// <summary>A key that stays down as a browser tells it: it counts again and again, after 0.4 s thirty times a second. Of several it is the one that went down last.</summary>
    static class HeldKey
    {
        const float First = 0.4f, Next = 1 / 30f;
        static KeyControl held;
        static float due;

        public static bool Struck(this KeyControl key)
        {
            float now = Time.unscaledTime;
            if (key.wasPressedThisFrame) { (held, due) = (key, now + First); return true; }
            if (held != key || !key.isPressed || now < due) return false;
            due = Mathf.Max(due + Next, now);
            return true;
        }
    }
}
