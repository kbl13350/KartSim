"""How far the pictures of tests/track_pictures.py differ: .work/tracks.csv, and contact sheets (web left, native right).

    python3 tests/track_measure.py                          the table
    python3 tests/track_measure.py before                   the same for the pictures in .work/tracks/before → .work/tracks-before.csv
    python3 tests/track_measure.py native-close             and for the close ones
    python3 tests/track_measure.py native-flat              those of native-flat: the same without the known difference at flat angles
    python3 tests/track_measure.py sheet out.jpg columns width track/view-time …

`mean` is the mean difference of the strongest channel (0…255) of the halved and slightly blurred pictures, `share` the
part of the picture that differs visibly (more than 24), in per cent.
"""
import csv
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent.parent / ".work" / "tracks"
VISIBLE = 24


def small(path):
    with Image.open(path) as picture:
        return np.asarray(picture.convert("RGB").reduce(2).filter(ImageFilter.GaussianBlur(1.2)), np.int16)


def measure(track, side="native"):
    rows = []
    web = "web-close" if side == "native-close" else "web"
    for path in sorted((OUT / web / track).glob("*.jpg")):
        other = OUT / side / track / path.name
        if not other.exists():
            rows.append((track, *path.stem.split("-"), "", ""))
            continue
        far = np.abs(small(path) - small(other)).max(axis=2)
        rows.append((track, *path.stem.split("-"), f"{far.mean():.2f}", f"{(far > VISIBLE).mean() * 100:.2f}"))
    return rows


def sheet(target, columns, width, names):
    height, columns = width * 9 // 16, int(columns)
    lines = (len(names) + columns - 1) // columns
    page = Image.new("RGB", (columns * (2 * width + 6), lines * (height + 2)), (255, 0, 255))
    draw = ImageDraw.Draw(page)
    for place, name in enumerate(names):
        x, y = place % columns * (2 * width + 6), place // columns * (height + 2)
        for side, folder in enumerate(("web", "native")):
            path = OUT / folder / f"{name}.jpg"
            if path.exists():
                with Image.open(path) as picture:
                    page.paste(picture.convert("RGB").resize((width, height), Image.LANCZOS), (x + side * width, y))
        draw.rectangle((x, y, x + 6 * len(name) + 4, y + 11), fill=(0, 0, 0))
        draw.text((x + 2, y), name, fill=(255, 255, 0))
    page.save(target, quality=85)


def main():
    if sys.argv[1:2] == ["sheet"]:
        return sheet(sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5:])
    side = sys.argv[1] if sys.argv[1:] else "native"
    tracks = sorted(folder.name for folder in (OUT / side).iterdir() if (folder / "done.txt").exists())
    with ProcessPoolExecutor(4) as pool, (OUT.parent / ("tracks.csv" if side == "native" else f"tracks-{side}.csv")).open("w", newline="") as target:
        table = csv.writer(target)
        table.writerow(("track", "camera", "time", "mean", "share"))
        worst = []
        for rows in pool.map(measure, tracks, [side] * len(tracks), chunksize=4):
            if not rows:
                continue  # nothing there to stand close to
            table.writerows(rows)
            worst.append(max((float(row[4] or 100), float(row[3] or 255), row[0], f"{row[1]}-{row[2]}") for row in rows))
    worst.sort(reverse=True)
    for limit in (0.25, 0.5, 1, 2, 5, 20):
        print(f"tracks with every picture under {limit} %: {sum(row[0] < limit for row in worst)} of {len(worst)}")
    return None


if __name__ == "__main__":
    main()
