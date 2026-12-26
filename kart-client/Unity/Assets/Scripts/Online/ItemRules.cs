using System;
using System.Collections.Generic;
using UnityEngine;

namespace KartClient
{
    /// <summary>The rules of the item race that need no race to be told (item-race-rules.ts; the numbers also from ITEM_RULES of item-catalog.ts).</summary>
    public static class ItemTuning
    {
        // Aiming: who is ahead in this cone can be aimed at; who is aimed at may leave it a little, for a moment.
        public const float AimRange = 200, AimCone = 30, AimHoldRange = 240, AimHoldCone = 42, ReticleAhead = 40, ReticleLift = 0.6f;
        public const double AimLostMs = 350, AimLockMs = 400;
        public const float WaterBombAhead = 211, RollingAhead = 20, BarricadeAhead = 70, CloudHalfWidth = 30, CloudHeight = 22, CloudDepth = 2;
        public const double OwnerGraceMs = 1000, LatePlaceMs = 500, SecondRocketMs = 200, QuickEscapeMs = 500, HazardAgainMs = 3000, AreaSweepMs = 1500;
        public const double InfoCardMs = 3000, AbuseMs = 2000, ReorderMs = 350, NoticeMs = 3000, LogMs = 3500, SameNoticeMs = 1000, FlashMs = 3000, LucciMs = 3000, UseMs = 60000;
        public const int NoticeRows = 6, LogRows = 6, TalismanArrows = 5;

        /// <summary>Where the kart came from, if it can have driven here in that time: a reset or a warp is no way it took.</summary>
        public static Vector3? CameFrom(Vector3? from, Vector3 to, double elapsedMs) =>
            from is { } start && elapsedMs >= 0 && Vector3.Distance(start, to) <= 120 * elapsedMs / 1000 + 1 ? from : null;

        /// <summary>The way led through the sphere, though both its ends lie outside.</summary>
        public static bool WentThrough(Vector3? from, Vector3 to, Vector3 point, float radius)
        {
            if (from is not { } start || !(Vector3.Distance(start, point) > radius)) return false;
            var way = to - start;
            float length = way.sqrMagnitude, t = length > 0 ? Mathf.Clamp01(Vector3.Dot(point - start, way) / length) : 0;
            return Vector3.Distance(start + way * t, point) <= radius;
        }

        /// <summary>Where on its way the kart was after this part of it.</summary>
        public static Spot On(Spot from, Spot to, double part) => part <= 0 ? from : part >= 1 ? to : from + (to - from) * part;

        /// <summary>After which part of the way the sphere begins; 0: the way begins in it; null: it does not lead there.</summary>
        public static double? Entry(Spot from, Spot to, Spot point, double radius)
        {
            Spot away = from - point, way = to - from;
            double c = Spot.Dot(away, away) - radius * radius, b = Spot.Dot(away, way), root = b * b - Spot.Dot(way, way) * c;
            if (c <= 0) return 0;
            if (b >= 0 || root < 0) return null;
            double part = c / (-b + Math.Sqrt(root));
            return part <= 1 ? part : null;
        }

        /// <summary>The way crossed the cloud's upright plane, or ends close to it, within its width and height.</summary>
        public static bool WentThroughCloud(Vector3? from, Vector3 to, Vector3 foot, Vector3 facing, Vector3 up)
        {
            up = up.normalized;
            var side = Vector3.Cross(up, facing);
            bool Inside(Vector3 at)
            {
                float height = Vector3.Dot(at - foot, up);
                return Mathf.Abs(Vector3.Dot(at - foot, side)) <= CloudHalfWidth && height >= -CloudDepth && height <= CloudHeight;
            }
            float after = Vector3.Dot(to - foot, facing);
            if (Mathf.Abs(after) <= CloudDepth && Inside(to)) return true;
            if (from is not { } start) return false;
            float before = Vector3.Dot(start - foot, facing);
            return before < 0 != after < 0 && Inside(Vector3.LerpUnclamped(start, to, before / (before - after)));
        }

        /// <summary>`axis` without its part along `up`, one long.</summary>
        public static Vector3 Level(Vector3 axis, Vector3 up)
        {
            var level = Vector3.ProjectOnPlane(axis, up);
            return level.magnitude > 1e-6f ? level / level.magnitude : axis;
        }

        /// <summary>Across the road, to the web's right-hand side of it.</summary>
        public static Vector3 RoadAxis(Vector3 forward, Vector3 up)
        {
            var axis = Vector3.Cross(forward, up);
            return axis.magnitude > 1e-6f ? axis / axis.magnitude : Vector3.left;
        }

