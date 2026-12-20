# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest
from pathlib import Path

from prism.core import set_origin

GAMES = Path(__file__).resolve().parent.parent / "sets"


class SetOrigin(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(set_origin.label({"kind": "original"}), "Original Prism Achievers")
        self.assertEqual(set_origin.label({"kind": "ported", "platform": "Xbox 360"}), "Ported from Xbox 360")
        self.assertEqual(set_origin.label({"kind": "adapted", "from": "remaster"}), "Adapted from the Steam remaster")

    def test_bad_values(self):
        for o in (None, {}, {"kind": "ported"}, {"kind": "ported", "platform": "Switch"},
                  {"kind": "adapted", "from": "sequel"}, {"kind": "homebrew"}):
            self.assertIsNotNone(set_origin.problem(o), o)
            self.assertEqual(set_origin.label(o), "")

    def test_every_live_set_has_one(self):
        want = {"fallout1": "Original Prism Achievers", "trackmania": "Original Prism Achievers",
                "oblivion": "Ported from Xbox 360", "undertale": "Ported from PS4",
                "xiii": "Adapted from the Steam remake"}
        for p in GAMES.glob("*.json"):
            g = json.loads(p.read_text(encoding="utf-8"))
            if g.get("dev"):
                continue
            self.assertIsNone(set_origin.problem(g.get("set_origin")), p.name)
            if p.stem in want:
                self.assertEqual(set_origin.label(g["set_origin"]), want[p.stem])


if __name__ == "__main__":
    unittest.main()
