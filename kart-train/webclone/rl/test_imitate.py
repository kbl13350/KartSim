"""Tests for 模仿学习 (imitate.py): what is learned from a demonstration, and that the result is a model file the
rest of the project reads. The replay in the training environment itself needs the game's resources and is not run
here. Run with python webclone/rl/test_imitate.py."""
import io
import tempfile
import unittest
from pathlib import Path

import numpy as np

import imitate
import model_import
from action_space import HEADS, decode_action, encode_actions

HOME = ("village_R01", 1587, 2, imitate.race_options.normalize())


def keys(**held):
    return {key: bool(held.get(key)) for key in imitate.KEYS}


class ActionsTest(unittest.TestCase):
    def test_the_action_id_of_held_keys_is_the_trainers(self):
        for steer in range(4):
            for accel in range(3):
                for drift in range(2):
                    for boost in range(2):
                        for exceed in range(2):
                            held = keys(left=steer in (1, 3), right=steer in (2, 3), up=accel == 1, down=accel == 2,
                                        drift=drift, boost=boost, exceed=exceed)
                            action = imitate.action_of(held)
                            self.assertEqual(action, int(encode_actions([steer, accel, drift, boost, exceed])))
                            self.assertEqual(list(decode_action(action)), [steer, accel, drift, boost, exceed])
        # the page's own numbers for up+left, up+left+drift, up+drift (live/test-live-hook.cjs, record)
        self.assertEqual([imitate.action_of(keys(up=1, left=1)), imitate.action_of(keys(up=1, left=1, drift=1)),
                          imitate.action_of(keys(up=1, drift=1))], [4, 13, 12])

    def test_a_ticks_action_is_what_is_held_after_its_key_events(self):
        data = {"ticks": [{"edges": [{"action": 2, "down": True}]}, {"edges": []},
                          {"edges": [{"action": 4, "down": True}, {"action": 4, "down": False}, {"action": 0, "down": True}]},
                          {"edges": [{"action": 11, "down": True}, {"action": 2, "down": False}]}]}
        self.assertEqual(imitate.actions_of(data), [3, 3, 4, 1])  # a pulse inside a tick leaves nothing held; reset is no key


class SamplesTest(unittest.TestCase):
    def rows(self, ticks, gauge=lambda k: 0.001 * k, wrong_from=None):
        """The inputs before every tick and the file's states after every tick, agreeing until `wrong_from`."""
        obs, states = [], []
        for k in range(ticks):
            row = np.zeros(82, dtype=np.float32)
            before = 0.0 if k == 0 else gauge(k - 1)
            row[imitate.OBS_GAUGE] = before + (0.3 if wrong_from is not None and k >= wrong_from else 0.0)
            row[imitate.OBS_NITRO] = 0.5
            row[0] = k
            obs.append(row)
            states.append([0, 0, 0, 0, 0, 0, gauge(k), 1, 1, 0, 0])
        return obs, states

    def test_every_tick_is_a_sample_while_the_replay_is_the_demonstration(self):
        obs, states = self.rows(100)
        actions = [imitate.action_of(keys(up=1, left=k % 2)) for k in range(100)]
        x, y, kept = imitate.samples(obs, actions, states, 1)
        self.assertEqual((kept, x.shape, y.shape), (100, (100, 82), (100, 5)))
        self.assertEqual(y[1].tolist(), [1, 1, 0, 0, 0])
        x, y, kept = imitate.samples(obs, actions, states, 4)
        self.assertEqual((len(x), x[:, 0].tolist()[:3], kept), (25, [0.0, 4.0, 8.0], 100))  # one decision per four ticks

    def test_the_samples_stop_where_the_replay_left_the_demonstration(self):
        obs, states = self.rows(100, wrong_from=60)
        x, _, kept = imitate.samples(obs, [0] * 100, states, 1)
        self.assertEqual((kept, len(x)), (60, 60))
        # a single tick that differs (a rounding at a gauge reset) does not end it
        obs, states = self.rows(100)
        obs[40][imitate.OBS_GAUGE] += 0.5
        self.assertEqual(imitate.samples(obs, [0] * 100, states, 1)[2], 100)


class FitTest(unittest.TestCase):
    def test_the_network_learns_to_press_what_was_pressed_and_the_file_imports(self):
        rng = np.random.default_rng(3)
        x = rng.normal(size=(1200, 82)).astype(np.float32)
        # the "player" steers left when input 0 is positive and drifts when input 1 is
        y = np.stack([(x[:, 0] > 0).astype(np.int64), np.ones(1200, dtype=np.int64), (x[:, 1] > 0).astype(np.int64),
                      np.zeros(1200, dtype=np.int64), np.zeros(1200, dtype=np.int64)], axis=1)
        said = []
        policy, right = imitate.fit(x, y, epochs=30, say=said.append)
        self.assertGreater(right["转向"], 0.9)
        self.assertGreater(right["漂移"], 0.9)
        self.assertEqual(right["油门"], 1.0)
        self.assertTrue(said)
        self.assertEqual(policy.heads, HEADS)

        import torch
        saved = imitate.checkpoint(policy, HOME, 1, [{"file": "demo.json"}])
        self.assertEqual((saved["args"]["map"], saved["args"]["kart"], saved["args"]["repeat"], saved["state"]["steps"]),
                         ("village_R01", 1587, 1, 0))
        buffer = io.BytesIO()
        torch.save(saved, buffer)
        name = imitate.file_name(HOME, 1)
        self.assertEqual(name, "village_R01-k1587-rpt1-best-unknown.pt")
        self.assertEqual(imitate.file_name(HOME, imitate.frequency.DEFAULT_REPEAT, 101.5), "village_R01-k1587-best-101.500.pt")
        with tempfile.TemporaryDirectory() as folder:
            state, runs = Path(folder) / "state", Path(folder) / "runs"
            answer = model_import.import_model(name, buffer.getvalue(), state, runs, [{"track": "village_R01"}], {1587})
            self.assertTrue(answer["ok"])
            self.assertEqual((answer["track"], answer["kart"]), ("village_R01", 1587))
            self.assertTrue((runs / answer["name"] / "best.pt").is_file())


if __name__ == "__main__":
    unittest.main()
