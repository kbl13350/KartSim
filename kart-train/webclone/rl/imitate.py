"""模仿学习（实验）：用玩家示范训练一个起步网络。在 webclone\\rl 里运行。

  python imitate.py 示范… [--repeat N] [--epochs N] [--out 文件夹] [--no-race]

示范：玩家示范库里的文件名（面板“示范复盘”页列出的，webclone/local/demos），或者一份指法 JSON 的路径。可以给多份、
不同地图的也行。每份示范先在训练环境里照原样重放一遍，取得每一拍网络会看到的 82 个输入；网络再学“看到这些输入时，
玩家按了什么”（行为克隆）。得到的 PT 文件在面板“导入模型 · PT”里导入后，可以当作这张图的起点接着练，也可以在
“进阶 → 从哪个模型接着练 → 其他赛道的模型”里当作新图的起点。

--repeat   这个网络以后按什么操作频率训练（1=62.5Hz，2=31.25Hz 默认）：重放始终逐拍进行，样本按这个频率抽取。
--epochs   学几遍（默认 40）。
--out      PT 写到哪里（默认当前文件夹）。
--no-race  学完不让它自己跑一场计时。

这是实验功能：只学了“照着按”，没学过出错以后怎么救；一两份示范训练出的网络通常跑不完全程，它的用处是给后面的
强化学习一个会漂移、会用气的起点。评价网络（critic）没有预训练，接着练的头几轮成绩会先掉一些。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

import demos
import fingering
import frequency
import race_options
from action_space import HEADS, decode_action

HERE = Path(__file__).resolve().parent
KEYS = ("up", "down", "left", "right", "drift", "boost", "exceed")
EDGE_KEY = {0: "left", 1: "right", 2: "up", 3: "down", 4: "drift", 5: "boost", 8: "exceed"}
OBS_GAUGE, OBS_NITRO = 11, 12  # bench/kartrl.ts observe(): min(boostGauge, 1.5), nitro / 2
SAME_GAUGE, PATIENCE = 0.05, 4  # the replay left the demonstration: the gauge differs this much for this many ticks


def action_of(keys) -> int:
    """The trainer's action id for a set of held keys (live-trajectory.ts actionOf, action_space.encode_actions)."""
    accel = 1 if keys["up"] else 2 if keys["down"] else 0
    rest = (int(keys["drift"]), int(keys["boost"]), int(keys["exceed"]))
    if keys["left"] and keys["right"]:
        return 72 + accel + 3 * rest[0] + 6 * rest[1] + 12 * rest[2]
    return (1 if keys["left"] else 2 if keys["right"] else 0) + 3 * accel + 9 * rest[0] + 18 * rest[1] + 36 * rest[2]


def actions_of(data) -> list[int]:
    """The action id of every tick of a 指法 file: the keys held during the tick, after that tick's key events."""
    held, found = dict.fromkeys(KEYS, False), []
    for tick in data["ticks"]:
        for edge in tick.get("edges") or ():
            key = EDGE_KEY.get(edge.get("action")) if isinstance(edge, dict) else None
            if key:
                held[key] = bool(edge.get("down"))
        found.append(action_of(held))
    return found


def read_demo(name):
    """A demonstration by its library name or by a path; ValueError says why a file cannot be learned from."""
    path = Path(name)
    if path.is_file():
        try:
            data = json.loads(path.read_text("utf-8-sig"))
        except (OSError, ValueError) as error:
            raise ValueError(f"{name} 读不出来：{error}") from None
        reason = demos.problem(data)
        if reason:
            raise ValueError(f"{name}：{reason}")
    else:
        data = demos.load(name)
    if fingering.tick_ms(data) != 16:
        raise ValueError(f"{name} 是 {fingering.tick_ms(data)} 毫秒帧的指法；训练环境每拍 16 毫秒，重放不了。")
    return data


def race_of(data):
    """(track, kart, laps, the race setting train.py takes) of a demonstration."""
    info = demos.summary(data)
    race = data["race"]
    mode = race.get("mode") or ("个人" if info["personalNitro"] is not False else "组队")
    setting = race_options.normalize(mode, race.get("speedVersion") or race_options.DEFAULT_VERSION,
                                     race.get("speedTier") or race_options.DEFAULT_TIER, race.get("build") or "")
    return info["track"], info["kart"], int(info["laps"]), setting


