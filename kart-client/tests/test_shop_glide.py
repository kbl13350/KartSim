"""Run python3 tests/test_shop_glide.py using Unity's bundled compiler and Mono."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CLIENT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLIENT / "tools"))
from build_hot import EDITOR, editor


def scripting():
    try:
        unity = editor(None)
    except FileNotFoundError:
        # Mobile builds on macOS can keep the editor in the build cache.
        if os.environ.get("UNITY") or sys.platform != "darwin":
            raise
        cache = Path.home() / "Library/Caches"
        unity = next(cache.glob(f"KartSim-hot.*/{EDITOR}/Unity.app/Contents/MacOS/Unity"), None)
        if unity is None:
            raise
    for path in (unity.parent.parent / "Resources/Scripting", unity.parent / "Data",
                 unity.parent / "Data/Resources/Scripting"):
        if (path / "DotNetSdk").is_dir() and (path / "MonoBleedingEdge").is_dir():
            return path
    raise FileNotFoundError(f"Set UNITY to a Unity 6 editor executable. Tried {unity}")


class ShopGlide(unittest.TestCase):
    def test_glide(self):
        tools = scripting()
        sdk, mono = tools / "DotNetSdk", tools / "MonoBleedingEdge"
        compiler = next((sdk / "sdk").glob("*/Roslyn/bincore/csc.dll"))
        ext = ".exe" if os.name == "nt" else ""
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "ShopGlideCheck.exe"
            subprocess.run([sdk / ("dotnet" + ext), "exec", compiler, "-nologo", "-noconfig",
                            "-nostdlib+", "-target:exe", f"-out:{exe}",
                            f"-r:{mono / 'lib/mono/4.5/mscorlib.dll'}",
                            CLIENT / "Unity/Assets/Scripts/Online/ShopGlide.cs",
                            Path(__file__).resolve().with_name("ShopGlideCheck.cs")],
                           cwd=folder, check=True)
            subprocess.run([mono / ("bin/mono" + ext), exe], cwd=folder, check=True)


if __name__ == "__main__":
    unittest.main()
