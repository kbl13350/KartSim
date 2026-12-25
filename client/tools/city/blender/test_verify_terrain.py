"""Small adversarial fixtures for the design verifier (no Blender needed)."""
import unittest

from verify_terrain import validate_design, validate_hydrology, validate_props, intersection


def road(id_, points, width=12, kind='street', closed=False):
    return dict(id=id_, points=points, width=width, type=kind, theme='village', closed=closed)


def design(roads):
    return dict(roads=roads, pois=[], districts=[dict(id='village', theme='village')])


class TerrainValidationTests(unittest.TestCase):
    def test_intersection_connects_unsampled_crossing(self):
        report = validate_design(design([
            road('east', [[-30, 0, 4], [30, 0, 4]]),
            road('north', [[0, -30, 4], [0, 30, 4]])]))
        self.assertEqual(report['failures'], [])
        self.assertEqual(report['connectedComponents'], [['east', 'north']])

    def test_overpass_does_not_fake_connectivity(self):
        report = validate_design(design([
            road('east', [[-30, 0, 4], [30, 0, 4]]),
            road('bridge', [[0, -30, 14], [0, 30, 14]])]))
        self.assertEqual(len(report['connectedComponents']), 2)
        self.assertIn('disconnected-network', [f['kind'] for f in report['failures']])

    def test_low_crossing_step_is_not_an_overpass(self):
        report = validate_design(design([
            road('east', [[-30, 0, 4], [30, 0, 4]]),
            road('north', [[0, -30, 5], [0, 30, 5]])]))
        self.assertIn('junction-height-step', [f['kind'] for f in report['failures']])

    def test_closed_loop_checks_closing_segment_and_bend(self):
        report = validate_design(design([road('ring', [[0, 0, 0], [3, 0, 0], [1, 1, 4]], closed=True)]))
        kinds = [f['kind'] for f in report['failures']]
        self.assertIn('road-grade', kinds)
        self.assertIn('folded-road-bend', kinds)
        self.assertEqual(report['segments'], 3)

    def test_highway_grade_cannot_inherit_ordinary_road_limit(self):
        report = validate_design(design([road('highway', [[0, 0, 0], [100, 0, 14]], kind='expressway')]))
        self.assertIn('road-grade', [f['kind'] for f in report['failures']])

    def test_parallel_segments_do_not_divide_by_zero(self):
        self.assertIsNone(intersection((0, 0), (10, 0), (0, 1), (10, 1)))

    def test_submerged_dry_land_is_detected(self):
        class World:
            def ground(self, x, y): return -4
        report = validate_hydrology(World(), 40, 40, coast=lambda x,y: 80, water=lambda x,y: None)
        self.assertEqual(len(report['failures']), 9)

    def test_road_fill_inside_water_is_legal(self):
        class World:
            def ground(self, x, y): return 8
        report = validate_hydrology(World(), 40, 40, coast=lambda x,y: 80, water=lambda x,y: 0)
        self.assertEqual(report['failures'], [])
        self.assertEqual(report['waterSamples'], 9)

    def test_placement_ground_is_recomputed_not_trusted(self):
        class World:
            def ground(self, x, y): return 3
            def nearest(self, x, y): return None
        prop = dict(asset='house', x=0, y=0, z=1.025, yaw=0,
                    footprint=dict(width=8, depth=8, radius=6),
                    groundSamples=[1]*9, foundationBase=1, foundationTop=1.025)
        kinds = [f['kind'] for f in validate_props(World(), [prop])['failures']]
        self.assertIn('stale-placement-ground', kinds)
        self.assertIn('unsupported-foundation', kinds)


if __name__ == '__main__':
    unittest.main()
