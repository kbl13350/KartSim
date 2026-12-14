import json
import sys
import tempfile
import types
import unittest
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

import numpy as np
import torch

import race_options
import train


def availability(cuda, mps):
    """Pretend this computer has (or lacks) a CUDA card and an Apple GPU."""
    return (patch.object(torch.cuda, "is_available", return_value=cuda),
            patch.object(torch.backends.mps, "is_available", return_value=mps))


class ChooseDeviceTest(unittest.TestCase):
    def choose(self, requested, cuda=False, mps=False, racing=False, environ=None):
        has_cuda, has_mps = availability(cuda, mps)
        with has_cuda, has_mps:
            return train.choose_device(requested, racing=racing, environ=environ or {}).type

    def test_auto_prefers_cuda_then_the_apple_gpu_then_the_cpu(self):
        self.assertEqual(self.choose("auto", cuda=True, mps=True), "cuda")
        self.assertEqual(self.choose("auto", mps=True), "mps")
        self.assertEqual(self.choose("auto"), "cpu")

    def test_a_timed_race_alone_stays_on_the_cpu(self):
        self.assertEqual(self.choose("auto", mps=True, racing=True), "cpu")
        self.assertEqual(self.choose("mps", mps=True, racing=True), "mps")

    def test_the_environment_replaces_auto_only(self):
        self.assertEqual(self.choose("auto", mps=True, environ={"KART_TRAIN_DEVICE": "cpu"}), "cpu")
        self.assertEqual(self.choose("cpu", mps=True, environ={"KART_TRAIN_DEVICE": "mps"}), "cpu")
        self.assertEqual(self.choose("auto", mps=True, environ={"KART_TRAIN_DEVICE": "nonsense"}), "mps")

    def test_an_unavailable_device_is_refused(self):
        with self.assertRaises(SystemExit):
            self.choose("cuda")
        with self.assertRaises(SystemExit):
            self.choose("mps")
        with self.assertRaises(SystemExit):
            self.choose("auto", environ={"KART_TRAIN_DEVICE": "mps"})


class ToCpuTest(unittest.TestCase):
    def test_nested_state_keeps_its_shape_and_values(self):
        policy = train.Policy(8, heads=[4, 3, 2, 2, 2])
        optim = torch.optim.Adam(policy.parameters(), lr=3e-4, eps=1e-5)
        policy.critic(torch.zeros(2, 8)).sum().backward()
        optim.step()
        policy_state, optim_state = train.to_cpu(policy.state_dict()), train.to_cpu(optim.state_dict())
        self.assertIsInstance(policy_state, OrderedDict)
        self.assertEqual(list(policy_state), list(policy.state_dict()))
        for key, value in policy.state_dict().items():
            self.assertTrue(torch.equal(policy_state[key], value))
            self.assertEqual(policy_state[key].device.type, "cpu")
        self.assertEqual(optim_state["param_groups"][0]["lr"], 3e-4)
        # The copy loads back into a fresh policy and optimiser.
        again = train.Policy(8, heads=[4, 3, 2, 2, 2])
        again.load_state_dict(policy_state)
        torch.optim.Adam(again.parameters(), lr=3e-4, eps=1e-5).load_state_dict(optim_state)

    @unittest.skipUnless(torch.backends.mps.is_available(), "needs an Apple GPU")
    def test_apple_gpu_tensors_come_back_on_the_cpu(self):
        policy = train.Policy(8, heads=[4, 3, 2, 2, 2]).to("mps")
        state = train.to_cpu({"policy": policy.state_dict(), "list": [torch.ones(2, device="mps")], "n": 3})
        self.assertTrue(all(value.device.type == "cpu" for value in state["policy"].values()))
        self.assertEqual(state["list"][0].device.type, "cpu")
        self.assertEqual(state["n"], 3)


class MockGpuVecEnv:
    """In-process tensor VecEnv that reuses output buffers in-place like GpuVecEnv."""

    def __init__(self, envs=8, obs_dim=82, device="cpu"):
        self.total = envs
        self.n = envs
        self.obs_dim = obs_dim
        self.n_actions = 96
        self.lap_length = 2500.0
        self.workers = []
        self.step_calls = 0
        self.endless = False
        self.eval_all_finish = False
        self.no_cuts = False
        dev = torch.device(device)
        self._nxt = torch.zeros(envs, obs_dim, dtype=torch.float32, device=dev)
        self._fin = torch.zeros(envs, obs_dim, dtype=torch.float32, device=dev)
        self._tail = torch.zeros(envs, 6, dtype=torch.float32, device=dev)
        self.device = self._nxt.device

    def reset(self, force_official=None):
        if not self.endless:
            self.step_calls = 0
        self._nxt.fill_(0.25)
        self._nxt[:, 0] = torch.arange(self.total, dtype=torch.float32, device=self.device) * 0.1
        return self._nxt

    def step(self, actions):
        assert isinstance(actions, torch.Tensor), "GpuVecEnv expects a torch.Tensor"
        assert actions.device == self.device, f"expected {self.device}, got {actions.device}"
        self.step_calls += 1
        s = float(self.step_calls)
        self._fin.fill_(s * 0.05)
        self._fin[:, train.OBS_WALL] = 1.0 if self.step_calls == 3 else 0.0
        self._nxt.fill_(s * 0.1)
        self._tail.zero_()
        # Varied rewards across envs so batch variance is non-trivial.
        self._tail[:, 0] = torch.linspace(0.5, 2.5, self.total, device=self.device) + 0.1 * s
        if self.eval_all_finish:
            if self.step_calls >= 3:
                self._tail[:, 1] = 1.0
                self._tail[:, 2] = 1.0
                self._tail[:, 3] = 2500.0
                self._tail[:, 4] = 90.0
                self._tail[:, 5] = 2880.0 + torch.arange(self.total, dtype=torch.float32, device=self.device) * 16.0
        elif self.step_calls == 2 and self.total >= 3:
            # Env 0 finishes (done=1, outcome=1), env 1 truncates on time limit (done=2, outcome=5).
            self._tail[0, 1] = 1.0
            self._tail[0, 2] = 1.0
            self._tail[0, 3] = 2500.0
            self._tail[0, 4] = 120.0
            self._tail[0, 5] = 3840.0
            if not self.no_cuts:
                self._tail[1, 1] = 2.0
                self._tail[1, 2] = 5.0
                self._tail[1, 3] = 900.0
                self._tail[1, 4] = 200.0
                self._tail[1, 5] = 6400.0
                self._nxt[1].fill_(-2.0)
            self._nxt[0].fill_(-1.0)
        elif self.step_calls == 3 and self.total == 1:
            self._tail[0, 1] = 1.0
            self._tail[0, 2] = 1.0
            self._tail[0, 3] = 2500.0
            self._tail[0, 4] = 90.0
            self._tail[0, 5] = 2880.0
        return self._nxt, self._fin, self._tail

    def close(self):
        pass


