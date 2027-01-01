# SPDX-License-Identifier: GPL-3.0-or-later
"""A game's own cheats: what's unlocked with them is Casual, and nothing done with them turns Verified later."""
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from prism.core import cheats, memreader, tracker  # noqa: E402
from prism.readers import ddlc_live, oblivion_live as L  # noqa: E402
from test_ddlc import FakeRenpy  # noqa: E402
from test_oblivion import FakeGame  # noqa: E402


class Proc:
    def __init__(self, pid=1, modules=()):
        self.pid, self.loaded = pid, modules

    def modules(self):
        return [(n, 0x1000, 0x1000) for n in self.loaded]

    def close(self):
        pass


class Reader:
    def __init__(self, *seen):
        self.seen = list(seen)

    def cheats(self):
        if "loading" in self.seen:
            raise OSError("in the middle of loading")
        return self.seen


class Watch(unittest.TestCase):
    def test_stays_until_the_game_is_started_again(self):
        w, r, p = cheats.Watch({}), Reader(), Proc(1)
        self.assertEqual(w.look(p, None, r), [])
        r.seen = ["god mode"]
        self.assertEqual(w.look(p, None, r), ["god mode"])
        self.assertEqual(w.look(p, None, r), [])                       # said once
        r.seen = []
        w.look(p, None, r)
        self.assertEqual(w.seen, ["god mode"])                         # switched off again: still this run
        w.look(Proc(2), None, r)
        self.assertEqual(w.seen, [])

    def test_kept_when_only_the_app_is_started_again(self):
        store = Path(tempfile.mkdtemp()) / "x.cheats.json"
        started = {1: 500}
        with mock.patch.object(memreader, "process_started", side_effect=started.get):
            cheats.Watch({}, store).look(Proc(1), Reader("god mode"))
            again = cheats.Watch({}, store)
            self.assertEqual(again.look(Proc(1), Reader()), [])
            self.assertEqual(again.seen, ["god mode"])
            started[1] = 900                                           # another run that got the same number
            again = cheats.Watch({}, store)
            again.look(Proc(1), Reader())
            self.assertEqual(again.seen, [])
            store.write_text("[broken")
            again = cheats.Watch({}, store)
            again.look(Proc(1), Reader())
            self.assertEqual(again.seen, [])

    def test_when_a_process_started(self):
        import os
        self.assertEqual(memreader.process_started(os.getpid()), memreader.process_started(os.getpid()))
        self.assertIsNotNone(memreader.process_started(os.getpid()))
        self.assertIsNone(memreader.process_started(2 ** 22 + 5))

    def test_a_read_that_fails_isnt_a_cheat(self):
        w = cheats.Watch({})
        self.assertEqual(w.look(Proc(), Reader("loading"), Reader("flying")), ["flying"])

    def test_a_tool_loaded_into_the_game(self):
        game = tracker.load_game("trackmania")
        w = cheats.Watch(game)
        with mock.patch.object(memreader, "open_process", return_value=Proc(5, ["TmForever.exe", "d3d9.dll"])):
            self.assertEqual(w.look_at(5), [])
        with mock.patch.object(memreader, "open_process", return_value=Proc(5, ["TmForever.exe", "tminterface.DLL"])):
            self.assertEqual(w.look_at(5), ["TMInterface.dll"])
        with mock.patch.object(memreader, "open_process", side_effect=PermissionError("administrator")):
            self.assertEqual(w.look_at(5), [])

    def test_a_game_without_such_tools_isnt_opened(self):
        with mock.patch.object(memreader, "open_process", side_effect=AssertionError("not needed")):
            self.assertEqual(cheats.Watch({}).look_at(5), [])


