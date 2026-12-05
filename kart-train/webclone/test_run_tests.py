"""Keep every discovered test file registered in the project test runner."""
import re
import unittest
from pathlib import Path

import run_tests


class TestManifestTest(unittest.TestCase):
    def test_all_test_files_are_registered(self):
        excluded = {"node_modules", "KartSim-src", "site", ".venv", "local-worker", "pack", "state"}
        discovered = set()
        for path in run_tests.HERE.rglob("*"):
            if not path.is_file() or excluded.intersection(path.relative_to(run_tests.HERE).parts):
                continue
            if (re.fullmatch(r"test_.*\.py", path.name)
                    or re.fullmatch(r"test[-_].*\.(?:cjs|mjs)", path.name)):
                discovered.add(path.relative_to(run_tests.HERE).as_posix())

        registered = set()
        for group in run_tests.TEST_GROUPS:
            cwd = Path(group["cwd"])
            for command in group["commands"]:
                if command[:2] == ["-m", "unittest"]:
                    registered.update(
                        (cwd / f"{name}.py").resolve().relative_to(run_tests.HERE).as_posix()
                        for name in command[2:]
                    )
                elif command[0] == "node":
                    registered.add((cwd / command[1]).resolve()
                                   .relative_to(run_tests.HERE).as_posix())

        self.assertEqual(discovered - registered, set(),
                         f"未登记的测试：{sorted(discovered - registered)}")


if __name__ == "__main__":
    unittest.main()
