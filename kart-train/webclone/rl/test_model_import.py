"""Upload real tensor checkpoints and verify they reach the existing continuation path."""
import copy
import http.client
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import torch
import numpy as np
import model_import
import newmap
import panel
from train import Policy


class UnsupportedPickle:
    def __reduce__(self):
        return eval, ("40 + 2",)


class ModelImportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)
        cls.checkpoint = {"args": {"map": "village_R01", "kart": 1587, "rules": 5},
                          "policy": Policy(82).state_dict(), "heads": [4, 3, 2, 2, 2],
                          "state": {"ret_var": np.float64(1.5), "ret_count": 10.0}}

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state, self.runs = self.root / "state", self.root / "state/runs"
        self.state.mkdir()
        self.hub = {"workers": {"worker": {"approved": True}}, "jobs": {}}
        (self.state / "hub.json").write_text(json.dumps(self.hub), "utf-8")
        self.enterContext(patch.object(panel.farm, "STATE", self.state))
        self.enterContext(patch.object(panel.farm, "RUNS", self.runs))
        self.enterContext(patch.object(panel.farm, "PACK", self.root / "pack"))
        (self.root / "pack").mkdir()
        self.enterContext(patch.object(panel, "CACHE", {}))
        self.enterContext(patch.object(panel, "tracks", return_value=[{"track": "village_R01"}]))
        self.enterContext(patch.object(panel, "karts", return_value=[{"id": 1587}]))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), panel.Handler)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.enterContext(patch.object(panel, "OWN_ORIGINS", {self.base}))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def payload(self, checkpoint=None):
        buffer = io.BytesIO()
        torch.save(self.checkpoint if checkpoint is None else checkpoint, buffer)
        return buffer.getvalue()

    def upload(self, name="village_R01-k1587-best-95.621.pt", payload=None, origin=None):
        request = urllib.request.Request(self.base + "/api/model-import", data=self.payload() if payload is None else payload,
            headers={"Content-Type": "application/octet-stream", "X-Model-Filename": name, "Origin": origin or self.base})
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)

    def test_best_and_last_stored_without_changing_hub_or_inventing_scores(self):
        for which in ("best", "last"):
            result = self.upload(f"village_R01-k1587-{which}-95.621.pt")
            self.assertEqual((result["track"], result["kart"]), ("village_R01", 1587))
            name, selected, file = newmap.model_of(result["start"], "village_R01", 1587)
            self.assertEqual(selected, which)
            self.assertEqual(file.read_bytes(), self.payload())
            row = next(row for row in panel.jobs(panel.hub_data()) if row["name"] == name)
            self.assertIsNone(row["best"])
            self.assertFalse(row["active"])
            self.assertEqual(row["statusText"], "已导入")
            self.assertEqual(row["imported"]["seconds"], 95.621)
            self.assertEqual(panel.model_export(name, which)[1], f"village_R01-k1587-{which}-95.621.pt")
        self.assertEqual(json.loads((self.state / "hub.json").read_text("utf-8")), self.hub)
        self.assertEqual(len(panel.hub_data()["jobs"]), 2)

    def test_duplicate_is_idempotent_and_wrong_context_cannot_continue(self):
        one, two = self.upload(), self.upload()
        self.assertEqual(one["name"], two["name"])
        self.assertEqual(len(newmap.hub()["jobs"]), 1)
        with self.assertRaises(SystemExit):
            newmap.model_of(one["start"], "village_R02", 1587)
        with self.assertRaises(SystemExit):
            newmap.model_of(one["start"], "village_R01", 0)

    def test_imported_model_is_packed_for_a_new_training_job(self):
        for which in ("best", "last"):
            result = self.upload(f"village_R01-k1587-{which}-95.621.pt")
            with patch.object(newmap, "find_map", return_value={"track": "village_R01", "name": "测试"}), \
                 patch.object(newmap, "free_machine", return_value=[]), patch.object(newmap.farm, "pack"), \
                 patch.object(newmap, "submit", return_value="new-job") as submit, patch("builtins.print"):
                newmap.cmd_custom("village_R01", "worker", 1, False, kart=1587, start=result["start"])
            args = submit.call_args.args[2]
            packed = self.root / "pack" / args[args.index("--init") + 1]
            self.assertEqual(packed.read_bytes(), self.payload())

    def test_nondefault_frequency_must_match_the_filename(self):
        checkpoint = copy.deepcopy(self.checkpoint)
        checkpoint["args"]["repeat"] = 4
        result = self.upload("village_R01-k1587-rpt4-best-95.621.pt", self.payload(checkpoint))
        name = result["name"]
        self.assertEqual(panel.model_export(name, "best")[1], "village_R01-k1587-rpt4-best-95.621.pt")
        self.assertEqual(newmap.option(panel.hub_data()["jobs"][name], "--repeat"), "4")
        for filename in ("village_R01-k1587-best-95.621.pt", "village_R01-k1587-rpt8-best-95.621.pt"):
            with self.subTest(filename=filename), self.assertRaises(urllib.error.HTTPError) as caught:
                self.upload(filename, self.payload(checkpoint))
            self.assertEqual(caught.exception.code, 400)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.upload("village_R01-k1587-rpt4-best-95.621.pt")
        self.assertEqual(caught.exception.code, 400)

    def test_race_markers_are_required_and_isolate_the_imported_model(self):
        checkpoint = copy.deepcopy(self.checkpoint)
        checkpoint["args"].update(mode="组队", speed_version="国服", speed_tier="S3")
        result = self.upload("village_R01-k1587-team-cn-s3-best-95.621.pt", self.payload(checkpoint))
        name = result["name"]
        self.assertEqual((result["mode"], result["speedVersion"], result["speedTier"]), ("组队", "国服", "S3"))
        self.assertEqual(panel.model_export(name, "best")[1],
                         "village_R01-k1587-team-cn-s3-best-95.621.pt")
        job = panel.hub_data()["jobs"][name]
        self.assertEqual(newmap.race_of(job), ("组队", "国服", "S3"))
        self.assertEqual(newmap.option(job, "--mode"), "组队")
        self.assertEqual(newmap.option(job, "--speed-tier"), "S3")
        newmap.model_of(result["start"], "village_R01", 1587, race=("组队", "国服", "S3"))
        with self.assertRaises(SystemExit):
            newmap.model_of(result["start"], "village_R01", 1587, race=("个人", "国服", "标准"))
        for filename in ("village_R01-k1587-best-95.621.pt",
                         "village_R01-k1587-team-cn-s2-best-95.621.pt"):
            with self.subTest(filename=filename), self.assertRaises(urllib.error.HTTPError) as caught:
                self.upload(filename, self.payload(checkpoint))
            self.assertEqual(caught.exception.code, 400)

    def test_rejects_invalid_names_content_mismatch_and_old_layout(self):
        for name, data in [("../village_R01-k1587-best-95.621.pt", self.payload()),
                           ("unknown-k1587-best-95.621.pt", self.payload()),
                           ("village_R01-k999999-best-95.621.pt", self.payload()),
                           ("village_R01-k1587-best-95.621.pt", b"not a checkpoint")]:
            with self.subTest(name=name), self.assertRaises(urllib.error.HTTPError) as caught:
                self.upload(name, data)
            self.assertEqual(caught.exception.code, 400)
        for mutate in [lambda c: c["args"].update(kart=0), lambda c: c["args"].update(map="village_R02"),
                       lambda c: c.update(policy=Policy(80).state_dict()),
                       lambda c: c.update(state={"unsupported": UnsupportedPickle()}),
                       lambda c: c["policy"]["obs_mean"].fill_(float("nan"))]:
            checkpoint = copy.deepcopy(self.checkpoint)
            mutate(checkpoint)
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.upload(payload=self.payload(checkpoint))
            self.assertEqual(caught.exception.code, 400)
        self.assertEqual(model_import.imported_jobs(self.state, self.runs), {})

    def test_foreign_origin_and_oversized_upload_rejected(self):
        # Both checks reject from the headers, before reading a body. Do not
        # race a body write against the early rejection on Windows sockets.
        for origin, size, expected in [("https://other.example", 1024, 403),
                                       (self.base, model_import.MAX_BYTES + 1, 413)]:
            with self.subTest(origin=origin, size=size):
                connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
                try:
                    connection.putrequest("POST", "/api/model-import")
                    connection.putheader("Origin", origin)
                    connection.putheader("Content-Type", "application/octet-stream")
                    connection.putheader("Content-Length", str(size))
                    connection.endheaders()
                    self.assertEqual(connection.getresponse().status, expected)
                finally:
                    connection.close()


if __name__ == "__main__":
    unittest.main()
