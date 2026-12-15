"""Cloud training/export/ordered GPU execution for kart-action-repeat-v2.

The source extractor replays explicitly authorized raw-edge trajectories. Legacy
five-head datasets cannot supply repeat labels and are deliberately not guessed.
"""
from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from repeat_action import HEADS, metadata, validate_metadata, ordered_events_torch

ARCH = "repeat_v2_mlp"
OBS_DIM = 176


class RepeatDataset:
    def __init__(self, directory):
        root = Path(directory)
        self.summary = json.loads((root / "summary.json").read_text("utf-8"))
        validate_metadata(self.summary)
        if any(self.summary.get(k) != v for k, v in {"obsDim": 176, "tickMs": 8, "histFrames": 1, "eventCapacity": 64}.items()):
            raise ValueError("unsupported repeat dataset observation/timing layout")
        chunks = {key: [] for key in ("obs", "actions", "valid", "events", "lengths", "meta")}
        for source in self.summary["sources"]:
            if source.get("authorization") not in ("own-pb-authorized", "synthetic-original"):
                raise ValueError("source is missing explicit training authorization")
            n, prefix = int(source["rows"]), source["prefix"]
            if n < 1 or Path(prefix).name != prefix:
                raise ValueError("invalid source rows or binary prefix")
            layouts = {"obs": ("<f4", (n, 176)), "actions": ("<i4", (n, 6)), "valid": ("u1", (n,)),
                       "events": ("<i4", (n, 64, 2)), "lengths": ("<i4", (n,)), "meta": ("<i4", (n, 4))}
            for key, (dtype, shape) in layouts.items():
                chunks[key].append(np.fromfile(root / f"{prefix}.{key}.bin", dtype=dtype).reshape(shape))
        if not chunks["obs"]:
            raise ValueError("repeat dataset has no sources")
        for key, pieces in chunks.items():
            setattr(self, key, np.concatenate(pieces))
        from repeat_action import validate_choices
        validate_choices(self.actions)
        if not np.isfinite(self.obs).all() or not np.isin(self.valid, (0, 1)).all():
            raise ValueError("dataset contains invalid observations or masks")
        if np.any((self.lengths < 0) | (self.lengths > 64)):
            raise ValueError("dataset contains invalid ordered event lengths")
        active = np.arange(64)[None, :] < self.lengths[:, None]
        if np.any(active & (~np.isin(self.events[:, :, 0], (0, 1, 2, 3, 4, 5, 6, 8, 11)) |
                            ~np.isin(self.events[:, :, 1], (0, 1)))):
            raise ValueError("dataset contains invalid raw events")
        self.valid_indices = np.flatnonzero(self.valid)
        if not len(self.valid_indices):
            raise ValueError("dataset has no exactly representable labels")
        # Sampling weights are inverse repeat-class frequency over valid rows.
        classes = self.actions[self.valid_indices, 5]
        counts = np.bincount(classes, minlength=5)
        self.weights = 1.0 / counts[classes].astype(np.float64)
        self.weights /= self.weights.sum()
        self.repeat_counts = counts.tolist()

    def sample(self, size, device, *, generator=None):
        probabilities = torch.as_tensor(self.weights, dtype=torch.float64, device=device)
        selected = torch.multinomial(probabilities, size, replacement=True, generator=generator).cpu().numpy()
        rows = self.valid_indices[selected]
        return torch.as_tensor(self.obs[rows], device=device), torch.as_tensor(self.actions[rows], device=device, dtype=torch.long)


class RepeatPolicy(nn.Module):
    def __init__(self, hidden=256):
        super().__init__()
        if not isinstance(hidden, int) or not 1 <= hidden <= 4096:
            raise ValueError("hidden width must be 1..4096")
        self.hidden = hidden
        self.actor = nn.Sequential(nn.Linear(176, hidden), nn.Tanh(), nn.Linear(hidden, hidden), nn.Tanh(), nn.Linear(hidden, sum(HEADS)))
        self.register_buffer("obs_mean", torch.zeros(176))
        self.register_buffer("obs_var", torch.ones(176))

    def forward(self, obs):
        if obs.ndim != 2 or obs.shape[1] != 176:
            raise ValueError("repeat policy requires observations [B,176]")
        normalized = ((obs.float() - self.obs_mean) / (self.obs_var.sqrt() + 1e-6)).clamp(-8, 8)
        return self.actor(normalized)

    def act(self, obs, *, deterministic=True):
        parts = self(obs).split(HEADS, dim=-1)
        return torch.stack([part.argmax(-1) if deterministic else torch.distributions.Categorical(logits=part).sample() for part in parts], dim=-1)


def supervised_loss(logits, actions):
    if logits.ndim != 2 or logits.shape[1] != sum(HEADS) or actions.shape != (logits.shape[0], 6):
        raise ValueError("expected logits [B,18], targets [B,6]")
    if actions.dtype != torch.int64:
        raise ValueError("six-head targets must be int64")
    torch._assert_async(((actions >= 0) & (actions < actions.new_tensor(HEADS))).all(), "invalid six-head target")
    return torch.stack([F.cross_entropy(part, actions[:, i]) for i, part in enumerate(logits.split(HEADS, -1))]).mean()


