# SPDX-License-Identifier: GPL-3.0-or-later
"""Fallout 1: the DAT reader and the live reader (on a fake process laid out like the 1.2 builds)."""
import struct
import unittest

from prism.readers import fallout1_live as L
from prism.readers import fallout_dat


def setUpModule():
    # The fakes are "loaded" from the first read; TestLive.test_settles_after_a_load checks the wait.
    L.Engine.SETTLE_SECONDS = 0.0


def tearDownModule():
    L.Engine.SETTLE_SECONDS = 1.0


class FakeGame:
    def __init__(self, build="1.2", gvars=(0, 0, 9), day=1, mapname=b"TARDIS.MAP", map_vars=(0,) * 9):
        a = L.BUILDS[build]
        self.mem = {}
        code = bytes.fromhex("5285c07c19") + b"\x3b\x05" + struct.pack("<I", a["gvar_count"])
        self.put(a["getvar"], code)
        self.put(a["gvar_count"], struct.pack("<i", len(gvars)))
        self.put(a["gvars"], struct.pack("<I", 0x900000))
        self.put(0x900000, struct.pack(f"<{len(gvars)}i", *gvars))
        self.put(a["time"], struct.pack("<I", L.START_TIME + (day - 1) * L.TICKS_PER_DAY + 600))   # a minute into play
        self.put(a["game_difficulty"], struct.pack("<i", 2))
        self.put(a["combat_difficulty"], struct.pack("<i", 1))
        self.put(a["map"] + 4, mapname.ljust(16, b"\0"))
        self.put(a["pc_stat"], struct.pack("<5i", 0, 7, 9000, 0, 50))
        self.put(a["kills"], struct.pack("<15i", *([0] * 13 + [3, 0])))
        self.put(a["dude"], struct.pack("<I", 0x123456))
        self.put(a["map_var_count"], struct.pack("<i", len(map_vars)))
        self.put(a["map_vars"], struct.pack("<I", 0xA00000))
        self.put(0xA00000, struct.pack(f"<{len(map_vars)}i", *map_vars))

    def put(self, addr, data):
        for i, b in enumerate(data):
            self.mem[addr + i] = b

    def read(self, addr, n):
        return bytes(self.mem.get(addr + i, 0) for i in range(n))


