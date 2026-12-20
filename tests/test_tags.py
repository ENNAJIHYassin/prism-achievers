# SPDX-License-Identifier: GPL-3.0-or-later
"""Achievement types: known tags only, implied by type, same list in the site and the Steam panel."""
import re
import unittest
from pathlib import Path

from prism.core import tags

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


class TestTags(unittest.TestCase):
    def test_of(self):
        self.assertEqual(tags.of({"type": "progression", "tags": ["speedrun", "nope"]}), ["story", "speedrun"])
        self.assertEqual(tags.of({"type": "missable", "tags": ["side"]}), ["side", "missable"])
        self.assertEqual(tags.of({}), [])
        self.assertEqual(tags.unknown({"tags": ["side", "nope"]}), ["nope"])

    def test_lists_in_step(self):
        """The Steam panel's list (the website's is checked in the website's repository)."""
        panel = (ROOT / "prism" / "steam" / "panel.js").read_text(encoding="utf-8")
        block = panel[panel.index("const TAG_NAMES = {"):panel.index("function findItem")]
        self.assertEqual(re.findall(r"(\w+): '", block), list(tags.TAGS))

    def test_sets_use_known_tags(self):
        from prism.core import tracker
        for path in (ROOT / "sets").glob("*.json"):
            game = tracker.load_game(path.stem)
            for a in game["achievements"]:
                self.assertEqual(tags.unknown(a), [], f"{path.stem}/{a['id']}")


if __name__ == "__main__":
    unittest.main()
