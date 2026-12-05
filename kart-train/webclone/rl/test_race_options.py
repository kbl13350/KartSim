"""Race mode and speed settings stay backward-compatible and round-trip through names."""
import unittest

import race_options


class RaceOptionsTest(unittest.TestCase):
    def test_default_race_keeps_the_original_name(self):
        self.assertEqual(race_options.DEFAULT, ("个人", "国服", "标准"))
        self.assertEqual(race_options.tag(), "")
        self.assertEqual(race_options.cli_args(), [])
        self.assertEqual(race_options.label(), "个人 · 国服 · 标准")

    def test_non_default_race_gets_one_stable_marker(self):
        self.assertEqual(race_options.tag("组队", "国服", "S3"), "-team-cn-s3")
        self.assertEqual(race_options.tag("个人", "国服复古", "L1"), "-cnretro-l1")
        self.assertEqual(race_options.tag("组队", "韩服复古", "Pro"), "-team-krretro-pro")
        self.assertEqual(race_options.cli_args("组队", "国服", "S3"),
                         ["--mode", "组队", "--speed-tier", "S3"])

    def test_markers_round_trip_and_longest_tag_wins(self):
        for race in [("组队", "国服", "S3"), ("个人", "国服", "无限"),
                     ("个人", "国服", "真无限"), ("组队", "国服复古", "L2")]:
            with self.subTest(race=race):
                text = race_options.tag(*race)
                self.assertEqual(race_options.from_markers(race_options.split_markers(text)), race)

    def test_speed_and_booster_values_follow_the_tables(self):
        self.assertEqual(race_options.speed("个人", "国服", "标准"), 7)
        self.assertEqual(race_options.speed("个人", "国服", "无限"), 4)
        self.assertEqual(race_options.speed("个人", "国服", "真无限"), 6)
        self.assertEqual(race_options.booster("个人"), 0)
        self.assertEqual(race_options.booster("组队"), 1)

    def test_unknown_values_are_rejected(self):
        for race in [("混战", "国服", "标准"), ("个人", "梦幻", "标准"),
                     ("个人", "国服", "L1"), ("个人", "国服复古", "S3")]:
            with self.subTest(race=race), self.assertRaises(ValueError):
                race_options.normalize(*race)


if __name__ == "__main__":
    unittest.main()
