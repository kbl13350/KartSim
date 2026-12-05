"""Python port of the route bookkeeping behind observations and rewards.

Source: ``KartSim-src/client/src/world/route.ts`` and ``route-state.ts``.
Every ``Math.fround`` is mirrored with ``f()``; the JSON comes from
``webclone/bench/gpu-track-meta.ts``.
"""

from __future__ import annotations

import json
import math

import numpy as np


def f(value) -> float:
    return float(np.float32(value))


def _sub(a, b):
    return [f(a[0] - b[0]), f(a[1] - b[1]), f(a[2] - b[2])]


def _dot(a, b) -> float:
    x = f(a[0] * b[0])
    z = f(f(-a[2]) * f(-b[2]))
    y = f(a[1] * b[1])
    return f(f(x + z) + y)


def _length(v) -> float:
    x2 = f(v[0] * v[0])
    z2 = f(v[2] * v[2])
    y2 = f(v[1] * v[1])
    return f(math.sqrt(f(f(x2 + z2) + y2)))


def _unit(v):
    length = _length(v)
    if length == 0:
        return [1.0, 1.0, -1.0]
    negative_z = f(-v[2])
    return [f(v[0] / length), f(v[1] / length), f(-f(negative_z / length))]


def _cross_client(a, b):
    ax, az, ay = a[0], f(-a[2]), a[1]
    bx, bz, by = b[0], f(-b[2]), b[1]
    x = f(f(az * by) - f(ay * bz))
    encoded_z = f(f(ay * bx) - f(ax * by))
    y = f(f(ax * bz) - f(az * bx))
    return [x, y, f(-encoded_z)]


def _crosses_triangle(triangle, start, motion) -> bool:
    first = triangle[0]
    edge_a = _sub(triangle[1], first)
    edge_b = _sub(triangle[2], first)
    perpendicular = _cross_client(motion, edge_b)
    divisor = _dot(edge_a, perpendicular)
    lower = f(0.0001)
    if divisor > -lower and divisor < 0.0001:
        return False
    reciprocal = f(1 / divisor)
    from_first = _sub(start, first)
    u = f(_dot(from_first, perpendicular) * reciprocal)
    if u < 0 or u > 1:
        return False
    cross = _cross_client(from_first, edge_a)
    v = f(_dot(motion, cross) * reciprocal)
    if v < 0 or f(u + v) > 1:
        return False
    fraction = f(_dot(edge_b, cross) * reciprocal)
    return 0 <= fraction <= 1


def gate_crossing(gate: dict, previous, current) -> int:
    motion = _sub(current, previous)
    if not (_crosses_triangle(gate["triangles"][0], previous, motion)
            or _crosses_triangle(gate["triangles"][1], previous, motion)):
        return 0
    return 1 if _dot(motion, gate["normal"]) >= 0 else -1


def project_section_distance(position, section: dict) -> float:
    frames = section["frames"]
    if not frames:
        return 0.0
    proj = section.get("_proj")
    if proj is None:
        pos = np.asarray([frame["position"] for frame in frames], np.float32)
        fwd = np.asarray([frame["forward"] for frame in frames], np.float32)
        prefix = np.zeros(len(frames), np.float64)
        distance = 0.0
        for i in range(1, len(frames)):
            distance = f(distance + f(_length(_sub(
                frames[i]["position"], frames[i - 1]["position"]))))
            prefix[i] = distance
        proj = {"pos": pos, "fwd": fwd, "prefix": prefix}
        section["_proj"] = proj
    p = np.asarray(position, np.float32)
    dx = (p[0] - proj["pos"][:, 0]).astype(np.float32)
    dy = (p[1] - proj["pos"][:, 1]).astype(np.float32)
    dz = (p[2] - proj["pos"][:, 2]).astype(np.float32)
    x = (dx * proj["fwd"][:, 0]).astype(np.float32)
    z = ((-dz) * (-proj["fwd"][:, 2])).astype(np.float32)
    y = (dy * proj["fwd"][:, 1]).astype(np.float32)
    dots = ((x + z).astype(np.float32) + y).astype(np.float32)
    negative = np.nonzero(dots < 0)[0]
    after = int(negative[0]) if negative.size else len(frames)
    if after == 0:
        return 0.0
    distance = float(proj["prefix"][after - 1])
    before = after - 1
    if after == len(frames):
        local = _dot(_sub(position, frames[before]["position"]), frames[before]["forward"])
    else:
        segment = _sub(frames[after]["position"], frames[before]["position"])
        if _length(segment) > f(0.10000000149011612):
            local = _dot(_sub(position, frames[before]["position"]), _unit(segment))
            if local < 0:
                local = 0.0
        else:
            local = _dot(_sub(position, frames[before]["position"]), frames[before]["forward"])
    distance = f(distance + f(local))
    return section["length"] if distance > section["length"] else distance


