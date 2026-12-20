# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests with fake Undertale saves. Run: python -m unittest test_tracker -v"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from prism.core import tracker


def write_save(d: Path, love=1, max_hp=20, gold=0, playtime=0, ini=None):
    lines = [""] * 549
    lines[0] = "Frisk"
    lines[1] = str(love)
    lines[2] = str(max_hp)
    lines[3] = str(max_hp)
    lines[10] = str(gold)
    lines[35] = "42"
    lines[547] = "12"
    lines[548] = str(playtime)
    d.mkdir(parents=True, exist_ok=True)
    (d / "file0").write_text("\n".join(lines) + "\n")
    if ini is not None:
        (d / "undertale.ini").write_text(ini)


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.saves = self.root / "saves"
        self.game = tracker.load_game("undertale")
        # These tests exercise the save-file engine with the earlier save-based drafts.
        self.game["achievements"] = self.game["challenge_drafts"]["achievements"]
        patcher = mock.patch.object(tracker, "data_dir", return_value=self.root / "data")
        patcher.start()
        (self.root / "data").mkdir()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def unlocked(self):
        return set(tracker.load_unlocks("undertale"))

    def check(self):
        st = tracker.State(self.game, tracker.read_save_sources(self.game, self.saves), None, None)
        return tracker.check_and_unlock(self.game, st, notify_user=False)

    def test_fresh_save(self):
        write_save(self.saves)
        self.check()
        self.assertEqual(self.unlocked(), {"first_save"})

    def test_gold_and_love(self):
        write_save(self.saves, love=3, gold=150)
        self.check()
        self.assertEqual(self.unlocked(), {"first_save", "pocket_change", "not_so_innocent"})

    def test_gentle_hour_needs_lv1(self):
        write_save(self.saves, love=1, playtime=120000)
        self.check()
        self.assertIn("gentle_hour", self.unlocked())

    def test_unlocks_are_permanent(self):
        write_save(self.saves, gold=1500)
        self.check()
        write_save(self.saves, gold=0)  # spending gold doesn't remove it
        self.check()
        self.assertIn("treasure_hoard", self.unlocked())

    def test_ending_without_kills_from_ini(self):
        ini = '[General]\nName="Frisk"\nWon="1.000000"\nKills="0.000000"\n'
        write_save(self.saves, ini=ini)
        self.check()
        self.assertTrue({"the_end", "no_one_died"} <= self.unlocked())
        self.assertTrue(tracker.load_unlocks("undertale")["no_one_died"]["unverified_rule"])

    def test_ending_with_kills(self):
        ini = '[General]\nWon="1.000000"\nKills="12.000000"\n'
        write_save(self.saves, ini=ini)
        self.check()
        self.assertIn("the_end", self.unlocked())
        self.assertNotIn("no_one_died", self.unlocked())

    def test_missing_ini_is_not_an_error(self):
        write_save(self.saves, love=20)
        new = self.check()
        self.assertIn("max_love", {a["id"] for a in new})

    def test_proton_save_found_on_linux(self):
        # Fake Steam Deck layout: Steam root plus an SD-card library from libraryfolders.vdf
        home = self.root / "home"
        steam = home / ".local" / "share" / "Steam"
        sd = self.root / "run" / "media" / "deck" / "sdcard"
        (steam / "steamapps").mkdir(parents=True)
        (sd / "steamapps").mkdir(parents=True)
        (steam / "steamapps" / "libraryfolders.vdf").write_text(
            '"libraryfolders"\n{\n "0"\n {\n  "path" "%s"\n }\n "1"\n {\n  "path" "%s"\n }\n}\n'
            % (steam, sd))
        proton_save = (sd / "steamapps" / "compatdata" / "391540" / "pfx" / "drive_c" / "users"
                       / "steamuser" / "AppData" / "Local" / "UNDERTALE")
        write_save(proton_save, gold=5)
        with mock.patch.object(tracker, "current_os", return_value="linux"), \
             mock.patch.object(Path, "home", return_value=home), \
             mock.patch.dict(os.environ, {"HOME": str(home)}):
            found = tracker.find_save_dir(self.game, None)
        self.assertEqual(found.resolve(), proton_save.resolve())

    def test_definition_fields_exist(self):
        def walk(c):
            for k in ("all", "any"):
                for sub in c.get(k, []):
                    walk(sub)
            if "field" in c:
                self.assertIn(c["field"], self.game["fields"])
        for a in self.game["achievements"]:
            walk(a["condition"])



