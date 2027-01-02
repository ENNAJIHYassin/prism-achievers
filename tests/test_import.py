# SPDX-License-Identifier: GPL-3.0-or-later
"""Imported progress: what's already done when the tracker first gets a game's data unlocks Casual."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from prism.core import tracker


def game():
    g = {"id": "imp", "name": "Imp", "fields": {
            "done": {"src": "file", "key": "done", "verified": True},
            "kills": {"src": "memory", "verified": True}},
         "achievements": [
            {"id": "old", "title": "Old", "tier": "silver", "description": "", "condition": {"field": "done", "op": "==", "value": 1},
             "needs": ["done"]},
            {"id": "live", "title": "Live", "tier": "gold", "description": "", "condition": {"field": "kills", "op": ">=", "value": 3},
             "needs": ["kills"]}]}
    g = tracker.ensure_master(g)
    for a in g["achievements"]:
        a.setdefault("points", tracker.TIER_POINTS[a["tier"]])
    return g


class Import(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        for p in (mock.patch.object(tracker, "data_dir", return_value=self.root),
                  mock.patch.object(tracker, "show_popup", return_value=True),
                  mock.patch("prism.core.modes.is_casual", return_value=False),
                  mock.patch("prism.core.modes.server_casual", return_value=set())):
            p.start()
            self.addCleanup(p.stop)
        tracker._ARMED.clear()
        tracker._SEEN_UNMET.clear()
        self.g = game()
        self.unlocks = {}

    def tick(self, now, saves, mem, ready):
        st = tracker.State(self.g, saves, mem, None)
        st.channel_ready, st.now = ready, now
        return [a["id"] for a in tracker.check_and_unlock(self.g, st, notify_user=True, unlocks=self.unlocks)]

    def test_already_done_at_start_is_imported(self):
        ready = {"saves": 100.0, "memory": None}
        self.tick(100.0, {"file": {"done": 1}}, None, ready)
        self.assertEqual(self.unlocks["old"].get("casual"), True)
        self.assertEqual(self.unlocks["old"].get("imported"), True)

    def test_done_while_watched_is_verified(self):
        ready = {"saves": 100.0, "memory": 100.0}
        self.tick(100.0, {"file": {"done": 0}}, {"kills": 0}, ready)
        self.tick(200.0, {"file": {"done": 0}}, {"kills": 3}, ready)          # a kill much later
        self.assertNotIn("casual", self.unlocks["live"])

    def test_seen_not_met_then_met_right_away_is_verified(self):
        # DDLC: Monika's file deleted while the game was closed shows the moment the game starts.
        ready = {"saves": 100.0, "memory": 100.0}
        self.tick(100.0, {"file": {"done": 0}}, {"kills": 0}, ready)
        self.tick(101.0, {"file": {"done": 0}}, {"kills": 3}, ready)          # within the first seconds
        self.assertNotIn("casual", self.unlocks["live"])

    def test_each_channel_has_its_own_start(self):
        ready = {"saves": 100.0, "memory": None}
        self.tick(100.0, {"file": {"done": 0}}, None, ready)
        ready["memory"] = 500.0                                                # the game started later
        self.tick(500.0, {"file": {"done": 0}}, {"kills": 9}, ready)           # an old save's kills
        self.assertTrue(self.unlocks["live"].get("imported"))

    def test_imported_can_become_verified(self):
        ready = {"saves": 100.0, "memory": 100.0}
        self.tick(100.0, {"file": {"done": 0}}, {"kills": 5}, ready)           # imported
        self.tick(200.0, {"file": {"done": 0}}, {"kills": 0}, ready)           # a new game: not met
        self.tick(300.0, {"file": {"done": 0}}, {"kills": 3}, ready)           # done again, watched
        self.assertNotIn("casual", self.unlocks["live"])
        self.assertIn("casual_before", self.unlocks["live"])

    def test_the_title_screen_doesnt_make_an_old_save_count_again(self):
        # Nothing is met at a title screen: loading the same save after it isn't doing it again.
        ready = {"saves": 100.0, "memory": 100.0}
        self.tick(100.0, {"file": {"done": 0}}, {"kills": 5}, ready)           # imported
        self.tick(200.0, {"file": {"done": 0}}, {"kills": None}, {"saves": 100.0, "memory": None})
        self.tick(300.0, {"file": {"done": 0}}, {"kills": 5}, {"saves": 100.0, "memory": 300.0})
        self.assertTrue(self.unlocks["live"].get("casual"))

    def test_nor_does_a_menu_where_the_values_are_gone_for_a_moment(self):
        for engine in ({}, {"xiii": {"stat": "kills"}}):
            with self.subTest(engine=engine):
                self.g["fields"]["kills"].update(engine)
                self.unlocks.clear()
                ready = {"saves": 100.0, "memory": 100.0}                       # the same session all along
                for now, kills in ((100.0, 5), (200.0, None), (300.0, 5)):
                    self.tick(now, {"file": {"done": 0}}, {"kills": kills}, ready)
                self.assertTrue(self.unlocks["live"].get("casual"))

    def test_nor_when_only_one_of_its_values_is_gone(self):
        self.g["fields"]["room"] = {"src": "memory"}
        live = next(a for a in self.g["achievements"] if a["id"] == "live")
        live["condition"] = {"all": [live["condition"], {"field": "room", "op": "==", "value": 1}]}
        ready = {"saves": 100.0, "memory": 100.0}
        for now, kills in ((100.0, 5), (200.0, None), (300.0, 5)):
            self.tick(now, {"file": {"done": 0}}, {"kills": kills, "room": 1}, ready)
        self.assertTrue(self.unlocks["live"].get("casual"))
        self.tick(400.0, {"file": {"done": 0}}, {"kills": 0, "room": 1}, ready)        # a new game, really done
        self.tick(500.0, {"file": {"done": 0}}, {"kills": 5, "room": 1}, ready)
        self.assertFalse(self.unlocks["live"].get("casual"))

    def test_a_value_that_is_only_there_on_its_own_map(self):
        # Fallout's map variables read None everywhere else: that isn't "not done".
        self.g["fields"]["kills"]["fallout1"] = {"map_var": ["JUNKKILL.MAP", 3]}
        self.g["fields"]["level"] = {"src": "memory", "fallout1": {"pc_stat": "level"}}
        ready = {"saves": 100.0, "memory": 100.0}

        def play(*kills):
            tracker._ARMED.clear()
            tracker._SEEN_UNMET.clear()
            self.unlocks.clear()
            for i, k in enumerate(kills):
                self.tick(100.0 + 100 * i, {"file": {"done": 0}}, {"kills": k, "level": 2}, ready)
            return self.unlocks["live"].get("casual", False)
        self.assertTrue(play(5, None, 5))                        # done before, left, came back
        self.assertTrue(play(None, 5))                           # done before: seen for the first time on walking in
        self.assertFalse(play(None, 0, 5))                       # done there, watched
        self.assertFalse(play(0, None, 0, 5))

    def test_an_old_save_loaded_from_the_menu_was_done_before(self):
        # Something is readable at the menu, but not the kills: that isn't "no kills yet".
        self.g["fields"]["room"] = {"src": "memory"}
        ready = {"saves": 100.0, "memory": 100.0}
        self.tick(100.0, {"file": {"done": 0}}, {"room": 1, "kills": None}, ready)
        self.tick(101.0, {"file": {"done": 0}}, {"room": 2, "kills": 5}, ready)
        self.assertTrue(self.unlocks["live"].get("imported"))

    def test_another_save_opened_after_a_new_game_doesnt_either(self):
        seen = threading.Event()

        class Live:
            enabled, attached, mem_fields, other_version = True, False, {}, False
            looks = [(1, 5), (1, 5), (2, 0), (2, 0), (3, 5), (3, 5), (3, 5)]    # (which save is open, its kills)

            def __init__(self, *a, **k):
                self.session, self.n = 1, 0

            def try_attach(self):
                self.attached = True

            def read_fields(self):
                self.session, kills = self.looks[min(self.n, len(self.looks) - 1)]
                self.n += 1
                if self.n > len(self.looks):
                    seen.set()
                return {"kills": kills}

            def detach(self, *a):
                pass

        self.g["process"] = {"names": ["imp.exe"]}
        with mock.patch.object(tracker, "LiveGame", Live), mock.patch.object(tracker, "POLL_SECONDS", 0.02), \
                mock.patch("builtins.print"):
            tracker.run_tracker(self.g, None, notify_user=False, uploader=mock.Mock(), stop=seen)
        self.assertTrue(seen.is_set())                                          # the third save was looked at
        self.assertTrue(tracker.load_unlocks("imp")["live"].get("casual"))

    def test_a_sum_is_where_its_parts_are(self):
        self.g["fields"].update(files={"src": "sum", "of": ["done"]}, both={"src": "sum", "of": ["files", "kills"]})
        where = lambda f: tracker.channel_of({"condition": {"field": f, "op": ">=", "value": 1}}, self.g)   # noqa: E731
        self.assertEqual([where("files"), where("both")], ["saves", "memory"])

    def test_master_follows_the_set(self):
        ready = {"saves": 100.0, "memory": 100.0}
        self.tick(100.0, {"file": {"done": 1}}, {"kills": 0}, ready)           # "old" imported
        self.tick(200.0, {"file": {"done": 1}}, {"kills": 3}, ready)           # "live" verified
        self.assertTrue(self.unlocks["master"].get("casual"))                  # one base unlock is Casual

    def test_tools_without_session_info_unlock_as_before(self):
        st = tracker.State(self.g, {"file": {"done": 1}}, None, None)
        tracker.check_and_unlock(self.g, st, notify_user=False, unlocks=self.unlocks)
        self.assertNotIn("casual", self.unlocks["old"])

    def test_one_popup_for_many(self):
        with mock.patch.object(tracker, "show_popup", return_value=True) as pop:
            self.tick(100.0, {"file": {"done": 1}}, {"kills": 5}, {"saves": 100.0, "memory": 100.0})
        self.assertEqual(pop.call_count, 1)
        self.assertIn("imported", pop.call_args[0][1]["title"])

    def test_master_completed_live_is_not_called_done_before(self):
        # Undertale under Wine: item achievements imported, the rest earned live; the Master then
        # comes in alone, Casual, with its own unlock popup instead of "done before tracking".
        self.tick(100.0, {"file": {"done": 1}}, {"kills": 0}, {"saves": 100.0, "memory": 100.0})
        with mock.patch.object(tracker, "show_popup", return_value=True) as pop, \
                mock.patch("builtins.print") as out:
            self.tick(200.0, {"file": {"done": 1}}, {"kills": 5}, {"saves": 100.0, "memory": 100.0})
        titles = [c[0][1]["title"] for c in pop.call_args_list]
        self.assertIn(self.g["achievements"][-1]["title"], titles)
        self.assertFalse(any("imported" in t for t in titles))
        self.assertNotIn("done before tracking", " ".join(str(c) for c in out.call_args_list))


class LiveCounts(unittest.TestCase):
    """Two counts per number: the full value (a save made offline can carry it) and what grew while
    tracking. Only the live count turns an imported Casual unlock Verified (the user's rule)."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        for p in (mock.patch.object(tracker, "data_dir", return_value=self.root),
                  mock.patch.object(tracker, "show_popup", return_value=True),
                  mock.patch("prism.core.modes.is_casual", return_value=False),
                  mock.patch("prism.core.modes.server_casual", return_value=set())):
            p.start()
            self.addCleanup(p.stop)
        tracker._ARMED.clear()
        tracker._SEEN_UNMET.clear()
        self.g = {"id": "rats", "name": "Rats", "fields": {"kills": {"src": "memory", "verified": True}},
                  "achievements": [
                      {"id": "first", "title": "First", "tier": "silver", "description": "",
                       "condition": {"field": "kills", "op": ">=", "value": 1}},
                      {"id": "fifty", "title": "Fifty", "tier": "gold", "description": "",
                       "condition": {"field": "kills", "op": ">=", "value": 50}}]}
        self.g = tracker.ensure_master(self.g)
        for a in self.g["achievements"]:
            a.setdefault("points", tracker.TIER_POINTS[a["tier"]])
        self.unlocks, self.counters, self.prev = {}, {}, None

    def tick(self, now, kills, ready=100.0):
        mem = {"kills": kills}
        st_now = tracker.State(self.g, {}, mem, None)
        before = tracker.State(self.g, {}, self.prev, None) if self.prev is not None else None
        tracker.update_live_counts(self.g, self.counters, st_now, before)
        st = tracker.State(self.g, {}, mem, self.prev)
        st.counters, st.channel_ready, st.now = self.counters, {"saves": None, "memory": ready}, now
        self.prev = mem
        with mock.patch("builtins.print"):
            return [a["id"] for a in tracker.check_and_unlock(self.g, st, notify_user=False, unlocks=self.unlocks)]

    def test_offline_count_imported_then_live_count_verifies(self):
        self.tick(100.0, 60)                                   # a save made offline: 60 kills
        self.assertTrue(self.unlocks["first"]["casual"] and self.unlocks["fifty"]["casual"])
        self.assertEqual(self.counters["kills+live"], 0)
        self.assertEqual(self.tick(200.0, 60), [])             # still met, nothing new: stays Casual
        self.assertIn("first", self.tick(201.0, 61))           # one rat killed live
        self.assertNotIn("casual", self.unlocks["first"])
        self.assertIn("casual_before", self.unlocks["first"])
        self.assertTrue(self.unlocks["fifty"]["casual"])       # 1 of 50 live so far
        for k in range(62, 110):
            self.tick(300.0 + k, k)
        self.assertTrue(self.unlocks["fifty"]["casual"])       # 48 live
        got = self.tick(500.0, 110) + self.tick(501.0, 111)    # 50 live
        self.assertIn("fifty", got)
        self.assertNotIn("casual", self.unlocks["fifty"])
        master = self.g["achievements"][-1]["id"]
        self.assertNotIn("casual", self.unlocks[master])       # nothing Casual under it any more

    def test_an_older_website_listing_the_apps_own_casual_doesnt_block_it(self):
        """A real case (Undertale, items picked up): the website listed every Casual unlock back to the
        app, including ones the app had imported itself, and the app took them for "made Casual by the
        website", which needs a fresh unlock. A count that only goes up never gives one."""
        self.tick(100.0, 60)                                   # imported: Casual
        with mock.patch("prism.core.modes.server_casual", return_value={"first", "fifty"}):
            self.assertIn("first", self.tick(201.0, 61))       # one rat killed live: Verified
        self.assertNotIn("casual", self.unlocks["first"])

    def test_flagged_by_the_website_still_needs_a_fresh_unlock(self):
        self.tick(100.0, 0)
        self.tick(200.0, 1)                                    # earned live, Verified here...
        with mock.patch("prism.core.modes.server_casual", return_value={"first"}):   # ...but the website flagged it
            self.assertEqual(self.tick(201.0, 2), [])          # more progress doesn't clear a flag

    def test_verified_stays_verified_when_a_save_shows_it_again(self):
        # The question: earn it live, come back another day; the tracker attaches, reads the
        # save (an import window), even loads an older save without it. It must stay Verified.
        self.tick(100.0, 0)
        self.tick(200.0, 1)                                    # earned live
        self.assertNotIn("casual", self.unlocks["first"])
        self.prev = None                                       # next day: new process / save loaded
        tracker._SEEN_UNMET.clear()
        self.tick(300.0, 1, ready=300.0)                       # read inside the import window
        self.tick(301.0, 0, ready=300.0)                       # an older save without it
        self.tick(400.0, 1, ready=300.0)
        self.assertNotIn("casual", self.unlocks["first"])
        self.assertNotIn("imported", self.unlocks["first"])

    def test_loaded_save_is_not_live_growth(self):
        self.tick(100.0, 0)
        self.prev = None                                       # a new game session (a save loaded):
        tracker._SEEN_UNMET.clear()                            # what run_tracker resets with it
        self.tick(200.0, 60, ready=200.0)                      # its 60 kills: imported
        self.assertTrue(self.unlocks["first"]["casual"])
        self.assertEqual(self.counters["kills+live"], 0)