class OblivionGame(FakeGame):
    def god(self, on):
        self.put(L.IS_GOD_MODE, L.IS_GOD_MODE_CODE)
        self.put(L.GOD_MODE, bytes([on]))

    def typed(self, *lines):
        """Newest first, as the game keeps them."""
        console = self.alloc(0x40)
        self.u32(L.CONSOLE, console)
        nodes = [self.alloc(16) for _ in lines]
        for i, (node, line) in enumerate(zip(nodes, lines)):
            text = self.alloc(80)
            self.put(text, line.encode() + b"\0")
            self.put(node, struct.pack("<III", nodes[i + 1] if i + 1 < len(nodes) else 0, nodes[i - 1] if i else 0, text))
        self.put(console + L.CONSOLE_LINES, struct.pack("<IIII", 0xAAAA, nodes[0] if nodes else 0,
                                                        nodes[-1] if nodes else 0, len(nodes)))


class Oblivion(unittest.TestCase):
    def cheats(self, *lines, god=False, **kw):
        g = OblivionGame(**kw)
        g.god(god)
        g.typed(*lines)
        return L.Engine(g).cheats()

    def test_god_mode(self):
        self.assertEqual(self.cheats(god=True), ["god mode"])
        self.assertEqual(self.cheats(god=False), [])

    def test_another_build_isnt_misread(self):
        self.assertEqual(self.cheats("tgm", god=True, signature=False), [])
        g = OblivionGame()
        g.put(L.GOD_MODE, b"\1")                                       # not the code that reads it
        self.assertEqual(L.Engine(g).cheats(), [])

    def test_no_console_yet(self):
        self.assertEqual(L.Engine(FakeGame()).cheats(), [])

    def test_commands_that_were_run(self):
        self.assertEqual(self.cheats("player.additem f 100", "tfc|", "SetStage MQ01| 88"),
                         ["console: additem", "console: setstage"])

    def test_a_line_still_being_typed_doesnt_count(self):
        self.assertEqual(self.cheats("tgm|"), [])
        self.assertEqual(self.cheats("tgm"), ["console: tgm"])
        self.assertEqual(self.cheats("x|", "tgm|"), ["console: tgm"])   # the next line is being typed

    def test_only_new_lines_are_read(self):
        g = OblivionGame()
        g.typed(*["help|"] * 200, "tcl|")
        e, reads = L.Engine(g), []
        self.assertEqual(e.cheats(), ["console: tcl"])
        read = g.read
        g.read = lambda a, n: reads.append(a) or read(a, n)
        self.assertEqual(e.cheats(), ["console: tcl"])
        self.assertLess(len(reads), 15)
        g.typed("x|", "tgm|", *["help|"] * 200, "tcl|")
        self.assertEqual(e.cheats(), ["console: tcl", "console: tgm"])

    def test_god_mode_counts_even_if_the_history_cant_be_read(self):
        g = OblivionGame()
        g.god(True)
        e = L.Engine(g)
        with mock.patch.object(e, "console_lines", side_effect=OSError("gone")):
            self.assertEqual(e.cheats(), ["god mode"])

    def test_what_counts(self):
        for line in ("tgm", "TCL", "coc ImperialCity", "set GameHour to 12", "player->setav luck 100", '"000ABC".kill',
                     "completequest MQ01", "caqs", "unlock", "player.ModPCS Blade 50", "movetoqt", "bat mine", "ShowMap Kvatch"):
            self.assertIsNotNone(L.console_cheat(line), line)
        for line in ("", "|", "tfc", "tm", "fov 90", "qqq", "save mine", "load mine", "help", "player.getav luck", "getstage MQ01",
                     "sqt", "ShowQuestTargets", "tws", "setini \"bGrass:Grass\" 0", "sw Clear", "set trait a b 1", "hello"):
            self.assertIsNone(L.console_cheat(line), line)


class Ddlc(unittest.TestCase):
    def test_console_or_developer_mode(self):
        rp = FakeRenpy()
        settings = {"developer": False, "console": False}
        rp.config = settings.get
        e = ddlc_live.Engine(None, rp=rp)
        self.assertEqual(e.cheats(), [])
        settings["console"] = True
        self.assertEqual(e.cheats(), ["Ren'Py console"])
        settings["developer"] = True
        self.assertEqual(len(e.cheats()), 2)

        def one_fails(name):
            if name == "developer":
                raise OSError("mid-change")
            return True
        rp.config = one_fails
        self.assertEqual(e.cheats(), ["Ren'Py console"])


