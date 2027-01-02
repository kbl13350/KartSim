"""PPO trainer for the headless KartSim race environment (webclone/bench/env-server.ts).

Train:   python -u train.py --map village_R01 --name r01 --hours 2
Resume:  python -u train.py --map village_R01 --name r01 --hours 2 --resume
Resume (last checkpoint, explicit): python -u train.py --map village_R01 --name r01 --hours 2 --resume --resume-last
Race:    python -u train.py --map village_R01 --name r01 --race            (times runs/r01/best.pt)
Stop:    create an empty file runs/<name>/STOP; the trainer saves and exits after the current round.

The map only needs to exist in the local resource mirror and pass the loader checks
(see webclone/bench/env-tracks.ts); no human driving data is used.
"""
import argparse
import copy
import csv
import ctypes
import hashlib
import json
import os
import platform
import shlex
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

import kart_build
import race_options
import native_engine
import virtual_walls
from action_space import HEADS, checkpoint_heads, encode_actions, policy_weights, observation_weights

HERE = Path(__file__).resolve().parent
# A packed copy (farm/pack) keeps the bundled env server, tracks and kart parameters next to this file
# and needs no game client sources.
PACKED = (HERE / "env-server.mjs").exists()
BENCH = HERE.parent / "bench"
CLIENT = HERE if PACKED else HERE.parent / "KartSim-src" / "client"
SOURCES = ["action-space.ts", "finish-context.ts", "kart-profile.ts", "kart-build.ts", "kartenv.ts", "kartrl.ts", "route-shortcuts.ts",
           "stationary-roads.ts", "rail-config.ts", "exceed-reward.ts", "ray-grid.ts", "reverse-guard.ts",
           "ksv.ts", "ksv-info.ts",
           "ksv-graft.ts", "ksv-reference.ts", "ksv-merge.ts", "env-server.ts", "rho-extract.ts", "track-info.ts",
           "obstacle-scene.ts", "weak-spots.ts", "race-telemetry.ts", "no-link.ts",
           "virtual-walls.mjs"]
TICK_S = 0.016
EVAL_WALL_SECONDS = 30
OUTCOMES = ["running", "finished", "fell", "stuck", "noProgress", "truncated"]
RULES = 6  # Native-axis wheel and lidar ray tests (#27).
SIM_MAGIC = b"KSIM"
SIM_HELLO = b"KSIMHELO"


def system_cpu_times():
    """Windows machine-wide idle/total CPU counters across all logical processors."""
    if os.name != "nt":
        return None
    idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        return None
    return idle.value, kernel.value + user.value


def run(cmd, cwd):
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode != 0:
        raise SystemExit(f"command failed: {' '.join(cmd)}\n{result.stdout}\n{result.stderr}")
    return result.stdout


def ensure_kart_profiles():
    """Export every usable kart from the game's resource owners; cache by source and resource revision."""
    digest = hashlib.sha256()
    files = [BENCH / "kart-profiles.ts", HERE.parent / "site" / "__p3553" / "resources",
             HERE.parent / "site" / "__p3553" / "archive-index"]
    for folder in ("resources", "physics", "codecs", "generated"):
        files += sorted(path for path in (CLIENT / "src" / folder).rglob("*")
                        if path.suffix in (".ts", ".js", ".json", ".csv") and ".test." not in path.name)
    for path in files:
        digest.update(str(path.relative_to(HERE.parent)).encode())
        digest.update(path.read_bytes())
    wanted = digest.hexdigest()
    output, stamp = CLIENT / "kart-profiles.json", CLIENT / "kart-profiles.sha256"
    if output.is_file() and stamp.is_file() and stamp.read_text("utf-8") == wanted:
        data = json.loads(output.read_text("utf-8"))
        if data.get("sourceDigest") != wanted:
            data["sourceDigest"] = wanted
            output.write_text(json.dumps(data, separators=(",", ":")), "utf-8")
        return
    print("从游戏资源读取所有车型的真实配置（首次需要一两分钟）…", flush=True)
    shutil.copyfile(BENCH / "kart-profiles.ts", CLIENT / "kart-profiles.ts")
    run(["node", "esbuild-bench.mjs", "kart-profiles.ts", "kart-profiles.mjs"], CLIENT)
    print(run(["node", "kart-profiles.mjs"], CLIENT).strip(), flush=True)
    data = json.loads(output.read_text("utf-8"))
    data["sourceDigest"] = wanted
    output.write_text(json.dumps(data, separators=(",", ":")), "utf-8")
    stamp.write_text(wanted, "utf-8")


def kart_profile_digest(kart):
    data = json.loads((CLIENT / "kart-profiles.json").read_text("utf-8"))
    if data.get("version") != 1:
        raise ValueError("车辆资源配置版本不正确，请重新打包训练环境")
    profile = data["profiles"].get(str(kart))
    if not profile:
        raise ValueError(f"车型 {kart} 没有完整的实车配置：{data['errors'].get(str(kart), '没有这个车型')}")
    # CSV/spec/parser changes may leave the BodyParam unchanged while changing the resolved physics.
    return hashlib.sha256(json.dumps({"profile": profile, "sources": data.get("sourceDigest")}, sort_keys=True).encode()).hexdigest()


def resume_configuration_error(previous, current):
    """Never carry a best time/optimizer state into a different kart, kart build or resource configuration."""
    # A checkpoint from before a field existed was made with that field's default.
    fields = {"map": None, "kart": 0, "kart_build": "", "rules": None, "profile_digest": None}
    if any(previous.get(key, default) != current.get(key, default) for key, default in fields.items()):
        return "车型、改装、地图或车辆资源配置已改变，不能沿用旧成绩续训；请用 --init 和新任务名接着练"
    return None


BASE_REPEAT = 2


def repeat_defaults(repeat):
    """Defaults tuned at 32 ms decisions (repeat 2), rescaled so they cover the same game time at `repeat`."""
    scale = repeat / BASE_REPEAT
    return {"gamma": 0.997 ** scale, "lam": 0.95 ** scale,
            "episode_steps": max(1, round(1000 / scale)), "rollout": max(1, round(256 / scale))}


def apply_repeat_defaults(args):
    """Fill every time-based option the command line left out from the decision rhythm."""
    for key, value in repeat_defaults(args.repeat).items():
        if getattr(args, key) is None:
            setattr(args, key, value)


def eval_wall_seconds(repeat):
    """Wall-clock budget of one timed race: a race takes one policy step per decision, so faster rhythms need longer."""
    return float(os.environ.get("KART_EVAL_SECONDS", EVAL_WALL_SECONDS)) * max(1.0, BASE_REPEAT / repeat)


def materially_regressed(outcome, seconds, best, tolerance):
    """Ignore small timing noise; treat unfinished evaluations as regressions once a best exists."""
    return outcome != "finished" or seconds > best + max(2.0, best * tolerance)


def record_farthest(state, progress, save):
    """Keep the checkpoint from the evaluation that drove furthest, not merely the newest one."""
    if progress <= state.get("farthest_m", 0.0):
        return False
    state["farthest_m"] = progress
    save()
    return True


def write_json_best_effort(path: Path, payload: dict, attempts: int = 8) -> bool:
    """Publish a small status file without letting a Windows sharing race stop training.

    The farm panel reads load-status.json while the trainer replaces it.  Windows
    refuses the replace when the reader has the target open without delete
    sharing, so retry briefly and treat the update as best effort.
    """
    temporary = path.with_name(f"{path.name}.{os.getpid()}.{time.time_ns()}.tmp")
    try:
        temporary.write_text(json.dumps(payload), encoding="utf-8")
        for attempt in range(attempts):
            try:
                temporary.replace(path)
                return True
            except OSError:
                if attempt + 1 == attempts:
                    return False
                time.sleep(0.01 * (attempt + 1))
    except OSError:
        return False
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
    return False