def save_checkpoint(path, model, optimizer, *, steps, dataset_summary, repeat_counts):
    validate_metadata(dataset_summary)
    if steps < 1 or sum(repeat_counts[1:]) < 1:
        raise ValueError("a repeat-v2 checkpoint requires actual repeat supervision and a completed training step")
    doc = {**metadata(), "arch": ARCH, "hidden": model.hidden, "obsDim": 176, "histFrames": 1, "tickMs": 8,
           "policy": model.state_dict(), "optimizer": optimizer.state_dict(), "trainedSteps": int(steps),
           "repeatCounts": repeat_counts, "dataset": dataset_summary}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(doc, path)


def load_checkpoint(path, device="cpu"):
    checkpoint = torch.load(path, map_location=device, weights_only=False)
    validate_metadata(checkpoint)
    if checkpoint.get("arch") != ARCH or checkpoint.get("obsDim") != 176 or checkpoint.get("histFrames") != 1 or checkpoint.get("tickMs") != 8:
        raise ValueError("unsupported repeat-v2 checkpoint architecture or timing")
    counts = checkpoint.get("repeatCounts")
    if (checkpoint.get("trainedSteps", 0) < 1 or not isinstance(counts, list) or len(counts) != 5 or
            any(type(n) is not int or n < 0 for n in counts) or sum(counts[1:]) < 1):
        raise ValueError("checkpoint has no trained repeat supervision")
    model = RepeatPolicy(checkpoint["hidden"]).to(device)
    model.load_state_dict(checkpoint["policy"], strict=True)
    if not all(torch.isfinite(tensor).all() for tensor in model.state_dict().values()) or not (model.obs_var >= 0).all():
        raise ValueError("invalid repeat checkpoint weights or normalization")
    return model, checkpoint


def export_checkpoint(checkpoint_path, output, *, extra=None):
    model, checkpoint = load_checkpoint(checkpoint_path)
    def packed(tensor):
        return base64.b64encode(tensor.detach().cpu().numpy().astype("<f4").tobytes()).decode("ascii")
    layers = []
    for index in (0, 2, 4):
        layer = model.actor[index]
        layers.append({"rows": layer.out_features, "cols": layer.in_features, "w": packed(layer.weight), "b": packed(layer.bias)})
    doc = {"format": 1, "obsDim": 176, "histFrames": 1, "tickMs": 8, "actionMode": "factorized",
           "mean": packed(model.obs_mean), "scale": packed(model.obs_var.sqrt() + 1e-6), "layers": layers,
           "trainedSteps": checkpoint["trainedSteps"], "repeatCounts": checkpoint["repeatCounts"], "finishDriftGuard": False}
    doc.update(metadata())
    for key, value in (extra or {}).items():
        if key in doc and value != doc[key]:
            raise ValueError(f"export metadata cannot change repeat-v2 {key}")
        doc[key] = value
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(doc, ensure_ascii=False), "utf-8")
    return doc


def ordinary_keys_torch(env, choices):
    """Tensor equivalent of live/repeat-policy.ts::ordinaryKeysV8."""
    n, f = env.live_device.n_pack, env.live_device.f_pack
    obs, held = env.obs_buf, env.held_keys.bool()
    steer, raw_accel, drift, boost, raw_exceed = choices[:, :5].unbind(-1)
    ps, b44, b50, speed = n[35].double(), n[33].double(), n[34].double(), n[57].double()
    nit, gauge, rem, slip = obs[:, 12].double(), obs[:, 11].double(), obs[:, 13].double(), obs[:, 10].double().abs()
    has_nit, two_nit, drifting = nit >= 0.49, nit >= 0.99, obs[:, 7] > 0.5
    fin, fin_m = obs[:, 80].double(), obs[:, 81].double()
    cancel = ((ps != 3) & (ps != 4) & (ps != 10)) | (rem <= 0.065) | ((rem <= 0.16) & has_nit) | (
        ~drifting & (slip <= 0.78) & (rem <= 0.72) & (two_nit | (has_nit & (gauge >= 0.45)))) | (
        (rem <= 0.42) & two_nit & (gauge >= 0.65)) | ((fin > 0.5) & (fin_m < 0.26) & has_nit & (rem <= 0.45))
    pulse = ((obs[:, 26] > 0.5) & ((ps == 0) | (ps == 1))) | (
        (b50 > 0) & cancel & (~drifting | (slip <= 0.88)) & ~((boost == 1) & has_nit & (ps == 0))) | (
        (ps == 2) & (b44 <= 0.08) & (b50 > 0)) | ((ps == 2) & (b44 <= 0.14) & (boost == 1) & has_nit)
    accel = torch.where((raw_accel == 2) | ((raw_accel == 0) & ~pulse), 1, raw_accel)
    exceed = (raw_exceed == 1) & (((speed < 200) & (slip <= 1.02)) | (
        (slip <= 1.02) & ((ps == 2) | (ps == 3) | (ps == 4) | (ps == 10))) | ((fin > 0.5) & (fin_m < 0.18)))
    after_up = torch.where((b50 > 0) & ~torch.full_like(held[:, 0], env.grip_mode), 2,
                           torch.where((ps >= 13) & (ps <= 16), ps, torch.where(env.steps * env.tick_ms <= 100, 1, 0)))
    ps_boost = torch.where((accel == 0) & held[:, 0], after_up, ps)
    slot = env.speed_slots[:, 0]
    ready = ((ps_boost == 0) | (ps_boost == 18)) & ~env.slot_dis[:, 0].bool() & ((slot == 6) | ((slot == 14) & env.team_booster))
    dual = ((ps_boost == 3) | (ps_boost == 4)) & (n[38] == 8) & env.dual_enabled & (not env.dual_auto)
    pulses = torch.stack((accel == 0, (boost == 1) & held[:, 5] & (not env.item_mode) & (ready | dual),
                          exceed & held[:, 6] & ~f[6].bool() & ~f[12].bool() & (env.inst_gauge_len > 0) & (n[7] >= env.inst_min_usable)), -1)
    wanted = torch.stack((torch.ones_like(exceed), torch.zeros_like(exceed), (steer == 1) | (steer == 3),
                          (steer == 2) | (steer == 3), drift == 1, boost == 1, exceed), -1)
    return wanted, pulses


