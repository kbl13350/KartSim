import unittest
from types import SimpleNamespace

import panel


class PanelSectionErrorTest(unittest.TestCase):
    def test_section_error_keeps_node_cause(self):
        error = panel.section_read_error(SimpleNamespace(
            stderr="Error: 赛道包含 rail descriptor，但资源库缺少权威 rail.bml。\n",
            stdout="",
        ))
        self.assertIn("rail.bml", str(error))


if __name__ == "__main__":
    unittest.main()
