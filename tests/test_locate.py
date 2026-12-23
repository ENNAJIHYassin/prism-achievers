# SPDX-License-Identifier: GPL-3.0-or-later
"""Locate tests: a made-up 32-bit game with an invented layout (tests/native/squad_game.c).

Run: python -m unittest test_locate -v   (Linux, needs gcc with -m32 and numpy)
"""

import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

try:
    import numpy  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

from prism.core import tracker


def _can_build_32():
    if not (sys.platform.startswith("linux") and shutil.which("gcc") and HAVE_NUMPY):
        return False
    with tempfile.TemporaryDirectory() as d:
        return subprocess.run(["gcc", "-m32", "-O0", "-o", f"{d}/x", str(HERE / "native" / "squad_game.c")],
                              capture_output=True).returncode == 0


@unittest.skipUnless(_can_build_32(), "needs Linux, 32-bit gcc and numpy")
class LocateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.exe = self.work / "squadgame"
        subprocess.run(["gcc", "-m32", "-O0", "-o", str(self.exe), str(HERE / "native" / "squad_game.c")], check=True)
        (self.work / "games").mkdir()
        g = json.loads((HERE / "data" / "squad_game.json").read_text())
        # The made-up game keeps 0-100 health at +0x3a8, beside its max health and weapon.
        g["layout"]["objects"]["player"].update({
            "fields": {"weapon": ["0x310", "u32"], "max_hp": ["0x3a4", "f32"], "player_hp": ["0x3a8", "f32"]},
            "checks": [{"fields": ["max_hp", "player_hp"], "expr": "1 <= max_hp <= 100000 and 0 <= player_hp <= max_hp"}]})
        (self.work / "games" / "squadgame.json").write_text(json.dumps(g))
        self.lock = threading.Lock()

    def start(self, exe=None):
        p = subprocess.Popen([str(exe or self.exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        p.stdout.readline()
        self.addCleanup(lambda: (p.kill(), p.wait()))
        return p

    def send(self, p, cmd):
        with self.lock:
            p.stdin.write(cmd + "\n")
            p.stdin.flush()
            p.stdout.readline()

    def test_locate_wizard_then_live_unlocks(self):
        state = {"game": self.start(), "recruits": 3, "rounds": 0}

        def fake_ask(prompt):
            if prompt.startswith("How many squad members"):
                return str(state["recruits"])
            if prompt.startswith("How many squad slots"):
                return "4"
            if prompt.startswith("Matches?"):
                return "y"
            if "Press Enter when you're there" in prompt:
                self.send(state["game"], "quit")
                state["game"] = self.start()          # restart: every address changes
                self.send(state["game"], "reload")    # and objects get rebuilt once more
                return ""
            raise AssertionError(prompt)

        orig_anchor = tracker._ask_anchor

        def anchor_with_changes(game):
            state["rounds"] += 1
            if state["rounds"] == 3:                  # second check after the restart: squad changed
                self.send(state["game"], "recruits 2")
                state["recruits"] = 2
            return orig_anchor(game)

        args = mock.Mock(game="squadgame")
        with mock.patch.object(tracker.where, "WORK", self.work / "test-output"), \
             mock.patch.object(tracker, "GAMES_DIR", self.work / "games"), \
             mock.patch.object(tracker, "ask", side_effect=fake_ask), \
             mock.patch.object(tracker, "_ask_anchor", side_effect=anchor_with_changes), \
             mock.patch.object(tracker, "_log_to_file"), \
             mock.patch.object(tracker, "data_dir", return_value=self.work), \
             mock.patch("sys.stdout", new=open("/dev/null", "w")):
            tracker.cmd_locate(args)
            game = tracker.load_game("squadgame")
            f = game["fields"]
            self.assertTrue(f["recruits_active"]["verified"])
            self.assertEqual(f["recruits_active"]["offsets"][-1], "0x210")
            live = tracker.LiveGame(game)
            self.assertTrue(live.try_attach(force=True))
            vals = live.read_fields()
            live.detach()
            self.assertEqual((vals["recruits_active"], vals["leader_level"], vals["player_hp"]), (2, 4, 100.0))

            # Live tracking: events in the game unlock achievements within half a second.
            g = state["game"]

            def play():
                time.sleep(1.2)
                self.send(g, "leader 6")
                time.sleep(1.0)
                time.sleep(1.0)
            t = threading.Thread(target=play)
            t.start()
            tracker.run_tracker(game, None, notify_user=False, max_seconds=4.5)
            t.join()
            got = set(tracker.load_unlocks("squadgame"))
        self.assertIn("rising_leader", got)
        self.assertNotIn("top_leader", got)
        self.assertNotIn("objective", got)   # mission flags aren't mapped by locate yet

    def test_moved_objects_are_found_by_probing(self):
        """A build where the player and stats objects sit elsewhere than the notes say."""
        (self.work / "pc").mkdir()
        exe = self.work / "pc" / "squadgame"
        subprocess.run(["gcc", "-m32", "-O0", "-DPC_SHIFT", "-o", str(exe), str(HERE / "native" / "squad_game.c")],
                       check=True)
        state = {"game": self.start(exe), "hp_steps": 0, "kill_steps": 0}
        asked = []

        def fake_ask(prompt):
            asked.append(prompt)
            if prompt.startswith("How many squad members"):
                return "3"
            if prompt.startswith("How many squad slots"):
                return "4"
            if prompt.startswith("Make your health change"):
                state["hp_steps"] += 1
                if state["hp_steps"] % 2:
                    self.send(state["game"], "hurt 7")
                    return "-"
                return "="
            if prompt.startswith("Kill an enemy"):
                state["kill_steps"] += 1
                if state["kill_steps"] % 2:
                    self.send(state["game"], "kill")
                    return "+"
                return "="
            if prompt.startswith("Matches?"):
                return "y"
            if "Press Enter when you're there" in prompt:
                self.send(state["game"], "quit")
                state["game"] = self.start(exe)
                self.send(state["game"], "reload")
                return ""
            raise AssertionError(prompt)

        args = mock.Mock(game="squadgame")
        with mock.patch.object(tracker.where, "WORK", self.work / "test-output"), \
             mock.patch.object(tracker, "GAMES_DIR", self.work / "games"), \
             mock.patch.object(tracker, "ask", side_effect=fake_ask), \
             mock.patch.object(tracker, "_log_to_file"), \
             mock.patch("sys.stdout", new=open("/dev/null", "w")):
            tracker.cmd_locate(args)
            game = tracker.load_game("squadgame")
        f = game["fields"]
        self.assertTrue(f["player_hp"]["verified"], f["player_hp"])
        self.assertTrue(f["mission_kills"]["verified"], f["mission_kills"])
        self.assertFalse(f["level_id"].get("verified"))      # garbage there: left alone
        self.assertFalse(f["objective_flag"].get("verified"))
        objs = game["layout"]["objects"]
        self.assertEqual(objs["world"]["links"]["player"], "0x174")
        self.assertEqual(objs["player"]["fields"]["player_hp"][0], "0x3b8")
        self.assertEqual(objs["squad"]["links"]["stats"], "0xac")
        live = tracker.LiveGame(game)
        self.assertTrue(live.try_attach(force=True))
        vals = live.read_fields()
        self.send(state["game"], "kill")
        self.send(state["game"], "hurt 20")
        after = live.read_fields()
        live.detach()
        self.assertEqual((vals["recruits_active"], vals["player_hp"], vals["mission_kills"]), (3, 100.0, 0))
        self.assertEqual((after["player_hp"], after["mission_kills"]), (80.0, 1))

    def test_hunt_from_an_address_found_in_cheat_engine(self):
        """hunt --address: skip the scan, keep the restart test, and fill the player's other fields."""
        (self.work / "pc").mkdir()
        exe = self.work / "pc" / "squadgame"
        subprocess.run(["gcc", "-m32", "-O0", "-DPC_SHIFT", "-o", str(exe), str(HERE / "native" / "squad_game.c")],
                       check=True)
        g = json.loads((self.work / "games" / "squadgame.json").read_text())
        for name, off in (("player_hp", "0x3b8"), ("max_hp", "0x3b4"), ("weapon", "0x320")):
            g["layout"]["objects"]["player"]["fields"][name][0] = off      # what Cheat Engine showed us
        (self.work / "games" / "squadgame.json").write_text(json.dumps(g))
        state = {"game": self.start(exe)}
        with self.lock:
            state["game"].stdin.write("where\n")
            state["game"].stdin.flush()
            addr = state["game"].stdout.readline().strip()

        def fake_ask(prompt):
            if "go somewhere else in the game first" in prompt:
                self.send(state["game"], "reload")
                return ""
            if "Press Enter when you're there" in prompt:
                self.send(state["game"], "quit")
                state["game"] = self.start(exe)
                return ""
            if prompt.strip().startswith("Now change it"):
                self.send(state["game"], "hurt 5")
                return "-"
            if prompt.startswith("Another check"):
                return ""
            raise AssertionError(prompt)

        args = mock.Mock(game="squadgame", field="player_hp", type=None, validate=False, address=addr)
        with mock.patch.object(tracker.where, "WORK", self.work / "test-output"), \
             mock.patch.object(tracker, "GAMES_DIR", self.work / "games"), \
             mock.patch.object(tracker, "ask", side_effect=fake_ask), \
             mock.patch.object(tracker, "_log_to_file"), \
             mock.patch("sys.stdout", new=open(self.work / "hunt_out.txt", "w")):
            tracker.cmd_hunt(args)
            game = tracker.load_game("squadgame")
        f = game["fields"]
        self.assertTrue(f["player_hp"]["verified"], (self.work / "hunt_out.txt").read_text())
        self.assertTrue(f["max_hp"]["verified"])
        live = tracker.LiveGame(game)
        self.assertTrue(live.try_attach(force=True))
        vals = live.read_fields()
        live.detach()
        self.assertEqual((vals["max_hp"], vals["weapon"]), (100.0, 4))
        self.assertLess(vals["player_hp"], 100.0)


class Readout(unittest.TestCase):
    def test_an_unreadable_flag_is_shown_not_counted(self):
        vals = {"kills": 3, "bridge_flag": 1, "tower_flag": 0, "gate_flag": None}
        out = io.StringIO()
        with mock.patch("prism.authoring.locate.field_paths", return_value={}), \
             mock.patch("prism.authoring.locate.read_all", return_value=vals), \
             contextlib.redirect_stdout(out):
            tracker._show_readout(None, {}, None)
        self.assertRegex(out.getvalue(), r"gate_flag\s+None")
        self.assertIn("objectives done: 1 of 2 (bridge_flag)", out.getvalue())


if __name__ == "__main__":
    unittest.main()
