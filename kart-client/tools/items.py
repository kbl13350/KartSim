"""Writes the item race's tables, read with the web client's own loaders: Content/items/catalog.json and the copy that
comes with the app, Unity/Assets/StreamingAssets/Game/items/catalog.json (Online/ItemCatalog.cs reads it).

    python3 tools/items.py

Per item its names, the states of its item.bml and its behaviour (item-catalog.ts), then the item abilities of karts,
characters, pets and the rest (item-passives.ts) and the slot icons of the special boosters.
"""
from __future__ import annotations

import json

import web_export
from physics_scene import HERE

CONTENT = HERE.parent / "Content" / "items"
BUNDLED = HERE.parent / "Unity" / "Assets" / "StreamingAssets" / "Game" / "items"


def main():
    catalog = json.loads(web_export.export("items.js", {}, "items"))
    missing = catalog.pop("missing")
    text = json.dumps(catalog, ensure_ascii=False, separators=(",", ":"))
    for folder in (CONTENT, BUNDLED):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "catalog.json").write_text(text, "utf-8")
    abilities = sum(len(rows) for rows in catalog["passives"].values())
    print(f"{len(catalog['items'])} items, {abilities} rows of abilities, {len(catalog['animals'])} special boosters: {len(text.encode()) / 1e3:.0f} kB")
    if missing:
        print(f"NOT in the local game packs and left out: {', '.join(missing)} (get the packs of the newest client update, then run this again)")


if __name__ == "__main__":
    main()
