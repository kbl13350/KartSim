"""Tests for 玩家示范: the library of races the player drove (demos.py), their corner-by-corner comparison with
another race (demo_review.py), and the panel's actions for both. Run with python webclone/rl/test_demos.py.

The races are made here: a kart on a rounded rectangle, driven at chosen speeds, written as 指法 files."""
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import demo_review
import demos
import fingering
import panel

TRACK = "test_R01"
SIDE_A, SIDE_B, RADIUS = 400.0, 200.0, 50.0  # straights of 400 m and 200 m joined by quarter circles of 50 m
ARC = math.pi * RADIUS / 2
LAP = 2 * (SIDE_A + SIDE_B) + 4 * ARC
EDGE = {"left": 0, "right": 1, "up": 2, "down": 3, "drift": 4, "boost": 5, "exceed": 8}


def place(metres):
    """(x, z, heading, in a corner) of the centre line: it starts along +z and turns right four times."""
    s = metres % LAP
    x, z, heading = 0.0, 0.0, 0.0
    for index in range(4):
        straight = SIDE_A if index % 2 == 0 else SIDE_B
        if s <= straight:
            return x + math.sin(heading) * s, z + math.cos(heading) * s, heading, False
        s -= straight
        x, z = x + math.sin(heading) * straight, z + math.cos(heading) * straight
        centre = (x + math.cos(heading) * RADIUS, z - math.sin(heading) * RADIUS)
        if s <= ARC:
            angle = s / RADIUS
            return (centre[0] - math.cos(heading + angle) * RADIUS, centre[1] + math.sin(heading + angle) * RADIUS,
                    heading + angle, True)
        s -= ARC
        heading += math.pi / 2
        x, z = centre[0] - math.cos(heading) * RADIUS, centre[1] + math.sin(heading) * RADIUS
    return x, z, heading, False


def sections():
    """The track as the panel's /api/sections gives it: eight sections, a polyline each, distances along the lap."""
    rows, at = [], 0.0
    for index in range(8):
        length = (SIDE_A if index % 4 == 0 else SIDE_B) if index % 2 == 0 else ARC
        steps = max(1, round(length / 5))
        points = [list(place(at + length * step / steps)[:2]) for step in range(steps + 1)]
        rows.append({"id": index, "points": points, "next": [(index + 1) % 8], "distance": round(at, 3), "length": length,
                     "start": points[0]})
        at += length
    return {"track": TRACK, "sections": rows, "lapLength": LAP, "first": 0}


def race(laps=1, straight=80.0, corner=50.0, drift_lead=10.0, boost_at=None, crash_at=None, tick_ms=16, side="right",
         player=True, kart=1587, states=True, finished=True):
    """A 指法 file of a kart following the centre line: `straight` and `corner` are speeds in m/s, the drift key goes
    down `drift_lead` metres before every corner, a booster fires at `boost_at` metres, the kart stops dead at
    `crash_at` metres (a wall)."""
    dt, metres, ticks, held, nitro, gauge = tick_ms / 1000, 0.0, [], dict.fromkeys(EDGE, False), 1.0, 0.0
    crashed, speed = False, straight
    while metres < laps * LAP:
        x, z, heading, turning = place(metres)
        # a kart gains and sheds speed over time (60 m/s² here); only a wall takes it away at once
        target = corner if turning else straight
        speed += max(-60.0 * dt, min(60.0 * dt, target - speed))
        if crash_at is not None and not crashed and metres >= crash_at:
            crashed, speed = True, 2.0
        want = {"up": True, "down": False, "left": turning and side == "left", "right": turning and side == "right",
                "drift": turning or place(metres + drift_lead)[3], "boost": False, "exceed": False}
        fired = boost_at is not None and nitro > 0 and metres >= boost_at
        if fired:
            nitro -= 1
        gauge = min(1.0, gauge + 0.002) if want["drift"] else gauge
        edges = [{"action": EDGE[key], "down": want[key]} for key in EDGE if want[key] != held[key]]
        held = want
        metres += speed * dt
        nx, nz, _, _ = place(metres)
        tick = {"tick": len(ticks), "timeMs": len(ticks) * tick_ms, "edges": edges}
        if states:
            tick.update(keys=dict(held), action=0,
                        state=[nx, 0.0, nz, math.sin(heading) * speed, 0.0, math.cos(heading) * speed, gauge, nitro, 1, 0, 0])
        ticks.append(tick)
    seconds = len(ticks) * dt
    return {"format": fingering.FORMAT, "source": "web-live", "exportedAt": "2026-12-08T12:00:00.000Z",
            "conversion": {"sourceConfiguration": {"track": TRACK, "kart": kart, "region": "国服", "speed": 7,
                                                   "resourceVersion": "p3553", "personalNitro": True, "startSlot": 0}},
            "race": {"trackId": TRACK, "trackName": "测试赛道", "kart": {"itemId": kart, "name": "测试车"}, "laps": laps,
                     "raceMs": round(seconds * 1000) if finished else 0, "ticks": len(ticks), "dualBoostAuto": False,
                     **({"drivenBy": "player"} if player else {}), "notes": []},
            "timing": {"tickMs": tick_ms}, "ticks": ticks}


