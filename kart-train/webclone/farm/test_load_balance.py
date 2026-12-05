import unittest

import load_balance


class BalanceTest(unittest.TestCase):
    def setUp(self):
        self.info = {"cpus": 16, "memory_mb": 32000}
        self.state = {}
        self.now = 1000
        self.names = ["one"]
        self.fingerprint = "fp"
        self.tick()

    def tick(self, rate=None, available=None, **changes):
        self.now += 5
        reports = {name: {"generation": self.state.get("generation"),
                         "workers": self.state.get("workers"),
                         "envs": 192 // (self.state.get("workers") or 1),
                         "sample": self.now, "age": 0, "fps": rate, **changes}
                   for name in self.names} if rate else {}
        self.state, request = load_balance.balance(self.state, self.names, self.info,
                                                   reports, self.now, available, self.fingerprint)
        return request

    def window(self, fps):
        for _ in range(load_balance.WARMUP + load_balance.SAMPLES):
            self.tick(fps)

    def calibrate(self):
        self.assertEqual((self.state["workers"], self.state["phase"]), (12, "baseline"))
        self.window(20000)
        self.assertEqual(self.state["workers"], 16)
        self.window(17000)
        self.assertEqual(self.state["workers"], 8)
        self.window(18000)
        self.assertEqual((self.state["workers"], self.state["phase"]), (12, "steady"))
        self.assertEqual(self.state["table"]["best"], {"1x16": 12})

    def test_calibration_is_saved_and_never_reprobed(self):
        self.calibrate()
        generation = self.state["generation"]
        for _ in range(500):
            self.tick(20000)
        self.now += 100000
        self.tick(20000)
        self.assertEqual((self.state["generation"], self.state["workers"]), (generation, 12))

    def test_task_count_change_reuses_table(self):
        self.calibrate()
        self.names = ["one", "two"]
        self.tick()
        self.assertEqual((self.state["workers"], self.state["phase"]), (6, "baseline"))
        self.names = ["one"]
        self.tick()
        self.assertEqual((self.state["workers"], self.state["phase"]), (12, "steady"))
        self.assertEqual(self.state["reason"], "使用已标定配置")
        self.names = []
        self.tick()
        self.assertEqual(self.state["table"]["best"], {"1x16": 12})
        self.names = ["one"]
        self.tick()
        self.assertEqual((self.state["workers"], self.state["phase"]), (12, "steady"))

    def test_fingerprint_change_recalibrates(self):
        self.calibrate()
        self.fingerprint = "new torch"
        self.tick()
        self.assertEqual((self.state["phase"], self.state["table"]["best"]), ("baseline", {}))

    def test_sustained_slowdown_checks_one_lower_level_once(self):
        self.calibrate()
        for _ in range(load_balance.WARMUP + load_balance.SLOW_SAMPLES):
            self.tick(15000)
        self.assertEqual((self.state["workers"], self.state["phase"]), (8, "check"))
        self.window(15000)
        self.assertEqual((self.state["workers"], self.state["phase"]), (12, "steady"))
        generation = self.state["generation"]
        for _ in range(100):
            self.tick(15000)
        self.assertEqual(self.state["generation"], generation)

    def test_sustained_slowdown_adopts_faster_lower_level(self):
        self.calibrate()
        for _ in range(load_balance.WARMUP + load_balance.SLOW_SAMPLES):
            self.tick(15000)
        self.window(16000)
        self.assertEqual((self.state["workers"], self.state["phase"]), (8, "steady"))
        self.assertEqual(self.state["table"]["best"]["1x16"], 8)

    def test_stale_duplicate_eval_wrong_generation_and_invalid_samples_ignored(self):
        for changes in ({"age": 60}, {"evaluating": True}, {"generation": -1},
                        {"fps": float("nan")}, {"workers": 99}, {"envs": 99}):
            self.tick(20000, **changes)
        self.assertEqual(self.state["warmup"], 0)
        self.tick(20000)
        old = self.now
        self.tick(20000, sample=old)
        self.assertEqual(self.state["warmup"], 1)

    def test_memory_backoff_then_recovers_to_table(self):
        self.calibrate()
        self.tick(available=500)
        self.assertEqual(self.state["workers"], 8)
        self.tick(available=500)
        self.assertEqual(self.state["workers"], 8)
        self.now += load_balance.MEMORY_BACKOFF_SECONDS
        self.tick(available=500)
        self.assertEqual(self.state["workers"], 6)
        self.tick(available=4000)
        self.assertEqual(self.state["workers"], 6)
        self.now += load_balance.MEMORY_RECOVER_SECONDS
        self.tick(available=4000)
        self.assertEqual((self.state["workers"], self.state["phase"]), (12, "steady"))

    def test_failed_rebuild_stops_calibration(self):
        self.tick(15000, failed=True, workers=8)
        self.assertEqual((self.state["workers"], self.state["phase"]), (8, "steady"))
        self.assertEqual(self.state["table"]["best"], {"1x16": 8})


if __name__ == "__main__":
    unittest.main()
