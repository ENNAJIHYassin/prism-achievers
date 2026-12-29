# SPDX-License-Identifier: GPL-3.0-or-later
"""The set maker: checking set files, formulas from strangers, test reports, and the whole menu walked through
against a small native game (tests/native/fake_game.c; needs Linux, gcc and numpy)."""
import contextlib
import copy
import io
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from prism import paths
from prism.authoring import make_set, report, setfile
from prism.core import memreader, safe_expr, tracker

HERE = Path(__file__).resolve().parent
try:
    import numpy  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

GOOD = {
    "id": "old_game", "name": "Old Game", "dev": True, "steam_appid": 10, "set_origin": {"kind": "original"},
    "process": {"names": ["old.exe"], "pointer_size": 4, "versions": {"a" * 64: "old.exe, 2.0 MB, Steam"}},
    "fields": {"chapter": {"src": "memory", "module": "old.exe", "offsets": ["0x10", "0x4"], "type": "i32", "verified": True},
               "kills": {"src": "memory", "module": "old.exe", "offsets": ["0x10", "0x8"], "type": "i32", "verified": True},
               "all_kills": {"src": "counter", "from": "kills", "verified": True}},
    "achievements": [
        {"id": "start", "title": "Start", "description": "Reach chapter 2.", "tier": "silver", "type": "progression",
         "after": [], "condition": {"field": "chapter", "op": ">=", "value": 2}},
        {"id": "end", "title": "End", "description": "Finish the game.", "tier": "gold", "type": "win_condition",
         "after": ["start"], "condition": {"field": "chapter", "to": 9}},
        {"id": "hunter", "title": "Hunter", "description": "Defeat 50 enemies.", "tier": "gold",
         "condition": {"field": "all_kills", "op": ">=", "value": 50}}],
}


class Formulas(unittest.TestCase):
    def test_what_sets_use(self):
        self.assertTrue(safe_expr.evaluate("0 <= hp <= top and top < 500", {"hp": 5, "top": 100}))
        self.assertFalse(safe_expr.evaluate("65 <= id % 256 <= 90 and 48 <= (id >> 8) % 256 <= 57", {"id": 0}))

    def test_code_is_refused(self):
        for bad in ("__import__('os').system('x')", "().__class__", "[x for x in (1,)]", "hp.real", "f(1)", "lambda: 1",
                    "'a' * 9", "9 ** 9 ** 9", "1 << 99999", "x := 1", "hp if hp else 1", "hp[0]", "", "1" * 600, None):
            with self.assertRaises(safe_expr.UnsafeExpression, msg=str(bad)):
                safe_expr.evaluate(bad, {"hp": 1})


