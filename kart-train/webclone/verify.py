#!/usr/bin/env python3
"""Verify every mirrored pack against the manifest sha256."""
from __future__ import annotations

import hashlib
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.abspath(__file__))
MANIFEST = os.path.join(ROOT, "probe2", "___p3553_resources.json")
TARGET = os.path.join(ROOT, "site", "p3553")


def sha256_file(p: str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check(f):
    dest = os.path.join(TARGET, f["name"])
    if not os.path.exists(dest):
        return f["name"], "missing", f["size"], 0
    size = os.path.getsize(dest)
    if size != f["size"]:
        return f["name"], "size", f["size"], size
    if sha256_file(dest) != f["sha256"]:
        return f["name"], "hash", f["size"], size
    return f["name"], "ok", f["size"], size


def main():
    files = json.load(open(MANIFEST, encoding="utf-8"))["files"]
    stats = {"ok": 0, "missing": 0, "size": 0, "hash": 0}
    bad = []
    total = 0
    with ThreadPoolExecutor(max_workers=8) as ex:
        for name, status, want, got in ex.map(check, files):
            stats[status] += 1
            if status == "ok":
                total += want
            else:
                bad.append((name, status, want, got))
    print(f"verified : {stats['ok']}/{len(files)} files, {total / 1073741824:.2f} GB")
    print(f"missing  : {stats['missing']}   size-mismatch: {stats['size']}   hash-mismatch: {stats['hash']}")
    for b in bad[:20]:
        print("  !", b)
    if not bad:
        print("ALL MATCH: mirror is byte-identical to the published manifest")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
