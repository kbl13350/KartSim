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
import base64
import copy
import csv
import ctypes
import hashlib
import json
import os
import platform
import queue
import re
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
import torch.nn.functional as F

try:
    import triton
    import triton.language as tl
except ImportError:
    triton = None
    tl = None

import kart_build
import race_options
import native_engine
import virtual_walls
from action_space import HEADS, checkpoint_heads, encode_actions, policy_weights, observation_weights

try:
    import v18_chunk_policy as _v18_policy_mod
except ImportError:
    try:
        from rl import v18_chunk_policy as _v18_policy_mod  # type: ignore[no-redef]
    except ImportError:
        _v18_policy_mod = None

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
           "obstacle-scene.ts", "weak-spots.ts", "race-telemetry.ts",
           "virtual-walls.mjs"]
TICK_S = 0.016
EVAL_WALL_SECONDS = 30
OUTCOMES = ["running", "finished", "fell", "stuck", "noProgress", "truncated"]
RULES = 5
MAX_RET_COUNT = 1_000_000.0  # Smoothly transitions return-variance Welford warmup into adaptive EMA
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
    fields = {"map": None, "kart": 0, "kart_build": "", "rules": None, "profile_digest": None, "virtual_walls": ""}
    if any(previous.get(key, default) != current.get(key, default) for key, default in fields.items()):
        return "车型、改装、地图或车辆资源配置已改变，不能沿用旧成绩续训；请用 --init 和新任务名接着练"
    return None


BASE_REPEAT = 2


def repeat_defaults(repeat, tick_ms=16):
    """Defaults tuned at 32 ms decisions (repeat 2 * 16 ms), rescaled so they cover the same game time."""
    scale = (repeat * tick_ms) / (BASE_REPEAT * 16)
    return {"gamma": 0.997 ** scale, "lam": 0.95 ** scale,
            "episode_steps": max(1, round(1000 / scale)), "rollout": max(1, round(256 / scale))}


def apply_repeat_defaults(args):
    """Fill every time-based option the command line left out from the decision rhythm."""
    for key, value in repeat_defaults(args.repeat, args.tick_ms).items():
        if getattr(args, key) is None:
            setattr(args, key, value)


def eval_wall_seconds(repeat, tick_ms=16):
    """Wall-clock budget of one timed race: a race takes one policy step per decision, so faster rhythms need longer."""
    scale = (repeat * tick_ms) / (BASE_REPEAT * 16)
    return float(os.environ.get("KART_EVAL_SECONDS", EVAL_WALL_SECONDS)) * max(1.0, 1.0 / scale)


def materially_regressed(outcome, seconds, best, tolerance):
    """Ignore small timing noise; treat unfinished evaluations as regressions once a best exists."""
    return outcome != "finished" or seconds > best + max(1.0, best * tolerance)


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
                 virtual_wall_file="", arc_waste_penalty=0.0, drift_overflow_penalty=0.0, nitro_idle_penalty=0.0,
                 remote=None, expected_obs_dim=160, ksv_start=0.0, weak_start=0.0):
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
        has_v2_penalties = mode != "eval" and bool(arc_waste_penalty or drift_overflow_penalty or nitro_idle_penalty)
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
        if has_v2_penalties:
            # V2+ penalty slots follow ksvStart/weakStart so kart-native's slots 36/37 stay aligned.
            argv += [""] * (fixed + 4 - len(argv))
            argv.extend([str(arc_waste_penalty), str(drift_overflow_penalty), str(nitro_idle_penalty)])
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
        if self.obs_dim != int(expected_obs_dim):
            self.close()
            raise SystemExit(
                f"env server observation dim ({self.obs_dim}) differs from expected ({expected_obs_dim}); refresh the training package"
            )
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
        self._nxt = np.empty((self.total, self.obs_dim), dtype=np.float32)
        self._fin = np.empty((self.total, self.obs_dim), dtype=np.float32)
        self._tail = np.empty((self.total, 6), dtype=np.float32)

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
        stop = len(self.workers) if stop is None else stop
        lo, hi = start * n, stop * n
        nd, nd2 = n * d, 2 * n * d
        for idx in range(start, stop):
            data = self.workers[idx].read(n * (2 * d + 6))
            row = idx * n
            self._nxt[row:row + n] = data[:nd].reshape(n, d)
            self._fin[row:row + n] = data[nd:nd2].reshape(n, d)
            self._tail[row:row + n] = data[nd2:].reshape(n, 6)
        return self._nxt[lo:hi], self._fin[lo:hi], self._tail[lo:hi]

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


GPU_BENCH = BENCH / "gpu"
DEFAULT_GPU_ENVS = 4096
DEFAULT_CPU_ENVS = 16
DEFAULT_GPU_ROLLOUT = 512
DEFAULT_GPU_MINIBATCH = 65536
DEFAULT_CPU_MINIBATCH = 4096
DEFAULT_GPU_EVAL_EVERY = 24
DEFAULT_CPU_EVAL_EVERY = 20
DEFAULT_GPU_EVAL_TIMEOUT = 300.0
DEFAULT_GPU_EVAL_ENVS = 16
CUT_VALUE_CHUNK_SIZE = 65536
_GPU_ENCODE_LUTS = {}
_GPU_SIM_EVENT_POOL = {}


if triton is not None:
    @triton.jit
    def _collect_cut_obs_kernel(
        tail_ptr, tail_stride, final_obs_ptr, final_obs_stride,
        cut_obs_ptr, cut_t_ptr, cut_b_ptr, cut_cnt_ptr,
        step_t, B, F_out, cut_cap,
        BLOCK_D: tl.constexpr,
        OUT_DTYPE_CODE: tl.constexpr,
    ):
        """Sparse capture of done==2 pre-reset single-frame final_obs directly from strided tail[:, 1] (0 copies)."""
        b = tl.program_id(0)
        if b >= B:
            return
        if tl.load(tail_ptr + b * tail_stride + 1) == 2.0:
            slot = tl.atomic_add(cut_cnt_ptr, 1)
            if slot < cut_cap:
                tl.store(cut_t_ptr + slot, step_t)
                tl.store(cut_b_ptr + slot, b)
                d_off = tl.arange(0, BLOCK_D)
                d_mask = d_off < F_out
                vals = tl.load(final_obs_ptr + b * final_obs_stride + d_off, mask=d_mask, other=0.0)
                if OUT_DTYPE_CODE == 1:
                    tl.store(cut_obs_ptr + slot * F_out + d_off, vals.to(tl.bfloat16), mask=d_mask)
                elif OUT_DTYPE_CODE == 2:
                    vals = tl.minimum(tl.maximum(vals, -65504.0), 65504.0)
                    tl.store(cut_obs_ptr + slot * F_out + d_off, vals.to(tl.float16), mask=d_mask)
                else:
                    tl.store(cut_obs_ptr + slot * F_out + d_off, vals.to(tl.float32), mask=d_mask)

    @triton.jit
    def _fused_ret_norm_step_kernel(
        tail_ptr, tail_stride,
        returns_acc_ptr,
        ret_mean_ptr, ret_var_ptr, ret_count_ptr,
        rew_out_ptr, done_out_ptr,
        cur_obs_ptr, cur_obs_stride,
        next_obs_ptr, next_obs_stride,
        final_obs_ptr, final_obs_stride,
        B, gamma, max_ret_cnt,
        drag_drift_penalty, mini_boost_bonus, obs_cur_offset,
        BLOCK_B: tl.constexpr,
        DONE_IS_BOOL: tl.constexpr,
        HAS_V17_SHAPING: tl.constexpr,
    ):
        """Fuse per-step V17 shaping + return-variance Chan update + reward scaling + done reset into 1 Triton launch."""
        offs = tl.arange(0, BLOCK_B)
        B_f64 = tl.full((), B, tl.float64)
        gamma64 = tl.full((), gamma, tl.float64)
        max_cnt64 = tl.full((), max_ret_cnt, tl.float64)

        sum_vec = tl.zeros((BLOCK_B,), dtype=tl.float64)
        for b0 in range(0, B, BLOCK_B):
            b = b0 + offs
            m = b < B
            if HAS_V17_SHAPING:
                r_f32 = tl.load(tail_ptr + b * tail_stride + 0, mask=m, other=0.0).to(tl.float32)
                d_flag = tl.load(tail_ptr + b * tail_stride + 1, mask=m, other=0.0)
                ended_s = d_flag != 0.0
                n_base = b * next_obs_stride + obs_cur_offset
                f_base = b * final_obs_stride + obs_cur_offset
                if drag_drift_penalty > 0.0:
                    dr = tl.where(ended_s, tl.load(final_obs_ptr + f_base + 7, mask=m, other=0.0),
                                  tl.load(next_obs_ptr + n_base + 7, mask=m, other=0.0))
                    dr_s = tl.where(ended_s, tl.load(final_obs_ptr + f_base + 9, mask=m, other=0.0),
                                    tl.load(next_obs_ptr + n_base + 9, mask=m, other=0.0)) * 2.0
                    sl = tl.abs(tl.where(ended_s, tl.load(final_obs_ptr + f_base + 10, mask=m, other=0.0),
                                         tl.load(next_obs_ptr + n_base + 10, mask=m, other=0.0)))
                    sp = tl.where(ended_s, tl.load(final_obs_ptr + f_base + 0, mask=m, other=0.0),
                                  tl.load(next_obs_ptr + n_base + 0, mask=m, other=0.0)) * 216.0
                    over_drag = (dr > 0.5) & (dr_s > 0.55) & ((sl > 0.72) | (sp < 225.0))
                    drag_extra = tl.minimum(tl.maximum(dr_s - 0.55, 0.0), 1.5)
                    r_f32 = r_f32 - tl.where(over_drag, drag_drift_penalty * (1.0 + drag_extra), 0.0)
                if mini_boost_bonus > 0.0:
                    prev_m = tl.load(cur_obs_ptr + b * cur_obs_stride + obs_cur_offset + 16, mask=m, other=0.0) > 0.5
                    cur_m = tl.where(ended_s, tl.load(final_obs_ptr + f_base + 16, mask=m, other=0.0),
                                     tl.load(next_obs_ptr + n_base + 16, mask=m, other=0.0)) > 0.5
                    cur_n = tl.where(ended_s, tl.load(final_obs_ptr + f_base + 17, mask=m, other=0.0),
                                     tl.load(next_obs_ptr + n_base + 17, mask=m, other=0.0)) > 0.5
                    mini_hit = (cur_m & (~prev_m)) | (prev_m & cur_n)
                    r_f32 = r_f32 + tl.where(mini_hit, mini_boost_bonus, 0.0)
                tl.store(rew_out_ptr + b, r_f32, mask=m)
                r = r_f32.to(tl.float64)
            else:
                r = tl.load(tail_ptr + b * tail_stride + 0, mask=m, other=0.0).to(tl.float64)
            acc = tl.load(returns_acc_ptr + b, mask=m, other=0.0) * gamma64 + r
            tl.store(returns_acc_ptr + b, acc, mask=m)
            sum_vec += tl.where(m, acc, 0.0)
        batch_mean = tl.sum(sum_vec, axis=0) / B_f64

        var_vec = tl.zeros((BLOCK_B,), dtype=tl.float64)
        for b0 in range(0, B, BLOCK_B):
            b = b0 + offs
            m = b < B
            acc = tl.load(returns_acc_ptr + b, mask=m, other=0.0)
            diff = tl.where(m, acc - batch_mean, 0.0)
            var_vec += diff * diff
        batch_var = tl.sum(var_vec, axis=0) / B_f64

        old_mean = tl.load(ret_mean_ptr)
        old_var = tl.load(ret_var_ptr)
        old_cnt = tl.load(ret_count_ptr)
        eff_cnt = tl.minimum(old_cnt, max_cnt64)
        total_cnt = eff_cnt + B_f64
        delta_m = batch_mean - old_mean
        new_var = (old_var * eff_cnt + batch_var * B_f64 + (delta_m * delta_m) * (eff_cnt * B_f64 / total_cnt)) / total_cnt
        new_var = tl.maximum(new_var, 1e-12)
        new_mean = old_mean + delta_m * (B_f64 / total_cnt)
        new_cnt = tl.minimum(old_cnt + B_f64, max_cnt64)

        tl.store(ret_mean_ptr, new_mean)
        tl.store(ret_var_ptr, new_var)
        tl.store(ret_count_ptr, new_cnt)
        denom = tl.sqrt(new_var) + 1e-8

        for b0 in range(0, B, BLOCK_B):
            b = b0 + offs
            m = b < B
            if HAS_V17_SHAPING:
                r = tl.load(rew_out_ptr + b, mask=m, other=0.0).to(tl.float64)
            else:
                r = tl.load(tail_ptr + b * tail_stride + 0, mask=m, other=0.0).to(tl.float64)
            d = tl.load(tail_ptr + b * tail_stride + 1, mask=m, other=0.0)
            ended = d != 0.0
            tl.store(rew_out_ptr + b, (r / denom).to(tl.float32), mask=m)
            if DONE_IS_BOOL:
                tl.store(done_out_ptr + b, tl.where(ended, 1, 0).to(tl.uint8), mask=m)
            else:
                tl.store(done_out_ptr + b, tl.where(ended, 1.0, 0.0).to(tl.float32), mask=m)
            tl.store(returns_acc_ptr + b, 0.0, mask=m & ended)

    @triton.jit
    def _fused_gather_norm_obs_kernel(
        obs_ptr, age_ptr, idx_ptr, mean_ptr, denom_ptr, out_ptr,
        B, F_dim, H,
        BLOCK_F: tl.constexpr,
        HAS_AGE: tl.constexpr,
        OUT_BF16: tl.constexpr,
    ):
        """Single-launch Triton kernel fusing single-frame H-history gather + (x - mean)/denom + clamp(-8,8) + cast."""
        row = tl.program_id(0).to(tl.int64)
        k = tl.program_id(1).to(tl.int64)
        flat_i = tl.load(idx_ptr + row).to(tl.int64)
        B64 = tl.full((), B, tl.int64)
        F64 = tl.full((), F_dim, tl.int64)
        H64 = tl.full((), H, tl.int64)
        t_i = flat_i // B64
        b_i = flat_i - t_i * B64
        if HAS_AGE:
            age = tl.load(age_ptr + flat_i).to(tl.int64)
            lag = tl.minimum(k, age)
            src_t = t_i + (H64 - 1) - lag
        else:
            src_t = t_i
        f_offs = tl.arange(0, BLOCK_F).to(tl.int64)
        f_mask = f_offs < F64
        src_off = (src_t * B64 + b_i) * F64 + f_offs
        val = tl.load(obs_ptr + src_off, mask=f_mask, other=0.0).to(tl.float32)
        d_offs = k * F64 + f_offs
        mean = tl.load(mean_ptr + d_offs, mask=f_mask, other=0.0).to(tl.float32)
        denom = tl.load(denom_ptr + d_offs, mask=f_mask, other=1.0).to(tl.float32)
        normed = tl.minimum(tl.maximum((val - mean) / denom, -8.0), 8.0)
        dst_off = row * (H64 * F64) + d_offs
        if OUT_BF16:
            tl.store(out_ptr + dst_off, normed.to(tl.bfloat16), mask=f_mask)
        else:
            tl.store(out_ptr + dst_off, normed, mask=f_mask)

    @triton.jit
    def _fused_dagger_query_kernel(
        obs_ptr, obs_stride,
        pos_ptr, pos_stride, pos_col_z,
        fwd_ptr, fwd_stride, fwd_col_z,
        right_ptr, right_stride, right_col_z,
        vel_ptr, vel_stride,
        sec_ptr,
        tube_prog_ptr, tube_pos_ptr, tube_tan_ptr, n_tube,
        anc_prog_ptr, anc_act_ptr, n_anc,
        out_act_ptr, out_w_ptr,
        B,
        total_target_dist, max_tube_prog, inst_gauge_len, inst_min_usable,
        on_tube_scale, off_tube_scale,
        HAS_SEC: tl.constexpr,
        BLOCK_B: tl.constexpr,
    ):
        """Fused 1-launch GPU Online DAgger teacher labeling directly into (out_act: u8, out_w: f16)."""
        pid = tl.program_id(0)
        b = pid * BLOCK_B + tl.arange(0, BLOCK_B)
        mask = b < B
        b64 = b.to(tl.int64)
        obs_base = b64 * obs_stride

        rem_km = tl.load(obs_ptr + obs_base + 81, mask=mask, other=0.0)
        rem_m = rem_km * 1000.0
        cum_prog = tl.minimum(tl.maximum(total_target_dist - rem_m, 0.0), max_tube_prog)

        px = tl.load(pos_ptr + b64 * pos_stride + 0, mask=mask, other=0.0)
        pz = tl.load(pos_ptr + b64 * pos_stride + pos_col_z, mask=mask, other=0.0)
        fx_raw = tl.load(fwd_ptr + b64 * fwd_stride + 0, mask=mask, other=0.0)
        fz_raw = tl.load(fwd_ptr + b64 * fwd_stride + fwd_col_z, mask=mask, other=1.0)
        rx_raw = tl.load(right_ptr + b64 * right_stride + 0, mask=mask, other=1.0)
        rz_raw = tl.load(right_ptr + b64 * right_stride + right_col_z, mask=mask, other=0.0)
        vx = tl.load(vel_ptr + b64 * vel_stride + 0, mask=mask, other=0.0)
        vy = tl.load(vel_ptr + b64 * vel_stride + 1, mask=mask, other=0.0)
        vz = tl.load(vel_ptr + b64 * vel_stride + 2, mask=mask, other=0.0)

        fn = tl.maximum(tl.sqrt(fx_raw * fx_raw + fz_raw * fz_raw), 1e-5)
        fx = fx_raw / fn
        fz = fz_raw / fn
        rn = tl.maximum(tl.sqrt(rx_raw * rx_raw + rz_raw * rz_raw), 1e-5)
        rx = rx_raw / rn
        rz = rz_raw / rn

        # Binary search tube_prog for idx0 = searchsorted(tube_prog, cum_prog).clamp(0, n_tube - 1)
        lo = tl.zeros((BLOCK_B,), dtype=tl.int32)
        hi = tl.full((BLOCK_B,), 0, dtype=tl.int32) + n_tube
        for _ in tl.static_range(15):
            mid = (lo + hi) >> 1
            m_safe = tl.minimum(mid, n_tube - 1)
            v_mid = tl.load(tube_prog_ptr + m_safe, mask=mask, other=0.0)
            go_right = v_mid < cum_prog
            lo = tl.where(go_right, mid + 1, lo)
            hi = tl.where(go_right, hi, mid)
        idx0 = tl.minimum(lo, n_tube - 1)

        p0x = tl.load(tube_pos_ptr + idx0 * 2 + 0, mask=mask, other=0.0)
        p0z = tl.load(tube_pos_ptr + idx0 * 2 + 1, mask=mask, other=0.0)
        t0x = tl.load(tube_tan_ptr + idx0 * 2 + 0, mask=mask, other=0.0)
        t0z = tl.load(tube_tan_ptr + idx0 * 2 + 1, mask=mask, other=1.0)
        dx0 = p0x - px
        dz0 = p0z - pz
        lat_err_m = tl.sqrt(dx0 * dx0 + dz0 * dz0)

        cross_h = tl.abs(fx * t0z - fz * t0x)
        dot_h = fx * t0x + fz * t0z
        heading_err = tl.where(dot_h < 0.0, 1.0, tl.minimum(tl.maximum(cross_h, 0.0), 1.0))

        spd_mps = tl.sqrt(vx * vx + vy * vy + vz * vz)
        spd_kmh = spd_mps * 3.6
        la_m = tl.where(lat_err_m > 2.2, 13.5, tl.minimum(tl.maximum(12.0 + 0.09 * spd_mps, 13.0), 21.0))
        la_prog = tl.minimum(cum_prog + la_m, max_tube_prog)

        lo2 = tl.zeros((BLOCK_B,), dtype=tl.int32)
        hi2 = tl.full((BLOCK_B,), 0, dtype=tl.int32) + n_tube
        for _ in tl.static_range(15):
            mid2 = (lo2 + hi2) >> 1
            m_safe2 = tl.minimum(mid2, n_tube - 1)
            v_mid2 = tl.load(tube_prog_ptr + m_safe2, mask=mask, other=0.0)
            go_r2 = v_mid2 < la_prog
            lo2 = tl.where(go_r2, mid2 + 1, lo2)
            hi2 = tl.where(go_r2, hi2, mid2)
        idx_la = tl.minimum(lo2, n_tube - 1)

        plax = tl.load(tube_pos_ptr + idx_la * 2 + 0, mask=mask, other=0.0)
        plaz = tl.load(tube_pos_ptr + idx_la * 2 + 1, mask=mask, other=0.0)
        r_dot = (plax - px) * rx + (plaz - pz) * rz

        min_lidar_m = tl.full((BLOCK_B,), 1e9, dtype=tl.float32)
        right_wall_m = tl.full((BLOCK_B,), 1e9, dtype=tl.float32)
        left_wall_m = tl.full((BLOCK_B,), 1e9, dtype=tl.float32)
        for r_i in tl.static_range(11):
            lm = tl.load(obs_ptr + obs_base + (58 + r_i), mask=mask, other=1.0) * 80.0
            min_lidar_m = tl.minimum(min_lidar_m, lm)
            if r_i >= 1 and r_i <= 4:
                right_wall_m = tl.minimum(right_wall_m, lm)
            if r_i >= 6 and r_i <= 9:
                left_wall_m = tl.minimum(left_wall_m, lm)

        wall_bias = tl.where(
            (left_wall_m < 2.8) & (right_wall_m > left_wall_m + 1.5),
            -1.2,
            tl.where((right_wall_m < 2.8) & (left_wall_m > right_wall_m + 1.5), 1.2, 0.0),
        )
        r_dot_safe = r_dot + wall_bias
        steer_thresh = tl.where(lat_err_m > 1.5, 0.14, 0.22)
        pp_steer = tl.where(r_dot_safe > steer_thresh, 1, tl.where(r_dot_safe < -steer_thresh, 2, 0)).to(tl.int32)

        # Binary search anc_prog for a_idx
        loa = tl.zeros((BLOCK_B,), dtype=tl.int32)
        hia = tl.full((BLOCK_B,), 0, dtype=tl.int32) + n_anc
        for _ in tl.static_range(15):
            mida = (loa + hia) >> 1
            m_safea = tl.minimum(mida, n_anc - 1)
            v_mida = tl.load(anc_prog_ptr + m_safea, mask=mask, other=0.0)
            go_ra = v_mida < cum_prog
            loa = tl.where(go_ra, mida + 1, loa)
            hia = tl.where(go_ra, hia, mida)
        a_idx = tl.minimum(loa, n_anc - 1)

        anc_steer = tl.load(anc_act_ptr + a_idx * 5 + 0, mask=mask, other=0).to(tl.int32)
        anc_accel = tl.load(anc_act_ptr + a_idx * 5 + 1, mask=mask, other=1).to(tl.int32)
        anc_drift = tl.load(anc_act_ptr + a_idx * 5 + 2, mask=mask, other=0).to(tl.int32)
        anc_boost = tl.load(anc_act_ptr + a_idx * 5 + 3, mask=mask, other=0).to(tl.int32)
        anc_exceed = tl.load(anc_act_ptr + a_idx * 5 + 4, mask=mask, other=0).to(tl.int32)

        drifting = tl.load(obs_ptr + obs_base + 7, mask=mask, other=0.0) > 0.5
        abs_slip = tl.abs(tl.load(obs_ptr + obs_base + 10, mask=mask, other=0.0))
        boost_gauge = tl.load(obs_ptr + obs_base + 11, mask=mask, other=0.0)
        nitro_v = tl.load(obs_ptr + obs_base + 12, mask=mask, other=0.0)
        has_nitro = nitro_v >= 0.49
        has_two_nitro = nitro_v >= 0.99
        rem_norm = tl.load(obs_ptr + obs_base + 13, mask=mask, other=0.0)
        ps_start = tl.load(obs_ptr + obs_base + 14, mask=mask, other=0.0) > 0.5
        wall_hit = tl.load(obs_ptr + obs_base + 15, mask=mask, other=0.0) > 0.5
        ps_mini = tl.load(obs_ptr + obs_base + 16, mask=mask, other=0.0) > 0.5
        ps_norm_boost = tl.load(obs_ptr + obs_base + 17, mask=mask, other=0.0) > 0.5
        ps_dual_boost = tl.load(obs_ptr + obs_base + 18, mask=mask, other=0.0) > 0.5
        ps_zero = ~(ps_start | ps_mini | ps_norm_boost | ps_dual_boost)
        inst_gauge_val = tl.load(obs_ptr + obs_base + 20, mask=mask, other=0.0) * inst_gauge_len
        inst_active = tl.load(obs_ptr + obs_base + 21, mask=mask, other=0.0) > 0.5
        in_start_win = tl.load(obs_ptr + obs_base + 26, mask=mask, other=0.0) > 0.5
        final_lap = tl.load(obs_ptr + obs_base + 80, mask=mask, other=0.0) > 0.5

        severe_off = (lat_err_m > 2.2) | (heading_err > 0.38) | (min_lidar_m < 2.5) | wall_hit
        mod_off = (~severe_off) & ((lat_err_m > 0.70) | (heading_err > 0.18))
        can_kuaila_pull = drifting & (abs_slip >= 0.10) & (anc_drift == 1) & (lat_err_m < 3.6) & (min_lidar_m > 3.2) & (boost_gauge >= 0.65)

        t_drift = tl.where(
            severe_off,
            tl.where(can_kuaila_pull, 1, 0),
            tl.where(mod_off & (~drifting) & (anc_drift == 0), 0, anc_drift),
        )
        kuaila_mod = mod_off & drifting & (t_drift == 1) & (abs_slip >= 0.10) & (lat_err_m > 1.35) & (boost_gauge >= 0.75)
        t_steer = tl.where(
            severe_off,
            tl.where(can_kuaila_pull, 3, pp_steer),
            tl.where(
                kuaila_mod,
                3,
                tl.where(
                    mod_off & (t_drift == 0),
                    pp_steer,
                    tl.where((t_drift == 0) & (anc_steer == 3), pp_steer, anc_steer),
                ),
            ),
        )

        can_retap = (
            (in_start_win & (ps_zero | ps_start))
            | (ps_zero & (~drifting) & (abs_slip <= 0.85) & ((~has_nitro) | (anc_boost == 0)))
            | (ps_mini & (rem_norm <= 0.08))
            | ((ps_norm_boost | ps_dual_boost) & (rem_norm <= 0.08) & has_nitro)
        )
        t_accel = tl.where((anc_accel == 0) & can_retap & (~severe_off), 0, 1)

        slot_fire_ok = has_nitro & ps_zero & ((~drifting) | (abs_slip <= 0.90))
        anti_cap_fire = has_two_nitro & (boost_gauge >= 0.50) & ps_zero & (~drifting)
        finish_fire = final_lap & (rem_m <= 220.0) & has_nitro & ps_zero & (~drifting)
        dual_arm_ok = ps_norm_boost & (anc_boost == 1)
        t_boost = tl.where((slot_fire_ok & ((anc_boost == 1) | anti_cap_fire | finish_fire)) | dual_arm_ok, 1, 0)

        can_ex_phys = (~inst_active) & (inst_gauge_val >= inst_min_usable)
        ex_useful = (
            ((spd_kmh < 200.0) & (abs_slip <= 1.0))
            | ((abs_slip <= 1.0) & (ps_mini | ps_norm_boost | ps_dual_boost))
            | (final_lap & (rem_m <= 260.0))
        )
        t_exceed = tl.where(
            can_ex_phys & ex_useful & ((anc_exceed == 1) | (spd_kmh < 196.0) | (final_lap & (rem_m <= 240.0))),
            1,
            0,
        )

        off_tube = (lat_err_m > 1.5) | (heading_err > 0.25) | wall_hit
        if HAS_SEC:
            sec_v = tl.load(sec_ptr + b, mask=mask, other=0)
            is_key_sec = ((sec_v >= 18) & (sec_v <= 27)) | ((sec_v >= 43) & (sec_v <= 50)) | (sec_v == 32)
            sec_mul = tl.where(is_key_sec, 1.25, 1.0)
        else:
            sec_mul = 1.0
        lat_c = tl.minimum(tl.maximum(lat_err_m * (1.0 / 3.0), 0.0), 2.0)
        off_w = (1.25 + 0.25 * lat_c) * off_tube_scale
        w = tl.where(off_tube, off_w, on_tube_scale) * sec_mul
        w = tl.where(lat_err_m > 30.0, 0.0, w)

        out_base = b64 * 5
        tl.store(out_act_ptr + out_base + 0, t_steer.to(tl.uint8), mask=mask)
        tl.store(out_act_ptr + out_base + 1, t_accel.to(tl.uint8), mask=mask)
        tl.store(out_act_ptr + out_base + 2, t_drift.to(tl.uint8), mask=mask)
        tl.store(out_act_ptr + out_base + 3, t_boost.to(tl.uint8), mask=mask)
        tl.store(out_act_ptr + out_base + 4, t_exceed.to(tl.uint8), mask=mask)
        tl.store(out_w_ptr + b64, w.to(tl.float16), mask=mask)

    @triton.jit
    def _fused_gae_kernel(
        rew_ptr, done_ptr, val_ptr, last_val_ptr,
        adv_ptr, ret_ptr,
        T, B,
        gamma, lam,
        BLOCK_B: tl.constexpr,
    ):
        pid = tl.program_id(0)
        b = pid * BLOCK_B + tl.arange(0, BLOCK_B)
        mask = b < B
        next_val = tl.load(last_val_ptr + b, mask=mask, other=0.0).to(tl.float32)
        gae = tl.zeros((BLOCK_B,), dtype=tl.float32)
        gl = gamma * lam
        for step in range(T):
            t = T - 1 - step
            off = t * B + b
            r = tl.load(rew_ptr + off, mask=mask, other=0.0).to(tl.float32)
            d = tl.load(done_ptr + off, mask=mask, other=0).to(tl.float32)
            v = tl.load(val_ptr + off, mask=mask, other=0.0).to(tl.float32)
            alive = 1.0 - d
            delta = r + gamma * next_val * alive - v
            gae = delta + gl * alive * gae
            tl.store(adv_ptr + off, gae, mask=mask)
            tl.store(ret_ptr + off, gae + v, mask=mask)
            next_val = v


def compute_gae(rew_buf, done_buf, val_buf, last_value, gamma, lam, fused=True):
    """Compute GAE advantages and value targets; uses a single fused Triton kernel on CUDA."""
    T, B = rew_buf.shape
    if fused and triton is not None and rew_buf.is_cuda:
        rew_c = rew_buf.contiguous()
        done_c = done_buf.contiguous()
        done_arg = done_c.view(torch.uint8) if done_c.dtype == torch.bool else done_c
        val_c = val_buf.contiguous()
        last_c = last_value.contiguous()
        adv = torch.empty((T, B), dtype=torch.float32, device=rew_c.device)
        ret = torch.empty((T, B), dtype=torch.float32, device=rew_c.device)
        block_b = 256 if B >= 256 else max(32, 1 << (B - 1).bit_length())
        grid = (triton.cdiv(B, block_b),)
        _fused_gae_kernel[grid](
            rew_c, done_arg, val_c, last_c,
            adv, ret,
            T, B,
            float(gamma), float(lam),
            BLOCK_B=block_b,
        )
        return adv, ret
    adv = torch.zeros(T, B, device=rew_buf.device, dtype=torch.float32)
    gae = torch.zeros(B, device=rew_buf.device, dtype=torch.float32)
    for t in reversed(range(T)):
        next_value = last_value if t == T - 1 else val_buf[t + 1]
        alive = 1.0 - done_buf[t].to(torch.float32)
        delta = rew_buf[t] + gamma * next_value * alive - val_buf[t]
        gae = delta + gamma * lam * alive * gae
        adv[t] = gae
    ret = adv + val_buf
    return adv, ret


