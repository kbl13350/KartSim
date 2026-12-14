"""Cloud-only regression for the JSON -> official GhostRecorder -> KSV clock.

Build trajectory-to-ksv.mjs in the client directory, then pass a verified own
trajectory and a same-kart KSV look template. No GPU or training is involved.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import zlib


def replay_fields(path: Path) -> dict:
    file = path.read_bytes()
    assert len(file) >= 18 and struct.unpack_from("<I", file)[0] == len(file) - 4
    assert file[4:6] == bytes((83, 3))
    checksum, seed, size = struct.unpack_from("<III", file, 6)
    word = seed ^ 2222193601
    key = bytearray()
    for _ in range(16):
        key.extend(struct.pack("<I", word & 0xFFFFFFFF))
        word -= 2072773695
    body = zlib.decompress(bytes(value ^ key[i & 63] for i, value in enumerate(file[18:])))
    assert len(body) == size and zlib.adler32(body, 0) == checksum
    at = 0

    def take(n: int) -> bytes:
        nonlocal at
        out = body[at:at + n]
        assert len(out) == n
        at += n
        return out

    def u32() -> int:
        return struct.unpack("<I", take(4))[0]

    def string() -> str:
        return take(u32() * 2).decode("utf-16-le")

    assert u32() == zlib.adler32(b"KartRecord12Header", 0)
    string(); take(12); string(); string(); take(9); string()
    track = string()
    take(4)
    elapsed = u32()
    string(); take(u32()); take(1)
    speed = take(1)[0]
    take(1)
    assert u32() == 1
    string(); string()
    equipment = struct.unpack("<14H", take(28))
    string()
    slot = take(1)[0]
    take(1); take(16)
    assert u32() == zlib.adler32(b"KartRecord12", 0) and u32() == 1
    frames = u32()
    assert 2 <= frames <= 6102
    stride = 20 if track.lower() == "transformer_r02" else 18
    times = []
    for _ in range(frames):
        times.append(struct.unpack("<h", take(2))[0])
        take(stride - 2)
    assert at == len(body) and times == sorted(times) and min(times) >= 0
    return dict(track=track, elapsed=elapsed, kart=equipment[3], speed=speed,
                slot=slot, frames=frames, last_ms=times[-1] * 100)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--client", type=Path, required=True)
    ap.add_argument("--input", type=Path, required=True)
    ap.add_argument("--template", type=Path, required=True)
    ap.add_argument("--node", default="node")
    ap.add_argument("--speed", type=int, default=7)
    args = ap.parse_args()
    doc = json.loads(args.input.read_text(encoding="utf-8"))
    race = doc["race"]
    expected_ms = len(doc["ticks"]) * doc["timing"]["tickMs"]
    edges = sum(len(tick.get("edges", [])) for tick in doc["ticks"])
    with tempfile.TemporaryDirectory(prefix="ksv_timing_") as td:
        output = Path(td) / "verified.ksv"
        proc = subprocess.run(
            [args.node, "trajectory-to-ksv.mjs", str(args.input.resolve()),
             str(args.template.resolve()), f"{race['trackId']}-track.1s", str(output)],
            cwd=args.client, capture_output=True, text=True, check=True, timeout=120,
        )
        summary = json.loads(proc.stdout.strip().splitlines()[-1])
        fields = replay_fields(output)
    assert summary["timeMs"] == expected_ms and summary["consumedEdges"] == edges, summary
    assert fields["elapsed"] == expected_ms, fields
    assert fields["track"] == race["trackId"] and fields["kart"] == race["kart"]["itemId"], fields
    assert fields["speed"] == args.speed and fields["slot"] == 0, fields
    assert expected_ms + 6800 <= fields["last_ms"] <= expected_ms + 7200, fields
    print("PASS JSON/JS/KSV clocks and configuration:", json.dumps(fields, ensure_ascii=False))


if __name__ == "__main__":
    main()
