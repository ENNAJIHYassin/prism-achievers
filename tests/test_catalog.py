# SPDX-License-Identifier: GPL-3.0-or-later
"""The app's sets: the installer's copy goes into the data folder, the website's changes come down,
only what changed is downloaded, and nothing unchecked or half-downloaded is ever used."""
import json
import os
import shutil
import tempfile
import threading
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from prism.core import catalog
import pack_assets
import testart
from prism.core import tracker

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
T0, T1, T2 = "2026-12-01T00:00:00+00:00", "2026-12-02T00:00:00+00:00", "2026-12-03T00:00:00+00:00"
_PACK = []


def packed(generated: str) -> Path:
    """The real sets, packed like the installer and the website pack them, as of `generated`
    (packed once: making the WebP badges takes a while)."""
    if not _PACK:
        d = Path(tempfile.mkdtemp()) / "games"
        pack_assets.pack(out=d, generated=T0, art=testart.fake_art() / "games")
        _PACK.append(d)
    out = Path(tempfile.mkdtemp()) / "games"
    shutil.copytree(_PACK[0], out)
    index = json.loads((out / "index.json").read_text())
    index["generated"] = generated
    (out / "index.json").write_text(json.dumps(index))
    return out


def edit(d: Path, gid: str, change, generated: str) -> None:
    """Changes one set in a packed folder and rewrites its index the way pack_assets does."""
    p = d / f"{gid}.json"
    g = json.loads(p.read_text(encoding="utf-8"))
    change(g)
    p.write_text(json.dumps(g, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    index = json.loads((d / "index.json").read_text())
    index["generated"] = generated
    e = index["sets"][gid]
    e["sha"] = e["files"][p.name] = pack_assets.sha256(p)
    if g.get("min_app"):
        e["min_app"] = g["min_app"]
    (d / "index.json").write_text(json.dumps(index))


class Site:
    """The website's /app-sets/, from a folder; counts what was downloaded."""

    def __init__(self, folder: Path):
        root = folder.parent / "site"
        (root / "app-sets").mkdir(parents=True, exist_ok=True)
        self.root, self.got = root, []
        self.serve(folder)
        site = self

        class H(SimpleHTTPRequestHandler):
            def do_GET(self):
                site.got.append(self.path)
                super().do_GET()

            def log_message(self, *a):
                pass
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(H, directory=str(root)))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def serve(self, folder: Path) -> None:
        shutil.rmtree(self.root / "app-sets")
        shutil.copytree(folder, self.root / "app-sets")

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.local = Path(tempfile.mkdtemp()) / "sets"
        self.cat = catalog.Catalog(self.local, "0.2.8")

    def tearDown(self):
        shutil.rmtree(self.local.parent, ignore_errors=True)

    def test_bundle_fills_the_working_copy(self):
        out = self.cat.from_bundle(packed(T0))
        self.assertEqual(len(out["added"]), 6)
        for gid in ("undertale", "fallout1", "ddlc"):
            g = json.loads((self.local / f"{gid}.json").read_text(encoding="utf-8"))
            for a in g["achievements"]:
                if a.get("icon"):
                    self.assertTrue((self.local / a["icon"]).is_file(), a["icon"])
        self.assertEqual(self.cat.from_bundle(packed(T0)), {"added": [], "updated": [], "removed": [], "failed": []})
        self.assertFalse(list(self.local.glob("*.part")))
        self.assertFalse(any(p.name == "index.json" for p in self.local.iterdir()))

    def test_tracker_reads_the_working_copy(self):
        """The Master each set gets from the app finds its badge in the packed copy (WebP)."""
        self.cat.from_bundle(packed(T0))
        with mock.patch.object(tracker, "GAMES_DIR", self.local):
            g = tracker.load_game("fallout1")
            master = [a for a in g["achievements"] if a["tier"] == "master"][0]
            self.assertEqual(master["icon"], "icons/fallout1/master.webp")
            self.assertTrue((self.local / master["icon"]).is_file())

    def test_website_changes_come_down_and_only_what_changed(self):
        self.cat.from_bundle(packed(T0))
        new = packed(T1)
        edit(new, "undertale", lambda g: g["achievements"][0].update(title="Renamed"), T1)
        os.remove(new / "xiii.json")                             # XIII taken off the site
        idx = json.loads((new / "index.json").read_text())
        del idx["sets"]["xiii"]
        (new / "index.json").write_text(json.dumps(idx))
        site = Site(new)
        try:
            out = self.cat.from_server(site.url)
        finally:
            site.close()
        self.assertEqual((out["updated"], out["removed"], out["failed"]), (["Undertale"], ["XIII"], []))
        self.assertEqual(json.loads((self.local / "undertale.json").read_text(encoding="utf-8"))["achievements"][0]["title"],
                         "Renamed")
        self.assertFalse((self.local / "xiii.json").exists())
        self.assertFalse((self.local / "icons" / "xiii").exists())
        # The index and Undertale's set file, nothing else: badges with the same checksum stay.
        self.assertEqual(sorted(site.got), ["/app-sets/index.json", "/app-sets/undertale.json"])

    def test_a_bad_download_changes_nothing(self):
        self.cat.from_bundle(packed(T0))
        before = (self.local / "undertale.json").read_bytes()
        new = packed(T1)
        edit(new, "undertale", lambda g: g.update(name="Undertale 2"), T1)
        (new / "undertale.json").write_text('{"tampered": true}')        # doesn't match the index any more
        site = Site(new)
        try:
            out = self.cat.from_server(site.url)
        finally:
            site.close()
        self.assertEqual(out["failed"], ["undertale"])
        self.assertEqual((self.local / "undertale.json").read_bytes(), before)

    def test_older_lists_never_win(self):
        """A website list older than what's here (or an app update bringing older sets) changes nothing."""
        new = packed(T2)
        edit(new, "undertale", lambda g: g.update(name="Newest"), T2)
        self.cat.from_bundle(new)
        old = packed(T1)
        edit(old, "undertale", lambda g: g.update(name="Older"), T1)
        self.assertEqual(self.cat.from_bundle(old)["updated"], [])
        self.assertEqual(json.loads((self.local / "undertale.json").read_text(encoding="utf-8"))["name"], "Newest")

    def test_sets_needing_a_newer_app_wait(self):
        new = packed(T1)
        edit(new, "undertale", lambda g: g.update(min_app="0.3.0"), T1)
        self.assertNotIn("Undertale", self.cat.from_bundle(new)["added"])
        self.assertFalse((self.local / "undertale.json").exists())
        self.assertIn("Undertale", catalog.Catalog(self.local, "0.3.0").from_bundle(new)["added"])

    def test_paths_outside_the_folder_are_refused(self):
        bad = {"format": 1, "generated": T2, "sets": {"evil": {"sha": "a" * 64, "files": {
            "evil.json": "a" * 64, "../../outside.txt": "b" * 64}}}}
        self.assertEqual(self.cat.apply(bad, lambda rel: b"x", "server")["added"], [])
        other = {"format": 1, "generated": T2, "sets": {"evil": {"sha": "a" * 64, "files": {
            "evil.json": "a" * 64, "icons/undertale/ruins.webp": "b" * 64}}}}      # another set's badge
        self.assertEqual(self.cat.apply(other, lambda rel: b"x", "server")["added"], [])

    def test_an_empty_list_removes_nothing(self):
        self.cat.from_bundle(packed(T0))
        out = self.cat.apply({"format": 1, "generated": T2, "sets": {}}, lambda rel: b"", "server")
        self.assertEqual(out["removed"], [])
        self.assertTrue((self.local / "undertale.json").exists())

    def test_activate_and_offline_check(self):
        bundle = packed(T0)
        with mock.patch.object(catalog, "enabled", return_value=True), \
             mock.patch.object(catalog, "bundled_dir", return_value=bundle), \
             mock.patch.object(catalog, "local_dir", return_value=self.local), \
             mock.patch.object(tracker, "GAMES_DIR", ROOT / "sets"):
            cat = catalog.activate("0.2.8")
            self.assertEqual(tracker.GAMES_DIR, self.local)
            self.assertEqual(catalog.check(cat, "http://127.0.0.1:9"), {})      # offline: quietly nothing
        with mock.patch.object(catalog, "enabled", return_value=False):
            self.assertIsNone(catalog.activate("0.2.8"))                      # running from source


if __name__ == "__main__":
    unittest.main()