if __name__ == "__main__":
    unittest.main()


class ClosesWhileAttaching(unittest.TestCase):
    """A real case: Undertale closed, the app found it again while it was still shutting down,
    attached, and the game was gone by the first read. The run never ended, and the menu kept
    saying "Tracking: Undertale"."""

    def test_the_run_ends(self):

        class Flicker:
            enabled, session, mem_fields = True, 1, {}

            def __init__(self, *a, **k):
                self.attached = False

            def try_attach(self):
                self.attached = True             # found the closing game...

            def read_fields(self):
                self.attached = False            # ...gone by the first read
                return None

            def detach(self, *a):
                self.attached = False

        game = {"id": "flicker", "name": "Flicker", "fields": {}, "achievements": [],
                "process": {"names": ["flicker.exe"]}}
        root = Path(tempfile.mkdtemp())
        done = threading.Event()
        with mock.patch.object(tracker, "LiveGame", Flicker), \
             mock.patch.object(tracker, "data_dir", return_value=root), \
             mock.patch("builtins.print"):
            uploader = mock.Mock()
            t = threading.Thread(target=lambda: (tracker.run_tracker(game, None, notify_user=False, until_closed=True,
                                                                     uploader=uploader), done.set()), daemon=True)
            t.start()
            self.assertTrue(done.wait(5), "the run should end when the game is gone")


