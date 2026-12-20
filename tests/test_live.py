# SPDX-License-Identifier: GPL-3.0-or-later
"""Live memory tests: read a real running process. Run: python -m unittest test_live -v"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from prism.core import memreader
from prism.core import tracker

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

# A child process that holds known values behind a pointer and lets us change them.
TARGET = r"""
import ctypes, sys, time
class S(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_float), ("flag", ctypes.c_uint8)]
s = S(7, 2.5, 0)
root = ctypes.c_void_p(ctypes.addressof(s))
print(hex(ctypes.addressof(root)), flush=True)
for line in sys.stdin:
    cmd = line.split()
    if cmd[0] == "a": s.a = int(cmd[1])
    elif cmd[0] == "flag": s.flag = int(cmd[1])
    elif cmd[0] == "null": root.value = 0
    print("ok", flush=True)
"""


class LiveMemoryTests(unittest.TestCase):
    def setUp(self):
        self.proc = subprocess.Popen([sys.executable, "-c", TARGET], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, text=True)
        self.root = int(self.proc.stdout.readline(), 16)
        self.mem = memreader.open_process(self.proc.pid, 8)

    def tearDown(self):
        self.mem.close()
        self.proc.kill()
        self.proc.wait()

    def send(self, line):
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()
        self.proc.stdout.readline()

    def test_pointer_chain(self):
        addr = self.mem.resolve(self.root, [0, 0])
        self.assertEqual(self.mem.read_value(addr, "u32"), 7)
        self.assertAlmostEqual(self.mem.read_value(self.mem.resolve(self.root, [0, 4]), "f32"), 2.5)

    def test_sees_changes_live(self):
        self.send("a 42")
        self.assertEqual(self.mem.read_value(self.mem.resolve(self.root, [0, 0]), "u32"), 42)

    def test_null_pointer_means_not_ready(self):
        self.send("null")
        self.assertIsNone(self.mem.resolve(self.root, [0, 0]))

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux /proc/maps")
    def test_module_base_is_a_loaded_binary(self):
        name = Path(os.path.realpath(sys.executable)).name
        base = self.mem.module_base(name)
        self.assertIsNotNone(base, f"{name} not found in maps")
        self.assertEqual(self.mem.read(base, 4), b"\x7fELF")

    def test_process_gone(self):
        self.proc.kill()
        self.proc.wait()
        with self.assertRaises(memreader.ProcessGone):
            self.mem.read(self.root, 8)

    def test_find_process_by_script_name(self):
        if not sys.platform.startswith("linux"):
            self.skipTest("script-name matching is a Linux feature")
        p = subprocess.Popen([sys.executable, str(ROOT / "tools" / "demo_game.py"), "0.2"],
                             stdout=subprocess.DEVNULL)
        try:
            time.sleep(0.3)
            self.assertEqual(memreader.find_process(["demo_game.py"]), p.pid)
        finally:
            p.kill()
            p.wait()


class RuleTests(unittest.TestCase):
    def setUp(self):
        self.game = {"id": "t", "name": "T", "fields": {"boss": {"src": "memory", "verified": True},
                                                         "kills": {"src": "memory", "verified": True}},
                     "achievements": []}

    def ev(self, cond, cur, prev):
        return tracker.evaluate(cond, tracker.State(self.game, {}, cur, prev))

    def test_transition_fires_only_on_change(self):
        c = {"field": "boss", "from": 0, "to": 1}
        self.assertTrue(self.ev(c, {"boss": 1}, {"boss": 0}))
        self.assertFalse(self.ev(c, {"boss": 1}, {"boss": 1}))   # already dead when we attached
        self.assertFalse(self.ev(c, {"boss": 1}, None))          # first check: no history yet

    def test_increased(self):
        c = {"field": "kills", "op": "increased"}
        self.assertTrue(self.ev(c, {"kills": 3}, {"kills": 2}))
        self.assertFalse(self.ev(c, {"kills": 3}, {"kills": 3}))

    def test_unreadable_value_never_unlocks(self):
        self.assertFalse(self.ev({"field": "kills", "op": ">=", "value": 0}, {"kills": None}, None))


class EndToEnd(unittest.TestCase):
    def test_demo_unlocks_everything_live(self):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(tracker, "data_dir", return_value=Path(d)):
            game = tracker.load_game("demo")
            child = subprocess.Popen([sys.executable, str(ROOT / "tools" / "demo_game.py"), "1.5"],
                                     stdout=subprocess.DEVNULL)
            with mock.patch("sys.stdout", new=open(os.devnull, "w")):
                tracker.run_tracker(game, None, notify_user=False, child=child, max_seconds=30)
            child.wait()
            got = set(tracker.load_unlocks("demo"))
            self.assertEqual(got, {"first_blood", "ten_down", "level_four", "close_call", "boss", "master"})

    @unittest.skipUnless(sys.platform.startswith("linux"), "uses sh as a stand-in launcher")
    def test_follows_launcher_to_real_game(self):
        """Like py.exe or Steam: the launched process starts the real game as a child."""
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(tracker, "data_dir", return_value=Path(d)):
            game = tracker.load_game("demo")
            child = subprocess.Popen(["sh", "-c", f'sleep 0.7; "{sys.executable}" "{ROOT / "tools" / "demo_game.py"}" 1.5; true'],
                                     stdout=subprocess.DEVNULL)
            with mock.patch("sys.stdout", new=open(os.devnull, "w")):
                tracker.run_tracker(game, None, notify_user=False, child=child, max_seconds=30)
            child.wait()
            self.assertEqual(set(tracker.load_unlocks("demo")),
                             {"first_blood", "ten_down", "level_four", "close_call", "boss", "master"})

    def test_templates_load(self):
        for f in (ROOT / "sets").glob("*.json"):
            g = json.loads(f.read_text())
            for a in g["achievements"]:
                tracker.uses_unverified(a["condition"], g)  # every field referenced exists


if __name__ == "__main__":
    unittest.main()


class WineModuleSpan(unittest.TestCase):
    """Under Wine/Proton only a PE file's header page is mapped from the file; the sections are
    anonymous mappings after it. The module span must come from SizeOfImage, or a signature
    scan (Undertale's room number) finds nothing. Found by running Undertale under Wine."""

    def test_span_uses_size_of_image(self):
        base = 0x400000
        header = bytearray(0x1000)
        header[:2] = b"MZ"
        header[0x3C:0x40] = (0x80).to_bytes(4, "little")
        header[0x80:0x84] = b"PE\0\0"
        header[0x80 + 24 + 56:0x80 + 24 + 60] = (0x63C000).to_bytes(4, "little")
        p = memreader.LinuxProcess.__new__(memreader.LinuxProcess)
        p._maps = lambda: iter([(base, base + 0x1000, "r-xp", "/games/ut/UNDERTALE.exe"),
                                (base + 0x1000, base + 0x3B5000, "r-xp", ""),
                                (0x7F000000, 0x7F001000, "r-xp", "/usr/lib/libc.so.6")])
        p.read = lambda a, n: bytes(header[a - base:a - base + n]) if base <= a < base + 0x1000 else b"\0" * n
        spans = {n: (lo, size) for n, lo, size in p.modules()}
        self.assertEqual(spans["UNDERTALE.exe"], (base, 0x63C000))
        self.assertEqual(spans["libc.so.6"], (0x7F000000, 0x1000))   # not a PE: maps decide
