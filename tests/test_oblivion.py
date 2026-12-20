# SPDX-License-Identifier: GPL-3.0-or-later
"""Oblivion: the save-file reader and the set's rules, on save files built here (no game needed)."""
from __future__ import annotations

import json
import os
import struct
import tempfile
import unittest
from pathlib import Path

from prism.readers import oblivion_save
from prism.core import tracker

ESM = 0x00000000


def bz(s: str) -> bytes:
    b = s.encode() + b"\0"
    return bytes([len(b)]) + b


def make_save(quests: dict[int, dict[int, bool]], factions: dict[int, int], plugins=("Oblivion.esm", "Knights.esp")) -> bytes:
    """A minimal version-125 save: header, plugins, empty global data, QUST and player NPC_ records."""
    head = struct.pack("<I", 7) + bz("Tester") + struct.pack("<H", 3) + bz("City Isle") + struct.pack("<fI", 1.5, 60000)
    head += b"\0" * 16 + struct.pack("<III", 8, 0, 0)            # save time, screenshot (no pixels)
    out = b"TES4SAVEGAME" + bytes([0, 125]) + b"\0" * 16 + struct.pack("<II", 125, len(head)) + head
    out += bytes([len(plugins)]) + b"".join(bytes([len(p)]) + p.encode() for p in plugins)
    # Faction irefs point into the FormIDs table: entry n is iref n.
    table = [0] + list(factions)
    records = b""
    for fid, stages in quests.items():
        data = bytes([len(stages)]) + b"".join(bytes([i, 1 if d else 0, 0]) for i, d in stages.items())
        records += struct.pack("<IBIBH", fid, 59, 0x10000000, 125, len(data)) + data
    data = struct.pack("<H", len(factions)) + b"".join(struct.pack("<Ib", n + 1, r) for n, r in enumerate(factions.values()))
    records += struct.pack("<IBIBH", 7, 35, 0x40, 125, len(data)) + data
    globals_ = struct.pack("<H", 0) + struct.pack("<H", 0) * 4 + struct.pack("<II", 0, 0) + struct.pack("<H", 0) * 4
    fixed = 4 + 4 + 16 + 16                                     # offset, count, ids, cell+xyz
    offset = len(out) + fixed + len(globals_) + len(records) + 4
    out += struct.pack("<II", offset, len(quests) + 1) + b"\0" * 32 + globals_ + records + struct.pack("<I", 0)
    out += struct.pack("<I", len(table)) + b"".join(struct.pack("<I", t) for t in table) + struct.pack("<I", 0)
    return out


class Reader(unittest.TestCase):
    def test_stages_and_ranks(self):
        b = make_save({0x0001E723: {84: True, 88: True, 90: False}, 0x01002D41: {5: True}},
                      {0x0002228F: 3, 0x00024164: -1})
        s = oblivion_save.parse(b)
        self.assertEqual((s.player, s.level, s.location, s.plugins), ("Tester", 3, "City Isle", ["Oblivion.esm", "Knights.esp"]))
        self.assertTrue(s.stage_done(0x0001E723, 88))
        self.assertFalse(s.stage_done(0x0001E723, 90))
        self.assertEqual(s.faction_rank(0x0002228F), 3)
        p = Path(tempfile.mkdtemp()) / "a.ess"
        p.write_bytes(b)
        flat = oblivion_save.flat(p)
        self.assertEqual(flat["stage:Oblivion.esm:01E723:88"], 1)
        self.assertNotIn("stage:Oblivion.esm:01E723:90", flat)
        self.assertEqual(flat["stage:Knights.esp:002D41:5"], 1)     # keyed by plugin, not load order
        self.assertEqual(flat["rank:Oblivion.esm:024164"], -1)

    def test_not_a_save(self):
        with self.assertRaises(oblivion_save.SaveError):
            oblivion_save.parse(b"nope" * 10)
        with self.assertRaises(oblivion_save.SaveError):
            oblivion_save.parse(make_save({}, {})[:200])           # cut off mid-write


