import json
import sys

from validate import expected_state, compare


def main() -> int:
    trace = json.load(open(sys.argv[1], encoding="utf-8"))
    subs = trace["substeps"]
    if len(sys.argv) > 2:
        subs = subs[: int(sys.argv[2])]
    keys = {}
    frames = 0
    for k in range(len(subs) - 1):
        a = subs[k]
        b = subs[k + 1]
        if b["i"] != a["i"] + 1:
            continue
        # one frame = 8 substeps; only compare at the boundary
        if (a["i"] + 1) % 8 != 0:
            continue
        frames += 1
        want = expected_state(a["after"], a["after"]["state"])
        nxt = expected_state(b["before"], b["before"]["state"])
        for key, w, g in compare(nxt, want, 0.0):
            keys.setdefault(key, [0, g, w])
            keys[key][0] += 1
            keys[key][2] = w
    print(f"frames {frames}")
    for key, (count, first, last) in sorted(keys.items(), key=lambda kv: -kv[1][0]):
        print(f"{count:5d}  {key}: {first} -> {last}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