class RuleGrammarTests(unittest.TestCase):
    class St:
        def __init__(self, cur, prev):
            self.c, self.p = cur, prev

        def get(self, f, previous=False):
            return (self.p if previous else self.c).get(f)

    def test_increased_by(self):
        ev = tracker.evaluate
        self.assertTrue(ev({"field": "k", "op": "increased", "by": 4}, self.St({"k": 7}, {"k": 3})))
        self.assertFalse(ev({"field": "k", "op": "increased", "by": 4}, self.St({"k": 6}, {"k": 3})))

    def test_leaving_a_value(self):
        ev = tracker.evaluate
        self.assertTrue(ev({"field": "l", "from": 1}, self.St({"l": 2}, {"l": 1})))
        self.assertFalse(ev({"field": "l", "from": 1}, self.St({"l": 1}, {"l": 1})))

    def test_unwritten_rule_never_unlocks(self):
        self.assertFalse(tracker.evaluate(None, self.St({}, {})))

    def test_platinum_needs_every_other_achievement(self):
        game = {"id": "t", "name": "T", "fields": {"x": {"src": "memory"}},
                "achievements": [{"id": "a", "title": "A", "points": 1, "description": "", "condition": {"field": "x", "op": ">=", "value": 1}},
                                 {"id": "b", "title": "B", "points": 1, "description": "", "condition": {"field": "x", "op": ">=", "value": 2}},
                                 {"id": "p", "title": "P", "points": 1, "description": "", "condition": {"all_achievements": True}}]}
        with mock.patch.object(tracker, "save_unlocks"), mock.patch.object(tracker, "announce"):
            got = {}
            tracker.check_and_unlock(game, tracker.State(game, {}, {"x": 1}, None), unlocks=got)
            self.assertEqual(set(got), {"a"})
            tracker.check_and_unlock(game, tracker.State(game, {}, {"x": 2}, None), unlocks=got)
            self.assertEqual(set(got), {"a", "b", "p"})

    def test_every_game_has_one_master(self):
        for gid in ("undertale", "fallout1"):
            g = tracker.load_game(gid)
            masters = [a for a in g["achievements"] if (a.get("condition") or {}).get("all_achievements")]
            self.assertEqual(len(masters), 1, gid)
        game = tracker.ensure_master({"id": "t", "name": "Some Game", "fields": {}, "achievements": [
            {"id": "a", "title": "A", "tier": "silver", "description": "", "condition": {"field": "x", "op": ">=", "value": 1}}]})
        self.assertEqual([a["title"] for a in game["achievements"] if a["id"] == "master"], ["Some Game Master"])

    def test_master_ignores_test_achievements(self):
        game = {"id": "t", "name": "T", "fields": {"x": {"src": "memory"}},
                "achievements": [{"id": "a", "title": "A", "points": 1, "description": "", "condition": {"field": "x", "op": ">=", "value": 1}},
                                 {"id": "test_b", "title": "B", "points": 0, "description": "", "condition": {"field": "x", "op": ">=", "value": 9}}]}
        game = tracker.ensure_master(game)
        with mock.patch.object(tracker, "save_unlocks"), mock.patch.object(tracker, "announce"):
            got = {}
            tracker.check_and_unlock(game, tracker.State(game, {}, {"x": 1}, None), unlocks=got)
        self.assertEqual(set(got), {"a", "master"})

    def test_rarity_levels(self):
        from prism.ui import popup
        from prism.core.tiers import rarity_of
        self.assertEqual([rarity_of(x)[0] for x in (0.4, 4.99, 5.0, 9.9, 10.0, 19.9, 20.0, 49.9, 50.0, 100.0)],
                         ["ultra_rare", "ultra_rare", "very_rare", "very_rare", "rare", "rare",
                          "uncommon", "uncommon", "common", "common"])
        self.assertIsNone(rarity_of(None))
        strengths = [rarity_of(x)[2] for x in (80, 30, 15, 7, 2)]
        self.assertEqual(strengths, sorted(strengths))                 # rarer = stronger glow
        self.assertEqual(strengths[0], 0.0)                            # Common: no glow
        self.assertTrue(popup.rare_sound({"rarity": 3.1}) and popup.rare_sound({"rarity": 7.0}))
        self.assertFalse(popup.rare_sound({"rarity": 12.0}) or popup.rare_sound({}))
        for tier in ("silver", "gold", "diamond", "master"):
            for pct in (80, 30, 15, 7, 2, None):
                img = popup.render({"title": "X", "points": 5, "tier": tier, "game": "G", "rarity": pct}, 0.5)
                self.assertEqual(img.size, popup.card_size(tier))

    def test_points_come_from_the_tier(self):
        from prism.core.tiers import POINTS
        self.assertEqual(POINTS, {"silver": 5, "gold": 15, "diamond": 45, "master": 100})
        for gid in ("undertale", "fallout1"):
            g = tracker.load_game(gid)
            for a in g["achievements"]:
                want = 0 if a["id"].startswith("test_") else POINTS[a["tier"]]
                self.assertEqual(a["points"], want, (gid, a["id"]))
            raw = json.loads((tracker.GAMES_DIR / f"{gid}.json").read_text(encoding="utf-8"))
            for a in raw["achievements"]:                               # stored sets say their tier
                self.assertIn(a.get("tier"), POINTS, (gid, a["id"]))

    def test_undertale_base_set(self):
        g = tracker.load_game("undertale")
        base = [a for a in g["achievements"] if (a.get("group") or "base") == "base"]
        self.assertEqual(len(base), 31)                            # the 30 trophies + The End
        self.assertEqual(sum(a["origin"].startswith("PC edition") for a in g["achievements"]), 15)
        self.assertEqual([a["id"] for a in g["achievements"] if a.get("type") == "win_condition"], ["finale"])
        # What a save file holds is checked against memory: The End only in the ending rooms, the item
        # trophies only with an item appearing in the bag.
        by = {a["id"]: a for a in g["achievements"]}
        self.assertIn("room_end_theend", by["finale"]["where"]["in"])
        self.assertNotIn("room_ruins1", by["finale"]["where"]["in"])
        for i in ("lots_of_ideas", "like_getting_items", "or_getting_more_items", "out_of_ideas"):
            self.assertEqual(by[i]["with"], {"field": "item_count", "rose_within": 20})

    def test_undertale_any_ending_beats_it(self):
        """The End: a Neutral ending (undertale.ini Won), True Pacifist (EndF), Genocide (system_information_962),
        or live, the room right after the credits."""
        g = tracker.load_game("undertale")
        fin = next(a for a in g["achievements"] if a["id"] == "finale")
        cases = {"none": ({}, None, False),
                 "neutral": ({"undertale.ini": '[General]\nWon="1.000000"\n'}, None, True),
                 "pacifist": ({"undertale.ini": '[EndF]\nEndF="1.000000"\n'}, None, True),
                 "genocide": ({"system_information_962": "a"}, None, True),
                 "room": ({}, "room_end_theend", True),
                 "core only": ({"undertale.ini": '[General]\nWon="0.000000"\n'}, "room_fire_core_premett", False)}
        for name, (files, room, want) in cases.items():
            with tempfile.TemporaryDirectory() as d:
                write_save(Path(d))
                for f, text in files.items():
                    (Path(d) / f).write_text(text)
                st = tracker.State(g, tracker.read_save_sources(g, Path(d)), {"room_name": room} if room else None, None)
                self.assertEqual(tracker.evaluate(fin["condition"], st), want, name)

    def test_undertale_route_challenges(self):
        """The Challenges: routes read from undertale.ini (kept across runs) and the Genocide files, each
        only where the game changes that value (the player's place, read from memory)."""
        g = tracker.load_game("undertale")
        ch = {a["id"]: a for a in g["achievements"] if a.get("group") == "challenges"}
        self.assertEqual(len(ch), 11)
        self.assertTrue(all(a.get("where", {}).get("field") == "place" for a in ch.values()))
        self.assertEqual(g.get("min_app"), "0.2.8")
        ini = lambda sec, key, v=1: {"undertale.ini": f'[{sec}]\n{key}="{v}.000000"\n'}
        cases = [
            ("spare_toriel", ini("Toriel", "TS"), True), ("spare_toriel", ini("Toriel", "TK"), False),
            ("spare_papyrus", ini("Papyrus", "PS"), True), ("spare_papyrus", ini("Papyrus", "PK"), False),
            ("date_papyrus", ini("Papyrus", "PD"), True), ("befriend_undyne", ini("Undyne", "UD"), True),
            ("date_alphys", ini("Alphys", "AD"), True), ("hard_mode", ini("General", "CH"), True),
            ("true_pacifist", ini("EndF", "EndF"), True), ("true_pacifist", ini("General", "Won"), False),
            ("true_reset", ini("reset", "reset"), True), ("judgment", ini("Sans", "SK"), True),
            ("judgment", ini("Sans", "F", 3), False),
            ("genocide", {"system_information_962": "a"}, True), ("genocide", {"system_information_963": "a"}, True),
            ("genocide", ini("EndF", "EndF"), False),
            ("soulless", {"system_information_963": "a", **ini("EndF", "EndF")}, True),
            ("soulless", {"system_information_963": "a"}, False),
            ("soulless", {"system_information_962": "a", **ini("EndF", "EndF")}, False),
        ]
        for aid, files, want in cases:
            with tempfile.TemporaryDirectory() as d:
                write_save(Path(d))
                for f, text in files.items():
                    (Path(d) / f).write_text(text)
                st = tracker.State(g, tracker.read_save_sources(g, Path(d)), None, None)
                self.assertEqual(bool(tracker.evaluate(ch[aid]["condition"], st)), want, (aid, files))
        # Where: Sans only in the Last Corridor, the True Pacifist ending only in the ending rooms.
        self.assertEqual(ch["judgment"]["where"]["in"], ["room_sanscorridor"])
        self.assertIn("room_end_theend", ch["true_pacifist"]["where"]["in"])
        self.assertNotIn("room_tundra_town", ch["spare_toriel"]["where"]["in"])
        place = g["fields"]["place"]["derive"]
        self.assertIn("room_battle", place["skip"])
        self.assertTrue(all(a["icon"] == f"icons/undertale/{a['id']}.png" for a in ch.values()))

    def test_every_live_set_records_a_play_trail(self):
        """Proof of play for every set: its trail names its own fields, the monotone ones among them."""
        for gid in ("undertale", "fallout1", "ddlc", "oblivion", "xiii", "trackmania"):
            g = tracker.load_game(gid)
            tr = g.get("trail")
            self.assertTrue(tr and tr["fields"], gid)
            self.assertTrue(set(tr["fields"]) <= set(g["fields"]), (gid, set(tr["fields"]) - set(g["fields"])))
            self.assertTrue(set(tr["monotone"]) <= set(tr["fields"]), gid)
            self.assertLessEqual(len(tr["fields"]), 80, gid)            # what the website keeps of a point


