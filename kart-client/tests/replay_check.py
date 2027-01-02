"""Plays a recorded key-input file (指法) in the client's native plugin and compares it with the web game's run.

    python3 tests/replay_check.py <file.json> <scene.kns>

Every tick's position must equal the one the web game recorded, bit for bit, and so must the finish time.
A development check only; the game itself does not read these files.
"""
import ctypes as c
import json
import struct
import sys
from pathlib import Path

lib = c.CDLL(str(Path(__file__).resolve().parent.parent / "Unity/Assets/Plugins/macOS/libkartclient.dylib"))
lib.kc_create.restype = c.c_void_p
lib.kc_create.argtypes = [c.c_char_p]
lib.kc_last_error.restype = c.c_char_p
for name in ("kc_reset", "kc_destroy"):
    getattr(lib, name).argtypes = [c.c_void_p]
lib.kc_set_physics_version.argtypes = [c.c_void_p, c.c_int32]
lib.kc_set_auto_dual_boost.argtypes = [c.c_void_p, c.c_int32]
lib.kc_step_events.argtypes = [c.c_void_p, c.POINTER(c.c_int32), c.c_int32]
lib.kc_get_position64.argtypes = [c.c_void_p, c.POINTER(c.c_double)]
lib.kc_get_state.argtypes = [c.c_void_p, c.c_void_p]

file = json.loads(Path(sys.argv[1]).read_text("utf-8-sig"))
version = file.get("physicsVersion", 1)
if type(version) not in (int, float) or version not in (1, 2):
    raise SystemExit("physicsVersion must be 1 or 2")
race = lib.kc_create(sys.argv[2].encode())
if not race:
    raise SystemExit(lib.kc_last_error().decode())
if not lib.kc_set_physics_version(race, int(version)):
    raise SystemExit("unsupported physicsVersion")
lib.kc_set_auto_dual_boost(race, 1 if file["race"].get("dualBoostAuto", True) else 0)
lib.kc_reset(race)
xyz = (c.c_double * 3)()
different, first = 0, None
for index, tick in enumerate(file["ticks"]):
    pairs = [value for edge in tick["edges"] for value in (edge["action"], int(edge["down"]))]
    lib.kc_step_events(race, (c.c_int32 * max(1, len(pairs)))(*pairs), len(pairs) // 2)
    lib.kc_get_position64(race, xyz)
    if list(xyz) != [float(value) for value in tick["state"][:3]]:
        different += 1
        first = first if first is not None else (index, list(xyz), tick["state"][:3])
state = (c.c_byte * lib.kc_state_size())()
lib.kc_get_state(race, state)
# KcState in native/kart_client.h has 55 four-byte fields before done; more presentation
# fields have since been appended after finishMs.
done, rescues, race_ms, finish_ms = struct.unpack_from("<4i", state, 55 * 4)
lib.kc_destroy(race)
print(f"ticks {len(file['ticks'])}, different {different}, done {done}, rescues {rescues}, "
      f"finish {finish_ms} ms, the web game's {file['race']['raceMs']} ms")
if different:
    print("first difference", first)
sys.exit(1 if different or finish_ms != file["race"]["raceMs"] else 0)