class GpuEnvCliAndDeviceTest(unittest.TestCase):
    def test_gpu_env_flag_and_environment_variable_precedence(self):
        ap = train.build_parser()
        self.assertIsNone(ap.parse_args([]).gpu_env)
        self.assertTrue(ap.parse_args(["--gpu-env"]).gpu_env)
        self.assertFalse(ap.parse_args(["--no-gpu-env"]).gpu_env)
        self.assertTrue(ap.parse_args(["--cpu-env"]).cpu_env)

        # V16.0: defaults to True when CUDA is available; False without CUDA or with explicit opt-outs.
        with patch.object(torch.cuda, "is_available", return_value=True):
            self.assertTrue(train.resolve_gpu_env(None, environ={}))
            self.assertFalse(train.resolve_gpu_env(None, environ={}, cpu_env=True))
            self.assertFalse(train.resolve_gpu_env(None, environ={"KART_GPU_ENV": "0"}))
            self.assertTrue(train.resolve_gpu_env(None, environ={"KART_GPU_ENV": "1"}))
            self.assertTrue(train.resolve_gpu_env(None, environ={"KART_GPU_ENV": "true"}))
            self.assertTrue(train.resolve_gpu_env(True, environ={"KART_GPU_ENV": "0"}))
            self.assertFalse(train.resolve_gpu_env(False, environ={"KART_GPU_ENV": "1"}))
            self.assertFalse(train.resolve_gpu_env(None, environ={}, requested_device="cpu"))
            self.assertFalse(train.resolve_gpu_env(None, environ={}, map_id="world_R06"))
            self.assertTrue(train.resolve_gpu_env(None, environ={}, map_id="village_R01"))
        with patch.object(torch.cuda, "is_available", return_value=False):
            self.assertFalse(train.resolve_gpu_env(None, environ={}))

    def test_gpu_envs_default_to_4096_unless_explicitly_passed(self):
        self.assertEqual(train.resolve_gpu_envs(None, ["--gpu-env", "--map", "village_R01"]), 4096)
        self.assertEqual(train.resolve_gpu_envs(32, ["--gpu-env", "--map", "village_R01"]), 4096)
        self.assertEqual(train.resolve_gpu_envs(4096, ["--gpu-env", "--envs", "4096"]), 4096)
        self.assertEqual(train.resolve_gpu_envs(8192, ["--gpu-env", "--envs=8192"]), 8192)
        self.assertEqual(train.resolve_gpu_envs(4, ["--envs", "4"]), 4)

    def test_gpu_env_requires_and_pins_cuda_device(self):
        has_cuda, has_mps = availability(True, True)
        with has_cuda, has_mps:
            self.assertEqual(train.choose_device("auto", gpu_env=True).type, "cuda")
            self.assertEqual(train.choose_device("cuda", gpu_env=True).type, "cuda")
            self.assertEqual(train.choose_device("auto", racing=True,
                                                 environ={"KART_TRAIN_DEVICE": "cpu"}, gpu_env=True).type, "cuda")
            with self.assertRaises(SystemExit):
                train.choose_device("cpu", gpu_env=True)
            with self.assertRaises(SystemExit):
                train.choose_device("mps", gpu_env=True)

        no_cuda, has_mps = availability(False, True)
        with no_cuda, has_mps:
            with self.assertRaises(SystemExit):
                train.choose_device("auto", gpu_env=True)

    def test_blocklist_accepts_static_maps_and_refuses_dynamic_maps(self):
        self.assertEqual(train.assert_gpu_map_supported("village_R01"), "village_R01")
        self.assertEqual(train.assert_gpu_map_supported("village_R01-vw-wall"), "village_R01")
        with self.assertRaises(SystemExit) as ctx:
            train.assert_gpu_map_supported("world_R06")
        self.assertIn("world_R06", str(ctx.exception))
        with self.assertRaises(SystemExit):
            train.assert_gpu_map_supported("world_R06-vw-custom")
        with self.assertRaises(SystemExit):
            train.assert_gpu_map_supported("world_r06")

    def test_make_gpu_vec_env_forwards_kart_and_rl_options(self):
        captured = {}

        @dataclass
        class FakeOptions:
            repeat: int = 2
            max_steps: int = 1000
            official_prob: float = 0.25
            laps: int = 2
            seed: int = 1
            gauge_reward: float = 0.0
            flying_start: bool = False
            wall_penalty: float = 0.4
            start_section: int | None = None
            kart: int = 0
            kart_build: str = ""
            race_booster: bool = False
            race_speed: int = 7
            race_version: str = "国服"
            local_wall_penalty: float = 0.0
            local_section_start: int = -1
            local_section_end: int = -1
            equal_branches: bool = False
            wall_speed_penalty: float = 0.0
            finish_aware: bool = True
            finish_drift_guard: bool = True
            mini_boost_reward: float = 0.0
            low_speed_exceed_reward: float = 0.0
            reverse_start: bool = False
            shortcut_reward: float = 0.0
            shortcut_penalty: float = 0.0
            shortcut_practice: float = 0.0
            shortcut_walls: bool = False
            ksv_reference: str | None = None
            ksv_time_reward: float = 0.0
            ksv_route_reward: float = 0.0
            virtual_walls: str = ""

        def fake_ensure_assets(track_id, **kwargs):
            captured["track_id"] = track_id
            captured["assets_kwargs"] = kwargs
            return {"init": "init.json", "meta": "meta.json", "tris": "tris.json", "cells": "cells.json"}

        class FakeGpuVecEnv:
            @classmethod
            def from_assets(cls, assets, options, envs, device="cuda"):
                captured["assets"] = assets
                captured["options"] = options
                captured["envs"] = envs
                captured["device"] = device
                return MockGpuVecEnv(envs=envs, device="cpu")

        fake_assets_mod = types.ModuleType("gpu_assets")
        fake_assets_mod.ensure_gpu_assets = fake_ensure_assets
        fake_vec_mod = types.ModuleType("gpu_vec_env")
        fake_vec_mod.GpuVecEnv = FakeGpuVecEnv
        fake_rl_mod = types.ModuleType("rl_ref")
        fake_rl_mod.RlOptions = FakeOptions

        ap = train.build_parser()
        args = ap.parse_args([
            "--gpu-env", "--map", "village_R01", "--kart", "1587",
            "--mode", "组队", "--speed-tier", "无限",
            "--kart-build", "e1080h1080w1080b1080c132393",
            "--envs", "4096", "--laps", "2", "--finish-drift-guard",
            "--low-speed-exceed-reward", "12.5", "--mini-boost-reward", "3.0",
            "--wall-speed-penalty", "1.5", "--gauge-reward", "50.0",
            "--shortcut-reward", "8.0", "--shortcut-walls",
        ])
        train.apply_repeat_defaults(args)
        args.finish_aware = True
        race_setting = race_options.normalize(args.mode, args.speed_version, args.speed_tier, args.kart_build)
        args.kart_build = race_options.build_of(race_setting)

        with patch.dict(sys.modules, {"gpu_assets": fake_assets_mod,
                                      "gpu_vec_env": fake_vec_mod,
                                      "rl_ref": fake_rl_mod}):
            env = train.make_gpu_vec_env(args, "village_R01-track.1s", race_setting, "/tmp/vw.json",
                                         mode="train", envs=4096, seed=100, device="cuda")

        self.assertEqual(env.total, 4096)
        self.assertEqual(captured["track_id"], "village_R01")
        self.assertEqual(captured["envs"], 4096)
        self.assertEqual(captured["device"], "cuda")
        self.assertEqual(captured["assets_kwargs"]["kart"], 1587)
        self.assertTrue(captured["assets_kwargs"]["race_booster"])
        self.assertEqual(captured["assets_kwargs"]["race_speed"], race_options.speed(*race_setting))
        self.assertTrue(captured["assets_kwargs"]["shortcut_walls"])
        self.assertEqual(captured["assets_kwargs"]["virtual_walls"], "/tmp/vw.json")
        opt = captured["options"]
        self.assertEqual(opt.kart, 1587)
        self.assertEqual(opt.kart_build, args.kart_build)
        self.assertTrue(opt.finish_drift_guard)
        self.assertEqual(opt.low_speed_exceed_reward, 12.5)
        self.assertEqual(opt.mini_boost_reward, 3.0)
        self.assertEqual(opt.wall_speed_penalty, 1.5)
        self.assertEqual(opt.gauge_reward, 50.0)
        self.assertEqual(opt.shortcut_reward, 8.0)


