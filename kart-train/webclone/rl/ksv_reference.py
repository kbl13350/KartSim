"""Turn a real KSV run into the compact reference used by the KSV reward.

The game records one pose every 100 ms.  For reward shaping we only need two
things from it: how far along the route the reference kart was at a race time,
and the line it drove.  Both are stored in track metres so the trainer can
compare them with its own route distance without decoding the KSV per step.

A third part, `starts`, lists moments of the run where the kart was driving
cleanly (nose along its travel, not jumping the route): where it was, which way
it went and how fast.  The trainer can begin practice episodes in those states, so the
policy gets to drive the reference's line at the reference's speed instead of
only being told about it through a reward.

The KSV itself is still the source of truth.  This module is offline: the panel
validates the upload, converts it once, and puts the small JSON beside the
training package.
"""
from __future__ import annotations

import math

FORMAT = "kart-ksv-reference-v1"
LINE_STEP_M = 2.0
MAX_SPEED_MS = 120.0
# Practice starts taken from the run: after the launch has settled, before the
# finish, moving at a real pace, and with the kart pointing where it travels.
START_AFTER_MS = 3000
START_BEFORE_FINISH_MS = 2000
START_MIN_SPEED_MS = 20.0
START_MAX_SLIP_DEG = 15.0


def _point_on(points, x, z):
    """Nearest point on a section polyline and the distance along it."""
    best_d, best_l, done = float("inf"), 0.0, 0.0
    for i in range(len(points) - 1):
        x1, z1 = points[i]
        x2, z2 = points[i + 1]
        dx, dz = x2 - x1, z2 - z1
        length = math.hypot(dx, dz)
        if length <= 0:
            continue
        t = ((x - x1) * dx + (z - z1) * dz) / (length * length)
        t = max(0.0, min(1.0, t))
        px, pz = x1 + t * dx, z1 + t * dz
        d = math.hypot(x - px, z - pz)
        if d < best_d:
            best_d, best_l = d, done + t * length
        done += length
    return best_d, best_l


def _nearest(by_id, x, z, ids):
    best = (float("inf"), None, 0.0)
    for section_id in ids:
        section = by_id.get(section_id)
        if section is None or len(section["points"]) < 2:
            continue
        d, local = _point_on(section["points"], x, z)
        if d < best[0]:
            best = (d, section_id, local)
    return best


def _incoming(by_id):
    incoming = {section_id: set() for section_id in by_id}
    for section_id, section in by_id.items():
        for nxt in section.get("next") or ():
            if nxt in incoming:
                incoming[nxt].add(section_id)
    return incoming


def _sections(sections):
    by_id = {row["id"]: row for row in sections if row.get("points")}
    return by_id, _incoming(by_id)


def project(stamps, sections):
    """[(time_ms, x, z, progress_m, section_id, stamp)] from the first posed stamp.

    The first stamp of a game recording is often a placeholder at the origin;
    a large jump to the next pose identifies it.  Progress starts at zero on
    the start line and grows with the section lengths the route state uses.
    """
    by_id, incoming = _sections(sections)
    if not by_id:
        raise ValueError("赛道没有可用的分段路线")
    poses = [(int(stamp.get("time", 0)) * 100, stamp["x"] / 10.0, -stamp["y"] / 10.0, stamp)
             for stamp in stamps]
    while len(poses) > 2 and abs(poses[0][1]) < 1e-6 and abs(poses[0][2]) < 1e-6 \
            and (poses[0][0] == poses[1][0] or math.dist(poses[0][1:3], poses[1][1:3]) > 100):
        poses.pop(0)
    if len(poses) < 3:
        raise ValueError("KSV 里的采样点太少")

    first_id = min(by_id)
    starts = {section_id for section_id, section in by_id.items() if first_id in (section.get("next") or ())}
    starts.add(first_id)
    _, current, local = _nearest(by_id, poses[0][1], poses[0][2], starts)
    if current is None:
        raise ValueError("KSV 的起点不在赛道分段上")
    completed = -float(by_id[current]["length"]) if current in starts - {first_id} else 0.0
    previous = max(0.0, completed + local)
    grid = poses[0][1:3]
    moved = None
    rows = []
    for time_ms, x, z, stamp in poses:
        allowed = {current, *by_id[current].get("next", ()), *incoming.get(current, ())}
        distance, candidate, local = _nearest(by_id, x, z, allowed)
        if distance > 10.0:
            other_d, other, other_local = _nearest(by_id, x, z, by_id)
            if other_d + 5.0 < distance:
                distance, candidate, local = other_d, other, other_local
        if candidate != current:
            if candidate in by_id[current].get("next", ()):
                completed += float(by_id[current]["length"])
            elif current in by_id[candidate].get("next", ()):
                completed -= float(by_id[candidate]["length"])
            elif by_id[candidate].get("distance") is not None:
                completed = float(by_id[candidate]["distance"])
            current = candidate
        progress = max(previous, completed + local)
        rows.append((time_ms, x, z, progress, current, stamp))
        previous = progress
        if moved is None and time_ms >= 0 and math.dist((x, z), grid) > 0.5:
            moved = len(rows) - 1
    if moved is None or moved == 0:
        raise ValueError("KSV 里没有找到发车后的移动")
    return rows, moved


