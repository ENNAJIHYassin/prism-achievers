# SPDX-License-Identifier: GPL-3.0-or-later
"""Order rules (order.py): every live set says in what order its story is unlocked."""
import json
import unittest
from pathlib import Path

from prism.core import order
from prism.core import tracker

GAMES = Path(__file__).resolve().parent.parent / "sets"
LIVE = [p.stem for p in sorted(GAMES.glob("*.json")) if not json.loads(p.read_text(encoding="utf-8")).get("dev")]


class EverySet(unittest.TestCase):
    def test_every_live_set_declares_its_order(self):
        self.assertTrue(LIVE)
        for gid in LIVE:
            with self.subTest(gid):
                self.assertEqual(order.problems(tracker.load_game(gid)), [])

    def test_a_forgotten_declaration_is_caught(self):
        g = {"achievements": [{"id": "a", "type": "progression", "condition": {"field": "x", "op": ">=", "value": 1}}]}
        self.assertIn("must say what comes before", order.problems(g)[0])
        g["achievements"][0]["after"] = []
        self.assertEqual(order.problems(g), [])

    def test_loops_and_unknown_ids(self):
        g = {"achievements": [{"id": "a", "after": ["b"]}, {"id": "b", "after": ["a"]}, {"id": "c", "after": ["zzz"]}]}
        p = " ".join(order.problems(g))
        self.assertIn("order loop", p)
        self.assertIn("unknown achievement: zzz", p)


class Undertale(unittest.TestCase):
    def setUp(self):
        self.need = order.prerequisites(tracker.load_game("undertale"))

    def test_story_follows_the_areas(self):
        self.assertEqual(self.need["exodus"], ["ruins"])
        self.assertEqual(self.need["finale"], ["good_luck"])

    def test_count_steps_follow_each_other(self):
        self.assertEqual(self.need["out_of_ideas"], ["lots_of_ideas", "like_getting_items", "or_getting_more_items"])
        self.assertEqual(self.need["dognation_3"], ["dognation_1", "dognation_2"])
        self.assertNotIn("dognation_1", self.need)
        self.assertNotIn("platinum", self.need)          # a Master needs everything anyway

    def test_missing(self):
        self.assertEqual(order.missing("midpoint", self.need, {"ruins": {}}), ["exodus"])
        self.assertEqual(order.missing("midpoint", self.need, {"ruins": {}, "exodus": {"casual": True}}), [])


class Fallout(unittest.TestCase):
    def test_only_what_the_game_forces(self):
        need = order.prerequisites(tracker.load_game("fallout1"))
        self.assertNotIn("the_dead_are_friendly", need)  # Necropolis before Vault 15 is fine
        self.assertNotIn("the_unity_is_broken", need)    # so is going straight for the Master
        self.assertEqual(need["chip_off_the_old_block"], ["the_dead_are_friendly"])
        self.assertEqual(sorted(need["war_never_changes"]), ["the_unity_is_broken", "vats_all_folks"])
        self.assertEqual(need["pest_control"], ["rous"])


if __name__ == "__main__":
    unittest.main()