        /// <summary>How a barricade stands on a road with this axis; null for an upright one.</summary>
        public static Vector3? Facing(Vector3 axis)
        {
            float length = new Vector2(axis.x, axis.z).magnitude;
            return length > 1e-6f ? new Vector3(axis.z, 0, -axis.x) / length : null;
        }

        /// <summary>A thrown bomb comes down in the middle of the road; a rolling one goes the way its thrower drives.</summary>
        public static Vector3 BombPoint(Racer own, ItemBehaviour behaviour, Vector3? road)
        {
            var forward = own.rotation * Vector3.forward;
            if (behaviour.rolling) return own.position + own.velocity * (float)(behaviour.delayMs / 1000) + forward * (behaviour.distance ?? RollingAhead);
            return road ?? own.position + Level(forward, Vector3.up) * (behaviour.distance ?? WaterBombAhead);
        }

        /// <summary>From startAt to the moment an attack takes effect: the flight or the delay, then the warning.</summary>
        public static double EffectAfter(ItemBehaviour behaviour, double etaMs) =>
            (behaviour.maxEtaMs is { } longest ? Math.Max(0, Math.Min(etaMs, longest)) : behaviour.delayMs) + behaviour.warningMs;

        /// <summary>What the kart's physics can do; the others (cloud, lock, shield …) are only this race's own.</summary>
        public static bool IsPhysics(string effect) =>
            effect is "spin" or "trap" or "launch" or "reverse" or "slow" or "shrink" or "barrier" or "pull" or "knockback" or "hold";

        /// <summary>The frame around the screen while something flies at me.</summary>
        public static string Warning(ItemBehaviour behaviour) => behaviour.noWarning ? null : behaviour.family switch
        {
            "rocket" or "blindRocket" or "lockdownRocket" or "snowman" or "ufo" or "talisman" => "rocket",
            "waterFly" or "waterbombFly" or "honeyBee" => "waterfly",
            _ => null,
        };

        public struct Defences { public bool immune, shield, angel, invincible, suspended; }

        /// <summary>What becomes of a hit: `by` who stopped it (null and blocked: nothing lands on a kart that is being reset).</summary>
        public struct Verdict { public bool blocked, keepsShield; public string by, variant; }

        /// <summary>The order counts: reset, the blue shield after a bubble, equipment, golden shield, shield, angel, then what softens a hit.</summary>
        public static Verdict Decide(ItemBehaviour behaviour, in Defences with, ItemPassives.Block? equipment, string softened)
        {
            // The service itself locks the slots; only a golden shield keeps them open.
            if (behaviour.effect == "lock") return with.invincible ? new Verdict { blocked = true, by = "shield", keepsShield = true } : default;
            if (with.suspended) return new Verdict { blocked = true };
            if (with.immune) return new Verdict { blocked = true, by = "escape" };
            if (equipment is { } worn) return new Verdict { blocked = true, by = worn.by, variant = worn.bonus ? "bonus" : null };
            if (with.invincible && behaviour.effect != "cloud") return new Verdict { blocked = true, by = "shield", keepsShield = true };
            if (with.shield && behaviour.shieldBlocks) return new Verdict { blocked = true, by = "shield" };
            if (with.angel && behaviour.angelBlocks) return new Verdict { blocked = true, by = "angel" };
            return new Verdict { variant = softened };
        }

        /// <summary>Who is aimed at: still the one before while it stays about there, else the one closest to where the view points.</summary>
        public static string Aim(Vector3 from, Vector3 axis, IReadOnlyList<(string id, Vector3 at)> karts, string current, float range = AimRange)
        {
            (float length, float cos) To(Vector3 at)
            {
                var way = at - from;
                float length = way.magnitude;
                return (length, length > 0 ? Vector3.Dot(way, axis) / (axis.magnitude * length) : -1);
            }
            foreach (var kart in karts)
                if (kart.id == current && To(kart.at) is var held && held.length <= range * AimHoldRange / AimRange && held.cos >= Mathf.Cos(AimHoldCone * Mathf.Deg2Rad)) return current;
            string best = null;
            float bestScore = float.NegativeInfinity;
            foreach (var kart in karts)
            {
                var (length, cos) = To(kart.at);
                if (length > range || cos < Mathf.Cos(AimCone * Mathf.Deg2Rad)) continue;
                float score = cos - length / range * 0.0005f;   // the angle; within a degree or so the nearer kart
                if (score > bestScore) (best, bestScore) = (kart.id, score);
            }
            return best;
        }
    }
}
