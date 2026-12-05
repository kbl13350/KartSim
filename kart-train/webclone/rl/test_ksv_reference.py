import math
import unittest

import ksv_reference


def square_sections():
    corners = [(0, 0), (100, 0), (100, 100), (0, 100), (0, 200)]
    rows = []
    for i in range(4):
        a, b = corners[i], corners[i + 1]
        rows.append({"id": i, "points": [a, b], "next": [i + 1] if i < 3 else [],
                     "distance": i * 100.0,
                     "length": math.dist(a, b), "start": a})
    return rows


def square_stamps(seconds=40, countdown=7.0, step=0.1):
    """A car leaving the grid at `countdown` and driving 100 m/s around the square."""
    stamps = [{"time": 0, "x": 0, "y": 0, "z": 0}]
    per_side = 1.0
    total = 4 * per_side
    tick = 0
    while tick * step <= seconds + countdown + 3:
        t = tick * step
        drive = max(0.0, t - countdown)
        if drive >= total:
            x, z = 0.0, 200.0
        else:
            side = min(3, int(drive / per_side))
            along = drive - side * per_side
            corners = [(0, 0), (100, 0), (100, 100), (0, 100), (0, 200)]
            a, b = corners[side], corners[side + 1]
            x = a[0] + (b[0] - a[0]) * along
            z = a[1] + (b[1] - a[1]) * along
        stamps.append({"time": round(t * 10), "x": x * 10, "y": -z * 10, "z": 0})
        tick += 1
    return stamps


class KsvReferenceTest(unittest.TestCase):
    def test_build_aligns_the_finish_with_the_header_time(self):
        ref = ksv_reference.build("test", "run.ksv", 4000, square_stamps(seconds=4), square_sections())
        self.assertEqual(ref["format"], ksv_reference.FORMAT)
        self.assertEqual(ref["track"], "test")
        self.assertAlmostEqual(ref["timeMs"], 4000)
        self.assertGreaterEqual(ref["firstMoveMs"], 7000)
        self.assertAlmostEqual(ref["finishProgress"], 400.0, delta=2.0)
        self.assertEqual(ref["samples"][0], [0, 0.0])
        self.assertEqual(ref["samples"][-1][0], 4000)
        self.assertAlmostEqual(ref["samples"][-1][1], ref["finishProgress"], delta=0.001)
        self.assertGreater(ref["finishSpeed"], 0)

    def test_samples_and_line_never_go_backwards(self):
        ref = ksv_reference.build("test", "run.ksv", 4000, square_stamps(seconds=4), square_sections())
        progress = [p for _, p in ref["samples"]]
        self.assertEqual(progress, sorted(progress))
        line = [p for p, _, _ in ref["line"]]
        self.assertEqual(line, sorted(line))
        self.assertGreater(len(ref["line"]), 100)

    def test_short_recording_is_rejected(self):
        with self.assertRaises(ValueError):
            ksv_reference.build("test", "run.ksv", 4000, square_stamps(seconds=4)[:3], square_sections())

    def test_best_time_must_be_positive(self):
        with self.assertRaises(ValueError):
            ksv_reference.build("test", "run.ksv", 0, square_stamps(seconds=4), square_sections())


if __name__ == "__main__":
    unittest.main()
