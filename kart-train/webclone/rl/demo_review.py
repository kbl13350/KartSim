"""玩家示范复盘: two races of one track, compared corner by corner.

Both races are 指法 files that carry the kart's state of every physics tick (a player's 录制示范, an AI's
exported run). Each is laid along the track's route in metres (the same projection the KSV reference uses), the
corners are found from the direction the karts actually travelled, and every corner and every straight between two
corners is measured for both: time spent, speed in, lowest speed, speed out, where the drift began and how long it
was held, gauge collected, boosters fired, hard losses of speed.

Why the corners come from the driven lines and not from the track file: a route section's polyline is the engine's
own (its points do not form a clean centre line), while the travel direction of a kart that got round the lap is
smooth and turns exactly where the road does.

Nothing here judges or rewards: it says where the two races differ, in the driver's terms.
"""
from __future__ import annotations

import math

import fingering
import ksv_reference

KEYS = ("up", "down", "left", "right", "drift", "boost", "exceed")
KEY_OF = {0: "left", 1: "right", 2: "up", 3: "down", 4: "drift", 5: "boost", 8: "exceed"}
GRID_M = 5.0            # the lap is looked at every 5 m
WINDOW_M = 40.0         # the travel direction is compared across this distance
CORNER_DEG = 10.0       # turning more than this across WINDOW_M: inside a corner
MIN_CORNER_DEG = 25.0   # a corner turns at least this much in all
MERGE_M = 30.0          # two bends of one direction closer than this are one corner
LEAD_M = 60.0           # a corner's drift may begin this far before it
MIN_SPEED_MS = 5.0      # slower than this the travel direction says nothing
HIT_WINDOW_S = 0.13     # a hard loss of speed: a quarter of the speed gone within this time
HIT_FROM_KMH = 100.0
PROFILE_M = 10.0


def _progress(points, doc):
    """Metres along the route for every (x, z), never decreasing: ksv_reference.project() for per-tick positions."""
    by_id, incoming = ksv_reference._sections(doc["sections"])
    if not by_id:
        raise ValueError("赛道没有可用的分段路线")
    first_id = doc.get("first") if doc.get("first") in by_id else min(by_id)
    starts = {section_id for section_id, section in by_id.items() if first_id in (section.get("next") or ())}
    starts.add(first_id)
    _, current, local = ksv_reference._nearest(by_id, points[0][0], points[0][1], starts)
    if current is None:
        raise ValueError("这场比赛的起点不在赛道分段上")
    completed = -float(by_id[current]["length"]) if current in starts - {first_id} else 0.0
    previous = max(0.0, completed + local)
    found = []
    for x, z in points:
        allowed = {current, *by_id[current].get("next", ()), *incoming.get(current, ())}
        distance, candidate, local = ksv_reference._nearest(by_id, x, z, allowed)
        if distance > 10.0:
            other_d, other, other_local = ksv_reference._nearest(by_id, x, z, by_id)
            if other_d + 5.0 < distance:
                distance, candidate, local = other_d, other, other_local
        if candidate is not None and candidate != current:
            if candidate in by_id[current].get("next", ()):
                completed += float(by_id[current]["length"])
            elif current in by_id[candidate].get("next", ()):
                completed -= float(by_id[candidate]["length"])
            elif by_id[candidate].get("distance") is not None:
                # a jump (a rescue put the kart elsewhere): keep the lap count, take the place within the lap
                lap = math.floor(previous / doc["lapLength"]) if doc.get("lapLength") else 0
                completed = lap * float(doc.get("lapLength") or 0) + float(by_id[candidate]["distance"])
            current = candidate
        previous = max(previous, completed + local)
        found.append(previous)
    return found


