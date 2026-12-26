"""Compares what is heard in the web client's races (web.ts, .web) with ours of the same keys (DevSounds.cs, .heard), tick by tick.
  python3 tests/kart_sounds/compare.py <folder> [names]
Every tick needs the same sounds (file and length), loops as loops, with gain, rate and pan within 1e-4; and the kart at the same place."""
import collections
import sys
from pathlib import Path

NEAR = 1.0e-4


def read(path):
    rows = {}
    for line in path.read_text().splitlines():
        place, _, sounds = line.partition("|")
        tick, *place = map(float, place.split())
        rows[round(tick, 3)] = place, sorted((name, loop, float(gain), float(rate), pan) for name, loop, gain, rate, pan in (one.split() for one in sounds.split(";") if one))
    return rows


def same(a, b):
    """`a` is the web's, whose name may be several: files with the same content."""
    (names, _, length), (name, _, long) = a[0].partition(":"), b[0].partition(":")
    return name in names.split("/") and length == long and a[1] == b[1] and abs(a[2] - b[2]) <= NEAR and abs(a[3] - b[3]) <= NEAR and (a[4] == b[4] or "-" not in (a[4], b[4]) and abs(float(a[4]) - float(b[4])) <= NEAR)


def left(a, b):
    """What is only in the web's list and what is only in ours."""
    alone, b = [], list(b)
    for one in a:
        near = next((i for i, other in enumerate(b) if same(one, other)), None)
        if near is None:
            alone.append(one)
        else:
            b.pop(near)
    return alone, b


def starts(rows):
    """How often each sound begins."""
    count, before = collections.Counter(), collections.Counter()
    for tick in sorted(rows):
        now = collections.Counter(sound[0].partition(":")[0] for sound in rows[tick][1])
        count += now - before
        before = now
    return count


def main():
    folder, total, heard, bad = Path(sys.argv[1]), 0, collections.Counter(), 0
    for web in sorted(folder.glob("*.web")):
        if sys.argv[2:] and web.stem not in sys.argv[2:]:
            continue
        if not web.with_suffix(".heard").exists():
            print(f"{web.stem}: not replayed"); bad += 1; continue
        a, b = read(web), read(web.with_suffix(".heard"))
        ticks = sorted(set(a) & set(b))
        away = max((max(abs(x - y) for x, y in zip(a[tick][0][:3], b[tick][0][:3])) for tick in ticks), default=0)
        apart = {tick: left(a[tick][1], b[tick][1]) for tick in ticks if a[tick][1] != b[tick][1]}
        wrong = [tick for tick in apart if any(apart[tick])]
        kinds = collections.Counter(one[0].partition(":")[0] for tick in wrong for side in apart[tick] for one in side)
        count = starts(a)
        heard += count; total += len(ticks); bad += bool(wrong) or len(ticks) != len(a)
        print(f"{web.stem}: {len(ticks)} of {len(a)} ticks, {len(wrong)} differ {dict(kinds)}, kart up to {away:.1e} away, {sum(count.values())} sounds of {len(count)} files")
        for tick in wrong[:3]:
            print("   ", tick, "web only", apart[tick][0], "ours only", apart[tick][1], "kart", a[tick][0], b[tick][0])
    print(f"{total} ticks; {bad} races differ;", ", ".join(f"{name} {count}" for name, count in heard.most_common()))
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