if __name__ == "__main__":
    unittest.main()


class MaxAndSum(unittest.TestCase):
    """Collectibles counted once: per level the best ever (a "max" counter), then added up (a "sum" field)."""

    def test_replays_dont_count_twice(self):
        game = {"id": "t", "name": "T", "fields": {
            "a": {"src": "memory"}, "b": {"src": "memory"},
            "a_best": {"src": "counter", "from": "a", "mode": "max"},
            "b_best": {"src": "counter", "from": "b", "mode": "max"},
            "found": {"src": "sum", "of": ["a_best", "b_best"]}}, "achievements": []}
        counters = {}
        for mem in ({"a": 1, "b": 0}, {"a": 0, "b": 0}, {"a": 1, "b": 0},   # level a, then a replay of it
                    {"a": 0, "b": 2}):                                       # two in level b
            tracker.update_counters(game, counters, mem, {"a": 0, "b": 0})
        st = tracker.State(game, {}, {}, {})
        st.counters = counters
        self.assertEqual((counters["a_best"], counters["b_best"], st.get("found")), (1, 2, 3))

    def test_nothing_yet(self):
        game = {"id": "t", "name": "T", "fields": {"x_best": {"src": "counter", "from": "x", "mode": "max"},
                                                    "found": {"src": "sum", "of": ["x_best"]}}, "achievements": []}
        st = tracker.State(game, {}, {}, {})
        self.assertIsNone(st.get("found"))
        st.counters = {"x_best": 0}
        self.assertEqual(st.get("found"), 0)