class DemoFilesTest(unittest.TestCase):
    """The made files are real 指法 files, so the rest of the tests say something about real ones."""

    def test_the_made_race_is_a_standard_fingering_file(self):
        self.assertEqual(fingering.standard_problems(race()), [])
        self.assertEqual(fingering.standard_problems(race(tick_ms=8, laps=2)), [])


class LibraryTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_a_finished_race_the_player_drove_is_kept_and_listed(self):
        data = race()
        name = demos.save(data, self.folder, stamp=0)
        self.assertRegex(name, rf"^{TRACK}-k1587-\d+\.\d{{3}}s-\d{{8}}-\d{{6}}\.json$")
        row, = demos.listing(self.folder)
        self.assertEqual((row["file"], row["track"], row["kart"], row["laps"], row["player"]), (name, TRACK, 1587, 1, True))
        self.assertEqual(row["seconds"], round(data["race"]["raceMs"] / 1000, 3))
        self.assertGreater(row["presses"], 4)  # forward once, the drift and steering keys at every corner
        self.assertEqual(demos.load(name, self.folder)["race"]["trackId"], TRACK)
        self.assertEqual(demos.listing(self.folder, track="other_R09"), [])
        self.assertEqual(len(demos.listing(self.folder, track=TRACK.upper())), 1)

    def test_the_same_race_saved_twice_gets_two_names(self):
        first, second = demos.save(race(), self.folder, stamp=0), demos.save(race(), self.folder, stamp=0)
        self.assertNotEqual(first, second)
        self.assertEqual(len(demos.listing(self.folder)), 2)

    def test_what_is_not_a_demonstration_is_not_kept(self):
        self.assertIsNone(demos.save(race(player=False), self.folder))        # the AI's or a replay's export
        self.assertIsNone(demos.save(race(finished=False), self.folder))      # the player left before the finish
        self.assertIsNone(demos.save(race(states=False), self.folder))        # key events only
        self.assertIsNone(demos.save({"format": "something-else"}, self.folder))
        self.assertEqual(demos.listing(self.folder), [])
        self.assertIn("没有跑到终点", demos.problem(race(finished=False)))
        self.assertIn("没有逐拍的车辆状态", demos.problem(race(states=False)))
        self.assertIn("不是指法", demos.problem({"ticks": []}))

    def test_an_upload_keeps_a_race_that_does_not_say_who_drove(self):
        self.assertIsNotNone(demos.save(race(player=False), self.folder, player_only=False))
        self.assertFalse(demos.listing(self.folder)[0]["player"])

    def test_only_names_of_the_library_are_opened_or_deleted(self):
        name = demos.save(race(), self.folder)
        for wrong in ("../hub.json", "a/b.json", "..json", ".hidden.json", "a..b.json", "", None, "nobody.json", name[:-5]):
            with self.assertRaises(ValueError, msg=wrong):
                demos.path_of(wrong, self.folder)
        (self.folder / "broken.json").write_text("{", "utf-8")
        (self.folder / "note.txt").write_text("not a demo", "utf-8")
        self.assertEqual([row["file"] for row in demos.listing(self.folder)], [name])
        demos.delete(name, self.folder)
        self.assertEqual(demos.listing(self.folder), [])


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.doc = sections()

    def test_a_race_is_laid_along_the_route_in_metres(self):
        run = demo_review.trace(race(laps=2), self.doc)
        self.assertAlmostEqual(run["p"][-1], 2 * LAP, delta=3.0)
        self.assertTrue(all(b >= a for a, b in zip(run["p"], run["p"][1:])))
        self.assertAlmostEqual(max(run["kmh"]), 80 * 3.6, delta=0.5)
        self.assertAlmostEqual(run["seconds"], len(run["t"]) * 0.016, places=3)
        with self.assertRaises(ValueError):
            demo_review.trace(race(states=False), self.doc)

    def test_the_four_corners_are_found_where_the_road_turns(self):
        result = demo_review.review(race(), race(straight=70.0), self.doc)
        self.assertEqual(len(result["corners"]), 4)
        starts = [SIDE_A, SIDE_A + ARC + SIDE_B, 2 * SIDE_A + 2 * ARC + SIDE_B, 2 * SIDE_A + 3 * ARC + 2 * SIDE_B]
        for corner, start in zip(result["corners"], starts):
            self.assertAlmostEqual(corner["from"], start, delta=demo_review.WINDOW_M / 2 + demo_review.GRID_M)
            self.assertAlmostEqual(corner["to"], start + ARC, delta=demo_review.WINDOW_M / 2 + demo_review.GRID_M)
            self.assertAlmostEqual(corner["turn"], 90, delta=12)
            self.assertEqual(corner["side"], "右")
        left = demo_review.review(race(side="left"), race(side="left", straight=70.0), self.doc)
        self.assertEqual({corner["side"] for corner in left["corners"]}, {"左"})

    def test_the_segments_cover_the_race_and_their_differences_add_up(self):
        mine, theirs = race(laps=2, straight=70.0, corner=45.0), race(laps=2)
        result = demo_review.review(mine, theirs, self.doc)
        self.assertEqual(result["laps"], 2)
        self.assertEqual([row["kind"] for row in result["segments"][:3]], ["straight", "corner", "straight"])
        self.assertEqual(sum(row["kind"] == "corner" for row in result["segments"]), 8)
        self.assertTrue(all("delta" in row for row in result["segments"]))
        self.assertAlmostEqual(sum(row["delta"] for row in result["segments"]), result["seconds"][0] - result["seconds"][1], delta=0.1)
        self.assertAlmostEqual(result["totals"]["corners"] + result["totals"]["straights"],
                               result["seconds"][0] - result["seconds"][1], delta=0.1)
        self.assertGreater(result["totals"]["straights"], 0)  # slower on the straights and in the corners
        self.assertGreater(result["totals"]["corners"], 0)
        self.assertEqual(result["faster"], [])
        self.assertTrue(result["slower"])
        self.assertEqual(result["names"], ["你", "AI"])

    def test_speeds_of_a_corner_are_read_for_both_races(self):
        result = demo_review.review(race(corner=40.0), race(corner=55.0), self.doc)
        corner = next(row for row in result["segments"] if row["kind"] == "corner")
        self.assertAlmostEqual(corner["a"]["minKmh"], 40 * 3.6, delta=1)
        self.assertAlmostEqual(corner["b"]["minKmh"], 55 * 3.6, delta=1)
        self.assertGreater(corner["delta"], 0.2)
        self.assertTrue(any("最低速度" in text for text in corner["findings"]))

    def test_where_the_drift_began_is_measured_from_the_corner(self):
        early, late = race(drift_lead=40.0), race(drift_lead=5.0)
        result = demo_review.review(late, early, self.doc)
        corner = next(row for row in result["segments"] if row["kind"] == "corner")
        self.assertLess(corner["b"]["driftAt"], corner["a"]["driftAt"])
        self.assertAlmostEqual(corner["a"]["driftAt"] - corner["b"]["driftAt"], 35, delta=4)
        self.assertGreater(corner["b"]["driftS"], corner["a"]["driftS"])
        self.assertEqual((corner["a"]["drifts"], corner["b"]["drifts"]), (1, 1))
        self.assertTrue(any("漂移晚" in text and text.startswith("你") for text in corner["findings"]))
        self.assertGreater(corner["b"]["gauge"], corner["a"]["gauge"])

    def test_a_booster_and_a_wall_are_reported_in_their_segment(self):
        result = demo_review.review(race(boost_at=100.0, crash_at=250.0), race(), self.doc)
        first = result["segments"][0]
        self.assertEqual((first["kind"], len(first["a"]["boosts"]), first["b"]["boosts"]), ("straight", 1, []))
        self.assertAlmostEqual(first["a"]["boosts"][0], 100, delta=3)
        self.assertEqual((first["a"]["hits"], first["b"]["hits"]), (1, 0))
        self.assertGreater(first["a"]["lostKmh"], 200)
        self.assertTrue(any("撞了 1 次" in text for text in first["findings"]))
        self.assertTrue(any("喷气" in text for text in first["findings"]))
        self.assertEqual((result["totals"]["hits"], result["totals"]["boosts"]), ([1, 0], [1, 0]))

    def test_races_of_different_tick_lengths_compare(self):
        result = demo_review.review(race(tick_ms=8), race(tick_ms=16), self.doc)
        self.assertEqual(len(result["corners"]), 4)
        self.assertAlmostEqual(sum(row["delta"] for row in result["segments"]), 0, delta=0.1)

    def test_the_words_name_the_worst_places(self):
        result = demo_review.review(race(corner=40.0), race(), self.doc, names=("这一场", "另一场"))
        words = demo_review.text(result)
        self.assertIn("这一场比另一场慢得最多的地方", words)
        self.assertIn("找到 4 个弯", words)
        self.assertEqual(len(result["profile"]["gap"]), len(result["profile"]["a"]))
        self.assertGreater(result["profile"]["gap"][-1], 0)


