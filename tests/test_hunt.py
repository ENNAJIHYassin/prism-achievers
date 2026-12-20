# SPDX-License-Identifier: GPL-3.0-or-later
"""Hunt wizard tests against a small native 'game' (tests_native/fake_game.c).

The fake game keeps: global pointer (in the binary) -> World (heap) +0x10 -> Player (heap) +0x8 = squad.
Its addresses change on every launch (ASLR), so passing the restart step proves the path is stable.

Run: python -m unittest test_hunt -v   (Linux, needs gcc and numpy)
"""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SRC = HERE / "native" / "fake_game.c"

try:
    import numpy  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

from prism.authoring import hunter
from prism.core import memreader
from prism.core import tracker


@unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("gcc") and HAVE_NUMPY,
                     "needs Linux, gcc and numpy")
class HuntTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.exe = Path(cls.tmp.name) / "fake_game"
        subprocess.run(["gcc", "-O0", "-o", str(cls.exe), str(SRC)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def start(self):
        p = subprocess.Popen([str(self.exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        p.stdout.readline()
        self.addCleanup(lambda: (p.kill(), p.wait()))
        return p

    def _devnull(self):
        f = open("/dev/null", "w")
        self.addCleanup(f.close)
        return f

    @staticmethod
    def send(p, cmd):
        p.stdin.write(cmd + "\n")
        p.stdin.flush()
        p.stdout.readline()

    def test_scan_narrows_to_one(self):
        g = self.start()
        scan = hunter.ValueScan(memreader.open_process(g.pid, 8, for_scanning=True), "u32")
        self.assertGreater(scan.first_scan(1), 1000)  # the heap is full of 1s
        for v in (2, 3, 2):
            self.send(g, f"squad {v}")
            scan.next_scan(v)
        self.assertEqual(len(scan.addresses), 1)

    def test_fake_path_dropped_and_real_path_survives_restart(self):
        g = self.start()
        proc = memreader.open_process(g.pid, 8, for_scanning=True)
        scan = hunter.ValueScan(proc, "u32")
        scan.first_scan(1)
        for v in (2, 3, 5):
            self.send(g, f"squad {v}")
            scan.next_scan(v)
        paths = hunter.find_pointer_paths(proc, int(scan.addresses[0]), prefer_module="fake_game")
        real = ["0x4010", "0x10", "0x8"]
        self.assertIn(real, [[hex(o) for o in p["offsets"]] for p in paths])
        # Level load: player struct moves; any 'lucky' neighbour path now reads stale memory.
        self.send(g, "move")
        self.send(g, "squad 6")
        paths = hunter.validate_paths(proc, paths, 6, "u32")
        self.assertEqual([[hex(o) for o in p["offsets"]] for p in paths], [real])
        # Restart: every address is different now.
        self.send(g, "quit")
        g2 = self.start()
        self.send(g2, "squad 7")
        proc2 = memreader.open_process(g2.pid, 8, for_scanning=True)
        self.assertEqual(len(hunter.validate_paths(proc2, paths, 7, "u32")), 1)

    def test_unknown_value_with_up_and_down(self):
        """Game stores the squad differently from what the screen shows: use +, - and = instead of numbers."""
        g = self.start()
        scan = hunter.ValueScan(memreader.open_process(g.pid, 8, for_scanning=True), "u32")
        self.assertGreater(scan.first_scan_unknown(), 100_000)
        steps = [("squad 2", "inc"), (None, "same"), ("squad 3", "inc"), ("squad 1", "dec"),
                 (None, "same"), ("squad 5", "inc"), ("squad 4", "dec")]
        for cmd, op in steps:
            if cmd:
                self.send(g, cmd)
            scan.step(op)
        self.assertLessEqual(scan.count, 3)
        vals, ok = scan.current_values()
        self.assertIn(4, [int(v) for v, o in zip(vals, ok) if o])

    def test_windows_style_failed_reads_do_not_lose_the_value(self):
        """On Windows a big read fails entirely if one page in it was just released.
        That used to throw away every candidate in the block, including the real one."""
        import random
        g = self.start()
        proc = memreader.open_process(g.pid, 8, for_scanning=True)
        real_read, rng = proc.read, random.Random(7)

        def windows_like_read(addr, size):
            if size > 4096 and rng.random() < 0.5:
                raise OSError("ERROR_PARTIAL_COPY (simulated)")
            return real_read(addr, size)
        proc.read = windows_like_read
        for start_mode in ("unknown", "exact"):
            self.send(g, "squad 1")
            scan = hunter.ValueScan(proc, "u32")
            scan.first_scan_unknown() if start_mode == "unknown" else scan.first_scan(1)
            for cmd, op in [("squad 3", "inc"), (None, "same"), ("squad 4", "inc"),
                            ("squad 2", "dec"), (None, "same"), ("squad 6", "inc")]:
                if cmd:
                    self.send(g, cmd)
                scan.step(op)
            vals, ok = scan.current_values()
            self.assertIn(6, [int(v) for v, o in zip(vals, ok) if o], start_mode)

    def test_game_stores_the_opposite_of_the_screen(self):
        """Like damage taken vs health left: the screen goes down while memory goes up.
        The player answers from the screen; the wizard learns the direction per spot."""
        g = self.start()
        proc = memreader.open_process(g.pid, 8, for_scanning=True)
        scan = hunter.ValueScan(proc, "u32")
        scan.first_scan_unknown()
        # memory value goes UP, but the player sees their health go DOWN and answers "-"
        for cmd, op in [("squad 3", "dec"), (None, "same"), ("squad 5", "dec"), ("squad 2", "inc"),
                        (None, "same"), ("squad 7", "dec"), ("squad 6", "inc")]:
            if cmd:
                self.send(g, cmd)
            scan.step(op)
        self.assertLessEqual(scan.count, 3)
        real = [int(a) for a in scan.addresses
                if proc.read_value(int(a), "u32") == 6 and scan.sign_of(int(a)) == -1]
        self.assertTrue(real)
        paths = hunter.find_pointer_paths(proc, real[0], prefer_module="fake_game")
        for p_ in paths:
            p_["sign"] = -1
        for cmd, ans in [("squad 2", "+"), ("squad 8", "-"), (None, "=")]:   # screen-side answers
            self.send(g, "move")
            before = hunter.read_path_values(proc, paths, "u32")
            if cmd:
                self.send(g, cmd)
            after = hunter.read_path_values(proc, paths, "u32")
            paths = hunter.check_paths(paths, before, after, ans, "u32")
        self.assertIn(["0x4010", "0x10", "0x8"], [[hex(o) for o in p_["offsets"]] for p_ in paths])

    def test_wrong_answer_is_undone(self):
        g = self.start()
        scan = hunter.ValueScan(memreader.open_process(g.pid, 8, for_scanning=True), "u32")
        scan.first_scan(1)
        self.send(g, "squad 2")
        before = scan.step("exact", 2)
        self.assertEqual(scan.step("exact", 7), 0)   # mistyped
        self.assertEqual(scan.undo(), before)
        self.assertIn("2", scan.summary())

    def test_32bit_game(self):
        """Most older games are 32-bit: 4-byte pointers."""
        exe32 = Path(self.tmp.name) / "fake32"
        if subprocess.run(["gcc", "-m32", "-O0", "-o", str(exe32), str(SRC)], capture_output=True).returncode:
            self.skipTest("no 32-bit compiler")
        p = subprocess.Popen([str(exe32)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        p.stdout.readline()
        self.addCleanup(lambda: (p.kill(), p.wait()))
        proc = memreader.open_process(p.pid, 4, for_scanning=True)
        scan = hunter.ValueScan(proc, "u32")
        scan.first_scan(1)
        for v in (2, 3, 5):
            self.send(p, f"squad {v}")
            scan.next_scan(v)
        paths = hunter.find_pointer_paths(proc, int(scan.addresses[0]), prefer_module="fake32")
        self.send(p, "move")
        self.send(p, "squad 6")
        left = hunter.validate_paths(proc, paths, 6, "u32")
        self.assertEqual([[hex(o) for o in x["offsets"][1:]] for x in left], [["0x10", "0x8"]])

    def test_deep_chain_in_busy_memory(self):
        """5 pointers deep, objects allocated side by side, a dense pointer graph around it.

        This reproduces what failed on the real game: the old search stopped early,
        and visiting each location only once lost the real chain.
        """
        exe = Path(self.tmp.name) / "deep32"
        if subprocess.run(["gcc", "-m32", "-O0", "-o", str(exe), str(HERE / "native" / "deep_game.c")],
                          capture_output=True).returncode:
            self.skipTest("no 32-bit compiler")
        real = [0x4020, 0x20, 0x8, 0x30, 0x18, 0x8]

        def start():
            p = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            p.stdout.readline()
            self.addCleanup(lambda: (p.kill(), p.wait()))
            return p
        g = start()
        proc = memreader.open_process(g.pid, 4, for_scanning=True)
        scan = hunter.ValueScan(proc, "u32")
        scan.first_scan(2)
        for v in (3, 4, 5):
            self.send(g, f"squad {v}")
            scan.next_scan(v)
        self.assertEqual(len(scan.addresses), 1)
        paths = hunter.find_pointer_paths(proc, int(scan.addresses[0]), prefer_module="deep32")
        self.assertIn(real, [p["offsets"] for p in paths])
        for v in (6, 3):
            self.send(g, "move")
            self.send(g, f"squad {v}")
            paths = hunter.validate_paths(proc, paths, v, "u32")
        self.send(g, "quit")
        g2 = start()
        proc2 = memreader.open_process(g2.pid, 4, for_scanning=True)
        for v in (1, 4, 2):
            self.send(g2, "move")
            self.send(g2, f"squad {v}")
            paths = hunter.validate_paths(proc2, paths, v, "u32")
        ranked = hunter.rank_paths(paths, "deep32")
        self.assertEqual(ranked[0]["offsets"], real)
        chosen = hunter.pick_diverse(ranked, 5)
        self.assertEqual(len({(c["offsets"][0], c["offsets"][1]) for c in chosen}), len(chosen))

    def test_voting_outvotes_a_broken_path(self):
        g = self.start()
        self.send(g, "squad 9")
        game = {"id": "v", "name": "V", "process": {"names": ["fake_game"], "pointer_size": 8},
                "fields": {"squad": {"src": "memory", "module": "fake_game", "offsets": ["0x4010", "0x10", "0xc"],
                                     "type": "u32", "verified": True,   # primary is wrong (reads kills)
                                     "alternates": [{"module": "fake_game", "offsets": ["0x4010", "0x10", "0x8"]},
                                                    {"module": "fake_game", "offsets": ["0x4010", "0x10", "0x8"]}]}},
                "achievements": []}
        live = tracker.LiveGame(game)
        live.proc = memreader.open_process(g.pid, 8)
        self.assertEqual(live.read_fields()["squad"], 9)

    def test_wizard_end_to_end(self):
        """Drive `tracker.py hunt` with scripted answers, including a real game restart."""
        work = Path(self.tmp.name) / "proj"
        (work / "games").mkdir(parents=True, exist_ok=True)
        game_file = work / "games" / "fake.json"
        game_file.write_text(json.dumps({
            "id": "fake", "name": "Fake Game",
            "process": {"names": ["fake_game"], "pointer_size": 8},
            "fields": {"squad": {"src": "memory", "module": "fake_game", "offsets": None,
                                 "type": "u32", "verified": False}},
            "achievements": [{"id": "a", "title": "A", "description": "d", "points": 1,
                              "condition": {"field": "squad", "op": ">=", "value": 12}}],
        }))
        state = {"game": self.start(), "value": 1, "now_calls": 0, "check_calls": 0, "session_checks": 0}

        def set_value(v, move=False):
            if move:
                self.send(state["game"], "move")
            self.send(state["game"], f"squad {v}")
            state["value"] = v

        def fake_ask(prompt):
            if "value right now" in prompt:
                return str(state["value"])
            if prompt.startswith("What happened"):
                set_value(state["value"] + 1)
                return "+"
            if "One more change to be sure" in prompt:
                return ""
            if "Press Enter when you're there" in prompt and "go somewhere else" not in prompt:
                self.send(state["game"], "quit")           # full restart
                state["game"] = self.start()
                set_value(9)
                return ""
            if "go somewhere else in the game first" in prompt:
                if prompt.startswith("Check"):
                    state["session_checks"] += 1
                else:
                    state["now_calls"] += 1
                self.send(state["game"], "move")           # area change: objects move in memory
                return ""
            if prompt.strip().startswith("Now change it"):
                set_value(state["value"] + 2)
                return "+"
            if prompt.startswith("Another check"):
                state["check_calls"] += 1
                return ""
            raise AssertionError(f"unexpected prompt: {prompt}")

        args = mock.Mock(game="fake", field="squad", type=None, validate=False, address=None)
        saved_out, saved_err = sys.stdout, sys.stderr
        try:
            with mock.patch.object(tracker.where, "WORK", work / "test-output"), \
                 mock.patch.object(tracker, "GAMES_DIR", work / "games"), \
                 mock.patch.object(tracker, "ask", side_effect=fake_ask), \
                 mock.patch.object(tracker, "_log_to_file"), \
                 mock.patch("sys.stdout", new=self._devnull()):
                tracker.cmd_hunt(args)
        finally:
            sys.stdout, sys.stderr = saved_out, saved_err
        field = json.loads(game_file.read_text())["fields"]["squad"]
        self.assertEqual(field["offsets"], ["0x4010", "0x10", "0x8"])
        self.assertTrue(field["verified"])
        self.assertEqual(state["session_checks"], 2)
        self.assertEqual(state["now_calls"], 3)
        self.assertEqual(field["screen_direction"], 1)
        # Candidates are kept even after the checks narrowed them down.
        self.assertTrue((work / "test-output" / "hunts" / "fake.squad.candidates.json").exists())
        # And the live tracker can now read it.
        with mock.patch.object(tracker, "GAMES_DIR", work / "games"):
            live = tracker.LiveGame(tracker.load_game("fake"))
            self.assertTrue(live.try_attach(force=True))
            self.assertEqual(live.read_fields()["squad"], state["value"])
            live.detach()


if __name__ == "__main__":
    unittest.main()
