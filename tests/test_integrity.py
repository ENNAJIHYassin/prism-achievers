# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for integrity.py: what the app reports around a game for the website's cheat checks."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from prism.core import integrity


class CheatTools(unittest.TestCase):
    def test_known_tools_and_trainers(self):
        names = ["explorer.exe", "cheatengine-x86_64-sse4-avx2.exe", "wemod.exe", "oblivion v1.2 plus 12 trainer.exe",
                 "steam.exe", "scanmem", "prismachievers.exe", "obse_loader.exe"]
        self.assertEqual(integrity.cheat_tools(names),
                         ["cheatengine-x86_64-sse4-avx2.exe", "oblivion v1.2 plus 12 trainer.exe", "scanmem", "wemod.exe"])

    def test_nothing_running(self):
        self.assertEqual(integrity.cheat_tools(["steam.exe", "undertale.exe"]), [])


class Snapshot(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.lib = self.root / "lib"
        game = self.lib / "steamapps" / "common" / "Oblivion"
        (game / "Data" / "OBSE" / "Plugins").mkdir(parents=True)
        (game / "Data" / "OBSE" / "Plugins" / "EngineBugFixes.dll").write_bytes(b"x")
        (game / "Data" / "OBSE" / "Plugins" / "readme.txt").write_text("not a plugin")
        (game / "Oblivion.exe").write_bytes(b"MZ" + b"\0" * 1000)
        # The Proton prefix's AppData/Local (Steam Deck / Linux).
        local = self.lib / "steamapps" / "compatdata" / "22330" / "pfx" / "drive_c" / "users" / "steamuser" / "AppData" / "Local"
        (local / "Oblivion").mkdir(parents=True)
        (local / "Oblivion" / "Plugins.txt").write_text(
            "# This file is used to tell Oblivion which data files to load.\n\nOblivion.esm\nDLCShiveringIsles.esp\n*Cheat Chest.esp\n")
        self.game = {"id": "oblivion", "integrity": json.loads(
            (Path(__file__).resolve().parent.parent / "tools" / "data" / "integrity_oblivion.json").read_text())["integrity"]}
        self.data = self.root / "data"
        self.data.mkdir()

    def snap(self, names=()):
        return integrity.snapshot(self.game, self.data, libraries=[self.lib], process_names=list(names))

    def test_finds_plugins_dlls_and_hashes(self):
        env = self.snap(["cheatengine-x86_64.exe"])
        self.assertEqual(env["tools"], ["cheatengine-x86_64.exe"])
        self.assertEqual(env["plugins"], ["Oblivion.esm", "DLCShiveringIsles.esp", "Cheat Chest.esp"])
        self.assertEqual(env["dlls"], ["EngineBugFixes.dll"])
        self.assertEqual(len(env["files"]["exe"]), 64)

    def test_hash_is_cached_until_the_file_changes(self):
        first = self.snap()["files"]["exe"]
        self.assertEqual(len(json.loads((self.data / "integrity_cache.json").read_text())), 1)
        self.assertEqual(self.snap()["files"]["exe"], first)
        exe = self.lib / "steamapps" / "common" / "Oblivion" / "Oblivion.exe"
        exe.write_bytes(b"MZ patched" + b"\0" * 2000)
        self.assertNotEqual(self.snap()["files"]["exe"], first)

    def test_a_game_without_rules_only_reports_tools(self):
        self.assertEqual(integrity.snapshot({"id": "x"}, self.data, libraries=[self.lib], process_names=["wemod.exe"]),
                         {"tools": ["wemod.exe"]})

    def test_missing_files_are_left_out(self):
        env = integrity.snapshot({"id": "x", "integrity": {"plugin_lists": ["{steam_app:Nope}/Plugins.txt"],
                                  "file_paths": {"exe": ["{steam_app:Nope}/a.exe"]}}},
                                 self.data, libraries=[self.lib], process_names=[])
        self.assertEqual(env, {"tools": []})

    def test_plain_paths(self):
        p = self.root / "Plugins.txt"
        p.write_text("A.esm\n")
        env = integrity.snapshot({"id": "x", "integrity": {"plugin_lists": [str(p)]}}, self.data, libraries=[], process_names=[])
        self.assertEqual(env["plugins"], ["A.esm"])


class Heartbeats(unittest.TestCase):
    def test_uploader_sends_the_report_and_survives_a_broken_one(self):
        from prism.core import sync
        sent = []
        orig = sync.heartbeat
        sync.heartbeat = lambda d, g, env=None, timeout=10.0, trail=None: sent.append((g, env)) or True
        try:
            up = sync.Uploader(Path(tempfile.mkdtemp()), log=lambda m: None)
            up.set_playing("oblivion", True, env_fn=lambda: {"tools": []})
            up.set_playing("undertale", True, env_fn=lambda: 1 / 0)
            up._heartbeats()
        finally:
            sync.heartbeat = orig
        self.assertEqual(sorted(sent, key=lambda x: x[0]), [("oblivion", {"tools": []}), ("undertale", None)])


if __name__ == "__main__":
    unittest.main()