class ZeroCopyRolloutTest(unittest.TestCase):
    def _target_device(self):
        return torch.device("cuda" if torch.cuda.is_available() else "cpu")

    def test_encode_gpu_matches_cpu_lut_on_all_96_chords(self):
        dev = self._target_device()
        grid = torch.as_tensor(train._ENCODE_GRID, dtype=torch.long, device=dev)
        encoded = train.encode_gpu(grid)
        self.assertEqual(encoded.device.type, dev.type)
        np.testing.assert_array_equal(encoded.cpu().numpy(), train.encode(grid))

    def test_warmup_and_rollout_have_zero_host_transfers_and_match_reference_math(self):
        dev = self._target_device()
        torch.manual_seed(7)
        B, T, D = 8, 4, 82
        heads = [4, 3, 2, 2, 2]
        gamma = 0.997
        env = MockGpuVecEnv(envs=B, obs_dim=D, device=dev)
        policy = train.Policy(D, hidden=32, heads=heads).to(dev)
        ret_mean_gpu = torch.tensor(0.0, dtype=torch.float64, device=dev)
        ret_var_gpu = torch.tensor(1.0, dtype=torch.float64, device=dev)
        ret_count_gpu = torch.tensor(1e-4, dtype=torch.float64, device=dev)
        returns_acc_gpu = torch.zeros(B, dtype=torch.float64, device=dev)

        def forbid(*_args, **_kwargs):
            raise AssertionError("forbidden host transfer / sync inside Zero-Copy GPU rollout")

        orig_item = torch.Tensor.item
        item_calls_during_steps = []
        item_calls_post_loop = []

        def guarded_item(self_t):
            # Allow strictly the single post-loop cut_cnt scalar read after all T steps complete;
            # forbid any .item() inside the T-step rollout loop!
            if env.step_calls < T:
                item_calls_during_steps.append(env.step_calls)
                raise AssertionError(f"forbidden .item() sync during rollout step {env.step_calls}")
            item_calls_post_loop.append(env.step_calls)
            return orig_item(self_t)

        with (patch.object(torch.Tensor, "cpu", forbid),
              patch.object(torch.Tensor, "numpy", forbid),
              patch.object(torch.Tensor, "item", guarded_item),
              patch.object(torch.Tensor, "nonzero", forbid),
              patch.object(torch, "from_numpy", forbid)):
            obs = train.warmup_gpu_norm(policy, env, heads, steps=5)
            next_obs, samples, packed_stats, sim_events, _ = train.collect_gpu_rollout(
                policy, env, obs, T, heads, gamma, ret_var_gpu, ret_count_gpu, returns_acc_gpu,
                record_cuda_events=(dev.type == "cuda"), ret_mean_gpu=ret_mean_gpu)

        self.assertEqual(item_calls_during_steps, [])
        self.assertLessEqual(len(item_calls_post_loop), 1)

        if sim_events is not None:
            sim_events[-1][1].synchronize()
        obs_buf, act_buf, logp_buf, rew_buf, done_buf, val_buf, last_value = samples
        self.assertEqual(obs_buf.device.type, dev.type)
        self.assertEqual(obs_buf.shape, (T, B, D))
        self.assertEqual(act_buf.shape, (T, B, 5))
        self.assertEqual(rew_buf.shape, (T, B))
        self.assertEqual(done_buf.shape, (T, B))
        self.assertEqual(last_value.shape, (B,))
        self.assertEqual(next_obs.device.type, dev.type)

        # Verify buffer aliasing safety: step 0 obs was not overwritten by later steps.
        self.assertTrue(torch.allclose(obs_buf[0, :, 1], torch.full((B,), 0.25, device=dev)))

        # Verify episode statistics and return-variance math against the exact CPU reference equations.
        stats = packed_stats.cpu().tolist()
        self.assertEqual(int(round(stats[0])), 2)  # env 0 finished + env 1 truncated on step 2 of rollout
        self.assertAlmostEqual(stats[1], 3400.0, places=4)  # 2500 + 900 m
        self.assertAlmostEqual(stats[2], 320.0, places=4)   # 120 + 200 steps
        outcomes = stats[5:5 + len(train.OUTCOMES)]
        self.assertEqual(int(round(outcomes[1])), 1)  # finished
        self.assertEqual(int(round(outcomes[5])), 1)  # truncated

        # Check done_buf and time-limit bootstrap + Chan's parallel variance on a fresh env.
        env2 = MockGpuVecEnv(envs=B, obs_dim=D, device=dev)
        ret_mean_ref, ret_var_ref, ret_count_ref = 0.0, 1.0, 1e-4
        returns_acc_ref = np.zeros(B, dtype=np.float64)
        ret_mean_g2 = torch.tensor(0.0, dtype=torch.float64, device=dev)
        ret_var_g2 = torch.tensor(1.0, dtype=torch.float64, device=dev)
        ret_count_g2 = torch.tensor(1e-4, dtype=torch.float64, device=dev)
        returns_acc_g2 = torch.zeros(B, dtype=torch.float64, device=dev)
        obs0 = env2.reset().clone()
        _, samples2, stats2, _, _ = train.collect_gpu_rollout(
            policy, env2, obs0, 3, heads, gamma, ret_var_g2, ret_count_g2, returns_acc_g2,
            record_cuda_events=False, ret_mean_gpu=ret_mean_g2)

        env_cpu = MockGpuVecEnv(envs=B, obs_dim=D, device="cpu")
        env_cpu.reset()
        expected_rew = []
        for _ in range(3):
            _, fin_c, tail_c = env_cpu.step(torch.zeros(B, 5, dtype=torch.long))
            r = tail_c[:, 0].numpy().astype(np.float64)
            d = tail_c[:, 1].numpy()
            returns_acc_ref = returns_acc_ref * gamma + r
            bmean = float(returns_acc_ref.mean())
            bvar = float(returns_acc_ref.var())
            tot = ret_count_ref + B
            delta = bmean - ret_mean_ref
            ret_var_ref = max(1e-12, (ret_var_ref * ret_count_ref + bvar * B + delta * delta * (ret_count_ref * B / tot)) / tot)
            ret_mean_ref = ret_mean_ref + delta * (B / tot)
            ret_count_ref = tot
            sc = (r / (ret_var_ref ** 0.5 + 1e-8)).astype(np.float32)
            returns_acc_ref[d != 0] = 0.0
            cut = np.nonzero(d == 2)[0]
            if len(cut):
                sc[cut] += gamma * policy.value(fin_c[cut].to(dev)).cpu().numpy()
            expected_rew.append(sc)

        stats2_list = stats2.cpu().tolist()
        self.assertAlmostEqual(stats2_list[3], ret_var_ref, places=6)
        self.assertAlmostEqual(stats2_list[4], ret_count_ref, places=6)
        self.assertAlmostEqual(stats2_list[5 + len(train.OUTCOMES)], ret_mean_ref, places=6)
        np.testing.assert_allclose(samples2[3].cpu().numpy(), np.stack(expected_rew), rtol=1e-5, atol=1e-6)

    def test_drive_race_and_watchdog_support_tensor_gpu_env(self):
        dev = self._target_device()
        env = MockGpuVecEnv(envs=1, obs_dim=82, device=dev)
        policy = train.Policy(82, hidden=16, heads=[4, 3, 2, 2, 2]).to(dev)
        outcome, seconds, progress, did = train.drive_race(policy, env, dev, True, repeat=2)
        self.assertEqual(outcome, "finished")
        self.assertAlmostEqual(seconds, 2.88, places=3)
        self.assertAlmostEqual(progress, 2500.0, places=1)
        self.assertIn("collisions=1", did)

        with tempfile.TemporaryDirectory() as folder:
            stop = Path(folder) / "STOP"
            stop.touch()
            endless = MockGpuVecEnv(envs=1, obs_dim=82, device=dev)
            endless.endless = True
            endless.step_calls = 10  # never hits step_calls == 3 termination
            with self.assertRaises(InterruptedError):
                train.race(policy, endless, dev, True, repeat=2, stop_file=stop)

    @unittest.skipUnless(torch.cuda.is_available(), "needs CUDA")
    def test_main_loop_runs_sync_and_async_ppo_with_eval_resume_and_rollback(self):
        with tempfile.TemporaryDirectory() as folder:
            runs_root = Path(folder)
            eval_times = iter([2880.0, 9999.0])

            def fake_make_gpu_env(args, track, race_setting, virtual_wall_file, mode="train", envs=None, **_kw):
                n = int(args.envs if envs is None else envs)
                env = MockGpuVecEnv(envs=n, obs_dim=82, device="cuda")
                if mode == "eval":
                    env.eval_all_finish = True
                    target_ms = next(eval_times, 9999.0)
                    orig_step = env.step

                    def eval_step(actions):
                        nxt, fin, tail = orig_step(actions)
                        if env.step_calls == 3:
                            tail[0, 5] = target_ms
                        return nxt, fin, tail

                    env.step = eval_step
                return env

            def run_once(extra_args):
                out_dir = runs_root / "runs" / "gpu_e2e"
                orig_record_farthest = train.record_farthest

                def record_and_stop(state_dict, progress, save_fn):
                    res = orig_record_farthest(state_dict, progress, save_fn)
                    (out_dir / "STOP").touch()
                    return res

                argv = [
                    "train.py", "--gpu-env", "--map", "village_R01", "--name", "gpu_e2e",
                    "--envs", "8", "--rollout", "4", "--minibatch", "16", "--epochs", "2",
                    "--eval-every", "1", "--no-evolution", *extra_args,
                ]
                with (patch.object(train, "HERE", runs_root),
                      patch.object(train, "prepare", return_value=("village_R01-track.1s", {"laps": 2})),
                      patch.object(train, "kart_profile_digest", return_value="digest-0"),
                      patch.object(train, "make_gpu_vec_env", side_effect=fake_make_gpu_env),
                      patch.dict(train.os.environ, {"KART_GPU_EVAL": "1"}, clear=False),
                      patch.object(train, "record_farthest", side_effect=record_and_stop),
                      patch.object(sys, "argv", argv)):
                    if out_dir.is_dir():
                        (out_dir / "STOP").unlink(missing_ok=True)
                    train.main()

            # Round 1: fresh sync --gpu-env run (explicit --no-async-update); saves best.pt, last.pt, farthest.pt, progress.csv.
            run_once(["--no-async-update"])
            out_dir = runs_root / "runs" / "gpu_e2e"
            self.assertTrue((out_dir / "best.pt").is_file())
            self.assertTrue((out_dir / "last.pt").is_file())
            self.assertTrue((out_dir / "farthest.pt").is_file())
            ckpt1 = torch.load(out_dir / "best.pt", map_location="cpu", weights_only=False)
            self.assertEqual(ckpt1["state"]["rounds"], 1)
            self.assertEqual(ckpt1["state"]["steps"], 32)
            self.assertAlmostEqual(ckpt1["state"]["best"], 2.88, places=2)

            # Round 2: --resume with --async-update and --rollback-patience 1; regressed eval triggers rollback.
            run_once(["--resume", "--async-update", "--rollback-patience", "1"])
            ckpt2 = torch.load(out_dir / "last.pt", map_location="cpu", weights_only=False)
            self.assertEqual(ckpt2["state"]["rounds"], 2)
            self.assertEqual(ckpt2["state"]["steps"], 64)
            self.assertEqual(ckpt2["state"]["regression_evals"], 0)
            self.assertAlmostEqual(ckpt2["optim"]["param_groups"][0]["lr"], 1.5e-4, places=7)


