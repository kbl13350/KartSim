"""Exercise rider model selection, independent pet slots and KSV roundtrips with Unity's Mono."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from xml.sax.saxutils import escape

from test_shop_glide import CLIENT, scripting


class AppearanceTest(unittest.TestCase):
    def test_equipment(self):
        scripts = CLIENT / "Unity/Assets/Scripts"

        def section(path, start, end):
            text = (scripts / path).read_text(encoding="utf-8")
            a = text.index(start)
            return text[a:text.index(end, a)]

        # Use the actual game predicates with a small fake catalogue and no render loop.
        source = Path(__file__).with_name("AppearanceCheck.cs").read_text(encoding="utf-8")
        source = source.replace("// Outfit", section("Pages.cs", "public readonly struct Outfit", "\n}"))
        source = source.replace("// Runtime slots", section(
            "Online/RiderWear.cs", "internal const int GoggleSlot", "static readonly List<RiderWear>"))
        source = source.replace("// Runtime comparison", section(
            "Online/RiderWear.cs", "internal static bool Same(", "/// <summary>Fetches"))
        source = source.replace("// Rider lookup", section(
            "Content.cs", "public static PackEntry Linked(", "/// <summary>fx, sounds").replace(
                "Awaitable<PackData>", "Task<PackData>"))
        source = source.replace("// Rider index", section(
            "Content.cs", "riders = read.riders.", "wear = (read.wear"))
        source = source.replace("// Uniform preview", section(
            "OnlinePages.cs", "private protected Outfit PreviewUniform", "void ShowItem("))

        tools = scripting()
        sdk, mono = tools / "DotNetSdk", tools / "MonoBleedingEdge"
        compiler = next((sdk / "sdk").glob("*/Roslyn/bincore/csc.dll"))
        ext = ".exe" if os.name == "nt" else ""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = root / "AppearanceCheck.cs"
            fixture.write_text(source, encoding="utf-8")
            exe = fixture.with_suffix(".exe")
            refs = [mono / "lib/mono/4.5" / (name + ".dll")
                    for name in ("mscorlib", "System", "System.Core", "Facades/netstandard")]
            json = next((CLIENT / "Unity/Library/PackageCache").glob("com.unity.nuget.newtonsoft-json@*/Runtime/Newtonsoft.Json.dll"))
            engine = tools / "Managed/UnityEngine"
            refs.extend([shutil.copyfile(json, root / json.name), engine / "UnityEngine.CoreModule.dll"])
            subprocess.run([sdk / ("dotnet" + ext), "exec", compiler, "-nologo", "-noconfig",
                            "-nostdlib+", "-target:exe", f"-out:{exe}", *(f"-r:{dll}" for dll in refs),
                            scripts / "Online/Ksv.cs", scripts / "Online/RiderMotion.cs",
                            scripts / "LanguageTable.cs", fixture],
                           cwd=root, check=True)
            env = dict(os.environ, MONO_PATH=str(engine))
            # The bundled DeflateStream uses Unity's shared native compression helper on macOS.
            helper = tools.parent.parent / "Frameworks/libMonoPosixHelper.dylib"
            options = []
            if helper.is_file():
                config = (mono / "etc/mono/config").read_text()
                (root / "mono.config").write_text(config.replace(helper.name, escape(str(helper))))
                options = ["--config", root / "mono.config"]
            subprocess.run([mono / ("bin/mono" + ext), *options, exe, CLIENT / "tools/languages.json"],
                           cwd=root, check=True, env=env)


if __name__ == "__main__":
    unittest.main()