def game():
    g = {"id": "cheaty", "name": "Cheaty",
         "fields": {"kills": {"src": "memory", "verified": True}, "total": {"src": "counter", "from": "kills"}},
         "achievements": [
             {"id": "one", "title": "One", "tier": "silver", "description": "",
              "condition": {"field": "kills", "op": ">=", "value": 1}},
             {"id": "ten", "title": "Ten", "tier": "gold", "description": "",
              "condition": {"field": "total", "op": ">=", "value": 10}}]}
    for a in tracker.ensure_master(g)["achievements"]:
        a.setdefault("points", tracker.TIER_POINTS[a["tier"]])
    return g


class Unlocking(unittest.TestCase):
    """What the run loop does each tick, one run of the game after another."""

    def setUp(self):
        self.root, self.casual_mode = Path(tempfile.mkdtemp()), False
        for p in (mock.patch.object(tracker, "data_dir", return_value=self.root),
                  mock.patch.object(tracker, "show_popup", return_value=True),
                  mock.patch("builtins.print"),
                  mock.patch("prism.core.modes.is_casual", side_effect=lambda *a: self.casual_mode),
                  mock.patch("prism.core.modes.server_casual", return_value=set())):
            p.start()
            self.addCleanup(p.stop)
        self.g, self.unlocks, self.counters = game(), {}, {}
        self.new_run()

    def new_run(self):
        tracker._ARMED.clear()
        tracker._SEEN_UNMET.clear()
        self.prev, self.now = None, 100.0
        self.tick(0)

    def tick(self, kills, cheated=()):
        g, mem, fair = self.g, {"kills": kills}, not cheated and not self.casual_mode
        tracker.update_fair_counts(g, self.counters, mem, self.prev, {}, fair)
        tracker.update_counters(g, self.counters, mem, self.prev, {})
        if fair:
            tracker.update_live_counts(g, self.counters, tracker.State(g, {}, mem, None),
                                       tracker.State(g, {}, self.prev, None) if self.prev else None)
        st = tracker.State(g, {}, mem, self.prev)
        st.counters, st.cheats = self.counters, list(cheated)
        st.channel_ready, st.now = {"memory": 90.0, "saves": 90.0}, self.now
        tracker.check_and_unlock(g, st, notify_user=True, unlocks=self.unlocks)
        self.prev, self.now = mem, self.now + 10

    def casual(self, i):
        return bool(self.unlocks[i].get("casual"))

    def test_casual_with_a_cheat_and_verified_before_it(self):
        self.tick(1)
        self.tick(10, ["god mode"])
        self.assertFalse(self.casual("one"))                           # earned before the cheat
        self.assertTrue(self.casual("ten"))
        self.assertEqual(self.unlocks["ten"]["cheats"], ["god mode"])

    def test_earned_again_without_it(self):
        self.tick(1, ["god mode"])
        self.tick(2, ["god mode"])
        self.assertTrue(self.casual("one"))
        self.new_run()
        self.assertTrue(self.casual("one"))
        self.tick(1)
        self.assertFalse(self.casual("one"))

    def test_kills_made_with_cheats_never_count_for_verified(self):
        for how in ("cheat", "casual mode"):
            with self.subTest(how):
                self.unlocks, self.counters, self.casual_mode = {}, {}, False
                self.new_run()
                self.tick(3)                                           # 3 fair ones
                self.casual_mode = how == "casual mode"
                self.tick(9, ["god mode"] if how == "cheat" else ())
                self.casual_mode = False
                self.new_run()
                self.tick(1)                                           # the tenth
                self.assertTrue(self.casual("ten"))
                self.assertTrue(self.unlocks["ten"]["casual_progress"])
                self.tick(6)                                           # 9 fair ones
                self.assertTrue(self.casual("ten"))
                self.tick(7)                                           # 10
                self.assertFalse(self.casual("ten"))

    def test_a_total_reached_with_cheats_doesnt_turn_verified_by_itself(self):
        self.tick(50, ["god mode"])
        self.assertTrue(self.casual("ten"))
        self.new_run()
        self.tick(1)
        self.assertTrue(self.casual("ten"))

    def test_met_again_isnt_enough_while_the_fair_count_is_short(self):
        self.g["achievements"][1]["condition"] = {"all": [self.g["achievements"][1]["condition"],
                                                          {"field": "kills", "op": ">=", "value": 1}]}
        self.tick(20, ["god mode"])
        self.new_run()                                                 # not met: no kill in this run yet
        self.tick(1)                                                   # met again, with cheats behind most of it
        self.assertTrue(self.casual("ten"))

    def test_nothing_extra_is_kept_for_a_fair_player(self):
        self.tick(20)
        self.assertNotIn(tracker.FAIR, self.counters)
        self.assertFalse(self.casual("ten"))


