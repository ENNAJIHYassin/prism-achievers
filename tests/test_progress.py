# SPDX-License-Identifier: GPL-3.0-or-later
"""Played / Beaten / Mastered and per-set progress (progress.py), and the Master counting only its own set."""
import unittest

from prism.core import progress
from prism.core import tracker

T = {"unlocked_at": "2026-11-25T10:00:00Z"}


def game(**extra):
    g = {"id": "g", "name": "G", "achievements": [
        {"id": "a1", "type": "progression"}, {"id": "a2", "type": "progression"},
        {"id": "end1", "type": "win_condition"}, {"id": "end2", "type": "win_condition"},
        {"id": "side"}, {"id": "test_x"},
        {"id": "d1", "group": "dlc"}, {"id": "c1", "group": "speed"},
    ], "groups": [{"id": "dlc", "name": "The DLC", "kind": "dlc"}, {"id": "speed", "name": "Speedruns", "kind": "challenge"}]}
    g.update(extra)
    return g


class Status(unittest.TestCase):
    def test_played_until_progression_and_a_win(self):
        g = game()
        self.assertEqual(progress.status(g, {})["status"], "played")
        self.assertEqual(progress.status(g, {"a1": T, "a2": T})["status"], "played")       # no ending yet
        self.assertEqual(progress.status(g, {"a1": T, "end2": T})["status"], "played")     # skipped a2

    def test_steps_of_the_bar(self):
        # Base set: a1, a2 (progression), end1, end2 (wins), side. Beaten needs a1, a2 and one ending: 3.
        steps = lambda u: progress.status(game(), u)["steps"]
        self.assertEqual(steps({}), {"played": False, "beat": {"got": 0, "total": 3}, "master": {"got": 0, "total": 2}})
        self.assertEqual(steps({"d1": T})["played"], True)                       # any set counts as played
        self.assertEqual(steps({"a1": T, "end1": T, "end2": T})["beat"], {"got": 2, "total": 3})   # one ending counts
        self.assertEqual(steps({"a1": T, "end1": T, "end2": T})["master"], {"got": 1, "total": 2})  # the second ending
        self.assertIsNone(progress.status(game(achievements=[{"id": "x"}]), {})["steps"]["beat"])

    def test_beaten_with_any_win_condition(self):
        r = progress.status(game(), {"a1": T, "a2": {"unlocked_at": "2026-11-26T00:00:00Z"}, "end1": T})
        self.assertEqual(r["status"], "beaten")
        self.assertEqual(r["beaten_at"], "2026-11-26T00:00:00Z")

    def test_progression_alone_when_there_is_no_win_condition(self):
        g = game()
        for a in g["achievements"]:
            if a.get("type") == "win_condition":
                a.pop("type")
        self.assertEqual(progress.status(g, {"a1": T, "a2": T})["status"], "beaten")

    def test_untyped_sets_can_only_be_mastered(self):
        g = {"id": "g", "name": "G", "achievements": [{"id": "x"}, {"id": "y"}]}
        self.assertFalse(progress.status(g, {})["can_beat"])
        self.assertEqual(progress.status(g, {"x": T})["status"], "played")
        self.assertEqual(progress.status(g, {"x": T, "y": T})["status"], "mastered")

    def test_mastered_is_the_base_set_only(self):
        base = {i: T for i in ("a1", "a2", "end1", "end2", "side")}
        r = progress.status(game(), base)
        self.assertEqual(r["status"], "mastered")                       # DLC and challenge sets don't count
        self.assertEqual([(s["id"], s["kind"], s["got"], s["total"]) for s in r["groups"]],
                         [("base", "base", 5, 5), ("dlc", "dlc", 0, 1), ("speed", "challenge", 0, 1)])
        self.assertNotIn("test_x", [a["id"] for a in progress.counted(game())])


class MasterCountsItsOwnSet(unittest.TestCase):
    def test_dlc_does_not_block_the_master(self):
        g = game()
        g["achievements"].append({"id": "master", "condition": {"all_achievements": True}})
        st = tracker.State(g, {}, None, None)
        st.unlocked = {"a1", "a2", "end1", "end2", "side"}
        cond = g["achievements"][-1]["condition"]
        self.assertTrue(tracker.evaluate(cond, st))
        st.unlocked.discard("side")
        self.assertFalse(tracker.evaluate(cond, st))

    def test_real_sets_have_story_progress(self):
        for gid in ("undertale", "fallout1"):
            self.assertTrue(progress.status(tracker.load_game(gid), {})["can_beat"], gid)


if __name__ == "__main__":
    unittest.main()
