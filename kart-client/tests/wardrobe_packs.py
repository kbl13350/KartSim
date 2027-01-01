"""Check a completed wardrobe export against the account catalogue and both rider poses."""
import hashlib
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from content import listing  # noqa: E402
from export import CONTENT, OUT, document  # noqa: E402
from physics_scene import ROOT  # noqa: E402


class WardrobePacks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = listing()
        server = ROOT / "server-go/internal/data/economy/catalog.json"
        cls.items = json.loads(server.read_text("utf-8"))["items"]
        catalog = json.loads((OUT / "catalog.json").read_text("utf-8"))
        cls.packs = {kind: {item["id"]: item for item in catalog[kind]} for kind in ("riders", "wear")}

    def pack(self, folder, name):
        path = CONTENT / folder / (name + ".kpk")
        data = path.read_bytes()
        entry = self.packs[folder][name]
        self.assertEqual(entry["bytes"], len(data))
        self.assertEqual(entry["hash"], hashlib.sha256(data).hexdigest()[:32])
        body = document(path)
        self.assertEqual(body["id"], name)
        return body

    def motions(self, figure):
        for part in ("objects", "bones", "faces"):
            self.assertTrue(figure[part], part)
        return {clip["name"] for clip in figure["clips"]}

    def test_outfits(self):
        pairs = {(row["uniform"], row["character"]) for row in self.rows["uniforms"]}
        self.assertEqual({u for u, _ in pairs}, {r["itemId"] for r in self.items if r["category"] == 18})
        for uniform, character in sorted(pairs):
            for pose in (0, 1):
                name = f"uniform-{uniform}-{character}-{pose}"
                with self.subTest(pack=name):
                    rider = self.pack("riders", name)["rider"]
                    self.assertEqual(rider["pose"], pose)
                    self.assertTrue({"f00", "f10" if pose else "f40"} <= self.motions(rider))
                    if not pose:
                        self.assertEqual({clip["name"] for clip in rider["roomClips"]},
                                         {f"f{i:02d}" for i in (*range(8), 20, 21)})

    def test_ordinary_pets(self):
        pets = {r["itemId"] for r in self.rows["equipment"] if r["kind"] == "pet"}
        self.assertEqual(pets, {r["itemId"] for r in self.items if r["category"] == 21})
        for pet in sorted(pets):
            with self.subTest(pet=pet):
                wear = self.pack("wear", f"pet-{pet}")["wear"]
                self.assertEqual(wear["slot"], 21)
                self.assertIn("8", self.motions(wear["waiting"]["figure"]))
                self.assertEqual({"40"}, self.motions(wear["flying"]["figure"]))


if __name__ == "__main__":
    unittest.main()