class Rules(unittest.TestCase):
    def unlocked(self, quests, factions, newest_only=None):
        g = tracker.ensure_master(tracker.load_game("oblivion"))
        d = Path(tempfile.mkdtemp())
        (d / "old.ess").write_bytes(make_save({}, {}))
        os.utime(d / "old.ess", (1_000_000, 1_000_000))              # an older save: the newest one counts
        (d / "autosave.ess").write_bytes(make_save(quests, factions))
        st = tracker.State(g, tracker.read_save_sources(g, d), None, None)
        st.unlocked = set()
        return {a["id"] for a in g["achievements"] if tracker.evaluate(a["condition"], st)}

    def test_set(self):
        g = json.loads((tracker.GAMES_DIR / "oblivion.json").read_text(encoding="utf-8"))
        self.assertEqual(len(g["achievements"]), 70)
        self.assertEqual(sum(1 for a in g["achievements"] if a.get("group") == "si"), 10)
        self.assertEqual(sum(1 for a in g["achievements"] if a.get("group") == "kotn"), 10)
        self.assertEqual({a["id"] for a in tracker.ensure_master(g)["achievements"] if a["id"].startswith("master")},
                         {"master"})                                  # one Master, for the base game only

    def test_main_quest_and_guild_ranks(self):
        FG, MG, ARENA, COURT = 0x0002228F, 0x00022296, 0x000299B9, 0x0006A7FC
        got = self.unlocked({0x0001E723: {88: True}}, {FG: 2, MG: 0, ARENA: 8, COURT: 1})
        self.assertIn("escaped_sewers", got)
        self.assertTrue({"fg_associate", "fg_apprentice", "fg_journeyman", "mg_associate", "arena_grand_champion",
                         "si_tourist", "si_aspirant"} <= got)
        self.assertNotIn("fg_swordsman", got)
        self.assertNotIn("si_citizen", got)
        self.assertNotIn("closed_gate", got)

    def test_madman_ranks_follow_the_quests(self):
        # The PC game jumps from Citizen (2) straight to Honored Madman (4) at Understanding Madness, so the
        # two Madman achievements follow Understanding Madness (SE04Shell 200) and the Flame of Agnon (SE06 200).
        COURT, SE04SHELL, SE06 = 0x0006A7FC, 0x0004A755, 0x000120E9
        got = self.unlocked({SE04SHELL: {200: True}}, {COURT: 4})
        self.assertIn("si_madman", got)
        self.assertNotIn("si_honored_madman", got)
        got = self.unlocked({SE04SHELL: {200: True}, SE06: {200: True}}, {COURT: 4})
        self.assertIn("si_honored_madman", got)

    def test_nothing_from_a_fresh_save(self):
        self.assertEqual(self.unlocked({}, {}), set())


class FakeGame:
    """Process memory laid out like Oblivion 1.2.0.416: the form table, a quest, the player and a faction."""

    def __init__(self, signature=True):
        from prism.readers import oblivion_live as L
        self.mem = bytearray(0x00C00000)
        self.next = 0x00100000
        if signature:
            self.put(L.LOOKUP_FORM_BY_ID, L.SIGNATURE)
        buckets = self.alloc(4 * 37)
        self.u32(L.FORM_MAP + 4, 37)
        self.u32(L.FORM_MAP + 8, buckets)
        self.buckets = buckets

    def put(self, a, b): self.mem[a:a + len(b)] = b
    def u32(self, a, v): self.put(a, struct.pack("<I", v))

    def alloc(self, n):
        a, self.next = self.next, self.next + ((n + 15) & ~15)
        return a

    def form(self, fid, size=0x80):
        f = self.alloc(size)
        self.u32(f + 0x0C, fid)
        e = self.alloc(12)                                    # table entry {next, key, form}
        slot = self.buckets + 4 * (fid % 37)
        self.u32(e, struct.unpack_from("<I", self.mem, slot)[0])
        self.u32(e + 4, fid)
        self.u32(e + 8, f)
        self.u32(slot, e)
        return f

    def tlist(self, at, items):
        node = at
        for n, item in enumerate(items):
            self.u32(node, item)
            nxt = self.alloc(8) if n + 1 < len(items) else 0
            self.u32(node + 4, nxt)
            node = nxt

    def quest(self, fid, stages):
        q = self.form(fid)
        entries = []
        for idx, done in stages.items():
            e = self.alloc(12)
            self.put(e, bytes([idx, 1 if done else 0]))
            entries.append(e)
        self.tlist(q + 0x40, entries)

    def player(self, ranks):
        npc = self.form(7, 0x100)
        datas = []
        for fid, rank in ranks.items():
            fac = self.form(fid)
            d = self.alloc(8)
            self.u32(d, fac)
            self.put(d + 4, struct.pack("<b", rank))
            datas.append(d)
        self.tlist(npc + 0x3C, datas)

    # what oblivion_live reads
    def read(self, a, n): return bytes(self.mem[a:a + n])
    def read_value(self, a, t): return struct.unpack({"u32": "<I", "u8": "<B", "i8": "<b"}[t], self.read(a, {"u32": 4}.get(t, 1)))[0]


