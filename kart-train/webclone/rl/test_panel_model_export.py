"""Exercise checkpoint downloads over HTTP, including invalid and missing selections."""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import panel


class ModelExportTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.runs = self.root / "runs"
        folder = self.runs / "village_R01-x-k1587-13"
        folder.mkdir(parents=True)
        self.job = folder.name
        self.log = folder / "log.txt"
        self.log.write_text("RACE round=20 hours=0.1 finished 95.62 s | best=95.621\n"
                            "RACE round=40 hours=0.2 finished 96.888 s | best=95.621\n", "utf-8")
        self.payloads = {"best": b"best checkpoint\x00\xff", "last": b"last checkpoint\x00\xfe"}
        for which, content in self.payloads.items():
            (folder / f"{which}.pt").write_bytes(content)
        self.enterContext(patch.object(panel.farm, "RUNS", self.runs))
        self.enterContext(patch.object(panel, "hub_data", return_value={"jobs": {self.job: {
            "args": ["--map", "village_R01", "--kart", "1587"]}}}))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), panel.Handler)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.enterContext(patch.object(panel, "OWN_ORIGINS", {self.base}))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, query):
        return urllib.request.urlopen(f"{self.base}/api/model-export?{query}", timeout=3)

    def test_both_models_download_exact_bytes_with_distinct_filenames(self):
        for which, payload in self.payloads.items():
            with self.subTest(which=which), self.request(f"job={self.job}&which={which}") as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.read(), payload)
                self.assertEqual(response.headers["Content-Type"], "application/octet-stream")
                self.assertEqual(response.headers["Content-Length"], str(len(payload)))
                self.assertEqual(response.headers["Content-Disposition"],
                                 f'attachment; filename="village_R01-k1587-{which}-'
                                 f'{"95.621" if which == "best" else "96.888"}.pt"')
                self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_last_uses_latest_race_and_marks_unfinished_instead_of_best(self):
        self.log.write_text(self.log.read_text("utf-8") + "RACE round=60 hours=0.3 fell 30.00 s | best=95.621\n", "utf-8")
        self.assertEqual(panel.model_export(self.job, "last")[1], "village_R01-k1587-last-unfinished.pt")
        self.assertEqual(panel.model_export(self.job, "best")[1], "village_R01-k1587-best-95.621.pt")

    def test_legacy_precision_and_missing_times(self):
        self.log.write_text("RACE round=20 hours=0.1 finished 96.88 s\n", "utf-8")
        self.assertEqual(panel.model_export(self.job, "last")[1], "village_R01-k1587-last-96.880.pt")
        self.log.unlink()
        self.assertEqual(panel.model_export(self.job, "best")[1], "village_R01-k1587-best-unknown.pt")

    def test_nondefault_frequency_is_explicit_in_the_filename(self):
        with patch.object(panel, "hub_data", return_value={"jobs": {self.job: {
                "args": ["--map", "village_R01", "--kart", "1587", "--repeat", "4"]}}}):
            self.assertEqual(panel.model_export(self.job, "best")[1],
                             "village_R01-k1587-rpt4-best-95.621.pt")
            self.assertEqual(panel.model_export(self.job, "last")[1],
                             "village_R01-k1587-rpt4-last-96.888.pt")

    def test_nondefault_race_settings_are_explicit_in_the_filename(self):
        with patch.object(panel, "hub_data", return_value={"jobs": {self.job: {
                "args": ["--map", "village_R01", "--kart", "1587", "--mode", "组队",
                         "--speed-tier", "S3", "--repeat", "4"]}}}):
            self.assertEqual(panel.model_export(self.job, "best")[1],
                             "village_R01-k1587-team-cn-s3-rpt4-best-95.621.pt")

    def test_live_trajectory_filename_marks_nondefault_rhythm_only(self):
        race = {"trackId": "village_R01", "kart": {"itemId": 1587}, "flyingPet": {"equipped": False},
                "raceMs": 95621}
        self.assertEqual(panel.live_export_filename({"race": race, "timing": {"repeat": 2}}),
                         "village_R01_k1587_NoFly_95.621.json")
        self.assertEqual(panel.live_export_filename({"race": race, "timing": {"repeat": 4}}),
                         "village_R01_k1587_NoFly_95.621_rpt4.json")
        race.update(mode="组队", speedVersion="国服", speedTier="S3")
        self.assertEqual(panel.live_export_filename({"race": race, "timing": {"repeat": 4}}),
                         "village_R01_k1587_NoFly_95.621_team_cn_s3_rpt4.json")

    def test_invalid_or_unknown_selections_never_download_arbitrary_files(self):
        for query, status in [(f"job={self.job}&which=config", 400),
                              (f"job={self.job}", 400),
                              ("job=unknown&which=best", 404),
                              ("job=../outside&which=best", 404)]:
            with self.subTest(query=query), self.assertRaises(urllib.error.HTTPError) as caught:
                self.request(query)
            self.assertEqual(caught.exception.code, status)

    def test_checkpoint_disappearing_after_page_load_returns_readable_error(self):
        (self.runs / self.job / "last.pt").unlink()
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(f"job={self.job}&which=last")
        self.assertEqual(caught.exception.code, 404)
        self.assertIn("同步到控制端", json.loads(caught.exception.read())["error"])


if __name__ == "__main__":
    unittest.main()
