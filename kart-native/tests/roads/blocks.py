#!/usr/bin/env python3
"""The reader of the optional scene blocks against a writer of its own: python3 tests/roads/blocks.py <any old scene.kns> [folder]
Puts every block with odd contents into a scene that has none, and compares the numbers build/scene-blocks read (by hash).
Also: the file without them still loads, a wrong node index is refused, and split's cut (the kart between VEHI and DESC) still holds."""
import json, math, pathlib, random, struct, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parents[2]
PROGRAM = HERE / "build" / "scene-blocks"
rng = random.Random(7)


class Digest:
    def __init__(self): self.a, self.b, self.count = 2166136261, 0x9E3779B9, 0
    def mix(self, value):
        bits = 0x7FF8000000000000 if value != value else struct.unpack("<Q", struct.pack("<d", value))[0]
        lo, hi = bits & 0xFFFFFFFF, bits >> 32
        self.a = (((self.a ^ lo) * 16777619 & 0xFFFFFFFF) ^ hi) * 16777619 & 0xFFFFFFFF
        self.b = (((self.b ^ hi) * 2246822519 & 0xFFFFFFFF) ^ lo) * 3266489917 & 0xFFFFFFFF


class Writer:
    """Writes a value and hashes it, where the reader hashes it too."""
    def __init__(self): self.out, self.digest = bytearray(), Digest()
    def tag(self, name): self.out += name.encode()
    def i32(self, value, hashed=True):
        self.out += struct.pack("<i", value)
        if hashed: self.digest.mix(float(value))
    def f64(self, *values):
        for value in values: self.out += struct.pack("<d", value); self.digest.mix(value)
    def str(self, text):
        self.i32(len(text)); units = text.encode("utf-16-le"); self.out += units
        for i in range(0, len(units), 2): self.digest.mix(float(units[i] | units[i + 1] << 8))


def number(): return rng.choice([rng.uniform(-900, 900), 0.0, -0.0, 1e-30, 3.4e38, rng.uniform(-1, 1)])


def blocks(descriptors, obstacle_nodes, bad_node=False):
    w, hashes = Writer(), {}
    def done(name, count): hashes[name] = [count, f"{w.digest.a:08x}{w.digest.b:08x}"]; w.digest = Digest()
    def keys(width, kind):
        n = rng.randint(1, 5); w.i32(kind); w.i32(n, False)
        w.f64(*[float(i * 100) for i in range(n)], *[number() for _ in range(n * width)])
    def channel(present, kind):
        w.i32(present)
        if present: keys(3, kind); w.f64(-3.0, 400.0)
    w.tag("TREE"); tracks = 5; w.i32(tracks, False)
    for i in range(tracks):
        w.f64(float(i), 1.0 + i, float(i % 3)); channel(i % 2, [0, 1, 3][i % 3])
        kind = [0, 2, 3][i % 3]; w.i32(kind)
        if kind == 2: w.digest.mix(1.0); keys(4, 1)
        if kind == 3:
            for axis in range(3):
                n = rng.randint(1, 4); w.i32(axis % 2 * 3); w.i32(n, False)
                for _ in range(4): w.f64(*[number() for _ in range(n)])
        if kind: w.f64(0.0, 13333.0)
        channel(1 - i % 2, 1)
    done("prs", tracks)
    nodes = 9; w.i32(nodes, False)
    for i in range(nodes): w.i32(rng.randint(-1, i - 1)); w.i32(rng.randint(-1, tracks - 1)); w.f64(*[number() for _ in range(15)])
    done("nodes", nodes)
    w.tag("MOVE"); w.i32(13, False)
    for i in range(13): w.i32(nodes if bad_node and i == 12 else rng.randrange(nodes)); w.f64(*[number() for _ in range(24)]); w.i32(rng.randint(-1, descriptors - 1))
    done("roads", 13)
    w.tag("EVNT"); w.i32(4, False)
    for i in range(4):
        w.i32(rng.randrange(nodes)); w.i32(i, False)
        for _ in range(i): w.i32(rng.randrange(nodes)); w.f64(*[number() for _ in range(9)])
        w.i32(2 * i, False)
        for _ in range(2 * i): w.i32(rng.randrange(nodes)); w.f64(*[number() for _ in range(3)])
        w.i32(i % 2); w.f64(60.0); w.i32(1 - i % 2); w.f64(3.2); w.i32(i // 2); w.f64(1500.0); w.f64(-1.0 if i else 0.0)
        w.str(["", "pong01", "점프회오리", "기구"][i]); w.str("님프요정" if i == 3 else ""); w.i32(i - 1); w.f64(-1.0 if i == 0 else 30.5)
    done("events", 4)
    w.tag("WARP"); w.i32(1); w.i32(0); w.f64(1250.0, math.nan, 800.0); done("warp", 1)
    w.tag("TRAP"); w.f64(3000.0, 2000.0, 2000.0, 500.0); w.i32(3, False)
    for i in range(3): w.i32(rng.randrange(nodes)); w.i32(i % 2); w.f64(2.0 + i, *[number() for _ in range(3)])
    done("traps", 3)
    w.tag("LOOK"); w.i32(descriptors, False)
    for i in range(descriptors): w.str("물밟기" if i % 2 else ""); w.str("water"); w.f64(10.0 + i)
    done("looks", descriptors)
    if obstacle_nodes:
        w.tag("BNDS"); w.f64(*[number() for _ in range(16)])
        for _ in range(obstacle_nodes): w.i32(rng.randrange(4)); w.i32(rng.randrange(2)); w.f64(*[number() for _ in range(6)])
    done("bounds", obstacle_nodes)
    return bytes(w.out), hashes


def read(path): return subprocess.run([PROGRAM, path], capture_output=True, text=True)


def main():
    old = pathlib.Path(sys.argv[1]).read_bytes()
    folder = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp())
    descriptors = struct.unpack_from("<i", old, old.index(b"DESC") + 4)[0]
    at = old.index(b"INFO")
    plain = json.loads(read(sys.argv[1]).stdout)
    empty = Digest(); none = [0, f"{empty.a:08x}{empty.b:08x}"]
    assert all(plain[name] == none for name in ("prs", "nodes", "roads", "events", "warp", "traps", "looks", "bounds")), plain
    data, wanted = blocks(descriptors, plain["obstacleNodes"])
    file = folder / "blocks.kns"; file.write_bytes(old[:at] + data + old[at:])
    ran = read(file); assert ran.returncode == 0, ran.stderr
    found = json.loads(ran.stdout)
    for name, value in wanted.items(): assert found[name] == value, (name, found[name], value)
    assert found["triangles"] == plain["triangles"]
    data, _ = blocks(descriptors, plain["obstacleNodes"], bad_node=True)
    file.write_bytes(old[:at] + data + old[at:])
    ran = read(file); assert ran.returncode == 2 and "node of the motion tree" in ran.stderr, ran
    file.unlink()
    print("blocks: every value read back, old file unchanged, a wrong node refused")


if __name__ == "__main__": main()