class Checking(unittest.TestCase):
    def problems(self, change=None, name="old_game.json"):
        g = copy.deepcopy(GOOD)
        if change:
            change(g)
        return setfile.check(g, name)

    def test_a_good_set(self):
        self.assertEqual(self.problems(), ([], []))

    def test_our_own_sets_have_no_problems(self):
        for f in sorted(paths.SETS_DIR.glob("*.json")):
            if f.stem != "demo":
                self.assertEqual(setfile.check(setfile.load(f), f.name)[0], [], f.name)

    def test_problems(self):
        def a(i, **kw):
            return lambda g: g["achievements"][i].update(kw)

        def fld(n, **kw):
            return lambda g: g["fields"][n].update(kw)
        cases = [
            (lambda g: g.update(id="Old Game"), "id must be"), (lambda g: g.update(id="other"), "should be called other.json"),
            (lambda g: g.pop("set_origin"), "come from"), (lambda g: g["process"].update(names=["..\\x.exe"]), "program"),
            (a(0, condition=None), "has no rule"), (a(0, condition={"field": "nope", "op": ">=", "value": 1}), "nope"),
            (a(0, condition={"field": "chapter", "op": "~", "value": 1}), "doesn't exist"),
            (a(0, condition={"field": "chapter", "op": ">="}), "nothing to compare"),
            (a(0, condition={"field": "chapter", "op": ">=", "value": "two"}), "needs a number"),
            (a(0, condition={"all": []}), "list of rules"), (a(0, tier="bronze"), "needs a tier"),
            (a(1, id="start"), "used twice"), (a(0, id="test_x"), "test achievements"), (a(0, title=" "), "no title"),
            (a(0, tags=["fun"]), "unknown tag"), (a(0, group="dlc"), "group"), (a(1, after=["gone"]), "unknown achievement"),
            (a(0, after=["end"]), "order loop"), (fld("chapter", offsets=None), "chapter: hasn't been found"),
            (fld("kills", offsets=None), "kills: hasn't been found"), (fld("all_kills", **{"from": "x"}), "counts a value"),
            (fld("chapter", offsets=["zz"]), "isn't a number"), (fld("chapter", address_file="x"), "demo game"),
            (lambda g: g.update(sources={"s": {"format": "ini", "file": "../../secrets.ini"}}), "inside the save folder"),
            (lambda g: g.update(sources={"s": {"format": "ini", "file": "C:\\x.ini"}}), "inside the save folder"),
            (lambda g: g.update(layout={"objects": {"o": {"checks": [{"fields": ["chapter"], "expr": "exit()"}]}}}), "formula"),
            (lambda g: g.update(sources={"s": {"format": "ini", "file": "\\x.ini"}}), "inside the save folder"),
            (lambda g: g.update(sources={"s": {"format": "lines"}}), "which file"),
            (lambda g: g.update(save_dirs={"windows": ["C:\\Windows"]}), "folder of the game's own"),
            (lambda g: g.update(save_dirs={"windows": ["%APPDATA%/../x"]}), "folder of the game's own"),
            (lambda g: g.update(save_dirs={"windows": ["%APPDATA%"]}), "folder of the game's own"),
            (lambda g: g["fields"].update(a={"src": "sum", "of": ["b"]}, b={"src": "sum", "of": ["a", "kills"]}), "adds itself up"),
            (lambda g: g.update(layout={"objects": {"o": {"fields": {}, "checks": [{"fields": ["hp"], "expr": "hp > 0"}]}}}), "isn't one of its values"),
            (a(0, condition=[1]), "isn't written properly"), (lambda g: g["achievements"].append(None), "isn't filled in"),
            (lambda g: g["process"].pop("versions"), "which version"), (lambda g: g["process"].update(versions={"x": "y"}), "tested versions"),
            (lambda g: g.update(achievements=[]), "no achievements"), (lambda g: g.pop("fields"), "no \"fields\""),
        ]
        for change, text in cases:
            bad = self.problems(change)[0]
            self.assertTrue(any(text in b for b in bad), (text, bad))

    def test_advice(self):
        tips = self.problems(lambda g: g["achievements"][0].update(condition={"field": "chapter", "op": "<=", "value": 3}))[1]
        self.assertTrue(any("already true" in t for t in tips), tips)
        tips = self.problems(lambda g: g["achievements"][1].pop("type"))[1]
        self.assertTrue(any("Beaten" in t for t in tips), tips)

    def test_rules_in_words(self):
        self.assertEqual(setfile.explain({"all": [{"field": "kills", "op": ">=", "value": 5}, {"field": "chapter", "to": 2}]}),
                         "kills is 5 or more, and chapter changes to 2")
        for f in paths.SETS_DIR.glob("*.json"):
            for a in setfile.load(f)["achievements"]:
                self.assertNotIn("?", setfile.explain(a["condition"]).replace("'?'", ""), (f.name, a["id"]))

    def test_32_or_64_bit(self):
        with tempfile.TemporaryDirectory() as d:
            for machine, want in ((0x14C, 4), (0x8664, 8), (0x1234, None)):
                head = bytearray(64)
                head[:2], head[60:64] = b"MZ", (64).to_bytes(4, "little")
                p = Path(d) / "g.exe"
                p.write_bytes(bytes(head) + b"PE\0\0" + machine.to_bytes(2, "little"))
                self.assertEqual(setfile.pointer_size(p), want)

    def test_finds_steam_games_and_their_program(self):
        with tempfile.TemporaryDirectory() as d:
            apps = Path(d) / "steamapps"
            game = apps / "common" / "Old Game" / "bin"
            game.mkdir(parents=True)
            (game / "old.exe").write_bytes(b"MZ" + b"0" * 500)
            (game / "launch.exe").write_bytes(b"MZ")
            (game / "unins000.exe").write_bytes(b"MZ" + b"0" * 900)
            (apps / "appmanifest_10.acf").write_text('"AppState"\n{\n "appid" "10"\n "name" "Old Game"\n "installdir" "Old Game"\n}')
            (apps / "appmanifest_1.acf").write_text('"AppState"\n{\n "appid" "1"\n "name" "Proton 9.0"\n "installdir" "Old Game"\n}')
            with mock.patch.object(tracker, "steam_libraries", return_value=[Path(d)]):
                games = setfile.installed_games()
            self.assertEqual([(g["appid"], g["name"]) for g in games], [(10, "Old Game")])
            self.assertEqual([p.name for p in setfile.programs(games[0]["folder"])], ["old.exe", "launch.exe"])


