"""Run the desktop inventory filter on the shop catalog with Unity's Mono."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_shop_glide import CLIENT, scripting


class Inventory(unittest.TestCase):
    def test_catalog_and_name_paint(self):
        catalog = CLIENT.parent / "server-go/internal/data/economy/catalog.json"
        items = json.loads(catalog.read_text(encoding="utf-8"))["items"]
        online = CLIENT / "Unity/Assets/Scripts/Online"
        # Compile the actual selection and preview predicates without the Unity canvas.
        page = (online / "DesktopThings.cs").read_text(encoding="utf-8")
        filters = page[page.index("        bool Worn("):page.index("        int Sheets(")]
        fixture = Path(__file__).with_name("InventoryCheck.cs").read_text(encoding="utf-8")
        tools = scripting()
        sdk, mono = tools / "DotNetSdk", tools / "MonoBleedingEdge"
        compiler = next((sdk / "sdk").glob("*/Roslyn/bincore/csc.dll"))
        ext = ".exe" if os.name == "nt" else ""
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "InventoryCheck.cs"
            source.write_text(fixture.replace("// DesktopThings filters", filters), encoding="utf-8")
            exe = source.with_suffix(".exe")
            refs = [mono / "lib/mono/4.5" / (name + ".dll") for name in ("mscorlib", "System", "System.Core")]
            subprocess.run([sdk / ("dotnet" + ext), "exec", compiler, "-nologo", "-noconfig",
                            "-nostdlib+", "-target:exe", f"-out:{exe}", *(f"-r:{dll}" for dll in refs),
                            online / "InventoryTabs.cs", source], cwd=folder, check=True)
            rows = "".join(f"{item['category']} {item['itemId']}\n" for item in items)
            subprocess.run([mono / ("bin/mono" + ext), exe], input=rows, text=True, cwd=folder, check=True)


if __name__ == "__main__":
    unittest.main()
