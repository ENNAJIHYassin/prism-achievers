# SPDX-License-Identifier: GPL-3.0-or-later
"""GameMaker reader: data.win parsing, signature scan, derived fields and the gold-spent counter."""
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from prism.readers import gamemaker
from prism.core import tracker

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PATTERN = "E8 ?? ?? ?? ?? 8B 0D ?? ?? ?? ?? 3B C8 75 1A 6A 01 68 ?? ?? ?? ?? E8"


def make_data_win(path: Path, rooms: list[str]) -> None:
    """A minimal data.win: FORM > GEN8 (padding) + ROOM chunk + STRG chunk holding the names."""
    strg, refs = bytearray(), []
    base_strg = 8 + 8 + 4 + 8 + 4 + 4 * len(rooms) + 4 * len(rooms) + 8
    for name in rooms:
        b = name.encode()
        refs.append(base_strg + len(strg) + 4)
        strg += struct.pack("<I", len(b)) + b + b"\0"
    room_start = 8 + 8 + 4 + 8
    entries_at = room_start + 4 + 4 * len(rooms)
    room = struct.pack("<I", len(rooms)) + b"".join(struct.pack("<I", entries_at + 4 * i) for i in range(len(rooms)))
    room += b"".join(struct.pack("<I", r) for r in refs)
    body = b"GEN8" + struct.pack("<I", 4) + b"\0" * 4 + b"ROOM" + struct.pack("<I", len(room)) + room
    body += b"STRG" + struct.pack("<I", len(strg)) + bytes(strg)
    path.write_bytes(b"FORM" + struct.pack("<I", len(body)) + body)


class DataWinTests(unittest.TestCase):
    def test_room_names(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "data.win"
            make_data_win(p, ["room_start", "room_ruins1", "room_ruins2"])
            self.assertEqual(gamemaker.room_names(p), ["room_start", "room_ruins1", "room_ruins2"])

    def test_pattern(self):
        rx = gamemaker.pattern_regex("E8 ?? 8B")
        self.assertTrue(rx.search(b"\x00\xe8\x99\x8b"))
        self.assertFalse(rx.search(b"\xe8\x99\x8c"))


@unittest.skipUnless(sys.platform.startswith("linux"), "uses /proc and gcc -m32")
class LiveGameMakerTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        exe = self.work / "UNDERTALE.exe"
        subprocess.run(["gcc", "-m32", "-O0", "-o", str(exe), str(HERE / "native" / "gm_like.c")], check=True)
        make_data_win(self.work / "data.win", ["room_start", "room_ruins1", "room_ruins_mousehole", "room_tundra1"])
        self.addr_file = self.work / "vars.txt"
        self.game_proc = subprocess.Popen([str(exe), str(self.addr_file)], stdin=subprocess.PIPE,
                                          stdout=subprocess.PIPE, text=True)
        self.game_proc.stdout.readline()
        self.addCleanup(self.game_proc.kill)
        g = json.loads((ROOT / "sets" / "undertale.json").read_text())
        g["gamemaker"]["versions"] = {gamemaker.file_md5(self.work / "data.win"): "v1.08"}
        for name, f in g["fields"].items():   # the stand-in keeps gold/items at an address it writes out
            if name == "gold_live":
                f.update({"address_file": str(self.addr_file), "offsets": ["0x0"]})
            elif name.startswith("item_") and name[5:].isdigit():
                f.update({"address_file": str(self.addr_file), "offsets": [hex(16 * (1 + int(name[5:])))]})
        for a in g["achievements"]:
            if a["id"] == "mouse":
                a["condition"]["value"] = ["room_ruins_mousehole"]
        self.game = g

    def send(self, cmd):
        self.game_proc.stdin.write(cmd + "\n")
        self.game_proc.stdin.flush()
        self.game_proc.stdout.readline()

    def test_reader_and_achievements(self):
        live = tracker.LiveGame(self.game)
        self.assertTrue(live.try_attach(force=True))
        self.assertEqual(live.version, "v1.08")
        self.send("room 1"); self.send("gold 50")
        v = live.read_fields()
        self.assertEqual((v["room_id"], v["room_name"], v["gold_live"], v["item_count"]), (1, "room_ruins1", 50.0, 0))
        self.send("item 0 3"); self.send("item 1 7")
        self.assertEqual(live.read_fields()["item_count"], 2)
        live.detach()

        data = self.work / "data"
        data.mkdir()

        def play():
            time.sleep(1.0); self.send("gold 40")            # spend 10G in a shop: Dognation 1-2 (2G, 6G)
            time.sleep(1.0); self.send("room 2")             # the mouse hole
            time.sleep(1.0); self.send("room 3"); self.send("gold 5")   # loading elsewhere: not spending
        import threading
        t = threading.Thread(target=play); t.start()
        with mock.patch.object(tracker, "data_dir", return_value=data), \
             mock.patch("sys.stdout", new=open(os.devnull, "w")):
            tracker.run_tracker(self.game, None, notify_user=False, max_seconds=4.5)
        t.join()
        got = set(json.loads((data / "undertale.unlocks.json").read_text()))
        self.assertTrue({"mouse", "dognation_1", "dognation_2"} <= got, got)
        self.assertNotIn("lots_of_ideas", got)        # items count from undertale.ini (UndertaleItems), not held items
        self.assertNotIn("dognation_3", got)          # 12G needed; only 10G was really spent
        self.assertEqual(json.loads((data / "undertale.counters.json").read_text())["gold_spent"], 10)


class UndertaleItems(unittest.TestCase):
    """The console's item trophies count every pickup in undertale.ini General.BC (scr_itemget in data.win,
    capped at 4). The PC game writes it too, so the rule reads it straight from the file."""
    def unlocked(self, ini_text):
        g = tracker.load_game("undertale")
        d = Path(tempfile.mkdtemp())
        (d / "undertale.ini").write_text(ini_text)
        st = tracker.State(g, tracker.read_save_sources(g, d), None, None)
        st.unlocked = set()
        return {a["id"] for a in g["achievements"] if tracker.evaluate(a["condition"], st)}

    def test_items_from_the_games_own_counter(self):
        got = self.unlocked('[General]\nName="ALEX"\nBC="2.000000"\n')
        self.assertEqual(got & {"lots_of_ideas", "like_getting_items", "or_getting_more_items", "out_of_ideas"},
                         {"lots_of_ideas", "like_getting_items"})
        self.assertIn("out_of_ideas", self.unlocked('[General]\nBC="4.000000"\n'))
        self.assertNotIn("lots_of_ideas", self.unlocked('[General]\nName="ALEX"\n'))


if __name__ == "__main__":
    unittest.main()
