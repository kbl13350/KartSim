#!/usr/bin/env python3
"""Says what a JS trace (tools/trace-js.ts) exercised: which physics states, modes and flags occurred and how often.
A parity run only proves what its races actually did, so read this next to parity.py's verdict."""
import struct
import sys
from collections import Counter


def number(token):
    return struct.unpack("<d", struct.pack("<Q", int(token, 16)))[0]


def main():
    names, counters, flags, top = [], {}, Counter(), 0.0
    track = ["physicsState", "motionMode", "dualBoosterState", "dualBoosterMode", "animationSlot", "env.done", "state.nitro",
             "route.lap", "pressState", "eventScaleMode"]
    watch = ["activeDrift", "triggerPhase", "oneSubstepDrift", "driftGaugeWindow", "instantAccelerationActive", "chargerActive",
             "mrContact", "hwContact", "collisionMotionHit", "strongLateralCollision", "tachometerIncGauge", "forwardOneShot",
             "freeOrientationLatch", "dualActiveSpeedLocked", "delayedDriftRequest", "driftTailLatch", "grounded",
             "automaticResetRequest", "railResetRequest", "raceMotionLocked"]
    # Moving obstacles: a surface near the kart, a wheel standing on one, the kart's box touching one, a press.
    obstacle = Counter()
    ticks = outcomes = 0
    outcome = Counter()
    rescues = 0.0
    for line in open(sys.argv[1]):
        parts = line.split()
        if parts[0] == "F":
            names = parts[1:]
            index = {name: i for i, name in enumerate(names)}
            continue
        if parts[0] == "D":
            if number(parts[3]) != 0:
                outcome[int(number(parts[4]))] += 1
            continue
        if parts[0] != "K":
            continue
        ticks += 1
        values = parts[2:]
        for name in track:
            counters.setdefault(name, Counter())[number(values[index[name]])] += 1
        for name in watch:
            if number(values[index[name]]) != 0:
                flags[name] += 1
        if "obstacles.surface" in index:
            obstacle["animated triangles"] = max(obstacle["animated triangles"], int(number(values[index["obstacles.triangles"]])))
            obstacle["surface near the kart"] += number(values[index["obstacles.surface"]]) > 0
            obstacle["wheel on an obstacle"] += number(values[index["wheels.obstacleRayHit"]]) != 0
            obstacle["box touching an obstacle"] += number(values[index["automaticResetObstacleTime"]]) > 0
            obstacle["pressed"] += number(values[index["pressState"]]) != 0
            obstacle["suppressed after a press"] += number(values[index["obstacleSuppressionLatch"]]) != 0
        top = max(top, number(values[index["cachedDisplaySpeedKmh"]]))
        rescues = max(rescues, number(values[index["env.rescues"]]))
    print(f"ticks {ticks}, top speed {top:.0f} km/h, rescues (max per race) {rescues:.0f}")
    labels = ["running", "finished", "fell", "stuck", "noProgress", "truncated"]
    print("episode ends: " + (", ".join(f"{labels[k]} {v}" for k, v in sorted(outcome.items())) or "none"))
    for name in track:
        print(f"  {name}: " + ", ".join(f"{value:g}x{count}" for value, count in sorted(counters[name].items())))
    print("  ticks with flag set: " + ", ".join(f"{name} {flags[name]}" for name in watch))
    if obstacle["animated triangles"]:
        print("  moving obstacles: " + ", ".join(f"{name} {count}" for name, count in obstacle.items())
              + " (the first is a triangle count, the rest are ticks)")


if __name__ == "__main__":
    main()
