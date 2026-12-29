"""Exercise the C# download paths with scripted Unity requests, without launching the editor."""
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from test_update_runtime import PROJECT, scripting


class DownloadAlias(unittest.TestCase):
    def test_game_and_base(self):
        tools = scripting()
        mono, sdk = tools / "MonoBleedingEdge", tools / "DotNetSdk"
        compiler = next((sdk / "sdk").glob("*/Roslyn/bincore/csc.dll"))
        ext = ".exe" if os.name == "nt" else ""
        assets = PROJECT / "Assets"
        base = (assets / "Base/Files.cs").read_text()
        game = (assets / "Scripts/Content.cs").read_text()
        # Keep the real request, validation and move code. Leave out the race
        # model reader and replace Unity's frame scheduler with completed tasks.
        methods = game[game.index("        static bool Names("):game.index("        static void MakeRoom(")]
        code = base + "\nnamespace KartClient { public static partial class Content {\n" + methods + "\n}}"
        code = re.sub(r"Awaitable\.(NextFrame|BackgroundThread|MainThread)Async\(\)", "Task.CompletedTask", code)
        code = code.replace("async Awaitable", "async Task")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "Download.cs"
            source.write_text("using System.Security.Cryptography;\n" + code)
            exe = root / "Download.exe"
            refs = ["mscorlib", "System", "System.Core", "System.IO.Compression", "System.IO.Compression.FileSystem", "Facades/netstandard"]
            libs = [mono / "lib/mono/4.5" / (name + ".dll") for name in refs]
            json = next((PROJECT / "Library/PackageCache").glob("com.unity.nuget.newtonsoft-json@*/Runtime/Newtonsoft.Json.dll"))
            libs.append(Path(shutil.copyfile(json, root / json.name)))
            subprocess.run([sdk / ("dotnet" + ext), "exec", compiler, "-nologo", "-nostdlib+", "-noconfig",
                            "-target:exe", "-nowarn:0649", "-define:DEVELOPMENT_BUILD", f"-out:{exe}",
                            *(f"-r:{dll}" for dll in libs), source, assets / "Base/Release.cs",
                            Path(__file__).with_name("DownloadAliasCheck.cs").resolve()], cwd=root, check=True)
            subprocess.run([mono / ("bin/mono" + ext), exe], cwd=root, check=True,
                           env=dict(os.environ, KARTSIM_CONTENT=""))


if __name__ == "__main__":
    unittest.main()
