# SPDX-License-Identifier: GPL-3.0-or-later
"""DDLC: the persistent file, the live engine's rules (poem game, weekend), the Python 2.7 reader's
helpers and the set itself. The live reader was tried on the real game (Linux 32-bit build); set
DDLC_PYTHON to a Python 2.7 binary (e.g. DDLC's lib/linux-x86_64/python, with its libpython next to
it) to also read a running interpreter here."""
from __future__ import annotations

import os
import pickle
import subprocess
import sys
import tempfile
import time
import types
import unittest
import zlib
from pathlib import Path
from unittest import mock

from prism.readers import ddlc_live
from prism.core import memreader
from prism.readers import renpy_live
from prism.readers import renpy_persistent
from prism.core import tracker


def _fake_persistent_file(path: Path, **fields):
    """A persistent file the way Ren'Py writes one: a zlib'd pickle of renpy.persistent.Persistent."""
    mods = {}
    for name in ("renpy", "renpy.persistent", "renpy.python"):
        mods[name] = types.ModuleType(name)
    Persistent = type("Persistent", (object,), {"__module__": "renpy.persistent"})
    RevertableList = type("RevertableList", (list,), {"__module__": "renpy.python"})
    Persistent.__qualname__, RevertableList.__qualname__ = "Persistent", "RevertableList"
    mods["renpy.persistent"].Persistent = Persistent
    mods["renpy.python"].RevertableList = RevertableList
    with mock.patch.dict(sys.modules, mods):
        p = Persistent()
        for k, v in fields.items():
            setattr(p, k, RevertableList(v) if isinstance(v, list) else v)
        path.write_bytes(zlib.compress(pickle.dumps(p, protocol=2)))


class PersistentFile(unittest.TestCase):
    def test_fields_seen_labels_and_changes(self):
        d = Path(tempfile.mkdtemp())
        _fake_persistent_file(d / "persistent", playthrough=3, clear=[True, False, True, False, False, True, False, False, False, False],
                              monika_kill=True, autoload="postcredits_loop", playername=b"Alex",
                              _seen_ever={"ch30_12": True, b"ch30_noskip": True, ("game/x.rpy", 1, 2): True},
                              _changed={"monika_kill": 1796300000.5})
        p = renpy_persistent.read(d / "persistent")
        self.assertEqual(p.get("playthrough"), 3)
        self.assertEqual(p.get("playername"), "Alex")
        self.assertEqual(p.seen, {"ch30_12", "ch30_noskip"})
        flat = ddlc_live.flat(d / "persistent")
        self.assertEqual((flat["act"], flat["scenes_yuri"], flat["scenes_natsuki"], flat["monika_deleted"],
                          flat["final_letter"], flat["true_ending"], flat["monika_topics"], flat["tried_skip"]),
                         (3, 2, 1, 1, 1, 0, 1, 1))
        self.assertEqual(flat["monika_deleted_at"], 1796300000.5)

    def test_damaged_file(self):
        d = Path(tempfile.mkdtemp())
        (d / "persistent").write_bytes(b"not a persistent file")
        self.assertIsNone(ddlc_live.flat(d / "persistent"))


class FakeRenpy:
    """Stands in for renpy_live.Renpy: the store and persistent as plain dicts."""
    def __init__(self):
        self.store_vars, self.p, self.seen = {}, {"playthrough": 0, "clear": [False] * 10}, set()

    def store(self):
        return 1

    def var(self, name):
        return self.store_vars.get(name)

    def pvar(self, name):
        return self.p.get(name)

    def pdict_get(self, name, key):
        return None

    def seen_labels(self, labels):
        return {x for x in labels if x in self.seen}


