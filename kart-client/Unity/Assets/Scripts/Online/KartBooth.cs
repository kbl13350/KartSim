using System;
using UnityEngine;
using UnityEngine.EventSystems;

namespace KartClient
{
    /// <summary>The place of the phone's garage where the kart stands still in the view behind the page: a finger turns it, and let go it turns back, as on the
    /// computer (KartStage).</summary>
    sealed class KartBooth : MonoBehaviour, IDragHandler, IEndDragHandler
    {
        const float Front = -45, Turn = 0.5f;
        float yaw = Front, rest = Front;
        bool turning, open;
        KartView shown;
        /// <summary>Called when the page goes.</summary>
        public Action gone;

        /// <summary>The angle to the camera.</summary>
        public float Yaw => yaw;

        /// <summary>The kart turns its back and opens once, with its flames, or that is called off.</summary>
        public void Open(bool on)
        {
            open = on;
            (rest, turning) = (on ? Front - 90 : Front, true);
            if (shown) shown.Perform(on);
        }

        /// <summary>In every picture; a kart that has just come stands at rest.</summary>
        public void Take(KartView kart)
        {
            if (kart == shown) return;
            kart.Settle();
            if (open) kart.Perform(true);
            shown = kart;
        }

        public void OnDrag(PointerEventData data) { turning = false; yaw += data.delta.x * Turn / transform.lossyScale.x; }
        public void OnEndDrag(PointerEventData _) => turning = true;
        void Update() => turning = turning && !KartStage.Back(ref yaw, rest);

        void OnDestroy()
        {
            if (shown) shown.ResetPose();
            gone?.Invoke();
        }
    }
}
