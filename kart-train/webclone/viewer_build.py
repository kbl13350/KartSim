"""Build the browser bundles for the map viewer and race player."""
from __future__ import annotations

import subprocess

import config


def build(resources, cache, node):
    client = config.CLIENT
    if not (client / "node_modules/esbuild").is_dir():
        client = resources / "webclone/KartSim-src/client"
    if not (client / "node_modules/esbuild").is_dir():
        raise ValueError("请先运行 setup.bat 安装客户端和依赖")
    for name, destination in (("map-viewer", "maps"), ("race-viewer", "race")):
        subprocess.run([node, str(config.WEBCLONE / name / "build.mjs"), str(client),
                        str(cache / destination / "viewer.js")], check=True, cwd=config.ROOT)