def _interp(rows, time_ms, key):
    if time_ms <= rows[0][0]:
        return key(rows[0])
    if time_ms >= rows[-1][0]:
        return key(rows[-1])
    lo, hi = 0, len(rows) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if rows[mid][0] <= time_ms:
            lo = mid
        else:
            hi = mid
    t0, t1 = rows[lo][0], rows[hi][0]
    a, b = key(rows[lo]), key(rows[hi])
    if t1 == t0:
        return b
    f = (time_ms - t0) / (t1 - t0)
    return a + (b - a) * f


def _position(points, progress):
    """Position at a progress value in [(progress, x, z)]."""
    if progress <= points[0][0]:
        return points[0][1], points[0][2]
    if progress >= points[-1][0]:
        return points[-1][1], points[-1][2]
    lo, hi = 0, len(points) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if points[mid][0] <= progress:
            lo = mid
        else:
            hi = mid
    p0, p1 = points[lo][0], points[hi][0]
    if p1 <= p0:
        return points[hi][1], points[hi][2]
    f = (progress - p0) / (p1 - p0)
    return (points[lo][1] + (points[hi][1] - points[lo][1]) * f,
            points[lo][2] + (points[hi][2] - points[lo][2]) * f)


def _heading(stamp):
    """World (x, z) the kart's nose points along, or None when the stamp has no rotation.

    A KSV keeps the body rotation as a quaternion scaled by 10^4 in the file's
    own axes (x = world x, y = -world z, z = up); the nose is minus its Y axis.
    """
    try:
        w, qx, qy, qz = (float(stamp[key]) / 1e4 for key in ("w", "qx", "qy", "qz"))
    except (KeyError, TypeError, ValueError):
        return None
    norm = w * w + qx * qx + qy * qy + qz * qz
    if not 0.5 < norm < 1.5:
        return None
    x, z = -2 * (qx * qy - w * qz) / norm, 1 - 2 * (qx * qx + qz * qz) / norm
    length = math.hypot(x, z)
    return (x / length, z / length) if length > 0.5 else None