class InOrder(unittest.TestCase):
    """Order rules (order.py) in the app: an achievement whose prerequisite isn't unlocked yet is Casual."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        for p in (mock.patch.object(tracker, "data_dir", return_value=self.root),
                  mock.patch.object(tracker, "show_popup", return_value=True),
                  mock.patch("prism.core.modes.is_casual", return_value=False),
                  mock.patch("prism.core.modes.server_casual", return_value=set())):
            p.start()
            self.addCleanup(p.stop)
        tracker._ARMED.clear()
        tracker._SEEN_UNMET.clear()
        self.g = {"id": "story", "name": "Story", "fields": {"area": {"src": "memory", "verified": True},
                                                            "coins": {"src": "memory", "verified": True}},
                  "achievements": [
                      {"id": "end", "title": "The End", "tier": "gold", "description": "", "after": ["start"],
                       "condition": {"field": "area", "op": "==", "value": 9}},
                      {"id": "start", "title": "Start", "tier": "silver", "description": "", "after": [],
                       "condition": {"field": "area", "op": "==", "value": 1}},
                      {"id": "c2", "title": "Two", "tier": "silver", "description": "",
                       "condition": {"field": "coins", "op": ">=", "value": 2}},
                      {"id": "c1", "title": "One", "tier": "silver", "description": "",
                       "condition": {"field": "coins", "op": ">=", "value": 1}}]}
        for a in self.g["achievements"]:
            a.setdefault("points", tracker.TIER_POINTS[a["tier"]])
        self.unlocks, self.prev = {}, None

    def tick(self, now, **mem):
        st = tracker.State(self.g, {}, mem, self.prev)
        st.counters, st.channel_ready, st.now = {}, {"saves": None, "memory": 0.0}, now
        self.prev = mem
        with mock.patch("builtins.print"):
            return [a["id"] for a in tracker.check_and_unlock(self.g, st, notify_user=False, unlocks=self.unlocks)]

    def test_skipping_ahead_is_casual(self):
        self.tick(100.0, area=0, coins=0)
        self.tick(200.0, area=9, coins=0)                       # the end, without the start
        self.assertTrue(self.unlocks["end"]["casual"])
        self.assertEqual(self.unlocks["end"]["out_of_order"], ["start"])

    def test_in_order_is_verified_even_in_the_same_instant(self):
        self.tick(100.0, area=0, coins=0)
        got = self.tick(200.0, area=1, coins=5)                 # 5 coins at once: One, then Two
        self.assertEqual(sorted(got), ["c1", "c2", "start"])
        self.assertFalse(any(u.get("casual") for u in self.unlocks.values()))
        self.tick(300.0, area=9, coins=5)
        self.assertNotIn("casual", self.unlocks["end"])


class RecordsTheTrail(unittest.TestCase):
    """Proof of play in the tracker: trail points while the game runs, one at each unlock, with proof."""

    def test_points_and_proof(self):

        class Live:
            enabled, attached, mem_fields = True, False, {}

            def __init__(self, *a, **k):
                self.session, self.n = 1, 0

            def try_attach(self):
                self.attached = True

            def read_fields(self):
                self.n += 1
                return {"plot": self.n, "room_name": "room_ruins2" if self.n >= 3 else "room_start"}

            def detach(self, *a):
                self.attached = False

        game = {"id": "trailtest", "name": "T", "process": {"names": ["t.exe"]},
                "trail": {"every_seconds": 0, "fields": ["plot", "room_name"], "monotone": ["plot"]},
                "fields": {"plot": {"src": "memory", "verified": True}, "room_name": {"src": "memory", "verified": True}},
                "achievements": [{"id": "ruins", "title": "Ruins", "tier": "silver", "points": 5, "description": "", "after": [],
                                  "condition": {"field": "room_name", "op": "in", "value": ["room_ruins2"]}}]}
        root = Path(tempfile.mkdtemp())
        up = mock.Mock()
        with mock.patch.object(tracker, "LiveGame", Live), mock.patch.object(tracker, "data_dir", return_value=root), \
             mock.patch.object(tracker, "IMPORT_SECONDS", 0), mock.patch.object(tracker, "show_popup", return_value=True), \
             mock.patch("prism.core.modes.is_casual", return_value=False), mock.patch("prism.core.modes.server_casual", return_value=set()), \
             mock.patch("builtins.print"):
            tracker.run_tracker(game, None, notify_user=False, uploader=up, max_seconds=2.6)
        points = [c.args[1] for c in up.add_trail.call_args_list]
        self.assertGreaterEqual(len(points), 3)
        self.assertEqual(set(points[0]["v"]), {"plot", "room_name"})
        self.assertEqual(points[0]["s"], 1)
        plots = [p["v"]["plot"] for p in points]
        self.assertEqual(plots, sorted(plots))
        u = json.loads((root / "trailtest.unlocks.json").read_text())["ruins"]
        self.assertEqual(u["proof"]["now"], {"room_name": "room_ruins2"})
        self.assertEqual(u["proof"]["s"], 1)


class RecordsTheTrailFromFiles(unittest.TestCase):
    """A game with no memory reader (TrackMania): trail points while its process runs, from its files."""

    def test_points_while_the_game_runs(self):
        class Live:
            enabled, attached, mem_fields, session = False, False, {}, 0

            def __init__(self, *a, **k):
                pass

            def detach(self, *a):
                pass

        saves = Path(tempfile.mkdtemp())
        (saves / "p.ini").write_text("[r]\nfinished=3\n")
        game = {"id": "filetrail", "name": "F", "process": {"names": ["f.exe"]},
                "sources": {"s": {"file": "p.ini", "format": "ini"}},
                "trail": {"every_seconds": 0, "fields": ["finished"], "monotone": ["finished"]},
                "fields": {"finished": {"src": "s", "key": "r.finished", "verified": True}},
                "achievements": [{"id": "three", "title": "Three", "tier": "silver", "points": 5, "description": "",
                                  "condition": {"field": "finished", "op": ">=", "value": 3}}]}
        root = Path(tempfile.mkdtemp())
        up = mock.Mock()
        with mock.patch.object(tracker, "LiveGame", Live), mock.patch.object(tracker, "data_dir", return_value=root), \
             mock.patch.object(tracker, "find_save_dir", return_value=saves), \
             mock.patch.object(tracker.memreader, "find_process", return_value=1234), \
             mock.patch.object(tracker, "show_popup", return_value=True), \
             mock.patch("prism.core.modes.is_casual", return_value=False), mock.patch("prism.core.modes.server_casual", return_value=set()), \
             mock.patch("builtins.print"):
            tracker.run_tracker(game, None, notify_user=False, uploader=up, max_seconds=1.6, until_closed=True)
        points = [c.args[1] for c in up.add_trail.call_args_list]
        self.assertTrue(points)
        self.assertEqual(points[0]["v"], {"finished": 3})


class InTheRightPlace(unittest.TestCase):
    """"where" rules: a value that only changes in one part of the game (Toriel spared) but changed
    somewhere else was edited by hand, so it's Casual; earned there it's Verified."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        for p in (mock.patch.object(tracker, "data_dir", return_value=self.root),
                  mock.patch.object(tracker, "show_popup", return_value=True),
                  mock.patch("prism.core.modes.is_casual", return_value=False),
                  mock.patch("prism.core.modes.server_casual", return_value=set())):
            p.start()
            self.addCleanup(p.stop)
        tracker._ARMED.clear()
        tracker._SEEN_UNMET.clear()
        self.g = {"id": "where", "name": "Where", "fields": {"spared": {"src": "memory", "verified": True},
                                                            "place": {"src": "memory", "verified": True}},
                  "achievements": [{"id": "mercy", "title": "Mercy", "tier": "silver", "description": "",
                                    "condition": {"field": "spared", "op": ">=", "value": 1},
                                    "where": {"field": "place", "in": ["room_basement5"]}}],
                  "trail": {"fields": ["place"], "monotone": []}}
        self.g["achievements"][0]["points"] = 5
        self.unlocks, self.prev = {}, None

    def tick(self, now, **mem):
        st = tracker.State(self.g, {}, mem, self.prev)
        st.counters, st.channel_ready, st.now = {}, {"saves": None, "memory": 0.0}, now
        self.prev = mem
        with mock.patch("builtins.print"):
            tracker.check_and_unlock(self.g, st, notify_user=False, unlocks=self.unlocks)

    def test_edited_elsewhere_is_casual(self):
        self.tick(100.0, spared=0, place="room_tundra_town")
        self.tick(200.0, spared=1, place="room_tundra_town")      # Notepad, standing in Snowdin
        self.assertTrue(self.unlocks["mercy"]["casual"])
        self.assertEqual(self.unlocks["mercy"]["wrong_place"], "room_tundra_town")
        self.assertEqual(self.unlocks["mercy"]["proof"]["now"]["place"], "room_tundra_town")

    def test_unknown_place_is_casual(self):
        self.tick(100.0, spared=0, place=None)
        self.tick(200.0, spared=1, place=None)
        self.assertEqual(self.unlocks["mercy"]["wrong_place"], "unknown")

    def test_earned_there_is_verified(self):
        self.tick(100.0, spared=0, place="room_basement5")
        self.tick(200.0, spared=1, place="room_basement5")
        self.assertNotIn("casual", self.unlocks["mercy"])
        self.assertEqual(self.unlocks["mercy"]["proof"]["now"]["place"], "room_basement5")

    def test_redone_there_becomes_verified(self):
        self.tick(100.0, spared=0, place="room_ruins1")
        self.tick(200.0, spared=1, place="room_ruins1")            # Casual
        self.tick(300.0, spared=0, place="room_ruins1")            # a new run
        self.tick(400.0, spared=1, place="room_ruins1")            # still the wrong place: stays Casual
        self.assertTrue(self.unlocks["mercy"]["casual"])
        self.tick(500.0, spared=0, place="room_basement4")
        self.tick(600.0, spared=1, place="room_basement5")
        self.assertNotIn("casual", self.unlocks["mercy"])


