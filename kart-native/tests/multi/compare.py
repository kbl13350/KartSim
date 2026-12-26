#!/usr/bin/env python3
"""Compares two traces of tools/trace-multi.ts and trace-multi bit for bit (every NaN counts as the same NaN) and names
the first value that differs:  compare.py <names.txt> <js.bin> <cpp.bin>"""
import array, struct, sys

def load(path):
    data = array.array("Q")
    with open(path, "rb") as f: data.frombytes(f.read())
    return data

def value(bits): return struct.unpack("<d", struct.pack("<Q", bits))[0]
def is_nan(bits): return (bits & 0x7fffffffffffffff) > 0x7ff0000000000000

def compare(names_path, js_path, cpp_path, limit=8):
    names = open(names_path).read().split()
    js, cpp = load(js_path), load(cpp_path)
    width = len(names)
    if len(js) != len(cpp) or len(js) % width or not js:
        return False, f"sizes differ: {len(js)} and {len(cpp)} values, {width} per tick"
    if js.tobytes() == cpp.tobytes(): return True, f"{len(js) // width} ticks, {width} values each"
    for tick in range(len(js) // width):
        a, b = js[tick * width:(tick + 1) * width], cpp[tick * width:(tick + 1) * width]
        if a == b: continue
        bad = [i for i in range(width) if a[i] != b[i] and not (is_nan(a[i]) and is_nan(b[i]))]
        if bad:
            lines = [f"{names[i]}: js {value(a[i])!r} c++ {value(b[i])!r}" for i in bad[:limit]]
            return False, f"tick {tick} of {len(js) // width}: {len(bad)} values differ\n    " + "\n    ".join(lines)
    return True, f"{len(js) // width} ticks, {width} values each"

if __name__ == "__main__":
    same, text = compare(*sys.argv[1:4], limit=int(sys.argv[4]) if len(sys.argv) > 4 else 8)
    print(("IDENTICAL " if same else "DIFFERENT ") + text)
    sys.exit(0 if same else 1)