class FairCounts(unittest.TestCase):
    """The other kinds of totals: a best, a session's count in a file, a collection."""

    def setUp(self):
        self.g = {"fields": {
            "docs": {"src": "memory"}, "place": {"src": "memory"},
            "best": {"src": "counter", "from": "docs", "mode": "max"},
            "places": {"src": "counter", "from": ["place"], "mode": "distinct"},
            "deaths": {"src": "counter", "source": "log", "key": "deaths"}}}
        self.c, self.prev = {}, None

    def tick(self, fair, docs=None, place=None, deaths=None, run=1):
        mem, saves = {"docs": docs, "place": place}, {"log": {"deaths": deaths, "session": run}}
        tracker.update_fair_counts(self.g, self.c, mem, self.prev, saves, fair)
        tracker.update_counters(self.g, self.c, mem, self.prev, saves)
        self.prev = mem
        return self.c.get(tracker.FAIR)

    def test_a_best_with_casual_pickups_waits_for_a_new_run(self):
        self.tick(True, docs=1)
        self.tick(False, docs=1)
        self.tick(False, docs=5)
        self.assertEqual(self.tick(True, docs=5)["best"], 1)
        self.assertEqual(self.tick(True, docs=6)["best"], 1)           # five of the six are Casual
        self.assertEqual(self.c["best"], 6)
        self.tick(True, docs=0)                                        # the game started again
        self.assertEqual(self.tick(True, docs=3)["best"], 3)

    def test_a_best_goes_on_if_nothing_was_picked_up_in_casual(self):
        self.tick(True, docs=1)
        self.tick(False, docs=1)
        self.assertEqual(self.tick(True, docs=2)["best"], 2)

    def test_deaths_in_casual_stay_out(self):
        self.tick(True, deaths=3)
        self.tick(False, deaths=26)
        self.assertEqual(self.tick(True, deaths=26)["deaths"], 3)
        self.assertEqual(self.tick(True, deaths=27)["deaths"], 4)
        self.assertEqual(self.tick(True, deaths=2, run=2)["deaths"], 6)
        self.assertEqual(self.c["deaths"], 29)

    def test_the_same_thing_seen_in_two_places(self):
        # DDLC's deletions: the running game shows one before the file does.
        self.g["fields"].update(live={"src": "memory"}, file={"src": "p", "key": "at"},
                                deletions={"src": "counter", "from": ["live", "file"], "mode": "distinct"})
        self.prev = None

        def tick(fair, live, file):
            tracker.update_fair_counts(self.g, self.c, {"live": live}, None, {"p": {"at": file}}, fair)
            tracker.update_counters(self.g, self.c, {"live": live}, None, {"p": {"at": file}})
            return (self.c.get(tracker.FAIR) or self.c)["deletions"]
        self.assertEqual(tick(True, 100, 100), 1)
        tick(False, 200, 100)
        self.assertEqual(tick(True, 200, 200), 1)
        self.assertEqual(tick(True, None, 200), 1)                     # the game closed
        self.assertEqual(tick(True, 300, 200), 2)                      # one more, without cheats
        self.assertEqual(tick(True, 300, 300), 2)
        self.assertEqual(self.c["deletions"], 3)

    def test_a_place_seen_in_casual_counts_once_visited_again(self):
        self.tick(True, place="a")
        self.tick(False, place="b")
        self.assertEqual(self.tick(True, place="b")["places"], 1)
        self.assertEqual(self.tick(True, place="c")["places"], 2)
        self.assertEqual(self.tick(True, place="b")["places"], 3)


