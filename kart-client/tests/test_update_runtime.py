"""Run the real update parser and journal in Unity's Mono on signed publisher output.

    python3 tests/test_update_runtime.py
    UNITY=/path/to/Unity python3 tests/test_update_runtime.py

Uses temporary game data, key and storage. No Unity project or installed game's files are modified.
"""
import base64
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from xml.sax.saxutils import escape
import zipfile

from test_update import UpdateFixture, update
from build_hot import editor

CLIENT = Path(__file__).resolve().parent.parent
PROJECT = CLIENT / "Unity"


def scripting():
    unity = editor(None)
    choices = [unity.parent.parent / "Resources/Scripting", unity.parent / "Data", unity.parent / "Data/Resources/Scripting"]
    for directory in choices:
        if (directory / "DotNetSdk").is_dir() and (directory / "MonoBleedingEdge").is_dir():
            return directory
    raise FileNotFoundError(f"Set UNITY to a Unity 6 editor executable. Tried {unity}")


def compile_and_run(folder, public):
    tools = scripting()
    mono = tools / "MonoBleedingEdge"
    sdk = tools / "DotNetSdk"
    ext = ".exe" if os.name == "nt" else ""
    compiler = next((sdk / "sdk").glob("*/Roslyn/bincore/csc.dll"))
    source = PROJECT / "Assets/Base"
    test = Path(__file__).with_name("UpdateRuntimeCheck.cs").resolve()
    exe = folder / "UpdateRuntimeCheck.exe"
    refs = ["mscorlib", "System", "System.Core", "System.IO.Compression", "System.IO.Compression.FileSystem", "Facades/netstandard"]
    libraries = [mono / "lib/mono/4.5" / (name + ".dll") for name in refs]
    newtonsoft = next((PROJECT / "Library/PackageCache").glob("com.unity.nuget.newtonsoft-json@*/Runtime/Newtonsoft.Json.dll"), None)
    if not newtonsoft:
        raise FileNotFoundError("Import the Unity project first so its Newtonsoft.Json package is available.")
    libraries.append(Path(shutil.copyfile(newtonsoft, folder / newtonsoft.name)))
    subprocess.run([sdk / ("dotnet" + ext), "exec", compiler, "-nologo", "-nostdlib+", "-noconfig", "-target:exe",
                    "-nowarn:0649", f"-out:{exe}", *(f"-r:{dll}" for dll in libraries),
                    test, source / "Release.cs", source / "Journal.cs", public], cwd=folder, check=True)
    runner = [mono / ("bin/mono" + ext)]
    if sys.platform == "darwin":
        # Unity bundles its zlib bridge in Contents/Frameworks, outside Mono's default lookup path.
        config = (mono / "etc/mono/config").read_text()
        library = tools.parent.parent / "Frameworks/libMonoPosixHelper.dylib"
        (folder / "mono.config").write_text(config.replace("libMonoPosixHelper.dylib", escape(str(library))))
        runner.extend(["--config", "mono.config"])
    subprocess.run([*runner, exe], cwd=folder, check=True)


class Runtime(UpdateFixture):
    def test_runtime(self):
        for serial in (101, 102, 103):
            self.write_dlls(serial)
            doc = self.publish(serial)
            shutil.copyfile(self.out / "latest", self.root / str(serial))

        def sign(name, doc):
            body = update.encode(doc)
            signature = update.private_key(self.key).sign(body, update.padding.PKCS1v15(), update.hashes.SHA256())
            (self.root / name).write_bytes(update.PREFIX + base64.b64encode(signature) + b"\n" + body)

        sign("conflict", dict(doc, notes="different release"))
        sign("higher", dict(doc, serial=104, base=2147483647))
        sign("duplicate", dict(doc, files=doc["files"] + [doc["files"][0]]))
        sign("bad-file", dict(doc, files=doc["files"] + [dict(doc["files"][0], name="../outside")]))
        for i, bad in enumerate(("../outside", "/file", "..\\outside", "C:/outside", "ui/../../outside")):
            with zipfile.ZipFile(self.root / f"bad-{i}.zip", "w") as archive:
                archive.writestr(bad, b"unsafe")
        compile_and_run(self.root, self.client / update.KEY_CS)


if __name__ == "__main__":
    unittest.main()