class Engine(unittest.TestCase):
    def setUp(self):
        self.rp = FakeRenpy()
        self.e = ddlc_live.Engine(None, rp=self.rp)
        self.t = 1000.0

    def tick(self, dt=0.5, **store):
        self.t += dt
        self.rp.store_vars.update(store)
        self.e._update(self.t)
        return self.e.values

    def poem(self, act, totals, seconds_per_word=1.0, chapter=1, choice="sayori", wait_first=0.0):
        self.rp.p["playthrough"] = act
        self.rp.store_vars.update(chapter=chapter, ch1_choice=choice)
        self.tick(progress=1, sPointTotal=0, nPointTotal=0, yPointTotal=0)
        if wait_first:
            self.tick(dt=wait_first)
        for n in range(2, 21):
            self.tick(dt=seconds_per_word, progress=n)
        s, n, y = totals
        self.tick(dt=seconds_per_word, progress=21, sPointTotal=s, nPointTotal=n, yPointTotal=y)
        return self.tick()

    def test_perfect_with_the_chapter_one_bonus(self):
        v = self.poem(0, (65, 30, 40), choice="sayori")      # 60 + 5 for being the chapter 1 pick
        self.assertEqual((v["perfect_sayori"], v["perfect_natsuki"], v["fast_poem"]), (1, 0, 0))

    def test_bonus_points_dont_make_a_perfect_poem(self):
        v = self.poem(0, (60, 30, 40), choice="sayori")       # 55 of her words + 5 bonus
        self.assertEqual(v["perfect_sayori"], 0)

    def test_perfect_in_act_two_and_fast(self):
        v = self.poem(2, (40, 60, 30), seconds_per_word=0.5)
        self.assertEqual((v["perfect_natsuki"], v["fast_poem"]), (1, 1))

    def test_music_loop(self):
        v = self.poem(2, (40, 30, 30), wait_first=124)
        self.assertEqual(v["poetry_slam"], 1)
        v = self.poem(3, (0, 0, 0), wait_first=124)            # Act 3's music is other: doesn't count
        self.assertEqual(v["perfect_monika"], 1)

    def test_poem_already_open_when_tracking_starts(self):
        self.rp.p["playthrough"] = 0
        for n in range(8, 21):
            self.tick(progress=n)
        v = self.tick(progress=21, sPointTotal=40)
        v = self.tick()
        self.assertEqual(v["fast_poem"], 0)                   # no start seen: no time

    def test_weekend(self):
        self.rp.p["yuri_kill"] = 3
        self.tick()
        self.rp.p["yuri_kill"] = 1440
        self.assertEqual(self.tick()["weekend_unbroken"], 1)

    def test_weekend_after_a_restart(self):
        self.rp.p["yuri_kill"] = 460                          # +200 on each restart: started earlier
        self.tick()
        self.rp.p["yuri_kill"] = 1440
        self.assertEqual(self.tick()["weekend_unbroken"], 0)

    def test_kept_values(self):
        self.rp.p.update(playthrough=4, clear=[True] * 9 + [False], monika_reload=5, autoload="postcredits_loop",
                         clearall=True, seen_eyes=True)
        self.rp.seen = {f"ch30_{n}" for n in range(1, 18)} | {"ch30_noskip"}
        v = self.tick()
        self.assertEqual((v["act"], v["scenes_sayori"], v["true_ending"], v["monika_topics"], v["tried_skip"]),
                         (4, 3, 1, 16, 1))                    # ch30_14 is never a topic


class Launcher(unittest.TestCase):
    def test_python_in_a_child_process_found_later(self):
        # Windows: DDLC.exe is a launcher; lib/windows-i686/DDLC.exe loads Python a moment later.
        class Proc:
            pointer_size = 4

            def __init__(self, pid):
                self.pid, self.closed = pid, False

            def modules(self):
                return []

            def close(self):
                self.closed = True
        parent, child = Proc(1), Proc(2)
        started = {"python": False}

        class Stub(FakeRenpy):
            def __init__(self, proc):
                if proc is parent or not started["python"]:
                    raise renpy_live.NotRenpy("no Python 2.7 in this process")
                super().__init__()
        with mock.patch.object(renpy_live, "Renpy", Stub), \
                mock.patch.object(memreader, "descendants", return_value=[2]), \
                mock.patch.object(memreader, "open_process", return_value=child):
            e = ddlc_live.Engine(parent)
            self.assertFalse(e.ok)
            started["python"] = True
            e._next_try = 0
            e.read("act")
            self.assertTrue(e.ok)
            self.assertIs(e._own, child)


class Python27Helpers(unittest.TestCase):
    def test_python2_str_hash(self):
        self.assertEqual(renpy_live._python_hash(b"", 64), 0)
        self.assertEqual(renpy_live._python_hash(b"a", 64), 12416037344)      # Python 2.7, 64-bit
        self.assertEqual(renpy_live._python_hash(b"a", 32), -468864544)       # Python 2.7, 32-bit

    def test_interpreter_head_from_code(self):
        class Code:
            pointer_size = 4

            def __init__(self, base, code):
                self.base, self.code = base, code + b"\0" * 64

            def read(self, a, n):
                return self.code[a - self.base:a - self.base + n]
        win = Code(0x1E109910, bytes.fromhex("a178dc241ec3"))
        self.assertEqual(renpy_live._decode_head(win, 0x1E109910, 4), 0x1E24DC78)
        x64 = Code(0x1000, bytes.fromhex("488b0511223344c3"))
        self.assertEqual(renpy_live._decode_head(x64, 0x1000, 8), 0x1007 + 0x44332211)
        i686 = Code(0xFB4E0, bytes.fromhex("e800000000" "81c10f9b0500" "55" "89e5" "5d" "8b81ec300300" "c3"))
        self.assertEqual(renpy_live._decode_head(i686, 0xFB4E0, 4), 0xFB4E5 + 0x59B0F + 0x330EC)


