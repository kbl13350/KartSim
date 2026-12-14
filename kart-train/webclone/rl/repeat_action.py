"""Versioned six-head actions; original five heads keep the live driver's meaning."""
from __future__ import annotations

import numpy as np

SCHEMA = "kart-action-repeat-v2"
EVENT_SCHEMA = "ordered-events-v1"
HEADS = (4, 3, 2, 2, 2, 5)
REPEAT_ORDER = ((), (0,), (1,), (0, 1), (1, 0))
KEY_ORDER = (("up", 2), ("down", 3), ("left", 0), ("right", 1),
             ("drift", 4), ("boost", 5), ("exceed", 8))


def metadata():
    return {"actionSchema": SCHEMA, "eventSchema": EVENT_SCHEMA, "heads": list(HEADS),
            "repeatOrder": [list(x) for x in REPEAT_ORDER], "ordinaryMode": "zero-drop-v8",
            "repeat": 1}


def validate_metadata(doc):
    for key, expected in metadata().items():
        if doc.get(key) != expected:
            raise ValueError(f"invalid repeat-v2 {key}: expected {expected!r}")


def validate_choices(choices):
    a = np.asarray(choices)
    if a.ndim < 1 or a.shape[-1] != 6 or a.dtype.kind not in "iu":
        raise ValueError("repeat-v2 choices must be integers ending in six heads")
    if np.any(a < 0) or np.any(a >= np.asarray(HEADS)):
        raise ValueError("repeat-v2 head choice out of range")
    return a


def append_repeat(ordinary_edges, repeat):
    if isinstance(repeat, bool) or not isinstance(repeat, (int, np.integer)) or not 0 <= repeat < 5:
        raise ValueError("repeat head must be 0..4")
    result = [{"action": e["action"], "down": e["down"]} for e in ordinary_edges]
    result.extend({"action": action, "down": True} for action in REPEAT_ORDER[repeat])
    if len(result) > 64:
        raise ValueError("repeat-v2 exceeds ordered-events-v1 event capacity")
    return result


def repeat_label(raw_edges, ordinary_edges):
    """Return the unique repeat suffix, or reject a tick outside this action schema."""
    for repeat in range(5):
        if raw_edges == append_repeat(ordinary_edges, repeat):
            return repeat
    raise ValueError("tick cannot be represented as ordinary edges followed by one repeat head")


def decode_raw_choices(ticks):
    """Infer five-head candidates only. Exact representability is checked against live execution."""
    held = {key: False for key, _ in KEY_ORDER}
    by_action = {action: key for key, action in KEY_ORDER}
    choices = []
    for tick in ticks:
        edges = tick.get("edges")
        if not isinstance(edges, list):
            raise ValueError("raw edges are required; held keys cannot recover repeat labels")
        before_up = held["up"]
        for edge in edges:
            action, down = edge.get("action"), edge.get("down")
            if type(action) is not int or type(down) is not bool or action not in (0, 1, 2, 3, 4, 5, 6, 8, 11):
                raise ValueError("invalid raw driving edge")
            if action == 11 and down:
                raise ValueError("reset-down is unsupported by driveByEdges")
            if action in by_action:
                held[by_action[action]] = down
        steer = 3 if held["left"] and held["right"] else 1 if held["left"] else 2 if held["right"] else 0
        pulse = before_up and sum(e["action"] == 2 for e in edges) >= 2
        choices.append([steer, 0 if pulse else 1, int(held["drift"]),
                        int(held["boost"] or any(e == {"action": 5, "down": True} for e in edges)),
                        int(held["exceed"] or any(e == {"action": 8, "down": True} for e in edges))])
    return np.asarray(choices, dtype=np.int64).reshape(-1, 5)


def ordered_events_torch(held, wanted, pulses, repeat):
    """Pack ordinary KEY_ORDER transitions then real down events, wholly on the tensor device.

    held/wanted: [B,7] bool, pulses: [B,3] for up/boost/exceed, repeat: [B].
    The ordinary keys and pulses must come from the existing five-head live rules.
    """
    import torch
    if held.ndim != 2 or held.shape[1] != 7 or wanted.shape != held.shape:
        raise ValueError("expected held/wanted [B,7]")
    batch = held.shape[0]
    if pulses.shape != (batch, 3) or repeat.shape != (batch,):
        raise ValueError("expected pulses [B,3] and repeat [B]")
    if repeat.dtype not in (torch.int32, torch.int64):
        raise ValueError("repeat choices must be integers")
    torch._assert_async(((repeat >= 0) & (repeat < 5)).all(), "invalid repeat choice")
    events = torch.zeros((batch, 16, 2), device=held.device, dtype=torch.int32)
    lengths = torch.zeros(batch, device=held.device, dtype=torch.int32)
    lanes = torch.arange(batch, device=held.device)
    held, wanted = held.bool(), wanted.bool()

    def emit(action, down, valid):
        # Invalid slots write the sentinel tail; their lengths stay unchanged.
        slot = torch.where(valid, lengths.long(), 15)
        events[lanes, slot, 0] = action.to(torch.int32) if isinstance(action, torch.Tensor) else action
        events[lanes, slot, 1] = down.to(torch.int32) if isinstance(down, torch.Tensor) else int(down)
        lengths.add_(valid.to(torch.int32))

    pulse_cols = {0: 0, 5: 1, 6: 2}
    for col, (_, action) in enumerate(KEY_ORDER):
        p = pulses[:, pulse_cols[col]].bool() & held[:, col] & wanted[:, col] if col in pulse_cols else torch.zeros(batch, device=held.device, dtype=torch.bool)
        emit(action, False, p)
        emit(action, wanted[:, col], p | (held[:, col] != wanted[:, col]))
    first = torch.where((repeat == 1) | (repeat == 3), 0, 1)
    emit(first, True, repeat != 0)
    emit(1 - first, True, repeat >= 3)
    return events, lengths