def samples(obs, actions, states, repeat):
    """(inputs, the five head choices) of one replayed demonstration, one row per decision at `repeat` ticks.

    obs[k] is what the network sees before tick k, states[k] the demonstration's kart after tick k. The rows stop
    where the replay stopped being the demonstration: the gauge the environment shows and the one the file recorded
    part for PATIENCE ticks running (a key event the seven keys do not carry, another dual-booster rule, another
    version of the physics)."""
    kept, apart = len(obs), 0
    for k in range(1, len(obs)):
        same = abs(float(obs[k][OBS_GAUGE]) - min(float(states[k - 1][6]), 1.5)) <= SAME_GAUGE \
            and abs(float(obs[k][OBS_NITRO]) * 2 - float(states[k - 1][7])) < 0.5
        apart = 0 if same else apart + 1
        if apart >= PATIENCE:
            kept = k - PATIENCE + 1
            break
    picked = range(0, kept, repeat)
    return (np.asarray([obs[k] for k in picked], dtype=np.float32).reshape(-1, len(obs[0]) if len(obs) else 82),
            np.asarray([decode_action(actions[k]) for k in picked], dtype=np.int64).reshape(-1, len(HEADS)), kept)


def replay(data, say=print):
    """Drives the training environment with a demonstration's keys, tick by tick.

    Returns (the inputs before every tick, the action of every tick, outcome, seconds). The environment is the one
    every training uses, from the official start, at one decision per physics tick."""
    import train

    track_id, kart, laps, setting = race_of(data)
    track, _ = train.prepare(track_id)
    actions = actions_of(data)
    # finish_drift_guard off: the environment must not take a drift away that the player made near the finish
    env = train.VecEnv([train.Worker(track, 1, 999, "eval", 1, int(300 / train.TICK_S), 1, laps, kart=kart,
                                     steer_choices=HEADS[0], finish_aware=True, finish_drift_guard=False, race=setting,
                                     physics_version=fingering.physics_version(data))])
    try:
        obs, seen, outcome, seconds = env.reset(), [], "running", 0.0
        for action in actions:
            seen.append(obs[0].copy())
            obs, _, tail = env.step(np.asarray([action], dtype=np.uint8))
            if tail[0, 1] != 0:
                outcome = train.OUTCOMES[int(tail[0, 2])]
                seconds = float(tail[0, 5]) / 1000 if outcome == "finished" else len(seen) * train.TICK_S
                break
    finally:
        env.close()
    return seen, actions, outcome, seconds