class TestLive(unittest.TestCase):
    def test_main_menu_is_not_a_game(self):
        # Seen under Wine: the main menu holds a new game's defaults, and after "Exit Game" the
        # last map's name stays set. The reset clock (07:21, day 1) tells it apart.
        g = FakeGame(mapname=b"V13ENT.SAV")
        e = L.Engine(g)
        self.assertTrue(e.in_game())
        g.put(L.BUILDS["1.2"]["time"], struct.pack("<I", L.START_TIME))
        self.assertFalse(e.in_game())
        self.assertIsNone(e.read({"kills": "deathclaw"}))
        g.put(L.BUILDS["1.2"]["map"] + 4, b"\0" * 16)
        self.assertFalse(e.in_game())

    def test_settles_after_a_load(self):
        # Seen under Wine: a loaded save's map shows before its kill counts are read in.
        L.Engine.SETTLE_SECONDS = 1.0
        try:
            e = L.Engine(FakeGame(mapname=b"V13ENT.SAV"))
            self.assertFalse(e.playing(now=100.0))
            self.assertFalse(e.playing(now=100.5))
            self.assertTrue(e.playing(now=101.0))
        finally:
            L.Engine.SETTLE_SECONDS = 0.0

    def test_loads_seen(self):
        a = L.BUILDS["1.2"]
        g = FakeGame(mapname=b"V13ENT.SAV")
        e = L.Engine(g)
        clock = lambda t: g.put(a["time"], struct.pack("<I", t))
        self.assertEqual(e.loads_seen(), 0)
        clock(L.START_TIME + 900)                         # playing
        self.assertEqual(e.loads_seen(), 0)
        g.put(a["map"] + 4, b"\0" * 16)                  # walking to another map: name empty a moment
        self.assertEqual(e.loads_seen(), 0)
        g.put(a["map"] + 4, b"VAULT13.MAP".ljust(16, b"\0"))
        clock(L.START_TIME + 1000)
        self.assertEqual(e.loads_seen(), 0)
        clock(L.START_TIME + 700)                         # Ctrl+L to an earlier save: clock goes back
        self.assertEqual(e.loads_seen(), 1)
        g.put(a["kills"], struct.pack("<15i", *([0] * 15)))    # Exit Game: game_reset zeroes the kills
        clock(L.START_TIME)
        self.assertEqual(e.loads_seen(), 2)
        g.put(a["kills"], struct.pack("<15i", *([0] * 13 + [3, 0])))   # then a save loaded from the menu
        clock(L.START_TIME + 5000)
        self.assertEqual(e.loads_seen(), 2)

    def test_both_builds(self):
        for build in L.BUILDS:
            e = L.Engine(FakeGame(build, gvars=(0, 0, 9, 2), day=42))
            self.assertEqual(e.build, build)
            self.assertEqual(e.read({"gvar": 3}), 2)
            self.assertEqual(e.read({"time": "day"}), 42)
            self.assertEqual(e.read({"difficulty": "game"}), 2)
            self.assertEqual(e.read({"map": "tardis.map"}), 1)
            saved = L.Engine(FakeGame(build, mapname=b"V13ENT.SAV"))   # loaded from a save
            self.assertEqual(saved.read({"map": "V13ENT.MAP"}), 1)
            self.assertEqual(e.read({"pc_stat": "level"}), 7)
            self.assertEqual(e.read({"kills": "deathclaw"}), 3)
            j = L.Engine(FakeGame(build, mapname=b"JUNKENT.SAV", map_vars=(2, 0, 0, 3, 0, 0, 0, 0, 0)))
            self.assertEqual(j.read({"map_var": ["JUNKENT.MAP", 3]}), 3)
            self.assertEqual(j.read({"map_var": ["JUNKENT.MAP", 0]}), 2)
            self.assertIsNone(j.read({"map_var": ["JUNKENT.MAP", 9]}))         # past the map's variables
            self.assertIsNone(e.read({"map_var": ["JUNKENT.MAP", 3]}))         # another map: not its variables

    def test_unknown_build(self):
        g = FakeGame()
        g.put(L.BUILDS["1.2"]["getvar"], b"\x90" * 16)
        self.assertFalse(L.Engine(g).ok)

    def test_no_game_loaded(self):
        g = FakeGame()
        g.put(L.BUILDS["1.2"]["dude"], b"\0\0\0\0")
        self.assertIsNone(L.Engine(g).read({"gvar": 0}))


class TestDat(unittest.TestCase):
    def test_lzss_literals_and_copy(self):
        # flags 0b11111111: 8 literals "abcdabcd"; then a back-reference copying 4 bytes from ring 4078.
        data = bytes([0xFF]) + b"abcdabcd" + bytes([0x00, 0xEE, 0xF1])
        self.assertEqual(fallout_dat.lzss(data), b"abcdabcd" + b"abcd")


if __name__ == "__main__":
    unittest.main()