def prepare(map_id):
    """Copy the env sources next to the game client, bundle them, and unpack the track if needed.

    Returns the track file and what the game's own track table says about the map (<map>-track.json: name, laps).
    """
    base_id = virtual_walls.base_track(map_id)
    track, about = f"{base_id}-track.1s", CLIENT / f"{base_id}-track.json"
    if PACKED:
        if not (CLIENT / track).exists() or not about.exists():
            raise SystemExit(f"this packed copy has no track {base_id}; pack it again with that map")
        return track, json.loads(about.read_text("utf-8"))
    ensure_kart_profiles()
    try:
        kart_build.ensure_catalog(CLIENT, BENCH)  # what each kart's garage allows, for the panel and the check below
    except (OSError, RuntimeError) as error:
        print(f"WARNING {error}", flush=True)
    for name in SOURCES:
        src, dst = BENCH / name, CLIENT / name
        if not dst.exists() or src.read_bytes() != dst.read_bytes():
            shutil.copyfile(src, dst)
    race_format = HERE.parent / "race" / "race-format.mjs"
    if not (CLIENT / "race-format.mjs").exists() or (CLIENT / "race-format.mjs").read_bytes() != race_format.read_bytes():
        shutil.copyfile(race_format, CLIENT / "race-format.mjs")
    # bench/fidelity.py and live/live.py copy some of these sources here too, so "this call copied nothing" does not
    # mean the bundles are current: each is redone whenever it is older than one of the sources.
    newest = max([(CLIENT / name).stat().st_mtime for name in SOURCES] + [(CLIENT / "race-format.mjs").stat().st_mtime])
    for entry in ("env-server", "rho-extract", "ksv-info", "ksv-graft", "ksv-merge", "track-info"):
        out = CLIENT / f"{entry}.mjs"
        if not out.exists() or out.stat().st_mtime < newest:
            run(["node", "esbuild-bench.mjs", f"{entry}.ts", f"{entry}.mjs"], CLIENT)
    if not about.exists():
        # Exit code 1: the harness cannot drive this map as it is, and the RESULT line names what is in the way.
        check = subprocess.run(["node", "track-info.mjs", base_id, about.name], cwd=CLIENT, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        print(check.stdout.strip(), flush=True)
        if check.returncode != 0:
            about.unlink(missing_ok=True)
            raise SystemExit(f"{base_id} cannot be trained on as it is")
    if not (CLIENT / track).exists():
        print(run(["node", "rho-extract.mjs", base_id, "track.1s", track], CLIENT).strip(), flush=True)
    return track, json.loads(about.read_text("utf-8"))


class Worker:
    # "native" starts the C++ env server (kart-native) where the race allows it; set once from --engine.
    engine = "js"
    # The engines this process's workers really run on: a race the native engine cannot run falls back to JS.
    engines_used = set()

    def __init__(self, track, n, seed, mode, repeat, max_steps, official, laps, gauge_reward=0.0, flying=False, wall_penalty=0.4,
                 start_section=-1, kart=0, local_wall_penalty=0.0, local_section_start=-1, local_section_end=-1, env=None,
                 equal_branch_progress=False, wall_speed_penalty=0.0, steer_choices=3, finish_aware=False, finish_drift_guard=True,
                 mini_boost_reward=0.0, low_speed_exceed_reward=0.0, reverse_start=False, shortcut_reward=0.0,
                 shortcut_penalty=0.0, shortcut_practice=0.0, shortcut_walls=False,
                 race=race_options.DEFAULT, ksv_reference="", ksv_time_reward=0.0, ksv_route_reward=0.0,
                 virtual_wall_file="", remote=None, ksv_start=0.0, weak_start=0.0, no_link=False, physics_version=2):
        # kart=0 is the practice kart (original path); a positive itemId selects an ordinary kart from the CSV catalog.
        # Position 14 of the argv is read by env-server.ts as kartArg; 0/absent keeps byte-for-byte old behaviour.
        argv = [track, "practiceV1-param.xml", str(n), str(seed), mode,
                str(repeat), str(max_steps), str(official), str(laps), str(gauge_reward), str(int(flying)), str(wall_penalty),
                str(start_section), str(kart), str(local_wall_penalty), str(local_section_start), str(local_section_end),
                str(int(equal_branch_progress)), str(wall_speed_penalty), str(int(finish_aware)), str(int(finish_drift_guard)),
                str(mini_boost_reward), str(low_speed_exceed_reward), str(int(reverse_start)), str(shortcut_reward),
                str(shortcut_penalty), str(shortcut_practice), str(int(shortcut_walls)),
                str(race_options.booster(race[0])), str(race_options.speed(*race)), str(race[1]),
                ksv_reference, str(ksv_time_reward), str(ksv_route_reward)]
        fixed = len(argv)
        # The kart's garage build travels with the race; the stock kart adds nothing to the argv.
        build = race_options.build_of(race)
        if virtual_wall_file:
            # Packs keep the wall JSON next to train.py, which is also the env
            # server's cwd; a relative path survives --sim-for.  The development
            # checkout runs env-server in the client folder, so it needs the
            # absolute path instead.
            argv.append(Path(virtual_wall_file).name if PACKED else str(virtual_wall_file))
        elif build:
            argv.append("")
        if build:
            argv.append(build)
        if ksv_start > 0:
            # ksvStart follows the two optional slots above; fill them so it lands in its own place.
            argv += [""] * (fixed + 2 - len(argv))
            argv.append(str(ksv_start))
        if weak_start > 0:
            # weakStart is the slot after ksvStart; the empty slots before it read as "not set".
            argv += [""] * (fixed + 3 - len(argv))
            argv.append(str(weak_start))
        if no_link:
            # noLink is the slot after weakStart; the empty slots before it read as "not set".
            argv += [""] * (fixed + 4 - len(argv))
            argv.append("1")
        # New training defaults to v2. Imitation replays each demonstration under its own physics.
        if type(physics_version) is not int or physics_version not in (1, 2):
            raise ValueError("physicsVersion 应为 1 或 2")
        if physics_version == 1:
            argv += [""] * (fixed + 5 - len(argv))
            argv.append("1")
        # A remote env process is the same env-server, started by `--sim-for` on another computer and reached over TCP.
        self.sock = remote
        if remote is None:
            configured = os.environ.get("KART_ENV_SERVER")
            command = (["node", "env-server.mjs"] if not configured else
                       [part.strip('"') for part in shlex.split(configured, posix=False)])
            # Same arguments, same answers: the native server only needs its scene file in front of them.
            native = native_engine.command(CLIENT, argv, env) if Worker.engine == "native" and not configured else None
            launch = lambda start: subprocess.Popen([*start, *argv],
                                                    cwd=CLIENT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env,
                                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.proc = launch(native or command)
            if native:
                header = self.read_bytes(20)
                if len(header) == 20 and header[:4] == b"KRL1":
                    Worker.engines_used.add("native")
                else:
                    native_engine.tell("start", "C++ 引擎没有启动成功（原因见上面的输出）；这次训练改用 JS 引擎。")
                    self.proc.kill()
                    self.proc.wait(timeout=10)
                    native, self.proc = None, launch(command)
            if not native:
                Worker.engines_used.add("js" if not configured else "custom")
                header = self.read_bytes(20)
        else:
            self.proc = None
            payload = json.dumps(argv).encode()
            remote.sendall(SIM_MAGIC + struct.pack("<i", len(payload)) + payload)
            header = self.read_bytes(20)
        if len(header) != 20 or header[:4] != b"KRL1":
            self.close()
            raise SystemExit(f"env server did not start (track {track}); run it by hand with mode 'bench' to see why")
        self.n, self.obs_dim, self.n_actions, self.lap_length = struct.unpack("<iiif", header[4:])
        if self.obs_dim != 82:
            self.close()
            raise SystemExit("env server observation version differs from this task; refresh the training package")
        if self.n_actions < steer_choices * 24:
            self.close()
            raise SystemExit(f"env server supports {self.n_actions} actions, but this policy needs {steer_choices * 24}; refresh the training package")

    def send(self, payload):
        if self.sock is not None:
            self.sock.sendall(payload)
            return
        self.proc.stdin.write(payload)
        self.proc.stdin.flush()

    def read_bytes(self, size):
        if self.sock is None:
            return self.proc.stdout.read(size)
        data = bytearray(size)
        view, got = memoryview(data), 0
        while got < size:
            count = self.sock.recv_into(view[got:])
            if not count:
                break
            got += count
        return bytes(data[:got]) if got < size else data

    def read(self, count):
        data = self.read_bytes(4 * count)
        if len(data) != 4 * count:
            raise SystemExit("env server exited unexpectedly")
        return np.frombuffer(data, dtype=np.float32)

    def telemetry(self):
        """驾驶体检 of the first race's last finished episode: {field: value} (bench/race-telemetry.ts)."""
        self.send(b"T")
        head = self.read_bytes(4)
        if len(head) != 4:
            raise SystemExit("env server exited unexpectedly")
        count = struct.unpack("<i", head)[0]
        values = self.read(count) if count else []
        return dict(zip(TELEMETRY_FIELDS, (float(value) for value in values))) if count == len(TELEMETRY_FIELDS) else {}

    def close(self):
        try:
            self.send(b"Q")
        except OSError:
            pass
        if self.sock is not None:
            self.sock.close()
        else:
            self.proc.wait(timeout=10)


def accept_remote(port, count, wait_seconds, stop_file):
    """Connections from `--sim-for` helpers, one per remote env process."""
    server = socket.create_server(("0.0.0.0", port))
    server.settimeout(1)
    print(f"waiting for {count} remote env processes on port {port}", flush=True)
    connections, deadline = [], time.monotonic() + wait_seconds
    try:
        while len(connections) < count:
            if stop_file.exists():
                raise SystemExit("stopped while waiting for remote env processes")
            if time.monotonic() >= deadline:
                raise SystemExit(f"only {len(connections)} of {count} remote env processes connected within {wait_seconds} s; "
                                 f"start the helper job and check that this computer accepts TCP port {port}")
            try:
                connection, address = server.accept()
            except TimeoutError:
                continue
            # Anything that is not a helper (a port check, a scanner) must not take a remote env slot.
            try:
                connection.settimeout(5)
                if recv_exact(connection, len(SIM_HELLO)) != SIM_HELLO:
                    raise ConnectionError("wrong greeting")
            except (OSError, ConnectionError):
                print(f"ignored a connection from {address[0]} that is not an env helper", flush=True)
                connection.close()
                continue
            connection.settimeout(None)
            connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            connections.append(connection)
        print(f"remote env processes connected from {sorted({c.getpeername()[0] for c in connections})}", flush=True)
        return connections
    finally:
        server.close()


def recv_exact(connection, size):
    data = bytearray()
    while len(data) < size:
        chunk = connection.recv(size - len(data))
        if not chunk:
            raise ConnectionError("learner closed the connection")
        data += chunk
    return bytes(data)


def serve_sims(address, count, hours, stop_file):
    """Helper side of a two-computer run: open `count` env processes for the learner at `address` (host:port)."""
    host, port = address.rsplit(":", 1)
    # One Node event loop copies the bytes; Python relay threads contend for the GIL and slowed every decision.
    subprocess.run(["node", str(HERE / "sim-relay.mjs"), host, port, str(count), str(hours), str(CLIENT), str(stop_file)],
                   check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class VecEnv:
    def __init__(self, workers):
        self.workers = workers
        self.n = workers[0].n
        self.obs_dim = workers[0].obs_dim
        self.total = self.n * len(workers)
        self.lap_length = workers[0].lap_length

    def reset(self):
        for w in self.workers:
            w.send(b"R")
        return np.concatenate([w.read(self.n * self.obs_dim).reshape(self.n, self.obs_dim) for w in self.workers])

    def step(self, actions):
        self.send_actions(actions)
        return self.receive()

    def send_actions(self, actions, start=0, stop=None):
        """Start one decision on workers[start:stop]; `actions` covers only those workers' races."""
        n = self.n
        for offset, w in enumerate(self.workers[start:stop]):
            w.send(b"S" + actions[offset * n:(offset + 1) * n].tobytes())

    def receive(self, start=0, stop=None):
        n, d = self.n, self.obs_dim
        nxt, final, tail = [], [], []
        for w in self.workers[start:stop]:
            data = w.read(n * (2 * d + 6))
            nxt.append(data[:n * d].reshape(n, d))
            final.append(data[n * d:2 * n * d].reshape(n, d))
            tail.append(data[2 * n * d:].reshape(n, 6))
        return np.concatenate(nxt), np.concatenate(final), np.concatenate(tail)

    def close(self):
        for w in self.workers:
            w.close()


def pipeline_groups(workers, groups):
    """Split env processes into contiguous groups that take turns: one simulates while the next gets its actions."""
    groups = max(1, min(groups, workers))
    bounds = [round(i * workers / groups) for i in range(groups + 1)]
    return list(zip(bounds, bounds[1:]))


class Background:
    """Run one call on a thread; join() returns its result or re-raises its error."""

    def __init__(self, function, *args):
        self.result = self.error = None
        self.thread = threading.Thread(target=self.run, args=(function, args), daemon=True)
        self.thread.start()

    def run(self, function, args):
        try:
            self.result = function(*args)
        except BaseException as error:
            self.error = error

    def join(self):
        self.thread.join()
        if self.error is not None:
            raise self.error
        return self.result


def average(values):
    return float(np.mean(values)) if values else 0.0


def to_cpu(value):
    """A copy of a state dict (or anything nested in one) with every tensor on the CPU."""
    if isinstance(value, torch.Tensor):
        return value.detach().cpu()
    if isinstance(value, dict):
        return type(value)((key, to_cpu(item)) for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return type(value)(to_cpu(item) for item in value)
    return value


def choose_device(requested, racing=False, environ=None):
    """The device the network is updated on. `auto` is CUDA, else the Apple GPU (training only), else the CPU.

    KART_TRAIN_DEVICE=cpu|cuda|mps replaces `auto`, e.g. to keep the trainings the panel starts on the CPU.
    """
    environ = os.environ if environ is None else environ
    if requested == "auto" and environ.get("KART_TRAIN_DEVICE") in ("cpu", "cuda", "mps"):
        requested = environ["KART_TRAIN_DEVICE"]
    mps = getattr(torch.backends, "mps", None)
    mps_available = bool(mps and mps.is_available())
    if requested == "cuda" and not torch.cuda.is_available():
        raise SystemExit("--device cuda requested, but CUDA is not available")
    if requested == "mps" and not mps_available:
        raise SystemExit("--device mps requested, but the Apple GPU (MPS) is not available")
    if requested == "cuda" or (requested == "auto" and torch.cuda.is_available()):
        return torch.device("cuda")
    # A timed race alone is only acting, which the CPU does faster than the Apple GPU.
    if requested == "mps" or (requested == "auto" and mps_available and not racing):
        return torch.device("mps")
    return torch.device("cpu")


def mlp(inp, hidden, out, out_gain):
    layers, last = [], inp
    for _ in range(2):
        linear = nn.Linear(last, hidden)
        nn.init.orthogonal_(linear.weight, 2 ** 0.5)
        nn.init.zeros_(linear.bias)
        layers += [linear, nn.Tanh()]
        last = hidden
    head = nn.Linear(last, out)
    nn.init.orthogonal_(head.weight, out_gain)
    nn.init.zeros_(head.bias)
    return nn.Sequential(*layers, head)


class Policy(nn.Module):
    def __init__(self, obs_dim, hidden=256, heads=None, reverse_start=False):
        super().__init__()
        self.heads = list(HEADS if heads is None else heads)
        self.actor = mlp(obs_dim, hidden, sum(self.heads), 0.01)
        self.critic = mlp(obs_dim, hidden, 1, 1.0)
        # Start out mostly holding forward, rarely drifting or boosting: a kart that never moves learns nothing.
        with torch.no_grad():
            steer_bias = [0, 0, 0] + ([-4.6] if self.heads[0] == 4 else [])
            # New reverse-specialist runs must discover the kart's unusually fast
            # backward drive before PPO collapses onto the usual forward action.
            accel_bias = [-0.5, -1.0, 1.5] if reverse_start else [0, 1.5, -0.5]
            self.actor[-1].bias.copy_(torch.tensor(steer_bias + accel_bias + [0.75, -0.75, 0.5, -0.5, 0.75, -0.75]))
        self.register_buffer("obs_mean", torch.zeros(obs_dim))
        self.register_buffer("obs_var", torch.ones(obs_dim))
        self.register_buffer("obs_count", torch.tensor(1e-4))

    def update_norm(self, obs):
        mean, var, count = obs.mean(0), obs.var(0), obs.shape[0]
        delta, total = mean - self.obs_mean, self.obs_count + count
        self.obs_var.copy_((self.obs_var * self.obs_count + var * count + delta ** 2 * self.obs_count * count / total) / total)
        self.obs_mean.add_(delta * count / total)
        self.obs_count.copy_(total)

    def norm(self, obs):
        return ((obs - self.obs_mean) / (self.obs_var.sqrt() + 1e-6)).clamp(-8, 8)

    def dists(self, x):
        # Argument validation forces a GPU sync per head on every call; the logits come straight from the network.
        return [torch.distributions.Categorical(logits=part, validate_args=False)
                for part in self.actor(x).split(self.heads, dim=-1)]

    @torch.no_grad()
    def act(self, obs, deterministic=False):
        x = self.norm(obs)
        # Same distribution as Categorical(...).sample(), without per-head distribution objects:
        # Gumbel-max sampling over log-softmax logits. Acting runs once per decision, so its overhead matters.
        actions, logp = [], 0
        for part in self.actor(x).split(self.heads, dim=-1):
            log_probs = part.log_softmax(-1)
            if deterministic:
                choice = part.argmax(-1)
            else:
                choice = (log_probs - torch.empty_like(log_probs).exponential_().log()).argmax(-1)
            actions.append(choice)
            logp = logp + log_probs.gather(-1, choice.unsqueeze(-1)).squeeze(-1)
        return torch.stack(actions, -1), logp, self.critic(x).squeeze(-1)

    @torch.no_grad()
    def value(self, obs):
        return self.critic(self.norm(obs)).squeeze(-1)

    def evaluate(self, obs, action):
        x = self.norm(obs)
        dists = self.dists(x)
        logp = sum(d.log_prob(action[:, i]) for i, d in enumerate(dists))
        entropy = sum(d.entropy() for d in dists)
        return logp, entropy, self.critic(x).squeeze(-1)


def encode(action):
    return encode_actions(action.cpu().numpy())


# 驾驶体检 the environment counts during a race, in the order of bench/race-telemetry.ts TELEMETRY_FIELDS:
# (name, digits shown in the RACE line). Nothing here is rewarded; it says where a model wins or loses time.
TELEMETRY = (("boost_pct", 1), ("dual_pct", 1), ("wall_kmh", 0), ("slow_s", 2), ("path_ratio", 4), ("start_s", 2),
             ("start_boost", 0), ("drifts", 0), ("drift_s", 3), ("full_s", 2), ("cut_s", 2), ("top_kmh", 0), ("avg_kmh", 1),
             ("links", 0))
TELEMETRY_FIELDS = tuple(name for name, _ in TELEMETRY)


def telemetry_text(values):
    """The part of a RACE line that carries the telemetry: ' name=value …', empty when the server sent none."""
    return "".join(f" {name}={values[name]:.{digits}f}" for name, digits in TELEMETRY if name in values)


# Positions in the observation (kartrl.ts observe()): what the kart is doing, for the race summary.
OBS_DRIFTING, OBS_WALL, OBS_MINI_BOOST, OBS_BOOSTER, OBS_EXCEEDING = 7, 15, 16, 17, 21


def race(policy, env, device, deterministic, repeat, stop_file=None):
    """Interrupt the eval subprocess even if Python is blocked reading its pipe."""
    done = threading.Event()
    interrupted = []

    def watch():
        eval_seconds = eval_wall_seconds(repeat)
        deadline = time.monotonic() + eval_seconds
        while not done.wait(0.25):
            reason = ("stop requested" if stop_file is not None and stop_file.exists()
                      else f"evaluation wall-clock timeout (limit={eval_seconds:g} s)" if time.monotonic() >= deadline else None)
            if reason is None:
                continue
            interrupted.append(reason)
            for worker in env.workers:
                try:
                    worker.proc.kill()
                except ProcessLookupError:
                    pass
            return

    watchdog = threading.Thread(target=watch, daemon=True)
    watchdog.start()
    try:
        result = drive_race(policy, env, device, deterministic, repeat)
    except (SystemExit, OSError):
        if not interrupted:
            raise
        result = None
    finally:
        done.set()
        watchdog.join()
    if interrupted:
        raise InterruptedError(interrupted[0])
    return result


def drive_race(policy, env, device, deterministic, repeat):
    """One full race from the official start. Returns (outcome, seconds, progress m, what the driver did)."""
    obs = env.reset()
    counts = {"boosters": 0, "mini_boosts": 0, "exceeds": 0}
    was = {"boosters": 0.0, "mini_boosts": 0.0, "exceeds": 0.0}
    collisions, touching = 0, False
    drifting = steps = 0
    previous = obs[0].copy()
    last_charge = last_use = final_500_at = None
    while True:
        action, _, _ = policy.act(torch.from_numpy(obs).to(device), deterministic)
        obs, final, tail = env.step(encode(action))
        # VecEnv resets finished karts before returning obs. The terminal decision's
        # contact flag survives only in final; count it before returning the result.
        result_obs = final if tail[0, 1] != 0 else obs
        contact = bool(result_obs[0, OBS_WALL] > 0.5)
        collisions += contact and not touching
        touching = contact
        current = result_obs[0]
        steps += 1
        drifting += current[OBS_DRIFTING] > 0.5
        for key, index in (("boosters", OBS_BOOSTER), ("mini_boosts", OBS_MINI_BOOST), ("exceeds", OBS_EXCEEDING)):
            counts[key] += current[index] > 0.5 and was[key] <= 0.5
            was[key] = current[index]
        elapsed = float(tail[0, 4]) * repeat * TICK_S
        if tail[0, 2] == 1:
            elapsed = float(tail[0, 5]) / 1000
        # Use the pre-action position for events within this decision (resolution repeat*16 ms).
        remaining = float(previous[81]) * 1000 if len(previous) == 82 else None
        if remaining is not None and remaining <= 500 and final_500_at is None:
            final_500_at = (steps - 1) * repeat * TICK_S
        if current[11] > previous[11] + 1e-5 or current[12] > previous[12] + 0.25:
            last_charge = remaining
        if current[12] < previous[12] - 0.25 or (current[OBS_BOOSTER] > 0.5 and previous[OBS_BOOSTER] <= 0.5):
            last_use = remaining
        previous = current.copy()
        if tail[0, 1] != 0:
            outcome = OUTCOMES[int(tail[0, 2])]
            seconds = tail[0, 5] / 1000 if outcome == "finished" else tail[0, 4] * repeat * TICK_S
            did = (f"boosters={counts['boosters']} mini_boosts={counts['mini_boosts']} exceeds={counts['exceeds']} "
                   f"drifting={drifting / max(steps, 1):.0%} collisions={collisions} "
                   f"end_nitro={round(float(current[12]) * 2)} end_gauge={float(current[11]):.3f}")
            if len(current) == 82:
                def metric(value):
                    return "na" if value is None else f"{value:.3f}"
                did += (f" last_charge_remaining_m={metric(last_charge)} last_use_remaining_m={metric(last_use)}"
                        f" final_500_s={metric(elapsed - final_500_at if outcome == 'finished' and final_500_at is not None else None)}")
            # A stand-in env (tests, older helpers) has no telemetry to ask for; the summary is then as before.
            ask = getattr(env.workers[0], "telemetry", None) if getattr(env, "workers", None) else None
            did += telemetry_text(ask()) if ask else ""
            return outcome, float(seconds), float(tail[0, 3]), did


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--map", default="village_R01", help="track id in the resource mirror, e.g. village_R01")
    ap.add_argument("--name", default=None, help="run name (default: the map id)")
    ap.add_argument("--laps", type=int, default=0, help="laps of a race (default: what the game's track table says for the map)")
    ap.add_argument("--hours", type=float, default=1.0)
    ap.add_argument("--rules", type=int, default=RULES,
                    help="environment rules version (must match this training package)")
    ap.add_argument("--workers", type=int, default=6, help="env processes (one CPU core each)")
    ap.add_argument("--auto-load", action="store_true",
                    help="accept worker load profiles between rounds without restarting the learner")
    ap.add_argument("--envs", type=int, default=32, help="races per env process")
    ap.add_argument("--pipeline", type=int, default=2,
                    help="env process groups stepped in turn, so simulation overlaps choosing actions (1 = old lock-step)")
    ap.add_argument("--async-update", action=argparse.BooleanOptionalAction, default=False,
                    help="update the network on a thread while a CPU copy drives the next round (one update of policy lag)")
    ap.add_argument("--remote-workers", type=int, default=0,
                    help="extra env processes run by another computer (`--sim-for` there); each has --envs races")
    ap.add_argument("--remote-port", type=int, default=8793, help="TCP port this learner opens for --remote-workers")
    ap.add_argument("--remote-wait", type=int, default=900, help="seconds to wait for every remote env process to connect")
    ap.add_argument("--sim-for", default="",
                    help="host:port of a learner started with --remote-workers: only run env processes for it, no training")
    ap.add_argument("--sim-workers", type=int, default=0, help="with --sim-for: env processes to open (the learner's --remote-workers)")
    ap.add_argument("--rollout", type=int, default=None,
                    help="decisions per env per round (default 256 at --repeat 2, scaled to the same game time)")
    ap.add_argument("--repeat", type=int, default=2, help="physics ticks (16 ms) per decision")
    ap.add_argument("--episode-steps", type=int, default=None,
                    help="longest practice episode in decisions (default 1000 at --repeat 2, scaled to the same game time)")
    ap.add_argument("--official", type=float, default=0.25, help="share of training episodes from the real start")
    ap.add_argument("--finish-aware", action=argparse.BooleanOptionalAction, default=True,
                    help="observe final lap and distance to finish; new runs default on, resume/race retain checkpoint inputs")
    ap.add_argument("--finish-drift-guard", action=argparse.BooleanOptionalAction, default=False,
                    help="disable drift near the finish on the final lap")
    ap.add_argument("--gauge-reward", type=float, default=0.0,
                    help="metres of progress credited for filling the drift gauge once (0 = off)")
    ap.add_argument("--mini-boost-reward", type=float, default=0.0,
                    help="metres of progress credited when a mini-boost starts (0 = off)")
    ap.add_argument("--low-speed-exceed-reward", type=float, default=0.0,
                    help="metres of progress per km/h gained above 8 km/h in the 0.4 s after a successful exceed start (gain capped at 80 km/h); at most once per second (0 = off)")
    ap.add_argument("--flying-start", action="store_true",
                    help="practice starts begin mid-race: moving, with some gauge and boosters in stock")
    ap.add_argument("--wall-penalty", type=float, default=0.4,
                    help="metres of progress taken off for every decision that touches a wall")
    ap.add_argument("--start-section", type=int, default=-1,
                    help="pin practice starts to this track section (-1 = random, the default). Timed races still use the official start")
    ap.add_argument("--kart", type=int, default=0,
                    help="kart itemId to train with (0 = practice kart V1, the default). Ordinary karts use the bundled CSV physics")
    ap.add_argument("--mode", choices=race_options.MODES, default=race_options.DEFAULT_MODE,
                    help="race mode: 个人 (default) or 组队")
    ap.add_argument("--speed-version", choices=tuple(race_options.SPEEDS), default=race_options.DEFAULT_VERSION,
                    help="speed table version (default: 国服)")
    ap.add_argument("--speed-tier", default=race_options.DEFAULT_TIER,
                    help="speed tier for --speed-version (default: 标准)")
    ap.add_argument("--kart-build", default="",
                    help="the kart's garage build (改装) as a kart_build.py code, e.g. e1080h1080w1080b1080c132393 "
                         "(default: the stock kart). It changes the kart's physics like the game's garage does")
    ap.add_argument("--borrow-kart", type=int,
                    help="RECORD ONLY: itemId of the kart whose network weights this run started from (0 = practice kart). "
                         "Does not affect physics or reward; best time always starts fresh and is earned by this kart")
    ap.add_argument("--borrow-track", default="",
                    help="RECORD ONLY: id of the other track the --init network was trained on (跨赛道起步). "
                         "Does not affect physics or reward; the run learns this map's line and its best time starts fresh")
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--gamma", type=float, default=None,
                    help="discount per decision (default 0.997 at --repeat 2, scaled to the same horizon in seconds)")
    ap.add_argument("--lam", type=float, default=None,
                    help="GAE lambda per decision (default 0.95 at --repeat 2, scaled to the same horizon in seconds)")
    ap.add_argument("--clip", type=float, default=0.2)
    ap.add_argument("--entropy", type=float, default=0.01)
    ap.add_argument("--reverse-start", action="store_true",
                    help="new run: practice starts face backward, with reverse-biased initialization and warmup")
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--minibatch", type=int, default=4096)
    ap.add_argument("--eval-every", type=int, default=20, help="rounds between timed races")
    ap.add_argument("--max-kl", type=float, default=0.03,
                    help="stop PPO minibatch updates for the round when approximate KL exceeds this value; 0 disables")
    ap.add_argument("--rollback-patience", type=int, default=3,
                    help="consecutive materially worse evaluations before restoring best.pt; 0 disables")
    ap.add_argument("--rollback-regression", type=float, default=0.03,
                    help="relative slowdown from best time that counts as a regression (minimum 2 seconds)")
    ap.add_argument("--explore", action="store_true",
                    help="exploration preset: allow larger policy changes, disable automatic rollback, and raise entropy")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--resume-last", action="store_true",
                    help="with --resume, explicitly continue last.pt instead of the safer best.pt")
    ap.add_argument("--steer-choices", type=int, choices=(3, 4), default=None,
                    help="steering choices: 4 allows left+right (default for new runs and --init); --resume/--race keep the saved model's heads")
    ap.add_argument("--init", default="",
                    help="start from the network in this file (another run's best.pt or last.pt); counters start at zero")
    ap.add_argument("--race", action="store_true", help="only time a saved model: this run's best, or the file given with --init")
    ap.add_argument("--races", type=int, default=3, help="with --race: how many races, the first deterministic and the rest sampled")
    ap.add_argument("--ksv", default="",
                    help="with --race: save the first race as a ghost file the web client can import (ghost menu, import .ksv)")
    ap.add_argument("--ksv-look", default="",
                    help="a ghost file of the game whose kart and character the saved ghost wears (default: result_r01.ksv)")
    ap.add_argument("--ksv-name", default="AI", help="driver name shown on the saved ghost")
    ap.add_argument("--evolution", action=argparse.BooleanOptionalAction, default=True,
                    help="keep a KSV of every timed evaluation that beats this run's best (default: on)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--torch-threads", type=int, default=0,
                    help="PyTorch CPU threads (0 = automatic; useful for throughput benchmarks)")
    ap.add_argument("--inference-threads", type=int, default=0,
                    help="CPU threads for choosing actions (0 = same as --torch-threads)")
    ap.add_argument("--benchmark-copies", type=int, default=0, choices=(0, 1, 2, 4),
                    help="diagnostic: measure this many independent trainings together")
    ap.add_argument("--local-wall-penalty", type=float, default=0.0)
    ap.add_argument("--local-section-start", type=int, default=-1)
    ap.add_argument("--local-section-end", type=int, default=-1)
    ap.add_argument("--wall-speed-penalty", type=float, default=0.0,
                    help="metres of progress taken off for every km/h of speed lost in a decision that touches a wall "
                         "(0 = off). Unlike --wall-penalty it charges a hit by how hard it is: a head-on hit at 260 km/h "
                         "touches the wall for one decision only")
    ap.add_argument("--shortcut-reward", type=float, default=0.0,
                    help="metres of progress credited once when a native fork takes its shortest remaining branch "
                         "(0 = off)")
    ap.add_argument("--shortcut-penalty", type=float, default=0.0,
                    help="metres of progress charged once when a native fork takes another branch "
                         "(0 = off)")
    ap.add_argument("--shortcut-practice", type=float, default=0.0,
                    help="share of practice resets that start on a shortcut fork or its precursor (0 = off)")
    ap.add_argument("--shortcut-walls", action="store_true",
                    help="training-only: put invisible collision walls on the non-shortcut branch")
    ap.add_argument("--equal-branch-progress", action="store_true",
                    help="experimental for village_I02 only: score parallel paths equally at their merge")
    ap.add_argument("--ksv-reference", default="",
                    help="compact reference JSON made from a real KSV of this map")
    ap.add_argument("--ksv-time-reward", type=float, default=0.0,
                    help="extra metres per metre gained against the KSV at the same race time (0 = off)")
    ap.add_argument("--ksv-route-reward", type=float, default=0.0,
                    help="extra metres per metre driven near the KSV line (0 = off)")
    ap.add_argument("--ksv-start", type=float, default=0.0,
                    help="share of practice resets that begin in a moment of the KSV run: on its line, at its speed (0 = off)")
    ap.add_argument("--weak-start", type=float, default=0.0,
                    help="share of practice episodes that start shortly before the sections where this driver has been "
                         "losing the most time (walls, falls, rescues, stalls), 0–1; the reward is unchanged (0 = off)")
    ap.add_argument("--no-link", action="store_true",
                    help="禁止 Link: never begin a drift while 前进 has stayed down and the 小喷 of the drift before it is "
                         "still waiting (the drift key of such a decision is not pressed). Training, the timed races, the "
                         "AI driver and an exported 指法 all follow it; --resume and --race keep the checkpoint's setting")
    ap.add_argument("--device", choices=("auto", "cpu", "cuda", "mps"), default="auto",
                    help="compute device (default: CUDA when available, else the Apple GPU for the network update, else CPU)")
    ap.add_argument("--engine", choices=native_engine.ENGINES, default=os.environ.get("KART_ENGINE", "js"),
                    help="physics engine of the env processes: js (node env-server.mjs) or native (the C++ env server of "
                         "kart-native: the same results, several times faster; a race it cannot run uses js)")
    args = ap.parse_args()
    try:
        race_setting = race_options.normalize(args.mode, args.speed_version, args.speed_tier, args.kart_build)
    except ValueError as error:
        ap.error(str(error))
    args.kart_build = race_options.build_of(race_setting)  # the canonical code is what checkpoints compare
    if args.kart_build and args.kart == 0:
        ap.error("练习车不能改装；请用 --kart 选一辆车")

    # Preserve the distinction between the default and an explicitly selected
    # option so resume/race can inherit the checkpoint's observation layout.
    if args.finish_aware and "--finish-aware" not in sys.argv and "--no-finish-aware" not in sys.argv:
        args.finish_aware = None

    if args.resume_last and not args.resume:
        ap.error("--resume-last requires --resume")
    if args.repeat < 1:
        ap.error("--repeat must be at least 1")
    if args.pipeline < 1:
        ap.error("--pipeline must be at least 1")
    if args.auto_load and (args.remote_workers or args.sim_for or args.race or args.benchmark_copies):
        ap.error("--auto-load requires a local training task")
    if args.auto_load and args.workers * args.envs != 192:
        ap.error("--auto-load requires 192 environments")
    apply_repeat_defaults(args)
    if args.max_kl < 0 or args.rollback_patience < 0 or args.rollback_regression < 0:
        ap.error("training protection thresholds must be non-negative")

    if args.explore:
        args.max_kl = max(args.max_kl, 0.1)
        args.rollback_patience = 0
        args.entropy = max(args.entropy, 0.03)

    if args.rules != RULES:
        ap.error(f"this package uses rules {RULES}; start a new job with --rules {RULES} and --init to reuse old weights")

    if args.benchmark_copies:
        from farm_benchmark import benchmark
        benchmark(args, HERE)
        return

    if args.inference_threads < 0:
        ap.error("--inference-threads must be zero or positive")

    if args.equal_branch_progress and virtual_walls.base_track(args.map) != "village_I02":
        ap.error("--equal-branch-progress is currently supported only for village_I02")

    if args.ksv_time_reward < 0 or args.ksv_route_reward < 0:
        ap.error("KSV reward weights must be zero or positive")
    if not 0 <= args.ksv_start <= 1:
        ap.error("--ksv-start must be between 0 and 1")
    if not 0 <= args.weak_start <= 1:
        ap.error("--weak-start must be between 0 and 1")
    if not args.ksv_reference and (args.ksv_time_reward > 0 or args.ksv_route_reward > 0 or args.ksv_start > 0):
        ap.error("--ksv-time-reward / --ksv-route-reward / --ksv-start need --ksv-reference")
    if args.ksv_reference:
        reference_path = Path(args.ksv_reference)
        if not reference_path.is_absolute():
            # The panel passes a 12-hex reference id; the file it stored is
            # either named after the id or prefixed with "ksv-ref-".
            added = HERE.parent / "farm"
            candidates = [CLIENT / reference_path, added / "pack" / reference_path,
                          added / "pack" / f"ksv-ref-{reference_path.name}.json",
                          added / "state" / "ksv-references" / f"{reference_path.name}.json"]
            reference_path = next((path for path in candidates if path.is_file()), None)
            if reference_path is None:
                ap.error("cannot find KSV reference, looked for: " +
                         ", ".join(str(path) for path in candidates))
        try:
            reference = json.loads(reference_path.read_text("utf-8"))
        except (OSError, ValueError) as error:
            ap.error(f"cannot read KSV reference {reference_path}: {error}")
        if (not isinstance(reference, dict)
                or str(reference.get("track", "")).lower() != virtual_walls.base_track(args.map).lower()):
            ap.error(f"KSV reference must be for {virtual_walls.base_track(args.map)}")
        if args.ksv_start > 0 and not reference.get("starts"):
            ap.error("--ksv-start needs a KSV reference with practice starts; make the reference again from the KSV")
        # A packed worker runs beside the reference file; a direct local run
        # needs its absolute path because env-server starts in the client dir.
        if not PACKED:
            args.ksv_reference = str(reference_path.resolve())
        print(f"KSV reference {reference.get('source') or reference_path.name}: {(reference.get('timeMs') or 0) / 1000:.3f} s, "
              f"practice starts {len(reference.get('starts') or [])} (share {args.ksv_start:g}), "
              f"line reward {args.ksv_route_reward:g}, pace reward {args.ksv_time_reward:g}", flush=True)

    name = args.name or args.map
    out = HERE / "runs" / name
    if args.sim_for:
        if args.sim_workers < 1:
            ap.error("--sim-for needs --sim-workers (the learner's --remote-workers)")
        out.mkdir(parents=True, exist_ok=True)
        prepare(args.map)
        serve_sims(args.sim_for, args.sim_workers, args.hours, out / "STOP")
        return
    if args.resume and args.init and not args.race:
        ap.error("use either --resume or --init, not both")
    # A stopped run's last update can be materially worse than its best timed race.
    # Resume from the best policy by default; using last.pt remains available as an explicit escape hatch.
    resume_checkpoint = (out / "last.pt" if args.resume_last or not (out / "best.pt").exists()
                        else out / "best.pt")
    checkpoint_path = (Path(args.init) if args.init else out / "best.pt") if args.race else (
        resume_checkpoint if args.resume and resume_checkpoint.exists() else Path(args.init) if args.init else None)
    checkpoint = torch.load(checkpoint_path, map_location="cpu", weights_only=False) if checkpoint_path else None
    saved_heads = checkpoint_heads(checkpoint) if checkpoint is not None else None
    saved_obs_dim = len(checkpoint["policy"]["obs_mean"]) if checkpoint is not None else None
    saved_finish = saved_obs_dim == 82
    if checkpoint is not None:
        if saved_obs_dim != 82:
            ap.error("checkpoint uses a retired observation layout; start a new 82-input run")
    if args.resume and checkpoint is not None and int(checkpoint.get("args", {}).get("repeat", BASE_REPEAT)) != args.repeat:
        ap.error("--resume must keep the checkpoint's --repeat; use --init and a new --name to change the decision rhythm")
    if args.resume and checkpoint is not None \
            and race_options.from_args(["--mode", checkpoint.get("args", {}).get("mode", race_options.DEFAULT_MODE),
                                        "--speed-version", checkpoint.get("args", {}).get(
                                            "speed_version", race_options.DEFAULT_VERSION),
                                        "--speed-tier", checkpoint.get("args", {}).get(
                                            "speed_tier", race_options.DEFAULT_TIER),
                                        "--kart-build", checkpoint.get("args", {}).get("kart_build", "")]) != race_setting:
        ap.error("--resume must keep the checkpoint's mode, speed and kart build; use --init and a new --name to change them")
    if checkpoint is not None and (args.resume or args.race):
        # 禁止 Link belongs to the model: a run goes on the way it was trained, and a model is timed the way it drives.
        saved_no_link = checkpoint.get("args", {}).get("no_link") is True
        if args.resume and args.no_link != saved_no_link:
            ap.error("--resume must keep the checkpoint's --no-link setting; use --init and a new --name to change it")
        args.no_link = saved_no_link
        if args.resume and args.finish_aware is not None and args.finish_aware != saved_finish:
            ap.error("--resume must retain checkpoint observations; use --init and a new --name")
        args.finish_aware = True
    elif args.finish_aware is None:
        args.finish_aware = True
    args.steer_choices = args.steer_choices or (saved_heads[0] if saved_heads and (args.resume or args.race) else HEADS[0])
    heads = [args.steer_choices, *HEADS[1:]]
    if saved_heads and (args.resume or args.race) and saved_heads != heads:
        ap.error("--resume/--race must keep the saved action heads; expand with --init and a new --name")
    if not args.race and not args.resume and any((out / file).exists() for file in ("last.pt", "best.pt")):
        ap.error("this run already has a checkpoint; use --resume to keep it, or a new --name to start/expand a run")
    try:
        weights = policy_weights(checkpoint, heads, expand=not (args.resume or args.race)) if checkpoint is not None else None
    except ValueError as error:
        ap.error(str(error))
    if args.resume and (out / "config.json").is_file():
        previous = json.loads((out / "config.json").read_text())
        if previous.get("equal_branch_progress", False) != args.equal_branch_progress:
            ap.error("cannot change --equal-branch-progress on resume; use --init and a new --name")
    out.mkdir(parents=True, exist_ok=True)
    track, about = prepare(args.map)
    Worker.engine = args.engine
    try:
        virtual_wall_file = virtual_walls.wall_file(args.map)
    except FileNotFoundError as error:
        ap.error(str(error))
    try:
        args.profile_digest = kart_profile_digest(args.kart)
        # A packed copy has no catalog: there the env server alone refuses a build the kart cannot have.
        if args.kart_build and kart_build.catalog(CLIENT):
            kart_build.check(args.kart_build, kart_build.kart_capability(CLIENT, args.kart), args.kart)
    except ValueError as error:
        ap.error(str(error))
    if args.resume and checkpoint is not None:
        error = resume_configuration_error(checkpoint.get("args", {}), vars(args))
        if error:
            ap.error(error)
    args.laps = args.laps or int(about["laps"])
    device = choose_device(args.device, racing=args.race)
    # On the Apple GPU every call costs a fixed fraction of a millisecond whatever the batch: choosing
    # actions for a few dozen karts is about three times slower there than on the CPU, while the
    # 4096-sample update is faster. So the work is split: a CPU copy of the policy drives, the GPU copy learns.
    split = device.type == "mps"
    # The GPU does the maths when there is one; without it the learner needs the cores itself.
    # Several env-server processes already consume most CPU cores; more learner threads
    # only add contention. 5700X's CPU-only sweet spot was retested at 5 threads;
    # other CPU machines keep the conservative 4-thread ceiling.
    cpu_default = 4
    torch_threads = args.torch_threads or (2 if device.type in ("cuda", "mps") else max(2, min(cpu_default, (os.cpu_count() or 4) // 2)))
    inference_threads = args.inference_threads or torch_threads
    torch.set_num_threads(torch_threads)
    torch.manual_seed(args.seed)

    look = Path(args.ksv_look) if args.ksv_look else CLIENT / "result_r01.ksv"
    ghost = None
    if args.race and args.ksv:
        ghost = {**os.environ, "KART_KSV": str(Path(args.ksv).resolve()), "KART_KSV_LOOK": str(look.resolve()),
                 "KART_KSV_NAME": args.ksv_name, "KART_KSV_KART": str(args.kart)}
    if args.evolution and not args.race and not look.is_file():
        print(f"WARNING evolution recordings disabled: look file not found: {look}", flush=True)
        args.evolution = False
    def make_eval_env(record=None, record_name="AI"):
        record_env = None
        if record is not None:
            record_env = {**os.environ, "KART_KSV": str(Path(record).resolve()), "KART_KSV_LOOK": str(look.resolve()),
                          "KART_KSV_NAME": record_name, "KART_KSV_KART": str(args.kart)}
        return VecEnv([Worker(track, 1, 999, "eval", args.repeat, int(300 / (args.repeat * TICK_S)), 1, args.laps,
                              local_wall_penalty=args.local_wall_penalty,
                              local_section_start=args.local_section_start, local_section_end=args.local_section_end,
                              kart=args.kart, env=ghost if record is None else record_env,
                              equal_branch_progress=args.equal_branch_progress,
                              steer_choices=args.steer_choices, finish_aware=args.finish_aware,
                              finish_drift_guard=args.finish_drift_guard, shortcut_reward=args.shortcut_reward,
                              shortcut_penalty=args.shortcut_penalty, shortcut_practice=args.shortcut_practice,
                              shortcut_walls=args.shortcut_walls, race=race_setting, no_link=args.no_link,
                              virtual_wall_file=str(virtual_wall_file) if virtual_wall_file else "")])

    eval_env = make_eval_env()
    policy = Policy(eval_env.obs_dim, heads=heads, reverse_start=args.reverse_start and checkpoint is None).to(device)
    if weights is not None:
        weights = observation_weights(weights, eval_env.obs_dim, expand=not args.resume)
    optim = torch.optim.Adam(policy.parameters(), lr=args.lr, eps=1e-5)
    state = {"steps": 0, "rounds": 0, "best": None, "farthest_m": 0.0, "ret_var": 1.0, "ret_count": 1e-4}

    if args.race:
        if inference_threads != torch_threads:
            torch.set_num_threads(inference_threads)
        policy.load_state_dict(weights)
        for label, det in [("deterministic", True), *[("sampled", False)] * (args.races - 1)]:
            try:
                outcome, seconds, progress, did = race(policy, eval_env, device, det, args.repeat)
            except InterruptedError as error:
                print(f"RESULT map={args.map} laps={args.laps} {label}: outcome=truncated time=unknown progress=unknown {error}", flush=True)
                eval_env.close()
                raise SystemExit(1)
            print(f"RESULT map={args.map} laps={args.laps} {label}: outcome={outcome} time={seconds:.2f} s progress={progress:.0f} m {did}", flush=True)
        eval_env.close()
        return

    if args.init:
        ckpt = checkpoint
        policy.load_state_dict(weights)
        # Keep the reward scale the network's value estimates were learned with.
        state.update({key: ckpt["state"][key] for key in ("ret_var", "ret_count")})
        print(f"started from {args.init}: {ckpt['state']['steps']} decisions, best race {ckpt['state']['best']} s", flush=True)
        if saved_heads != heads:
            print("expanded steering from 3 to 4 choices: original action IDs and deterministic choices preserved; left+right starts with low probability", flush=True)
    if args.resume and checkpoint is not None:
        ckpt = checkpoint
        policy.load_state_dict(weights)
        optim.load_state_dict(ckpt["optim"])
        state.update(ckpt["state"])
        print(f"resumed from {checkpoint_path.name} at {state['steps']} decisions, best={state['best']}", flush=True)
    (out / "config.json").write_text(json.dumps(vars(args), indent=1))

    def make_worker(i, remote=None):
        return Worker(track, args.envs, args.seed * 100 + i, "train", args.repeat, args.episode_steps, args.official, args.laps,
                      args.gauge_reward, args.flying_start, args.wall_penalty, args.start_section, kart=args.kart,
                      finish_aware=args.finish_aware,
                      finish_drift_guard=args.finish_drift_guard,
                      local_wall_penalty=args.local_wall_penalty, local_section_start=args.local_section_start,
                      local_section_end=args.local_section_end, equal_branch_progress=args.equal_branch_progress,
                      wall_speed_penalty=args.wall_speed_penalty, steer_choices=args.steer_choices,
                      mini_boost_reward=args.mini_boost_reward,
                      low_speed_exceed_reward=args.low_speed_exceed_reward,
                      reverse_start=args.reverse_start, shortcut_reward=args.shortcut_reward,
                      shortcut_penalty=args.shortcut_penalty, shortcut_practice=args.shortcut_practice,
                      shortcut_walls=args.shortcut_walls, race=race_setting,
                      ksv_reference=args.ksv_reference, ksv_time_reward=args.ksv_time_reward,
                      ksv_route_reward=args.ksv_route_reward, ksv_start=args.ksv_start, weak_start=args.weak_start,
                      no_link=args.no_link,
                      virtual_wall_file=str(virtual_wall_file) if virtual_wall_file else "", remote=remote)

    remote = accept_remote(args.remote_port, args.remote_workers, args.remote_wait, out / "STOP") if args.remote_workers else []
    env = VecEnv([make_worker(i) for i in range(args.workers)] +
                 [make_worker(args.workers + i, connection) for i, connection in enumerate(remote)])
    B, T, D = env.total, args.rollout, env.obs_dim
    groups = pipeline_groups(len(env.workers), args.pipeline)
    spans = [(lo * env.n, hi * env.n) for lo, hi in groups]
    print(f"map={args.map} track={track} lapLength={env.lap_length:.0f} m envs={B} obsDim={D} device={device} "
          f"engine={'+'.join(sorted(Worker.engines_used)) or 'js'} "
          f"decision={args.repeat * TICK_S * 1000:.0f} ms "
          f"race={race_options.label(*race_setting)} "
          f"actions={args.steer_choices * 24} heads={heads} "
          f"threads={torch_threads} inferenceThreads={inference_threads} pipeline={len(groups)} "
          f"remoteWorkers={len(remote)}", flush=True)

    def save(path):
        temporary = path.with_suffix(".tmp")
        policy_state, optim_state = policy.state_dict(), optim.state_dict()
        if split:  # keep checkpoints loadable on computers without an Apple GPU
            policy_state, optim_state = to_cpu(policy_state), to_cpu(optim_state)
        torch.save({"policy": policy_state, "optim": optim_state, "state": state, "args": vars(args), "heads": heads}, temporary)
        temporary.replace(path)

    csv_path = out / "progress.csv"
    new_csv = not csv_path.exists()
    csv_file = csv_path.open("a", newline="")
    log = csv.writer(csv_file)
    if new_csv:
        log.writerow(["round", "decisions", "hours", "fps", "episode_m_per_s", "episode_m", "fell", "stalled",
                      "entropy", "kl", "value_loss", "race_outcome", "race_s", "race_m", "best_s"])

    returns_acc = np.zeros(B, dtype=np.float64)
    # The random warm-up drive is acting too: with a split device it stays on the CPU.
    warm_device = torch.device("cpu") if split else device
    obs = torch.from_numpy(env.reset()).to(warm_device)
    if state["steps"] == 0:
        # Standing starts alone make a useless normaliser (every speed is zero): drive a little first.
        warm = [obs]
        for _ in range(150):
            action = torch.stack([torch.randint(0, h, (B,), device=warm_device) for h in heads], -1)
            warm_accel = 2 if args.reverse_start else 1
            action[:, 1] = torch.where(torch.rand(B, device=warm_device) < 0.8, warm_accel, action[:, 1])
            obs = torch.from_numpy(env.step(encode(action))[0]).to(warm_device)
            warm.append(obs)
        policy.update_norm(torch.cat(warm).to(device))
        obs = torch.from_numpy(env.reset()).to(warm_device)
    # With --async-update a CPU copy of the policy drives the next round while a thread updates the network.
    # A split device always drives with a CPU copy, refreshed after every update.
    separate_actor = args.async_update or split
    act_device = torch.device("cpu") if separate_actor else device
    actor = copy.deepcopy(policy).to(act_device) if separate_actor else policy
    obs = obs.to(act_device)
    if args.async_update:
        torch.set_num_threads(max(torch_threads, inference_threads))
    pending = None

    def learn(obs_buf, act_buf, logp_buf, rew_buf, done_buf, val_buf, last_value):
        """GAE and the PPO epochs for one round's samples, which may come from the CPU acting copy."""
        # The GAE recursion is T tiny steps: with a split device it stays where the samples are (the CPU)
        # and only its results travel to the GPU with the batch.
        gae_device = rew_buf.device if split else device
        rew_buf, done_buf, val_buf, last_value = (x.to(gae_device) for x in (rew_buf, done_buf, val_buf, last_value))
        adv = torch.zeros(T, B, device=gae_device)
        gae = torch.zeros(B, device=gae_device)
        for t in reversed(range(T)):
            next_value = last_value if t == T - 1 else val_buf[t + 1]
            alive = 1 - done_buf[t]
            delta = rew_buf[t] + args.gamma * next_value * alive - val_buf[t]
            gae = delta + args.gamma * args.lam * alive * gae
            adv[t] = gae
        ret = adv + val_buf
        obs_buf, act_buf, logp_buf, adv, ret = (x.to(device) for x in (obs_buf, act_buf, logp_buf, adv, ret))

        flat_obs, flat_act = obs_buf.reshape(T * B, D), act_buf.reshape(T * B, len(heads))
        flat_logp, flat_adv, flat_ret = logp_buf.reshape(-1), adv.reshape(-1), ret.reshape(-1)
        kls, v_losses, entropies = [], [], []
        kl_stopped = False
        # With a split device the minibatch order comes from the CPU generator, as in a CPU run with this seed.
        perm_device = torch.device("cpu") if split else device
        for _ in range(args.epochs):
            for idx in torch.randperm(T * B, device=perm_device).to(device).split(args.minibatch):
                logp, entropy, value = policy.evaluate(flat_obs[idx], flat_act[idx])
                a = flat_adv[idx]
                a = (a - a.mean()) / (a.std() + 1e-8)
                ratio = (logp - flat_logp[idx]).exp()
                pi_loss = -torch.min(ratio * a, ratio.clamp(1 - args.clip, 1 + args.clip) * a).mean()
                v_loss = 0.5 * (value - flat_ret[idx]).pow(2).mean()
                loss = pi_loss + 0.5 * v_loss - args.entropy * entropy.mean()
                optim.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(policy.parameters(), 0.5)
                optim.step()
                # Non-negative approximate KL catches policy drift in the direction PPO actually took.
                with torch.no_grad():
                    updated_logp = policy.evaluate(flat_obs[idx], flat_act[idx])[0]
                    log_ratio = updated_logp - flat_logp[idx]
                    approx_kl = (log_ratio.exp() - 1 - log_ratio).mean().item()
                kls.append(approx_kl); v_losses.append(v_loss.item()); entropies.append(entropy.mean().item())
                if args.max_kl and approx_kl > args.max_kl:
                    kl_stopped = True
                    break
            if kl_stopped:
                break
        policy.update_norm(flat_obs)
        return kls, v_losses, entropies

    started = time.time()
    barrier = os.environ.get("KART_BENCH_BARRIER")
    if barrier:
        (out / "READY").touch()
        while not Path(barrier).exists():
            if (out / "STOP").exists():
                env.close()
                eval_env.close()
                return
            time.sleep(0.1)
        started = time.time()
    deadline = started + args.hours * 3600
    load_generation = 0
    load_failed = False
    load_skip_sample = False
    load_publish_warned = False

    def publish_load(fps=None, evaluating=False):
        nonlocal load_publish_warned
        if args.auto_load:
            if not write_json_best_effort(out / "load-status.json", {"generation": load_generation,
                "workers": args.workers, "envs": args.envs, "round": state["rounds"],
                "sample": time.time(), "fps": fps, "evaluating": evaluating,
                "failed": load_failed}) and not load_publish_warned:
                print("WARNING load-status update skipped (file busy); training continues", flush=True)
                load_publish_warned = True

    while time.time() < deadline and not (out / "STOP").exists():
        if args.auto_load:
            try:
                request = json.loads((out / "load-request.json").read_text("utf-8"))
            except (OSError, ValueError):
                request = {}
            generation, processes = request.get("generation"), request.get("workers")
            if (type(generation) is int and generation != load_generation
                    and type(processes) is int and processes in (1, 2, 3, 4, 6, 8, 12, 16, 24)
                    and request.get("envs") == 192 // processes):
                load_generation = generation
                load_skip_sample = True
                load_failed = False
                if processes != args.workers:
                    # Drain the asynchronous update before touching the pool. B,
                    # model, Adam state, round count and deadline stay unchanged.
                    if pending is not None:
                        pending.join()
                        pending = None
                        actor.load_state_dict(policy.state_dict())
                    old_workers, old_envs = args.workers, args.envs
                    env.close()
                    args.workers, args.envs = processes, 192 // processes

                    def rebuild():
                        workers = []
                        try:
                            for i in range(args.workers):
                                workers.append(make_worker(i))
                            pool = VecEnv(workers)
                            observations = torch.from_numpy(pool.reset()).to(act_device)
                            return pool, observations
                        except BaseException:
                            for worker in workers:
                                worker.close()
                            raise
                    try:
                        env, obs = rebuild()
                        load_failed = False
                    except (OSError, RuntimeError, ValueError, SystemExit) as error:
                        print(f"LOAD failed {processes} processes: {error}; restoring {old_workers}", flush=True)
                        args.workers, args.envs = old_workers, old_envs
                        env, obs = rebuild()
                        load_failed = True
                    returns_acc = np.zeros(B, dtype=np.float64)
                    groups = pipeline_groups(len(env.workers), args.pipeline)
                    spans = [(lo * env.n, hi * env.n) for lo, hi in groups]
                    (out / "config.json").write_text(json.dumps(vars(args), indent=1))
                    print(f"LOAD generation={generation} workers={args.workers} envs={args.envs} "
                          f"tasks={request.get('tasks')} model/optimizer retained; simulations reset", flush=True)
                publish_load()
        round_start, sim_s = time.time(), 0.0
        cpu_start = system_cpu_times()
        if not args.async_update and inference_threads != torch_threads:
            torch.set_num_threads(inference_threads)
        ep_m, ep_s, outcomes = [], [], np.zeros(len(OUTCOMES))
        obs_buf = torch.empty(T, B, D, device=act_device)
        act_buf = torch.empty(T, B, len(heads), dtype=torch.long, device=act_device)
        logp_buf, rew_buf, done_buf, val_buf = (torch.empty(T, B, device=act_device) for _ in range(4))

        def launch(group, t, current):
            # Choose and send one group's actions; the other groups keep simulating meanwhile.
            lo, hi = spans[group]
            action, logp, value = actor.act(current)
            obs_buf[t, lo:hi], act_buf[t, lo:hi], logp_buf[t, lo:hi], val_buf[t, lo:hi] = current, action, logp, value
            env.send_actions(encode(action), *groups[group])

        for group, (lo, hi) in enumerate(spans):
            launch(group, 0, obs[lo:hi])
        for t in range(T):
            next_obs = torch.empty_like(obs)
            tail = np.empty((B, 6), dtype=np.float32)
            bootstrap = []
            for group, (lo, hi) in enumerate(spans):
                tick = time.time()
                part_nxt, part_final, tail[lo:hi] = env.receive(*groups[group])
                sim_s += time.time() - tick
                part_cut = np.nonzero(tail[lo:hi, 1] == 2)[0]
                if len(part_cut):  # time limit: the race would have gone on, so bootstrap from the last state
                    bootstrap.append((lo + part_cut, actor.value(torch.from_numpy(part_final[part_cut]).to(act_device))))
                current = torch.from_numpy(part_nxt).to(act_device)
                next_obs[lo:hi] = current
                if t + 1 < T:
                    launch(group, t + 1, current)
            reward, done = tail[:, 0].astype(np.float64), tail[:, 1]
            # Scale rewards by the running spread of discounted returns so value targets stay O(1).
            returns_acc = returns_acc * args.gamma + reward
            batch_var, n = returns_acc.var(), B
            total = state["ret_count"] + n
            state["ret_var"] = (state["ret_var"] * state["ret_count"] + batch_var * n) / total
            state["ret_count"] = total
            scaled = torch.from_numpy(reward / (state["ret_var"] ** 0.5 + 1e-8)).float().to(act_device)
            ended = np.nonzero(done)[0]
            if len(ended):
                returns_acc[ended] = 0
                for i in ended:
                    seconds = tail[i, 4] * args.repeat * TICK_S
                    ep_m.append(tail[i, 3]); ep_s.append(seconds); outcomes[int(tail[i, 2])] += 1
            for cut, cut_value in bootstrap:
                scaled[cut] += args.gamma * cut_value
            rew_buf[t] = scaled
            done_buf[t] = torch.from_numpy((done != 0).astype(np.float32)).to(act_device)
            obs = next_obs

        last_value = actor.value(obs)
        samples = (obs_buf, act_buf, logp_buf, rew_buf, done_buf, val_buf, last_value)
        update_start = time.time()
        if args.async_update:
            # Collect the update that ran while this round drove; this round's starts after timing and evaluation.
            kls, v_losses, entropies = pending.join() if pending is not None else ([], [], [])
            pending = None
        else:
            if inference_threads != torch_threads:
                torch.set_num_threads(torch_threads)
            # macOS frees what Apple GPU calls leave behind only when their thread ends: on the main thread
            # that piles up round after round (about 0.1 MB each), so the update runs on a thread of its own.
            kls, v_losses, entropies = Background(learn, *samples).join() if split else learn(*samples)
        if split:
            # The CPU copy drives the timed race below and, without --async-update, the next round.
            actor.load_state_dict(policy.state_dict())
        state["steps"] += T * B
        state["rounds"] += 1
        round_s = time.time() - round_start
        update_s = time.time() - update_start
        fps = T * B / round_s
        hours = (time.time() - started) / 3600
        speed = float(np.sum(ep_m) / max(np.sum(ep_s), 1e-6)) if ep_m else 0.0
        episodes = max(1, len(ep_m))
        row = [state["rounds"], state["steps"], f"{hours:.3f}", f"{fps:.0f}", f"{speed:.2f}", f"{np.mean(ep_m) if ep_m else 0:.0f}",
               f"{outcomes[2] / episodes:.2f}", f"{(outcomes[3] + outcomes[4]) / episodes:.2f}",
               f"{average(entropies):.3f}", f"{average(kls):.4f}", f"{average(v_losses):.4f}"]
        line = (f"round {state['rounds']:4d} decisions={state['steps'] / 1e6:6.2f}M fps={fps:6.0f} speed={speed * 3.6:5.1f} km/h "
                f"episode={np.mean(ep_m) if ep_m else 0:5.0f} m fell={outcomes[2] / episodes:.2f} stalled={(outcomes[3] + outcomes[4]) / episodes:.2f} "
                f"entropy={average(entropies):.2f} kl={average(kls):.4f} "
                # Where the round went: the kart simulation, the network update; the rest is choosing actions.
                f"| sim={sim_s / round_s:.0%} update={update_s / round_s:.0%}")
        cpu_end = system_cpu_times()
        if cpu_start and cpu_end and cpu_end[1] > cpu_start[1]:
            load = 1 - (cpu_end[0] - cpu_start[0]) / (cpu_end[1] - cpu_start[1])
            line += f" machineCpu={max(0, min(1, load)):.0%}"
        if state["rounds"] % args.eval_every == 0:
            if inference_threads != torch_threads:
                torch.set_num_threads(inference_threads)
            save(out / "last.pt")
            # The replay command reruns the network from a checkpoint.  Keep the
            # exact weights this evaluation used so a replay of "the last race"
            # reproduces that race instead of whatever the network looks like now.
            snapshot = out / "eval.tmp"
            shutil.copyfile(out / "last.pt", snapshot)
            snapshot.replace(out / "eval.pt")
            publish_load(evaluating=True)
            print(f"EVAL round={state['rounds']} starting", flush=True)
            record = None
            if args.evolution:
                record = out / "records" / f".pending-{state['rounds']}.ksv"
                record.parent.mkdir(parents=True, exist_ok=True)
                record.unlink(missing_ok=True)
                eval_env.close()
                eval_env = make_eval_env(record, f"R{state['rounds']}")
            try:
                det = race(actor if split else policy, eval_env, act_device if split else device, True, args.repeat, out / "STOP")
            except InterruptedError as error:
                print(f"EVAL round={state['rounds']} interrupted: {error}", flush=True)
                if record is not None:
                    record.unlink(missing_ok=True)
                eval_env.close()
                if (out / "STOP").exists():
                    break
                eval_env = make_eval_env()
                det = ("truncated", 0.0, 0.0, str(error))
            improved = det[0] == "finished" and (state["best"] is None or det[1] < state["best"])
            if improved:
                state["best"] = det[1]
                state["regression_evals"] = 0
                save(out / "best.pt")
            if record is not None:
                try:
                    if improved and record.is_file():
                        final = record.with_name(f"{state['rounds']:05d}-{det[1]:.3f}s.ksv")
                        record.replace(final)
                        final.with_suffix(".json").write_text(json.dumps({
                            "round": state["rounds"], "steps": state["steps"], "hours": round(hours, 3),
                            "seconds": det[1], "progress": det[2], "outcome": det[0], "driver": det[3],
                            "track": track, "kart": args.kart, "repeat": args.repeat, "rules": RULES,
                            "race": race_options.label(*race_setting), "model": "best.pt",
                            "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                        }, ensure_ascii=False, indent=2), "utf-8")
                        line += f"\nEVOLUTION saved {final.name} ({det[1]:.3f} s)"
                    else:
                        record.unlink(missing_ok=True)
                except OSError as error:
                    print(f"WARNING evolution record not saved: {error}", flush=True)
            record_farthest(state, det[2], lambda: save(out / "farthest.pt"))
            if not improved and state["best"] is not None and args.rollback_patience:
                regressed = materially_regressed(det[0], det[1], state["best"], args.rollback_regression)
                state["regression_evals"] = state.get("regression_evals", 0) + 1 if regressed else 0
                if state["regression_evals"] >= args.rollback_patience and (out / "best.pt").is_file():
                    best_ckpt = torch.load(out / "best.pt", map_location="cpu", weights_only=False)
                    policy.load_state_dict(best_ckpt["policy"])
                    if split:
                        actor.load_state_dict(policy.state_dict())
                    # Discard Adam's momentum from the degraded policy and reduce the update size.
                    reduced_lr = min(group["lr"] for group in optim.param_groups) * 0.5
                    optim = torch.optim.Adam(policy.parameters(), lr=reduced_lr, eps=1e-5)
                    state["ret_var"] = best_ckpt["state"].get("ret_var", state["ret_var"])
                    state["ret_count"] = best_ckpt["state"].get("ret_count", state["ret_count"])
                    state["regression_evals"] = 0
                    line += (f"\nROLLBACK restored best.pt after {args.rollback_patience} regressed evaluations; "
                             f"next learning rate={reduced_lr:g}")
            save(out / "last.pt")
            row += [det[0], f"{det[1]:.2f}", f"{det[2]:.0f}", state["best"] or ""]
            line += (f"\nRACE round={state['rounds']} hours={hours:.2f} {det[0]} {det[1]:.2f} s ({det[2]:.0f} m) {det[3]} | best={state['best']}")
        else:
            row += ["", "", "", state["best"] or ""]
        log.writerow(row)
        csv_file.flush()
        print(line, flush=True)
        # A completed evaluation isn't a throughput sample. Its restart can
        # perturb the next round, which is handled by the controller's warm-up.
        if state["rounds"] % args.eval_every == 0:
            load_skip_sample = True
        elif load_skip_sample:
            load_skip_sample = False
        else:
            publish_load(fps)
        if args.async_update:
            actor.load_state_dict(policy.state_dict())
            pending = Background(learn, *samples)

    if pending is not None:
        pending.join()
    save(out / "last.pt")
    csv_file.close()
    print(f"RESULT stopped after {state['steps']} decisions, {state['rounds']} rounds, best race {state['best']} s", flush=True)
    env.close()
    eval_env.close()


if __name__ == "__main__":
    main()
