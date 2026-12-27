"""Check the old export migration and, after a Unity import, the real KPK reader."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

CLIENT = Path(__file__).resolve().parents[1]
ASSETS = CLIENT / "Unity/Assets"
sys.path.insert(0, str(CLIENT / "tests"))
sys.path.insert(0, str(CLIENT / "tools"))
from migrate_hot_resources import migrate  # noqa: E402


class Migration(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.assets = self.root / "Unity/Assets"

    def write(self, path, text):
        path = self.assets / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def test_migrate_once(self):
        self.write("StreamingAssets/Game/catalog.json", "index")
        self.write("StreamingAssets/Game/catalog.json.meta", "unity")
        self.write("StreamingAssets/Game/music/interface.kpk", "interface")
        self.write("StreamingAssets/Game/music/theme.ogg", "song")
        self.write("StreamingAssets/Game/tracks/a.kpk", "pack")
        self.write("StreamingAssets/webui/ui/hero.png", "desktop")
        self.write("GameTouch/Resources/race/a.png", "race")
        self.write("GameTouch/Resources/race/a.png.meta", "settings")
        self.write("GameTouch/Resources.meta", "folder")
        self.write("GameFont/Resources/GameFont.otf", "full")
        self.write("GameFont/Resources/GameFont.otf.meta", "font settings")
        boot = self.write("GameFont/Resources/BootFont.otf", "boot")
        content = self.root / "custom"
        backup = migrate(self.root, content)
        self.assertEqual((self.root / "Game/catalog.json").read_text(), "index")
        self.assertFalse((self.root / "Game/catalog.json.meta").exists())
        self.assertEqual((self.root / "Game/music/interface.kpk").read_text(), "interface")
        self.assertEqual((content / "music/theme.ogg").read_text(), "song")
        self.assertEqual((content / "tracks/a.kpk").read_text(), "pack")
        self.assertEqual((self.root / "Unity/DesktopOnly/webui/ui/hero.png").read_text(), "desktop")
        self.assertEqual((self.assets / "GameTouch/Art/race/a.png.meta").read_text(), "settings")
        self.assertEqual((self.assets / "GameTouch/Art.meta").read_text(), "folder")
        self.assertEqual((self.assets / "GameFont/Art/GameFont.otf").read_text(), "full")
        self.assertEqual((self.assets / "GameFont/Art/GameFont.otf.meta").read_text(), "font settings")
        self.assertEqual(boot.read_text(), "boot")
        self.assertFalse((self.assets / "StreamingAssets/Game").exists())
        self.assertTrue((backup / "Unity/Assets/StreamingAssets/Game/catalog.json.meta").exists())
        self.assertIsNone(migrate(self.root, content))

    def test_conflicting_exports_are_untouched(self):
        old = self.write("StreamingAssets/Game/catalog.json", "old")
        self.write("StreamingAssets/Game/cards.pak", "cards")
        new = self.root / "Game/catalog.json"
        new.parent.mkdir()
        new.write_text("new")
        with self.assertRaises(FileExistsError):
            migrate(self.root)
        self.assertEqual(old.read_text(), "old")
        self.assertEqual(new.read_text(), "new")
        self.assertFalse((self.root / "Game/cards.pak").exists())

    def test_source_symlinks_are_untouched(self):
        original = self.write("unrelated", "leave in place")
        linked = self.assets / "StreamingAssets/Game/catalog.json"
        linked.parent.mkdir(parents=True)
        try:
            linked.symlink_to(original)
        except OSError:
            self.skipTest("No symlinks on this filesystem")
        with self.assertRaises(ValueError):
            migrate(self.root)
        self.assertTrue(linked.is_symlink())
        self.assertFalse((self.root / "Game").exists())

    def test_no_boot_hooks_or_direct_reads(self):
        for path in (ASSETS / "Scripts").rglob("*.cs"):
            self.assertNotRegex(path.read_text(), r"\[RuntimeInitializeOnLoadMethod|\bResources\.Load|Application\.streamingAssetsPath|\.bundled\b", str(path))


class PackReader(unittest.TestCase):
    def test_pack_documents(self):
        library = CLIENT / "Unity/Library"
        game = Path(os.getenv("KART_GAME_DLL") or library / "ScriptAssemblies/Kart.Game.dll").resolve()
        if not game.exists():
            self.skipTest("Import the Unity project first for the compiled game code.")
        from test_update_runtime import scripting
        sdk = scripting() / "DotNetSdk"
        compiler = next((sdk / "sdk").glob("*/Roslyn/bincore/csc.dll"))
        runtime = next((sdk / "shared/Microsoft.NETCore.App").glob("*"))
        major = re.match(r"\d+", runtime.name)[0]
        dotnet = sdk / ("dotnet.exe" if os.name == "nt" else "dotnet")
        newtonsoft = next((library / "PackageCache").glob("com.unity.nuget.newtonsoft-json@*/Runtime/AOT/Newtonsoft.Json.dll"))
        source = Path(__file__).with_name("PackReadCheck.cs").resolve()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            # An isolated player build may leave the editor assembly stale. Reuse its references, never its output paths.
            scripts = sorted((ASSETS / "Scripts").rglob("*.cs"))
            if not os.getenv("KART_GAME_DLL") and any(p.stat().st_mtime > game.stat().st_mtime for p in scripts):
                responses = list((library / "Bee/artifacts").glob("*E.dag/Kart.Game.rsp"))
                if not responses:
                    self.skipTest("Reimport the project or set KART_GAME_DLL to a current Kart.Game.dll.")
                editor = max(responses, key=lambda file: file.stat().st_mtime)
                switches = [line for line in editor.read_text("utf-8-sig").splitlines() if line.startswith(("-define:", "-langversion:", '-r:"'))]
                response = root / "game.rsp"
                response.write_text("\n".join(switches + [f'"{file}"' for file in scripts]))
                game = root / "Kart.Game.dll"
                subprocess.run([dotnet, "exec", compiler, "-nologo", "-noconfig", "-target:library", "-unsafe+", "-warn:0",
                                "-out:" + str(game), "@" + str(response)], cwd=CLIENT / "Unity", check=True)
            else:
                game = Path(shutil.copyfile(game, root / game.name))
            libs = [runtime / name for name in ["System.Private.CoreLib.dll", "System.Runtime.dll", "System.Console.dll",
                                                "System.IO.Compression.dll", "netstandard.dll"]]
            libs.extend([game, Path(shutil.copyfile(newtonsoft, root / newtonsoft.name))])
            exe = root / "Check.dll"
            subprocess.run([dotnet, "exec", compiler, "-nologo", "-noconfig", "-target:exe", "-out:" + str(exe),
                            *("-r:" + str(dll) for dll in libs), source], cwd=root, check=True)
            config = '{"runtimeOptions":{"framework":{"name":"Microsoft.NETCore.App","version":"%s.0.0"}}}' % major
            (root / "Check.runtimeconfig.json").write_text(config)
            content = Path(os.getenv("KARTSIM_CONTENT") or CLIENT / "Content").resolve()
            subprocess.run([dotnet, exe, content, CLIENT / "Game"], cwd=root, check=True)


if __name__ == "__main__":
    unittest.main()