class Unfinished(unittest.TestCase):
    """Sets halfway through, or edited by hand: said in words, never a crash."""

    def test_a_change_needs_a_value_from_memory(self):
        g = copy.deepcopy(GOOD)
        self.assertTrue(setfile.sees_change("kills", g))
        self.assertFalse(setfile.sees_change("all_kills", g))
        for rule in ({"field": "all_kills", "to": 50}, {"field": "all_kills", "op": "increased"}):
            g["achievements"][2]["condition"] = rule
            self.assertIn("waits for all_kills to change", " ".join(setfile.check(g)[0]))
        g["fields"]["sum"] = {"src": "sum", "of": ["kills", "all_kills"]}
        self.assertFalse(setfile.sees_change("sum", g))
        g["fields"]["sum"]["of"] = ["kills", "chapter"]
        self.assertTrue(setfile.sees_change("sum", g))

    def test_a_total_isnt_offered_changes(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "old_game.json"
            p.write_text(json.dumps(GOOD))
            out = io.StringIO()
            with mock.patch.object(tracker, "ask", side_effect=["3", "2", "50", ""]), contextlib.redirect_stdout(out):
                self.assertEqual(make_set.make_rule(p), {"field": "all_kills", "op": "==", "value": 50})
            self.assertNotIn("goes up by", out.getvalue())

    def test_an_achievement_without_a_rule_waits(self):
        g = copy.deepcopy(GOOD)
        del g["achievements"][1]["condition"]
        with tempfile.TemporaryDirectory() as d, make_set.workshop(Path(d)):
            (Path(d) / "old_game.json").write_text(json.dumps(g))
            game = tracker.load_game("old_game")
            st = tracker.State(game, {}, {"chapter": 2, "kills": 0}, None)
            unlocks: dict = {}
            with contextlib.redirect_stdout(io.StringIO()):
                tracker.check_and_unlock(game, st, False, unlocks)
        self.assertEqual(list(unlocks), ["start"])                        # no Master either: one is still missing

    def test_malformed_sets_are_explained(self):
        def nodes(o, at=()):
            for k, v in o.items() if isinstance(o, dict) else enumerate(o) if isinstance(o, list) else ():
                yield (*at, k)
                yield from nodes(v, (*at, k))
        base = {**GOOD, "sources": {"s": {"format": "ini", "file": "s.ini"}}, "save_dirs": {"windows": ["%APPDATA%/Old"]}}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        sent, mine = Path(tmp.name) / "old_game.json", Path(tmp.name) / "mine"
        for at in nodes(base):
            for junk in (None, 1, float("inf"), "x", [], {}, [[]], {"a": 1}, {"field": []}):
                g = copy.deepcopy(base)
                o = g
                for k in at[:-1]:
                    o = o[k]
                o[at[-1]] = junk
                with self.subTest(at=at, junk=junk):
                    sent.write_text(json.dumps(g))
                    with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(tracker, "ask", side_effect=[str(sent), "y"]):
                        make_set.show_check(sent)                         # as --check does
                        with contextlib.suppress(make_set.Back):
                            make_set.bring_in(mine)
                    shutil.rmtree(mine, ignore_errors=True)
        for bad in (1, [["start"]]):
            g = copy.deepcopy(GOOD)
            g["achievements"][1]["after"] = bad
            self.assertIn("must be a list of achievement ids", " ".join(setfile.check(g)[0]))

    def test_a_set_that_cant_be_opened(self):
        self.assertIsNone(setfile.unusable(GOOD))
        self.assertIn("program", setfile.unusable({**GOOD, "process": None}))
        self.assertIn("achievement 1", setfile.unusable({**GOOD, "achievements": [{"id": "x"}]}))


class SaveFolders(unittest.TestCase):
    def ok(self, **dirs):
        bad = []
        setfile._check_files({"sources": {"s": {"format": "lines", "file": "a.txt"}}, "save_dirs": dirs}, bad)
        return not bad

    def test_a_folder_of_the_games_own(self):
        for d in ("~/.renpy/DDLC-1", "~/.config/UNDERTALE", "%DOCUMENTS%/My Games/Oblivion/Saves", "%APPDATA%\\Old Game"):
            self.assertTrue(self.ok(windows=[d]), d)
        self.assertTrue(self.ok(steam_common="Old Game/System", proton_relative="pfx/drive_c/users/steamuser/Documents/Old"))

    def test_not_everyones_folder_or_a_private_one(self):
        for d in ("~/.", "~/./", "~//.", "~/. ", "~/.. /x", "~/Documents", "~/Documents/./", "%USERPROFILE%/AppData/Roaming", "%DOCUMENTS%/My Games",
                  "~/.ssh", "~/.SSH/keys", "%APPDATA%/Mozilla/Firefox", "%APPDATA%/%USERPROFILE%", "~/$HOME", "~/.config"):
            self.assertFalse(self.ok(windows=[d]), d)
        self.assertFalse(self.ok(windows="~/Old Game"))                   # read letter by letter otherwise
        self.assertFalse(self.ok(steam_common="."))
        self.assertFalse(self.ok(proton_relative="pfx/drive_c/users/steamuser"))


class Importing(unittest.TestCase):
    def test_a_set_that_reads_files_is_shown_first(self):
        g = {**copy.deepcopy(GOOD), "sources": {"s": {"format": "ini", "file": "s.ini"}}, "save_dirs": {"windows": ["%APPDATA%/Old"]}}
        with tempfile.TemporaryDirectory() as d:
            src, folder = Path(d) / "theirs.json", Path(d) / "mine"
            src.write_text(json.dumps(g))
            for answer, copies in (("n", 0), ("y", 1)):
                out = io.StringIO()
                with mock.patch.object(tracker, "ask", side_effect=[f'"{src}"', answer]), contextlib.redirect_stdout(out), \
                     contextlib.suppress(make_set.Back):
                    make_set.bring_in(folder)
                self.assertIn("s.ini in %APPDATA%/Old", out.getvalue())
                self.assertEqual(len(list(folder.glob("*.json"))), copies)


class Reports(unittest.TestCase):
    def test_a_test_counts_until_the_rule_changes(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "old_game.json"
            p.write_text(json.dumps(GOOD))
            rec = report.Recorder(GOOD, p, Path(d) / "reports")
            before, now = {"chapter": 1, "kills": 0}, {"chapter": 2, "kills": 0}
            start, end = GOOD["achievements"][:2]
            rec(tracker.State(GOOD, {}, before, None), [], {})
            st = tracker.State(GOOD, {}, now, before)
            rec(st, [start, end], {"start": {}, "end": {"imported": True}})
            saved = json.loads(rec.finish().read_text())
        self.assertEqual(saved["unlocks"][0]["before"], {"chapter": 1})
        self.assertEqual(saved["values"]["chapter"]["low"], 1)
        self.assertFalse(saved["values"]["all_kills"]["seen"])
        self.assertNotIn(d, json.dumps(saved))
        self.assertFalse(report.tested(GOOD, [saved])["start"])           # on a version the set doesn't list
        saved["program"] = {"name": "old.exe", "sha256": "a" * 64}
        self.assertEqual(report.tested(GOOD, [saved]), {"start": True, "end": False, "hunter": False})   # end was imported
        g = copy.deepcopy(GOOD)
        g["achievements"][0]["condition"]["value"] = 3
        self.assertFalse(report.tested(g, [saved])["start"])
        g = copy.deepcopy(GOOD)
        g["fields"]["chapter"]["offsets"] = ["0x20"]
        self.assertFalse(report.tested(g, [saved])["start"])
        g = copy.deepcopy(GOOD)
        g["achievements"][0]["title"] = "A new title"                     # words can change
        self.assertTrue(report.tested(g, [saved])["start"])

    def test_the_hash_follows_everything_that_decides_an_unlock(self):
        g = copy.deepcopy(GOOD)
        g["fields"]["both"] = {"src": "memory", "derive": {"count_nonzero": ["kills"]}, "verified": True}
        g["achievements"][2]["condition"] = {"field": "both", "op": ">=", "value": 1}
        first = setfile.rule_hash(g["achievements"][2], g)
        for change in (lambda x: x["fields"]["kills"].update(offsets=["0x1"]),
                       lambda x: x["fields"]["kills"].update(alternates=[{"module": "old.exe", "offsets": ["0x9"]}]), lambda x: x["achievements"][2].update(after=["start"]),
                       lambda x: x["achievements"][2].update(where={"field": "chapter", "in": [2]}),
                       lambda x: x.update(layout={"objects": {"o": {"checks": [{"fields": ["kills"], "expr": "kills < 9"}]}}})):
            other = copy.deepcopy(g)
            change(other)
            self.assertNotEqual(setfile.rule_hash(other["achievements"][2], other), first)

    def test_a_full_disk_doesnt_stop_the_test(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as out:
            p = Path(d) / "old_game.json"
            p.write_text(json.dumps(GOOD))
            rec = report.Recorder(GOOD, p, Path(d) / "reports")
            st = tracker.State(GOOD, {}, {"chapter": 2}, None)
            with mock.patch.object(Path, "write_text", side_effect=OSError("No space left")):
                rec(st, [GOOD["achievements"][0]], {})
                self.assertIsNone(rec.finish())
            self.assertIsNone(rec.saved())
            self.assertTrue(rec.finish().exists())                        # space again: nothing was lost
            with mock.patch.object(Path, "write_text", side_effect=OSError("No space left")):
                self.assertIsNone(rec.finish())
            self.assertEqual(len(rec.saved()["unlocks"]), 1)              # what was saved before that still counts
        self.assertIn("couldn't be saved", out.getvalue())

    def test_a_set_with_only_save_files_gets_a_report(self):
        g = {**copy.deepcopy(GOOD), "fields": {}, "sources": {"s": {"format": "ini", "file": "s.ini"}}}
        a = {"id": "saved", "title": "Saved", "condition": {"exists": "s"}}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "old_game.json"
            p.write_text(json.dumps(g))
            rec = report.Recorder(g, p, Path(d) / "reports")
            rec(tracker.State(g, {"s": {}}, None, None), [a], {})
            self.assertTrue(rec.finish().exists())


def rep_mark(folder):
    return json.loads(next((folder / "reports").glob("*.json")).read_text())["program"]["sha256"]


@unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("gcc") and HAVE_NUMPY, "needs Linux, gcc and numpy")
class Versions(unittest.TestCase):
    """A set's memory routes are only used on the versions of the game it lists."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.exe = self.folder / "fake_game"
        subprocess.run(["gcc", "-O0", "-o", str(self.exe), str(HERE / "native" / "fake_game.c")], check=True)
        self.p = subprocess.Popen([str(self.exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.p.stdout.readline()
        self.addCleanup(lambda: (self.p.kill(), self.p.wait()))

    def game(self, **process):
        return {"id": "fake", "name": "Fake Game", "process": {"names": ["fake_game"], "pointer_size": 8, **process},
                "fields": {"squad": {"src": "memory", "module": "fake_game", "offsets": ["0x4010", "0x10", "0x8"],
                                     "type": "i32", "verified": True}},
                "achievements": [{"id": "one", "title": "One", "description": "d", "tier": "silver", "points": 5,
                                  "condition": {"field": "squad", "op": ">=", "value": 1}}]}

    def read(self, **process):
        live = tracker.LiveGame(self.game(**process))
        with contextlib.redirect_stdout(io.StringIO()):
            live.try_attach(force=True)
            self.addCleanup(live.detach)
            return live.read_fields()["squad"]

    def test_only_listed_versions_are_read(self):
        mark = tracker.program_fingerprint(self.exe)
        self.assertEqual(self.read(), 1)                                  # a set that lists none: as before
        self.assertEqual(self.read(versions={mark: "this one"}), 1)
        self.assertIsNone(self.read(versions={"0" * 64: "another"}))

    def run_tracker(self, **process):
        said, cards = [], []
        with mock.patch.object(tracker, "data_dir", return_value=self.folder), mock.patch.object(tracker, "NOTIFY", said.append), \
             mock.patch.object(tracker, "start_popup", return_value=False), \
             mock.patch.object(tracker, "show_tracking", side_effect=lambda *_: cards.append(1)), \
             mock.patch.object(tracker, "show_popup", return_value=True), contextlib.redirect_stdout(io.StringIO()):
            tracker.run_tracker(self.game(**process), None, notify_user=True, max_seconds=1.2, uploader=make_set.NoUploads())
            return said, cards, tracker.load_unlocks("fake")

    def test_the_player_is_told_once_and_nothing_unlocks(self):
        said, cards, unlocks = self.run_tracker(versions={"0" * 64: "another"})
        self.assertEqual((len(said), cards, unlocks), (1, [], {}))
        self.assertIn("isn't supported yet", said[0])

    def test_the_now_tracking_card_shows_once(self):
        said, cards, _ = self.run_tracker()
        self.assertEqual((said, cards), ([], [1]))

    def test_a_live_test_adds_a_version_only_when_asked(self):
        path = self.folder / "old_game.json"
        new = {"program": {"name": "old.exe", "sha256": "b" * 64, "version": "old.exe, 2.1 MB, GOG"}}
        for answer, count in (("n", 1), ("y", 2)):
            path.write_text(json.dumps(GOOD))
            with mock.patch.object(tracker, "ask", return_value=answer), contextlib.redirect_stdout(io.StringIO()):
                make_set._add_version(path, {**new, "set_sha256": tracker.program_fingerprint(path)})
            self.assertEqual(len(json.loads(path.read_text())["process"]["versions"]), count)
        with mock.patch.object(tracker, "ask", return_value="y"), contextlib.redirect_stdout(io.StringIO()):
            path.write_text(json.dumps(GOOD))
            make_set._add_version(path, {**new, "set_sha256": "edited meanwhile"})
        self.assertEqual(len(json.loads(path.read_text())["process"]["versions"]), 1)

    def test_no_reader_starts_on_another_version(self):
        live = tracker.LiveGame({**self.game(versions={"0" * 64: "another"}), "engine": "oblivion"})
        with mock.patch("prism.readers.oblivion_live.Engine") as engine, contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(live.try_attach(force=True))
            live.detach()
        engine.assert_not_called()

    def test_a_game_that_closes_while_attaching(self):
        live = tracker.LiveGame(self.game(versions={"0" * 64: "x"}))
        with mock.patch.object(tracker, "running_program", side_effect=memreader.ProcessGone), contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(live.try_attach(force=True))
        self.assertFalse(live.attached)

    def test_ctrl_c_lets_go_of_the_game(self):
        with mock.patch.object(tracker.LiveGame, "detach", autospec=True) as detach, \
             mock.patch.object(tracker, "_track", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            tracker.run_tracker(self.game(), None, notify_user=False, uploader=make_set.NoUploads())
        detach.assert_called_once()

    def test_unknown_isnt_no(self):
        g = self.game()
        rule = {"not": {"field": "squad", "op": ">", "value": 5}}
        self.assertFalse(tracker.evaluate(rule, tracker.State(g, {}, None, None)))
        self.assertTrue(tracker.evaluate(rule, tracker.State(g, {}, {"squad": 1}, None)))

    def test_nothing_before_isnt_no_change(self):
        g = self.game()
        still = {"not": {"any": [{"field": "squad", "op": "changed"}]}}
        self.assertFalse(tracker.evaluate(still, tracker.State(g, {}, {"squad": 1}, None)))
        self.assertTrue(tracker.evaluate(still, tracker.State(g, {}, {"squad": 1}, {"squad": 1})))
        self.assertFalse(tracker.evaluate(still, tracker.State(g, {}, {"squad": 2}, {"squad": 1})))

    def live_test(self, g, answers=("y",), **patches):
        """test_live on the fake game for a moment, in a workshop of its own."""
        path, real = self.folder / "fake.json", tracker.run_tracker
        path.write_text(json.dumps(g))
        out = io.StringIO()
        with make_set.workshop(self.folder), mock.patch.object(tracker, "ask", side_effect=answers), \
             mock.patch.object(tracker, "start_popup", return_value=False), mock.patch.object(tracker, "show_tracking"), \
             mock.patch.object(tracker, "show_popup", return_value=True), \
             mock.patch.object(tracker, "run_tracker", lambda *a, **k: real(*a, **k, max_seconds=patches.get("seconds", 1.2))), \
             contextlib.redirect_stdout(out):
            make_set.test_live(path)
        return path, out.getvalue()

    def test_a_save_only_test_knows_its_version(self):
        saves = self.folder / "home" / "Fake Saves"
        saves.mkdir(parents=True)
        (saves / "s.ini").write_text("[a]\nx=1\n")
        g = {**self.game(), "sources": {"s": {"format": "ini", "file": "s.ini"}},
             "save_dirs": {k: ["~/Fake Saves"] for k in ("linux", "windows", "macos")},
             "fields": {"x": {"src": "s", "key": "a.x", "verified": True}}}
        g["achievements"][0]["condition"] = {"field": "x", "op": ">=", "value": 1}
        with mock.patch.dict("os.environ", {"HOME": str(self.folder / "home")}):
            self.live_test(g)
        self.assertEqual(rep_mark(self.folder), tracker.program_fingerprint(self.exe))

    def test_only_this_sets_playthrough_is_forgotten(self):
        tests = self.folder / "tests"
        tests.mkdir()
        for n in ("fake.playthrough.json", "xiii.playthrough.json", "fake.unlocks.json"):
            (tests / n).write_text("{}")
        with make_set.workshop(self.folder):
            tracker.unlocks_path("fake").write_text(json.dumps({"one": {"unlocked_at": "2026-01-01T00:00:00+00:00"}}))
        self.live_test(self.game(), seconds=0.1)
        self.assertFalse((tests / "fake.playthrough.json").exists())
        self.assertTrue((tests / "xiii.playthrough.json").exists())

    def test_the_set_edited_while_the_question_is_open(self):
        path = self.folder / "old_game.json"
        path.write_text(json.dumps(GOOD))
        mark = tracker.program_fingerprint(path)

        def edit(_q):
            path.write_text(json.dumps({**GOOD, "name": "Edited meanwhile"}))
            return "y"
        with mock.patch.object(tracker, "ask", side_effect=edit), contextlib.redirect_stdout(io.StringIO()):
            make_set._add_version(path, {"program": {"name": "o", "sha256": "b" * 64, "version": "v"}, "set_sha256": mark})
        after = json.loads(path.read_text())
        self.assertEqual((after["name"], len(after["process"]["versions"])), ("Edited meanwhile", 1))

    def test_a_failed_save_keeps_the_set(self):
        path = self.folder / "s.json"
        path.write_text(json.dumps(GOOD))
        real = Path.write_text

        def full(p, text, **kw):
            real(p, text[:20], **kw)
            raise OSError("No space left")
        with mock.patch.object(Path, "write_text", full), self.assertRaises(OSError):
            tracker.save_set(path, GOOD)
        self.assertEqual(setfile.load(path), GOOD)


@unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("gcc") and HAVE_NUMPY, "needs Linux, gcc and numpy")
class WholeWalk(unittest.TestCase):
    def test_from_nothing_to_a_packed_set(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder, exe = Path(tmp.name) / "my sets", Path(tmp.name) / "fake_game"
        subprocess.run(["gcc", "-O0", "-o", str(exe), str(HERE / "native" / "fake_game.c")], check=True)
        lock = threading.Lock()

        def start():
            p = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            p.stdout.readline()
            self.addCleanup(lambda: (p.kill(), p.wait()))
            return p

        def send(cmd):
            with lock:
                state["game"].stdin.write(cmd + "\n")
                state["game"].stdin.flush()
                state["game"].stdout.readline()
        state = {"game": start(), "value": 1}

        def squad(v):
            send(f"squad {v}")
            state["value"] = v

        def play():
            time.sleep(4.5)                # past the moment where what's already done counts as imported
            squad(12)
            time.sleep(1.5)
            send("quit")
            state["game"].wait()
        menu = iter([
            "1", "Fake Game", "", "fake_game", "2", "1",             # new set: name, running, its program, 64-bit, original
            "1", "1", "Full House", "Lead a squad of 12.", "2",      # an achievement, gold
            "3", "",                                                 # it's how the game ends; write its rule now
            "1", "Squad size", "", "1", "1",                         # a new value: a whole number in memory
            "1", "12", "",                                           # reaches 12, no other condition
            "",                                                      # back to the set
            "2", "1", "1",                                           # values: find it
            "",                                                      # back to the set
            "4",                                                     # check
            "3",                                                     # test it live
            "5",                                                     # pack it
            "", "",                                                  # back, quit
        ])

        def answer(prompt):
            p = prompt.strip()
            if p.startswith("What is the value right now"):
                return str(state["value"])
            if p.startswith("What happened"):
                squad(state["value"] + 1)
                return "+"
            if p.startswith("One more change to be sure") or p.startswith("Another check"):
                return ""
            if "go somewhere else in the game first" in p:
                send("move")
                return ""
            if p.startswith("Now change it"):
                squad(state["value"] + 1)
                return "+"
            if p.startswith("Press Enter when you're there"):        # the restart test
                send("quit")
                state["game"] = start()
                squad(3)
                return ""
            got = next(menu)
            if p == ">" and got == "3" and state.get("checked"):
                squad(3)
                threading.Thread(target=play, daemon=True).start()
            state["checked"] = state.get("checked") or got == "4"
            return got
        out = io.StringIO()
        with mock.patch.object(tracker, "ask", side_effect=answer), mock.patch.object(setfile, "installed_games", return_value=[]), \
             mock.patch.object(tracker, "start_popup", return_value=False), mock.patch.object(tracker, "send_popup", return_value=True), \
             contextlib.redirect_stdout(out), make_set.workshop(folder):
            make_set.main_menu(folder)
        text = out.getvalue()
        self.assertEqual(list(menu), [], text[-3000:])
        data = json.loads((folder / "fake_game.json").read_text())
        mark = tracker.program_fingerprint(exe)
        self.assertEqual({k: data["process"][k] for k in ("names", "pointer_size")}, {"names": ["fake_game"], "pointer_size": 8})
        self.assertEqual(list(data["process"]["versions"]), [mark])
        self.assertEqual(rep_mark(folder), mark)
        self.assertTrue(data["fields"]["squad_size"]["verified"], text[-3000:])
        self.assertEqual(data["achievements"][0]["needs"], ["squad_size"])
        self.assertEqual(data["achievements"][0]["type"], "win_condition")
        self.assertIn("1 of 1", text)
        with zipfile.ZipFile(folder / "to send" / "fake_game.zip") as z:
            names = z.namelist()
            rep = json.loads(z.read(next(n for n in names if n.startswith("reports/"))))
        self.assertIn("fake_game.json", names)
        self.assertEqual([(u["id"], u["live"]) for u in rep["unlocks"] if u["id"] != "master"], [("full_house", True)])
        self.assertEqual(rep["program"]["name"], "fake_game")
        self.assertNotIn(tmp.name, json.dumps(rep))
        self.assertEqual(paths.WORK, paths.PACKAGE.parent / "test-output")       # everything put back
        self.assertEqual(tracker.GAMES_DIR, paths.SETS_DIR)
        self.assertTrue((folder / "tests" / "fake_game.unlocks.json").exists())   # apart from the app's own unlocks


if __name__ == "__main__":
    unittest.main()
