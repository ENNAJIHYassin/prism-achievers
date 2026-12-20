# SPDX-License-Identifier: GPL-3.0-or-later
"""Verified and Casual play (modes.py): Casual unlocks, earning them again as Verified, and syncing."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from prism.core import modes
from prism.core import progress
from prism.core import sync
from prism.core import tracker

GAME = {"id": "g", "name": "G", "achievements": [
    {"id": "a", "title": "A", "points": 5, "tier": "silver", "condition": {"is": "a"}},
    {"id": "b", "title": "B", "points": 5, "tier": "silver", "condition": {"is": "b"}},
]}


class Tracking(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.met = set()
        self.announced = []
        tracker._ARMED.clear()
        tracker._SEEN_UNMET.clear()
        patches = [
            mock.patch.object(tracker, "data_dir", return_value=self.dir),
            # Met or not; nothing grew while tracking (live counts: test_import.LiveCounts).
            mock.patch.object(tracker, "evaluate", lambda cond, st: cond["is"] in self.met
                              and not isinstance(st, tracker.LiveState)),
            mock.patch.object(tracker, "uses_unverified", return_value=False),
            mock.patch.object(tracker, "announce", lambda g, a, n, casual=False, again=False:
                              self.announced.append((a["id"], casual, again))),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tick(self):
        st = mock.Mock()
        return [a["id"] for a in tracker.check_and_unlock(GAME, st, notify_user=False)]

    def casual(self, on):
        (self.dir / "app_settings.json").write_text(json.dumps({"casual_games": ["g"] if on else []}))
        modes._cache.clear()

    def test_casual_mode_marks_new_unlocks(self):
        self.casual(True)
        self.met = {"a"}
        self.assertEqual(self.tick(), ["a"])
        self.assertTrue(tracker.load_unlocks("g")["a"]["casual"])
        self.assertEqual(self.announced, [("a", True, False)])

    def test_earned_again_as_verified_only_after_a_real_replay(self):
        self.casual(True)
        self.met = {"a"}
        self.tick()
        self.casual(False)
        self.assertEqual(self.tick(), [])                # still met from the Casual play: no credit
        self.met = set()
        self.assertEqual(self.tick(), [])                # not met: now it can count again
        self.met = {"a"}
        self.assertEqual(self.tick(), ["a"])
        entry = tracker.load_unlocks("g")["a"]
        self.assertNotIn("casual", entry)
        self.assertIn("casual_before", entry)
        self.assertEqual(self.announced[-1], ("a", False, True))
        self.met = set()
        self.tick()
        self.met = {"a"}
        self.assertEqual(self.tick(), [])                # Verified now: never again

    def test_the_websites_casual_list_counts_too(self):
        self.met = {"b"}
        self.tick()                                       # Verified on this PC...
        modes.save_server_casual(self.dir, "g", ["b"])    # ...but the website flagged it
        self.met = set()
        self.tick()
        self.met = {"b"}
        self.assertEqual(self.tick(), ["b"])

    def test_no_replays_while_still_casual(self):
        self.casual(True)
        self.met = {"a"}
        self.tick()
        self.met = set()
        self.tick()
        self.met = {"a"}
        self.assertEqual(self.tick(), [])


class Sync(unittest.TestCase):
    def test_pending_resends_an_unlock_earned_again(self):
        d = Path(tempfile.mkdtemp())
        (d / "g.unlocks.json").write_text(json.dumps({
            "a": {"unlocked_at": "2026-11-26T01:00:00.000+00:00", "casual": True},
            "b": {"unlocked_at": "2026-11-26T02:00:00.000+00:00"},
            "c": {"unlocked_at": "2026-11-26T03:00:00.000+00:00"}}))
        (d / "synced.json").write_text(json.dumps({
            "g/a": "sent 2026-11-26T01:00:00.000+00:00",        # on the server already
            "g/b": "sent 2026-11-25T09:00:00.000+00:00",        # earned again since: send again
            "g/c": "2026-11-26T03:05:00+00:00"}))               # older ledger format: sent once more
        todo = {u["achievement_id"]: u for u in sync.pending(d)}
        self.assertEqual(set(todo), {"b", "c"})
        self.assertFalse(todo["b"]["casual"])


class Progress(unittest.TestCase):
    def test_casual_unlocks_fill_the_bar_but_not_the_status(self):
        g = {"id": "g", "achievements": [{"id": "p1", "type": "progression"}, {"id": "x"}]}
        T = "2026-11-26T00:00:00Z"
        r = progress.status(g, {"p1": {"unlocked_at": T, "casual": True}, "x": {"unlocked_at": T}})
        self.assertEqual((r["status"], r["casual_status"]), ("played", "mastered"))
        self.assertEqual(r["steps"]["beat"], {"got": 1, "total": 1})
        r = progress.status(g, {"p1": {"unlocked_at": T}})
        self.assertEqual((r["status"], r["casual_status"]), ("beaten", None))


if __name__ == "__main__":
    unittest.main()