class PanelDemosTest(unittest.TestCase):
    """The panel's list, comparison, upload and delete."""

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(demos, "FOLDER", self.folder))
        self.mine = demos.save(race(corner=40.0), stamp=0)
        self.other = demos.save(race(), stamp=100)
        rows = [{"name": "ai-job", "map": TRACK, "kart": 1587, "model": True, "best": 20.5, "frequency": "62.5 Hz", "oldRules": False},
                {"name": "ai-unfinished", "map": TRACK, "kart": 1587, "model": True, "best": None, "frequency": "62.5 Hz", "oldRules": False},
                {"name": "elsewhere", "map": "forest_R02", "kart": 1587, "model": True, "best": 90.0, "frequency": "62.5 Hz", "oldRules": False}]
        for name, value in [("jobs", rows), ("hub_data", {"jobs": {}, "workers": {}}), ("tracks", [{"track": TRACK}]),
                            ("karts", [{"id": 1587, "name": "疾影"}]), ("track_sections", sections()),
                            ("track_labels", {TRACK.lower(): "测试赛道（面板的名字）"})]:
            self.enterContext(patch.object(panel, name, return_value=value))
        self.driven = self.enterContext(patch.object(panel, "job_fingering", return_value=race(player=False)))

    def test_the_list_carries_the_ai_jobs_each_map_can_be_compared_with(self):
        found = panel.demo_rows()
        self.assertEqual([row["file"] for row in found["demos"]], [self.other, self.mine])  # the newest first
        self.assertEqual((found["demos"][0]["kartName"], found["demos"][0]["trackName"]), ("疾影", "测试赛道（面板的名字）"))
        self.assertEqual([entry["job"] for entry in found["targets"][TRACK.lower()]], ["ai-job"])
        self.assertEqual(panel.demo_rows("forest_R02")["demos"], [])

    def test_a_demonstration_is_compared_with_an_ai_job(self):
        result = panel.act({"action": "demo-review", "demo": self.mine, "job": "ai-job"})
        self.assertTrue(result["ok"], result.get("text"))
        review = result["review"]
        self.driven.assert_called_once_with("ai-job")
        self.assertEqual((review["names"], review["against"]["job"], review["demo"]["file"]), (["你", "AI"], "ai-job", self.mine))
        self.assertEqual(len(review["corners"]), 4)
        self.assertGreater(review["totals"]["corners"], 0)
        self.assertIn("你比AI慢得最多的地方", result["text"])
        self.assertEqual(review["notes"], [])

    def test_two_demonstrations_are_compared_with_each_other(self):
        result = panel.act({"action": "demo-review", "demo": self.mine, "other": self.other})
        self.assertTrue(result["ok"], result.get("text"))
        self.assertEqual(result["review"]["names"], ["这一场", "另一场"])
        self.driven.assert_not_called()

    def test_what_cannot_be_compared_says_why(self):
        for body, word in [({"demo": self.mine, "job": "elsewhere"}, "同一张图"), ({"demo": self.mine, "job": "nobody"}, "没有这个训练任务"),
                           ({"demo": self.mine}, "请选择"), ({"demo": self.mine, "other": self.mine}, "另一份"),
                           ({"demo": "../x.json", "job": "ai-job"}, "不认识"), ({"demo": "gone.json", "job": "ai-job"}, "找不到")]:
            result = panel.act({"action": "demo-review", **body})
            self.assertFalse(result["ok"], body)
            self.assertIn(word, result["text"], body)

    def test_another_kart_is_compared_with_a_note(self):
        self.driven.return_value = race(player=False, kart=1430)
        result = panel.act({"action": "demo-review", "demo": self.mine, "job": "ai-job"})
        self.assertTrue(result["ok"])
        self.assertIn("不是同一辆车", result["review"]["notes"][0])

    def test_an_uploaded_file_joins_the_library_and_a_bad_one_does_not(self):
        answer = panel.demo_upload(json.dumps(race(player=False, straight=75.0)).encode("utf-8"))
        self.assertTrue(answer["ok"])
        self.assertIn(answer["file"], [row["file"] for row in demos.listing()])
        self.assertIn("没有标明是玩家自己开的", answer["text"])
        for payload, word in [(b"{", "不是有效的 JSON"), (json.dumps(race(states=False)).encode(), "没有逐拍的车辆状态"),
                              (json.dumps(race(finished=False)).encode(), "没有跑到终点")]:
            with self.assertRaises(ValueError) as caught:
                panel.demo_upload(payload)
            self.assertIn(word, str(caught.exception))
        self.assertEqual(len(demos.listing()), 3)

    def test_a_demonstration_is_deleted(self):
        self.assertTrue(panel.act({"action": "demo-delete", "demo": self.mine})["ok"])
        self.assertEqual([row["file"] for row in demos.listing()], [self.other])
        self.assertFalse(panel.act({"action": "demo-delete", "demo": self.mine})["ok"])


if __name__ == "__main__":
    unittest.main()
