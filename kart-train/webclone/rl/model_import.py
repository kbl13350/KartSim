"""Local checkpoint library, separate from the running hub's job database."""
import hashlib
import io
import json
import math
import re
import shutil
import tempfile
import time
from pathlib import Path

import frequency
import race_options

MAX_BYTES = 64 * 1024 * 1024
FILENAME = re.compile(
    rf"(?P<track>[A-Za-z0-9_]+)-k(?P<kart>\d+)(?P<race>(?:-{race_options.TAG_PATTERN})*)(?:-rpt(?P<repeat>\d+))?"
    r"-(?P<which>best|last)-(?P<score>\d+\.\d{3}|unknown|unfinished)\.pt", re.I)


def imported_jobs(state, runs):
    result = {}
    for path in (state / "imported-models").glob("*.json"):
        try:
            job = json.loads(path.read_text("utf-8"))
            if re.fullmatch(r"import-[a-f0-9]{24}", path.stem) and job["status"] == "imported" \
                    and (runs / path.stem / f"{job['imported']['which']}.pt").is_file():
                result[path.stem] = job
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return result


def import_model(filename, payload, state, runs, tracks, kart_ids):
    match = FILENAME.fullmatch(filename)
    if not match:
        raise ValueError("文件名应为 赛道-k车型[-模式/速度标记][-rptN]-best或last-秒数.pt，"
                         "例如 village_R01-k1587-best-95.621.pt、"
                         "village_R01-k1587-team-cn-s3-rpt4-best-95.621.pt。")
    if not payload or len(payload) > MAX_BYTES:
        raise ValueError("PT 文件为空或超过 64 MB。")
    track = next((row["track"] for row in tracks if row["track"].lower() == match["track"].lower()), None)
    kart, which = int(match["kart"]), match["which"].lower()
    race = race_options.from_markers(race_options.split_markers(match["race"] or ""))
    if track is None or kart not in kart_ids:
        raise ValueError("文件名中的赛道或车型不可训练，请检查编号。")
    # Never use the trainer's unrestricted pickle loader on an uploaded file.
    import numpy as np
    import torch
    from action_space import checkpoint_heads
    from train import Policy
    try:
        # Training statistics can contain NumPy scalars. Support the numeric
        # constructors used by NumPy 1/2 without enabling arbitrary pickle code.
        numpy_core = np._core if hasattr(np, "_core") else np.core
        allowed = [(numpy_core.multiarray.scalar, "numpy._core.multiarray.scalar"),
                   (numpy_core.multiarray.scalar, "numpy.core.multiarray.scalar"), np.dtype]
        allowed.extend(type(np.dtype(kind)) for kind in ("float32", "float64", "int32", "int64", "uint32", "uint64", "bool"))
        with torch.serialization.safe_globals(allowed):
            checkpoint = torch.load(io.BytesIO(payload), map_location="cpu", weights_only=True)
        args = checkpoint["args"]
        if not isinstance(args, dict) or not isinstance(args.get("map"), str) \
                or args["map"].lower() != track.lower() or int(args.get("kart", 0)) != kart:
            raise ValueError("PT 内部的赛道或车型与文件名不一致。")
        repeat = int(args.get("repeat", frequency.DEFAULT_REPEAT))
        if not frequency.valid(repeat):
            raise ValueError("PT 内部的操作频率超出支持范围。")
        saved_race = race_options.normalize(args.get("mode"), args.get("speed_version"), args.get("speed_tier"),
                                            args.get("kart_build"))
        if saved_race != race:
            raise ValueError("文件名中的模式、速度或改装标记和 PT 内部记录不一致。")
        marked = match["repeat"]
        if marked is None:
            if repeat != frequency.DEFAULT_REPEAT:
                raise ValueError(f"非默认操作频率要在文件名标出：-rpt{repeat}")
        elif int(marked) != repeat:
            raise ValueError("文件名中的 repeat 和 PT 内部记录不一致。")
        heads = checkpoint_heads(checkpoint)
        obs_dim_in = checkpoint["policy"]["obs_mean"].shape[0] if checkpoint["policy"]["obs_mean"].ndim == 1 else -1
        if obs_dim_in not in (82, 160):
            raise ValueError("只支持 82 或 160 输入的模型，旧版观测结构不能继续训练。")
        policy = Policy(obs_dim_in, heads=heads)
        policy.load_state_dict(checkpoint["policy"], strict=True)
        if any(not torch.isfinite(value).all().item() for value in policy.state_dict().values()):
            raise ValueError("模型包含无效数值。")
    except ValueError:
        raise
    except Exception as error:
        raise ValueError("PT 文件无效、结构不兼容，或包含不支持的序列化对象。") from error
    score = match["score"].lower()
    seconds = float(score) if score not in ("unknown", "unfinished") else None
    if seconds is not None and (not math.isfinite(seconds) or seconds <= 0):
        raise ValueError("文件名中的用时必须大于零。")
    digest = hashlib.sha256(payload).hexdigest()
    name = "import-" + hashlib.sha256(
        f"{track}:{kart}:{which}:{score}:{race}:{digest}".encode()).hexdigest()[:24]
    library = state / "imported-models"
    library.mkdir(parents=True, exist_ok=True)
    runs.mkdir(parents=True, exist_ok=True)
    metadata = library / f"{name}.json"
    if metadata.is_file() and (runs / name / f"{which}.pt").is_file():
        return {"ok": True, "name": name, "track": track, "kart": kart, "start": name + (":last" if which == "last" else ""),
                **race_options.fields(race),
                "text": "这个模型已经导入，已定位到对应赛道和车型。"}
    train_args = ["--map", track, "--kart", str(kart), "--hours", "0", "--rules", str(args.get("rules", 1)),
                  *race_options.cli_args(*race)]
    if repeat != frequency.DEFAULT_REPEAT:
        train_args += ["--repeat", str(repeat)]
    job = {"worker": "本地导入", "status": "imported", "submitted": time.time(), "args": train_args,
           "imported": {"filename": filename, "which": which, "seconds": seconds, "sha256": digest,
                        "repeat": repeat, **race_options.fields(race)}}
    # Publish metadata last, so incomplete uploads can never appear as selectable sources.
    with tempfile.TemporaryDirectory(prefix="model-import-", dir=runs) as scratch:
        staged = Path(scratch) / f"{which}.pt"
        staged.write_bytes(payload)
        folder = runs / name
        folder.mkdir(exist_ok=True)
        staged.replace(folder / staged.name)
        staged_meta = Path(scratch) / "metadata.json"
        staged_meta.write_text(json.dumps(job, ensure_ascii=False), "utf-8")
        shutil.move(str(staged_meta), str(metadata))
    return {"ok": True, "name": name, "track": track, "kart": kart, "start": name + (":last" if which == "last" else ""),
            **race_options.fields(race),
            "text": f"已导入 {filename}，可在“从哪个模型接着练”中选择。文件名用时仅作标注，续练后重新计成绩。"}
