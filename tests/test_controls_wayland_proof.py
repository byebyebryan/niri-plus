"""Regression coverage for missing glyphs in the private Wayland proof."""

import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch


PROOF = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/check-controls-wayland-native"))


class LabelFontTests(unittest.TestCase):
    def probe(self, serialized):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            appearance = root / "appearance.json"
            appearance.write_text(json.dumps({"fonts": {"ui_font": "Test UI", "ui_pt": 12}}))
            env = {"HOME": tmp, "PATH": "/usr/bin"}

            def serialize(command, **kwargs):
                self.assertEqual(kwargs["env"], env)
                self.assertIn("--no-display", command)
                self.assertEqual(command[command.index("--font") + 1], "Test UI 12")
                self.assertEqual(command[command.index("--text") + 1], "路由器")
                Path(command[command.index("--serialize-to") + 1]).write_text(json.dumps(serialized))

            with patch("shutil.which", return_value="/usr/bin/pango-view"), patch("subprocess.run", serialize):
                return PROOF["check_label_font"](root, env, appearance)

    def test_all_characters_have_glyphs(self):
        result = self.probe({"text": "路由器", "output": {"unknown-glyphs": 0}})
        self.assertEqual(result, {"text": "路由器", "requested_font": "Test UI 12", "unknown_glyphs": 0})

    def test_glyph_boxes_or_missing_evidence_cannot_pass(self):
        for layout in (
            {"text": "路由器", "output": {"unknown-glyphs": 3}},
            {"text": "other", "output": {"unknown-glyphs": 0}},
            {"text": "路由器", "output": {"unknown-glyphs": False}},
            {"text": "路由器", "output": {}},
        ):
            with self.subTest(layout=layout), self.assertRaisesRegex(RuntimeError, "Chinese font"):
                self.probe(layout)
