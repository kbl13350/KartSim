"""Read a task's ancestry and recorded parameters without guessing historical defaults."""
import json
import re

import newmap


# Labels only: values always come from that task's saved configuration or dispatch arguments.
HIDDEN = {"shortcut_reward", "shortcut_penalty", "shortcut_practice", "shortcut_walls", "equal_branch_progress"}
PARAMETERS = [
    (flag[2:].replace("-", "_"), label) for flag, label, *_ in newmap.KNOBS
] + [(flag[2:].replace("-", "_"), label) for flag, label, *_ in newmap.SWITCHES] + [
    ("hours", "计划训练时长（小时）"), ("map", "地图"), ("kart", "车型编号"), ("laps", "圈数"),
    ("rules", "记录的规则版本"), ("borrow_kart", "借鉴车型编号"),
    ("workers", "环境进程数"), ("envs", "每进程环境数"), ("rollout", "每轮采样步数"),
    ("repeat", "每次决策的物理拍数"), ("episode_steps", "练习局最长决策数"),
    ("torch_threads", "训练计算线程"), ("inference_threads", "动作计算线程"),
    ("device", "计算设备设置"), ("steer_choices", "转向动作数"),
    ("gamma", "远期奖励折扣"), ("lam", "优势估计系数"), ("clip", "策略更新裁剪"),
    ("epochs", "每轮更新遍数"), ("minibatch", "更新批量大小"), ("eval_every", "计时赛间隔（轮）"),
    ("equal_branch_progress", "岔路进度等价（实验）"), ("resume", "继续同一任务"),
    ("profile_digest", "车辆资源配置摘要"),
]
PARAMETERS = [(key, label) for key, label in PARAMETERS if key not in HIDDEN]
PARAMETERS = list(dict(PARAMETERS).items())
SWITCHES = {"resume", "race", "flying_start", "equal_branch_progress"}
SAFE_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def argument_config(args):
    """Only explicitly supplied values; omitted flags must not become today's defaults."""
    result = {}
    i = 0
    while i < len(args):
        token = str(args[i])
        i += 1
        if not token.startswith("--"):
            continue
        flag, equal, value = token[2:].partition("=")
        key = flag.replace("-", "_")
        if not equal:
            if key in SWITCHES:
                result[key] = True
                continue
            if i == len(args) or str(args[i]).startswith("--"):
                continue
            value = str(args[i])
            i += 1
        try:
            result[key] = json.loads(value)
        except (ValueError, TypeError):
            result[key] = value
    return result


def recorded_config(name, job, runs):
    try:
        saved = json.loads((runs / name / "config.json").read_text("utf-8"))
        if not isinstance(saved, dict):
            raise ValueError("not an object")
        return saved, "config", None
    except FileNotFoundError:
        problem = "没有留存运行配置，只能展示派发时明确指定的参数。"
    except (OSError, ValueError):
        problem = "留存的运行配置无法读取，只能展示派发时明确指定的参数。"
    return argument_config(job.get("args", [])), "dispatch", problem


def parent_of(init, jobs):
    """Match recorded filenames exactly, including last-model exports and direct checkpoint paths."""
    parts = str(init or "").replace("\\", "/").split("/")
    filename = parts[-1]
    if len(parts) > 1 and filename in ("best.pt", "last.pt") and parts[-2] in jobs:
        return {"name": parts[-2], "which": filename[:-3]}
    stem = filename[:-3] if filename.endswith(".pt") else ""
    if stem in jobs:
        return {"name": stem, "which": "best"}
    if stem.endswith("-last") and stem[:-5] in jobs:
        return {"name": stem[:-5], "which": "last"}
    return None


def build(name, data, runs):
    jobs = data["jobs"]
    if not SAFE_NAME.fullmatch(name) or name in (".", "..") or name not in jobs:
        return None
    nodes, seen = [], set()
    while True:
        seen.add(name)
        job = jobs[name]
        config, source, warning = recorded_config(name, job, runs)
        init = config.get("init", argument_config(job.get("args", [])).get("init", ""))
        # A saved run configuration is authoritative; do not add today's defaults or mix it with dispatch options.
        parent = parent_of(init, jobs)
        nodes.append({"name": name, "parent": parent, "init": init, "config": config,
                      "configSource": source, "warning": warning,
                      "machine": job.get("worker"), "status": newmap.STATUS.get(job.get("status"), job.get("status")),
                      "started": job.get("started"), "submitted": job.get("submitted"),
                      "parameters": [{"key": key, "label": label, "known": key in config,
                                      "value": config.get(key)} for key, label in PARAMETERS]})
        if not parent:
            end = {"kind": "unknown" if init else "scratch", "model": init}
            # In a partial record, an absent --init only establishes the submitted start.
            if source == "dispatch" and "--resume" in job.get("args", []):
                end = {"kind": "unknown", "model": "同一任务的更早存档（未留存来源）"}
            break
        if parent["name"] in seen:
            end = {"kind": "cycle", "model": parent["name"]}
            break
        if not SAFE_NAME.fullmatch(parent["name"]) or parent["name"] in (".", ".."):
            end = {"kind": "unknown", "model": init}
            break
        name = parent["name"]

    for i, node in enumerate(nodes):
        parent_config = nodes[i + 1]["config"] if i + 1 < len(nodes) else None
        for param in node["parameters"]:
            key = param["key"]
            param["parentKnown"] = parent_config is not None and key in parent_config
            param["parentValue"] = parent_config.get(key) if parent_config is not None else None
            param["changed"] = param["known"] and param["parentKnown"] and param["value"] != param["parentValue"]
    return {"job": nodes[0]["name"], "nodes": nodes, "end": end}