class Set(unittest.TestCase):
    def setUp(self):
        self.g = tracker.ensure_master(tracker.load_game("ddlc"))

    def unlocked(self, save_dir, counters=None):
        saves = tracker.read_save_sources(self.g, save_dir)
        st = tracker.State(self.g, saves, None, None)
        st.unlocked, st.counters = set(), counters if counters is not None else {}
        tracker.update_counters(self.g, st.counters, None, None, saves)
        return {a["id"] for a in self.g["achievements"] if tracker.evaluate(a["condition"], st)}

    def test_set(self):
        a = self.g["achievements"]
        self.assertEqual(len(a), 20)
        self.assertEqual(sum(1 for x in a if x.get("origin") == "DDLC Plus (Steam)"), 12)
        self.assertEqual(sum(1 for x in a if x.get("origin") == "Prism Achievers"), 7)

    def test_from_the_persistent_file(self):
        d = Path(tempfile.mkdtemp())
        _fake_persistent_file(d / "persistent", playthrough=4, clear=[True, True, False, False, True] + [False] * 5,
                              monika_kill=True, monika_reload=5, autoload="postcredits_loop",
                              _seen_ever={f"ch30_{n}": True for n in range(1, 20)}, _changed={"monika_kill": 5.0})
        got = self.unlocked(d)
        self.assertTrue({"start_a_new_game", "ruin_everything", "never_be_real", "thank_you", "parfait_girls",
                         "i_missed_you"} <= got, got)
        self.assertFalse({"dan_says_hi", "portrait_of_markov", "two_stocked", "perfect_sayori"} & got)

    def test_two_stocked_counts_playthroughs_not_reads(self):
        d = Path(tempfile.mkdtemp())
        counters = {}
        _fake_persistent_file(d / "persistent", playthrough=4, monika_kill=True, _changed={"monika_kill": 5.0})
        self.unlocked(d, counters)
        self.assertNotIn("two_stocked", self.unlocked(d, counters))       # the same deletion, read again
        _fake_persistent_file(d / "persistent", playthrough=4, monika_kill=True, _changed={"monika_kill": 9.0})
        self.assertIn("two_stocked", self.unlocked(d, counters))           # after a reset: a new one


@unittest.skipUnless(os.environ.get("DDLC_PYTHON") and sys.platform.startswith("linux"), "set DDLC_PYTHON to a Python 2.7")
class LiveInterpreter(unittest.TestCase):
    """Reads a real Python 2.7 that sets up a store and persistent like Ren'Py's."""
    SCRIPT = r'''
import sys
class Persistent(object): pass
class RevertableList(list): pass
store = type(sys)("store"); sys.modules["store"] = store
p = Persistent(); p.playthrough = 3; p.monika_reload = 5; p.clear = RevertableList([True] * 3 + [False] * 7)
p._seen_ever = dict((u"ch30_%d" % n, True) for n in range(1, 21)); p._seen_ever[u"ch30_noskip"] = True
for i in range(3000): p._seen_ever[(u"game/x.rpy", 1, i)] = True
p._changed = {"monika_kill": 5.0}; p.monika_kill = True
store.persistent = p; store.progress = 21; store.sPointTotal = 60.0
for i in range(2000): setattr(store, "v%d" % i, i)
sys.stdout.write("ready\n"); sys.stdout.flush(); sys.stdin.read()
'''

    def test_reads_store_and_persistent(self):
        exe = Path(os.environ["DDLC_PYTHON"])
        proc = subprocess.Popen([str(exe), "-S", "-E", "-c", self.SCRIPT], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, env={**os.environ, "LD_LIBRARY_PATH": str(exe.parent)})
        self.addCleanup(proc.kill)
        self.assertEqual(proc.stdout.readline().strip(), b"ready")
        e = ddlc_live.Engine(memreader.open_process(proc.pid, 4))       # finds the right pointer size itself
        self.assertTrue(e.ok, e.error)
        self.assertEqual((e.read("act"), e.read("monika_reload"), e.read("monika_topics"), e.read("tried_skip"),
                          e.read("scenes_natsuki"), e.read("monika_deleted_at")), (3, 5, 19, 1, 2, 5.0))
        self.assertEqual((e.rp.var("progress"), e.rp.var("sPointTotal"), e.rp.var("v1999")), (21, 60.0, 1999))


if __name__ == "__main__":
    unittest.main()