def fit(inputs, choices, epochs=40, seed=1, say=print):
    """A policy network that presses what the demonstrations pressed: (policy, {head: share right on held-out rows})."""
    import torch
    from train import Policy

    torch.manual_seed(seed)
    policy = Policy(inputs.shape[1], heads=HEADS)
    x, y = torch.from_numpy(inputs), torch.from_numpy(choices)
    policy.update_norm(x)
    # Every tenth row is kept aside: how often the network presses the same as the player on rows it never saw.
    held = torch.arange(len(x)) % 10 == 9
    train_x, train_y, test_x, test_y = x[~held], y[~held], x[held], y[held]
    optimiser = torch.optim.Adam(policy.actor.parameters(), lr=1e-3)
    batch = min(1024, max(64, len(train_x) // 8))
    for epoch in range(epochs):
        order = torch.randperm(len(train_x))
        total = 0.0
        for start in range(0, len(order), batch):
            rows = order[start:start + batch]
            logits = policy.actor(policy.norm(train_x[rows])).split(HEADS, dim=-1)
            loss = sum(torch.nn.functional.cross_entropy(part, train_y[rows, head]) for head, part in enumerate(logits))
            optimiser.zero_grad()
            loss.backward()
            optimiser.step()
            total += float(loss) * len(rows)
        if epoch in (0, epochs - 1) or (epoch + 1) % 10 == 0:
            say(f"  第 {epoch + 1}/{epochs} 遍：误差 {total / max(1, len(train_x)):.3f}")
    with torch.no_grad():
        picks = [part.argmax(-1) for part in policy.actor(policy.norm(test_x)).split(HEADS, dim=-1)] if len(test_x) else []
    names = ("转向", "油门", "漂移", "氮气", "超越")
    return policy, {name: (float((picks[head] == test_y[:, head]).float().mean()) if len(test_x) else None)
                    for head, name in enumerate(names)}


def checkpoint(policy, home, repeat, sources):
    """The network as a file train.py --init and the panel's 导入模型 read: the home track and kart are the first
    demonstration's, the counters start at zero."""
    import torch
    import train

    track, kart, _, setting = home
    args = {"map": track, "kart": kart, "repeat": repeat, "rules": train.RULES, "finish_aware": True,
            "steer_choices": HEADS[0], **dict(zip(("mode", "speed_version", "speed_tier", "kart_build"), setting))}
    return {"policy": {key: value.cpu() for key, value in policy.state_dict().items()},
            "optim": torch.optim.Adam(policy.parameters(), lr=3e-4, eps=1e-5).state_dict(),
            "state": {"steps": 0, "rounds": 0, "best": None, "farthest_m": 0.0, "ret_var": 1.0, "ret_count": 1e-4},
            "args": args, "heads": list(HEADS), "imitation": {"sources": sources}}


def file_name(home, repeat, seconds=None):
    """The name the panel's 导入模型 accepts: 赛道-k车型[-模式/速度标记][-rptN]-best-秒数.pt."""
    track, kart, _, setting = home
    rhythm = "" if repeat == frequency.DEFAULT_REPEAT else f"-rpt{repeat}"
    return f"{track}-k{kart}{race_options.tag(*setting)}{rhythm}-best-{f'{seconds:.3f}' if seconds else 'unknown'}.pt"


def timed_race(policy, home, repeat):
    """The network drives one race by itself, from the official start: (outcome, seconds, metres)."""
    import torch
    import train

    track_id, kart, laps, setting = home
    track, _ = train.prepare(track_id)
    env = train.VecEnv([train.Worker(track, 1, 999, "eval", repeat, int(300 / (repeat * train.TICK_S)), 1, laps, kart=kart,
                                     steer_choices=HEADS[0], finish_aware=True, finish_drift_guard=False, race=setting)])
    try:
        outcome, seconds, metres, _ = train.drive_race(policy, env, torch.device("cpu"), True, repeat)
    finally:
        env.close()
    return outcome, seconds, metres


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    options = {"--repeat": str(frequency.DEFAULT_REPEAT), "--epochs": "40", "--out": "."}
    race_after, names, words = "--no-race" not in argv, [], iter(word for word in argv if word != "--no-race")
    for word in words:
        if word in options:
            options[word] = next(words, "")
        elif word.startswith("--"):
            raise SystemExit(__doc__)
        else:
            names.append(word)
    try:
        repeat, epochs = int(options["--repeat"]), int(options["--epochs"])
    except ValueError:
        raise SystemExit("--repeat 和 --epochs 后面要给整数。") from None
    if not names or not frequency.valid(repeat) or not 1 <= epochs <= 1000:
        raise SystemExit(__doc__)
    out = Path(options["--out"])
    inputs, choices, sources, home = [], [], [], None
    for name in names:
        try:
            data = read_demo(name)
        except ValueError as error:
            raise SystemExit(str(error)) from None
        home = home or race_of(data)
        print(f"重放 {name}（{demos.summary(data)['trackName']}，{demos.summary(data)['seconds']:.3f} 秒）…", flush=True)
        seen, actions, outcome, seconds = replay(data)
        rows_x, rows_y, kept = samples(seen, actions, [tick["state"] for tick in data["ticks"]], repeat)
        faithful = kept == len(seen) and outcome == "finished"
        print(f"  环境里{'跑完了，用时 ' + format(seconds, '.3f') + ' 秒' if outcome == 'finished' else '没有跑完（' + outcome + '）'}；"
              f"前 {kept} 拍和示范一致{'（整场）' if faithful else '，之后的不用'}，得到 {len(rows_x)} 个样本。", flush=True)
        if not faithful:
            print("  重放和示范不完全一样：示范里可能有七个驾驶键以外的操作（重置、换道具）、同一拍内按下又松开的键，"
                  "或者录制时的车辆设置和训练环境不同。", flush=True)
        if len(rows_x):
            inputs.append(rows_x)
            choices.append(rows_y)
            sources.append({"file": Path(name).name, "track": race_of(data)[0], "kart": race_of(data)[1],
                            "seconds": demos.summary(data)["seconds"], "ticks": kept, "samples": len(rows_x)})
    if not inputs or sum(len(rows) for rows in inputs) < 200:
        raise SystemExit("可用的样本不到 200 个，学不了。")
    x, y = np.concatenate(inputs), np.concatenate(choices)
    print(f"学习：{len(x)} 个样本，{epochs} 遍，操作频率 {frequency.label(repeat)}。", flush=True)
    policy, right = fit(x, y, epochs)
    print("  没见过的样本上和玩家按得一样的比例：" + "，".join(f"{name} {share:.0%}" for name, share in right.items() if share is not None),
          flush=True)
    seconds = None
    if race_after:
        outcome, taken, metres = timed_race(policy, home, repeat)
        seconds = taken if outcome == "finished" else None
        print(f"  它自己从正式起点跑一场：{'跑完了，' + format(taken, '.3f') + ' 秒' if outcome == 'finished' else f'没有跑完（{outcome}），开了 {metres:.0f} 米'}。",
              flush=True)
    import torch
    out.mkdir(parents=True, exist_ok=True)
    target = out / file_name(home, repeat, seconds)
    torch.save(checkpoint(policy, home, repeat, sources), target)
    print(f"RESULT 已写出 {target}。在面板“导入模型 · PT”里导入它，就能当起点接着练；"
          "练别的图时在“进阶 → 从哪个模型接着练 → 其他赛道的模型”里选它。")


if __name__ == "__main__":
    main()
