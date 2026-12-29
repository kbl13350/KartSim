"""Run the game's draw workflow against scripted server replies in Unity's Mono."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_update_runtime import PROJECT, scripting


class Gacha(unittest.TestCase):
    def test_draws(self):
        tools = scripting()
        mono, sdk = tools / "MonoBleedingEdge", tools / "DotNetSdk"
        compiler = next((sdk / "sdk").glob("*/Roslyn/bincore/csc.dll"))
        ext = ".exe" if os.name == "nt" else ""
        online = PROJECT / "Assets/Scripts/Online"
        # Keep the actual controller, view contract and DTOs. Replace Unity's
        # scheduler with Tasks so the fixture can hold a draw in flight.
        play = (online / "LotteryPlay.cs").read_text()
        source = (play[:play.index("    sealed class HuntPlay")] +
                  play[play.index("    sealed class GachaPlay"):play.index("    sealed class BingoPlay")] + "}\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            controller = root / "GachaPlay.cs"
            controller.write_text("using System.Threading.Tasks;\n" + source.replace("Awaitable", "Task"))
            refs = ["mscorlib", "System", "System.Core", "Facades/netstandard"]
            libs = [mono / "lib/mono/4.5" / (name + ".dll") for name in refs]
            json = next((PROJECT / "Library/PackageCache").glob("com.unity.nuget.newtonsoft-json@*/Runtime/Newtonsoft.Json.dll"))
            libs.append(Path(shutil.copyfile(json, root / json.name)))
            exe = root / "GachaCheck.exe"
            subprocess.run([sdk / ("dotnet" + ext), "exec", compiler, "-nologo", "-noconfig", "-nostdlib+",
                            "-target:exe", "-nowarn:0649", f"-out:{exe}", *(f"-r:{dll}" for dll in libs),
                            controller, online / "LotteryBook.cs", Path(__file__).with_name("GachaCheck.cs").resolve()],
                           cwd=root, check=True)
            subprocess.run([mono / ("bin/mono" + ext), exe], cwd=root, check=True)


if __name__ == "__main__":
    unittest.main()
