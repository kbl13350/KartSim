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


def loop_sections(side=1000.0):
    """A closed square: four straight sections, one lap is 4 * side metres."""
    corners = [(0, 0), (side, 0), (side, side), (0, side)]
    return [{"id": i, "points": [corners[i], corners[(i + 1) % 4]], "next": [(i + 1) % 4],
             "distance": i * side, "length": side, "start": corners[i]} for i in range(4)]


def loop_stamps(laps=2, speed=100.0, side=1000.0, countdown=7.0, slide=(), rotation=True):
    """Stamps of a kart lapping the square at `speed`, as a KSV stores them (0.1 s apart).

    `slide` is a list of (from, to) race seconds in which the nose points 40 degrees off the travel, as in a drift.
    """
    corners = [(0, 0), (side, 0), (side, side), (0, side)]
    yaw = [90, 0, 270, 180]  # the file's rotation for a nose along +x, +z, -x, -z
    stamps, tick = [], 0
    total = laps * 4 * side / speed
    while tick * 0.1 <= total + countdown + 1:
        t = tick * 0.1
        drive = min(max(0.0, t - countdown), total)
        metres = drive * speed
        index = int(metres // side) % 4
        along = metres - (metres // side) * side
        a, b = corners[index], corners[(index + 1) % 4]
        x, z = a[0] + (b[0] - a[0]) * along / side, a[1] + (b[1] - a[1]) * along / side
        stamp = {"time": round(t * 10), "x": x * 10, "y": -z * 10, "z": (12.5 - 590) * 50, "status": 0}
        if rotation:
            angle = yaw[index] + (40 if any(lo <= drive <= hi for lo, hi in slide) else 0)
            stamp.update(w=round(math.cos(math.radians(angle) / 2) * 1e4), qx=0, qy=0,
                         qz=round(math.sin(math.radians(angle) / 2) * 1e4))
        stamps.append(stamp)
        tick += 1
    return stamps


class KsvPracticeStartTest(unittest.TestCase):
    def build(self, **options):
        return ksv_reference.build("test", "run.ksv", 79000, loop_stamps(**options), loop_sections())

    def test_starts_are_the_clean_moments_of_the_run(self):
        starts = self.build()["starts"]
        self.assertGreater(len(starts), 500)
        for progress, x, height, z, fx, fz, speed, section, lap in starts:
            # after the launch has settled, before the finish
            self.assertGreaterEqual(progress, 300 - 1)
            self.assertLessEqual(progress, 7900 - 200 + 1)
            self.assertAlmostEqual(speed, 100.0, delta=0.5)
            self.assertAlmostEqual(height, 12.5, places=2)
            self.assertAlmostEqual(math.hypot(fx, fz), 1.0, places=3)
            side = int(progress // 1000) % 4
            self.assertEqual(section, side)
            self.assertEqual((round(fx), round(fz)), [(1, 0), (0, 1), (-1, 0), (0, -1)][side])
            self.assertEqual(lap, 1 if progress < 4000 else 2)
            inside = progress % 4000
            self.assertTrue(5 <= inside <= 3995, "a start next to the lap line would be on an uncertain lap")
            # on the road it was recorded on
            expected = [(inside, 0), (1000, inside - 1000), (3000 - inside, 1000), (0, 4000 - inside)][side]
            self.assertAlmostEqual(x, expected[0], delta=0.6)
            self.assertAlmostEqual(z, expected[1], delta=0.6)

    def test_no_start_where_the_nose_is_off_the_travel(self):
        # At a square corner the travel over 0.2 s is diagonal while the nose still points along one side.
        corners = [progress for progress, *_ in self.build()["starts"] if abs(progress % 1000) < 1 or progress % 1000 > 999]
        self.assertEqual(corners, [])
        sliding = self.build(slide=[(12.0, 15.0)])["starts"]
        self.assertEqual([row[0] for row in sliding if 1200 <= row[0] <= 1500], [])
        self.assertTrue(any(1100 <= row[0] < 1200 for row in sliding))
        self.assertTrue(any(1500 < row[0] <= 1600 for row in sliding))

    def test_stamps_without_rotation_use_the_travel_direction(self):
        starts = self.build(rotation=False)["starts"]
        self.assertGreater(len(starts), 500)
        self.assertTrue(all(abs(math.hypot(row[4], row[5]) - 1) < 1e-3 for row in starts))

    def test_a_crawling_run_has_no_starts(self):
        reference = ksv_reference.build("test", "run.ksv", 79000, loop_stamps(laps=1, speed=10.0, side=197.5), loop_sections(197.5))
        self.assertEqual(reference["starts"], [])


if __name__ == "__main__":
    unittest.main()
