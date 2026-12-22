# SPDX-License-Identifier: GPL-3.0-or-later
"""packaging/release.py's changelog: what the Download page shows. Run: python -m unittest test_release -v"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

import release  # noqa: E402


class Changelog(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "changelog.json"
        self.path.write_text(json.dumps({"versions": [
            {"version": "0.2.9", "date": None, "notes": ["Not out yet"]},
            {"version": "0.2.8", "date": None, "notes": ["Written ahead"]},
            {"version": "0.2.7", "date": "2026-12-12", "notes": ["Proof of play"]},
            {"version": "0.2.10", "date": "2026-12-20", "notes": ["A later one, oddly placed"]}]}))

    def test_written_ahead_gets_its_date_and_later_ones_stay_private(self):
        public, notes = release.changelog_for("0.2.8", [], "2026-12-15", self.path)
        self.assertEqual(notes, ["Written ahead"])
        self.assertEqual([e["version"] for e in public["versions"]], ["0.2.8", "0.2.7"])
        self.assertEqual(public["versions"][0]["date"], "2026-12-15")
        saved = json.loads(self.path.read_text())["versions"]
        self.assertEqual([e["version"] for e in saved], ["0.2.10", "0.2.9", "0.2.8", "0.2.7"])   # newest first, 10 > 9

    def test_notes_given_win_and_the_date_is_kept(self):
        release.changelog_for("0.2.7", ["Proof of play, again"], "2026-12-30", self.path)
        e = next(e for e in json.loads(self.path.read_text())["versions"] if e["version"] == "0.2.7")
        self.assertEqual((e["notes"], e["date"]), (["Proof of play, again"], "2026-12-12"))

    def test_a_new_version_needs_notes(self):
        with self.assertRaises(SystemExit):
            release.changelog_for("0.3.0", [], "2026-12-30", self.path)
        public, _ = release.changelog_for("0.3.0", ["New"], "2026-12-30", self.path)
        self.assertEqual(public["versions"][0], {"version": "0.3.0", "date": "2026-12-30", "notes": ["New"]})

    def test_the_real_changelog_is_valid(self):
        log = json.loads((Path(__file__).resolve().parent.parent / "changelog.json").read_text(encoding="utf-8"))
        for e in log["versions"]:
            self.assertRegex(e["version"], r"^\d+\.\d+\.\d+$")
            self.assertTrue(e["notes"] and all(isinstance(n, str) and n for n in e["notes"]), e["version"])
        keys = [release._vkey(e["version"]) for e in log["versions"]]
        self.assertEqual(keys, sorted(keys, reverse=True))


if __name__ == "__main__":
    unittest.main()


class Signing(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / release.KEY_FILE).parent.mkdir(parents=True)
        (self.root / release.KEY_FILE).write_text('"""key"""\nPUBLIC_KEY = ""\n')
        self.key = self.root / "offline" / "release-signing.key"
        self.info = {"version": "0.2.11", "file": "PrismAchieversSetup-0.2.11.exe", "sha256": "ab" * 32, "size": 123}

    def test_no_key_yet_means_unsigned(self):
        self.assertIsNone(release.signature(self.info, self.key, self.root))

    def test_make_key_then_sign(self):
        from prism.app import release_sig
        pub = release.make_key(self.key, self.root)
        self.assertEqual(release.built_in_key(self.root), pub)
        self.assertEqual(len(bytes.fromhex(self.key.read_text().strip())), 32)
        sig = release.signature(self.info, self.key, self.root)
        self.assertTrue(release_sig.verify(bytes.fromhex(pub), release_sig.message("0.2.11", self.info["file"], "ab" * 32, 123),
                                           bytes.fromhex(sig)))
        with self.assertRaises(SystemExit):                 # never a second key
            release.make_key(self.key, self.root)
        with self.assertRaises(SystemExit):                 # the key file is missing: no release
            release.signature(self.info, self.root / "nope.key", self.root)
        other = self.root / "other.key"
        other.write_text("11" * 32)
        with self.assertRaises(SystemExit):                 # another key than the apps know: no release
            release.signature(self.info, other, self.root)


class CommitChangelog(unittest.TestCase):
    def test_commits_only_the_changelog_and_pushes(self):
        import subprocess
        root = Path(tempfile.mkdtemp())
        remote = Path(tempfile.mkdtemp())
        run = lambda *a, cwd=root: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)
        run("init", "-q", "--bare", cwd=remote)
        run("init", "-q", "-b", "main")
        run("config", "user.name", "T")
        run("config", "user.email", "t@example.com")
        (root / "changelog.json").write_text("{}")
        (root / "other.py").write_text("x = 1")
        run("add", ".")
        run("commit", "-q", "-m", "start")
        run("remote", "add", "origin", str(remote))
        run("push", "-q", "-u", "origin", "main")
        (root / "changelog.json").write_text('{"versions": []}')
        (root / "other.py").write_text("x = 2")                   # someone's work in progress: not committed
        self.assertTrue(release.commit_changelog("9.9.9", root))
        log = subprocess.run(["git", "log", "--format=%s", "origin/main"], cwd=root, capture_output=True, text=True).stdout
        self.assertEqual(log.split("\n")[0], "Release 9.9.9")
        status = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True).stdout
        self.assertIn("other.py", status)
        self.assertNotIn("changelog.json", status)
        self.assertTrue(release.commit_changelog("9.9.9", root))  # nothing new: fine

    def test_commit_changelog_from_a_detached_submodule(self):
        import subprocess
        base = Path(tempfile.mkdtemp())
        run = lambda *a, cwd: subprocess.run(["git", "-c", "protocol.file.allow=always", *a], cwd=cwd, check=True,
                                             capture_output=True)
        def repo(path, files):
            path.mkdir()
            run("init", "-q", "-b", "main", cwd=path)
            for k, v in (("user.name", "T"), ("user.email", "t@example.com")):
                run("config", k, v, cwd=path)
            for name, text in files.items():
                (path / name).write_text(text)
            run("add", ".", cwd=path)
            run("commit", "-q", "-m", "start", cwd=path)
            run("config", "receive.denyCurrentBranch", "ignore", cwd=path)
        repo(base / "app-origin", {"changelog.json": "{}"})
        repo(base / "site-origin", {"README.md": "site"})
        site = base / "site"
        run("clone", "-q", str(base / "site-origin"), str(site), cwd=base)
        run("submodule", "add", "-q", str(base / "app-origin"), "app", cwd=site)
        for k, v in (("user.name", "T"), ("user.email", "t@example.com")):
            run("config", k, v, cwd=site)
            run("config", k, v, cwd=site / "app")
        run("commit", "-q", "-m", "app", cwd=site)
        run("push", "-q", "origin", "main", cwd=site)
        app = site / "app"
        run("checkout", "-q", "--detach", cwd=app)                       # how a submodule checkout looks
        (app / "changelog.json").write_text('{"versions": []}')
        self.assertTrue(release.commit_changelog("9.9.9", app))
        last = lambda cwd, ref: subprocess.run(["git", "log", "-1", "--format=%s", ref], cwd=cwd, capture_output=True,
                                               text=True).stdout.strip()
        self.assertEqual(last(base / "app-origin", "main"), "Release 9.9.9")
        self.assertEqual(last(base / "site-origin", "main"), "app: Release 9.9.9")
        self.assertEqual(last(app, "main"), "Release 9.9.9")

    def test_commit_changelog_keeps_unpublished_work_on_main_and_retries_a_failed_push(self):
        import subprocess
        base = Path(tempfile.mkdtemp())
        run = lambda *a, cwd: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)
        origin, app = base / "origin", base / "app"
        origin.mkdir()
        run("init", "-q", "--bare", "-b", "main", cwd=origin)
        run("clone", "-q", str(origin), str(app), cwd=base)
        for k, v in (("user.name", "T"), ("user.email", "t@example.com")):
            run("config", k, v, cwd=app)
        (app / "changelog.json").write_text("{}")
        run("add", ".", cwd=app)
        run("commit", "-q", "-m", "start", cwd=app)
        run("push", "-q", "origin", "main", cwd=app)
        (app / "work.py").write_text("x = 1")
        run("add", "work.py", cwd=app)
        run("commit", "-q", "-m", "work in progress", cwd=app)          # on main, not pushed
        run("checkout", "-q", "--detach", "HEAD~1", cwd=app)
        (app / "changelog.json").write_text('{"versions": []}')
        run("remote", "set-url", "origin", str(base / "nowhere"), cwd=app)
        self.assertFalse(release.commit_changelog("9.9.9", app))         # the push fails: said so
        run("remote", "set-url", "origin", str(origin), cwd=app)
        self.assertTrue(release.commit_changelog("9.9.9", app))          # again: pushes the commit made before
        last = lambda ref, cwd: subprocess.run(["git", "log", "-1", "--format=%s", ref], cwd=cwd, capture_output=True,
                                               text=True).stdout.strip()
        self.assertEqual(last("main", origin), "Release 9.9.9")
        self.assertEqual(last("main", app), "work in progress")         # local main kept its own commit

