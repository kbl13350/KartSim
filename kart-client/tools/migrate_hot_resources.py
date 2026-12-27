"""Move previously exported player resources out of the base package, with Unity closed.

Run once before opening an existing project. Old originals go under .work/prehot/.
The tracked shader and icon folders move with git. BootFont must stay in Resources.
"""
from __future__ import annotations

import filecmp
import os
from pathlib import Path
import shutil
import tempfile


def migrate(root: Path, content: Path | None = None) -> Path | None:
    assets = root / "Unity/Assets"
    streaming = assets / "StreamingAssets"
    content = content or root / "Content"
    restore, copies = [], []

    def inspect(path):
        if path.is_symlink():
            raise ValueError(f"Refusing a symlink: {path}")

    def collect(source, destination, *, unity=False):
        for path in (source, *source.parents):
            if path == root:
                break
            inspect(path)
        if not source.exists():
            return
        restore.append(source)
        meta = Path(str(source) + ".meta")
        inspect(meta)
        if meta.exists():
            restore.append(meta)
            if unity:
                copies.append((meta, Path(str(destination) + ".meta")))
        paths = sorted(source.rglob("*")) if source.is_dir() else [source]
        for path in paths:
            inspect(path)
            if not path.is_file() or path.name == ".DS_Store" or (not unity and path.suffix == ".meta"):
                continue
            name = path.relative_to(source)
            folder = destination
            if source == streaming / "Game" and path.suffix in {".ogg", ".kpk"} and name != Path("music/interface.kpk"):
                folder = content
            copies.append((path, folder / name))

    collect(streaming / "Game", root / "Game")
    collect(streaming / "webui", root / "Unity/DesktopOnly/webui")
    collect(assets / "GameTouch/Resources", assets / "GameTouch/Art", unity=True)
    collect(assets / "GameFont/Resources/GameFont.otf", assets / "GameFont/Art/GameFont.otf", unity=True)
    if not restore:
        return None

    # Check all files before changing anything. Keep the destination's own importer settings if it already has them.
    for source, dest in copies:
        for path in (dest, *dest.parents):
            if path in (root, content):
                break
            inspect(path)
        if dest.exists() and (not dest.is_file() or (dest.suffix != ".meta" and not filecmp.cmp(source, dest, shallow=False))):
            raise FileExistsError(f"Different exports found, choose which to keep before migrating: {source} and {dest}")
    for source, dest in copies:
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)
    folder = root / ".work/prehot"
    folder.mkdir(parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="resources-", dir=folder))
    for path in restore:
        archived = backup / path.relative_to(root)
        archived.parent.mkdir(parents=True, exist_ok=True)
        path.rename(archived)
    return backup


if __name__ == "__main__":
    location = os.getenv("KARTSIM_CONTENT")
    result = migrate(Path(__file__).resolve().parents[1], Path(location).resolve() if location else None)
    print(f"Old exports kept in {result}" if result else "No legacy resources to move.")
