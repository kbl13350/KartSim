using UnityEngine;

namespace KartClient
{
    /// <summary>The original's chase camera (client/src/resources/drive-camera.ts), for ordinary karts.</summary>
    public sealed class DriveCamera : MonoBehaviour
    {
        // Horizontal angles of view for driving, boosting by drift, transformed boosting and the booster.
        const float BaseFov = 59.84044f, ActiveFov = 93.93292f, AltActiveFov = 110.47179f, BoostFov = 116.25797f;
        const float SmallestUp = 0.2f, SpecialFovLimit = 18.880527f, WarpFov = 65;

        Camera view;
        bool started, heightLocked;
        Quaternion orientation;
        float speed, height, fov, specialBack, specialFov, specialPitch, missed;

        void Awake() => view = GetComponent<Camera>();

        /// <summary>What a fairy's warp does to the angle of view, 0 without one.</summary>
        internal float FovFactor;

        public void Restart() { started = heightLocked = false; specialBack = specialFov = specialPitch = missed = 0; }

        /// <summary>Time in which another camera watched: this one catches up with all of it at once.</summary>
        internal void Miss(float seconds) => missed += seconds;

        static float AtReferenceShape(float value) => Mathf.Atan(Mathf.Tan(value * Mathf.Deg2Rad / 2) * 16 / 9) * 2 * Mathf.Rad2Deg;
        static float Vertical(float horizontal, float aspect) => Mathf.Atan(Mathf.Tan(horizontal * Mathf.Deg2Rad / 2) / aspect) * 2 * Mathf.Rad2Deg;

        /// <summary>The angle of view on the award stand.</summary>
        internal static float OverStand(float aspect) => Vertical(AtReferenceShape(BaseFov) - 17.046377f, aspect);

        public void Follow(in KartState state, float deltaTime, RouteEffects route = null)
        {
            bool special = state.mrContact != 0 || state.hwContact != 0;
            deltaTime += missed;
            missed = 0;
            float ms = deltaTime * 1000, frames = deltaTime * 60;
            Vector3 up = state.up, forward = state.forward;
            if (!special && up.y < SmallestUp) { up.y = SmallestUp; up.Normalize(); }
            var target = Quaternion.LookRotation(forward, up);
            float currentSpeed = state.velocity.magnitude;
            bool alternative = state.motionMode is 2 or 3;
            var sway = route?.Sway(state.section, Quaternion.LookRotation(forward, state.up), deltaTime) ?? Vector3.zero;

            if (special && state.reverseScalar > 0) specialPitch = Mathf.Min(specialPitch + 0.1f * frames, 10);
            else if (special)
            {
                specialBack = Mathf.Min(specialBack + 0.25f * frames, 25);
                specialPitch = Mathf.Max(specialPitch - 0.03f * frames, -3);
                specialFov = Mathf.Min(specialFov + 0.25f * frames, SpecialFovLimit);
            }
            if (route != null && route.Zoom(out float zoom, out float step))
                specialFov = zoom > 0 ? Mathf.Max(specialFov, Mathf.Min(specialFov + step * frames, zoom)) : Mathf.Min(specialFov, Mathf.Max(specialFov - step * frames, zoom));
            else if (!special)
            {
                specialBack = Mathf.MoveTowards(specialBack, 0, 0.125f * frames);
                specialFov = Mathf.MoveTowards(specialFov, 0, 0.125f * frames);
                specialPitch = Mathf.MoveTowards(specialPitch, 0, 0.015f * frames);
            }

            if (!started)
            {
                view.nearClipPlane = 1.5f;
                orientation = target;
                speed = currentSpeed;
                fov = AtReferenceShape(BaseFov);
            }
            else
            {
                orientation = Quaternion.Slerp(orientation, target, ms / (alternative ? 200 : 400));
                speed = Mathf.Lerp(speed, currentSpeed, ms / (speed > currentSpeed ? 100 : 10000));
                bool action = state.physicsState is >= 1 and <= 11 || state.exceedActive != 0;
                bool boost = state.physicsState is >= 13 and <= 16;
                var (angle, delay) = alternative ? action ? (AltActiveFov, 900) : (ActiveFov, 500)
                    : action ? (ActiveFov, 1000) : boost ? (BoostFov, 300) : (BaseFov, 1500);
                fov = Mathf.Lerp(fov, AtReferenceShape(angle), ms / delay);
            }

            float tall = state.eventScaleSecondary.z - 1;
            float pitch = 0.25f - 0.01f * specialBack + speed / 400 - tall * 0.08f;
            float distance = 5.5f + tall * 3.2f, above = 3 + tall * 1.6f;
            distance += speed * 0.045f;
            above += above * specialPitch * 0.05f + speed / 60;
            var position = state.position + sway + orientation * new Vector3(0, above, -distance);
            if (!started) height = position.y;
            else if (special && heightLocked) height = position.y;
            else
            {
                height = Mathf.Lerp(height, position.y, ms / 100);
                if (special && height >= position.y * 0.6f) heightLocked = true;
            }
            position.y = height;
            started = true;

            transform.SetPositionAndRotation(position, orientation * Quaternion.Euler(pitch * Mathf.Rad2Deg, 0, 0));
            float horizontal = fov + specialFov - (1 - Mathf.Min(state.eventScaleSecondary.y, 1)) * 8;
            if (FovFactor > 0) horizontal = Mathf.Max(horizontal * FovFactor, WarpFov);
            view.fieldOfView = Vertical(horizontal, view.aspect);
        }
    }
}