class Live(unittest.TestCase):
    def test_reads_stages_and_ranks(self):
        from prism.readers import oblivion_live
        g = FakeGame()
        g.quest(0x0001E723, {84: True, 88: True, 90: False})
        g.player({0x0002228F: 3, 0x00024164: -1})
        e = oblivion_live.Engine(g)
        self.assertTrue(e.ok)
        self.assertEqual(e.read({"quest": "Oblivion.esm:01E723", "stage": 88}), 1)
        self.assertEqual(e.read({"quest": "Oblivion.esm:01E723", "stage": 90}), 0)
        self.assertEqual(e.read({"quest": "Oblivion.esm:01E723", "stage": 200}), 0)
        self.assertIsNone(e.read({"quest": "Oblivion.esm:0ABCDE", "stage": 1}))       # not loaded
        self.assertEqual(e.read({"faction": "Oblivion.esm:02228F"}), 3)
        self.assertEqual(e.read({"faction": "Oblivion.esm:024164"}), -1)
        self.assertIsNone(e.read({"faction": "Oblivion.esm:022296"}))                 # not a member

    def test_knights_of_the_nine_live_in_any_load_order(self):
        # Knights.esp's forms carry its load-order slot, which differs per PC: the reader finds it.
        from prism.readers import oblivion_live
        g = tracker.load_game("oblivion")
        probe = g["fields"]["kotn_pilgrim"]["oblivion"]["probe"]
        for slot in (1, 2, 7):
            fake = FakeGame()
            fake.quest(0x0001E723, {88: True})
            fake.quest((slot << 24) | 0x002D41, {s: s <= 20 for s in probe["stages"]})   # pilgrimage done
            fake.quest((slot << 24) | 0x002D40, {50: False})
            fake.player({(slot << 24) | 0x000CEE: 0})                                     # Knight Errant
            e = oblivion_live.Engine(fake)
            self.assertEqual(e.read(g["fields"]["kotn_pilgrim"]["oblivion"]), 1)
            self.assertEqual(e.read(g["fields"]["kotn_helm"]["oblivion"]), 0)
            self.assertEqual(e.read(g["fields"]["kotn_knight_errant"]["oblivion"]), 0)
            self.assertEqual(e.slot("Knights.esp", None), slot)

    def test_knights_of_the_nine_not_installed(self):
        from prism.readers import oblivion_live
        g = tracker.load_game("oblivion")
        fake = FakeGame()
        fake.quest(0x0001E723, {88: True})
        e = oblivion_live.Engine(fake)
        self.assertIsNone(e.read(g["fields"]["kotn_pilgrim"]["oblivion"]))
        self.assertEqual(e.read({"quest": "Oblivion.esm:01E723", "stage": 88}), 1)

    def test_knights_of_the_nine_from_save(self):
        g = tracker.ensure_master(tracker.load_game("oblivion"))
        st = tracker.State(g, {"save": {"stage:Knights.esp:002D41:20": 1, "rank:Knights.esp:000CEE": 0}}, {}, None)
        st.unlocked = set()
        got = {a["id"] for a in g["achievements"] if tracker.evaluate(a["condition"], st)}
        self.assertEqual(got, {"kotn_pilgrim", "kotn_knight_errant"})

    def test_another_build_is_never_read(self):
        from prism.readers import oblivion_live
        g = FakeGame(signature=False)
        g.quest(0x0001E723, {88: True})
        e = oblivion_live.Engine(g)
        self.assertFalse(e.ok)
        self.assertIsNone(e.read({"quest": "Oblivion.esm:01E723", "stage": 88}))

    def test_dlc_is_not_part_of_master(self):
        # The Master is the base game only: Shivering Isles is a set of its own.
        g = tracker.ensure_master(tracker.load_game("oblivion"))
        master = next(a for a in g["achievements"] if a["id"] == "master")
        st = tracker.State(g, {"save": {}}, {}, None)
        st.unlocked = {a["id"] for a in g["achievements"] if (a.get("group") or "base") == "base" and a["id"] != "master"}
        self.assertTrue(tracker.evaluate(master["condition"], st))     # no Shivering Isles needed

    def test_save_header_hours(self):
        from prism.readers import oblivion_save
        d = oblivion_save.parse(make_save({}, {}))
        self.assertEqual((d.level, round(d.play_ms / 3_600_000, 4)), (3, round(60000 / 3_600_000, 4)))

    def test_set_uses_live_values_first(self):
        g = tracker.ensure_master(tracker.load_game("oblivion"))
        st = tracker.State(g, {"save": None}, {"escaped_sewers": 1, "fg_associate": 0}, None)
        st.unlocked = set()
        got = {a["id"] for a in g["achievements"] if tracker.evaluate(a["condition"], st)}
        self.assertIn("escaped_sewers", got)
        self.assertIn("fg_associate", got)                    # rank 0 = Associate: joined
        self.assertNotIn("fg_apprentice", got)


if __name__ == "__main__":
    unittest.main()