def make_adam(params, lr, device, fused=True):
    """Create Adam optimizer, defaulting to CUDA fused=True when enabled."""
    use_fused = bool(fused and isinstance(device, torch.device) and device.type == "cuda")
    if use_fused:
        try:
            return torch.optim.Adam(params, lr=lr, eps=1e-5, fused=True)
        except (RuntimeError, TypeError):
            pass
    return torch.optim.Adam(params, lr=lr, eps=1e-5)


def load_adam_state(optim, optim_state, device, fused=True):
    """Load an Adam state_dict cleanly across fused <-> unfused and CPU <-> CUDA transitions."""
    if not optim_state:
        return
    optim.load_state_dict(optim_state)
    use_fused = bool(fused and isinstance(device, torch.device) and device.type == "cuda")
    for group in optim.param_groups:
        if "fused" in group:
            group["fused"] = use_fused
    step_dev = device if use_fused else torch.device("cpu")
    for st in optim.state.values():
        if isinstance(st, dict) and isinstance(st.get("step"), torch.Tensor):
            st["step"] = st["step"].to(device=step_dev, dtype=torch.float32)


def _cli_has_flag(argv, *names):
    for arg in argv:
        for name in names:
            if arg == name or arg.startswith(f"{name}="):
                return True
    return False


def _gpu_map_is_supported(map_id):
    if not (GPU_BENCH / "m4").is_dir():
        return False
    try:
        assert_gpu_map_supported(map_id)
        return True
    except SystemExit:
        return False


def resolve_gpu_env(requested, environ=None, *, cpu_env=False, map_id=None,
                    remote_workers=0, sim_for="", auto_load=False, requested_device="auto"):
    """Whether training runs the in-process Zero-Copy CUDA GpuVecEnv instead of subprocess workers.

    V16.0 defaults to CUDA GpuVecEnv whenever CUDA is available and the map has static GPU geometry,
    while honoring explicit opt-outs (--cpu-env, --no-gpu-env, KART_GPU_ENV=0, --device cpu/mps,
    or CPU-only pool flags like --remote-workers/--sim-for/--auto-load).
    """
    if cpu_env:
        return False
    if requested is not None:
        return bool(requested)
    environ = os.environ if environ is None else environ
    env_flag = str(environ.get("KART_GPU_ENV", "")).strip().lower()
    if env_flag in ("0", "false", "no", "off"):
        return False
    if env_flag in ("1", "true", "yes", "on"):
        return True
    if requested_device in ("cpu", "mps"):
        return False
    if requested_device == "auto" and environ.get("KART_TRAIN_DEVICE") in ("cpu", "mps"):
        return False
    if remote_workers or sim_for or auto_load:
        return False
    if not torch.cuda.is_available() or not (GPU_BENCH / "m4").is_dir():
        return False
    if map_id is not None and not _gpu_map_is_supported(map_id):
        return False
    return True


def resolve_gpu_envs(envs, argv=None):
    """Total parallel GPU environments: honour an explicit --envs flag, else default to 4096."""
    argv = sys.argv[1:] if argv is None else argv
    explicit = _cli_has_flag(argv, "--envs")
    return int(envs) if explicit and envs is not None else DEFAULT_GPU_ENVS


def apply_v16_defaults(args, argv=None):
    """Resolve smart V16.0 GPU vs CPU fallback defaults for parameters omitted on CLI."""
    argv = sys.argv[1:] if argv is None else argv
    if getattr(args, "allow_brake", False):
        args.mask_brake = False
    if getattr(args, "strict_kl", False):
        args.fast_kl = False
    elif getattr(args, "fast_kl", None) is None:
        args.fast_kl = bool(args.gpu_env)
    if args.gpu_env:
        args.envs = resolve_gpu_envs(args.envs, argv)
        if args.rollout is None and not _cli_has_flag(argv, "--rollout"):
            args.rollout = DEFAULT_GPU_ROLLOUT
        if args.minibatch is None and not _cli_has_flag(argv, "--minibatch"):
            args.minibatch = DEFAULT_GPU_MINIBATCH
        if args.eval_every is None and not _cli_has_flag(argv, "--eval-every"):
            args.eval_every = DEFAULT_GPU_EVAL_EVERY
        if args.eval_timeout is None and not _cli_has_flag(argv, "--eval-timeout"):
            args.eval_timeout = DEFAULT_GPU_EVAL_TIMEOUT
        if args.torch_threads is None and not _cli_has_flag(argv, "--torch-threads"):
            args.torch_threads = 1
        if args.inference_threads is None and not _cli_has_flag(argv, "--inference-threads"):
            args.inference_threads = 1
        if getattr(args, "eval_envs", None) is None and not _cli_has_flag(argv, "--eval-envs"):
            args.eval_envs = DEFAULT_GPU_EVAL_ENVS
        if args.async_update is None:
            args.async_update = True
    else:
        if args.envs is None:
            args.envs = DEFAULT_CPU_ENVS
        if args.minibatch is None:
            args.minibatch = DEFAULT_CPU_MINIBATCH
        if args.eval_every is None:
            args.eval_every = DEFAULT_CPU_EVAL_EVERY
        if args.torch_threads is None:
            args.torch_threads = 0
        if args.inference_threads is None:
            args.inference_threads = 0
        if getattr(args, "eval_envs", None) is None:
            args.eval_envs = 1
        if args.async_update is None:
            args.async_update = False
    apply_repeat_defaults(args)
    total_batch = max(1, int(args.rollout) * int(args.envs) * (1 if args.gpu_env else max(1, int(args.workers) + int(args.remote_workers))))
    if not _cli_has_flag(argv, "--minibatch"):
        args.minibatch = min(int(args.minibatch), total_batch)
    args.minibatch = max(1, int(args.minibatch))
    args.eval_envs = max(1, int(args.eval_envs))
    return args


def _ensure_gpu_imports():
    m4 = GPU_BENCH / "m4"
    if not m4.is_dir():
        raise SystemExit("--gpu-env requires webclone/bench/gpu/m4 (run from a full checkout)")
    for folder in (m4, GPU_BENCH / "m3", GPU_BENCH / "m2", GPU_BENCH):
        entry = str(folder)
        if entry not in sys.path:
            sys.path.insert(0, entry)


def assert_gpu_map_supported(map_id):
    """Refuse dynamic-obstacle and rail maps upfront before creating run folders or assets."""
    _ensure_gpu_imports()
    from blocklist import assert_supported
    return assert_supported(map_id)


def _accepts_kwargs(target, candidates):
    """Pass every supported keyword parameter without dropping options across minor signature aliases."""
    import dataclasses
    import inspect
    if dataclasses.is_dataclass(target):
        allowed = {field.name for field in dataclasses.fields(target)}
        return {k: v for k, v in candidates.items() if k in allowed}
    sig = inspect.signature(target)
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
        return dict(candidates)
    return {k: v for k, v in candidates.items() if k in sig.parameters}


def make_gpu_vec_env(args, track, race_setting, virtual_wall_file, mode="train", envs=None, seed=None,
                     max_steps=None, official=None, device="cuda"):
    """Build an in-process Zero-Copy GpuVecEnv backed by cached track/kart GPU assets."""
    base_id = assert_gpu_map_supported(args.map)
    from gpu_assets import ensure_gpu_assets
    from gpu_vec_env import GpuVecEnv
    from rl_ref import RlOptions

    eval_mode = mode == "eval"
    tick_s = args.tick_ms / 1000.0
    n_envs = int((DEFAULT_GPU_ENVS if args.envs is None else args.envs) if envs is None else envs)
    env_seed = int((args.seed * 100 if not eval_mode else 999) if seed is None else seed)
    steps_limit = int((args.episode_steps if not eval_mode else int(300 / (args.repeat * tick_s)))
                      if max_steps is None else max_steps)
    official_prob = 1.0 if eval_mode else float(args.official if official is None else official)
    race_booster = bool(race_options.booster(race_setting[0]))
    race_speed = int(race_options.speed(*race_setting))
    race_version = race_setting[1]
    kart_build_code = race_options.build_of(race_setting)
    vw_path = str(virtual_wall_file) if virtual_wall_file else ""
    shortcut_walls = bool(args.shortcut_walls and not eval_mode)
    effective_laps = int(args.laps) if (eval_mode or args.finish_aware) else 1_000_000
    allow_surfaces = tuple(s for s in os.environ.get("KART_EXPERIMENTAL_ROUTE_SURFACES", "").split(",") if s)

    asset_kwargs = _accepts_kwargs(ensure_gpu_assets, {
        "param": "practiceV1-param.xml",
        "tick_ms": int(args.tick_ms),
        "kart": int(args.kart),
        "kart_explicit": any(arg == "--kart" or arg.startswith("--kart=") for arg in sys.argv[1:]),
        "kart_item_id": int(args.kart),
        "kart_build": kart_build_code,
        "race_booster": race_booster,
        "booster": race_booster,
        "race_speed": race_speed,
        "speed_grade": race_speed,
        "race_version": race_version,
        "version": race_version,
        "laps": effective_laps,
        "mode": mode,
        "equal_branches": bool(args.equal_branch_progress),
        "equal_branch_progress": bool(args.equal_branch_progress),
        "shortcut_walls": shortcut_walls,
        "virtual_walls": vw_path,
        "allow_route_surfaces": allow_surfaces,
    })
    assets = ensure_gpu_assets(base_id, **asset_kwargs)

    start_sec = int(args.start_section) if int(args.start_section) >= 0 else None
    opt_kwargs = _accepts_kwargs(RlOptions, {
        "repeat": int(args.repeat),
        "tick_ms": int(args.tick_ms),
        "max_steps": steps_limit,
        "official_prob": official_prob,
        "laps": effective_laps,
        "seed": env_seed,
        "mode": mode,
        "gauge_reward": float(args.gauge_reward if not eval_mode else 0.0),
        "flying_start": bool(args.flying_start and not eval_mode),
        "wall_penalty": float(args.wall_penalty),
        "start_section": start_sec if not eval_mode else None,
        "kart": int(args.kart),
        "kart_item_id": int(args.kart),
        "kart_build": kart_build_code,
        "race_booster": race_booster,
        "race_speed": race_speed,
        "race_version": race_version,
        "local_wall_penalty": float(args.local_wall_penalty),
        "local_section_start": int(args.local_section_start),
        "local_section_end": int(args.local_section_end),
        "equal_branches": bool(args.equal_branch_progress),
        "equal_branch_progress": bool(args.equal_branch_progress),
        "wall_speed_penalty": float(args.wall_speed_penalty if not eval_mode else 0.0),
        "finish_aware": bool(args.finish_aware),
        "finish_drift_guard": bool(args.finish_drift_guard),
        "mini_boost_reward": float(args.mini_boost_reward if not eval_mode else 0.0),
        "low_speed_exceed_reward": float(args.low_speed_exceed_reward if not eval_mode else 0.0),
        "reverse_start": bool(args.reverse_start and not eval_mode),
        "shortcut_reward": float(args.shortcut_reward),
        "shortcut_penalty": float(args.shortcut_penalty),
        "shortcut_practice": float(args.shortcut_practice),
        "shortcut_walls": shortcut_walls,
        "ksv_reference": str(args.ksv_reference) if (args.ksv_reference and not eval_mode) else None,
        "ksv_time_reward": float(args.ksv_time_reward if not eval_mode else 0.0),
        "ksv_route_reward": float(args.ksv_route_reward if not eval_mode else 0.0),
        "virtual_walls": vw_path,
        "arc_waste_penalty": float(args.arc_waste_penalty if not eval_mode else 0.0),
        "drift_overflow_penalty": float(args.drift_overflow_penalty if not eval_mode else 0.0),
        "nitro_idle_penalty": float(args.nitro_idle_penalty if not eval_mode else 0.0),
        "time_penalty": float(getattr(args, "time_penalty", 0.0) if not eval_mode else 0.0),
        "obs_v2": bool(getattr(args, "obs_v2", False)),
        "hist_frames": int(getattr(args, "hist_frames", 1) or 1),
    })
    options = RlOptions(**opt_kwargs)

    dev = str(device) if isinstance(device, torch.device) else device
    gpu_env_extra = {
        "obs_v2": bool(getattr(args, "obs_v2", False)),
        "hist_frames": int(getattr(args, "hist_frames", 1) or 1),
    }
    if hasattr(GpuVecEnv, "from_assets"):
        extra = _accepts_kwargs(GpuVecEnv.from_assets, gpu_env_extra)
        return GpuVecEnv.from_assets(assets, options=options, envs=n_envs, device=dev, **extra)
    from live_queries import Scene
    from ray_grid import RayGrid
    from track_meta import TrackMeta
    get = (lambda k: assets[k]) if isinstance(assets, dict) else (lambda k: getattr(assets, k))
    init_path = get("init") if (isinstance(assets, dict) and "init" in assets) or hasattr(assets, "init") else get("trace")
    meta = TrackMeta(str(get("meta")))
    tris_path, cells_path = str(get("tris")), str(get("cells"))
    extra = _accepts_kwargs(GpuVecEnv.__init__, gpu_env_extra)
    return GpuVecEnv(str(init_path), meta, Scene(tris_path, cells_path), RayGrid(tris_path, cells_path),
                     options=options, envs=n_envs, device=dev, **extra)


def choose_device(requested, racing=False, environ=None, gpu_env=False):
    """The device the network is updated on. `auto` is CUDA, else the Apple GPU (training only), else the CPU.

    KART_TRAIN_DEVICE=cpu|cuda|mps replaces `auto`, e.g. to keep the trainings the panel starts on the CPU.
    When `gpu_env` is enabled, both simulation and policy stay on CUDA for Zero-Copy tensor rollouts.
    """
    environ = os.environ if environ is None else environ
    if gpu_env:
        if requested in ("cpu", "mps"):
            raise SystemExit(f"--gpu-env requires CUDA, but --device {requested} was requested")
        if not torch.cuda.is_available():
            raise SystemExit("--gpu-env requested, but CUDA is not available")
        return torch.device("cuda")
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


class ResMLPBlock(nn.Module):
    """Pre-LN SiLU Residual Block aligned verbatim to V17.0 [contract-v17] (#232)."""

    def __init__(self, hidden: int, ln_eps: float = 1e-5):
        super().__init__()
        self.ln = nn.LayerNorm(hidden, eps=ln_eps)
        self.fc1 = nn.Linear(hidden, hidden)
        self.fc2 = nn.Linear(hidden, hidden)
        nn.init.orthogonal_(self.fc1.weight, 2 ** 0.5)
        nn.init.zeros_(self.fc1.bias)
        nn.init.orthogonal_(self.fc2.weight, 0.5)
        nn.init.zeros_(self.fc2.bias)

    def forward(self, h: torch.Tensor) -> torch.Tensor:
        return h + self.fc2(F.silu(self.fc1(self.ln(h))))


class ResMLPNet(nn.Module):
    """V17.0 Pre-LN ResMLP-512 backbone: inProj(Linear+LN+SiLU) -> 2x ResBlock -> outNorm -> head."""

    def __init__(self, inp: int, hidden: int, out: int, out_gain: float, num_blocks: int = 2, ln_eps: float = 1e-5):
        super().__init__()
        self.ln_eps = float(ln_eps)
        self.hidden = int(hidden)
        self.in_linear = nn.Linear(inp, hidden)
        self.in_ln = nn.LayerNorm(hidden, eps=ln_eps)
        self.blocks = nn.ModuleList([ResMLPBlock(hidden, ln_eps=ln_eps) for _ in range(num_blocks)])
        self.out_ln = nn.LayerNorm(hidden, eps=ln_eps)
        self.head = nn.Linear(hidden, out)
        nn.init.orthogonal_(self.in_linear.weight, 2 ** 0.5)
        nn.init.zeros_(self.in_linear.bias)
        nn.init.orthogonal_(self.head.weight, out_gain)
        nn.init.zeros_(self.head.bias)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = F.silu(self.in_ln(self.in_linear(x)))
        for blk in self.blocks:
            h = blk(h)
        return self.head(self.out_ln(h))


def joint_heads_for(mask_brake: bool = True, reverse_start: bool = False) -> list[int]:
    """V17.0 joint action heads (#232): [8, 4, 2] when brake is masked, else [8, 6, 2]."""
    return [8, 4, 2] if (mask_brake and not reverse_start) else [8, 6, 2]


def decode_joint_to_5head(joint_action: torch.Tensor, ab_size: int = 4) -> torch.Tensor:
    """Decode V17 joint action (..., 3) [steer_drift, accel_boost, exceed] -> standard 5-head (..., 5)."""
    sd = joint_action[..., 0]
    ab = joint_action[..., 1]
    ex = joint_action[..., 2]
    steer = sd & 3
    drift = sd >> 2
    if int(ab_size) == 4:
        accel = ab & 1
        boost = ab >> 1
    else:
        accel = torch.remainder(ab, 3)
        boost = torch.div(ab, 3, rounding_mode="floor")
    return torch.stack((steer, accel, drift, boost, ex), dim=-1)


def encode_5head_to_joint(act_5h: torch.Tensor, ab_size: int = 4) -> torch.Tensor:
    """Encode standard 5-head (..., 5) -> V17 joint action (..., 3) [steer_drift, accel_boost, exceed]."""
    sd = act_5h[..., 0] + 4 * act_5h[..., 2]
    if int(ab_size) == 4:
        ac = (act_5h[..., 1] >= 1).to(act_5h.dtype)
        ab = ac + 2 * act_5h[..., 3]
    else:
        ab = act_5h[..., 1] + 3 * act_5h[..., 3]
    ex = act_5h[..., 4]
    return torch.stack((sd, ab, ex), dim=-1)