def trace(data, doc):
    """A race as columns, one entry per physics tick: the kart after that tick and the keys held during it."""
    if not fingering.is_fingering(data):
        raise ValueError("这不是指法 JSON。")
    tick_s = fingering.tick_ms(data) / 1000
    held = dict.fromkeys(KEYS, False)
    t, points, kmh, heading, moving, gauge, nitro, keys = [], [], [], [], [], [], [], {key: [] for key in KEYS}
    for index, tick in enumerate(data["ticks"]):
        state = tick.get("state") if isinstance(tick, dict) else None
        if not isinstance(state, list) or len(state) < 8 or not all(isinstance(value, (int, float)) for value in state[:8]):
            raise ValueError("这份指法没有逐拍的车辆状态，不能逐弯对比（只有按键的“标准核心”文件要先在游戏页重放一遍再导出）。")
        if isinstance(tick.get("keys"), dict):
            held = {key: bool(tick["keys"].get(key)) for key in KEYS}
        else:
            for edge in tick.get("edges") or ():
                key = KEY_OF.get(edge.get("action")) if isinstance(edge, dict) else None
                if key:
                    held[key] = bool(edge.get("down"))
        speed = math.hypot(state[3], state[5])
        t.append((index + 1) * tick_s)
        points.append((state[0], state[2]))
        kmh.append(speed * 3.6)
        moving.append(speed >= MIN_SPEED_MS)
        heading.append(math.atan2(state[3], state[5]) if speed >= MIN_SPEED_MS else (heading[-1] if heading else 0.0))
        gauge.append(float(state[6]))
        nitro.append(float(state[7]))
        for key in KEYS:
            keys[key].append(held[key])
    race = data.get("race") if isinstance(data.get("race"), dict) else {}
    return {"t": t, "p": _progress(points, doc), "kmh": kmh, "heading": heading, "moving": moving, "gauge": gauge,
            "nitro": nitro, "keys": keys, "tick": tick_s, "x": [x for x, _ in points], "z": [z for _, z in points],
            "seconds": float(race.get("raceMs") or 0) / 1000 or t[-1]}


def _index_at(run, metres, start=0):
    """The first tick at or past a route distance; None when the race never got there."""
    lo, hi, p = start, len(run["p"]), run["p"]
    if not p or p[-1] < metres:
        return None
    while lo < hi:
        mid = (lo + hi) // 2
        if p[mid] < metres:
            lo = mid + 1
        else:
            hi = mid
    return lo


def _turn(a, b):
    return (b - a + math.pi) % (2 * math.pi) - math.pi


