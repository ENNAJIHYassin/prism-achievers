# SPDX-License-Identifier: GPL-3.0-or-later
import tempfile
import unittest
from pathlib import Path

from prism.core import tracker
from prism.readers import unreal_log

SESSION = """Log: Log file open, 11/27/26 19:10:00
Log: Level is Level MapMenu.MyLevel
Log: 1000.0ms Unloading: Package MapMenu
Log: Level is Level Plage01.MyLevel
ScriptLog: Goal number 0 validated.
ScriptLog: Killed Plage01.Tueur1Controller0 Plage01.XIIIPlayerController1
ScriptLog: Killed Plage01.XIIIPlayerController1 Plage01.IAController6
ScriptLog: Goal number 1 validated.
ScriptLog: ProcessServerTravel: banque01.unr
Log: 61000.0ms Unloading: Package Plage01
Log: Level is Level Banque01.MyLevel
ScriptLog: Killed Banque01.XIIIPlayerController2 Banque01.XIIIPlayerController2
"""


def log_dir(text: str) -> Path:
    d = Path(tempfile.mkdtemp())
    (d / "XIII.log").write_bytes(text.encode("latin-1"))
    return d


class Log(unittest.TestCase):
    def test_fields(self):
        out, _ = unreal_log.parse(SESSION)
        self.assertEqual(out["session"], "11/27/26 19:10:00")
        self.assertEqual(out["map"], "banque01")
        self.assertEqual(out["done:plage01"], 1)
        self.assertNotIn("done:banque01", out)
        self.assertEqual((out["goal:plage01:0"], out["goal:plage01:1"]), (1, 1))
        self.assertEqual(out["deaths"], 2)
        self.assertEqual(out["secs:plage01"], 60.0)
        self.assertEqual(out["credits"], 0)
        self.assertEqual((out["kills"], out["kills:plage01"], out["kills:banque01"]), (1, 1, 0))

    def test_menu_quit_is_not_finishing(self):
        out, _ = unreal_log.parse("Log: Level is Level Sanc03.MyLevel\nLog: Browse: MapMenu?Name=XIII\n"
                                  "Log: Level is Level MapMenu.MyLevel\n")
        self.assertNotIn("done:sanc03", out)

    def test_reads_only_new_lines_and_restarts(self):
        d = log_dir(SESSION[:200])
        p = d / "XIII.log"
        first = unreal_log.flat(p)
        with open(p, "ab") as f:
            f.write(SESSION[200:].encode("latin-1") + b"ScriptLog: ProcessServerTravel: toi")   # half a line
        grown = unreal_log.flat(p)
        self.assertEqual(grown["deaths"], 2)
        self.assertNotIn("done:banque01", grown)
        self.assertLessEqual(first.get("deaths", 0), 2)
        p.write_bytes(b"Log: Log file open, 11/28/26 10:00:00\n")                           # game restarted
        self.assertEqual(unreal_log.flat(p)["deaths"], 0)

    def test_log_backup_adds_deaths_up_over_sessions(self):
        g = tracker.load_game("xiii")
        counters = {}
        for n, session in enumerate(["11/27/26 19:10:00", "11/28/26 10:00:00"]):
            text = SESSION.replace("11/27/26 19:10:00", session)
            saves = tracker.read_save_sources(g, log_dir(text))
            tracker.update_counters(g, counters, None, None, saves)
            tracker.update_counters(g, counters, None, None, saves)      # same log again: no double count
        self.assertEqual(counters["deaths_total_log"], 4)                 # the backup, when memory can't be read
        st = tracker.State(g, saves, {}, None)
        st.counters = counters
        st.unlocked = set()
        got = {a["id"] for a in g["achievements"] if tracker.evaluate(a["condition"], st)}
        self.assertEqual(got, {"pass_out"})

    def test_credits(self):
        g = tracker.load_game("xiii")
        saves = tracker.read_save_sources(g, log_dir(SESSION + "Log: Level is Level Mapcredits.MyLevel\n"))
        st = tracker.State(g, saves, {}, None)
        st.unlocked = set()
        self.assertTrue(tracker.evaluate(next(a for a in g["achievements"] if a["id"] == "that_was_easy")["condition"], st))


if __name__ == "__main__":
    unittest.main()
