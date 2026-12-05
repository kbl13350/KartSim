import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import appearance
from serve import offline_mock_payload


class OfflineIdentityTest(unittest.TestCase):
    def test_replaces_captured_account_nickname_and_display_name_only(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            settings = root / "appearance.json"
            settings.write_text(json.dumps({"character": None, "paint": None, "dye": None,
                                            "driverName": "小蓝", "keyStyle": "current"}), "utf-8")
            (root / "api_account.json").write_text(
                json.dumps({"account": {"username": "offline", "nickname": "offline"}}),
                encoding="utf-8",
            )
            raw = json.dumps({
                "nickname": "offline",
                "displayName": "offline",
                "username": "offline",
                "friends": [{"nickname": "someone-else", "displayName": "someone-else"}],
            }).encode()
            with patch.object(appearance, "SETTINGS", settings):
                result = json.loads(offline_mock_payload("/api/careers", raw, folder))
                self.assertEqual(result["nickname"], "小蓝")
                self.assertEqual(result["displayName"], "小蓝")
                self.assertEqual(result["username"], "offline")
                self.assertEqual(result["friends"][0]["nickname"], "someone-else")
                self.assertEqual(result["friends"][0]["displayName"], "someone-else")


if __name__ == "__main__":
    unittest.main()