def _height(stamp):
    """World height of a stamp (the file stores (height - 590) * 50), or None."""
    value = stamp.get("z")
    return value / 50.0 + 590.0 if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def practice_starts(rows, start_ms, finish_ms, start_progress, lap_length):
    """[[progress, x, height, z, forward x, forward z, speed m/s, section, lap]] of clean moments.

    Speed and direction come from the stamps either side (0.2 s apart).  A
    stamp is left out while the kart slides sideways (mid-drift its nose is
    tens of degrees off its travel, a state the trainer cannot put a fresh
    kart into; the file's own drift flag also covers the shallow ends of a
    drift, which are fine), while the route progress jumps (a shortcut join),
    and near a lap line, where the lap a start belongs to would depend on
    rounding.
    """
    starts = []
    for index in range(1, len(rows) - 1):
        before, row, after = rows[index - 1], rows[index], rows[index + 1]
        time_ms, x, z, progress, section, stamp = row
        if time_ms < start_ms + START_AFTER_MS or time_ms > finish_ms - START_BEFORE_FINISH_MS:
            continue
        seconds = (after[0] - before[0]) / 1000.0
        if not 0.1 <= seconds <= 0.5:
            continue
        dx, dz = after[1] - before[1], after[2] - before[2]
        travelled = math.hypot(dx, dz)
        speed = travelled / seconds
        if not START_MIN_SPEED_MS <= speed <= MAX_SPEED_MS:
            continue
        forward = (dx / travelled, dz / travelled)
        nose = _heading(stamp)
        if nose is not None:
            slip = math.degrees(math.acos(max(-1.0, min(1.0, nose[0] * forward[0] + nose[1] * forward[1]))))
            if slip > START_MAX_SLIP_DEG:
                continue
        gained = after[3] - before[3]
        if not 0.3 * travelled <= gained <= 1.5 * travelled + 1.0:
            continue
        along = progress - start_progress
        if along <= 0:
            continue
        lap = 1
        if lap_length > 0:
            lap, inside = 1 + int(along // lap_length), along % lap_length
            if inside < 5.0 or inside > lap_length - 5.0:
                continue
        height = _height(stamp)
        if height is None:
            continue
        starts.append([round(along, 1), round(x, 2), round(height, 2), round(z, 2),
                       round(forward[0], 4), round(forward[1], 4), round(speed, 2), section, lap])
    return starts


def build(track, source, best_ms, stamps, sections):
    """Return the compact reference JSON for one completed KSV."""
    if not isinstance(best_ms, int) or best_ms <= 0:
        raise ValueError("KSV 没有有效的完赛用时")
    rows, moved = project(stamps, sections)
    # The first sampled move is up to one 100 ms tick after the real GO.  Back
    # off one sample so the reference's clock starts on the grid, not one tick
    # into the run; this matters most on short test recordings.
    start = rows[max(0, moved - 1)]
    start_ms, start_progress = start[0], start[3]
    finish_ms = start_ms + best_ms
    finish_progress = _interp(rows, finish_ms, lambda row: row[3]) - start_progress
    if finish_progress < 50:
        raise ValueError("KSV 的终点进度不合理")

    samples, kept = [[0, 0.0]], [(0.0, start[1], start[2])]
    for time_ms, x, z, progress, *_ in rows[moved:]:
        if time_ms > finish_ms:
            break
        t = time_ms - start_ms
        p = max(0.0, progress - start_progress)
        if t == 0:
            continue
        if samples[-1][0] == t:
            samples[-1][1] = p
            kept[-1] = (p, x, z)
        else:
            samples.append([t, round(p, 3)])
            kept.append((p, x, z))
    if not kept or samples[-1][0] < best_ms:
        x = _interp(rows, finish_ms, lambda row: row[1])
        z = _interp(rows, finish_ms, lambda row: row[2])
        samples.append([best_ms, round(finish_progress, 3)])
        kept.append((finish_progress, x, z))
    else:
        samples[-1][0] = best_ms
        samples[-1][1] = round(finish_progress, 3)
        kept[-1] = (finish_progress, kept[-1][1], kept[-1][2])

    # After the reference finishes, keep it moving at its race-average pace.
    # The last seconds can contain a boost or a coast, neither of which is a
    # fair pace to demand from a car that is still racing.  This constant pace
    # keeps a gradient after the reference is beaten instead of freezing it.
    speed = min(MAX_SPEED_MS, max(0.0, finish_progress / (best_ms / 1000.0)))

    line = []
    step = LINE_STEP_M
    count = int(math.ceil(finish_progress / step))
    for index in range(count + 1):
        progress = min(finish_progress, index * step)
        x, z = _position(kept, progress)
        point = [round(progress, 1), round(x, 2), round(z, 2)]
        if not line or abs(line[-1][0] - point[0]) > 0.05:
            line.append(point)
    if line[-1][0] < finish_progress - 0.05:
        x, z = _position(kept, finish_progress)
        line.append([round(finish_progress, 1), round(x, 2), round(z, 2)])

    lap_length = sum(float(section.get("length") or 0) for section in sections
                     if section.get("distance") is not None)
    return {
        "format": FORMAT,
        "track": track,
        "source": source,
        "timeMs": best_ms,
        "firstMoveMs": start_ms,
        "finishProgress": round(finish_progress, 3),
        "finishSpeed": round(speed, 3),
        "stampCount": len(stamps),
        "samples": samples,
        "line": line,
        "starts": practice_starts(rows, start_ms, finish_ms, start_progress, lap_length),
    }
