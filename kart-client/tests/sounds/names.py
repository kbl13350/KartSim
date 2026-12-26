"""Writes the web client's page script with the lengths of all songs and interface sounds, by which it tells what is played: names.py <out.js>"""
import gzip
import json
import os
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MUSIC = Path(os.environ.get("KARTSIM_CONTENT") or HERE.parents[1] / "Content") / "music"


def ogg(data):
    """Seconds and channels of a Vorbis file: the last page's place, by the rate in the first."""
    head = data.index(b"\x01vorbis")
    last = data.rindex(b"OggS")
    return struct.unpack_from("<q", data, last + 6)[0] / struct.unpack_from("<I", data, head + 12)[0], data[head + 11]


def wav(data):
    channels, rate = struct.unpack_from("<HI", data, 22)
    return struct.unpack_from("<I", data, 40)[0] / (2 * channels * rate), channels


def names():
    rows = [[file.stem, *ogg(file.read_bytes())] for file in sorted(MUSIC.glob("*.ogg")) if not file.stem.startswith("voice-")]
    pack = gzip.decompress((MUSIC / "interface.kpk").read_bytes())
    length = struct.unpack_from("<I", pack, 4)[0]
    for sound in json.loads(pack[8:8 + length])["sounds"]:
        at = 8 + length + sound["data"]["at"]
        rows.append([sound["name"], *(ogg if sound["ogg"] else wav)(pack[at:at + sound["data"]["bytes"]])])
    return rows


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(f"globalThis.__songs={json.dumps(names())};\n" + (HERE / "page.js").read_text("utf-8"), "utf-8")