class PlaceIgnoresOverlays(unittest.TestCase):
    """The "place" field keeps the room a battle or shop screen was opened from."""

    def test_battles_keep_the_room(self):
        r = tracker.LiveGame.__new__(tracker.LiveGame)
        d = {"place_of": "room_name", "skip": ["room_battle", "room_shop1"]}
        self.assertIsNone(r._derive(d, {"room_name": None}))
        self.assertEqual(r._derive(d, {"room_name": "room_sanscorridor"}), "room_sanscorridor")
        self.assertEqual(r._derive(d, {"room_name": "room_battle"}), "room_sanscorridor")
        self.assertEqual(r._derive(d, {"room_name": None}), "room_sanscorridor")
        self.assertEqual(r._derive(d, {"room_name": "room_castle_coffins1"}), "room_castle_coffins1")


class WithALiveValue(unittest.TestCase):
    """"with" rules: an item trophy (a count in the save file) only together with an item appearing in
    the bag (memory). Changed in the file with nothing picked up: Casual."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        for p in (mock.patch.object(tracker, "data_dir", return_value=self.root),
                  mock.patch.object(tracker, "show_popup", return_value=True),
                  mock.patch("prism.core.modes.is_casual", return_value=False),
                  mock.patch("prism.core.modes.server_casual", return_value=set())):
            p.start()
            self.addCleanup(p.stop)
        for d in (tracker._ARMED, tracker._SEEN_UNMET, tracker._ROSE, tracker._HELD):
            d.clear()
        self.g = {"id": "with", "name": "With", "fields": {"bc": {"src": "memory", "verified": True},
                                                          "bag": {"src": "memory", "verified": True}},
                  "achievements": [{"id": "item", "title": "Item", "tier": "silver", "description": "", "points": 5,
                                    "condition": {"field": "bc", "op": ">=", "value": 1},
                                    "with": {"field": "bag", "rose_within": 20}}],
                  "trail": {"fields": ["bag"], "monotone": []}}
        self.unlocks, self.prev = {}, None

    def tick(self, now, **mem):
        st = tracker.State(self.g, {}, mem, self.prev)
        st.counters, st.channel_ready, st.now = {}, {"saves": None, "memory": 0.0}, now
        self.prev = mem
        with mock.patch("builtins.print"):
            tracker.check_and_unlock(self.g, st, notify_user=False, unlocks=self.unlocks)

    def test_picked_up_is_verified(self):
        self.tick(100.0, bc=0, bag=2)
        self.tick(101.0, bc=1, bag=3)
        self.assertNotIn("casual", self.unlocks["item"])
        self.assertEqual(self.unlocks["item"]["proof"]["rose"], {"bag": 0.0})

    def test_the_bag_read_a_moment_later_still_counts(self):
        self.tick(100.0, bc=0, bag=2)
        self.tick(101.0, bc=1, bag=2)               # the file first: wait
        self.assertNotIn("item", self.unlocks)
        self.tick(102.0, bc=1, bag=3)               # then the bag
        self.assertNotIn("casual", self.unlocks["item"])

    def test_edited_with_nothing_picked_up_is_casual(self):
        self.tick(100.0, bc=0, bag=2)
        self.tick(101.0, bc=1, bag=2)
        self.tick(103.0, bc=1, bag=2)
        self.assertNotIn("item", self.unlocks)
        self.tick(107.0, bc=1, bag=2)               # past the wait
        self.assertTrue(self.unlocks["item"]["casual"])
        self.assertEqual(self.unlocks["item"]["wrong_place"], "no bag change")

    def test_an_old_pickup_doesnt_count(self):
        self.tick(100.0, bc=0, bag=2)
        self.tick(101.0, bc=0, bag=3)               # picked something up
        self.tick(500.0, bc=1, bag=3)               # the file changes minutes later
        self.tick(510.0, bc=1, bag=3)
        self.assertTrue(self.unlocks["item"]["casual"])


class FilesConfirmedByMemory(unittest.TestCase):
    """"confirm_files" (DDLC, Oblivion, XIII): an "any" of a memory value and its save/log file twin. Met
    through the file alone, memory has to show it within the hold, or it's Casual. "confirm_where" (the
    level, from memory) confirms what only a file records."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        for p in (mock.patch.object(tracker, "data_dir", return_value=self.root),
                  mock.patch.object(tracker, "show_popup", return_value=True),
                  mock.patch("prism.core.modes.is_casual", return_value=False),
                  mock.patch("prism.core.modes.server_casual", return_value=set())):
            p.start()
            self.addCleanup(p.stop)
        for d in (tracker._ARMED, tracker._SEEN_UNMET, tracker._ROSE, tracker._HELD):
            d.clear()
        self.g = {"id": "conf", "name": "Conf", "confirm_files": {"hold": 15}, "sources": {"log": {"file": "x", "format": "ini"}},
                  "fields": {"done": {"src": "memory", "verified": True}, "done_log": {"src": "log", "key": "done", "verified": True},
                             "goal_log": {"src": "log", "key": "goal", "verified": True},
                             "level": {"src": "memory", "verified": True}},
                  "achievements": [
                      {"id": "level", "title": "Level", "tier": "silver", "description": "", "points": 5,
                       "condition": {"any": [{"field": "done", "op": "==", "value": 1}, {"field": "done_log", "op": "==", "value": 1}]}},
                      {"id": "goal", "title": "Goal", "tier": "silver", "description": "", "points": 5,
                       "condition": {"any": [{"field": "goal_log", "op": "==", "value": 1}, {"field": "done", "op": "==", "value": 1}]},
                       "confirm_where": {"field": "level", "in": ["sanc01"]}}]}
        self.unlocks, self.prev = {}, None

    def tick(self, now, log=None, **mem):
        st = tracker.State(self.g, {"log": log or {}}, mem, self.prev)
        st.counters, st.channel_ready, st.now = {}, {"saves": 0.0, "memory": 0.0}, now
        self.prev = mem
        with mock.patch("builtins.print"):
            tracker.check_and_unlock(self.g, st, notify_user=False, unlocks=self.unlocks)

    def test_memory_and_file_together_is_verified(self):
        self.tick(100.0, done=0, level="a")
        self.tick(101.0, log={"done": 1}, done=1, level="b")
        self.assertNotIn("casual", self.unlocks["level"])

    def test_memory_a_moment_later_still_counts(self):
        self.tick(100.0, done=0, level="a")
        self.tick(101.0, log={"done": 1}, done=0, level="a")       # the log first: wait
        self.assertNotIn("level", self.unlocks)
        self.tick(104.0, log={"done": 1}, done=1, level="b")
        self.assertNotIn("casual", self.unlocks["level"])

    def test_the_file_alone_is_casual(self):
        self.tick(100.0, done=0, level="a")
        self.tick(101.0, log={"done": 1}, done=0, level="a")       # Notepad
        self.tick(120.0, log={"done": 1}, done=0, level="a")
        self.assertTrue(self.unlocks["level"]["casual"])
        self.assertEqual(self.unlocks["level"]["wrong_place"], "only in the save files")

    def test_a_goal_only_the_log_has_counts_in_its_level(self):
        self.tick(100.0, done=0, level="sanc01")
        self.tick(101.0, log={"goal": 1}, done=0, level="sanc01")
        self.assertNotIn("casual", self.unlocks["goal"])

    def test_a_goal_logged_elsewhere_is_casual(self):
        self.tick(100.0, done=0, level="plage01")
        self.tick(101.0, log={"goal": 1}, done=0, level="plage01")
        self.tick(120.0, log={"goal": 1}, done=0, level="plage01")
        self.assertTrue(self.unlocks["goal"]["casual"])