class TrackMeta:
    def __init__(self, path: str):
        data = json.load(open(path, encoding="utf-8"))
        self.track_id = data["trackId"]
        self.sections = data["sections"]
        self.first = data["firstSection"]
        self.last = data["lastSection"]
        self.lap_target = data.get("lapTarget")
        self.info = data["info"]
        self.lap_length = self.info["lapLength"]

    def reset_route(self, position) -> dict:
        last = self.sections[self.last]
        local = project_section_distance([position[0], position[1], position[2]], last)
        return {
            "section": self.last, "lap": 0, "localDistance": local,
            "completedDistance": f(-last["length"]),
            "distance": f(f(-last["length"]) + local),
        }

    def update_route(self, state: dict, previous, current) -> dict:
        initial = dict(state)
        section_index = initial["section"]
        lap = initial["lap"]
        completed = initial["completedDistance"]
        moved_forward = False
        transitions = 0
        self_loop = False

        while True:
            crossed = False
            section = self.sections[section_index]
            for edge in section["outgoing"]:
                crossing = gate_crossing(edge["gate"], previous, current) > 0
                if not crossing:
                    for following in self.sections[edge["section"]]["outgoing"]:
                        if following["section"] == section_index:
                            continue
                        if gate_crossing(following["gate"], previous, current) > 0:
                            crossing = True
                            break
                if not crossing:
                    continue
                completed = f(completed + section["length"])
                to = edge["section"]
                section_index = to
                if to == self.first or (
                        edge["gate"].get("final") and self.lap_target is not None
                        and initial["lap"] == self.lap_target):
                    lap += 1
                state = {
                    **initial, "section": section_index, "lap": lap,
                    "localDistance": 0.0, "completedDistance": completed,
                    "distance": completed,
                }
                moved_forward = True
                crossed = True
                if to == section_index:
                    self_loop = True
                break
            if not crossed or self_loop:
                break
            transitions += 1
            if transitions > len(self.sections) * 2:
                raise RuntimeError("route forward transition did not converge")

        if not moved_forward:
            while True:
                crossed = False
                section = self.sections[section_index]
                for edge in section["incoming"]:
                    if gate_crossing(edge["gate"], previous, current) >= 0:
                        continue
                    to = edge["section"]
                    section_index = to
                    completed = f(completed - self.sections[to]["length"])
                    if section is self.sections[self.first]:
                        lap = lap - 1 if lap > 0 else 0
                    state = {
                        **initial, "section": section_index, "lap": lap,
                        "localDistance": 0.0, "completedDistance": completed,
                        "distance": completed,
                    }
                    crossed = True
                    if section is self.sections[to]:
                        self_loop = True
                    break
                if not crossed or self_loop:
                    break
                transitions += 1
                if transitions > len(self.sections) * 2:
                    raise RuntimeError("route reverse transition did not converge")

        local = project_section_distance(current, self.sections[section_index])
        return {
            **initial, "section": section_index, "lap": lap,
            "localDistance": local, "completedDistance": completed,
            "distance": f(completed + local),
        }

    def refresh_projection(self, state: dict, position) -> dict:
        local = project_section_distance(position, self.sections[state["section"]])
        return {**state, "localDistance": local,
                "distance": f(state["completedDistance"] + local)}

    def local_progress(self, state: dict, position) -> float:
        section = state["section"]
        gate_in = self.info["gateIn"][section]
        gate_out = self.info["gateOut"][section]
        a = max(0.0, (position[0] - gate_in["c"][0]) * gate_in["n"][0]
                + (position[1] - gate_in["c"][1]) * gate_in["n"][1]
                + (position[2] - gate_in["c"][2]) * gate_in["n"][2])
        b = max(0.0, (gate_out["c"][0] - position[0]) * gate_out["n"][0]
                + (gate_out["c"][1] - position[1]) * gate_out["n"][1]
                + (gate_out["c"][2] - position[2]) * gate_out["n"][2])
        if a + b > 1e-6:
            branch = self.info.get("branchProgress")
            chord = branch["metres"][section] if branch else self.info["chord"][section]
            return chord * a / (a + b)
        return 0.0