class TestSet(unittest.TestCase):
    """The set file's rules, judged on values read from a fake game."""

    def judge(self, gvars, day=1, mapname=b"V13ENT.MAP", build="1.2", map_vars=(0,) * 9):
        from prism.core import tracker
        game = tracker.load_game("fallout1")
        e = L.Engine(FakeGame(build, gvars=tuple(gvars), day=day, mapname=mapname, map_vars=map_vars))
        mem = {n: e.read(f["fallout1"]) for n, f in game["fields"].items() if "fallout1" in f}
        st = tracker.State(game, {}, mem, None)
        return {a["id"] for a in game["achievements"] if tracker.evaluate(a["condition"], st)}

    def test_water_chip_and_speed(self):
        g = [0] * 618
        g[101] = 2
        got = self.judge(g, day=50)
        self.assertIn("chip_off_the_old_block", got)
        self.assertIn("fresh_water_delivery", got)
        self.assertNotIn("fresh_water_delivery", self.judge(g, day=120))

    def test_win_and_hard(self):
        g = [0] * 618
        g[17], g[18] = 1, 1                      # vats blown, Master blown (his script sets it when he dies too)
        got = self.judge(g, day=80)
        self.assertTrue({"vats_all_folks", "the_unity_is_broken", "war_never_changes", "before_the_army_marches"} <= got)
        self.assertNotIn("hard_times", got)      # FakeGame: game Hard, combat Normal

    def test_tandi_rescued(self):
        g = [0] * 618
        g[103] = 1                               # the quest given
        self.assertNotIn("damsel_not_distressed", self.judge(g))
        g[103] = 2                               # brought home (Aradesh, the raiders' map, the fade-out)
        self.assertIn("damsel_not_distressed", self.judge(g))

    def test_failed_quests_dont_count(self):
        g = [0] * 618
        g[109] = 5                               # the lost initiate died (his own script sets 5)
        g[108] = 5                               # not joined the Brotherhood
        got = self.judge(g)
        self.assertNotIn("leave_no_brother_behind", got)
        self.assertNotIn("steel_yourself", got)
        g[109], g[108] = 2, 2
        got = self.judge(g)
        self.assertIn("leave_no_brother_behind", got)
        self.assertIn("steel_yourself", got)

    def test_quests_the_game_really_tracks(self):
        # Stand-ins for Pip-Boy quests whose own variables the game never sets (see make_fallout1_set.py).
        cases = {"clawsome": (44, 1), "blade_runner": (614, 9202), "gang_busters": (613, 2), "green_thumb": (138, 9304),
                 "liquid_assets": (188, 2), "exit_interview": (238, 2), "khan_job": (114, 1)}
        for ach, (gvar, value) in cases.items():
            g = [0] * 618
            self.assertNotIn(ach, self.judge(g), ach)
            g[gvar] = value
            self.assertIn(ach, self.judge(g), ach)
        # Earlier stages and the "closed unsolved" values don't count.
        for ach, gvar, value in (("blade_runner", 614, 9201), ("gang_busters", 613, 9103), ("green_thumb", 138, 9302),
                                 ("green_thumb", 138, 9303), ("liquid_assets", 188, 3), ("exit_interview", 238, 3)):
            g = [0] * 618
            g[gvar] = value
            self.assertNotIn(ach, self.judge(g), (ach, value))

    def test_sinthia_rescued_not_just_the_quest_closed(self):
        # SAVE_SINTHIA is 2 whether she's saved or killed. Junktown Entrance's map variables tell them apart:
        # 3 = 3: the raider talked down or killed (his scripts); 0 = 2: Sinthia died (her script).
        g = [0] * 618
        g[143] = 2
        j = b"JUNKENT.MAP"
        mv = lambda v0, v3: (v0, 0, 0, v3, 0, 0, 0, 0, 0)
        self.assertIn("hostage_negotiator", self.judge(g, mapname=j, map_vars=mv(0, 3)))
        self.assertIn("hostage_negotiator", self.judge(g, mapname=j, map_vars=mv(1, 3)))
        self.assertNotIn("hostage_negotiator", self.judge(g, mapname=j, map_vars=mv(2, 0)))    # she died
        self.assertNotIn("hostage_negotiator", self.judge(g, mapname=j, map_vars=mv(2, 3)))    # raider dead, so is she
        self.assertNotIn("hostage_negotiator", self.judge(g, mapname=b"JUNKKILL.MAP", map_vars=mv(0, 3)))
        g[143] = 1
        self.assertNotIn("hostage_negotiator", self.judge(g, mapname=j, map_vars=mv(0, 3)))   # not resolved yet

    def test_places_by_map(self):
        # BURIED_VAULT and NECROPOLIS_VISITED are never written by the game's scripts: the map is.
        g = [0] * 618
        g[70] = 1                                # BURIED_VAULT stays 1 all game
        self.assertNotIn("out_of_the_vault", self.judge(g))
        for m in (b"VAULTENT.MAP", b"VAULTBUR.MAP"):
            self.assertIn("out_of_the_vault", self.judge(g, mapname=m))
        for m in (b"HALLDED.MAP", b"HOTEL.MAP", b"WATRSHD.MAP", b"VAULTNEC.MAP"):
            self.assertIn("the_dead_are_friendly", self.judge(g, mapname=m))

    def test_special_encounter_and_kills(self):
        got = self.judge([0] * 618, mapname=b"TARDIS.MAP")
        self.assertIn("bigger_on_the_inside", got)
        self.assertNotIn("rous", got)            # FakeGame kills: 3 deathclaws, no rats

    def test_nothing_on_a_fresh_game(self):
        self.assertEqual(self.judge([0] * 618) - {"master"}, set())