class PpoPrecisionAndEfficiencyTest(unittest.TestCase):
    def test_act_eval_cpu_actor_and_normed_helpers_match_exactly(self):
        torch.manual_seed(11)
        policy = train.Policy(160, hidden=32, heads=[4, 3, 2, 2, 2])
        obs = torch.randn(16, 160)
        act_full, _, _ = policy.act(obs, deterministic=True)
        act_fast = policy.act_eval(obs, deterministic=True)
        act_cpu = policy.cpu_eval_actor().act_eval(obs, deterministic=True)
        self.assertTrue(torch.equal(act_full, act_fast))
        self.assertTrue(torch.equal(act_full, act_cpu))

        x = policy.norm(obs)
        act_in = act_full.clone()
        lp1, ent1, v1 = policy.evaluate(obs, act_in)
        lp2, ent2, v2 = policy.evaluate_normed(x, act_in)
        self.assertTrue(torch.allclose(lp1, lp2, atol=0.0, rtol=0.0))
        self.assertTrue(torch.allclose(ent1, ent2, atol=0.0, rtol=0.0))
        self.assertTrue(torch.allclose(v1, v2, atol=0.0, rtol=0.0))
        self.assertTrue(torch.allclose(policy.log_prob(obs, act_in), policy.log_prob_normed(x, act_in), atol=0.0, rtol=0.0))

    def test_update_norm_float64_precision_at_billion_scale(self):
        policy = train.Policy(8, hidden=16, heads=[4, 3, 2, 2, 2])
        policy.obs_mean.fill_(10.0)
        policy.obs_var.fill_(4.0)
        policy.obs_count.fill_(2.5e9)
        batch = torch.full((4096, 8), 10.0)
        batch[:2048] = 8.0
        batch[2048:] = 12.0
        policy.update_norm(batch)
        self.assertTrue(torch.isfinite(policy.obs_mean).all())
        self.assertTrue(torch.isfinite(policy.obs_var).all())
        self.assertTrue(torch.allclose(policy.obs_mean, torch.full((8,), 10.0), atol=1e-5))
        self.assertTrue(torch.allclose(policy.obs_var, torch.full((8,), 4.0), atol=1e-4))

    def test_mask_brake_zeros_accel2_and_preserves_export_format(self):
        torch.manual_seed(3)
        policy = train.Policy(160, hidden=32, heads=[4, 3, 2, 2, 2], mask_brake=True)
        # Simulate loading a pre-existing checkpoint whose brake row had a large logit, then suppress it.
        with torch.no_grad():
            policy.actor[-1].bias[4 + 0] = 1.0
            policy.actor[-1].bias[4 + 1] = 0.0
            policy.actor[-1].bias[4 + 2] = 50.0
        obs = torch.randn(32, 160)
        det = policy.act_eval(obs, deterministic=True)
        self.assertTrue((det[:, 1] != 2).all())
        sampled, _, _ = policy.act(obs, deterministic=False)
        self.assertTrue((sampled[:, 1] != 2).all())
        policy.suppress_brake_logit()
        # Actor export layout remains identical (13 outputs, [4, 3, 2, 2, 2]) and matches live/export_policy.py bit-for-bit!
        self.assertEqual(policy.actor[-1].weight.shape, (13, 32))
        ckpt = {"policy": policy.state_dict(), "heads": policy.heads,
                "args": {"map": "village_R01", "laps": 2, "repeat": 1, "tick_ms": 8, "mask_brake": True},
                "state": {"best": 91.8, "steps": 100}}
        self.assertEqual(train.checkpoint_heads(ckpt), [4, 3, 2, 2, 2])
        live_dir = str(train.HERE.parent / "live")
        if live_dir not in sys.path:
            sys.path.insert(0, live_dir)
        import export_policy as live_export
        with tempfile.TemporaryDirectory() as folder:
            pt = Path(folder) / "masked.pt"
            torch.save(ckpt, pt)
            ref_choices = live_export.reference(pt, obs.numpy())
            self.assertEqual(ref_choices, policy.act_eval(obs, deterministic=True).tolist())

    def test_collect_gpu_rollout_uses_inplace_step_when_supported(self):
        env = MockGpuVecEnv(envs=4, obs_dim=82, device="cpu")
        env.supports_inplace_step = True
        copy_flags = []
        orig_step = env.step

        def step_with_copy(actions, *, copy=True):
            copy_flags.append(copy)
            return orig_step(actions)

        env.step = step_with_copy
        policy = train.Policy(82, hidden=16, heads=[4, 3, 2, 2, 2])
        ret_var = torch.tensor(1.0, dtype=torch.float64)
        ret_count = torch.tensor(1e-4, dtype=torch.float64)
        returns_acc = torch.zeros(4, dtype=torch.float64)
        obs = env.reset().clone()
        train.collect_gpu_rollout(policy, env, obs, 3, [4, 3, 2, 2, 2], 0.997,
                                  ret_var, ret_count, returns_acc, record_cuda_events=False)
        self.assertEqual(copy_flags, [False, False, False])

    def test_drive_race_on_numpy_vec_env_matches_tensor_env(self):
        class NumpyVecEnv:
            def __init__(self):
                self.inner = MockGpuVecEnv(envs=1, obs_dim=82, device="cpu")
                self.workers = []

            def reset(self):
                return self.inner.reset().numpy().copy()

            def step(self, actions):
                assert isinstance(actions, np.ndarray)
                nxt, fin, tail = self.inner.step(torch.zeros(1, 5, dtype=torch.long))
                return nxt.numpy().copy(), fin.numpy().copy(), tail.numpy().copy()

        policy = train.Policy(82, hidden=16, heads=[4, 3, 2, 2, 2])
        res_t = train.drive_race(policy, MockGpuVecEnv(envs=1, obs_dim=82, device="cpu"), torch.device("cpu"), True, repeat=1, tick_s=0.008)
        res_n = train.drive_race(policy, NumpyVecEnv(), torch.device("cpu"), True, repeat=1, tick_s=0.008)
        self.assertEqual(res_t, res_n)

    def test_gpu_assets_prebuilt_prefix_matches_8ms_cache(self):
        train._ensure_gpu_imports()
        import gpu_assets

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            payload = {
                "schema": "kart-gpu-assets-v2",
                "src": "different-src-digest",
                "track": "village_r01",
                "param": "practiceV1-param.xml",
                "kart": 1636,
                "build": "",
                "booster": False,
                "speed": 7,
                "version": "国服",
                "laps": 2,
                "equalBranches": False,
                "shortcutWalls": False,
                "virtualWalls": "",
                "surfaces": [],
                "tickMs": 8,
            }
            cand = root / "village_R01_k1636_s7_t8ms_deadbeef1234"
            cand.mkdir()
            (cand / ".ready").write_text(json.dumps(payload), encoding="utf-8")
            for name in ("init.json", "meta.json", "tris.json", "cells.json"):
                (cand / name).write_text("{}", encoding="utf-8")
            with (patch.dict(train.os.environ, {"KART_GPU_PREBUILT": "1"}, clear=False),
                  patch.object(gpu_assets, "_source_digest", return_value="other-src")):
                assets = gpu_assets.ensure_gpu_assets(
                    "village_R01", tick_ms=8, kart=1636, race_speed=7, laps=2, cache_root=root,
                )
            self.assertEqual(Path(assets.cache_dir), cand)

    def test_track_meta_multi_hop_forward_transition_does_not_self_loop(self):
        train._ensure_gpu_imports()
        from track_meta import TrackMeta

        def make_gate(z_val):
            return {
                "normal": [0.0, 0.0, 1.0],
                "triangles": [
                    [[-5.0, -5.0, z_val], [5.0, -5.0, z_val], [5.0, 5.0, z_val]],
                    [[-5.0, -5.0, z_val], [5.0, 5.0, z_val], [-5.0, 5.0, z_val]],
                ],
            }

        meta = TrackMeta.__new__(TrackMeta)
        meta.first = 0
        meta.lap_target = 2
        g0, g1, g2, g3 = make_gate(0.0), make_gate(10.0), make_gate(20.0), make_gate(30.0)
        meta.sections = [
            {"id": 0, "length": 10.0, "incoming": [{"section": 3, "gate": g0}], "outgoing": [{"section": 1, "gate": g1}], "frames": []},
            {"id": 1, "length": 10.0, "incoming": [{"section": 0, "gate": g1}], "outgoing": [{"section": 2, "gate": g2}], "frames": []},
            {"id": 2, "length": 10.0, "incoming": [{"section": 1, "gate": g2}], "outgoing": [{"section": 3, "gate": g3}], "frames": []},
            {"id": 3, "length": 10.0, "incoming": [{"section": 2, "gate": g3}], "outgoing": [{"section": 0, "gate": g0}], "frames": []},
        ]
        # One step moves from z=5 across BOTH z=10 (0->1) and z=20 (1->2) gates!
        st = meta.update_route(
            {"section": 0, "lap": 1, "localDistance": 5.0, "completedDistance": 0.0, "distance": 5.0},
            [0.0, 0.0, 5.0],
            [0.0, 0.0, 25.0],
        )
        self.assertEqual(st["section"], 2)

    def test_v160_sparse_cut_values_and_adaptive_ret_var_ema_cap(self):
        dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        B, T, D = 4, 6, 82
        heads = [4, 3, 2, 2, 2]
        env = MockGpuVecEnv(envs=B, obs_dim=D, device=dev)
        obs0 = env.reset().clone()
        policy = train.Policy(D, hidden=16, heads=heads, mask_brake=True).to(dev)
        ret_mean_gpu = torch.tensor(0.0, dtype=torch.float64, device=dev)
        ret_var_gpu = torch.tensor(1.0, dtype=torch.float64, device=dev)
        # Start above MAX_RET_COUNT to verify ret_var adapts instead of freezing at 1e9+.
        ret_count_gpu = torch.tensor(train.MAX_RET_COUNT * 50.0, dtype=torch.float64, device=dev)
        returns_acc_gpu = torch.linspace(0.0, 100.0, B, dtype=torch.float64, device=dev)

        value_calls = []
        orig_value = policy.value

        def counted_value(x):
            value_calls.append(tuple(x.shape))
            return orig_value(x)

        with patch.object(policy, "value", side_effect=counted_value):
            train.collect_gpu_rollout(
                policy, env, obs0, T, heads, 0.997, ret_var_gpu, ret_count_gpu, returns_acc_gpu,
                record_cuda_events=False, ret_mean_gpu=ret_mean_gpu,
            )

        # V16.0 sparse cut critic: only 1 env truncated (done==2), so [(1, D), (B, D)] instead of [(T*B, D), (B, D)]!
        self.assertEqual(value_calls, [(1, D), (B, D)])
        self.assertAlmostEqual(float(ret_count_gpu.item()), train.MAX_RET_COUNT, places=3)
        self.assertGreater(float(ret_var_gpu.item()), 1.001)

        # Zero cuts: skip truncation critic call completely -> [(B, D)] ONLY!
        env_nocut = MockGpuVecEnv(envs=B, obs_dim=D, device=dev)
        env_nocut.no_cuts = True
        obs1 = env_nocut.reset().clone()
        value_calls.clear()
        with patch.object(policy, "value", side_effect=counted_value):
            train.collect_gpu_rollout(
                policy, env_nocut, obs1, T, heads, 0.997, ret_var_gpu, ret_count_gpu, returns_acc_gpu,
                record_cuda_events=False, ret_mean_gpu=ret_mean_gpu,
            )
        self.assertEqual(value_calls, [(B, D)])

    def test_v160_default_flags_and_explicit_fallbacks(self):
        ap = train.build_parser()
        # GPU defaults when CUDA is available
        with patch.object(torch.cuda, "is_available", return_value=True):
            argv = ["--map", "village_R01"]
            args = ap.parse_args(argv)
            args.gpu_env = train.resolve_gpu_env(args.gpu_env, environ={}, cpu_env=args.cpu_env, map_id=args.map)
            train.apply_v16_defaults(args, argv)
            self.assertTrue(args.gpu_env)
            self.assertTrue(args.async_update)
            self.assertEqual(args.tick_ms, 8)
            self.assertEqual(args.repeat, 1)
            self.assertEqual(args.pipeline, 2)
            self.assertEqual(args.envs, 4096)
            self.assertEqual(args.rollout, 512)
            self.assertEqual(args.minibatch, 65536)
            self.assertEqual(args.eval_every, 24)
            self.assertEqual(args.eval_timeout, 300.0)
            self.assertEqual(args.torch_threads, 1)
            self.assertEqual(args.inference_threads, 1)
            self.assertEqual(args.eval_envs, 16)
            self.assertTrue(args.mask_brake)
            self.assertTrue(args.clip_vloss)
            self.assertTrue(args.finish_aware)
            self.assertTrue(args.finish_drift_guard)
            self.assertTrue(args.amp)
            self.assertTrue(args.fused_adam)
            self.assertTrue(args.fused_gae)

            # Minibatch automatically clamps to <= T*B when envs/rollout are small
            argv_small = ["--envs", "8", "--rollout", "16"]
            args_small = ap.parse_args(argv_small)
            args_small.gpu_env = train.resolve_gpu_env(args_small.gpu_env, environ={})
            train.apply_v16_defaults(args_small, argv_small)
            self.assertEqual(args_small.minibatch, 128)

            # Explicit fallback opt-out flags all work
            argv_fb = [
                "--cpu-env", "--no-async-update", "--allow-brake", "--no-clip-vloss",
                "--no-finish-aware", "--no-finish-drift-guard", "--no-amp",
                "--no-fused-adam", "--no-fused-gae", "--eval-envs", "1",
            ]
            args_fb = ap.parse_args(argv_fb)
            args_fb.gpu_env = train.resolve_gpu_env(args_fb.gpu_env, environ={}, cpu_env=args_fb.cpu_env)
            train.apply_v16_defaults(args_fb, argv_fb)
            self.assertFalse(args_fb.gpu_env)
            self.assertFalse(args_fb.async_update)
            self.assertEqual(args_fb.envs, 16)
            self.assertFalse(args_fb.mask_brake)
            self.assertFalse(args_fb.clip_vloss)
            self.assertFalse(args_fb.finish_aware)
            self.assertFalse(args_fb.finish_drift_guard)
            self.assertFalse(args_fb.amp)
            self.assertFalse(args_fb.fused_adam)
            self.assertFalse(args_fb.fused_gae)
            self.assertEqual(args_fb.eval_envs, 1)

            # Legacy positive CLI flags remain accepted no-op compat aliases
            argv_leg = ["--gpu-env", "--async-update", "--mask-brake", "--clip-vloss",
                        "--finish-aware", "--finish-drift-guard", "--amp", "--fused-adam", "--fused-gae"]
            args_leg = ap.parse_args(argv_leg)
            self.assertTrue(args_leg.gpu_env)
            self.assertTrue(args_leg.async_update)
            self.assertTrue(args_leg.mask_brake)
            self.assertTrue(args_leg.clip_vloss)
            self.assertTrue(args_leg.finish_aware)
            self.assertTrue(args_leg.finish_drift_guard)

    def test_v160_chan_parallel_variance_matches_exact_pooled_variance(self):
        # Two batches with strongly shifted means: naive variance merge drops between-group variance,
        # whereas Chan's formula must match pooled population variance exactly!
        a = np.array([1.0, 2.0, 3.0, 4.0], dtype=np.float64)
        b = np.array([101.0, 102.0, 103.0, 104.0], dtype=np.float64)
        pooled_var = float(np.concatenate([a, b]).var())
        pooled_mean = float(np.concatenate([a, b]).mean())

        mu_a, var_a, n_a = float(a.mean()), float(a.var()), float(len(a))
        mu_b, var_b, n_b = float(b.mean()), float(b.var()), float(len(b))
        tot = n_a + n_b
        delta = mu_b - mu_a
        chan_var = (var_a * n_a + var_b * n_b + delta * delta * (n_a * n_b / tot)) / tot
        chan_mean = mu_a + delta * (n_b / tot)
        self.assertAlmostEqual(chan_var, pooled_var, places=10)
        self.assertAlmostEqual(chan_mean, pooled_mean, places=10)

        # 1-sample advantage std(correction=0) produces 0.0 (no NaN)
        single_a = torch.tensor([3.14])
        normed = (single_a - single_a.mean()) / (single_a.std(correction=0) + 1e-8)
        self.assertTrue(torch.isfinite(normed).all())
        self.assertAlmostEqual(float(normed.item()), 0.0, places=6)

    @unittest.skipUnless(torch.cuda.is_available(), "needs CUDA")
    def test_v160_fused_gae_bf16_amp_fused_adam_and_batched_eval(self):
        torch.manual_seed(160)
        dev = torch.device("cuda")
        T, B = 64, 32
        rew = torch.randn(T, B, device=dev)
        done = (torch.rand(T, B, device=dev) < 0.08).to(torch.float32)
        val = torch.randn(T, B, device=dev)
        last_v = torch.randn(B, device=dev)
        adv_ref, ret_ref = train.compute_gae(rew, done, val, last_v, 0.997, 0.95, fused=False)
        adv_tri, ret_tri = train.compute_gae(rew, done, val, last_v, 0.997, 0.95, fused=True)
        self.assertTrue(torch.allclose(adv_ref, adv_tri, atol=1e-5, rtol=1e-5))
        self.assertTrue(torch.allclose(ret_ref, ret_tri, atol=1e-5, rtol=1e-5))

        # bf16 AMP keeps logits/logp/entropy/value in fp32 + fused Adam loads non-fused state cleanly
        pol = train.Policy(160, hidden=64, heads=[4, 3, 2, 2, 2], mask_brake=True).to(dev)
        opt_old = torch.optim.Adam(pol.parameters(), lr=3e-4, eps=1e-5)
        bx = torch.randn(32, 160, device=dev)
        ba = pol.act_eval(bx, deterministic=True).clone()
        lp, ent, v = pol.evaluate_normed(bx, ba, use_amp=torch.cuda.is_bf16_supported())
        self.assertEqual(lp.dtype, torch.float32)
        self.assertEqual(ent.dtype, torch.float32)
        self.assertEqual(v.dtype, torch.float32)
        (v.pow(2).mean() - lp.mean()).backward()
        opt_old.step()
        old_state = opt_old.state_dict()

        opt_fused = train.make_adam(pol.parameters(), lr=3e-4, device=dev, fused=True)
        train.load_adam_state(opt_fused, old_state, dev, fused=True)
        opt_fused.zero_grad(set_to_none=True)
        lp2, ent2, v2 = pol.evaluate_normed(bx, ba, use_amp=torch.cuda.is_bf16_supported())
        (v2.pow(2).mean() - lp2.mean()).backward()
        opt_fused.step()
        # Reverse direction: fused state -> unfused Adam
        opt_back = train.make_adam(pol.parameters(), lr=3e-4, device=dev, fused=False)
        train.load_adam_state(opt_back, opt_fused.state_dict(), dev, fused=False)
        opt_back.zero_grad(set_to_none=True)
        lp3, ent3, v3 = pol.evaluate_normed(bx, ba, use_amp=False)
        (v3.pow(2).mean() - lp3.mean()).backward()
        opt_back.step()
        self.assertTrue(all(torch.isfinite(p).all() for p in pol.parameters()))

        # Batched parallel GPU eval (16 slots: slot 0 det + slots 1..15 sampled)
        env16 = MockGpuVecEnv(envs=16, obs_dim=82, device=dev)
        env16.eval_all_finish = True
        pol82 = train.Policy(82, hidden=16, heads=[4, 3, 2, 2, 2], mask_brake=True).to(dev)
        res16 = train.race(pol82, env16, dev, True, repeat=1, tick_s=0.008, return_all=True)
        self.assertEqual(len(res16), 16)
        self.assertEqual(res16[0][0], "finished")
        self.assertAlmostEqual(res16[0][1], 2.88, places=3)
        self.assertAlmostEqual(res16[15][1], (2880.0 + 15 * 16.0) / 1000.0, places=3)

    def test_v150_time_penalty_plumbed_in_train_and_zeroed_in_eval(self):
        ap = train.build_parser()
        args = ap.parse_args(["--gpu-env", "--kart", "1636", "--time-penalty", "75.0"])
        train.apply_repeat_defaults(args)
        captured = []

        class DummyEnv:
            def __init__(self, options):
                self.options = options

        def fake_from_assets(_assets, options, **_kw):
            captured.append(options)
            return DummyEnv(options)

        train._ensure_gpu_imports()
        import gpu_assets
        import gpu_vec_env

        with (patch.object(gpu_assets, "ensure_gpu_assets", return_value={"init": "i", "meta": "m", "tris": "t", "cells": "c"}),
              patch.object(gpu_vec_env.GpuVecEnv, "from_assets", side_effect=fake_from_assets)):
            train.make_gpu_vec_env(args, "village_R01-track.1s", train.race_options.DEFAULT, None, mode="train", device="cpu")
            train.make_gpu_vec_env(args, "village_R01-track.1s", train.race_options.DEFAULT, None, mode="eval", device="cpu")

        self.assertEqual(captured[0].time_penalty, 75.0)
        self.assertEqual(captured[1].time_penalty, 0.0)

    def test_v150_dagger_oracle_trainer_dynamic_discovery_mask_and_export_parity(self):
        import importlib.util
        spec_path = Path(__file__).resolve().parents[1] / "local" / "tech_coach" / "train_v150_dagger_oracle.py"
        spec = importlib.util.spec_from_file_location("train_v150_dagger_oracle", spec_path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["train_v150_dagger_oracle"] = mod
        spec.loader.exec_module(mod)

        exp_path = Path(__file__).resolve().parents[1] / "live" / "export_policy.py"
        exp_spec = importlib.util.spec_from_file_location("export_policy_v150_test", exp_path)
        export_policy = importlib.util.module_from_spec(exp_spec)
        exp_spec.loader.exec_module(export_policy)

        noise_mask = mod.build_continuous_noise_mask(torch.device("cpu")).numpy()
        for discrete_idx in [7, 8, 12, *range(14, 20), 21, 22, 23, 24, *range(26, 32), *range(69, 81)]:
            self.assertEqual(float(noise_mask[discrete_idx]), 0.0, f"discrete obs[{discrete_idx}] must have 0 noise")
        self.assertGreater(float(noise_mask[0]), 0.5)
        self.assertGreater(float(noise_mask[33]), 0.5)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir, drv_dir, pts_dir = root / "data", root / "drvs", root / "pts"
            data_dir.mkdir()
            rng = np.random.default_rng(150)
            n_rows = 64
            obs = rng.standard_normal((n_rows, 160)).astype("<f4")
            obs[:8, 26] = 1.0  # start-boost window frames
            act = np.column_stack([
                rng.integers(0, 4, size=n_rows),
                rng.integers(0, 3, size=n_rows),  # includes brake=2 to verify auto-clean + suppression
                rng.integers(0, 2, size=n_rows),
                rng.integers(0, 2, size=n_rows),
                rng.integers(0, 2, size=n_rows),
            ]).astype("<i4")
            meta = np.zeros((n_rows, 4), dtype="<i4")
            # Mix #16 zhou 91.824 (1636), #14 acrl 91.904 (1587), and #18 our 93.056 (8ms 1587)
            meta[:24] = [16, 1636, 8, 20]
            meta[24:48] = [14, 1587, 8, 47]
            meta[48:] = [18, 1587, 8, 32]
            obs.tofile(data_dir / "obs.f32.bin")
            act.tofile(data_dir / "act.i32.bin")
            meta.tofile(data_dir / "meta.i32.bin")
            (data_dir / "summary.json").write_text(json.dumps({
                "totalRows": n_rows,
                "sources": [
                    {"id": 16, "name": "zhou_1636_91.824", "raceMs": 91824, "kart": 1636, "tickMs": 8, "rows": 24},
                    {"id": 14, "name": "acrl_1587_91.904", "raceMs": 91904, "kart": 1587, "tickMs": 8, "rows": 24},
                    {"id": 18, "name": "our_1587_latest_93.05", "raceMs": 93056, "kart": 1587, "tickMs": 8, "rows": 16},
                ],
            }), encoding="utf-8")

            rc = mod.main([
                "--data-dir", str(data_dir),
                "--drv-dir", str(drv_dir),
                "--pts-dir", str(pts_dir),
                "--epochs-global", "2",
                "--batch-size", "32",
                "--karts", "1636",
                "--only-global",
                "--device", "cpu",
            ])
            self.assertEqual(rc, 0)
            drv_path = drv_dir / "_drv_v150_oracle_global_1636.json"
            pt_path = pts_dir / "v150_oracle_global_1636.pt"
            self.assertTrue(drv_path.is_file())
            self.assertTrue(pt_path.is_file())

            drv_doc = json.loads(drv_path.read_text(encoding="utf-8"))
            self.assertEqual(drv_doc["format"], 1)
            self.assertEqual(drv_doc["tickMs"], 8)
            self.assertEqual(drv_doc["repeat"], 1)
            self.assertEqual(drv_doc["heads"], [4, 3, 2, 2, 2])
            b_last = mod.b64_to_f32(drv_doc["layers"][2]["b"])
            self.assertLessEqual(float(b_last[6]), -9999.0)

            # Verify .pt loads cleanly into train.Policy and matches export_policy.reference() bit-for-bit
            ckpt = torch.load(pt_path, map_location="cpu", weights_only=False)
            pol = train.Policy(160, heads=[4, 3, 2, 2, 2], mask_brake=True)
            pol.load_state_dict(ckpt["policy"])
            ref_choices = export_policy.reference(pt_path, obs[:8])
            got_choices = pol.act_eval(torch.from_numpy(obs[:8]), deterministic=True).tolist()
            self.assertEqual(got_choices, ref_choices)
            self.assertTrue(all(c[1] != 2 for c in got_choices))


if __name__ == "__main__":
    unittest.main()