def step_policy(env, model, *, deterministic=True):
    if env.options.repeat != 1 or env.tick_ms != 8 or env.obs_dim != 176:
        raise ValueError("repeat-v2 GPU execution requires repeat=1, tickMs=8, obsDim=176")
    if env.auto_reset:
        raise ValueError("repeat-v2 rollout currently requires explicit episode reset")
    with torch.no_grad():
        choices = model.act(env.obs_buf, deterministic=deterministic)
        wanted, pulses = ordinary_keys_torch(env, choices)
        events, lengths = ordered_events_torch(env.held_keys, wanted, pulses, choices[:, 5])
        result = env.step_ordered_events(events, lengths)
    return result, choices, events, lengths


def train(args):
    if not torch.cuda.is_available():
        raise RuntimeError("repeat distillation runs on a cloud CUDA runtime")
    torch.manual_seed(getattr(args, "seed", 0))
    dataset = RepeatDataset(args.dataset)
    if sum(dataset.repeat_counts[1:]) == 0:
        raise ValueError("training input has no actual repeat events")
    model = RepeatPolicy(args.hidden).cuda()
    optimizer = torch.optim.Adam(model.parameters(), lr=args.lr)
    completed = 0
    if args.resume:
        model, previous = load_checkpoint(args.resume, "cuda")
        optimizer = torch.optim.Adam(model.parameters(), lr=args.lr)
        optimizer.load_state_dict(previous["optimizer"])
        completed = int(previous["trainedSteps"])
    else:
        valid_obs = torch.as_tensor(dataset.obs[dataset.valid_indices], device="cuda")
        model.obs_mean.copy_(valid_obs.mean(0))
        model.obs_var.copy_(valid_obs.var(0, unbiased=False).clamp_min(1e-6))
    model.train()
    for step in range(args.steps):
        obs, targets = dataset.sample(args.batch, "cuda")
        loss = supervised_loss(model(obs), targets)
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        if step == 0:
            head_gradients = [float(g.norm()) for g in model.actor[4].weight.grad.split(HEADS, 0)]
            if not all(np.isfinite(head_gradients)) or not all(g > 0 for g in head_gradients):
                raise RuntimeError("all six heads must receive a finite nonzero training gradient")
            print(json.dumps({"headGradientNorms": head_gradients}), flush=True)
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimizer.step()
        if step == 0 or (step + 1) % 100 == 0:
            print(json.dumps({"step": completed + step + 1, "loss": float(loss.detach())}), flush=True)
    save_checkpoint(args.output, model, optimizer, steps=completed + args.steps,
                    dataset_summary=dataset.summary, repeat_counts=dataset.repeat_counts)
    return {"trainedSteps": completed + args.steps, "repeatCounts": dataset.repeat_counts,
            "headGradientNorms": head_gradients, "finalLoss": float(loss.detach())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    tr = commands.add_parser("train")
    tr.add_argument("dataset"); tr.add_argument("output"); tr.add_argument("--resume")
    tr.add_argument("--steps", type=int, default=1000); tr.add_argument("--batch", type=int, default=256)
    tr.add_argument("--hidden", type=int, default=256); tr.add_argument("--lr", type=float, default=3e-4)
    tr.add_argument("--seed", type=int, default=0)
    ex = commands.add_parser("export")
    ex.add_argument("checkpoint"); ex.add_argument("output"); ex.add_argument("--metadata", required=True)
    args = parser.parse_args()
    if args.command == "train":
        if args.steps < 1 or args.batch < 1 or args.lr <= 0:
            parser.error("steps/batch/lr must be positive")
        train(args)
    else:
        export_checkpoint(args.checkpoint, args.output, extra=json.loads(Path(args.metadata).read_text("utf-8")))


if __name__ == "__main__":
    main()