class TheLoop(unittest.TestCase):
    def test_a_game_read_from_its_files(self):
        # TrackMania: the tool is found before the first unlock, also when started by hand (not until_closed).
        g = {**game(), "fields": {"kills": {"src": "file", "key": "kills"}}, "process": {"names": ["cheaty.exe"]},
             "cheats": {"modules": ["tool.dll"]}}
        g["achievements"] = [a for a in g["achievements"] if a["id"] == "one"]
        root, n = Path(tempfile.mkdtemp()), iter(range(99))
        with mock.patch.object(tracker, "data_dir", return_value=root), mock.patch.object(tracker, "POLL_SECONDS", 0.01), \
                mock.patch.object(tracker, "IMPORT_SECONDS", 0), mock.patch("builtins.print"), \
                mock.patch.object(tracker, "update_live_counts", return_value=False), \
                mock.patch.object(tracker.State, "get", lambda st, name, previous=False: int(next(n) > 3)), \
                mock.patch.object(memreader, "find_process", return_value=7), \
                mock.patch.object(memreader, "open_process", return_value=Proc(7, ["cheaty.exe", "Tool.dll"])):
            tracker.run_tracker(g, None, notify_user=False, max_seconds=0.3, uploader=mock.Mock())
            self.assertEqual(tracker.load_unlocks("cheaty")["one"]["cheats"], ["tool.dll"])

    def test_one_notice_and_casual_unlocks(self):
        g = {**game(), "process": {"names": ["cheaty.exe"], "pointer_size": 4}}

        class Live:
            enabled, session, mem_fields, other_version = True, 1, {"kills": {}}, False

            def __init__(self, *a, **k):
                self.attached, self.n, self.cheats = False, 0, cheats.Watch(g)

            def try_attach(self):
                self.attached = True

            def read_fields(self):
                self.n += 1
                self.cheats.look(Proc(1), Reader(*(["god mode"] if self.n > 3 else [])))
                if self.n > 7:
                    self.attached = False
                    return None
                return {"kills": 0 if self.n < 6 else 1}

            def detach(self, *a):
                self.attached = False

        root, done, notices = Path(tempfile.mkdtemp()), threading.Event(), []
        with mock.patch.object(tracker, "LiveGame", Live), mock.patch.object(tracker, "data_dir", return_value=root), \
                mock.patch.object(tracker, "NOTIFY", notices.append), mock.patch.object(tracker, "POLL_SECONDS", 0.01), \
                mock.patch.object(tracker, "start_popup"), mock.patch.object(tracker, "show_tracking"), \
                mock.patch.object(tracker, "show_popup", return_value=True), mock.patch("builtins.print"):
            threading.Thread(target=lambda: (tracker.run_tracker(g, None, notify_user=True, until_closed=True,
                                                                 uploader=mock.Mock()), done.set()), daemon=True).start()
            self.assertTrue(done.wait(10))
            got = tracker.load_unlocks("cheaty")
        self.assertEqual(len(notices), 1)
        self.assertTrue(notices[0].startswith("Cheaty: a cheat was used"))
        self.assertTrue(got["one"]["casual"])


if __name__ == "__main__":
    unittest.main()
