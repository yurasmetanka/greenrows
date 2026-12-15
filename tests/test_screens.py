#!/usr/bin/env python3
"""The README pictures (docs/screens/*.svg) are what docs/screens/render.py draws now: from the generated page
and from greenrows.sh's real status output on the fake unit. Redraw with `python3 docs/screens/render.py`.

    python3 -m unittest discover -s tests -p test_screens.py
"""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("render", ROOT / "docs/screens/render.py")
render = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(render)


class Screens(unittest.TestCase):
    def test_checked_in_pictures_are_up_to_date(self):
        for name, svg in render.pictures().items():
            with self.subTest(picture=name):
                self.assertEqual((ROOT / "docs/screens" / name).read_text(), svg,
                                 f"{name} is stale: python3 docs/screens/render.py")

    def test_every_page_row_is_in_the_sketch(self):
        page = (ROOT / "tests/expected_page.esd").read_text()
        svg = (ROOT / "docs/screens/page.svg").read_text()
        rows = render.labels(page)
        self.assertGreater(len(rows), 5)
        for lb in rows:
            self.assertIn(f">{render.escape(lb)}</text>", svg)
        self.assertIn("not a photo", svg)


if __name__ == "__main__":
    unittest.main()