class Policy(nn.Module):
    def __init__(self, obs_dim, hidden=256, heads=None, reverse_start=False, mask_brake=False,
                 arch="mlp256", action_mode="factorized", obs_v2=False, hist_frames=1, frame_obs_dim=None):
        super().__init__()
        self.arch = "resmlp512" if str(arch or "mlp256").lower() in ("resmlp512", "resmlp") else "mlp256"
        self.action_mode = "joint" if str(action_mode or "factorized").lower() == "joint" else "factorized"
        self.obs_v2 = bool(obs_v2)
        self.hist_frames = max(1, int(hist_frames or 1))
        self.frame_obs_dim = int(frame_obs_dim) if frame_obs_dim else (int(obs_dim) // self.hist_frames)
        self.hidden = int(hidden)
        self.mask_brake = bool(mask_brake and not reverse_start)
        if heads is not None:
            self.heads = list(heads)
        elif self.action_mode == "joint":
            self.heads = joint_heads_for(mask_brake=self.mask_brake, reverse_start=reverse_start)
        else:
            self.heads = list(HEADS)

        if self.arch == "resmlp512":
            self.actor = ResMLPNet(obs_dim, self.hidden, sum(self.heads), 0.01, num_blocks=2, ln_eps=1e-5)
            self.critic = ResMLPNet(obs_dim, self.hidden, 1, 1.0, num_blocks=2, ln_eps=1e-5)
        else:
            self.actor = mlp(obs_dim, self.hidden, sum(self.heads), 0.01)
            self.critic = mlp(obs_dim, self.hidden, 1, 1.0)

        # Start out mostly holding forward, rarely drifting or boosting: a kart that never moves learns nothing.
        with torch.no_grad():
            head_layer = self.actor.head if isinstance(self.actor, ResMLPNet) else self.actor[-1]
            if self.action_mode == "joint":
                # sd: [0:none, 1:L, 2:R, 3:no-shift L+R (suppressed), 4..6:drift, 7:Kuaila L+R+Shift]
                sd_bias = [0.6, 0.2, 0.2, -6.0, -0.8, -0.6, -0.6, -2.2]
                if self.heads[1] == 4:
                    # ab: [0:retap, 1:up, 2:retap+boost, 3:up+boost]
                    ab_bias = [-0.5, 1.5, -1.2, 0.2]
                else:
                    # ab (6): accel(0,1,2) + 3*boost(0,1)
                    ab_bias = ([-0.5, -1.0, 1.5, -1.5, -1.5, 0.5] if reverse_start
                               else [-0.5, 1.5, -4.0, -1.2, 0.2, -4.0])
                ex_bias = [0.75, -0.75]
                head_layer.bias.copy_(torch.tensor(sd_bias + ab_bias + ex_bias, dtype=head_layer.bias.dtype))
            else:
                steer_bias = [0, 0, 0] + ([-4.6] if self.heads[0] == 4 else [])
                accel_bias = [-0.5, -1.0, 1.5] if reverse_start else [0, 1.5, -0.5]
                head_layer.bias.copy_(torch.tensor(steer_bias + accel_bias + [0.75, -0.75, 0.5, -0.5, 0.75, -0.75]))

        self.register_buffer("obs_mean", torch.zeros(obs_dim))
        self.register_buffer("obs_var", torch.ones(obs_dim))
        self.register_buffer("obs_count", torch.tensor(1e-4))
        max_h = max(self.heads)
        idx, invalid, mask, offset = [], [], [], 0
        for hi, h in enumerate(self.heads):
            idx.extend(offset + min(c, h - 1) for c in range(max_h))
            bad = []
            for c in range(max_h):
                is_bad = c >= h
                if not is_bad and self.mask_brake:
                    if self.action_mode == "factorized" and hi == 1 and c == 2:
                        is_bad = True
                    elif self.action_mode == "joint" and hi == 1 and h == 6 and c in (2, 5):
                        is_bad = True
                if not is_bad and self.action_mode == "joint" and hi == 0 and c == 3:
                    # Hard-mask illegal non-drift L+R grip-lock in V17 joint steer_drift head!
                    is_bad = True
                bad.append(is_bad)
            invalid.append(bad)
            mask.append([float("-inf") if b else 0.0 for b in bad])
            offset += h
        self.register_buffer("_head_idx_flat", torch.tensor(idx, dtype=torch.long), persistent=False)
        self.register_buffer("_head_invalid", torch.tensor(invalid, dtype=torch.bool), persistent=False)
        self.register_buffer("_head_mask", torch.tensor(mask, dtype=torch.float32), persistent=False)
        if self.mask_brake or self.action_mode == "joint":
            self.suppress_brake_logit()

    def decode_to_env_action(self, choice: torch.Tensor) -> torch.Tensor:
        """Convert policy head choices to standard 5-head [steer, accel, drift, boost, exceed] for env.step()."""
        if self.action_mode == "joint":
            return decode_joint_to_5head(choice, ab_size=self.heads[1])
        return choice

    def suppress_brake_logit(self):
        """Suppress dead brake / illegal grip-lock rows so unmasked live-driver.ts matches bit-for-bit."""
        head_layer = self.actor.head if isinstance(self.actor, ResMLPNet) else self.actor[-1]
        with torch.no_grad():
            if self.action_mode == "joint":
                # Always suppress illegal sd=3 (no-Shift L+R)
                head_layer.weight[3].zero_()
                head_layer.bias[3].fill_(-1e4)
                if self.mask_brake and self.heads[1] == 6:
                    for row in (self.heads[0] + 2, self.heads[0] + 5):
                        head_layer.weight[row].zero_()
                        head_layer.bias[row].fill_(-1e4)
            elif self.mask_brake:
                row = self.heads[0] + 2
                head_layer.weight[row].zero_()
                head_layer.bias[row].fill_(-1e4)

    @staticmethod
    def _chunked_mean_var_f64(obs, chunk_size=16384):
        """Exact float64 population mean & variance via chunked Chan parallel merge (peak ~0.26 GiB on 108-SM A100 <= 0.35 GiB @ 704d)."""
        n_total = int(obs.shape[0])
        chunk = max(1, min(int(chunk_size), n_total))
        c64_buf = torch.empty((chunk, *obs.shape[1:]), dtype=torch.float64, device=obs.device)
        batch_mean = None
        batch_m2 = None
        batch_n = 0.0
        for i0 in range(0, n_total, chunk):
            i1 = min(n_total, i0 + chunk)
            c_len = i1 - i0
            c64 = c64_buf[:c_len]
            c64.copy_(obs[i0:i1])
            c_n = float(c_len)
            c_mean = c64.mean(0)
            c64.sub_(c_mean).square_()
            c_m2 = c64.sum(0)
            if batch_mean is None:
                batch_mean = c_mean
                batch_m2 = c_m2
                batch_n = c_n
            else:
                new_n = batch_n + c_n
                d = c_mean - batch_mean
                batch_mean = batch_mean + d * (c_n / new_n)
                batch_m2 = batch_m2 + c_m2 + d.square() * (batch_n * c_n / new_n)
                batch_n = new_n
        del c64_buf
        return batch_mean, batch_m2 / batch_n, batch_n

    @torch.no_grad()
    def merge_norm_stats(self, mean_f64, var_f64, count_f64):
        """Merge float64 (mean, population var, count) into obs_mean/obs_var/obs_count.

        Accepts either full obs_dim or single-frame frame_obs_dim (broadcast across hist_frames).
        """
        count = float(count_f64)
        if count <= 0.0:
            return
        mean = mean_f64.to(device=self.obs_mean.device, dtype=torch.float64)
        var = var_f64.to(device=self.obs_var.device, dtype=torch.float64)
        if mean.shape[0] != self.obs_mean.shape[0]:
            if mean.shape[0] == self.frame_obs_dim and self.obs_mean.shape[0] == self.frame_obs_dim * self.hist_frames:
                mean = mean.repeat(self.hist_frames)
                var = var.repeat(self.hist_frames)
            else:
                raise ValueError(f"norm stats dim {mean.shape[0]} != obs_mean dim {self.obs_mean.shape[0]}")
        old_mean = self.obs_mean.to(torch.float64)
        old_var = self.obs_var.to(torch.float64)
        old_count = self.obs_count.to(torch.float64)
        delta = mean - old_mean
        total = old_count + count
        new_var = (old_var * old_count + var * count + delta.square() * old_count * count / total) / total
        new_mean = old_mean + delta * (count / total)
        self.obs_var.copy_(new_var.clamp_min(1e-12).to(self.obs_var.dtype))
        self.obs_mean.copy_(new_mean.to(self.obs_mean.dtype))
        self.obs_count.copy_(total.to(self.obs_count.dtype))

    @torch.no_grad()
    def update_norm(self, obs, chunk_size=16384):
        # Compute Chan's parallel mean/variance in float64 (population var, correction=0)
        # in fixed-size row chunks so multi-million-row rollouts never allocate a multi-GiB
        # full float64 copy while staying mathematically equivalent (<1e-12) to full float64.
        if int(obs.shape[0]) <= 0:
            return
        mean, var, count = self._chunked_mean_var_f64(obs, chunk_size=chunk_size)
        self.merge_norm_stats(mean, var, count)

    def norm(self, obs):
        return ((obs - self.obs_mean) / (self.obs_var.sqrt() + 1e-6)).clamp(-8, 8)

    def dists(self, x):
        # Argument validation forces a GPU sync per head on every call; the logits come straight from the network.
        return [torch.distributions.Categorical(logits=part, validate_args=False)
                for part in self.actor(x).split(self.heads, dim=-1)]

    def _actor_logits_fp32(self, x, use_amp=False):
        if use_amp:
            with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                logits = self.actor(x)
            return logits.float()
        return self.actor(x)

    def _critic_value_fp32(self, x, use_amp=False):
        if use_amp:
            with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                val = self.critic(x)
            return val.float().squeeze(-1)
        return self.critic(x).squeeze(-1)

    def _masked_logits(self, x, use_amp=False):
        logits = self._actor_logits_fp32(x, use_amp=use_amp)
        return logits.index_select(-1, self._head_idx_flat).view(*logits.shape[:-1], len(self.heads), -1) + self._head_mask

    @torch.inference_mode()
    def act(self, obs, deterministic=False, use_amp=False):
        x = self.norm(obs)
        # Same distribution as Categorical(...).sample(), vectorized across all heads at once:
        # Gumbel-max sampling over masked log-softmax logits. Acting runs once per decision, so its overhead matters.
        padded = self._masked_logits(x, use_amp=use_amp)
        log_probs = padded.log_softmax(-1)
        if deterministic:
            choice = padded.argmax(-1)
        else:
            noise = torch.empty_like(log_probs).exponential_().clamp_min_(1e-38).log_()
            choice = (log_probs - noise).masked_fill_(self._head_invalid, float("-inf")).argmax(-1)
        logp = log_probs.gather(-1, choice.unsqueeze(-1)).squeeze(-1).sum(-1)
        return choice, logp, self._critic_value_fp32(x, use_amp=use_amp)

    @torch.inference_mode()
    def act_eval(self, obs, deterministic=False):
        """Actor-only inference for timed races (skips critic, log_softmax, and gather)."""
        padded = self._masked_logits(self.norm(obs))
        if deterministic:
            return padded.argmax(-1)
        log_probs = padded.log_softmax(-1)
        noise = torch.empty_like(log_probs).exponential_().clamp_min_(1e-38).log_()
        return (log_probs - noise).masked_fill_(self._head_invalid, float("-inf")).argmax(-1)

    @torch.inference_mode()
    def act_eval_mixed(self, obs, det_mask):
        """Batched eval inference: slots with det_mask=True act deterministically, others sample."""
        padded = self._masked_logits(self.norm(obs))
        det_choice = padded.argmax(-1)
        log_probs = padded.log_softmax(-1)
        noise = torch.empty_like(log_probs).exponential_().clamp_min_(1e-38).log_()
        smp_choice = (log_probs - noise).masked_fill_(self._head_invalid, float("-inf")).argmax(-1)
        return torch.where(det_mask.unsqueeze(-1), det_choice, smp_choice)

    def cpu_eval_actor(self):
        """Lightweight CPU snapshot of actor + norm buffers for zero-PCIe batch-1 Node eval."""
        clone = Policy.__new__(Policy)
        nn.Module.__init__(clone)
        clone.arch = self.arch
        clone.action_mode = self.action_mode
        clone.obs_v2 = self.obs_v2
        clone.hist_frames = self.hist_frames
        clone.frame_obs_dim = self.frame_obs_dim
        clone.hidden = self.hidden
        clone.heads = list(self.heads)
        clone.mask_brake = self.mask_brake
        clone.actor = copy.deepcopy(self.actor).to("cpu")
        clone.register_buffer("obs_mean", self.obs_mean.detach().to("cpu"))
        clone.register_buffer("obs_var", self.obs_var.detach().to("cpu"))
        clone.register_buffer("_head_idx_flat", self._head_idx_flat.detach().to("cpu"), persistent=False)
        clone.register_buffer("_head_invalid", self._head_invalid.detach().to("cpu"), persistent=False)
        clone.register_buffer("_head_mask", self._head_mask.detach().to("cpu"), persistent=False)
        return clone

    @torch.inference_mode()
    def value(self, obs, use_amp=False):
        return self._critic_value_fp32(self.norm(obs), use_amp=use_amp)

    def log_prob_normed(self, x, action, use_amp=False):
        log_probs = self._masked_logits(x, use_amp=use_amp).log_softmax(-1)
        return log_probs.gather(-1, action.unsqueeze(-1)).squeeze(-1).sum(-1)

    def action_log_probs_normed(self, x, use_amp=False):
        return self._masked_logits(x, use_amp=use_amp).log_softmax(-1)

    def kl_from_log_probs(self, log_probs, ref_log_probs):
        """Exact analytical D_KL(pi_theta || pi_ref) summed across action heads, averaged over batch."""
        p = log_probs.exp().masked_fill(self._head_invalid, 0.0)
        diff = (log_probs - ref_log_probs).masked_fill(self._head_invalid, 0.0)
        return (p * diff).sum((-1, -2)).mean()

    def distill_kl_from_logits(self, student_masked_logits, teacher_probs, temp=1.2):
        """Temperature-scaled forward KL: T^2 * KL(p_teacher || softmax(z_student / T)) summed across heads."""
        t = max(0.05, float(temp))
        log_s_t = (student_masked_logits / t).log_softmax(-1).masked_fill(self._head_invalid, 0.0)
        t_p = teacher_probs.masked_fill(self._head_invalid, 0.0)
        log_t_p = t_p.clamp_min(1e-12).log().masked_fill(self._head_invalid, 0.0)
        return (t * t) * (t_p * (log_t_p - log_s_t)).sum((-1, -2)).mean()

    def dagger_ce_from_log_probs(self, log_probs, teacher_act_5h, teacher_w):
        """Weighted multi-head cross-entropy against 5-head teacher targets for both joint & factorized heads."""
        t5 = teacher_act_5h.to(torch.long)
        if self.action_mode == "joint":
            target = encode_5head_to_joint(t5, ab_size=self.heads[1])
            # Defensive guard: never index hard-masked sd=3 or brake rows (-inf log_prob -> NaN)
            sd = target[:, 0].clamp(0, self.heads[0] - 1)
            sd = torch.where(sd == 3, torch.zeros_like(sd), sd)
            ab = target[:, 1].clamp(0, self.heads[1] - 1)
            if self.mask_brake and self.heads[1] == 6:
                ab = torch.where(ab == 2, torch.ones_like(ab), torch.where(ab == 5, torch.full_like(ab, 4), ab))
            ex = target[:, 2].clamp(0, self.heads[2] - 1)
            target = torch.stack((sd, ab, ex), dim=-1)
        else:
            steer = t5[:, 0].clamp(0, self.heads[0] - 1)
            accel = t5[:, 1].clamp(0, self.heads[1] - 1)
            if self.mask_brake:
                accel = torch.where(accel == 2, torch.ones_like(accel), accel)
            drift = t5[:, 2].clamp(0, self.heads[2] - 1)
            boost = t5[:, 3].clamp(0, self.heads[3] - 1)
            exceed = t5[:, 4].clamp(0, self.heads[4] - 1)
            target = torch.stack((steer, accel, drift, boost, exceed), dim=-1)
        safe_lp = log_probs.masked_fill(self._head_invalid, 0.0)
        nll = -safe_lp.gather(-1, target.unsqueeze(-1)).squeeze(-1).sum(-1)
        w = teacher_w.to(nll.dtype).clamp_min(0.0)
        return (nll * w).sum() / (w.sum() + 1e-6)

    def log_prob(self, obs, action):
        return self.log_prob_normed(self.norm(obs), action)

    def evaluate_normed(self, x, action, use_amp=False, return_log_probs=False, return_logits=False):
        masked_logits = self._masked_logits(x, use_amp=use_amp)
        log_probs = masked_logits.log_softmax(-1)
        logp = log_probs.gather(-1, action.unsqueeze(-1)).squeeze(-1).sum(-1)
        entropy = -(log_probs.exp() * log_probs.masked_fill(self._head_invalid, 0.0)).sum((-1, -2))
        val = self._critic_value_fp32(x, use_amp=use_amp)
        if return_logits:
            return logp, entropy, val, log_probs, masked_logits
        if return_log_probs:
            return logp, entropy, val, log_probs
        return logp, entropy, val

    def evaluate(self, obs, action):
        return self.evaluate_normed(self.norm(obs), action)


_DAGGER_EDGE_ORDER = (
    ("up", 2),
    ("down", 3),
    ("left", 0),
    ("right", 1),
    ("drift", 4),
    ("boost", 5),
    ("exceed", 8),
)
_DAGGER_EDGE_KEY = {act: key for key, act in _DAGGER_EDGE_ORDER}


def _decode_fingering_5head_actions(ticks):
    """Decode per-tick 5-head actions [steer, accel, drift, boost, exceed] preserving same-tick UP_RETAP pulses."""
    n = len(ticks)
    acts = np.zeros((n, 5), dtype=np.uint8)
    held = {k: False for k, _ in _DAGGER_EDGE_ORDER}
    for i, r in enumerate(ticks):
        before_up = held["up"]
        raw_edges = r.get("edges") if isinstance(r, dict) else None
        if isinstance(raw_edges, list):
            up_edges = 0
            boost_down = False
            exceed_down = False
            for e in raw_edges:
                act_id = int(e["action"])
                down = bool(e["down"])
                if act_id == 2:
                    up_edges += 1
                elif act_id == 5 and down:
                    boost_down = True
                elif act_id == 8 and down:
                    exceed_down = True
                k = _DAGGER_EDGE_KEY.get(act_id)
                if k is not None:
                    held[k] = down
            had_up_pulse = before_up and up_edges >= 2
        else:
            keys_obj = r.get("keys") if isinstance(r, dict) else {}
            if isinstance(keys_obj, dict):
                for k, _ in _DAGGER_EDGE_ORDER:
                    held[k] = bool(keys_obj.get(k, False))
            had_up_pulse = False
            boost_down = False
            exceed_down = False
        drift = 1 if held["drift"] else 0
        if held["left"] and held["right"]:
            steer = 3 if drift else 0
        elif held["left"]:
            steer = 1
        elif held["right"]:
            steer = 2
        else:
            steer = 0
        accel = 0 if had_up_pulse else 1
        boost = 1 if (held["boost"] or boost_down) else 0
        exceed = 1 if (held["exceed"] or exceed_down) else 0
        acts[i] = (steer, accel, drift, boost, exceed)
    return acts


def _sanitize_monotonic_f32(arr):
    out = np.asarray(arr, dtype=np.float32).copy()
    if len(out) > 1:
        np.maximum.accumulate(out, out=out)
    return out


class OnlineDaggerTeacherGPU:
    """In-loop zero-sync GPU Online DAgger teacher (< 0.5 MB tables; < 10 MB per-rollout u8/f16 buffers).

    Aligns live GPU rollout states by progress against WR #1/#3 acrl (or PB) 8ms reference tubes +
    8ms action tables, producing pure-pursuit lateral recovery labels off-tube and precise S18-S27 /
    31-nitro action labels near-tube with smooth best_s annealing and >=0.25 off-tube recovery floor.
    """

    def __init__(
        self,
        kart,
        ref_tube_path,
        total_target_dist,
        inst_gauge_len,
        inst_min_usable,
        device,
        *,
        mode="wr_acrl",
        dataset_dir="",
        anchors_dir="",
    ):
        self.kart = int(kart)
        self.device = device
        self.total_target_dist = float(total_target_dist)
        self.inst_gauge_len = max(1.0, float(inst_gauge_len))
        self.inst_min_usable = float(inst_min_usable)
        self.mode = str(mode or "wr_acrl")

        if not ref_tube_path or not os.path.isfile(ref_tube_path):
            raise FileNotFoundError(f"DAgger reference tube JSON not found: {ref_tube_path}")
        with open(ref_tube_path, "r", encoding="utf-8") as f:
            rt = json.load(f)

        anchor_path, anchor_sec = self._find_best_pb_anchor(self.kart, anchors_dir)
        eff_mode = self.mode
        if eff_mode == "auto":
            eff_mode = "pb" if (anchor_path is not None and anchor_sec is not None and anchor_sec < 92.0) else "wr_acrl"
        self.effective_mode = eff_mode

        our_key = "refOur1587" if self.kart == 1587 else "refOur1636"
        wr_keys = ("refAcrl1587", "refAcrl", "refZhou", our_key) if self.kart == 1587 else ("refAcrl", "refZhou", our_key)
        pref_keys = (our_key, *wr_keys) if eff_mode == "pb" else wr_keys

        geom_tube = None
        self.tube_name = "unknown"
        for k_cand in pref_keys:
            cand = rt.get(k_cand)
            if isinstance(cand, dict) and len(cand.get("prog", [])) > 100:
                geom_tube = cand
                self.tube_name = k_cand
                break
        if geom_tube is None:
            self.tube_name, geom_tube = next(iter(rt.items()))
        our_tube = rt.get(our_key)

        g_prog = _sanitize_monotonic_f32(geom_tube["prog"])
        g_pos = np.asarray(geom_tube["pos"], dtype=np.float32).reshape(-1, 2)
        g_drf = np.asarray(geom_tube.get("drifting", np.zeros(len(g_prog))), dtype=np.float32)

        dp = np.zeros_like(g_pos)
        dp[:-1] = g_pos[1:] - g_pos[:-1]
        dp[-1] = dp[-2]
        k_smooth = 4
        if len(g_pos) > 2 * k_smooth + 1:
            dp_s = np.zeros_like(g_pos)
            dp_s[k_smooth:-k_smooth] = g_pos[2 * k_smooth:] - g_pos[:-2 * k_smooth]
            dp_s[:k_smooth] = dp[:k_smooth]
            dp_s[-k_smooth:] = dp[-k_smooth:]
            dp = dp_s
        g_tan = (dp / np.maximum(np.linalg.norm(dp, axis=1, keepdims=True), 1e-5)).astype(np.float32)

        self.tube_prog = torch.from_numpy(g_prog).to(device)
        self.max_tube_prog = float(g_prog[-1]) if len(g_prog) > 0 else float(self.total_target_dist)
        self.tube_pos = torch.from_numpy(g_pos).to(device)
        self.tube_tan = torch.from_numpy(g_tan).to(device)

        loaded = False
        if eff_mode != "pb" and dataset_dir:
            act_bin = os.path.join(dataset_dir, "act.i32.bin")
            meta_bin = os.path.join(dataset_dir, "meta.i32.bin")
            if os.path.isfile(act_bin) and os.path.isfile(meta_bin):
                try:
                    wr_sid = 14 if self.kart == 1587 else 0
                    meta_arr = np.fromfile(meta_bin, dtype="<i4").reshape(-1, 4)
                    act_arr = np.fromfile(act_bin, dtype="<i4").reshape(-1, 5)
                    sel = meta_arr[:, 0] == wr_sid
                    if int(sel.sum()) > 1000:
                        wr_acts = np.ascontiguousarray(act_arr[sel], dtype=np.uint8)
                        m = min(len(g_prog), len(wr_acts))
                        self.anc_prog = torch.from_numpy(g_prog[:m].copy()).to(device)
                        self.anc_act = torch.from_numpy(wr_acts[:m].copy()).to(device)
                        self.anchor_name = f"wr_src#{wr_sid}({self.tube_name})"
                        loaded = True
                except (OSError, ValueError):
                    loaded = False

        if not loaded and anchor_path is not None:
            try:
                with open(anchor_path, "r", encoding="utf-8") as f:
                    anc_doc = json.load(f)
                anc_ticks = anc_doc.get("ticks") or []
                anc_acts = _decode_fingering_5head_actions(anc_ticks)
                if our_tube is not None and abs(len(our_tube["prog"]) - len(anc_acts)) <= 4:
                    m = min(len(our_tube["prog"]), len(anc_acts))
                    anc_prog = _sanitize_monotonic_f32(our_tube["prog"][:m])
                    anc_acts = anc_acts[:m]
                else:
                    m = len(anc_acts)
                    anc_prog = np.linspace(0.0, float(g_prog[-1]), m, dtype=np.float32)
                self.anc_prog = torch.from_numpy(anc_prog).to(device)
                self.anc_act = torch.from_numpy(anc_acts).to(device)
                self.anchor_name = os.path.basename(anchor_path)
                loaded = True
            except (OSError, ValueError):
                loaded = False

        if not loaded:
            m = len(g_prog)
            fb_act = np.zeros((m, 5), dtype=np.uint8)
            fb_act[:, 1] = 1
            fb_act[:, 2] = (g_drf > 0.5).astype(np.uint8)
            self.anc_prog = self.tube_prog
            self.anc_act = torch.from_numpy(fb_act).to(device)
            self.anchor_name = f"tube_fallback({self.tube_name})"

    @staticmethod
    def _find_best_pb_anchor(kart, anchors_dir):
        if not anchors_dir or not os.path.isdir(anchors_dir):
            return None, None
        prefix = f"k{int(kart)}_"
        best_path, best_key = None, None
        best_sec = None
        for fn in os.listdir(anchors_dir):
            if not (fn.startswith(prefix) and fn.endswith("_8ms_fingering.json")):
                continue
            p = os.path.join(anchors_dir, fn)
            if not os.path.isfile(p):
                continue
            sec = None
            try:
                with open(p, "r", encoding="utf-8") as f:
                    head = f.read(1024)
                m = re.search(r'"raceMs"\s*:\s*([0-9]+(?:\.[0-9]+)?)', head)
                if m:
                    sec = float(m.group(1)) / 1000.0
            except OSError:
                continue
            key = (sec if sec is not None else 999.0, -os.path.getmtime(p))
            if best_key is None or key < best_key:
                best_key, best_path, best_sec = key, p, sec
        return best_path, best_sec

    @staticmethod
    def anneal_scales(best_s, anneal_best=96.0):
        """Smoothly anneal on-tube DAgger weight as best_s -> anneal_best while keeping off-tube floor >= 0.25."""
        if best_s is None:
            return 1.0, 1.0
        target = float(anneal_best)
        prog = max(0.0, min(1.0, (float(best_s) - target) / 12.0))
        on_scale = 0.10 + 0.90 * prog
        off_scale = max(0.25, on_scale)
        return float(on_scale), float(off_scale)

    @torch.inference_mode()
    def query_batch(
        self,
        obs160,
        pos_xz,
        fwd_xz,
        right_xz,
        vel_xyz,
        sec_now=None,
        on_tube_scale=1.0,
        off_tube_scale=1.0,
        out_act=None,
        out_w=None,
        use_fused=True,
    ):
        """Vectorized GPU 8ms teacher labels `(B, 5) uint8` and confidence weights `(B,) float16`.

        When `use_fused=True` on CUDA, executes in 1 Triton kernel launch writing directly into
        `(out_act, out_w)` (zero intermediate tensors); bit-identical to PyTorch reference path.
        """
        B = obs160.shape[0]
        dev = obs160.device
        if use_fused and triton is not None and dev.type == "cuda":
            if out_act is None:
                out_act = torch.empty((B, 5), dtype=torch.uint8, device=dev)
            if out_w is None:
                out_w = torch.empty((B,), dtype=torch.float16, device=dev)
            pos_z_col = 2 if pos_xz.shape[-1] >= 3 else 1
            fwd_z_col = 2 if fwd_xz.shape[-1] >= 3 else 1
            right_z_col = 2 if right_xz.shape[-1] >= 3 else 1
            has_sec = sec_now is not None
            sec_arg = sec_now if has_sec else out_w  # unused when HAS_SEC=False
            block_b = 128 if B >= 128 else max(32, 1 << (B - 1).bit_length())
            _fused_dagger_query_kernel[(triton.cdiv(B, block_b),)](
                obs160, obs160.stride(0),
                pos_xz, pos_xz.stride(0), pos_z_col,
                fwd_xz, fwd_xz.stride(0), fwd_z_col,
                right_xz, right_xz.stride(0), right_z_col,
                vel_xyz, vel_xyz.stride(0),
                sec_arg,
                self.tube_prog, self.tube_pos, self.tube_tan, int(self.tube_prog.shape[0]),
                self.anc_prog, self.anc_act, int(self.anc_prog.shape[0]),
                out_act, out_w,
                B,
                float(self.total_target_dist), float(self.max_tube_prog),
                float(self.inst_gauge_len), float(self.inst_min_usable),
                float(on_tube_scale), float(off_tube_scale),
                HAS_SEC=has_sec,
                BLOCK_B=block_b,
            )
            return out_act, out_w

        pos_2 = pos_xz[:, (0, 2)] if pos_xz.shape[-1] >= 3 else pos_xz
        fwd_2 = fwd_xz[:, (0, 2)] if fwd_xz.shape[-1] >= 3 else fwd_xz
        right_2 = right_xz[:, (0, 2)] if right_xz.shape[-1] >= 3 else right_xz
        cum_prog = (self.total_target_dist - obs160[:, 81] * 1000.0).clamp(min=0.0, max=self.max_tube_prog)

        fn = torch.hypot(fwd_2[:, 0], fwd_2[:, 1]).clamp(min=1e-5)
        fx, fz = fwd_2[:, 0] / fn, fwd_2[:, 1] / fn
        rn = torch.hypot(right_2[:, 0], right_2[:, 1]).clamp(min=1e-5)
        rx, rz = right_2[:, 0] / rn, right_2[:, 1] / rn

        n_tube = self.tube_prog.shape[0]
        idx0 = torch.searchsorted(self.tube_prog, cum_prog).clamp(0, n_tube - 1)
        p0 = self.tube_pos[idx0]
        t0 = self.tube_tan[idx0]
        lat_err_m = torch.hypot(p0[:, 0] - pos_2[:, 0], p0[:, 1] - pos_2[:, 1])

        cross_h = (fx * t0[:, 1] - fz * t0[:, 0]).abs()
        dot_h = fx * t0[:, 0] + fz * t0[:, 1]
        heading_err = torch.where(dot_h < 0.0, torch.ones_like(cross_h), cross_h.clamp(0.0, 1.0))

        spd_mps = torch.linalg.norm(vel_xyz, dim=-1)
        spd_kmh = spd_mps * 3.6
        la_m = torch.where(lat_err_m > 2.2, 13.5, (12.0 + 0.09 * spd_mps).clamp(13.0, 21.0))
        idx_la = torch.searchsorted(self.tube_prog, (cum_prog + la_m).clamp(max=self.max_tube_prog)).clamp(0, n_tube - 1)
        p_la = self.tube_pos[idx_la]
        r_dot = (p_la[:, 0] - pos_2[:, 0]) * rx + (p_la[:, 1] - pos_2[:, 1]) * rz

        lidar_m = obs160[:, 58:69] * 80.0
        min_lidar_m = lidar_m.min(dim=-1).values
        right_wall_m = lidar_m[:, 1:5].min(dim=-1).values
        left_wall_m = lidar_m[:, 6:10].min(dim=-1).values
        wall_bias = torch.where(
            (left_wall_m < 2.8) & (right_wall_m > left_wall_m + 1.5),
            torch.full_like(r_dot, -1.2),
            torch.where(
                (right_wall_m < 2.8) & (left_wall_m > right_wall_m + 1.5),
                torch.full_like(r_dot, 1.2),
                torch.zeros_like(r_dot),
            ),
        )
        r_dot_safe = r_dot + wall_bias
        steer_thresh = torch.where(lat_err_m > 1.5, 0.14, 0.22)
        pp_steer = torch.where(
            r_dot_safe > steer_thresh,
            torch.ones(B, dtype=torch.uint8, device=dev),
            torch.where(
                r_dot_safe < -steer_thresh,
                torch.full((B,), 2, dtype=torch.uint8, device=dev),
                torch.zeros(B, dtype=torch.uint8, device=dev),
            ),
        )

        n_anc = self.anc_prog.shape[0]
        a_idx = torch.searchsorted(self.anc_prog, cum_prog).clamp(0, n_anc - 1)
        anc_a = self.anc_act[a_idx]
        anc_steer, anc_accel, anc_drift, anc_boost, anc_exceed = (
            anc_a[:, 0], anc_a[:, 1], anc_a[:, 2], anc_a[:, 3], anc_a[:, 4]
        )

        drifting = obs160[:, 7] > 0.5
        abs_slip = obs160[:, 10].abs()
        boost_gauge = obs160[:, 11]
        has_nitro = obs160[:, 12] >= 0.49
        has_two_nitro = obs160[:, 12] >= 0.99
        rem_norm = obs160[:, 13]
        ps_start = obs160[:, 14] > 0.5
        wall_hit = obs160[:, 15] > 0.5
        ps_mini = obs160[:, 16] > 0.5
        ps_norm_boost = obs160[:, 17] > 0.5
        ps_dual_boost = obs160[:, 18] > 0.5
        ps_zero = ~(ps_start | ps_mini | ps_norm_boost | ps_dual_boost)
        inst_gauge_val = obs160[:, 20] * self.inst_gauge_len
        inst_active = obs160[:, 21] > 0.5
        in_start_win = obs160[:, 26] > 0.5
        final_lap = obs160[:, 80] > 0.5
        rem_m = obs160[:, 81] * 1000.0

        severe_off = (lat_err_m > 2.2) | (heading_err > 0.38) | (min_lidar_m < 2.5) | wall_hit
        mod_off = (~severe_off) & ((lat_err_m > 0.70) | (heading_err > 0.18))

        can_kuaila_pull = drifting & (abs_slip >= 0.10) & (anc_drift == 1) & (lat_err_m < 3.6) & (min_lidar_m > 3.2) & (boost_gauge >= 0.65)
        zeros_u8 = torch.zeros(B, dtype=torch.uint8, device=dev)
        ones_u8 = torch.ones(B, dtype=torch.uint8, device=dev)
        threes_u8 = torch.full((B,), 3, dtype=torch.uint8, device=dev)

        t_drift = torch.where(
            severe_off,
            torch.where(can_kuaila_pull, ones_u8, zeros_u8),
            torch.where(mod_off & (~drifting) & (anc_drift == 0), zeros_u8, anc_drift),
        )
        kuaila_mod = mod_off & drifting & (t_drift == 1) & (abs_slip >= 0.10) & (lat_err_m > 1.35) & (boost_gauge >= 0.75)
        t_steer = torch.where(
            severe_off,
            torch.where(can_kuaila_pull, threes_u8, pp_steer),
            torch.where(
                kuaila_mod,
                threes_u8,
                torch.where(
                    mod_off & (t_drift == 0),
                    pp_steer,
                    torch.where((t_drift == 0) & (anc_steer == 3), pp_steer, anc_steer),
                ),
            ),
        )

        can_retap = (
            (in_start_win & (ps_zero | ps_start))
            | (ps_zero & (~drifting) & (abs_slip <= 0.85) & (~has_nitro | (anc_boost == 0)))
            | (ps_mini & (rem_norm <= 0.08))
            | ((ps_norm_boost | ps_dual_boost) & (rem_norm <= 0.08) & has_nitro)
        )
        t_accel = torch.where((anc_accel == 0) & can_retap & (~severe_off), zeros_u8, ones_u8)

        slot_fire_ok = has_nitro & ps_zero & (~drifting | (abs_slip <= 0.90))
        anti_cap_fire = has_two_nitro & (boost_gauge >= 0.50) & ps_zero & (~drifting)
        finish_fire = final_lap & (rem_m <= 220.0) & has_nitro & ps_zero & (~drifting)
        dual_arm_ok = ps_norm_boost & (anc_boost == 1)
        t_boost = torch.where(
            (slot_fire_ok & ((anc_boost == 1) | anti_cap_fire | finish_fire)) | dual_arm_ok,
            ones_u8,
            zeros_u8,
        )

        can_ex_phys = (~inst_active) & (inst_gauge_val >= self.inst_min_usable)
        ex_useful = (
            ((spd_kmh < 200.0) & (abs_slip <= 1.0))
            | ((abs_slip <= 1.0) & (ps_mini | ps_norm_boost | ps_dual_boost))
            | (final_lap & (rem_m <= 260.0))
        )
        t_exceed = torch.where(
            can_ex_phys & ex_useful & ((anc_exceed == 1) | (spd_kmh < 196.0) | (final_lap & (rem_m <= 240.0))),
            ones_u8,
            zeros_u8,
        )
        teacher_act = torch.stack((t_steer, t_accel, t_drift, t_boost, t_exceed), dim=-1)

        # Confidence & corridor weighting (upweight WR carving sectors S18-S27, S43-S50, S32 & off-tube recovery)
        off_tube = (lat_err_m > 1.5) | (heading_err > 0.25) | wall_hit
        if sec_now is not None:
            is_key_sec = ((sec_now >= 18) & (sec_now <= 27)) | ((sec_now >= 43) & (sec_now <= 50)) | (sec_now == 32)
            sec_mul = torch.where(is_key_sec, 1.25, 1.0)
        else:
            sec_mul = 1.0
        off_w = (1.25 + 0.25 * (lat_err_m * (1.0 / 3.0)).clamp(0.0, 2.0)) * float(off_tube_scale)
        on_w = torch.full_like(lat_err_m, float(on_tube_scale))
        w = torch.where(off_tube, off_w, on_w) * sec_mul
        # Drop extreme off-map states (>30m lateral) so fallback/fell transitions don't inject noisy targets
        w = torch.where(lat_err_m > 30.0, torch.zeros_like(w), w).to(torch.float16)
        if out_act is not None:
            out_act.copy_(teacher_act)
            teacher_act = out_act
        if out_w is not None:
            out_w.copy_(w)
            w = out_w
        return teacher_act, w

    @torch.inference_mode()
    def query_env_step(self, cur_obs, env, on_tube_scale=1.0, off_tube_scale=1.0, out_act=None, out_w=None):
        s_phys = env.live_device.s
        return self.query_batch(
            cur_obs,
            s_phys["pos"],
            s_phys["forward"],
            s_phys["right"],
            s_phys["vel"],
            sec_now=getattr(env, "route_sec", None),
            on_tube_scale=on_tube_scale,
            off_tube_scale=off_tube_scale,
            out_act=out_act,
            out_w=out_w,
        )


def _b64_to_f32_np(s):
    return np.frombuffer(base64.b64decode(s), dtype="<f4").copy()


class LiveDistillTeacher:
    """Hot-reloadable cross-architecture policy teacher for real-time Logit-KL distillation (~0.5..5.6 MB VRAM).

    Supports V18 `format: "v18"` (`v18_chunk4`, causal 1D-Conv + ResMLP-512 action-chunking, `k=0` step logits),
    V17 `format: "v17"` (ResMLP-512, 176x4 joint/factorized), and legacy `format: 1` (MLP-256, 160x1 factorized)
    driver JSONs as well as `.pt` checkpoints, with exact cross-architecture product-distribution projection
    (e.g. 160x1 factorized [4,3,2,2,2] -> 176x4 joint [8,4,2]).
    """

    def __init__(self, path_or_dir, kart, device, *, student_frame_dim=176, reload_rounds=12):
        self.source = str(path_or_dir or "")
        self.kart = int(kart)
        self.device = device
        self.student_frame_dim = int(student_frame_dim)
        self.reload_rounds = max(1, int(reload_rounds))
        self.actor = None
        self.is_v18 = False
        self.obs_mean = None
        self.obs_scale = None
        self.arch = ""
        self.action_mode = ""
        self.heads = []
        self.frame_obs_dim = 0
        self.hist_frames = 1
        self.mask_brake = True
        self.loaded_path = ""
        self.loaded_sig = None
        self.loaded_best_s = None
        self.reload_count = 0
        self.maybe_reload(0, force=True)

    @property
    def ready(self):
        return self.actor is not None

    @staticmethod
    def _parse_filename_best_s(name):
        m = re.search(r"(?:^|[_-])(\d{2,3}\.\d{2,3})s(?:\b|_|\.)", name)
        if m:
            try:
                v = float(m.group(1))
                if 50.0 <= v <= 300.0:
                    return v
            except ValueError:
                pass
        return None

    @staticmethod
    def _inspect_candidate(path, kart, max_frame_dim):
        fn = os.path.basename(path)
        fn_l = fn.lower()
        if fn.startswith(".") or fn_l.endswith(".tmp"):
            return None
        ext = os.path.splitext(fn_l)[1]
        if ext not in (".json", ".pt"):
            return None
        try:
            st = os.stat(path)
        except OSError:
            return None
        if st.st_size < 1024:
            return None

        # Quick kart filter from filename when explicit kart tag present
        kart_s = str(int(kart))
        other_kart_s = "1636" if int(kart) == 1587 else ("1587" if int(kart) == 1636 else "")
        if other_kart_s and (other_kart_s in fn_l) and (kart_s not in fn_l):
            return None

        is_v18 = ("v180" in fn_l) or ("v18_chunk" in fn_l)
        is_v17 = (not is_v18) and (("v170" in fn_l) or ("resmlp" in fn_l))
        best_s = LiveDistillTeacher._parse_filename_best_s(fn_l)
        is_slow_name = ("t1_recovery" in fn_l) or ("seed_lan_v150" in fn_l)
        obs_dim_ok = True

        if ext == ".json":
            try:
                with open(path, "r", encoding="utf-8") as f:
                    doc = json.load(f)
                if not isinstance(doc, dict):
                    return None
                fmt = doc.get("format")
                is_v18 = (fmt == "v18") or (doc.get("arch") == "v18_chunk4")
                is_v17 = (not is_v18) and ((fmt == "v17") or (doc.get("arch") in ("resmlp", "resmlp512")))
                if is_v18:
                    if _v18_policy_mod is None:
                        return None
                    if "tconv" not in doc or "inProj" not in doc or "head" not in doc:
                        return None
                elif is_v17:
                    if "inProj" not in doc or "head" not in doc:
                        return None
                else:
                    if "layers" not in doc:
                        return None
                doc_kart = doc.get("kart")
                if doc_kart is not None and int(doc_kart) != 0 and int(doc_kart) != int(kart):
                    return None
                fdim = int(doc.get("obsDim", 176 if (is_v17 or is_v18) else 160))
                if fdim > max_frame_dim:
                    obs_dim_ok = False
                for bk in ("raceMs", "bestRaceS", "bestS", "best", "seconds"):
                    v = doc.get(bk)
                    if v is not None:
                        try:
                            fv = float(v)
                            if bk == "raceMs":
                                fv /= 1000.0
                            if 50.0 <= fv <= 300.0:
                                best_s = fv if best_s is None else min(best_s, fv)
                        except (TypeError, ValueError):
                            pass
                src_s = str(doc.get("source", "")).lower()
                if "t1_recovery" in src_s or "seed_lan_v150" in src_s:
                    is_slow_name = True
            except (OSError, ValueError, TypeError, KeyError):
                return None

        if not obs_dim_ok:
            return None

        is_online_distill = ("v170_distill_online" in fn_l) or ("v180_distill_online" in fn_l)
        if best_s is not None and best_s > 105.0:
            tier = 4
            score_s = best_s
        elif is_slow_name and not is_online_distill:
            tier = 4
            score_s = best_s if best_s is not None else 115.0
        elif best_s is not None and best_s < 96.0:
            tier = 0
            score_s = best_s
        elif is_online_distill:
            tier = 0
            score_s = best_s if best_s is not None else 96.5
        elif is_v18 or is_v17:
            tier = 1
            score_s = best_s if best_s is not None else (98.5 if is_v18 else 99.0)
        elif any(tag in fn_l for tag in ("v150_", "kuaila31", "oracle", "zhou")) or (best_s is not None and best_s <= 99.5):
            tier = 2
            score_s = best_s if best_s is not None else 99.5
        else:
            tier = 3
            score_s = best_s if best_s is not None else 104.0

        # Prefer JSON slightly over duplicate .pt of same rank (faster load, no critic overhead)
        ext_pri = 0 if ext == ".json" else 1
        return (tier, score_s, ext_pri, -st.st_mtime_ns), (path, (st.st_mtime_ns, st.st_size), best_s)

    def _rank_candidates(self):
        if not self.source:
            return []
        if os.path.isfile(self.source):
            try:
                st = os.stat(self.source)
                return [(self.source, (st.st_mtime_ns, st.st_size), self._parse_filename_best_s(os.path.basename(self.source)))]
            except OSError:
                return []
        if not os.path.isdir(self.source):
            return []
        ranked = []
        try:
            entries = sorted(os.listdir(self.source))
        except OSError:
            return []
        for fn in entries:
            full = os.path.join(self.source, fn)
            if not os.path.isfile(full):
                continue
            insp = self._inspect_candidate(full, self.kart, self.student_frame_dim)
            if insp is None:
                continue
            ranked.append(insp)
        ranked.sort(key=lambda item: item[0])
        return [info for _, info in ranked]

    def select_best_file(self):
        cands = self._rank_candidates()
        return cands[0] if cands else (None, None, None)

    def _load_file(self, path):
        if path.lower().endswith(".json"):
            with open(path, "r", encoding="utf-8") as f:
                doc = json.load(f)
            if not isinstance(doc, dict):
                raise ValueError(f"Expected JSON object in {os.path.basename(path)}")
            fmt = doc.get("format")
            is_v18 = (fmt == "v18") or (doc.get("arch") == "v18_chunk4")
            is_v17 = (not is_v18) and ((fmt == "v17") or (doc.get("arch") in ("resmlp", "resmlp512")))
            if is_v18:
                if _v18_policy_mod is None:
                    raise ValueError("v18_chunk_policy module unavailable for format='v18' teacher")
                net = _v18_policy_mod.load_v18_driver_json(doc, device=self.device)
                fdim = int(net.obs_dim)
                hist = int(net.hist_frames)
                heads = [int(x) for x in net.heads]
                action_mode = str(net.action_mode)
                mean_np = net.obs_mean.detach().cpu().numpy().astype(np.float32)
                scale_np = net.obs_scale().detach().cpu().numpy().astype(np.float32)
                arch = "v18_chunk4"
            elif is_v17:
                fdim = int(doc.get("obsDim", 176))
                hist = max(1, int(doc.get("histFrames", 1)))
                hidden = int(doc.get("hidden", 512))
                heads = [int(x) for x in (doc.get("heads") or [8, 4, 2])]
                action_mode = str(doc.get("actionMode") or ("joint" if len(heads) == 3 else "factorized"))
                ln_eps = float(doc.get("lnEps", 1e-5))
                blocks_doc = doc.get("blocks") or []
                in_dim = fdim * hist
                mean_np = _b64_to_f32_np(doc["mean"])
                scale_np = _b64_to_f32_np(doc["scale"])
                if len(mean_np) == fdim and hist > 1:
                    mean_np = np.tile(mean_np, hist)
                    scale_np = np.tile(scale_np, hist)
                net = ResMLPNet(in_dim, hidden, sum(heads), out_gain=0.01, num_blocks=len(blocks_doc), ln_eps=ln_eps)
                in_p = doc["inProj"]
                with torch.no_grad():
                    net.in_linear.weight.copy_(torch.from_numpy(_b64_to_f32_np(in_p["w"]).reshape(in_p["rows"], in_p["cols"])))
                    net.in_linear.bias.copy_(torch.from_numpy(_b64_to_f32_np(in_p["b"])))
                    net.in_ln.weight.copy_(torch.from_numpy(_b64_to_f32_np(in_p["lnW"])))
                    net.in_ln.bias.copy_(torch.from_numpy(_b64_to_f32_np(in_p["lnB"])))
                    for blk, bd in zip(net.blocks, blocks_doc):
                        blk.ln.weight.copy_(torch.from_numpy(_b64_to_f32_np(bd["lnW"])))
                        blk.ln.bias.copy_(torch.from_numpy(_b64_to_f32_np(bd["lnB"])))
                        f1, f2 = bd["fc1"], bd["fc2"]
                        blk.fc1.weight.copy_(torch.from_numpy(_b64_to_f32_np(f1["w"]).reshape(f1["rows"], f1["cols"])))
                        blk.fc1.bias.copy_(torch.from_numpy(_b64_to_f32_np(f1["b"])))
                        blk.fc2.weight.copy_(torch.from_numpy(_b64_to_f32_np(f2["w"]).reshape(f2["rows"], f2["cols"])))
                        blk.fc2.bias.copy_(torch.from_numpy(_b64_to_f32_np(f2["b"])))
                    if doc.get("outNorm"):
                        net.out_ln.weight.copy_(torch.from_numpy(_b64_to_f32_np(doc["outNorm"]["w"])))
                        net.out_ln.bias.copy_(torch.from_numpy(_b64_to_f32_np(doc["outNorm"]["b"])))
                    hd = doc["head"]
                    net.head.weight.copy_(torch.from_numpy(_b64_to_f32_np(hd["w"]).reshape(hd["rows"], hd["cols"])))
                    net.head.bias.copy_(torch.from_numpy(_b64_to_f32_np(hd["b"])))
                arch = "resmlp512"
            else:
                fdim = int(doc.get("obsDim", 160))
                hist = max(1, int(doc.get("histFrames", 1)))
                in_dim = fdim * hist
                mean_np = _b64_to_f32_np(doc["mean"])
                scale_np = _b64_to_f32_np(doc["scale"])
                if len(mean_np) == fdim and hist > 1:
                    mean_np = np.tile(mean_np, hist)
                    scale_np = np.tile(scale_np, hist)
                layers = doc["layers"]
                heads = [int(x) for x in (doc.get("heads") or HEADS)]
                action_mode = str(doc.get("actionMode") or ("joint" if len(heads) == 3 else "factorized"))
                hidden = int(layers[0]["rows"])
                net = mlp(in_dim, hidden, sum(heads), out_gain=0.01)
                with torch.no_grad():
                    net[0].weight.copy_(torch.from_numpy(_b64_to_f32_np(layers[0]["w"]).reshape(layers[0]["rows"], layers[0]["cols"])))
                    net[0].bias.copy_(torch.from_numpy(_b64_to_f32_np(layers[0]["b"])))
                    net[2].weight.copy_(torch.from_numpy(_b64_to_f32_np(layers[1]["w"]).reshape(layers[1]["rows"], layers[1]["cols"])))
                    net[2].bias.copy_(torch.from_numpy(_b64_to_f32_np(layers[1]["b"])))
                    net[4].weight.copy_(torch.from_numpy(_b64_to_f32_np(layers[2]["w"]).reshape(layers[2]["rows"], layers[2]["cols"])))
                    net[4].bias.copy_(torch.from_numpy(_b64_to_f32_np(layers[2]["b"])))
                arch = "mlp256"
            mask_brake = True
        else:
            ckpt = torch.load(path, map_location="cpu", weights_only=False)
            pol = ckpt["policy"] if isinstance(ckpt, dict) and "policy" in ckpt else ckpt
            ck_args = (ckpt.get("args") or {}) if isinstance(ckpt, dict) else {}
            is_v18_pt = bool(
                (isinstance(ckpt, dict) and (ckpt.get("format") in ("v18", "v18_qrsac_v1") or isinstance(ckpt.get("v18_state_dict"), dict)))
                or (str(ck_args.get("arch") or "") == "v18_chunk4")
                or (isinstance(pol, dict) and (
                    "v18_net.conv1.weight" in pol
                    or "actor.conv1.weight" in pol
                    or "conv1.weight" in pol
                ))
            )
            if is_v18_pt:
                if _v18_policy_mod is None:
                    raise ValueError("v18_chunk_policy module unavailable for v18_chunk4 .pt teacher")
                if isinstance(ckpt, dict) and isinstance(ckpt.get("v18_state_dict"), dict):
                    sd = dict(ckpt["v18_state_dict"])
                elif isinstance(pol, dict) and "v18_net.conv1.weight" in pol:
                    sd = {k[len("v18_net."):]: v for k, v in pol.items() if k.startswith("v18_net.")}
                elif isinstance(pol, dict) and "actor.conv1.weight" in pol:
                    sd = {k[len("actor."):]: v for k, v in pol.items() if k.startswith("actor.")}
                elif isinstance(pol, dict) and "conv1.weight" in pol:
                    sd = dict(pol)
                else:
                    raise ValueError(f"Unrecognized V18 checkpoint tensor layout in {os.path.basename(path)}")
                if isinstance(pol, dict):
                    for nk in ("obs_mean", "obs_var", "obs_count"):
                        if nk not in sd and nk in pol:
                            sd[nk] = pol[nk]
                c1_w = sd["conv1.weight"]
                c2_w = sd["conv2.weight"]
                in_w = sd["in_lin.weight"]
                hd_w = sd["head.weight"]
                conv_dim = int(c1_w.shape[0])
                fdim = int(c1_w.shape[1])
                k1 = int(c1_w.shape[2])
                k2 = int(c2_w.shape[2])
                hidden = int(in_w.shape[0])
                n_blk = sum(1 for k in sd if k.startswith("blocks.") and k.endswith(".fc1.weight"))
                if isinstance(ckpt, dict) and isinstance(ckpt.get("heads"), (list, tuple)):
                    heads = [int(x) for x in ckpt["heads"]]
                elif isinstance(ck_args.get("heads"), (list, tuple)):
                    heads = [int(x) for x in ck_args["heads"]]
                else:
                    am_hint = str(ck_args.get("action_mode") or "joint")
                    heads = [8, 4, 2] if am_hint == "joint" else list(HEADS)
                action_mode = str(ck_args.get("action_mode") or ("joint" if len(heads) == 3 else "factorized"))
                l_per_step = sum(heads)
                if l_per_step <= 0 or (int(hd_w.shape[0]) % l_per_step != 0):
                    raise ValueError(f"V18 head out_dim={hd_w.shape[0]} incompatible with heads={heads}")
                chunk_steps = max(1, int(hd_w.shape[0]) // l_per_step)
                if "obs_mean" in sd:
                    mean_t = sd["obs_mean"].detach().float().cpu()
                    in_dim = int(mean_t.numel())
                    hist = max(1, int(ck_args.get("hist_frames") or (in_dim // fdim if in_dim >= fdim else 4)))
                    if mean_t.numel() == fdim and hist > 1:
                        sd["obs_mean"] = mean_t.repeat(hist)
                    if "obs_var" in sd:
                        var_t = sd["obs_var"].detach().float().cpu()
                        if var_t.numel() == fdim and hist > 1:
                            sd["obs_var"] = var_t.repeat(hist)
                else:
                    hist = max(1, int(ck_args.get("hist_frames") or 4))
                if "obs_count" not in sd:
                    sd["obs_count"] = torch.tensor(1e-4, dtype=torch.float64)
                ln_eps = float(ck_args.get("ln_eps", _v18_policy_mod.DEFAULT_LN_EPS))
                ens_decay = float(ck_args.get("ensemble_decay", _v18_policy_mod.DEFAULT_ENSEMBLE_DECAY))
                net = _v18_policy_mod.V18ChunkPolicy(
                    obs_dim=fdim,
                    hist_frames=hist,
                    hidden=hidden,
                    conv_dim=conv_dim,
                    n_blocks=n_blk,
                    chunk_steps=chunk_steps,
                    action_mode=action_mode,
                    heads=heads,
                    ensemble_decay=ens_decay,
                    ln_eps=ln_eps,
                    mask_no_shift_lr=(action_mode == "joint"),
                    k1=k1,
                    k2=k2,
                )
                net.load_state_dict(sd, strict=True)
                net._loaded_scale = None
                mean_np = net.obs_mean.detach().cpu().numpy().astype(np.float32)
                scale_np = net.obs_scale().detach().cpu().numpy().astype(np.float32)
                mask_brake = bool(ck_args.get("mask_brake", True))
                arch = "v18_chunk4"
            else:
                mean_np = pol["obs_mean"].detach().cpu().numpy().astype(np.float32)
                var_np = pol["obs_var"].detach().cpu().numpy().astype(np.float32)
                scale_np = (np.sqrt(np.maximum(var_np, 0.0)) + 1e-6).astype(np.float32)
                in_dim = int(mean_np.shape[0])
                is_res = "actor.in_linear.weight" in pol
                heads = list(ckpt.get("heads")) if (isinstance(ckpt, dict) and isinstance(ckpt.get("heads"), (list, tuple))) else (
                    list(checkpoint_heads(ckpt)) if isinstance(ckpt, dict) else list(HEADS)
                )
                action_mode = str(ck_args.get("action_mode") or ("joint" if len(heads) == 3 else "factorized"))
                hist = max(1, int(ck_args.get("hist_frames") or (4 if in_dim in (640, 704) else 1)))
                fdim = int(ck_args.get("frame_obs_dim") or (in_dim // hist))
                mask_brake = bool(ck_args.get("mask_brake", True))
                if is_res:
                    hidden = int(pol["actor.in_linear.weight"].shape[0])
                    n_blk = sum(1 for k in pol if k.startswith("actor.blocks.") and k.endswith(".fc1.weight"))
                    net = ResMLPNet(in_dim, hidden, sum(heads), out_gain=0.01, num_blocks=n_blk)
                    act_sd = {k[len("actor."):]: v for k, v in pol.items() if k.startswith("actor.")}
                    net.load_state_dict(act_sd, strict=True)
                    arch = "resmlp512"
                else:
                    hidden = int(pol["actor.0.weight"].shape[0])
                    net = mlp(in_dim, hidden, sum(heads), out_gain=0.01)
                    act_sd = {k[len("actor."):]: v for k, v in pol.items() if k.startswith("actor.")}
                    net.load_state_dict(act_sd, strict=True)
                    arch = "mlp256"

        if fdim > self.student_frame_dim:
            raise ValueError(f"Teacher obs_dim={fdim} exceeds student frame_obs_dim={self.student_frame_dim}")
        net = net.to(self.device).eval()
        if getattr(net, "_loaded_scale", None) is not None:
            net._loaded_scale = net._loaded_scale.to(self.device)
        for p in net.parameters():
            p.requires_grad_(False)
        self.actor = net
        self.is_v18 = bool(arch == "v18_chunk4")
        self.obs_mean = torch.from_numpy(mean_np.astype(np.float32)).to(self.device)
        self.obs_scale = torch.from_numpy(np.maximum(scale_np.astype(np.float32), 1e-4)).to(self.device)
        self.arch = arch
        self.action_mode = action_mode
        self.heads = [int(h) for h in heads]
        self.frame_obs_dim = int(fdim)
        self.hist_frames = int(hist)
        self.mask_brake = bool(mask_brake)

    def maybe_reload(self, round_num, force=False):
        if not self.source:
            return False
        if not force and (int(round_num) % self.reload_rounds != 0):
            return False
        cands = self._rank_candidates()
        if not cands:
            if force:
                print(f"distill teacher: waiting for valid kart={self.kart} teacher in {self.source}", flush=True)
            return False
        for cand_path, cand_sig, cand_best in cands:
            if (cand_path == self.loaded_path) and (cand_sig == self.loaded_sig):
                return False
            try:
                self._load_file(cand_path)
                self.loaded_path = cand_path
                self.loaded_sig = cand_sig
                self.loaded_best_s = cand_best
                self.reload_count += 1
                best_txt = f" best={cand_best:.3f}s" if cand_best is not None else ""
                print(
                    f"DISTILL teacher loaded (r={round_num}, #{self.reload_count}): {os.path.basename(cand_path)} "
                    f"arch={self.arch} obs={self.frame_obs_dim}x{self.hist_frames} mode={self.action_mode} heads={self.heads}{best_txt}",
                    flush=True,
                )
                return True
            except (OSError, ValueError, RuntimeError, EOFError, KeyError, TypeError, AttributeError) as exc:
                print(f"WARNING distill teacher reload skipped ({os.path.basename(cand_path)}): {exc}", flush=True)
                continue
        return False

    def _slice_obs(self, raw_obs, student_frame_dim, student_hist_frames):
        mb = raw_obs.shape[0]
        tf, th = self.frame_obs_dim, self.hist_frames
        sf, sh = int(student_frame_dim), max(1, int(student_hist_frames))
        if tf == sf and th == sh and raw_obs.shape[-1] == tf * th:
            return raw_obs
        if th == 1:
            return raw_obs[:, :tf]
        frames = raw_obs.view(mb, sh, sf)
        if th <= sh:
            return frames[:, :th, :tf].reshape(mb, th * tf)
        # Pad older history frames by repeating the oldest available student frame
        pad_n = th - sh
        oldest = frames[:, -1:, :tf].expand(mb, pad_n, tf)
        return torch.cat((frames[:, :, :tf], oldest), dim=1).reshape(mb, th * tf)

    @torch.no_grad()
    def target_probs(
        self,
        raw_obs,
        student_heads,
        student_action_mode,
        student_frame_dim,
        student_hist_frames,
        *,
        student_mask_brake=True,
        temp=1.2,
        use_amp=False,
    ):
        """Return teacher soft probabilities aligned to student's `(mb, len(student_heads), max(student_heads))` layout."""
        if self.actor is None:
            return None
        t = max(0.05, float(temp))
        t_in = self._slice_obs(raw_obs, student_frame_dim, student_hist_frames)
        if self.is_v18:
            if use_amp and t_in.device.type == "cuda":
                with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                    logits = self.actor.forward_chunk_logits(t_in, apply_mask=False)[:, 0, :]
                logits = logits.float()
            else:
                logits = self.actor.forward_chunk_logits(t_in, apply_mask=False)[:, 0, :].float()
        else:
            tx = t_in.sub(self.obs_mean).div_(self.obs_scale).clamp_(-8.0, 8.0)
            if use_amp and tx.device.type == "cuda":
                with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                    logits = self.actor(tx)
                logits = logits.float()
            else:
                logits = self.actor(tx).float()
            del tx

        parts = list(logits.split(self.heads, dim=-1))
        t_probs_list = []
        for hi, part in enumerate(parts):
            scaled = part / t
            if self.action_mode == "factorized" and hi == 1 and self.mask_brake and scaled.shape[-1] > 2:
                scaled = scaled.clone()
                scaled[:, 2] = float("-inf")
            elif self.action_mode == "joint":
                if hi == 0 and scaled.shape[-1] > 3:
                    scaled = scaled.clone()
                    scaled[:, 3] = float("-inf")
                elif hi == 1 and self.mask_brake and scaled.shape[-1] == 6:
                    scaled = scaled.clone()
                    scaled[:, 2] = float("-inf")
                    scaled[:, 5] = float("-inf")
            t_probs_list.append(scaled.softmax(-1))

        mb = raw_obs.shape[0]
        dev = raw_obs.device
        s_heads = list(student_heads)
        max_h = max(s_heads)
        out = torch.zeros((mb, len(s_heads), max_h), dtype=torch.float32, device=dev)

        if self.action_mode == "joint" and student_action_mode == "joint":
            p_sd, p_ab, p_ex = t_probs_list[0], t_probs_list[1], t_probs_list[2]
            p_sd = p_sd.clone()
            p_sd[:, 3] = 0.0
            p_sd = p_sd / p_sd.sum(-1, keepdim=True).clamp_min(1e-8)
            if p_ab.shape[-1] == s_heads[1]:
                p_ab_s = p_ab
            elif p_ab.shape[-1] == 6 and s_heads[1] == 4:
                p_ab_s = torch.stack((p_ab[:, 0], p_ab[:, 1] + p_ab[:, 2], p_ab[:, 3], p_ab[:, 4] + p_ab[:, 5]), dim=-1)
                p_ab_s = p_ab_s / p_ab_s.sum(-1, keepdim=True).clamp_min(1e-8)
            else:
                p_ab_s = torch.zeros((mb, s_heads[1]), dtype=torch.float32, device=dev)
                p_ab_s[:, 0] = p_ab[:, 0]
                p_ab_s[:, 1] = p_ab[:, 1]
                p_ab_s[:, 3] = p_ab[:, 2]
                p_ab_s[:, 4] = p_ab[:, 3]
            out[:, 0, :8] = p_sd
            out[:, 1, :s_heads[1]] = p_ab_s
            out[:, 2, :2] = p_ex
            return out

        if self.action_mode == "factorized" and student_action_mode == "joint":
            p_s, p_a, p_d, p_b, p_e = t_probs_list
            if p_s.shape[-1] == 3:
                p_s = torch.cat((p_s, torch.zeros((mb, 1), dtype=torch.float32, device=dev)), dim=-1)
            # Exact product distribution p_sd[s + 4*d] with illegal sd=3 masked and renormalized
            p_sd = (p_d.unsqueeze(2) * p_s.unsqueeze(1)).reshape(mb, 8)
            p_sd[:, 3] = 0.0
            p_sd = p_sd / p_sd.sum(-1, keepdim=True).clamp_min(1e-8)
            if s_heads[1] == 4:
                p_a_ge1 = (p_a[:, 1] + p_a[:, 2]).clamp(0.0, 1.0)
                p_a_bin = torch.stack((p_a[:, 0], p_a_ge1), dim=-1)
                p_ab = (p_b.unsqueeze(2) * p_a_bin.unsqueeze(1)).reshape(mb, 4)
                p_ab = p_ab / p_ab.sum(-1, keepdim=True).clamp_min(1e-8)
            else:
                p_ab = (p_b.unsqueeze(2) * p_a.unsqueeze(1)).reshape(mb, 6)
                if student_mask_brake:
                    p_ab[:, 2] = 0.0
                    p_ab[:, 5] = 0.0
                    p_ab = p_ab / p_ab.sum(-1, keepdim=True).clamp_min(1e-8)
            out[:, 0, :8] = p_sd
            out[:, 1, :s_heads[1]] = p_ab
            out[:, 2, :2] = p_e
            return out

        if self.action_mode == "factorized" and student_action_mode == "factorized":
            for hi, tp in enumerate(t_probs_list):
                k = min(tp.shape[-1], s_heads[hi])
                out[:, hi, :k] = tp[:, :k]
                if hi == 1 and student_mask_brake and s_heads[hi] > 2:
                    out[:, hi, 2] = 0.0
                out[:, hi, :s_heads[hi]] = out[:, hi, :s_heads[hi]] / out[:, hi, :s_heads[hi]].sum(-1, keepdim=True).clamp_min(1e-8)
            return out

        # joint -> factorized (exact marginals)
        p_sd, p_ab, p_ex = t_probs_list[0], t_probs_list[1], t_probs_list[2]
        p_s = p_sd[:, 0:4] + p_sd[:, 4:8]
        p_d = torch.stack((p_sd[:, 0:4].sum(-1), p_sd[:, 4:8].sum(-1)), dim=-1)
        if p_ab.shape[-1] == 4:
            p_a = torch.stack((p_ab[:, 0] + p_ab[:, 2], p_ab[:, 1] + p_ab[:, 3], torch.zeros(mb, device=dev)), dim=-1)
            p_b = torch.stack((p_ab[:, 0:2].sum(-1), p_ab[:, 2:4].sum(-1)), dim=-1)
        else:
            p_a = p_ab[:, 0:3] + p_ab[:, 3:6]
            p_b = torch.stack((p_ab[:, 0:3].sum(-1), p_ab[:, 3:6].sum(-1)), dim=-1)
        for hi, tp in enumerate((p_s, p_a, p_d, p_b, p_ex)):
            k = min(tp.shape[-1], s_heads[hi])
            out[:, hi, :k] = tp[:, :k]
            out[:, hi, :s_heads[hi]] = out[:, hi, :s_heads[hi]] / out[:, hi, :s_heads[hi]].sum(-1, keepdim=True).clamp_min(1e-8)
        return out


_ENCODE_GRID = np.indices(HEADS, dtype=np.int64).reshape(len(HEADS), -1).T
_ENCODE_LUT = encode_actions(_ENCODE_GRID).reshape(HEADS)


def encode(action):
    a = action.cpu().numpy()
    return _ENCODE_LUT[a[..., 0], a[..., 1], a[..., 2], a[..., 3], a[..., 4]]


def encode_gpu(action):
    """Device-resident 5-head -> 0..95 action ID encoding with zero host transfers."""
    lut = _GPU_ENCODE_LUTS.get(action.device)
    if lut is None:
        lut = torch.as_tensor(_ENCODE_LUT, dtype=torch.uint8, device=action.device)
        _GPU_ENCODE_LUTS[action.device] = lut
    return lut[action[..., 0], action[..., 1], action[..., 2], action[..., 3], action[..., 4]]


def warmup_gpu_norm(policy, env, heads, reverse_start=False, steps=150):
    """Warm up observation normalization entirely on the GPU without host copies."""
    dev = next(policy.parameters()).device
    obs = env.reset().clone()
    B = obs.shape[0]
    chunk_steps = max(1, 65536 // max(1, B))
    warm = [obs]
    warm_accel = 2 if reverse_start else 1
    for _ in range(steps):
        action = torch.stack([torch.randint(0, h, (B,), device=dev) for h in HEADS], -1)
        action[:, 1] = torch.where(torch.rand(B, device=dev) < 0.8, warm_accel, action[:, 1])
        obs = env.step(action)[0].clone()
        warm.append(obs)
        if len(warm) >= chunk_steps:
            policy.update_norm(torch.cat(warm, dim=0))
            warm.clear()
    if warm:
        policy.update_norm(torch.cat(warm, dim=0))
        warm.clear()
    del warm
    return env.reset().clone()


def resolve_obs_buf_dtype(name, device):
    """Resolve --obs-buf-dtype {auto,bf16,fp16,fp32} to (torch.dtype, canonical_name)."""
    key = str(name or "auto").strip().lower()
    if key == "fp32":
        return torch.float32, "fp32"
    if key == "fp16":
        return torch.float16, "fp16"
    if key == "bf16":
        if isinstance(device, torch.device) and device.type == "cuda" and not torch.cuda.is_bf16_supported():
            print("WARNING --obs-buf-dtype bf16 not supported on this GPU; falling back to fp32", flush=True)
            return torch.float32, "fp32"
        return torch.bfloat16, "bf16"
    if isinstance(device, torch.device) and device.type == "cuda" and torch.cuda.is_bf16_supported():
        return torch.bfloat16, "bf16"
    return torch.float32, "fp32"


def _copy_obs_into_buf(dst, src):
    """Write fp32 observations into fp32/bf16/fp16 buffer (clamping fp16 to prevent inf overflow)."""
    if dst.dtype == torch.float16:
        dst.copy_(src.clamp(-65504.0, 65504.0))
    else:
        dst.copy_(src)


def gather_obs_history(obs_buf, ep_age_buf, idx, B, hist_frames, out_dtype=torch.float32):
    """Gather newest-first (mb, H*F) observations from single-frame (T+H-1, B, F) obs_buf (0-ULP in fp32)."""
    if ep_age_buf is None or int(hist_frames) <= 1:
        b_obs = obs_buf.reshape(-1, obs_buf.shape[-1])[idx]
        return b_obs.clone() if b_obs.dtype == out_dtype else b_obs.to(out_dtype)
    H = int(hist_frames)
    F_dim = int(obs_buf.shape[-1])
    t_idx = torch.div(idx, B, rounding_mode="floor")
    b_idx = idx - t_idx * B
    age = ep_age_buf[t_idx, b_idx].to(torch.long)
    base_t = t_idx + (H - 1)
    out = torch.empty((idx.shape[0], H * F_dim), dtype=out_dtype, device=obs_buf.device)
    for k in range(H):
        src_t = base_t - age.clamp_max(k)
        out[:, k * F_dim : (k + 1) * F_dim].copy_(obs_buf[src_t, b_idx])
    return out


def gather_norm_obs_history(obs_buf, ep_age_buf, idx, B, hist_frames, obs_mean, obs_denom, *, out_bf16=False, use_fused=True):
    """Single-kernel Triton fused single-frame H-history gather + normalize + clamp(-8,8) + cast to bf16/fp32."""
    H = max(1, int(hist_frames)) if ep_age_buf is not None else 1
    F_dim = int(obs_buf.shape[-1])
    out_dtype = torch.bfloat16 if (out_bf16 and obs_buf.is_cuda) else torch.float32
    if use_fused and triton is not None and obs_buf.is_cuda:
        mb = int(idx.shape[0])
        out = torch.empty((mb, H * F_dim), dtype=out_dtype, device=obs_buf.device)
        block_f = 1 << (F_dim - 1).bit_length()
        has_age = ep_age_buf is not None and H > 1
        age_arg = ep_age_buf if has_age else idx  # unused when HAS_AGE=False
        _fused_gather_norm_obs_kernel[(mb, H)](
            obs_buf, age_arg, idx, obs_mean, obs_denom, out,
            int(B), F_dim, H,
            BLOCK_F=block_f,
            HAS_AGE=has_age,
            OUT_BF16=(out_dtype == torch.bfloat16),
        )
        return out
    b_obs = gather_obs_history(obs_buf, ep_age_buf, idx, B, hist_frames, out_dtype=torch.float32)
    b_obs.sub_(obs_mean).div_(obs_denom).clamp_(-8.0, 8.0)
    return b_obs.to(out_dtype) if out_dtype != torch.float32 else b_obs


def _pack_padded_heads(x_padded, heads):
    """Pack `(M, n_heads, max_h)` valid entries into compact `(M, sum(heads))` tensor."""
    return torch.cat([x_padded[:, hi, :h] for hi, h in enumerate(heads)], dim=-1)


def _unpack_padded_heads(packed, head_idx_flat, n_heads):
    """Unpack compact `(M, sum(heads))` tensor back into `(M, n_heads, max_h)` fp32 layout."""
    return packed.to(torch.float32).index_select(-1, head_idx_flat).view(packed.shape[0], n_heads, -1)


class CudaGraphActor:
    """Zero-overhead BF16 + CUDA Graph wrapper for training rollout `actor.act(cur_obs)`.

    Captures `norm -> BF16 actor/critic -> Gumbel-max -> logp -> decode_to_env_action` into a single
    CUDA Graph replay while automatically reflecting in-place weight updates (`actor.load_state_dict`,
    `optim.step`, `merge_norm_stats`). Verifies parameter/buffer `data_ptr()` stability and falls back
    cleanly to eager BF16/FP32 if disabled or unsupported.
    """

    def __init__(self, policy, *, use_amp=False, use_cuda_graph=True):
        self.policy = policy
        self.use_amp = bool(use_amp)
        self.use_cuda_graph = bool(use_cuda_graph)
        self._graph = None
        self._static_obs = None
        self._out_choice = None
        self._out_env_act = None
        self._out_logp = None
        self._out_val = None
        self._cap_key = None
        self._graph_failed = False

    def _ptr_sig(self):
        p = self.policy
        a_w = next(p.actor.parameters()).data_ptr()
        c_w = next(p.critic.parameters()).data_ptr()
        return (p.obs_mean.data_ptr(), p.obs_var.data_ptr(), a_w, c_w)

    @torch.inference_mode()
    def _eager_step(self, obs):
        choice, logp, val = self.policy.act(obs, deterministic=False, use_amp=self.use_amp)
        env_act = self.policy.decode_to_env_action(choice)
        return choice, env_act, logp, val

    def _ensure_captured(self, obs):
        key = (tuple(obs.shape), obs.dtype, obs.device, self._ptr_sig())
        if self._graph is not None and self._cap_key == key:
            return True
        if not self.use_cuda_graph or self._graph_failed or obs.device.type != "cuda":
            return False
        try:
            self._static_obs = obs.clone()
            s = torch.cuda.Stream(device=obs.device)
            s.wait_stream(torch.cuda.current_stream(obs.device))
            with torch.cuda.stream(s):
                for _ in range(3):
                    self._eager_step(self._static_obs)
            torch.cuda.current_stream(obs.device).wait_stream(s)
            g = torch.cuda.CUDAGraph()
            with torch.cuda.graph(g, stream=s):
                self._out_choice, self._out_env_act, self._out_logp, self._out_val = self._eager_step(self._static_obs)
            torch.cuda.current_stream(obs.device).wait_stream(s)
            self._graph = g
            self._cap_key = key
            return True
        except RuntimeError as exc:
            self._graph = None
            self._graph_failed = True
            print(f"WARNING actor CUDA Graph capture fell back to eager: {exc}", flush=True)
            return False

    @torch.inference_mode()
    def act_with_env_action(self, obs):
        if self._ensure_captured(obs):
            self._static_obs.copy_(obs)
            self._graph.replay()
            return self._out_choice, self._out_env_act, self._out_logp, self._out_val
        return self._eager_step(obs)

    @torch.inference_mode()
    def value(self, obs):
        return self.policy.value(obs, use_amp=self.use_amp)


def warmup_v173_triton_kernels(device="cuda"):
    """Pre-compile all V17.3 Triton kernels in one shot before multi-slot launch (zero cold-compile jitter)."""
    if triton is None or not torch.cuda.is_available():
        return
    dev = torch.device(device)
    B, T, F_dim, H = 64, 4, 176, 4
    D = F_dim * H
    obs_sf = torch.zeros((T + H - 1, B, F_dim), dtype=torch.bfloat16, device=dev)
    age = torch.zeros((T, B), dtype=torch.uint8, device=dev)
    idx = torch.arange(B, dtype=torch.long, device=dev)
    mean = torch.zeros(D, dtype=torch.float32, device=dev)
    denom = torch.ones(D, dtype=torch.float32, device=dev)
    for out_bf16 in (False, True):
        gather_norm_obs_history(obs_sf, age, idx, B, H, mean, denom, out_bf16=out_bf16)
    obs1 = torch.zeros((T, B, 160), dtype=torch.float32, device=dev)
    gather_norm_obs_history(obs1, None, idx, B, 1, mean[:160], denom[:160], out_bf16=False)

    # Warmup _collect_cut_obs_kernel (bf16 & fp32), _fused_ret_norm_step_kernel (with/without shaping), _fused_gae_kernel
    tail = torch.zeros((B, 6), dtype=torch.float32, device=dev)
    fin = torch.zeros((B, D), dtype=torch.float32, device=dev)
    cur = torch.zeros((B, D), dtype=torch.float32, device=dev)
    cut_cnt = torch.zeros(1, dtype=torch.int32, device=dev)
    cut_t = torch.zeros(B, dtype=torch.int32, device=dev)
    cut_b = torch.zeros(B, dtype=torch.int32, device=dev)
    for dt, code in ((torch.bfloat16, 1), (torch.float32, 0)):
        cut_obs = torch.zeros((B, F_dim), dtype=dt, device=dev)
        _collect_cut_obs_kernel[(B,)](tail, tail.stride(0), fin, fin.stride(0), cut_obs, cut_t, cut_b, cut_cnt,
                                      0, B, F_dim, B, BLOCK_D=256, OUT_DTYPE_CODE=code)
    ret_acc = torch.zeros(B, dtype=torch.float64, device=dev)
    rm, rv, rc = (torch.ones((), dtype=torch.float64, device=dev) for _ in range(3))
    rew = torch.zeros((T, B), dtype=torch.float32, device=dev)
    done_b = torch.zeros((T, B), dtype=torch.bool, device=dev)
    val = torch.zeros((T, B), dtype=torch.float32, device=dev)
    last_v = torch.zeros(B, dtype=torch.float32, device=dev)
    for has_sh in (False, True):
        for b_blk in (64, 1024):
            _fused_ret_norm_step_kernel[(1,)](
                tail, tail.stride(0), ret_acc, rm, rv, rc, rew[0], done_b[0].view(torch.uint8),
                cur, cur.stride(0), cur, cur.stride(0), fin, fin.stride(0),
                B, 0.997, float(MAX_RET_COUNT), 0.015 if has_sh else 0.0, 0.08 if has_sh else 0.0, 0,
                BLOCK_B=b_blk, DONE_IS_BOOL=True, HAS_V17_SHAPING=has_sh,
            )
    compute_gae(rew, done_b, val, last_v, 0.997, 0.95, fused=True)

    # Warmup _fused_dagger_query_kernel
    pos = torch.zeros((B, 3), dtype=torch.float32, device=dev)
    tp = torch.linspace(0.0, 100.0, 128, dtype=torch.float32, device=dev)
    tpos = torch.zeros((128, 2), dtype=torch.float32, device=dev)
    ttan = torch.ones((128, 2), dtype=torch.float32, device=dev)
    tact = torch.zeros((128, 5), dtype=torch.uint8, device=dev)
    sec = torch.zeros(B, dtype=torch.int32, device=dev)
    oa = torch.empty((B, 5), dtype=torch.uint8, device=dev)
    ow = torch.empty(B, dtype=torch.float16, device=dev)
    for blk in (64, 128):
        _fused_dagger_query_kernel[(triton.cdiv(B, blk),)](
            cur, cur.stride(0), pos, pos.stride(0), 2, pos, pos.stride(0), 2, pos, pos.stride(0), 2,
            pos, pos.stride(0), sec, tp, tpos, ttan, 128, tp, tact, 128, oa, ow,
            B, 7422.0, 100.0, 650.0, 208.0, 1.0, 1.0, HAS_SEC=True, BLOCK_B=blk,
        )
    torch.cuda.synchronize(dev)


class RolloutSlot:
    """Persistent GPU rollout buffer slot for Ping-Pong double buffering (zero per-round alloc churn).

    Optimizations #1 + #2 + #3:
    - Single-frame obs_buf `(T + H - 1, B, F)` in `bf16`/`fp16`/`fp32` + `ep_age_buf: uint8 (T, B)`
    - Compressed `act_buf: uint8 (T, B, n_heads)` & `done_buf: bool (T, B)`
    """

    def __init__(self, T, B, obs_dim, num_heads, device, *,
                 hist_frames=1, frame_obs_dim=None, obs_buf_dtype=torch.float32,
                 has_dagger=False):
        self.T = int(T)
        self.B = int(B)
        self.obs_dim = int(obs_dim)
        self.hist_frames = max(1, int(hist_frames))
        self.frame_obs_dim = int(frame_obs_dim if (frame_obs_dim is not None and int(frame_obs_dim) * self.hist_frames == self.obs_dim) else (self.obs_dim // self.hist_frames))
        self.obs_buf_dtype = obs_buf_dtype
        self.single_frame = self.hist_frames > 1
        if self.single_frame:
            self.obs_buf = torch.empty(self.T + self.hist_frames - 1, self.B, self.frame_obs_dim, dtype=obs_buf_dtype, device=device)
            self.ep_age_buf = torch.empty(self.T, self.B, dtype=torch.uint8, device=device)
        else:
            self.obs_buf = torch.empty(self.T, self.B, self.obs_dim, dtype=obs_buf_dtype, device=device)
            self.ep_age_buf = None
        self.act_buf = torch.empty(self.T, self.B, int(num_heads), dtype=torch.uint8, device=device)
        self.logp_buf = torch.empty(self.T, self.B, dtype=torch.float32, device=device)
        self.rew_buf = torch.empty(self.T, self.B, dtype=torch.float32, device=device)
        self.done_buf = torch.empty(self.T, self.B, dtype=torch.bool, device=device)
        self.val_buf = torch.empty(self.T, self.B, dtype=torch.float32, device=device)
        self.last_value = torch.empty(self.B, dtype=torch.float32, device=device)
        self.teacher_act_buf = torch.empty(self.T, self.B, 5, dtype=torch.uint8, device=device) if has_dagger else None
        self.teacher_w_buf = torch.empty(self.T, self.B, dtype=torch.float16, device=device) if has_dagger else None

    def nbytes(self):
        tensors = (self.obs_buf, self.ep_age_buf, self.act_buf, self.logp_buf, self.rew_buf,
                   self.done_buf, self.val_buf, self.last_value, self.teacher_act_buf, self.teacher_w_buf)
        return sum(t.numel() * t.element_size() for t in tensors if t is not None)


class RolloutWorkspace:
    """Shared default-stream scratch buffers reused across rounds (never touched by async learn_stream)."""

    def __init__(self, T, B, obs_dim, device, *,
                 hist_frames=1, frame_obs_dim=None, obs_buf_dtype=torch.float32,
                 use_v17_shaping=False, collect_norm_stats=False):
        self.T = int(T)
        self.B = int(B)
        self.obs_dim = int(obs_dim)
        self.hist_frames = max(1, int(hist_frames))
        self.frame_obs_dim = int(frame_obs_dim if (frame_obs_dim is not None and int(frame_obs_dim) * self.hist_frames == self.obs_dim) else (self.obs_dim // self.hist_frames))
        self.cut_dim = self.frame_obs_dim if self.hist_frames > 1 else self.obs_dim
        self.obs_buf_dtype = obs_buf_dtype
        self.tail_buf = torch.empty(self.T, self.B, 6, dtype=torch.float32, device=device)
        # Compact sparse truncation buffer: single-frame in obs_buf_dtype with cap max(B*4, 8192) (~2.75 MiB @ B=2048 bf16)
        self.cut_cap = min(self.T * self.B, max(self.B * 4, 8192))
        use_triton_gpu = bool(triton is not None and device.type == "cuda")
        buf_rows = self.cut_cap if use_triton_gpu else (self.cut_cap + 1)
        self.cut_obs_buf = torch.empty(buf_rows, self.cut_dim, dtype=obs_buf_dtype, device=device)
        self.cut_t_buf = torch.empty(buf_rows, dtype=torch.int32, device=device)
        self.cut_b_buf = torch.empty(buf_rows, dtype=torch.int32, device=device)
        self.cut_cnt_gpu = torch.zeros(1, dtype=torch.int32, device=device)
        self.cur_obs = torch.empty(self.B, self.obs_dim, dtype=torch.float32, device=device)
        self.shaped_tail = torch.empty(self.B, 6, dtype=torch.float32, device=device) if (use_v17_shaping and not use_triton_gpu) else None
        # Batched unquantized fp32 staging buffer (<=32768 rows = <=22 MiB) for 8x-32x fewer fp64 Chan reductions
        self.norm_chunk_steps = max(1, min(32, self.T, 32768 // max(1, self.B))) if collect_norm_stats else 0
        self.norm_stage_buf = (
            torch.empty(self.norm_chunk_steps, self.B, self.frame_obs_dim, dtype=torch.float32, device=device)
            if collect_norm_stats else None
        )

    def nbytes(self):
        tensors = (self.tail_buf, self.cut_obs_buf, self.cut_t_buf, self.cut_b_buf,
                   self.cut_cnt_gpu, self.cur_obs, self.shaped_tail, self.norm_stage_buf)
        return sum(t.numel() * t.element_size() for t in tensors if t is not None)


def collect_gpu_rollout(actor, env, obs, T, heads, gamma, ret_var_gpu, ret_count_gpu, returns_acc_gpu,
                        record_cuda_events=True, ret_mean_gpu=None, cut_chunk_size=CUT_VALUE_CHUNK_SIZE,
                        profile_steps=False, drag_drift_penalty=0.0, mini_boost_bonus=0.0, obs_cur_offset=0,
                        dagger_teacher=None, dagger_on_scale=1.0, dagger_off_scale=1.0,
                        hist_frames=1, frame_obs_dim=None, obs_buf_dtype=torch.float32,
                        ep_age=None, slot=None, workspace=None, collect_norm_stats=False):
    """Run one T-decision PPO rollout entirely on GPU tensors.

    V17.2 VRAM optimizations (#1 + #2 + #3):
    - Single-frame lossless obs_buf `(T + H - 1, B, F)` + `ep_age_buf: uint8 (T, B)` when `hist_frames > 1` (4x smaller)
    - Persistent Ping-Pong `RolloutSlot` + `RolloutWorkspace` reuse (zero per-round alloc churn), `act_buf: uint8`,
      `done_buf: bool`, and single-frame `cut_obs_buf` with exact 4-frame history reconstruction for `done==2` bootstrap
    - `obs_buf_dtype` (`bf16`/`fp16`/`fp32`) + unquantized fp32->fp64 streaming single-frame Chan norm accumulation
    """
    B, D = obs.shape
    dev = obs.device
    H = max(1, int(slot.hist_frames if slot is not None else hist_frames))
    F_dim = int(slot.frame_obs_dim if slot is not None else (frame_obs_dim if frame_obs_dim is not None else (D // H)))
    single_frame = H > 1
    buf_dtype = slot.obs_buf_dtype if slot is not None else obs_buf_dtype

    if slot is not None:
        obs_buf = slot.obs_buf
        ep_age_buf = slot.ep_age_buf
        act_buf = slot.act_buf
        logp_buf = slot.logp_buf
        rew_buf = slot.rew_buf
        done_buf = slot.done_buf
        val_buf = slot.val_buf
        last_value = slot.last_value
        teacher_act_buf = slot.teacher_act_buf if dagger_teacher is not None else None
        teacher_w_buf = slot.teacher_w_buf if dagger_teacher is not None else None
    else:
        if single_frame:
            obs_buf = torch.empty(T + H - 1, B, F_dim, dtype=buf_dtype, device=dev)
            ep_age_buf = torch.empty(T, B, dtype=torch.uint8, device=dev)
        else:
            obs_buf = torch.empty(T, B, D, dtype=buf_dtype, device=dev)
            ep_age_buf = None
        act_buf = torch.empty(T, B, len(heads), dtype=torch.uint8, device=dev)
        logp_buf, rew_buf, val_buf = (torch.empty(T, B, dtype=torch.float32, device=dev) for _ in range(3))
        done_buf = torch.empty(T, B, dtype=torch.bool, device=dev)
        last_value = None
        teacher_act_buf = torch.empty(T, B, 5, dtype=torch.uint8, device=dev) if dagger_teacher is not None else None
        teacher_w_buf = torch.empty(T, B, dtype=torch.float16, device=dev) if dagger_teacher is not None else None

    if ret_mean_gpu is None:
        ret_mean_gpu = torch.zeros((), dtype=torch.float64, device=dev)

    use_triton_gpu = bool(triton is not None and dev.type == "cuda")
    use_v17_shaping = bool(drag_drift_penalty > 0.0 or mini_boost_bonus > 0.0)
    cut_dim = F_dim if single_frame else D

    if workspace is not None:
        tail_buf = workspace.tail_buf
        cut_cap = workspace.cut_cap
        cut_obs_buf = workspace.cut_obs_buf
        cut_t_buf = workspace.cut_t_buf
        cut_b_buf = workspace.cut_b_buf
        cut_cnt_gpu = workspace.cut_cnt_gpu
        cut_cnt_gpu.zero_()
        cur_obs = workspace.cur_obs
        if cur_obs.data_ptr() != obs.data_ptr():
            cur_obs.copy_(obs)
        shaped_tail = workspace.shaped_tail if (use_v17_shaping and not use_triton_gpu) else None
        if collect_norm_stats:
            norm_stage_buf = workspace.norm_stage_buf
            norm_chunk_steps = workspace.norm_chunk_steps
            if norm_stage_buf is None:
                norm_chunk_steps = max(1, min(32, T, 32768 // max(1, B)))
                norm_stage_buf = torch.empty(norm_chunk_steps, B, F_dim, dtype=torch.float32, device=dev)
        else:
            norm_stage_buf = None
            norm_chunk_steps = 0
        owns_workspace = False
    else:
        tail_buf = torch.empty(T, B, 6, dtype=torch.float32, device=dev)
        cut_cap = min(T * B, max(B * 4, 8192))
        buf_rows = cut_cap if use_triton_gpu else (cut_cap + 1)
        cut_obs_buf = torch.empty(buf_rows, cut_dim, dtype=buf_dtype, device=dev)
        cut_t_buf = torch.empty(buf_rows, dtype=torch.int32, device=dev)
        cut_b_buf = torch.empty(buf_rows, dtype=torch.int32, device=dev)
        cut_cnt_gpu = torch.zeros(1, dtype=torch.int32, device=dev)
        cur_obs = obs.clone()
        shaped_tail = torch.empty((B, 6), dtype=torch.float32, device=dev) if (use_v17_shaping and not use_triton_gpu) else None
        norm_chunk_steps = max(1, min(32, T, 32768 // max(1, B))) if collect_norm_stats else 0
        norm_stage_buf = torch.empty((norm_chunk_steps, B, F_dim), dtype=torch.float32, device=dev) if collect_norm_stats else None
        owns_workspace = True

    if single_frame:
        # Prefix slots 0..H-2 hold initial history frames [f_{-(H-1)}, ..., f_{-1}] before step t=0.
        for p in range(H - 1):
            lag = (H - 1) - p
            _copy_obs_into_buf(obs_buf[p], cur_obs[:, lag * F_dim : (lag + 1) * F_dim])
        if ep_age is None:
            # Prefix 0..H-2 already mirrors cur_obs's fill_obs_history padding, so H-1 is exact even on fresh reset!
            ep_age_cur = torch.full((B,), H - 1, dtype=torch.uint8, device=dev)
        else:
            ep_age_cur = ep_age
        zero_u8 = torch.zeros((), dtype=torch.uint8, device=dev)
        max_age_u8 = H - 1
    else:
        ep_age_cur = None

    if use_triton_gpu:
        block_d = 1 << (cut_dim - 1).bit_length()
        ret_block_b = 1024 if B >= 512 else max(64, 1 << (B - 1).bit_length())
        out_dtype_code = 1 if buf_dtype == torch.bfloat16 else (2 if buf_dtype == torch.float16 else 0)
        done_is_bool = bool(done_buf.dtype == torch.bool)
    else:
        env_idx_i32 = torch.arange(B, dtype=torch.int32, device=dev)

    norm_mean_f64 = None
    norm_m2_f64 = None
    norm_n = 0.0
    norm_stage_ptr = 0
    has_graph_act = hasattr(actor, "act_with_env_action")

    def _flush_norm_stage(n_rows_steps):
        nonlocal norm_mean_f64, norm_m2_f64, norm_n
        flat_stage = norm_stage_buf[:n_rows_steps].reshape(n_rows_steps * B, F_dim)
        s_mean, s_var, s_n = Policy._chunked_mean_var_f64(flat_stage, chunk_size=16384)
        s_m2 = s_var * s_n
        if norm_mean_f64 is None:
            norm_mean_f64 = s_mean
            norm_m2_f64 = s_m2
            norm_n = s_n
        else:
            new_n = norm_n + s_n
            d_m = s_mean - norm_mean_f64
            norm_mean_f64 = norm_mean_f64 + d_m * (s_n / new_n)
            norm_m2_f64 = norm_m2_f64 + s_m2 + d_m.square() * (norm_n * s_n / new_n)
            norm_n = new_n

    n_outcomes = len(OUTCOMES)
    max_ret_cnt = torch.tensor(MAX_RET_COUNT, dtype=torch.float64, device=dev)
    use_events = bool(record_cuda_events and dev.type == "cuda")
    if use_events and profile_steps:
        pool_key = (dev, T)
        sim_events = _GPU_SIM_EVENT_POOL.get(pool_key)
        if sim_events is None:
            sim_events = [(torch.cuda.Event(enable_timing=True), torch.cuda.Event(enable_timing=True))
                          for _ in range(T)]
            _GPU_SIM_EVENT_POOL[pool_key] = sim_events
        round_pair = None
    elif use_events:
        pool_key = (dev, 1)
        round_pair = _GPU_SIM_EVENT_POOL.get(pool_key)
        if round_pair is None:
            round_pair = [(torch.cuda.Event(enable_timing=True), torch.cuda.Event(enable_timing=True))]
            _GPU_SIM_EVENT_POOL[pool_key] = round_pair
        sim_events = None
    else:
        sim_events = None
        round_pair = None
    use_inplace = bool(getattr(env, "supports_inplace_step", False))
    sim_wall_s = 0.0

    if round_pair is not None:
        round_pair[0][0].record()

    for t in range(T):
        if has_graph_act:
            action, env_action, logp, value = actor.act_with_env_action(cur_obs)
        else:
            action, logp, value = actor.act(cur_obs)
            env_action = actor.decode_to_env_action(action)
        if single_frame:
            _copy_obs_into_buf(obs_buf[t + H - 1], cur_obs[:, :F_dim])
            ep_age_buf[t].copy_(ep_age_cur)
        else:
            _copy_obs_into_buf(obs_buf[t], cur_obs)
        if collect_norm_stats:
            norm_stage_buf[norm_stage_ptr].copy_(cur_obs[:, :F_dim])
            norm_stage_ptr += 1
            if norm_stage_ptr >= norm_chunk_steps:
                _flush_norm_stage(norm_stage_ptr)
                norm_stage_ptr = 0
        act_buf[t].copy_(action)
        logp_buf[t] = logp
        val_buf[t] = value
        if dagger_teacher is not None:
            dagger_teacher.query_env_step(
                cur_obs, env, on_tube_scale=dagger_on_scale, off_tube_scale=dagger_off_scale,
                out_act=teacher_act_buf[t], out_w=teacher_w_buf[t],
            )
        if sim_events is not None:
            sim_events[t][0].record()
            next_obs, final_obs, tail = env.step(env_action, copy=False) if use_inplace else env.step(env_action)
            sim_events[t][1].record()
        elif round_pair is not None:
            next_obs, final_obs, tail = env.step(env_action, copy=False) if use_inplace else env.step(env_action)
        else:
            tick = time.perf_counter()
            next_obs, final_obs, tail = env.step(env_action, copy=False) if use_inplace else env.step(env_action)
            sim_wall_s += time.perf_counter() - tick

        # Sparse capture of pre-reset single-frame final_obs + fused V17 shaping & return-norm step!
        if use_triton_gpu:
            tail_buf[t].copy_(tail)
            _collect_cut_obs_kernel[(B,)](
                tail, tail.stride(0), final_obs, final_obs.stride(0),
                cut_obs_buf, cut_t_buf, cut_b_buf, cut_cnt_gpu,
                t, B, cut_dim, cut_cap,
                BLOCK_D=block_d,
                OUT_DTYPE_CODE=out_dtype_code,
            )
            done_out_arg = done_buf[t].view(torch.uint8) if done_is_bool else done_buf[t]
            _fused_ret_norm_step_kernel[(1,)](
                tail, tail.stride(0),
                returns_acc_gpu,
                ret_mean_gpu, ret_var_gpu, ret_count_gpu,
                rew_buf[t], done_out_arg,
                cur_obs, cur_obs.stride(0),
                next_obs, next_obs.stride(0),
                final_obs, final_obs.stride(0),
                B, float(gamma), float(MAX_RET_COUNT),
                float(drag_drift_penalty), float(mini_boost_bonus), int(obs_cur_offset),
                BLOCK_B=ret_block_b,
                DONE_IS_BOOL=done_is_bool,
                HAS_V17_SHAPING=use_v17_shaping,
            )
        else:
            if use_v17_shaping:
                shaped_tail.copy_(tail)
                o0 = int(obs_cur_offset)
                ended_b = (tail[:, 1] != 0).unsqueeze(-1)
                step_obs = torch.where(ended_b, final_obs[:, o0 : o0 + 24], next_obs[:, o0 : o0 + 24])
                if drag_drift_penalty > 0.0:
                    drifting = step_obs[:, 7] > 0.5
                    drift_s = step_obs[:, 9] * 2.0
                    abs_slip = step_obs[:, 10].abs()
                    fwd_kmh = step_obs[:, 0] * 216.0
                    over_drag = drifting & (drift_s > 0.55) & ((abs_slip > 0.72) | (fwd_kmh < 225.0))
                    drag_pen = torch.where(
                        over_drag,
                        float(drag_drift_penalty) * (1.0 + (drift_s - 0.55).clamp(0.0, 1.5)),
                        0.0,
                    )
                    shaped_tail[:, 0].sub_(drag_pen)
                if mini_boost_bonus > 0.0:
                    prev_mini = cur_obs[:, o0 + 16] > 0.5
                    cur_mini = step_obs[:, 16] > 0.5
                    cur_norm = step_obs[:, 17] > 0.5
                    mini_hit = (cur_mini & (~prev_mini)) | (prev_mini & cur_norm)
                    shaped_tail[:, 0].add_(torch.where(mini_hit, float(mini_boost_bonus), 0.0))
                eff_tail = shaped_tail
            else:
                eff_tail = tail

            tail_buf[t].copy_(eff_tail)
            reward64 = eff_tail[:, 0].to(torch.float64)
            done = eff_tail[:, 1]
            is_cut = done == 2
            csum = is_cut.to(torch.int32).cumsum(0)
            c_slot = torch.where(is_cut, cut_cnt_gpu[0] + csum - 1, cut_cap)
            c_slot = torch.where(c_slot < cut_cap, c_slot, cut_cap)
            cut_src = final_obs[:, :cut_dim]
            if cut_obs_buf.dtype == torch.float16:
                cut_src = cut_src.clamp(-65504.0, 65504.0)
            cut_obs_buf[c_slot] = cut_src.to(cut_obs_buf.dtype)
            cut_t_buf[c_slot] = t
            cut_b_buf[c_slot] = env_idx_i32
            cut_cnt_gpu[0].add_(csum[-1])

            returns_acc_gpu.mul_(gamma).add_(reward64)
            batch_mean = returns_acc_gpu.mean()
            batch_var = returns_acc_gpu.var(correction=0)
            eff_count = torch.minimum(ret_count_gpu, max_ret_cnt)
            total_cnt = eff_count + B
            delta_m = batch_mean - ret_mean_gpu
            new_var = (ret_var_gpu * eff_count + batch_var * B + delta_m.square() * (eff_count * B / total_cnt)) / total_cnt
            ret_mean_gpu.copy_(ret_mean_gpu + delta_m * (B / total_cnt))
            ret_var_gpu.copy_(new_var.clamp_min(1e-12))
            ret_count_gpu.copy_(torch.minimum(ret_count_gpu + B, max_ret_cnt))
            scaled = (reward64 / (ret_var_gpu.sqrt() + 1e-8)).to(torch.float32)

            ended_mask = done != 0
            returns_acc_gpu.masked_fill_(ended_mask, 0.0)

            rew_buf[t] = scaled
            done_buf[t] = ended_mask if done_buf.dtype == torch.bool else ended_mask.to(torch.float32)

        if single_frame:
            ep_age_cur.copy_(torch.where(done_buf[t], zero_u8, (ep_age_cur + 1).clamp_max(max_age_u8)))
        cur_obs.copy_(next_obs)

    if collect_norm_stats and norm_stage_ptr > 0:
        _flush_norm_stage(norm_stage_ptr)
        norm_stage_ptr = 0

    if round_pair is not None:
        round_pair[0][1].record()
        sim_events = round_pair

    # Evaluate critic ONLY on sparse done==2 truncated rows, reconstructing full H-frame history when single_frame=True!
    n_cuts = int(cut_cnt_gpu.item())
    if n_cuts > 0:
        used_cuts = min(n_cuts, cut_cap)
        if n_cuts > cut_cap:
            print(f"WARNING collect_gpu_rollout: truncated rows ({n_cuts}) exceeded sparse buffer ({cut_cap})", flush=True)
        t_idx = cut_t_buf[:used_cuts].to(torch.long)
        b_idx = cut_b_buf[:used_cuts].to(torch.long)
        chunk = max(1, min(int(cut_chunk_size), 8192))
        cut_vals = torch.empty(used_cuts, dtype=torch.float32, device=dev)
        for c0 in range(0, used_cuts, chunk):
            c1 = min(used_cuts, c0 + chunk)
            if single_frame:
                # Reconstruct exact newest-first final_obs = [cut_frame(t+1), obs_t, obs_{t-1}, ...]
                tc = t_idx[c0:c1]
                bc = b_idx[c0:c1]
                age_c = ep_age_buf[tc, bc].to(torch.long)
                base_t = tc + (H - 1)
                recon = torch.empty((c1 - c0, D), dtype=torch.float32, device=dev)
                recon[:, :F_dim].copy_(cut_obs_buf[c0:c1])
                for k in range(1, H):
                    src_t = base_t - age_c.clamp_max(k - 1)
                    recon[:, k * F_dim : (k + 1) * F_dim].copy_(obs_buf[src_t, bc])
                cut_vals[c0:c1] = actor.value(recon)
                del recon
            else:
                c_in = cut_obs_buf[c0:c1]
                if c_in.dtype != torch.float32:
                    c_in = c_in.to(torch.float32)
                cut_vals[c0:c1] = actor.value(c_in)
        rew_buf.index_put_((t_idx, b_idx), gamma * cut_vals, accumulate=True)
    if owns_workspace:
        del cut_obs_buf, cut_t_buf, cut_b_buf, cut_cnt_gpu, norm_stage_buf

    # Vectorized post-rollout episode reductions (replaces T * 14 per-step reduction launches).
    ended_f = (tail_buf[:, :, 1] != 0).reshape(-1).to(torch.float64)
    ep_count_gpu = ended_f.sum()
    ep_m_sum_gpu = (tail_buf[:, :, 3].reshape(-1).to(torch.float64) * ended_f).sum()
    ep_steps_sum_gpu = (tail_buf[:, :, 4].reshape(-1).to(torch.float64) * ended_f).sum()
    outcomes_gpu = torch.zeros(n_outcomes, dtype=torch.float64, device=dev)
    outcomes_gpu.scatter_add_(0, tail_buf[:, :, 2].reshape(-1).to(torch.long).clamp(0, n_outcomes - 1), ended_f)

    if last_value is not None:
        last_value.copy_(actor.value(cur_obs))
    else:
        last_value = actor.value(cur_obs).clone()

    norm_stats = (norm_mean_f64.clone(), (norm_m2_f64 / norm_n).clone(), float(norm_n)) if (collect_norm_stats and norm_mean_f64 is not None) else None
    if single_frame or dagger_teacher is not None or norm_stats is not None:
        samples = (obs_buf, act_buf, logp_buf, rew_buf, done_buf, val_buf, last_value,
                   ep_age_buf, teacher_act_buf, teacher_w_buf, norm_stats)
    else:
        samples = (obs_buf, act_buf, logp_buf, rew_buf, done_buf, val_buf, last_value)
    packed_stats = torch.cat([
        ep_count_gpu.unsqueeze(0),
        ep_m_sum_gpu.unsqueeze(0),
        ep_steps_sum_gpu.unsqueeze(0),
        ret_var_gpu.unsqueeze(0),
        ret_count_gpu.unsqueeze(0),
        outcomes_gpu,
        ret_mean_gpu.unsqueeze(0),
    ])
    return cur_obs, samples, packed_stats, sim_events, sim_wall_s


# 驾驶体检 the environment counts during a race, in the order of bench/race-telemetry.ts TELEMETRY_FIELDS:
# (name, digits shown in the RACE line). Nothing here is rewarded; it says where a model wins or loses time.
TELEMETRY = (("boost_pct", 1), ("dual_pct", 1), ("wall_kmh", 0), ("slow_s", 2), ("path_ratio", 4), ("start_s", 2),
             ("start_boost", 0), ("drifts", 0), ("drift_s", 3), ("full_s", 2), ("cut_s", 2), ("top_kmh", 0), ("avg_kmh", 1))
TELEMETRY_FIELDS = tuple(name for name, _ in TELEMETRY)


def telemetry_text(values):
    """The part of a RACE line that carries the telemetry: ' name=value …', empty when the server sent none."""
    return "".join(f" {name}={values[name]:.{digits}f}" for name, digits in TELEMETRY if name in values)


# Positions in the observation (kartrl.ts observe()): what the kart is doing, for the race summary.
OBS_DRIFTING, OBS_WALL, OBS_MINI_BOOST, OBS_BOOSTER, OBS_EXCEEDING = 7, 15, 16, 17, 21


def race(policy, env, device, deterministic, repeat, stop_file=None, tick_s=TICK_S, eval_timeout=None,
         return_all=False, det_slots=None):
    """Interrupt the eval subprocess even if Python is blocked reading its pipe."""
    done = threading.Event()
    interrupted = []

    def watch():
        eval_seconds = float(eval_timeout) if eval_timeout is not None else eval_wall_seconds(repeat, round(tick_s * 1000))
        deadline = time.monotonic() + eval_seconds
        while not done.wait(0.25):
            reason = ("stop requested" if stop_file is not None and stop_file.exists()
                      else f"evaluation wall-clock timeout (limit={eval_seconds:g} s)" if time.monotonic() >= deadline else None)
            if reason is None:
                continue
            interrupted.append(reason)
            for worker in getattr(env, "workers", ()):
                if getattr(worker, "proc", None) is not None:
                    try:
                        worker.proc.kill()
                    except ProcessLookupError:
                        pass
            return

    watchdog = threading.Thread(target=watch, daemon=True)
    watchdog.start()
    try:
        if return_all and hasattr(env, "total") and int(env.total) > 1:
            result = drive_race_batch(
                policy, env, device, deterministic, repeat,
                interrupt_check=lambda: bool(interrupted), tick_s=tick_s, det_slots=det_slots,
            )
        else:
            result = drive_race(
                policy, env, device, deterministic, repeat,
                interrupt_check=lambda: bool(interrupted), tick_s=tick_s,
            )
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


def drive_race_batch(policy, env, device, deterministic, repeat, interrupt_check=None, tick_s=TICK_S, det_slots=None):
    """Run E parallel GPU official-start eval races in one GpuVecEnv pass with low-frequency D2H syncs.

    By default when det_slots is None and deterministic=True with E>1: slot 0 runs deterministic
    (exact official eval) and slots 1..E-1 run sampled rollouts in parallel.
    Returns a list of E tuples: (outcome, seconds, progress_m, did_summary).
    """
    raw_obs = env.reset()
    if not isinstance(raw_obs, torch.Tensor):
        return [drive_race(policy, env, device, deterministic, repeat, interrupt_check=interrupt_check, tick_s=tick_s)]

    E, obs_dim = int(raw_obs.shape[0]), int(raw_obs.shape[-1])
    dev = raw_obs.device
    has_finish_obs = obs_dim >= 82
    use_inplace = bool(getattr(env, "supports_inplace_step", False))

    if det_slots is None:
        if deterministic and E > 1:
            det_mask = torch.zeros(E, dtype=torch.bool, device=device)
            det_mask[0] = True
            mixed = True
        else:
            det_mask = None
            mixed = False
    else:
        det_mask = torch.as_tensor(det_slots, dtype=torch.bool, device=device)
        mixed = bool(det_mask.any().item() and (~det_mask).any().item())
        if not mixed:
            deterministic = bool(det_mask[0].item())

    act_fn = policy.act_eval if hasattr(policy, "act_eval") else (lambda x, det: policy.act(x, det)[0])
    use_mixed = mixed and hasattr(policy, "act_eval_mixed")

    prev_g = raw_obs[:, 11].clone()
    prev_n = raw_obs[:, 12].clone()
    prev_b = raw_obs[:, OBS_BOOSTER].clone()
    prev_rem = (raw_obs[:, 81] * 1000.0).clone() if has_finish_obs else None

    active = torch.ones(E, dtype=torch.bool, device=dev)
    steps_t = torch.zeros(E, dtype=torch.int64, device=dev)
    drifting_t = torch.zeros(E, dtype=torch.int64, device=dev)
    collisions_t = torch.zeros(E, dtype=torch.int64, device=dev)
    touching_t = torch.zeros(E, dtype=torch.bool, device=dev)
    c_boost_t = torch.zeros(E, dtype=torch.int64, device=dev)
    c_mini_t = torch.zeros(E, dtype=torch.int64, device=dev)
    c_exc_t = torch.zeros(E, dtype=torch.int64, device=dev)
    was_boost = torch.zeros(E, dtype=torch.float32, device=dev)
    was_mini = torch.zeros(E, dtype=torch.float32, device=dev)
    was_exc = torch.zeros(E, dtype=torch.float32, device=dev)

    nan_val = float("nan")
    last_charge_t = torch.full((E,), nan_val, dtype=torch.float32, device=dev)
    last_use_t = torch.full((E,), nan_val, dtype=torch.float32, device=dev)
    final_500_t = torch.full((E,), nan_val, dtype=torch.float32, device=dev)

    out_outcome = torch.zeros(E, dtype=torch.int64, device=dev)
    out_prog = torch.zeros(E, dtype=torch.float32, device=dev)
    out_steps = torch.zeros(E, dtype=torch.float32, device=dev)
    out_ms = torch.zeros(E, dtype=torch.float32, device=dev)
    end_n = torch.zeros(E, dtype=torch.float32, device=dev)
    end_g = torch.zeros(E, dtype=torch.float32, device=dev)

    step_i = 0
    while True:
        if interrupt_check is not None and interrupt_check():
            raise InterruptedError("evaluation interrupted")
        obs_in = raw_obs if raw_obs.device == device else raw_obs.to(device)
        if use_mixed:
            action = policy.act_eval_mixed(obs_in, det_mask)
        elif mixed:
            det_a = act_fn(obs_in, True)
            smp_a = act_fn(obs_in, False)
            action = torch.where(det_mask.unsqueeze(-1), det_a, smp_a)
        else:
            action = act_fn(obs_in, deterministic)
        env_action = policy.decode_to_env_action(action) if hasattr(policy, "decode_to_env_action") else action
        raw_obs, raw_final, raw_tail = env.step(env_action, copy=False) if use_inplace else env.step(env_action)
        step_i += 1

        done_now = raw_tail[:, 1] != 0
        sel_obs = torch.where(done_now.unsqueeze(-1), raw_final, raw_obs)

        c_dr = sel_obs[:, OBS_DRIFTING]
        c_g = sel_obs[:, 11]
        c_n = sel_obs[:, 12]
        c_wall = sel_obs[:, OBS_WALL]
        c_mb = sel_obs[:, OBS_MINI_BOOST]
        c_b = sel_obs[:, OBS_BOOSTER]
        c_ex = sel_obs[:, OBS_EXCEEDING]

        act_i64 = active.to(torch.int64)
        contact = c_wall > 0.5
        collisions_t.add_((contact & (~touching_t) & active).to(torch.int64))
        touching_t = torch.where(active, contact, touching_t)
        steps_t.add_(act_i64)
        drifting_t.add_(((c_dr > 0.5) & active).to(torch.int64))

        c_boost_t.add_(((c_b > 0.5) & (was_boost <= 0.5) & active).to(torch.int64))
        was_boost = torch.where(active, c_b, was_boost)
        c_mini_t.add_(((c_mb > 0.5) & (was_mini <= 0.5) & active).to(torch.int64))
        was_mini = torch.where(active, c_mb, was_mini)
        c_exc_t.add_(((c_ex > 0.5) & (was_exc <= 0.5) & active).to(torch.int64))
        was_exc = torch.where(active, c_ex, was_exc)

        if has_finish_obs:
            rem_cur = prev_rem
            enter_500 = active & (rem_cur <= 500.0) & torch.isnan(final_500_t)
            final_500_t = torch.where(enter_500, float((step_i - 1) * repeat * tick_s), final_500_t)
            charged = active & ((c_g > prev_g + 1e-5) | (c_n > prev_n + 0.25))
            last_charge_t = torch.where(charged, rem_cur, last_charge_t)
            used = active & ((c_n < prev_n - 0.25) | ((c_b > 0.5) & (prev_b <= 0.5)))
            last_use_t = torch.where(used, rem_cur, last_use_t)
            prev_rem = torch.where(active, sel_obs[:, 81] * 1000.0, prev_rem)

        prev_g = torch.where(active, c_g, prev_g)
        prev_n = torch.where(active, c_n, prev_n)
        prev_b = torch.where(active, c_b, prev_b)

        just_done = active & done_now
        out_outcome = torch.where(just_done, raw_tail[:, 2].to(torch.int64), out_outcome)
        out_prog = torch.where(just_done, raw_tail[:, 3], out_prog)
        out_steps = torch.where(just_done, raw_tail[:, 4], out_steps)
        out_ms = torch.where(just_done, raw_tail[:, 5], out_ms)
        end_n = torch.where(just_done, c_n, end_n)
        end_g = torch.where(just_done, c_g, end_g)
        active = active & (~done_now)

        # Low-frequency host sync: immediate for short tests (<8 steps), every 8 (<64), every 32 thereafter.
        stride = 1 if step_i < 8 else (8 if step_i < 64 else 32)
        if (step_i % stride == 0) and not bool(active.any().item()):
            break

    # Single compact D2H transfer for all E slots after all races complete.
    h_out = out_outcome.cpu().tolist()
    h_prog = out_prog.cpu().tolist()
    h_steps = out_steps.cpu().tolist()
    h_ms = out_ms.cpu().tolist()
    h_end_n = end_n.cpu().tolist()
    h_end_g = end_g.cpu().tolist()
    h_nsteps = steps_t.cpu().tolist()
    h_drift = drifting_t.cpu().tolist()
    h_coll = collisions_t.cpu().tolist()
    h_cb = c_boost_t.cpu().tolist()
    h_cm = c_mini_t.cpu().tolist()
    h_ce = c_exc_t.cpu().tolist()
    h_lc = last_charge_t.cpu().tolist() if has_finish_obs else None
    h_lu = last_use_t.cpu().tolist() if has_finish_obs else None
    h_f500 = final_500_t.cpu().tolist() if has_finish_obs else None

    results = []
    for i in range(E):
        outcome = OUTCOMES[int(h_out[i])]
        seconds = h_ms[i] / 1000.0 if outcome == "finished" else h_steps[i] * repeat * tick_s
        did = (f"boosters={h_cb[i]} mini_boosts={h_cm[i]} exceeds={h_ce[i]} "
               f"drifting={h_drift[i] / max(h_nsteps[i], 1):.0%} collisions={h_coll[i]} "
               f"end_nitro={round(h_end_n[i] * 2)} end_gauge={h_end_g[i]:.3f}")
        if has_finish_obs:
            def _metric(value):
                return "na" if (value is None or value != value) else f"{value:.3f}"
            elapsed = h_ms[i] / 1000.0 if h_out[i] == 1 else h_steps[i] * repeat * tick_s
            f500_val = h_f500[i]
            f500_s = (elapsed - f500_val) if (outcome == "finished" and f500_val == f500_val) else None
            did += (f" last_charge_remaining_m={_metric(h_lc[i])} last_use_remaining_m={_metric(h_lu[i])}"
                    f" final_500_s={_metric(f500_s)}")
        results.append((outcome, float(seconds), float(h_prog[i]), did))
    return results


def drive_race(policy, env, device, deterministic, repeat, interrupt_check=None, tick_s=TICK_S):
    """One full race from the official start. Returns (outcome, seconds, progress m, what the driver did)."""
    raw_obs = env.reset()
    tensor_env = isinstance(raw_obs, torch.Tensor)
    if tensor_env:
        # Reuse the low-sync GPU path for single-slot (or slot-0) tensor evals too.
        if int(raw_obs.shape[0]) == 1:
            E, obs_dim = 1, int(raw_obs.shape[-1])
            dev = raw_obs.device
            has_finish_obs = obs_dim >= 82
            use_inplace = bool(getattr(env, "supports_inplace_step", False))
            act_fn = policy.act_eval if hasattr(policy, "act_eval") else (lambda x, det: policy.act(x, det)[0])
            prev_g = raw_obs[0, 11].clone()
            prev_n = raw_obs[0, 12].clone()
            prev_b = raw_obs[0, OBS_BOOSTER].clone()
            prev_rem = (raw_obs[0, 81] * 1000.0).clone() if has_finish_obs else None
            active = torch.ones((), dtype=torch.bool, device=dev)
            steps_t = torch.zeros((), dtype=torch.int64, device=dev)
            drifting_t = torch.zeros((), dtype=torch.int64, device=dev)
            collisions_t = torch.zeros((), dtype=torch.int64, device=dev)
            touching_t = torch.zeros((), dtype=torch.bool, device=dev)
            c_boost_t = torch.zeros((), dtype=torch.int64, device=dev)
            c_mini_t = torch.zeros((), dtype=torch.int64, device=dev)
            c_exc_t = torch.zeros((), dtype=torch.int64, device=dev)
            was_boost = torch.zeros((), dtype=torch.float32, device=dev)
            was_mini = torch.zeros((), dtype=torch.float32, device=dev)
            was_exc = torch.zeros((), dtype=torch.float32, device=dev)
            nan_val = float("nan")
            last_charge_t = torch.full((), nan_val, dtype=torch.float32, device=dev)
            last_use_t = torch.full((), nan_val, dtype=torch.float32, device=dev)
            final_500_t = torch.full((), nan_val, dtype=torch.float32, device=dev)
            out_outcome = torch.zeros((), dtype=torch.int64, device=dev)
            out_prog = torch.zeros((), dtype=torch.float32, device=dev)
            out_steps = torch.zeros((), dtype=torch.float32, device=dev)
            out_ms = torch.zeros((), dtype=torch.float32, device=dev)
            end_n = torch.zeros((), dtype=torch.float32, device=dev)
            end_g = torch.zeros((), dtype=torch.float32, device=dev)
            step_i = 0
            while True:
                if interrupt_check is not None and interrupt_check():
                    raise InterruptedError("evaluation interrupted")
                obs_in = raw_obs if raw_obs.device == device else raw_obs.to(device)
                action = act_fn(obs_in, deterministic)
                env_action = policy.decode_to_env_action(action) if hasattr(policy, "decode_to_env_action") else action
                raw_obs, raw_final, raw_tail = env.step(env_action, copy=False) if use_inplace else env.step(env_action)
                step_i += 1
                done_now = raw_tail[0, 1] != 0
                sel_obs = torch.where(done_now, raw_final[0], raw_obs[0])
                c_dr, c_g, c_n, c_wall = sel_obs[OBS_DRIFTING], sel_obs[11], sel_obs[12], sel_obs[OBS_WALL]
                c_mb, c_b, c_ex = sel_obs[OBS_MINI_BOOST], sel_obs[OBS_BOOSTER], sel_obs[OBS_EXCEEDING]
                contact = c_wall > 0.5
                collisions_t.add_((contact & (~touching_t) & active).to(torch.int64))
                touching_t = torch.where(active, contact, touching_t)
                steps_t.add_(active.to(torch.int64))
                drifting_t.add_(((c_dr > 0.5) & active).to(torch.int64))
                c_boost_t.add_(((c_b > 0.5) & (was_boost <= 0.5) & active).to(torch.int64))
                was_boost = torch.where(active, c_b, was_boost)
                c_mini_t.add_(((c_mb > 0.5) & (was_mini <= 0.5) & active).to(torch.int64))
                was_mini = torch.where(active, c_mb, was_mini)
                c_exc_t.add_(((c_ex > 0.5) & (was_exc <= 0.5) & active).to(torch.int64))
                was_exc = torch.where(active, c_ex, was_exc)
                if has_finish_obs:
                    rem_cur = prev_rem
                    enter_500 = active & (rem_cur <= 500.0) & torch.isnan(final_500_t)
                    final_500_t = torch.where(enter_500, float((step_i - 1) * repeat * tick_s), final_500_t)
                    charged = active & ((c_g > prev_g + 1e-5) | (c_n > prev_n + 0.25))
                    last_charge_t = torch.where(charged, rem_cur, last_charge_t)
                    used = active & ((c_n < prev_n - 0.25) | ((c_b > 0.5) & (prev_b <= 0.5)))
                    last_use_t = torch.where(used, rem_cur, last_use_t)
                    prev_rem = torch.where(active, sel_obs[81] * 1000.0, prev_rem)
                prev_g = torch.where(active, c_g, prev_g)
                prev_n = torch.where(active, c_n, prev_n)
                prev_b = torch.where(active, c_b, prev_b)
                just_done = active & done_now
                out_outcome = torch.where(just_done, raw_tail[0, 2].to(torch.int64), out_outcome)
                out_prog = torch.where(just_done, raw_tail[0, 3], out_prog)
                out_steps = torch.where(just_done, raw_tail[0, 4], out_steps)
                out_ms = torch.where(just_done, raw_tail[0, 5], out_ms)
                end_n = torch.where(just_done, c_n, end_n)
                end_g = torch.where(just_done, c_g, end_g)
                active = active & (~done_now)
                stride = 1 if step_i < 8 else (8 if step_i < 64 else 32)
                if (step_i % stride == 0) and not bool(active.item()):
                    break
            outcome = OUTCOMES[int(out_outcome.item())]
            h_ms, h_steps, h_prog = float(out_ms.item()), float(out_steps.item()), float(out_prog.item())
            seconds = h_ms / 1000.0 if outcome == "finished" else h_steps * repeat * tick_s
            did = (f"boosters={int(c_boost_t.item())} mini_boosts={int(c_mini_t.item())} exceeds={int(c_exc_t.item())} "
                   f"drifting={int(drifting_t.item()) / max(int(steps_t.item()), 1):.0%} collisions={int(collisions_t.item())} "
                   f"end_nitro={round(float(end_n.item()) * 2)} end_gauge={float(end_g.item()):.3f}")
            if has_finish_obs:
                def metric(value):
                    return "na" if (value is None or value != value) else f"{value:.3f}"
                elapsed = h_ms / 1000.0 if int(out_outcome.item()) == 1 else h_steps * repeat * tick_s
                f500_v = float(final_500_t.item())
                f500_s = (elapsed - f500_v) if (outcome == "finished" and f500_v == f500_v) else None
                did += (f" last_charge_remaining_m={metric(float(last_charge_t.item()))}"
                        f" last_use_remaining_m={metric(float(last_use_t.item()))}"
                        f" final_500_s={metric(f500_s)}")
            return outcome, float(seconds), float(h_prog), did
        # Multi-env tensor env called via drive_race(): drive all slots and return slot 0.
        return drive_race_batch(
            policy, env, device, deterministic, repeat, interrupt_check=interrupt_check, tick_s=tick_s,
            det_slots=[deterministic] * int(raw_obs.shape[0]),
        )[0]
    else:
        obs = raw_obs
        # For Node VecEnv eval, run the tiny actor on CPU to eliminate 12k-37k batch-1 PCIe round-trips.
        eval_actor = (policy.cpu_eval_actor()
                      if device.type != "cpu" and hasattr(policy, "cpu_eval_actor") else policy)
        eval_dev = torch.device("cpu") if eval_actor is not policy else device
        act_fn = eval_actor.act_eval if hasattr(eval_actor, "act_eval") else (lambda x, det: eval_actor.act(x, det)[0])
        previous = obs[0].copy()
    counts = {"boosters": 0, "mini_boosts": 0, "exceeds": 0}
    was = {"boosters": 0.0, "mini_boosts": 0.0, "exceeds": 0.0}
    collisions, touching = 0, False
    drifting = steps = 0
    last_charge = last_use = final_500_at = None
    while True:
        if interrupt_check is not None and interrupt_check():
            raise InterruptedError("evaluation interrupted")
        obs_in = torch.from_numpy(obs) if eval_dev.type == "cpu" else torch.from_numpy(obs).to(eval_dev)
        action = act_fn(obs_in, deterministic)
        env_action = eval_actor.decode_to_env_action(action) if hasattr(eval_actor, "decode_to_env_action") else action
        obs, final, tail = env.step(encode(env_action))
        t_done, t_out, t_prog, t_steps, t_ms = float(tail[0, 1]), float(tail[0, 2]), float(tail[0, 3]), float(tail[0, 4]), float(tail[0, 5])
        # VecEnv resets finished karts before returning obs. The terminal decision's
        # contact flag survives only in final; count it before returning the result.
        result_obs = final if t_done != 0 else obs
        current = result_obs[0]
        c_dr, c_g, c_n, c_wall = float(current[OBS_DRIFTING]), float(current[11]), float(current[12]), float(current[OBS_WALL])
        c_mb, c_b, c_ex = float(current[OBS_MINI_BOOST]), float(current[OBS_BOOSTER]), float(current[OBS_EXCEEDING])
        has_finish_obs = len(current) >= 82
        prev_g, prev_n, prev_b = float(previous[11]), float(previous[12]), float(previous[OBS_BOOSTER])
        # Use the pre-action position for events within this decision (resolution repeat*tickMs).
        remaining = float(previous[81]) * 1000.0 if has_finish_obs else None
        previous = current.copy()
        contact = c_wall > 0.5
        collisions += contact and not touching
        touching = contact
        steps += 1
        drifting += c_dr > 0.5
        for key, val in (("boosters", c_b), ("mini_boosts", c_mb), ("exceeds", c_ex)):
            counts[key] += val > 0.5 and was[key] <= 0.5
            was[key] = val
        elapsed = t_steps * repeat * tick_s
        if t_out == 1:
            elapsed = t_ms / 1000.0
        if remaining is not None and remaining <= 500 and final_500_at is None:
            final_500_at = (steps - 1) * repeat * tick_s
        if c_g > prev_g + 1e-5 or c_n > prev_n + 0.25:
            last_charge = remaining
        if c_n < prev_n - 0.25 or (c_b > 0.5 and prev_b <= 0.5):
            last_use = remaining
        if t_done != 0:
            outcome = OUTCOMES[int(t_out)]
            seconds = t_ms / 1000.0 if outcome == "finished" else t_steps * repeat * tick_s
            did = (f"boosters={counts['boosters']} mini_boosts={counts['mini_boosts']} exceeds={counts['exceeds']} "
                   f"drifting={drifting / max(steps, 1):.0%} collisions={collisions} "
                   f"end_nitro={round(c_n * 2)} end_gauge={c_g:.3f}")
            if has_finish_obs:
                def metric(value):
                    return "na" if value is None else f"{value:.3f}"
                did += (f" last_charge_remaining_m={metric(last_charge)} last_use_remaining_m={metric(last_use)}"
                        f" final_500_s={metric(elapsed - final_500_at if outcome == 'finished' and final_500_at is not None else None)}")
            # A stand-in env (tests, older helpers) has no telemetry to ask for; the summary is then as before.
            ask = getattr(env.workers[0], "telemetry", None) if getattr(env, "workers", None) else None
            did += telemetry_text(ask()) if ask else ""
            return outcome, float(seconds), float(t_prog), did


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--map", default="village_R01", help="track id in the resource mirror, e.g. village_R01")
    ap.add_argument("--name", default=None, help="run name (default: the map id)")
    ap.add_argument("--laps", type=int, default=0, help="laps of a race (default: what the game's track table says for the map)")
    ap.add_argument("--hours", type=float, default=1.0)
    ap.add_argument("--rules", type=int, default=RULES,
                    help="environment rules version (must match this training package)")
    ap.add_argument("--gpu-env", action=argparse.BooleanOptionalAction, default=None,
                    help="run the Zero-Copy in-process CUDA GpuVecEnv instead of subprocess workers "
                         "(default: ON when CUDA is available; opt-out via --cpu-env, --no-gpu-env, or KART_GPU_ENV=0)")
    ap.add_argument("--cpu-env", action="store_true", default=False,
                    help="fallback: force CPU subprocess VecEnv instead of CUDA GpuVecEnv")
    ap.add_argument("--workers", type=int, default=6, help="env processes (one CPU core each; ignored with --gpu-env)")
    ap.add_argument("--auto-load", action="store_true",
                    help="accept worker load profiles between rounds without restarting the learner")
    ap.add_argument("--envs", type=int, default=None,
                    help="races per env process (CPU default: 16; GPU default: 4096 when omitted)")
    ap.add_argument("--pipeline", type=int, default=2,
                    help="env process groups stepped in turn, so simulation overlaps choosing actions (1 = old lock-step)")
    ap.add_argument("--async-update", action=argparse.BooleanOptionalAction, default=None,
                    help="overlap PPO update with next rollout (default: ON on CUDA --gpu-env, OFF on CPU; opt-out via --no-async-update)")
    ap.add_argument("--remote-workers", type=int, default=0,
                    help="extra env processes run by another computer (`--sim-for` there); each has --envs races")
    ap.add_argument("--remote-port", type=int, default=8793, help="TCP port this learner opens for --remote-workers")
    ap.add_argument("--remote-wait", type=int, default=900, help="seconds to wait for every remote env process to connect")
    ap.add_argument("--sim-for", default="",
                    help="host:port of a learner started with --remote-workers: only run env processes for it, no training")
    ap.add_argument("--sim-workers", type=int, default=0, help="with --sim-for: env processes to open (the learner's --remote-workers)")
    ap.add_argument("--rollout", type=int, default=None,
                    help="decisions per env per round (GPU default: 512; CPU default: scaled from 256 at 32 ms)")
    ap.add_argument("--repeat", type=int, default=1, help="physics ticks per decision (default: 1)")
    ap.add_argument("--tick-ms", type=int, choices=(8, 16), default=8, help="physics tick length in ms (default: 8)")
    ap.add_argument("--episode-steps", type=int, default=None,
                    help="longest practice episode in decisions (default 1000 at --repeat 2, scaled to the same game time)")
    ap.add_argument("--official", type=float, default=0.25, help="share of training episodes from the real start")
    ap.add_argument("--finish-aware", action=argparse.BooleanOptionalAction, default=True,
                    help="observe final lap and distance to finish; default ON (opt-out via --no-finish-aware)")
    ap.add_argument("--finish-drift-guard", action=argparse.BooleanOptionalAction, default=True,
                    help="disable drift near the finish on the final lap; default ON (opt-out via --no-finish-drift-guard)")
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
    ap.add_argument("--minibatch", type=int, default=None,
                    help="PPO minibatch size (GPU default: 65536 clamped <= T*B; CPU default: 4096)")
    ap.add_argument("--eval-every", type=int, default=None,
                    help="rounds between timed races (GPU default: 24; CPU default: 20)")
    ap.add_argument("--eval-envs", type=int, default=None,
                    help="parallel GPU eval environments (GPU default: 16 [slot 0 det + 15 sampled]; fallback: --eval-envs 1)")
    ap.add_argument("--eval-timeout", type=float, default=None,
                    help="override wall-clock timeout (seconds) for one timed evaluation race (GPU default: 300.0)")
    ap.add_argument("--max-kl", type=float, default=0.03,
                    help="stop PPO minibatch updates for the round when approximate KL exceeds this value; 0 disables")
    ap.add_argument("--critic-warmup", type=int, default=0,
                    help="freeze actor and obs norm for the first N rounds (update critic v_loss only) for safe BC->PPO init")
    ap.add_argument("--freeze-obs-norm", action="store_true",
                    help="keep observation mean/var frozen throughout training (recommended for BC->PPO fine-tuning)")
    ap.add_argument("--clip-vloss", action=argparse.BooleanOptionalAction, default=True,
                    help="clip value function predictions to +/- --clip around old value estimates; default ON (opt-out via --no-clip-vloss)")
    ap.add_argument("--reset-return-norm", action="store_true",
                    help="with --init: reset running return variance/count to fresh defaults instead of inheriting source checkpoint")
    ap.add_argument("--mask-brake", action=argparse.BooleanOptionalAction, default=True,
                    help="mask dead accel=2 (brake) logit during non-reverse PPO; default ON (opt-out via --allow-brake or --no-mask-brake)")
    ap.add_argument("--allow-brake", action="store_true", default=False,
                    help="fallback: allow accel=2 (brake) logit during non-reverse PPO (disables --mask-brake)")
    ap.add_argument("--amp", action=argparse.BooleanOptionalAction, default=True,
                    help="use bfloat16 AMP autocast for MLP layers on Ampere+ CUDA (logits/KL/loss stay fp32); opt-out via --no-amp")
    ap.add_argument("--fused-adam", action=argparse.BooleanOptionalAction, default=True,
                    help="use CUDA fused Adam optimizer by default; opt-out via --no-fused-adam")
    ap.add_argument("--fused-gae", action=argparse.BooleanOptionalAction, default=True,
                    help="use fused Triton GAE backward-scan kernel on CUDA by default; opt-out via --no-fused-gae")
    ap.add_argument("--fast-kl", action=argparse.BooleanOptionalAction, default=None,
                    help="check real post-update KL every --kl-check-interval minibatches on CUDA (default: ON on CUDA; opt-out via --strict-kl or --no-fast-kl)")
    ap.add_argument("--kl-check-interval", type=int, default=8,
                    help="minibatches between real post-update KL checks in --fast-kl mode (default: 8)")
    ap.add_argument("--strict-kl", action="store_true", default=False,
                    help="fallback: compute post-update KL via 2nd actor forward pass every minibatch")
    ap.add_argument("--ref-kl-coef", type=float, default=0.0,
                    help="Reference Policy KL anchor weight beta * D_KL(pi_theta || pi_ref) to prevent catastrophic forgetting (0 = off)")
    ap.add_argument("--ref-update-on-best", action=argparse.BooleanOptionalAction, default=True,
                    help="update frozen reference policy anchor when a strictly faster best.pt is achieved (default: ON)")
    ap.add_argument("--drag-drift-penalty", type=float, default=0.0,
                    help="per-decision reward penalty for prolonged slow/high-slip drag-drifting > 0.55s (0 = off)")
    ap.add_argument("--mini-boost-bonus", type=float, default=0.0,
                    help="per-event reward bonus on 0ms mini-boost onset or WC mini->nitro link (0 = off)")
    ap.add_argument("--dagger-coef", type=float, default=0.0,
                    help="V17.1 in-loop GPU Online DAgger cross-entropy weight against WR/PB reference teacher (0 = off)")
    ap.add_argument("--dagger-mode", choices=("wr_acrl", "pb", "auto"), default="wr_acrl",
                    help="V17.1 Online DAgger teacher source: wr_acrl (#1/#3 acrl), pb (native 8ms PB), or auto")
    ap.add_argument("--dagger-anneal-best", type=float, default=96.0,
                    help="V17.1 Online DAgger target best_s for smooth on-tube weight annealing (off-tube floor >= 0.25)")
    ap.add_argument("--dagger-tubes", default="",
                    help="optional override path to _top6_ref_tubes.json for Online DAgger")
    ap.add_argument("--dagger-dataset-dir", default="",
                    help="optional override path to _top6_dataset directory for Online DAgger WR action tables")
    ap.add_argument("--dagger-anchors-dir", default="",
                    help="optional override path to local/reports directory for Online DAgger PB anchors")
    ap.add_argument("--distill-teacher", default="",
                    help="V17.1 live Logit-KL distillation teacher file (.pt/_drv_*.json) or hot-reloadable directory")
    ap.add_argument("--distill-kl-coef", type=float, default=0.0,
                    help="V17.1 live Logit-KL distillation weight beta * T^2 * KL(p_teacher || p_student) (0 = off)")
    ap.add_argument("--distill-temp", type=float, default=1.2,
                    help="V17.1 live Logit-KL distillation softmax temperature (default: 1.2)")
    ap.add_argument("--distill-reload-rounds", type=int, default=12,
                    help="V17.1 rounds between checking --distill-teacher for newer/faster teachers (default: 12)")
    ap.add_argument("--obs-buf-dtype", choices=("auto", "bf16", "fp16", "fp32"), default="auto",
                    help="V17.2 rollout obs_buf storage dtype (default: auto -> bf16 on Ampere+ CUDA, else fp32)")
    ap.add_argument("--actor-cuda-graph", action=argparse.BooleanOptionalAction, default=True,
                    help="V17.3 capture rollout actor.act() into a CUDA Graph (default: ON on CUDA; opt-out via --no-actor-cuda-graph)")
    ap.add_argument("--actor-bf16", action=argparse.BooleanOptionalAction, default=None,
                    help="V17.3 run rollout actor.act() matmuls in BF16 autocast on Ampere+/Blackwell (default: auto ON with --amp)")
    ap.add_argument("--compile-learn", action=argparse.BooleanOptionalAction, default=False,
                    help="V17.3 optional torch.compile on learner actor/critic (default: OFF to avoid cold-compile latency)")
    ap.add_argument("--profile-steps", action="store_true", default=False,
                    help="record per-step CUDA events during GPU rollout (default OFF: 1 event pair per round)")
    ap.add_argument("--sync-ksv", action=argparse.BooleanOptionalAction, default=False,
                    help="block GPU training while recording evolution .ksv via CPU Node (default OFF: async background subprocess)")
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
    ap.add_argument("--obs-v2", action=argparse.BooleanOptionalAction, default=None,
                    help="V17.0 176-dim observation v2 including hidden drift/dual/slot timers (default: OFF for legacy 160-dim compat)")
    ap.add_argument("--hist-frames", type=int, default=None,
                    help="V17.0 newest-first observation history stack depth (1 = legacy, 4 = V17.0 704-dim)")
    ap.add_argument("--arch", choices=("mlp256", "resmlp512"), default=None,
                    help="policy backbone: mlp256 (legacy 2x256 Tanh MLP) or resmlp512 (V17.0 Pre-LN SiLU ResMLP-512)")
    ap.add_argument("--hidden", type=int, default=None,
                    help="override hidden width (default: 512 for resmlp512, 256 for mlp256)")
    ap.add_argument("--action-mode", choices=("factorized", "joint"), default=None,
                    help="action space: factorized [4,3,2,2,2] (legacy) or joint [8,4,2] (V17.0 steer_drift x accel_boost x exceed)")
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
    ap.add_argument("--torch-threads", type=int, default=None,
                    help="PyTorch CPU threads (GPU default: 1; CPU default: 0 = automatic)")
    ap.add_argument("--inference-threads", type=int, default=None,
                    help="CPU threads for choosing actions (GPU default: 1; CPU default: 0 = same as --torch-threads)")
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
    ap.add_argument("--virtual-walls", default="",
                    help="optional virtual-walls JSON file (defaults to the file implied by a <track>-vw-<slug> --map)")
    ap.add_argument("--arc-waste-penalty", type=float, default=0.0,
                    help="metres charged per metre of 3D path excess (ds3D - dPotential) for inner-rail carving (0 = off)")
    ap.add_argument("--drift-overflow-penalty", type=float, default=0.0,
                    help="penalty scale for drifting while nitro inventory is saturated or drag-drifting > 0.45s (0 = off)")
    ap.add_argument("--nitro-idle-penalty", type=float, default=0.0,
                    help="penalty scale for staying in physicsState=0 while holding >= 1 nitro above 130 km/h (0 = off)")
    ap.add_argument("--time-penalty", type=float, default=0.0,
                    help="metres-per-second pace opportunity cost charged per elapsed second for pure time minimization (0 = off)")
    ap.add_argument("--device", choices=("auto", "cpu", "cuda", "mps"), default="auto",
                    help="compute device (default: CUDA when available, else the Apple GPU for the network update, else CPU)")
    ap.add_argument("--engine", choices=native_engine.ENGINES, default=os.environ.get("KART_ENGINE", "js"),
                    help="physics engine of the env processes: js (node env-server.mjs) or native (the C++ env server of "
                         "kart-native: the same results, several times faster; a race it cannot run uses js)")
    return ap


def main():
    ap = build_parser()
    args = ap.parse_args()
    argv = sys.argv[1:]
    explicit_gpu = args.gpu_env is True
    args.gpu_env = resolve_gpu_env(
        args.gpu_env,
        cpu_env=args.cpu_env,
        map_id=None if explicit_gpu else args.map,
        remote_workers=args.remote_workers,
        sim_for=args.sim_for,
        auto_load=args.auto_load,
        requested_device=args.device,
    )
    apply_v16_defaults(args, argv)
    if args.gpu_env:
        if args.envs < 1:
            ap.error("--envs must be at least 1")
        if args.remote_workers or args.sim_for:
            ap.error("--gpu-env runs in-process on the local GPU and cannot combine with --remote-workers or --sim-for")
        if args.auto_load:
            ap.error("--auto-load manages CPU worker pools and cannot combine with --gpu-env")
        assert_gpu_map_supported(args.map)
    try:
        race_setting = race_options.normalize(args.mode, args.speed_version, args.speed_tier, args.kart_build)
    except ValueError as error:
        ap.error(str(error))
    args.kart_build = race_options.build_of(race_setting)  # the canonical code is what checkpoints compare
    if args.kart_build and args.kart == 0:
        ap.error("练习车不能改装；请用 --kart 选一辆车")

    # Preserve the distinction between the default and an explicitly selected
    # option so resume/race can inherit the checkpoint's observation layout.
    if args.finish_aware and "--finish-aware" not in argv and "--no-finish-aware" not in argv:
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
    if args.max_kl < 0 or args.rollback_patience < 0 or args.rollback_regression < 0:
        ap.error("training protection thresholds must be non-negative")
    if args.dagger_coef < 0 or args.distill_kl_coef < 0 or args.distill_temp <= 0 or args.distill_reload_rounds < 1:
        ap.error("invalid --dagger-coef / --distill-kl-coef / --distill-temp / --distill-reload-rounds value")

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
    ckpt_args = (checkpoint.get("args") or {}) if checkpoint is not None else {}
    saved_heads = list(checkpoint.get("heads")) if (checkpoint is not None and isinstance(checkpoint.get("heads"), (list, tuple))) else (
        checkpoint_heads(checkpoint) if checkpoint is not None else None
    )
    saved_obs_dim = len(checkpoint["policy"]["obs_mean"]) if checkpoint is not None else None
    saved_obs_v2 = bool(ckpt_args.get("obs_v2", saved_obs_dim in (176, 704))) if checkpoint is not None else False
    saved_hist = int(ckpt_args.get("hist_frames", 4 if saved_obs_dim in (640, 704) else 1)) if checkpoint is not None else 1
    saved_arch = str(ckpt_args.get("arch", "resmlp512" if (checkpoint is not None and "actor.in_linear.weight" in checkpoint.get("policy", {})) else "mlp256"))
    saved_action_mode = str(ckpt_args.get("action_mode", "joint" if (saved_heads is not None and len(saved_heads) == 3) else "factorized"))
    saved_hidden = int(ckpt_args.get("hidden", 512 if saved_arch == "resmlp512" else 256))

    # Resolve V17 architecture / observation options (inherit from checkpoint on --resume/--race/--init when omitted)
    if args.obs_v2 is None:
        args.obs_v2 = saved_obs_v2 if (checkpoint is not None and (args.resume or args.race or args.init)) else False
    if args.hist_frames is None:
        args.hist_frames = saved_hist if (checkpoint is not None and (args.resume or args.race or args.init)) else 1
    if args.arch is None:
        args.arch = saved_arch if (checkpoint is not None and (args.resume or args.race or args.init)) else "mlp256"
    if args.action_mode is None:
        args.action_mode = saved_action_mode if (checkpoint is not None and (args.resume or args.race or args.init)) else "factorized"
    if args.hidden is None:
        args.hidden = saved_hidden if (checkpoint is not None and (args.resume or args.race or args.init)) else (512 if args.arch == "resmlp512" else 256)
    args.hist_frames = max(1, int(args.hist_frames))
    frame_obs_dim = 176 if args.obs_v2 else 160
    expected_obs_dim = frame_obs_dim * args.hist_frames
    args.frame_obs_dim = frame_obs_dim
    args.obs_dim = expected_obs_dim

    saved_finish = saved_obs_dim in (82, 160, 176, 640, 704) or (saved_obs_dim is not None and saved_obs_dim >= 160)
    if checkpoint is not None:
        if saved_obs_dim not in (82, 160, 176, 640, 704) and saved_obs_dim != expected_obs_dim:
            ap.error(f"checkpoint uses unsupported observation layout ({saved_obs_dim}); start a new run")
    if args.resume and checkpoint is not None and int(ckpt_args.get("repeat", BASE_REPEAT)) != args.repeat:
        ap.error("--resume must keep the checkpoint's --repeat; use --init and a new --name to change the decision rhythm")
    if args.resume and checkpoint is not None and int(ckpt_args.get("tick_ms", 16)) != args.tick_ms:
        ap.error("--resume must keep the checkpoint's --tick-ms; use --init and a new --name to change the tick length")
    if args.resume and checkpoint is not None \
            and race_options.from_args(["--mode", ckpt_args.get("mode", race_options.DEFAULT_MODE),
                                        "--speed-version", ckpt_args.get(
                                            "speed_version", race_options.DEFAULT_VERSION),
                                        "--speed-tier", ckpt_args.get(
                                            "speed_tier", race_options.DEFAULT_TIER),
                                        "--kart-build", ckpt_args.get("kart_build", "")]) != race_setting:
        ap.error("--resume must keep the checkpoint's mode, speed and kart build; use --init and a new --name to change them")
    if checkpoint is not None and (args.resume or args.race):
        if args.resume and args.finish_aware is not None and args.finish_aware != saved_finish:
            ap.error("--resume must retain checkpoint observations; use --init and a new --name")
        args.finish_aware = True
        if (not args.mask_brake and not args.allow_brake
                and "--no-mask-brake" not in argv
                and bool(ckpt_args.get("mask_brake", False))):
            args.mask_brake = True
    elif args.finish_aware is None:
        args.finish_aware = True
    if args.action_mode == "joint":
        args.steer_choices = 4
        heads = list(saved_heads) if (saved_heads and len(saved_heads) == 3 and (args.resume or args.race)) else joint_heads_for(
            mask_brake=args.mask_brake, reverse_start=args.reverse_start
        )
    else:
        args.steer_choices = args.steer_choices or (saved_heads[0] if saved_heads and len(saved_heads) == 5 and (args.resume or args.race) else HEADS[0])
        heads = [args.steer_choices, *HEADS[1:]]
    if saved_heads and (args.resume or args.race) and saved_heads != heads:
        ap.error("--resume/--race must keep the saved action heads; expand with --init and a new --name")
    if not args.race and not args.resume and any((out / file).exists() for file in ("last.pt", "best.pt")):
        ap.error("this run already has a checkpoint; use --resume to keep it, or a new --name to start/expand a run")
    is_v17_ckpt = (
        args.arch == "resmlp512"
        or args.action_mode == "joint"
        or args.obs_v2
        or args.hist_frames > 1
        or saved_arch == "resmlp512"
        or saved_action_mode == "joint"
        or saved_obs_v2
        or saved_hist > 1
    )
    try:
        if checkpoint is None:
            weights = None
        elif is_v17_ckpt:
            if saved_arch != args.arch or saved_action_mode != args.action_mode or saved_obs_dim != expected_obs_dim:
                ap.error(
                    f"V17 checkpoint mismatch: ckpt(arch={saved_arch}, mode={saved_action_mode}, obs={saved_obs_dim}) "
                    f"vs requested(arch={args.arch}, mode={args.action_mode}, obs={expected_obs_dim})"
                )
            weights = dict(checkpoint["policy"])
        else:
            weights = policy_weights(checkpoint, heads, expand=not (args.resume or args.race))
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
        if args.virtual_walls:
            virtual_wall_file = Path(args.virtual_walls).resolve()
            if not virtual_wall_file.is_file():
                raise FileNotFoundError(f"virtual walls file not found: {virtual_wall_file}")
            args.virtual_walls = str(virtual_wall_file)
        else:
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
    device = choose_device(args.device, racing=args.race, gpu_env=args.gpu_env)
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
    if device.type == "cuda" and not args.race and os.environ.get("KART_TF32", "1").strip().lower() not in ("0", "false", "no", "off"):
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True

    tick_s = args.tick_ms / 1000.0
    base_worker_env = {**os.environ, "KART_TICK_MS": str(args.tick_ms)}
    if args.obs_v2:
        base_worker_env["KART_OBS_V2"] = "1"
    if args.hist_frames > 1:
        base_worker_env["KART_HIST_FRAMES"] = str(args.hist_frames)
    look = Path(args.ksv_look) if args.ksv_look else CLIENT / "result_r01.ksv"
    ghost = None
    if args.race and args.ksv:
        ghost = {**base_worker_env, "KART_KSV": str(Path(args.ksv).resolve()), "KART_KSV_LOOK": str(look.resolve()),
                 "KART_KSV_NAME": args.ksv_name, "KART_KSV_KART": str(args.kart)}
    if args.evolution and not args.race and not look.is_file():
        print(f"WARNING evolution recordings disabled: look file not found: {look}", flush=True)
        args.evolution = False
    use_gpu_eval_default = bool(args.gpu_env and (os.environ.get("KART_GPU_EVAL") != "0" or shutil.which("node") is None))
    eval_batch_envs = (min(max(1, int(args.races)), max(1, int(args.eval_envs))) if args.race
                       else max(1, int(args.eval_envs))) if use_gpu_eval_default else 1
    def make_eval_env(record=None, record_name="AI", eval_envs_override=None):
        need_ksv = record is not None or bool(args.race and args.ksv)
        use_gpu_eval = use_gpu_eval_default and not need_ksv
        if use_gpu_eval:
            n_eval = eval_batch_envs if eval_envs_override is None else max(1, int(eval_envs_override))
            return make_gpu_vec_env(args, track, race_setting, virtual_wall_file, mode="eval", envs=n_eval, seed=999,
                                    max_steps=int(300 / (args.repeat * tick_s)), official=1.0, device=device)
        record_env = None
        if record is not None:
            record_env = {**base_worker_env, "KART_KSV": str(Path(record).resolve()), "KART_KSV_LOOK": str(look.resolve()),
                          "KART_KSV_NAME": record_name, "KART_KSV_KART": str(args.kart)}
        return VecEnv([Worker(track, 1, 999, "eval", args.repeat, int(300 / (args.repeat * tick_s)), 1, args.laps,
                              local_wall_penalty=args.local_wall_penalty,
                              local_section_start=args.local_section_start, local_section_end=args.local_section_end,
                              kart=args.kart, env=(ghost or base_worker_env) if record is None else record_env,
                              equal_branch_progress=args.equal_branch_progress,
                              steer_choices=args.steer_choices, finish_aware=args.finish_aware,
                              finish_drift_guard=args.finish_drift_guard, shortcut_reward=args.shortcut_reward,
                              shortcut_penalty=args.shortcut_penalty, shortcut_practice=args.shortcut_practice,
                              shortcut_walls=args.shortcut_walls, race=race_setting,
                              virtual_wall_file=str(virtual_wall_file) if virtual_wall_file else "",
                              expected_obs_dim=expected_obs_dim)])

    eval_env = make_eval_env()
    policy = Policy(
        eval_env.obs_dim,
        hidden=args.hidden,
        heads=heads,
        reverse_start=args.reverse_start and checkpoint is None,
        mask_brake=args.mask_brake and not args.reverse_start,
        arch=args.arch,
        action_mode=args.action_mode,
        obs_v2=args.obs_v2,
        hist_frames=args.hist_frames,
        frame_obs_dim=frame_obs_dim,
    ).to(device)
    if weights is not None and not is_v17_ckpt:
        weights = observation_weights(weights, eval_env.obs_dim, expand=not args.resume)
    use_amp = bool(args.amp and device.type == "cuda" and torch.cuda.is_bf16_supported())
    use_fused_adam = bool(args.fused_adam and device.type == "cuda")
    use_fused_gae = bool(args.fused_gae and triton is not None and device.type == "cuda")
    use_fast_kl = bool(getattr(args, "fast_kl", False) and not getattr(args, "strict_kl", False))
    optim = make_adam(policy.parameters(), lr=args.lr, device=device, fused=use_fused_adam)
    state = {"steps": 0, "rounds": 0, "best": None, "farthest_m": 0.0, "ret_mean": 0.0, "ret_var": 1.0, "ret_count": 1e-4}

    if args.race:
        if inference_threads != torch_threads:
            torch.set_num_threads(inference_threads)
        policy.load_state_dict(weights)
        if policy.mask_brake:
            policy.suppress_brake_logit()
        race_specs = [("deterministic", True), *[("sampled", False)] * max(0, args.races - 1)]
        if use_gpu_eval_default and not (args.race and args.ksv) and getattr(eval_env, "total", 1) > 1:
            batch_sz = int(eval_env.total)
            for idx0 in range(0, len(race_specs), batch_sz):
                chunk_specs = race_specs[idx0:idx0 + batch_sz]
                det_slots = [det for _, det in chunk_specs] + [False] * (batch_sz - len(chunk_specs))
                try:
                    batch_res = race(policy, eval_env, device, True, args.repeat, tick_s=tick_s,
                                     eval_timeout=args.eval_timeout, return_all=True, det_slots=det_slots)
                except InterruptedError as error:
                    label = chunk_specs[0][0]
                    print(f"RESULT map={args.map} laps={args.laps} {label}: outcome=truncated time=unknown progress=unknown {error}", flush=True)
                    eval_env.close()
                    raise SystemExit(1)
                for (label, _), (outcome, seconds, progress, did) in zip(chunk_specs, batch_res):
                    print(f"RESULT map={args.map} laps={args.laps} {label}: outcome={outcome} time={seconds:.2f} s progress={progress:.0f} m {did}", flush=True)
        else:
            for label, det in race_specs:
                try:
                    outcome, seconds, progress, did = race(policy, eval_env, device, det, args.repeat, tick_s=tick_s, eval_timeout=args.eval_timeout)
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
        if policy.mask_brake:
            policy.suppress_brake_logit()
        if not args.reset_return_norm:
            # Keep the reward scale the network's value estimates were learned with (legacy .pt defaults ret_mean=0.0).
            state["ret_mean"] = float(ckpt["state"].get("ret_mean", 0.0))
            state["ret_var"] = float(ckpt["state"].get("ret_var", 1.0))
            state["ret_count"] = float(ckpt["state"].get("ret_count", 1e-4))
        print(f"started from {args.init}: {ckpt['state']['steps']} decisions, best race {ckpt['state']['best']} s", flush=True)
        if saved_heads != heads:
            print("expanded steering from 3 to 4 choices: original action IDs and deterministic choices preserved; left+right starts with low probability", flush=True)
        if saved_obs_dim != eval_env.obs_dim:
            print(f"expanded observations from {saved_obs_dim} to {eval_env.obs_dim} inputs (zero-init Net2Wider, exact 0-loss step-0 behavior)", flush=True)
    if args.resume and checkpoint is not None:
        ckpt = checkpoint
        policy.load_state_dict(weights)
        if policy.mask_brake:
            policy.suppress_brake_logit()
        if ckpt.get("optim"):
            load_adam_state(optim, ckpt["optim"], device, fused=use_fused_adam)
        state.update(ckpt["state"])
        state.setdefault("ret_mean", 0.0)
        print(f"resumed from {checkpoint_path.name} at {state['steps']} decisions, best={state['best']}", flush=True)
    ref_policy = None
    if args.ref_kl_coef > 0.0:
        ref_policy = copy.deepcopy(policy).to(device).eval()
        for _p in ref_policy.parameters():
            _p.requires_grad_(False)
        print(f"reference KL anchor active: ref_kl_coef={args.ref_kl_coef:g} update_on_best={args.ref_update_on_best}", flush=True)
    (out / "config.json").write_text(json.dumps(vars(args), indent=1))

    def make_worker(i, remote=None):
        return Worker(track, args.envs, args.seed * 100 + i, "train", args.repeat, args.episode_steps, args.official, args.laps,
                      args.gauge_reward, args.flying_start, args.wall_penalty, args.start_section, kart=args.kart, env=base_worker_env,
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
                      virtual_wall_file=str(virtual_wall_file) if virtual_wall_file else "",
                      arc_waste_penalty=args.arc_waste_penalty,
                      drift_overflow_penalty=args.drift_overflow_penalty,
                      nitro_idle_penalty=args.nitro_idle_penalty, remote=remote,
                      expected_obs_dim=expected_obs_dim)

    if args.gpu_env:
        remote = []
        env = make_gpu_vec_env(args, track, race_setting, virtual_wall_file, mode="train", envs=args.envs,
                               seed=args.seed * 100, max_steps=args.episode_steps, official=args.official,
                               device=device)
        B, T, D = env.total, args.rollout, env.obs_dim
        groups, spans = [(0, 1)], [(0, B)]
    else:
        remote = accept_remote(args.remote_port, args.remote_workers, args.remote_wait, out / "STOP") if args.remote_workers else []
        env = VecEnv([make_worker(i) for i in range(args.workers)] +
                     [make_worker(args.workers + i, connection) for i, connection in enumerate(remote)])
        B, T, D = env.total, args.rollout, env.obs_dim
        groups = pipeline_groups(len(env.workers), args.pipeline)
        spans = [(lo * env.n, hi * env.n) for lo, hi in groups]

    dagger_teacher = None
    if args.dagger_coef > 0.0:
        if args.gpu_env:
            tubes_path = args.dagger_tubes or str(HERE.parent / "local" / "tech_coach" / "_top6_ref_tubes.json")
            ds_dir = args.dagger_dataset_dir or str(HERE.parent / "local" / "tech_coach" / "_top6_dataset")
            anc_dir = args.dagger_anchors_dir or str(HERE.parent / "local" / "reports")
            if os.path.isfile(tubes_path):
                if hasattr(env, "gpu_meta") and getattr(env.gpu_meta, "has_finish", False):
                    f0 = int(env.gpu_meta.finish_first)
                    total_target_dist = float(
                        (max(1, int(args.laps)) - 1) * env.gpu_meta.finish_regular[f0].item()
                        + env.gpu_meta.finish_final[f0].item()
                    )
                else:
                    total_target_dist = float(env.lap_length * max(1, int(args.laps)))
                dagger_teacher = OnlineDaggerTeacherGPU(
                    kart=args.kart,
                    ref_tube_path=tubes_path,
                    total_target_dist=total_target_dist,
                    inst_gauge_len=getattr(env, "inst_gauge_len", 0.0),
                    inst_min_usable=getattr(env, "inst_min_usable", 208.0),
                    device=device,
                    mode=args.dagger_mode,
                    dataset_dir=ds_dir,
                    anchors_dir=anc_dir,
                )
                print(
                    f"online DAgger active: coef={args.dagger_coef:g} mode={dagger_teacher.effective_mode} "
                    f"tube={dagger_teacher.tube_name} anchor={dagger_teacher.anchor_name} annealBest={args.dagger_anneal_best:g}",
                    flush=True,
                )
            elif args.dagger_tubes:
                ap.error(f"--dagger-tubes file not found: {tubes_path}")
            else:
                print(f"WARNING --dagger-coef={args.dagger_coef:g} requested but {tubes_path} not found; DAgger disabled", flush=True)
        else:
            print("WARNING --dagger-coef requires --gpu-env; disabling Online DAgger on CPU env", flush=True)

    distill_teacher = None
    if args.distill_kl_coef > 0.0 and args.distill_teacher:
        distill_teacher = LiveDistillTeacher(
            args.distill_teacher,
            kart=args.kart,
            device=device,
            student_frame_dim=frame_obs_dim,
            reload_rounds=args.distill_reload_rounds,
        )
        print(
            f"live distill active: coef={args.distill_kl_coef:g} temp={args.distill_temp:g} "
            f"reload={args.distill_reload_rounds} source={args.distill_teacher}",
            flush=True,
        )
    elif args.distill_kl_coef > 0.0:
        print("WARNING --distill-kl-coef > 0 without --distill-teacher; live distillation disabled", flush=True)

    obs_buf_dtype, obs_buf_dtype_name = resolve_obs_buf_dtype(args.obs_buf_dtype, device)
    use_actor_bf16 = bool(use_amp if args.actor_bf16 is None else (args.actor_bf16 and device.type == "cuda" and torch.cuda.is_bf16_supported()))
    use_actor_cuda_graph = bool(args.gpu_env and args.actor_cuda_graph and device.type == "cuda")
    if args.compile_learn and device.type == "cuda" and hasattr(torch, "compile"):
        try:
            policy.actor = torch.compile(policy.actor)
            policy.critic = torch.compile(policy.critic)
            print("V17.3 torch.compile enabled for learner actor/critic", flush=True)
        except Exception as exc:
            print(f"WARNING --compile-learn fell back to eager: {exc}", flush=True)
    print(f"map={args.map} track={track} lapLength={env.lap_length:.0f} m envs={B} obsDim={D} "
          f"(v2={args.obs_v2} hist={args.hist_frames} obsBuf={obs_buf_dtype_name}) arch={args.arch}({args.hidden}) mode={args.action_mode} "
          f"device={device} gpuEnv={args.gpu_env} engine={'+'.join(sorted(Worker.engines_used)) or ('gpu' if args.gpu_env else 'js')} "
          f"asyncUpdate={args.async_update} amp={use_amp} actorBf16={use_actor_bf16} "
          f"actorGraph={use_actor_cuda_graph} fusedAdam={use_fused_adam} "
          f"fusedGae={use_fused_gae} evalEnvs={getattr(eval_env, 'total', 1)} "
          f"decision={args.repeat * tick_s * 1000:.0f} ms (tick={args.tick_ms} ms) "
          f"race={race_options.label(*race_setting)} "
          f"actions={args.steer_choices * 24} heads={heads} "
          f"refKl={args.ref_kl_coef:g} dragPen={args.drag_drift_penalty:g} miniBonus={args.mini_boost_bonus:g} "
          f"dagger={args.dagger_coef:g} distillKl={args.distill_kl_coef:g} "
          f"threads={torch_threads} inferenceThreads={inference_threads} pipeline={len(groups)} "
          f"remoteWorkers={len(remote)}", flush=True)

    class _AsyncCheckpointSaver:
        """Ordered background checkpoint writer: clones state on main thread, writes atomically off-thread."""
        def __init__(self):
            self._q = queue.Queue()
            self._error = None
            self._thread = threading.Thread(target=self._run, name="ckpt-saver", daemon=True)
            self._thread.start()

        def _run(self):
            while True:
                item = self._q.get()
                if item is None:
                    self._q.task_done()
                    break
                path, payload, also_copy = item
                try:
                    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
                    torch.save(payload, temporary)
                    temporary.replace(path)
                    if also_copy is not None:
                        snap_tmp = also_copy.with_name(f"{also_copy.name}.{os.getpid()}.tmp")
                        shutil.copyfile(path, snap_tmp)
                        snap_tmp.replace(also_copy)
                except BaseException as exc:
                    self._error = exc
                finally:
                    self._q.task_done()

        def submit(self, path, payload, also_copy=None):
            if self._error is not None:
                err, self._error = self._error, None
                raise err
            self._q.put((path, payload, also_copy))

        def flush(self):
            self._q.join()
            if self._error is not None:
                err, self._error = self._error, None
                raise err

        def close(self):
            self.flush()
            self._q.put(None)
            self._thread.join(timeout=30.0)

    ckpt_saver = _AsyncCheckpointSaver() if args.gpu_env else None
    async_ksv_threads = []

    def _clone_cpu_state(value):
        if isinstance(value, torch.Tensor):
            return value.detach().to("cpu", copy=True)
        if isinstance(value, dict):
            return type(value)((k, _clone_cpu_state(v)) for k, v in value.items())
        if isinstance(value, (list, tuple)):
            return type(value)(_clone_cpu_state(v) for v in value)
        return copy.deepcopy(value)

    def save(path, *, also_copy=None, sync=False):
        if ckpt_saver is not None and not sync:
            payload = {
                "policy": _clone_cpu_state(policy.state_dict()),
                "optim": _clone_cpu_state(optim.state_dict()),
                "state": dict(state),
                "args": dict(vars(args)),
                "heads": list(heads),
            }
            ckpt_saver.submit(path, payload, also_copy=also_copy)
            return
        if ckpt_saver is not None:
            ckpt_saver.flush()
        temporary = path.with_suffix(".tmp")
        policy_state, optim_state = policy.state_dict(), optim.state_dict()
        if split:  # keep checkpoints loadable on computers without an Apple GPU
            policy_state, optim_state = to_cpu(policy_state), to_cpu(optim_state)
        torch.save({"policy": policy_state, "optim": optim_state, "state": state, "args": vars(args), "heads": heads}, temporary)
        temporary.replace(path)
        if also_copy is not None:
            snap_tmp = also_copy.with_suffix(".tmp")
            shutil.copyfile(path, snap_tmp)
            snap_tmp.replace(also_copy)

    csv_path = out / "progress.csv"
    new_csv = not csv_path.exists()
    csv_file = csv_path.open("a", newline="")
    log = csv.writer(csv_file)
    if new_csv:
        log.writerow(["round", "decisions", "hours", "fps", "episode_m_per_s", "episode_m", "fell", "stalled",
                      "entropy", "kl", "value_loss", "race_outcome", "race_s", "race_m", "best_s"])

    returns_acc = None if args.gpu_env else np.zeros(B, dtype=np.float64)
    returns_acc_gpu = torch.zeros(B, dtype=torch.float64, device=device) if args.gpu_env else None
    ret_mean_gpu = torch.tensor(float(state.get("ret_mean", 0.0)), dtype=torch.float64, device=device) if args.gpu_env else None
    ret_var_gpu = torch.tensor(float(state["ret_var"]), dtype=torch.float64, device=device) if args.gpu_env else None
    ret_count_gpu = torch.tensor(float(state["ret_count"]), dtype=torch.float64, device=device) if args.gpu_env else None
    if args.gpu_env:
        obs = (warmup_gpu_norm(policy, env, heads, reverse_start=args.reverse_start)
               if state["steps"] == 0 and checkpoint is None else env.reset().clone())
        # With --gpu-env, acting stays on CUDA so observations and actions never cross PCIe.
        separate_actor = bool(args.async_update)
        act_device = device
    else:
        # The random warm-up drive is acting too: with a split device it stays on the CPU.
        warm_device = torch.device("cpu") if split else device
        obs = torch.from_numpy(env.reset()).to(warm_device)
        if state["steps"] == 0 and checkpoint is None:
            # Standing starts alone make a useless normaliser (every speed is zero): drive a little first.
            warm = [obs]
            for _ in range(150):
                action = torch.stack([torch.randint(0, h, (B,), device=warm_device) for h in HEADS], -1)
                warm_accel = 2 if args.reverse_start else 1
                action[:, 1] = torch.where(torch.rand(B, device=warm_device) < 0.8, warm_accel, action[:, 1])
                obs = torch.from_numpy(env.step(encode(action))[0]).to(warm_device).clone()
                warm.append(obs)
            policy.update_norm(torch.cat(warm).to(device))
            obs = torch.from_numpy(env.reset()).to(warm_device)
        # With --async-update a CPU copy of the policy drives the next round while a thread updates the network.
        # A split device always drives with a CPU copy, refreshed after every update.
        separate_actor = args.async_update or split
        act_device = torch.device("cpu") if separate_actor else device
    actor = copy.deepcopy(policy).to(act_device) if separate_actor else policy
    obs = obs.to(act_device)
    if args.async_update and not args.gpu_env:
        torch.set_num_threads(max(torch_threads, inference_threads))
    learn_stream = torch.cuda.Stream(device=device) if (args.gpu_env and args.async_update) else None
    pending = None
    if args.gpu_env:
        eff_frame_obs_dim = D // max(1, int(args.hist_frames))
        n_rollout_slots = 2 if args.async_update else 1
        rollout_slots = [
            RolloutSlot(
                T, B, D, len(heads), device,
                hist_frames=args.hist_frames, frame_obs_dim=eff_frame_obs_dim,
                obs_buf_dtype=obs_buf_dtype, has_dagger=(dagger_teacher is not None),
            )
            for _ in range(n_rollout_slots)
        ]
        rollout_ws = RolloutWorkspace(
            T, B, D, device,
            hist_frames=args.hist_frames, frame_obs_dim=eff_frame_obs_dim,
            obs_buf_dtype=obs_buf_dtype,
            use_v17_shaping=bool(args.drag_drift_penalty > 0.0 or args.mini_boost_bonus > 0.0),
            collect_norm_stats=(not args.freeze_obs_norm),
        )
        ep_age_gpu = torch.zeros(B, dtype=torch.uint8, device=device) if args.hist_frames > 1 else None
        rollout_actor = CudaGraphActor(actor, use_amp=use_actor_bf16, use_cuda_graph=use_actor_cuda_graph)
        slot_idx = 0
    else:
        eff_frame_obs_dim = D // max(1, int(args.hist_frames))
        rollout_slots = None
        rollout_ws = None
        ep_age_gpu = None
        rollout_actor = actor
        slot_idx = 0

    def _learn_step(obs_buf, act_buf, logp_buf, rew_buf, done_buf, val_buf, last_value,
                    ep_age_buf=None, teacher_act_buf=None, teacher_w_buf=None, norm_stats=None):
        """GAE and the PPO epochs for one round's samples, which may come from the CPU acting copy."""
        # The GAE recursion is T tiny steps: with a split device it stays where the samples are (the CPU)
        # and only its results travel to the GPU with the batch; on CUDA we fuse all T steps in 1 Triton kernel.
        gae_device = rew_buf.device if split else device
        rew_buf, done_buf, val_buf, last_value = (x.to(gae_device) for x in (rew_buf, done_buf, val_buf, last_value))
        adv, ret = compute_gae(rew_buf, done_buf, val_buf, last_value, args.gamma, args.lam,
                               fused=(use_fused_gae and gae_device.type == "cuda"))
        obs_buf, act_buf, logp_buf, adv, ret = (x.to(device) for x in (obs_buf, act_buf, logp_buf, adv, ret))
        if ep_age_buf is not None:
            ep_age_buf = ep_age_buf.to(device)

        n_total = T * B
        flat_act = act_buf.reshape(n_total, len(heads))
        flat_logp, flat_adv, flat_ret = logp_buf.reshape(-1), adv.reshape(-1), ret.reshape(-1)
        flat_val = val_buf.to(device).reshape(-1) if args.clip_vloss else None
        has_dagger = (teacher_act_buf is not None and teacher_w_buf is not None and args.dagger_coef > 0.0)
        flat_tact = teacher_act_buf.to(device).reshape(n_total, 5) if has_dagger else None
        flat_tw = teacher_w_buf.to(device).reshape(-1) if has_dagger else None
        has_distill = (distill_teacher is not None and distill_teacher.ready and args.distill_kl_coef > 0.0)
        critic_only = args.critic_warmup > 0 and state["rounds"] < args.critic_warmup

        with torch.no_grad():
            obs_mean = policy.obs_mean
            obs_denom = policy.obs_var.sqrt() + 1e-6
            ref_obs_mean = ref_policy.obs_mean if ref_policy is not None else None
            ref_obs_denom = (ref_policy.obs_var.sqrt() + 1e-6) if ref_policy is not None else None

        # V17.3 Opt #1: Precompute frozen ref_policy log_probs & LiveDistillTeacher target_probs ONCE
        # across all epochs in 32768-row chunks (cuts 75% redundant frozen forward compute; ~56 MiB fp16 @ 2M x 14!).
        ref_lp_cache = None
        distill_probs_cache = None
        if not critic_only and (ref_policy is not None or has_distill):
            sum_h = int(sum(policy.heads))
            if ref_policy is not None:
                ref_lp_cache = torch.empty((n_total, sum_h), dtype=torch.float16, device=device)
            if has_distill:
                distill_probs_cache = torch.empty((n_total, sum_h), dtype=torch.float16, device=device)
            pre_chunk = 32768
            with torch.no_grad():
                for c0 in range(0, n_total, pre_chunk):
                    c1 = min(n_total, c0 + pre_chunk)
                    c_idx = torch.arange(c0, c1, dtype=torch.long, device=device)
                    if ref_lp_cache is not None and distill_probs_cache is None:
                        # Single-kernel fused gather+norm directly for ref_policy!
                        ref_x = gather_norm_obs_history(
                            obs_buf, ep_age_buf, c_idx, B, args.hist_frames, ref_obs_mean, ref_obs_denom,
                            out_bf16=use_amp,
                        )
                        r_lp = ref_policy.action_log_probs_normed(ref_x, use_amp=use_amp)
                        del ref_x
                        ref_lp_cache[c0:c1] = _pack_padded_heads(
                            r_lp.masked_fill(policy._head_invalid, 0.0), policy.heads
                        ).clamp_(-50.0, 0.0).to(torch.float16)
                    else:
                        b_obs_c = gather_obs_history(obs_buf, ep_age_buf, c_idx, B, args.hist_frames)
                        if distill_probs_cache is not None:
                            dp = distill_teacher.target_probs(
                                b_obs_c, policy.heads, policy.action_mode,
                                policy.frame_obs_dim, policy.hist_frames,
                                student_mask_brake=policy.mask_brake,
                                temp=args.distill_temp, use_amp=use_amp,
                            )
                            distill_probs_cache[c0:c1] = _pack_padded_heads(dp, policy.heads).to(torch.float16)
                        if ref_lp_cache is not None:
                            ref_x = b_obs_c.sub_(ref_obs_mean).div_(ref_obs_denom).clamp_(-8.0, 8.0)
                            r_lp = ref_policy.action_log_probs_normed(ref_x, use_amp=use_amp)
                            ref_lp_cache[c0:c1] = _pack_padded_heads(
                                r_lp.masked_fill(policy._head_invalid, 0.0), policy.heads
                            ).clamp_(-50.0, 0.0).to(torch.float16)
                        del b_obs_c

        kls, kls_t, v_losses, entropies, dg_losses, dkl_losses = [], [], [], [], [], []
        kl_stopped = False
        # With a split device the minibatch order comes from the CPU generator, as in a CPU run with this seed.
        perm_device = torch.device("cpu") if split else device
        mb_size = max(1, min(int(args.minibatch), n_total))
        n_heads = len(policy.heads)
        for _ in range(args.epochs):
            ep_kls_t = []
            mb_splits = torch.randperm(n_total, device=perm_device).to(device).split(mb_size)
            n_mbs = len(mb_splits)
            for mb_i, idx in enumerate(mb_splits):
                with torch.no_grad():
                    # Single-launch Triton fused gather + normalize + clamp + bf16/fp32 cast!
                    bx = gather_norm_obs_history(
                        obs_buf, ep_age_buf, idx, B, args.hist_frames, obs_mean, obs_denom,
                        out_bf16=use_amp,
                    )
                    ref_lp = _unpack_padded_heads(ref_lp_cache[idx], policy._head_idx_flat, n_heads) if ref_lp_cache is not None else None
                    distill_probs = _unpack_padded_heads(distill_probs_cache[idx], policy._head_idx_flat, n_heads) if distill_probs_cache is not None else None
                bret = flat_ret[idx]
                if critic_only:
                    value = policy._critic_value_fp32(bx, use_amp=use_amp)
                    if args.clip_vloss:
                        old_v = flat_val[idx]
                        v_clipped = old_v + (value - old_v).clamp(-args.clip, args.clip)
                        v_loss = 0.5 * torch.maximum((value - bret).pow(2), (v_clipped - bret).pow(2)).mean()
                    else:
                        v_loss = 0.5 * (value - bret).pow(2).mean()
                    loss = 0.5 * v_loss
                    optim.zero_grad(set_to_none=True)
                    loss.backward()
                    nn.utils.clip_grad_norm_(policy.critic.parameters(), 0.5)
                    optim.step()
                    v_losses.append(v_loss.detach())
                    continue
                ba = flat_act[idx].to(torch.long)
                blogp = flat_logp[idx]
                if distill_probs is not None:
                    logp, entropy, value, log_probs, masked_logits = policy.evaluate_normed(
                        bx, ba, use_amp=use_amp, return_logits=True
                    )
                elif ref_policy is not None or has_dagger:
                    logp, entropy, value, log_probs = policy.evaluate_normed(
                        bx, ba, use_amp=use_amp, return_log_probs=True
                    )
                    masked_logits = None
                else:
                    logp, entropy, value = policy.evaluate_normed(bx, ba, use_amp=use_amp)
                    log_probs = None
                    masked_logits = None
                a = flat_adv[idx]
                a = (a - a.mean()) / (a.std(correction=0) + 1e-8)
                ratio = (logp - blogp).exp()
                pi_loss = -torch.min(ratio * a, ratio.clamp(1 - args.clip, 1 + args.clip) * a).mean()
                if args.clip_vloss:
                    old_v = flat_val[idx]
                    v_clipped = old_v + (value - old_v).clamp(-args.clip, args.clip)
                    v_loss = 0.5 * torch.maximum((value - bret).pow(2), (v_clipped - bret).pow(2)).mean()
                else:
                    v_loss = 0.5 * (value - bret).pow(2).mean()
                loss = pi_loss + 0.5 * v_loss - args.entropy * entropy.mean()
                if ref_lp is not None:
                    loss = loss + float(args.ref_kl_coef) * policy.kl_from_log_probs(log_probs, ref_lp)
                if has_dagger:
                    dg_loss = policy.dagger_ce_from_log_probs(log_probs, flat_tact[idx], flat_tw[idx])
                    loss = loss + float(args.dagger_coef) * dg_loss
                    dg_losses.append(dg_loss.detach())
                if distill_probs is not None:
                    dkl_loss = policy.distill_kl_from_logits(masked_logits, distill_probs, temp=args.distill_temp)
                    loss = loss + float(args.distill_kl_coef) * dkl_loss
                    dkl_losses.append(dkl_loss.detach())
                optim.zero_grad(set_to_none=True)
                loss.backward()
                nn.utils.clip_grad_norm_(policy.parameters(), 0.5)
                optim.step()
                v_losses.append(v_loss.detach()); entropies.append(entropy.mean().detach())
                # Real post-update KL check: --fast-kl checks every kl_check_interval minibatches (and epoch end)
                # using updated policy weights so Epoch-0/mid-epoch KL spikes NEVER overshoot max_kl!
                kl_interval = max(1, int(getattr(args, "kl_check_interval", 8)))
                check_post_kl = (not use_fast_kl) or (((mb_i + 1) % kl_interval == 0) or (mb_i + 1 == n_mbs))
                if check_post_kl:
                    with torch.no_grad():
                        updated_logp = policy.log_prob_normed(bx, ba, use_amp=use_amp)
                        log_ratio = updated_logp - blogp
                        approx_kl_t = (log_ratio.exp() - 1 - log_ratio).mean()
                    if args.max_kl:
                        ep_kls_t.append(approx_kl_t.detach())
                        sync_now = True if use_fast_kl else (((mb_i + 1) % kl_interval == 0) or (mb_i + 1 == n_mbs))
                        if sync_now:
                            chunk_kls = torch.stack(ep_kls_t).cpu().tolist()
                            ep_kls_t.clear()
                            for approx_kl in chunk_kls:
                                kls.append(approx_kl)
                                if approx_kl > args.max_kl:
                                    kl_stopped = True
                                    break
                            if kl_stopped:
                                break
                    else:
                        kls_t.append(approx_kl_t.detach())
            if kl_stopped:
                break
        if kls_t:
            kls = torch.stack(kls_t).cpu().tolist()
        v_losses = torch.stack(v_losses).cpu().tolist() if v_losses else []
        entropies = torch.stack(entropies).cpu().tolist() if entropies else []
        dg_losses = torch.stack(dg_losses).cpu().tolist() if dg_losses else []
        dkl_losses = torch.stack(dkl_losses).cpu().tolist() if dkl_losses else []
        if not critic_only and not args.freeze_obs_norm:
            if norm_stats is not None:
                policy.merge_norm_stats(*norm_stats)
            elif ep_age_buf is not None:
                policy.update_norm(obs_buf[args.hist_frames - 1:].reshape(T * B, -1))
            else:
                policy.update_norm(obs_buf.reshape(T * B, -1))
        return kls, v_losses, entropies, dg_losses, dkl_losses

    def learn(*samples_in):
        if learn_stream is None:
            return _learn_step(*samples_in)
        learn_stream.wait_stream(torch.cuda.default_stream(device))
        with torch.cuda.stream(learn_stream):
            out_metrics = _learn_step(*samples_in)
        learn_stream.synchronize()
        return out_metrics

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
        if args.gpu_env:
            if dagger_teacher is not None:
                dg_on_s, dg_off_s = OnlineDaggerTeacherGPU.anneal_scales(state["best"], args.dagger_anneal_best)
            else:
                dg_on_s, dg_off_s = 1.0, 1.0
            cur_slot = rollout_slots[slot_idx]
            obs, samples, packed_stats, sim_events, sim_wall_s = collect_gpu_rollout(
                rollout_actor, env, obs, T, heads, args.gamma, ret_var_gpu, ret_count_gpu, returns_acc_gpu,
                ret_mean_gpu=ret_mean_gpu, profile_steps=bool(args.profile_steps),
                drag_drift_penalty=float(args.drag_drift_penalty),
                mini_boost_bonus=float(args.mini_boost_bonus),
                dagger_teacher=dagger_teacher, dagger_on_scale=dg_on_s, dagger_off_scale=dg_off_s,
                hist_frames=args.hist_frames, frame_obs_dim=eff_frame_obs_dim, obs_buf_dtype=obs_buf_dtype,
                ep_age=ep_age_gpu, slot=cur_slot, workspace=rollout_ws,
                collect_norm_stats=(not args.freeze_obs_norm))
        else:
            ep_m, ep_s, outcomes = [], [], np.zeros(len(OUTCOMES))
            obs_buf = torch.empty(T, B, D, device=act_device)
            act_buf = torch.empty(T, B, len(heads), dtype=torch.long, device=act_device)
            logp_buf, rew_buf, done_buf, val_buf = (torch.empty(T, B, device=act_device) for _ in range(4))

            def launch(group, t, current):
                # Choose and send one group's actions; the other groups keep simulating meanwhile.
                lo, hi = spans[group]
                action, logp, value = actor.act(current)
                obs_buf[t, lo:hi], act_buf[t, lo:hi], logp_buf[t, lo:hi], val_buf[t, lo:hi] = current, action, logp, value
                env_action = actor.decode_to_env_action(action)
                env.send_actions(encode(env_action), *groups[group])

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
                        bootstrap.append((lo + part_cut, actor.value(torch.from_numpy(part_final[part_cut]).to(act_device)).clone()))
                    current = torch.from_numpy(part_nxt).to(act_device)
                    next_obs[lo:hi] = current
                    if t + 1 < T:
                        launch(group, t + 1, current)
                reward, done = tail[:, 0].astype(np.float64), tail[:, 1]
                if args.time_penalty:
                    reward = reward - 0.05 * args.time_penalty * (args.repeat * tick_s)
                if args.drag_drift_penalty > 0.0 or args.mini_boost_bonus > 0.0:
                    cur_np = obs.detach().cpu().numpy()
                    nxt_np = next_obs.detach().cpu().numpy()
                    if args.drag_drift_penalty > 0.0:
                        dr_m = nxt_np[:, 7] > 0.5
                        dr_s = nxt_np[:, 9] * 2.0
                        sl_a = np.abs(nxt_np[:, 10])
                        sp_k = nxt_np[:, 0] * 216.0
                        ov = dr_m & (dr_s > 0.55) & ((sl_a > 0.72) | (sp_k < 225.0))
                        reward = reward - np.where(ov, float(args.drag_drift_penalty) * (1.0 + np.clip(dr_s - 0.55, 0.0, 1.5)), 0.0)
                    if args.mini_boost_bonus > 0.0:
                        pm = cur_np[:, 16] > 0.5
                        cm = nxt_np[:, 16] > 0.5
                        cn = nxt_np[:, 17] > 0.5
                        reward = reward + np.where((cm & (~pm)) | (pm & cn), float(args.mini_boost_bonus), 0.0)
                # Scale rewards by Chan's running variance of discounted returns so value targets stay O(1).
                returns_acc = returns_acc * args.gamma + reward
                batch_mean, batch_var, n = float(returns_acc.mean()), float(returns_acc.var()), B
                eff_count = min(float(state["ret_count"]), MAX_RET_COUNT)
                total_cnt = eff_count + n
                old_mean = float(state.get("ret_mean", 0.0))
                delta_m = batch_mean - old_mean
                new_var = (float(state["ret_var"]) * eff_count + batch_var * n
                           + (delta_m * delta_m) * (eff_count * n / total_cnt)) / total_cnt
                state["ret_mean"] = old_mean + delta_m * (n / total_cnt)
                state["ret_var"] = max(1e-12, new_var)
                state["ret_count"] = min(float(state["ret_count"]) + n, MAX_RET_COUNT)
                scaled = torch.from_numpy(reward / (state["ret_var"] ** 0.5 + 1e-8)).float().to(act_device)
                ended = np.nonzero(done)[0]
                if len(ended):
                    returns_acc[ended] = 0
                    for i in ended:
                        seconds = tail[i, 4] * args.repeat * tick_s
                        ep_m.append(tail[i, 3]); ep_s.append(seconds); outcomes[int(tail[i, 2])] += 1
                for cut, cut_value in bootstrap:
                    scaled[cut] += args.gamma * cut_value
                rew_buf[t] = scaled
                done_buf[t] = torch.from_numpy((done != 0).astype(np.float32)).to(act_device)
                obs = next_obs

            last_value = actor.value(obs).clone()
            samples = (obs_buf, act_buf, logp_buf, rew_buf, done_buf, val_buf, last_value)
        if args.gpu_env:
            # Synchronize ONLY the default rollout stream (never device-wide synchronize, which stalls
            # async learn_stream and concurrent CUDA MPS processes!).
            if sim_events is not None:
                sim_events[-1][1].synchronize()
            else:
                rollout_ev = torch.cuda.Event()
                rollout_ev.record(torch.cuda.default_stream(device))
                rollout_ev.synchronize()
        update_start = time.time()
        if args.async_update:
            # Collect the update that ran while this round drove; this round's starts after timing and evaluation.
            kls, v_losses, entropies, dg_losses, dkl_losses = pending.join() if pending is not None else ([], [], [], [], [])
            pending = None
        else:
            if inference_threads != torch_threads:
                torch.set_num_threads(torch_threads)
            # macOS frees what Apple GPU calls leave behind only when their thread ends: on the main thread
            # that piles up round after round (about 0.1 MB each), so the update runs on a thread of its own.
            kls, v_losses, entropies, dg_losses, dkl_losses = Background(learn, *samples).join() if split else learn(*samples)
            samples = None
        if split:
            # The CPU copy drives the timed race below and, without --async-update, the next round.
            actor.load_state_dict(policy.state_dict())
        if args.gpu_env:
            if sim_events is not None:
                sim_events[-1][1].synchronize()
                sim_s = sum(start_ev.elapsed_time(end_ev) for start_ev, end_ev in sim_events) * 1e-3
            else:
                sim_s = sim_wall_s
            stats_list = packed_stats.cpu().tolist()
            ep_count = int(round(stats_list[0]))
            ep_m_sum = stats_list[1]
            ep_s_sum = stats_list[2] * args.repeat * tick_s
            state["ret_var"] = stats_list[3]
            state["ret_count"] = stats_list[4]
            n_out = len(OUTCOMES)
            outcomes = np.asarray(stats_list[5:5 + n_out], dtype=np.float64)
            if len(stats_list) > 5 + n_out:
                state["ret_mean"] = stats_list[5 + n_out]
            speed = float(ep_m_sum / max(ep_s_sum, 1e-6)) if ep_count else 0.0
            episodes = max(1, ep_count)
            mean_ep_m = (ep_m_sum / ep_count) if ep_count else 0.0
        else:
            speed = float(np.sum(ep_m) / max(np.sum(ep_s), 1e-6)) if ep_m else 0.0
            episodes = max(1, len(ep_m))
            mean_ep_m = float(np.mean(ep_m)) if ep_m else 0.0
        state["steps"] += T * B
        state["rounds"] += 1
        if distill_teacher is not None:
            # Safe on main thread after pending.join() and before next Background(learn, *samples) launch
            distill_teacher.maybe_reload(state["rounds"])
        round_s = time.time() - round_start
        update_s = time.time() - update_start
        fps = T * B / round_s
        hours = (time.time() - started) / 3600
        row = [state["rounds"], state["steps"], f"{hours:.3f}", f"{fps:.0f}", f"{speed:.2f}", f"{mean_ep_m:.0f}",
               f"{outcomes[2] / episodes:.2f}", f"{(outcomes[3] + outcomes[4]) / episodes:.2f}",
               f"{average(entropies):.3f}", f"{average(kls):.4f}", f"{average(v_losses):.4f}"]
        distill_txt = (f" dg={average(dg_losses):.4f} dkl={average(dkl_losses):.4f}"
                       if (args.dagger_coef > 0.0 or args.distill_kl_coef > 0.0) else "")
        line = (f"round {state['rounds']:4d} decisions={state['steps'] / 1e6:6.2f}M fps={fps:6.0f} speed={speed * 3.6:5.1f} km/h "
                f"episode={mean_ep_m:5.0f} m fell={outcomes[2] / episodes:.2f} stalled={(outcomes[3] + outcomes[4]) / episodes:.2f} "
                f"entropy={average(entropies):.2f} kl={average(kls):.4f}{distill_txt} "
                # Where the round went: the kart simulation, the network update; the rest is choosing actions.
                f"| sim={sim_s / round_s:.0%} update={update_s / round_s:.0%}")
        cpu_end = system_cpu_times()
        if cpu_start and cpu_end and cpu_end[1] > cpu_start[1]:
            load = 1 - (cpu_end[0] - cpu_start[0]) / (cpu_end[1] - cpu_start[1])
            line += f" machineCpu={max(0, min(1, load)):.0%}"
        rolled_back = False
        if state["rounds"] % args.eval_every == 0:
            if inference_threads != torch_threads:
                torch.set_num_threads(inference_threads)
            save(out / "last.pt", also_copy=out / "eval.pt")
            publish_load(evaluating=True)
            print(f"EVAL round={state['rounds']} starting", flush=True)
            record = None
            # Decouple fast GPU eval from slow Node KSV recording: only invoke Node to record
            # an evolution .ksv when a new best time is actually achieved.
            deferred_ksv = bool(args.evolution and use_gpu_eval_default)
            if args.evolution and not deferred_ksv:
                record = out / "records" / f".pending-{state['rounds']}.ksv"
                record.parent.mkdir(parents=True, exist_ok=True)
                record.unlink(missing_ok=True)
                eval_env.close()
                eval_env = make_eval_env(record, f"R{state['rounds']}")
            sampled_summary = ""
            try:
                if getattr(eval_env, "total", 1) > 1:
                    eval_results = race(actor if split else policy, eval_env, act_device if split else device, True, args.repeat,
                                        out / "STOP", tick_s=tick_s, eval_timeout=args.eval_timeout, return_all=True)
                    det = eval_results[0]
                    smp = eval_results[1:]
                    if smp:
                        fin_times = sorted(r[1] for r in smp if r[0] == "finished")
                        if fin_times:
                            med = fin_times[len(fin_times) // 2]
                            sampled_summary = f" | sampled({len(smp)}): fin={len(fin_times)}/{len(smp)} best={fin_times[0]:.2f}s med={med:.2f}s"
                        else:
                            best_m = max(r[2] for r in smp)
                            sampled_summary = f" | sampled({len(smp)}): fin=0/{len(smp)} maxProg={best_m:.0f}m"
                else:
                    det = race(actor if split else policy, eval_env, act_device if split else device, True, args.repeat,
                               out / "STOP", tick_s=tick_s, eval_timeout=args.eval_timeout)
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
                if ref_policy is not None and args.ref_update_on_best:
                    ref_policy.load_state_dict(policy.state_dict())
                save(out / "best.pt")
                if deferred_ksv and shutil.which("node") is not None:
                    if args.sync_ksv:
                        record = out / "records" / f".pending-{state['rounds']}.ksv"
                        record.parent.mkdir(parents=True, exist_ok=True)
                        record.unlink(missing_ok=True)
                        ksv_env = None
                        try:
                            ksv_env = make_eval_env(record, f"R{state['rounds']}")
                            race(actor if split else policy, ksv_env, act_device if split else device, True, args.repeat,
                                 out / "STOP", tick_s=tick_s, eval_timeout=args.eval_timeout)
                        except (InterruptedError, OSError, SystemExit) as error:
                            print(f"WARNING deferred evolution KSV recording skipped: {error}", flush=True)
                            record.unlink(missing_ok=True)
                        finally:
                            if ksv_env is not None:
                                ksv_env.close()
                    else:
                        # Async non-blocking CPU-only KSV subprocess so GPU PPO never stalls 15-40s on PB!
                        async_ksv_threads[:] = [th for th in async_ksv_threads if th.is_alive()]
                        if not async_ksv_threads:
                            rec_dir = out / "records"
                            rec_dir.mkdir(parents=True, exist_ok=True)
                            ksv_round = int(state["rounds"])
                            ksv_steps = int(state["steps"])
                            ksv_hours = round(hours, 3)
                            ksv_det = tuple(det)
                            final_ksv = rec_dir / f"{ksv_round:05d}-{ksv_det[1]:.3f}s.ksv"
                            pending_ksv = rec_dir / f".pending-{ksv_round}.ksv"
                            best_ckpt_path = out / "best.pt"
                            def _run_async_ksv():
                                try:
                                    if ckpt_saver is not None:
                                        ckpt_saver.flush()
                                    cmd = [
                                        sys.executable, str(Path(__file__).resolve()),
                                        "--race", "--races", "1", "--cpu-env", "--device", "cpu",
                                        "--map", str(args.map), "--kart", str(args.kart),
                                        "--laps", str(args.laps), "--repeat", str(args.repeat),
                                        "--tick-ms", str(args.tick_ms), "--mode", str(args.mode),
                                        "--speed-version", str(args.speed_version),
                                        "--speed-tier", str(args.speed_tier),
                                        "--init", str(best_ckpt_path),
                                        "--ksv", str(pending_ksv),
                                        "--ksv-look", str(look.resolve()),
                                        "--ksv-name", f"R{ksv_round}",
                                    ]
                                    if args.kart_build:
                                        cmd += ["--kart-build", str(args.kart_build)]
                                    if args.virtual_walls:
                                        cmd += ["--virtual-walls", str(args.virtual_walls)]
                                    res = subprocess.run(
                                        cmd, cwd=str(HERE), capture_output=True, text=True,
                                        encoding="utf-8", errors="replace",
                                        timeout=max(60.0, float(args.eval_timeout or 300.0)),
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                    )
                                    if res.returncode == 0 and pending_ksv.is_file():
                                        pending_ksv.replace(final_ksv)
                                        final_ksv.with_suffix(".json").write_text(json.dumps({
                                            "round": ksv_round, "steps": ksv_steps, "hours": ksv_hours,
                                            "seconds": ksv_det[1], "progress": ksv_det[2],
                                            "outcome": ksv_det[0], "driver": ksv_det[3],
                                            "track": track, "kart": args.kart, "repeat": args.repeat, "rules": RULES,
                                            "race": race_options.label(*race_setting), "model": "best.pt",
                                            "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                                        }, ensure_ascii=False, indent=2), "utf-8")
                                        print(f"EVOLUTION saved async {final_ksv.name} ({ksv_det[1]:.3f} s)", flush=True)
                                    else:
                                        pending_ksv.unlink(missing_ok=True)
                                except (OSError, subprocess.SubprocessError) as exc:
                                    print(f"WARNING async evolution KSV skipped: {exc}", flush=True)
                                    pending_ksv.unlink(missing_ok=True)
                            th = threading.Thread(target=_run_async_ksv, name=f"async-ksv-{ksv_round}", daemon=True)
                            th.start()
                            async_ksv_threads.append(th)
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
                    if ckpt_saver is not None:
                        ckpt_saver.flush()
                    best_ckpt = torch.load(out / "best.pt", map_location="cpu", weights_only=False)
                    policy.load_state_dict(best_ckpt["policy"])
                    if policy.mask_brake:
                        policy.suppress_brake_logit()
                    if ref_policy is not None:
                        ref_policy.load_state_dict(policy.state_dict())
                    if split or separate_actor:
                        actor.load_state_dict(policy.state_dict())
                    # Discard Adam's momentum from the degraded policy and halve lr (never raise above args.lr!).
                    lr_floor = min(5e-6, args.lr * 0.25)
                    reduced_lr = max(lr_floor, min(group["lr"] for group in optim.param_groups) * 0.5)
                    optim = make_adam(policy.parameters(), lr=reduced_lr, device=device, fused=use_fused_adam)
                    state["ret_mean"] = best_ckpt["state"].get("ret_mean", state.get("ret_mean", 0.0))
                    state["ret_var"] = best_ckpt["state"].get("ret_var", state["ret_var"])
                    state["ret_count"] = best_ckpt["state"].get("ret_count", state["ret_count"])
                    if args.gpu_env:
                        ret_mean_gpu.fill_(float(state["ret_mean"]))
                        ret_var_gpu.fill_(float(state["ret_var"]))
                        ret_count_gpu.fill_(float(state["ret_count"]))
                    state["regression_evals"] = 0
                    rolled_back = True
                    line += (f"\nROLLBACK restored best.pt after {args.rollback_patience} regressed evaluations; "
                             f"next learning rate={reduced_lr:g}")
            save(out / "last.pt")
            row += [det[0], f"{det[1]:.2f}", f"{det[2]:.0f}", state["best"] or ""]
            line += (f"\nRACE round={state['rounds']} hours={hours:.2f} {det[0]} {det[1]:.2f} s ({det[2]:.0f} m) {det[3]} | best={state['best']}{sampled_summary}")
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
            if not rolled_back:
                pending = Background(learn, *samples)
                if rollout_slots is not None and len(rollout_slots) > 1:
                    slot_idx ^= 1
            samples = None

    if pending is not None:
        pending.join()
    save(out / "last.pt", sync=True)
    if ckpt_saver is not None:
        ckpt_saver.close()
    csv_file.close()
    print(f"RESULT stopped after {state['steps']} decisions, {state['rounds']} rounds, best race {state['best']} s", flush=True)
    env.close()
    eval_env.close()


if __name__ == "__main__":
    main()
