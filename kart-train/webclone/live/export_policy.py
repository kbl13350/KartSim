"""Turn a trained model (best.pt of webclone/rl/train.py) into the file the AI page reads.

  python export_policy.py MODEL.pt OUT.json --track village_R01 --name "城镇 高速公路" --laps 2 --seconds 104.240 --source r01p2g0c-190

The page needs no torch: the file holds the driver network as plain numbers (32-bit floats, base64) and what the
race it was timed in looked like. Only the driving half of the model is written (the actor and the observation
normaliser); live-policy.ts does the same arithmetic as Policy.act(deterministic=True) in train.py.
"""
import argparse
import base64
import json
import sys
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rl"))
from action_space import checkpoint_heads  # noqa: E402


def packed(tensor):
    return base64.b64encode(tensor.detach().cpu().numpy().astype("<f4").tobytes()).decode("ascii")


def export(model, out, track, name, laps, seconds, source, extra=None):
    ckpt = torch.load(model, map_location="cpu", weights_only=False)
    if ckpt.get("actionSchema") is not None:
        from repeat_distill import export_checkpoint
        return export_checkpoint(model, out, extra={"track": track, "name": name, "laps": int(laps),
            "seconds": round(float(seconds), 3), "source": source, **(extra or {})})
    heads = checkpoint_heads(ckpt)
    state = ckpt["policy"]
    layers = []
    for index in (0, 2, 4):  # Linear, Tanh, Linear, Tanh, Linear
        weight, bias = state[f"actor.{index}.weight"], state[f"actor.{index}.bias"]
        layers.append({"rows": weight.shape[0], "cols": weight.shape[1], "w": packed(weight), "b": packed(bias)})
    obs_dim = layers[0]["cols"]
    if layers[-1]["rows"] != sum(heads) or state["obs_mean"].shape[0] != obs_dim:
        raise SystemExit(f"{model} is not a driver this page understands (outputs {layers[-1]['rows']}, inputs {obs_dim})")
    # the same expression as Policy.norm(), evaluated in 32-bit like the trainer does
    scale = state["obs_var"].sqrt() + 1e-6
    tick_ms = int(ckpt.get("args", {}).get("tick_ms", 16))
    file = {"format": 1, "track": track, "name": name, "laps": int(laps), "seconds": round(float(seconds), 3),
            "source": source, "repeat": int(ckpt.get("args", {}).get("repeat", 2)), "tickMs": tick_ms, "obsDim": obs_dim,
            "heads": heads, "mean": packed(state["obs_mean"]), "scale": packed(scale), "layers": layers}
    file.update(extra or {})
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(file), "utf-8")
    return file


def reference(model, obs):
    """What the trainer's own code does with these observations: [[steer, accel, drift, booster, exceed], ...]."""
    ckpt = torch.load(model, map_location="cpu", weights_only=False)
    if ckpt.get("actionSchema") is not None:
        from repeat_distill import load_checkpoint
        policy, _ = load_checkpoint(model)
        with torch.no_grad():
            return policy.act(torch.as_tensor(np.asarray(obs, dtype=np.float32))).tolist()
    state = ckpt["policy"]
    x = torch.from_numpy(np.asarray(obs, dtype=np.float32))
    x = ((x - state["obs_mean"]) / (state["obs_var"].sqrt() + 1e-6)).clamp(-8, 8)
    for index in (0, 2, 4):
        x = x @ state[f"actor.{index}.weight"].T + state[f"actor.{index}.bias"]
        if index != 4:
            x = torch.tanh(x)
    return torch.stack([torch.softmax(part, -1).argmax(-1) for part in x.split(checkpoint_heads(ckpt), dim=-1)], -1).tolist()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("out")
    ap.add_argument("--track", required=True)
    ap.add_argument("--name", default="")
    ap.add_argument("--laps", type=int, required=True)
    ap.add_argument("--seconds", type=float, required=True, help="the time of this model's deterministic race in training")
    ap.add_argument("--source", default="", help="the training job the model came from")
    args = ap.parse_args()
    file = export(args.model, args.out, args.track, args.name or args.track, args.laps, args.seconds, args.source)
    print(f"RESULT wrote {args.out}: {file['track']} {file['seconds']:.3f} s, {file['obsDim']} inputs, "
          f"{'-'.join(str(layer['rows']) for layer in file['layers'])}, decides every {file['repeat']} ticks")


if __name__ == "__main__":
    main()
