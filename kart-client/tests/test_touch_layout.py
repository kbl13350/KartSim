"""Exercise the actual touch layout math and saved data using Unity's Mono."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_shop_glide import CLIENT, scripting


class TouchLayoutTest(unittest.TestCase):
    def test_layout(self):
        tools = scripting()
        sdk, mono = tools / "DotNetSdk", tools / "MonoBleedingEdge"
        compiler = next((sdk / "sdk").glob("*/Roslyn/bincore/csc.dll"))
        ext = ".exe" if os.name == "nt" else ""
        project = CLIENT / "Unity"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / "TouchLayoutCheck.exe"
            refs = [mono / "lib/mono/4.5" / (name + ".dll")
                    for name in ("mscorlib", "System", "System.Core", "Facades/netstandard")]
            json = next((project / "Library/PackageCache").glob("com.unity.nuget.newtonsoft-json@*/Runtime/Newtonsoft.Json.dll"))
            engine = tools / "Managed/UnityEngine"
            refs.extend([shutil.copyfile(json, root / json.name), engine / "UnityEngine.CoreModule.dll"])
            subprocess.run([sdk / ("dotnet" + ext), "exec", compiler, "-nologo", "-noconfig",
                            "-nostdlib+", "-target:exe", f"-out:{exe}", *(f"-r:{dll}" for dll in refs),
                            project / "Assets/Scripts/TouchLayout.cs",
                            Path(__file__).resolve().with_name("TouchLayoutCheck.cs")],
                           cwd=root, check=True)
            subprocess.run([mono / ("bin/mono" + ext), exe], cwd=root, check=True,
                           env=dict(os.environ, MONO_PATH=str(engine)))


if __name__ == "__main__":
    unittest.main()
