"""Check the exported EN/KO dictionary against the client's authored game data.

    python3 tools/audit_data_languages.py [Game/languages.json] [--report coverage.json]

A repository without downloaded assets can still check server data. Use
--full after exporting Game, Content and both interfaces to require those too.
No source archives, network, player profiles or Unity process are needed.
"""
from __future__ import annotations

import argparse
import collections
import gzip
import json
from pathlib import Path
import re
import struct

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT.parent / "server-go" / "internal"
HAN = re.compile(r"[\u3400-\u9fff]")
FORMAT = re.compile(r"%(?:[-+0-9.]*[dsf]|%)|\{\d+\}|\[:[^\]]+\]")
COLORS = re.compile(r"\[(?:color:[^\]]+|/color)\]")
# These fields are sort weights, calculation notes or tool provenance.
METADATA = {"Game/social.json": {"order"}, "server/economy/catalog.json": {"generatedFrom"},
            "server/economy/kart-tanks.json": {"formula"}}


def read_data(path):
    if path.suffix != ".kpk":
        return json.loads(path.read_text(encoding="utf-8"))
    # KPK1 header length excludes the binary texture/recording payload.
    with gzip.open(path, "rb") as stream:
        magic, size = struct.unpack("<4sI", stream.read(8))
        if magic != b"KPK1":
            raise ValueError(f"Unexpected pack format in {path}")
        return json.loads(stream.read(size))


def source_strings(value, file, field=""):
    if field in METADATA.get(file, ()) or file == "server/economy/vehicle-details.json" and field.startswith("vehicles.sources."):
        return
    if isinstance(value, dict):
        for key, child in value.items():
            yield from source_strings(child, file, f"{field}.{key}" if field else key)
    elif isinstance(value, list):
        for child in value:
            yield from source_strings(child, file, field)
    elif isinstance(value, str) and HAN.search(value):
        # Chapters and some desktop dialogs are JSON inside a string.
        if value.startswith(("[", "{")):
            try:
                nested = json.loads(value)
            except json.JSONDecodeError:
                pass
            else:
                yield from source_strings(nested, file, field)
                return
        yield value


def resources(full=False):
    locations = [
        ("Game", ROOT / "Game", "**/*.json", "catalog.json"),
        ("Content", ROOT / "Content", "**/*.json", "items/catalog.json"),
        ("Content/solo", ROOT / "Content/solo", "*.kpk", "chapters.kpk"),
        ("touch", ROOT / "Unity/Assets/GameTouch/Art", "**/*.json", "race/race.json"),
        ("webui", ROOT / "Unity/DesktopOnly/webui", "**/*.json", "webui.json"),
        ("server", SERVER / "data", "**/*.json", "economy/catalog.json"),
    ]
    for title, folder, glob, required in locations:
        if full and not (folder / required).is_file():
            raise FileNotFoundError(folder / required)
        for path in sorted(folder.glob(glob)):
            name = title + "/" + path.relative_to(folder).as_posix()
            if name == "Game/languages.json" or path.name == "failed.json":
                continue
            if path.suffix == ".kpk" and path.name.startswith(("cast-", "lines-")):
                continue  # image frames and AI trajectories
            yield name, set(source_strings(read_data(path), name))


def issues(source, pair):
    if not isinstance(pair, list) or len(pair) != 2:
        return "missing"
    for language, text in zip(("en", "ko"), pair):
        if not isinstance(text, str) or not text.strip() or HAN.search(text):
            return language + " untranslated"
        if collections.Counter(FORMAT.findall(text)) != collections.Counter(FORMAT.findall(source)):
            return language + " formatting"
        # The original English and Korean resources highlight different words.
        depth = 0
        for tag in COLORS.findall(text):
            depth += -1 if tag == "[/color]" else 1
            if depth < 0:
                return language + " invalid color span"
        if depth:
            return language + " unclosed color span"
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", nargs="?", type=Path, default=ROOT / "Game/languages.json")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    labels = read_data(args.catalog)
    report, unique, missing = {}, set(), set()
    for name, sources in resources(args.full):
        bad = {s: problem for s in sorted(sources) if (problem := issues(s, labels.get(s)))}
        report[name] = {"total": len(sources), "unresolved": bad}
        unique.update(sources)
        missing.update(bad)
        if sources:
            print(f"{name}: {len(sources) - len(bad)}/{len(sources)}")
        for text, problem in list(bad.items())[:3]:
            print(f"  {problem}: {text[:90]!r}")
    if args.report:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(unique) - len(missing)}/{len(unique)} unique game labels, {len(missing)} unresolved")
    if not unique or missing:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
