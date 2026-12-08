#!/usr/bin/env python3
"""Compares a trace of the JS engine (tools/trace-js.ts) with one of the native engine (kart-native-env --trace).

Every number in both files is the 16 hex digits of a float64, so "equal" means equal bits (any NaN equals any NaN).
Prints the first value that differs, by name, and exits 1; exits 0 when the files agree on every value.
"""
import struct
import sys


def number(token):
    return struct.unpack("<d", struct.pack("<Q", int(token, 16)))[0]


def same(a, b):
    if a == b:
        return True
    x, y = number(a), number(b)
    return x != x and y != y


def main():
    js_path, native_path = sys.argv[1], sys.argv[2]
    names = []
    ticks = decisions = resets = 0
    with open(js_path) as js, open(native_path) as native:
        line_no = 0
        for js_line in js:
            if js_line.startswith("F "):
                names = js_line.split()[1:]
                continue
            native_line = native.readline()
            line_no += 1
            if not native_line:
                print(f"native trace ends early at line {line_no} (after {ticks} ticks, {decisions} decisions)")
                return 1
            a, b = js_line.split(), native_line.split()
            kind = a[0]
            if kind != b[0] or a[1] != b[1] or len(a) != len(b):
                print(f"line {line_no}: JS has '{' '.join(a[:2])}' with {len(a)} fields, native has '{' '.join(b[:2])}' with {len(b)}")
                return 1
            for index in range(2, len(a)):
                if same(a[index], b[index]):
                    continue
                field = index - 2
                if kind == "K":
                    label = names[field] if field < len(names) else f"field {field}"
                elif kind == "D":
                    head = ["reward", "done", "outcome", "progress", "steps", "raceMs"]
                    label = head[field] if field < 6 else f"obs[{field - 6}]"
                else:
                    label = f"obs[{field}]"
                print(f"FIRST DIFFERENCE at line {line_no}: {kind} race {a[1]}, {label}: JS {number(a[index])!r} native {number(b[index])!r}")
                print(f"  after {ticks} ticks, {decisions} decisions, {resets} resets that agreed")
                others = []
                for later in range(index + 1, len(a)):
                    if not same(a[later], b[later]):
                        f2 = later - 2
                        others.append(names[f2] if kind == "K" and f2 < len(names) else str(f2))
                if others:
                    print(f"  also different on this line: {', '.join(others[:40])}{' ...' if len(others) > 40 else ''}")
                return 1
            ticks += kind == "K"
            decisions += kind == "D"
            resets += kind == "R"
        if native.readline():
            print("native trace has more lines than the JS trace")
            return 1
    print(f"IDENTICAL: {ticks} ticks, {decisions} decisions, {resets} resets, every value bit for bit")
    return 0


if __name__ == "__main__":
    sys.exit(main())
