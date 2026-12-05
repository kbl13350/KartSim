"""Write the driver network of a run (best.pt / last.pt) as JSON, so that webclone/bench/corner-lab.ts can drive with it
inside the simulator process (no Python in the loop: the lab replays and varies thousands of races).

  python -u export_policy.py <run dir or .pt file> <out.json>

The file holds the actor only (two tanh layers and the five action heads) and the observation normalisation.
The lab picks the most likely choice of every head, as the timed race of train.py does.
"""
import json
import sys
from pathlib import Path

import torch

from action_space import checkpoint_heads


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    source, target = Path(sys.argv[1]), Path(sys.argv[2])
    if source.is_dir():
        source = source / "best.pt"
    ckpt = torch.load(source, map_location="cpu", weights_only=False)
    weights = ckpt["policy"]
    layers = [{"weight": weights[f"actor.{i}.weight"].tolist(), "bias": weights[f"actor.{i}.bias"].tolist()} for i in (0, 2, 4)]
    args = ckpt.get("args", {})
    state = ckpt.get("state", {})
    out = {
        "source": str(source), "heads": checkpoint_heads(ckpt),
        "map": args.get("map"), "laps": args.get("laps"), "repeat": args.get("repeat"), "kart": args.get("kart", 0),
        "best": state.get("best"), "decisions": state.get("steps"),
        "obsMean": weights["obs_mean"].tolist(), "obsVar": weights["obs_var"].tolist(), "layers": layers,
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(out), encoding="utf-8")
    print(f"{source} -> {target}: map={out['map']} laps={out['laps']} kart={out['kart']} best={out['best']} "
          f"layers={[len(layer['bias']) for layer in layers]}", flush=True)


if __name__ == "__main__":
    main()
