"""Regression checks for game data, server notices and packed story strings."""
import gzip
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from audit_data_languages import ROOT, issues, read_data, source_strings  # noqa: E402


class DataLanguages(unittest.TestCase):
    def test_story_pack_reads_only_the_json_section(self):
        story = [{"steps": [{"title": "决赛", "speaker": "车手 1", "id": "rider"}]}]
        payload = json.dumps({"story": json.dumps(story, ensure_ascii=False)}, ensure_ascii=False).encode()
        with TemporaryDirectory() as folder:
            pack = Path(folder) / "chapters.kpk"
            pack.write_bytes(gzip.compress(b"KPK1" + struct.pack("<I", len(payload)) + payload + b"binary"))
            self.assertEqual(set(source_strings(read_data(pack), pack.name)), {"决赛", "车手 1"})

    def test_supplements_keep_live_arguments_and_valid_markup(self):
        folder = ROOT / "tools/locale"
        for path in [*folder.glob("data_*.json"), folder / "server_notices.json"]:
            for source, pair in read_data(path).items():
                problem = issues(source, pair)
                self.assertIsNone(problem, f"{path.name} {problem}: {source[:90]}")
                self.assertNotRegex(pair[0], r"\b1 days\b|number of numbers|caractor")

    def test_dynamic_notices_keep_every_argument(self):
        rows = read_data(ROOT / "tools/locale/server_notices.json")
        for key in ("有{0}份礼物等待接收。|点击查看礼物箱。", "奖励箱中有{0}个道具。",
                    "赛道对决：{0}秒后出发战胜 {1}", "{0}（比赛中：{1}）", "达成{0}次心愿"):
            self.assertIsNone(issues(key, rows[key]))
            for value in rows[key]:
                self.assertNotRegex(value.format(42, "Racer"), r"\{\d+\}")

    def test_lottery_expiry_preserves_seconds(self):
        rows = read_data(ROOT / "tools/locale/data_lottery.json")
        stamp = "2027-01-14 05:59:59"
        examples = [pair for key, pair in rows.items() if stamp + "之前可使用的道具" in key]
        self.assertTrue(examples)
        for pair in examples:
            for text in pair:
                self.assertIn(stamp, text)


if __name__ == "__main__":
    unittest.main()