def turn_profile(runs, lap_length):
    """Degrees the travel direction turns across WINDOW_M, every GRID_M of a lap: the mean of every lap of every run.

    None where no run drove at a useful speed. Positive and negative are the two directions; which is left is
    read from the steering keys afterwards (corner_list)."""
    cells = max(1, int(lap_length // GRID_M))
    total, count = [0.0] * cells, [0] * cells
    for run in runs:
        laps = int(run["p"][-1] // lap_length) + 1
        for lap in range(laps):
            for cell in range(cells):
                centre = lap * lap_length + cell * GRID_M
                if centre > run["p"][-1]:
                    continue
                # at the two ends of a race the window is as long as the race allows
                before = _index_at(run, max(0.0, centre - WINDOW_M / 2))
                after = _index_at(run, min(run["p"][-1], centre + WINDOW_M / 2))
                if before is None or after is None or after <= before or not (run["moving"][before] and run["moving"][after]):
                    continue
                # the turn is summed tick by tick so that a turn of more than half a circle is not folded
                turned, last = 0.0, run["heading"][before]
                for index in range(before + 1, after + 1):
                    if run["moving"][index]:
                        turned += _turn(last, run["heading"][index])
                        last = run["heading"][index]
                total[cell] += math.degrees(turned)
                count[cell] += 1
    return [total[cell] / count[cell] if count[cell] else None for cell in range(cells)]


def corner_list(profile, runs, lap_length):
    """[{from, to, turn, side}] of the lap's corners, in metres from the start line, in driving order."""
    cells, groups, current = len(profile), [], None
    for cell, turn in enumerate(profile):
        sign = 0 if turn is None or abs(turn) < CORNER_DEG else (1 if turn > 0 else -1)
        if sign and current and current["sign"] == sign and cell - current["last"] <= MERGE_M / GRID_M + 1:
            current["last"] = cell
        elif sign:
            current = {"sign": sign, "first": cell, "last": cell}
            groups.append(current)
    found = []
    for group in groups:
        # the profile holds the turn across a window: summed every GRID_M it counts each degree WINDOW_M / GRID_M times
        turned = sum(profile[cell] or 0.0 for cell in range(group["first"], group["last"] + 1)) * GRID_M / WINDOW_M
        if abs(turned) < MIN_CORNER_DEG:
            continue
        start, end = group["first"] * GRID_M, min(lap_length, (group["last"] + 1) * GRID_M)
        left = right = 0
        for run in runs:
            for lap in range(int(run["p"][-1] // lap_length) + 1):
                first, last = _index_at(run, lap * lap_length + start), _index_at(run, lap * lap_length + end)
                if first is None or last is None:
                    continue
                left += sum(run["keys"]["left"][first:last])
                right += sum(run["keys"]["right"][first:last])
        found.append({"from": round(start, 1), "to": round(end, 1), "turn": round(abs(turned)),
                      "side": "左" if left > right else "右" if right > left else "", "sign": group["sign"]})
    return found


def segments(corners, lap_length, laps):
    """Every lap cut into its corners and the straights between them, in driving order."""
    found = []
    for lap in range(laps):
        at, number = 0.0, 0
        for corner in corners:
            if corner["from"] - at >= GRID_M:
                found.append({"lap": lap + 1, "kind": "straight", "from": lap * lap_length + at,
                              "to": lap * lap_length + corner["from"], "name": f"第 {lap + 1} 圈 · 弯 {number + 1} 前的直道"})
            number += 1
            found.append({"lap": lap + 1, "kind": "corner", "corner": number, "from": lap * lap_length + corner["from"],
                          "to": lap * lap_length + corner["to"], "turn": corner["turn"], "side": corner["side"],
                          "name": f"第 {lap + 1} 圈 · 弯 {number}" + (f"（{corner['side']}，约 {corner['turn']}°）" if corner["side"] else f"（约 {corner['turn']}°）")})
            at = corner["to"]
        if lap_length - at >= GRID_M:
            found.append({"lap": lap + 1, "kind": "straight", "from": lap * lap_length + at, "to": (lap + 1) * lap_length,
                          "name": f"第 {lap + 1} 圈 · " + ("终点前的直道" if corners else "整圈")})
    return found


def measure(run, segment):
    """What one race did in one segment; None when it never drove through all of it."""
    first, last = _index_at(run, segment["from"]), _index_at(run, segment["to"])
    if first is None:
        return None
    if last is None:  # the finish line is the end of the last segment: the race stops a tick short of or past it
        if segment["to"] - run["p"][-1] > GRID_M:
            return None
        last = len(run["p"]) - 1
    if last <= first:
        return None
    lead = _index_at(run, max(0.0, segment["from"] - LEAD_M)) if segment["kind"] == "corner" else first
    lead = first if lead is None else lead
    drift, boost = run["keys"]["drift"], run["nitro"]
    presses = [index for index in range(max(lead, 1), last) if drift[index] and not drift[index - 1]]
    if segment["kind"] == "corner" and lead > 0 and drift[lead] and drift[lead - 1]:
        presses.insert(0, lead)  # already drifting when the corner's approach began
    fired = [index for index in range(max(first, 1), last + 1) if boost[index] < boost[index - 1]]
    gained = 0.0
    for index in range(max(first, 1), last + 1):
        step = run["gauge"][index] - run["gauge"][index - 1]
        if step > 0:
            gained += step
        elif step < 0 and run["nitro"][index] > run["nitro"][index - 1]:
            gained += 1.0 - run["gauge"][index - 1] + run["gauge"][index]  # the gauge filled up and started again
    window = max(1, round(HIT_WINDOW_S / run["tick"]))
    hits, lost, quiet = 0, 0.0, -1
    for index in range(first + window, last + 1):
        before = run["kmh"][index - window]
        if index > quiet and before >= HIT_FROM_KMH and run["kmh"][index] < 0.75 * before:
            low = min(run["kmh"][index:min(last + 1, index + 4 * window)])
            hits, lost, quiet = hits + 1, lost + before - low, index + round(1.5 / run["tick"])
    return {"time": round(run["t"][last] - run["t"][first], 3), "entryKmh": round(run["kmh"][first]),
            "minKmh": round(min(run["kmh"][first:last + 1])), "exitKmh": round(run["kmh"][last]),
            "driftAt": round(run["p"][presses[0]] - segment["from"]) if presses else None,
            "driftS": round(sum(drift[lead:last]) * run["tick"], 2), "drifts": len(presses),
            "gauge": round(gained, 2), "boosts": [round(run["p"][index] - segment["from"]) for index in fired],
            "hits": hits, "lostKmh": round(lost)}


def _where(metres):
    return f"入弯前 {abs(metres)} 米" if metres < 0 else f"入弯后 {metres} 米" if metres > 0 else "入弯点"


def findings(segment, a, b, names):
    """The differences of one segment that a driver can act on, as sentences. a and b are measure() of the two races."""
    first, second = names
    found = []
    if segment["kind"] == "corner":
        if a["drifts"] and b["drifts"] and abs(a["driftAt"] - b["driftAt"]) >= 8:
            later = first if a["driftAt"] > b["driftAt"] else second
            found.append(f"{later}的漂移晚 {abs(a['driftAt'] - b['driftAt'])} 米开始（{first}：{_where(a['driftAt'])}；{second}：{_where(b['driftAt'])}）")
        elif bool(a["drifts"]) != bool(b["drifts"]):
            does, other, row = (first, second, a) if a["drifts"] else (second, first, b)
            found.append(f"{does}在这个弯漂移了 {row['driftS']:g} 秒（从{_where(row['driftAt'])}开始），{other}没有漂移")
        if abs(a["gauge"] - b["gauge"]) >= 0.15:
            found.append(f"集气：{first} {a['gauge']:g} 管，{second} {b['gauge']:g} 管")
    for key, label in (("entryKmh", "入弯速度" if segment["kind"] == "corner" else "进入时速度"),
                       ("minKmh", "最低速度"), ("exitKmh", "出弯速度" if segment["kind"] == "corner" else "离开时速度")):
        if abs(a[key] - b[key]) >= 10:
            found.append(f"{label}：{first} {a[key]}，{second} {b[key]} km/h")
    for who, row in ((first, a), (second, b)):
        if row["hits"]:
            found.append(f"{who}在这里撞了 {row['hits']} 次，掉了约 {row['lostKmh']} km/h")
    if len(a["boosts"]) != len(b["boosts"]):
        found.append(f"喷气：{first} {len(a['boosts'])} 次，{second} {len(b['boosts'])} 次")
    elif a["boosts"] and abs(a["boosts"][0] - b["boosts"][0]) >= 15:
        found.append(f"第一次喷气的位置：{first}在这一段的第 {a['boosts'][0]} 米，{second}在第 {b['boosts'][0]} 米")
    return found


def _speed_profile(run, total):
    cells = int(total // PROFILE_M) + 1
    speeds, times = [], []
    for cell in range(cells):
        index = _index_at(run, cell * PROFILE_M)
        speeds.append(None if index is None else round(run["kmh"][index]))
        times.append(None if index is None else run["t"][index])
    return speeds, times


def review(first, second, doc, names=("你", "AI")):
    """The comparison of two races of one track: `first` against `second` (指法 files), `doc` the track's sections.

    delta is first minus second: positive where the first race was slower. The segments' deltas add up to the
    difference of the two races over the distance both of them drove."""
    lap_length = float(doc["lapLength"])
    if lap_length <= 0:
        raise ValueError("赛道没有圈长，不能按路程对比。")
    a, b = trace(first, doc), trace(second, doc)
    runs = [a, b]
    laps = max(1, round(min(a["p"][-1], b["p"][-1]) / lap_length))
    profile = turn_profile(runs, lap_length)
    corners = corner_list(profile, runs, lap_length)
    rows = []
    for segment in segments(corners, lap_length, laps):
        one, two = measure(a, segment), measure(b, segment)
        row = {**segment, "from": round(segment["from"], 1), "to": round(segment["to"], 1), "a": one, "b": two}
        if one and two:
            row["delta"] = round(one["time"] - two["time"], 3)
            row["findings"] = findings(segment, one, two, names)
        rows.append(row)
    compared = [row for row in rows if "delta" in row]
    slower = sorted((row for row in compared if row["delta"] >= 0.05), key=lambda row: -row["delta"])
    faster = sorted((row for row in compared if row["delta"] <= -0.05), key=lambda row: row["delta"])
    total = min(a["p"][-1], b["p"][-1])
    speeds_a, times_a = _speed_profile(a, total)
    speeds_b, times_b = _speed_profile(b, total)
    return {"lapLength": round(lap_length, 1), "laps": laps, "names": list(names),
            "seconds": [round(a["seconds"], 3), round(b["seconds"], 3)],
            "corners": [{key: corner[key] for key in ("from", "to", "turn", "side")} for corner in corners],
            "segments": rows,
            "slower": [{"name": row["name"], "delta": row["delta"], "findings": row["findings"]} for row in slower[:6]],
            "faster": [{"name": row["name"], "delta": row["delta"], "findings": row["findings"]} for row in faster[:6]],
            "totals": {"corners": round(sum(row["delta"] for row in compared if row["kind"] == "corner"), 3),
                       "straights": round(sum(row["delta"] for row in compared if row["kind"] == "straight"), 3),
                       "hits": [sum(row["a"]["hits"] for row in compared), sum(row["b"]["hits"] for row in compared)],
                       "boosts": [sum(len(row["a"]["boosts"]) for row in compared), sum(len(row["b"]["boosts"]) for row in compared)],
                       "driftS": [round(sum(a["keys"]["drift"]) * a["tick"], 1), round(sum(b["keys"]["drift"]) * b["tick"], 1)]},
            "profile": {"step": PROFILE_M, "a": speeds_a, "b": speeds_b,
                        "gap": [None if one is None or two is None else round(one - two, 3) for one, two in zip(times_a, times_b)]}}


def text(result) -> str:
    """The comparison in words: what the coach is given and what the command line prints."""
    first, second = result["names"]
    one, two = result["seconds"]
    lines = [f"{first} {one:.3f} 秒，{second} {two:.3f} 秒；一圈 {result['lapLength']:g} 米，找到 {len(result['corners'])} 个弯。",
             f"弯道里{first}合计{'慢' if result['totals']['corners'] > 0 else '快'} {abs(result['totals']['corners']):.2f} 秒，"
             f"直道上合计{'慢' if result['totals']['straights'] > 0 else '快'} {abs(result['totals']['straights']):.2f} 秒。"]
    for title, rows, word in ((f"{first}比{second}慢得最多的地方", result["slower"], "慢"),
                              (f"{first}比{second}快的地方", result["faster"], "快")):
        if rows:
            lines.append(title + "：")
            lines += [f"  {row['name']}：{word} {abs(row['delta']):.2f} 秒" + ("。" + "；".join(row["findings"]) if row["findings"] else "")
                      for row in rows]
    return "\n".join(lines)
