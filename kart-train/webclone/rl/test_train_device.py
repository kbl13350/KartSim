import unittest
from collections import OrderedDict
from unittest.mock import patch

import torch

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


if __name__ == "__main__":
    unittest.main()
