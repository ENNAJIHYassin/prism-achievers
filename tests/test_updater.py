# SPDX-License-Identifier: GPL-3.0-or-later
"""The app updating itself: only newer versions, only installers that match their checksum, quietly."""
import hashlib
import json
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from prism.app import release_sig
from prism.app import updater

INSTALLER = b"MZ" + b"\x00" * 5000 + b"fake installer"


class Site(BaseHTTPRequestHandler):
    latest = None             # what /api/v1/app/latest answers (None: 404)
    body = INSTALLER          # what /download/<file> serves
    downloads = 0

    def do_GET(self):
        if self.path == "/api/v1/app/latest":
            if Site.latest is None:
                return self._send(404, b'{"error":"No release published yet."}')
            return self._send(200, json.dumps(Site.latest).encode())
        if self.path.startswith("/download/"):
            Site.downloads += 1
            return self._send(200, Site.body, "application/octet-stream")
        self._send(404, b"{}")

    def _send(self, status, body, ctype="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def release(version="0.2.0", body=INSTALLER):
    return {"version": version, "file": f"PrismAchieversSetup-{version}.exe",
            "sha256": hashlib.sha256(body).hexdigest(), "size": len(body), "url": f"/download/PrismAchieversSetup-{version}.exe"}


class UpdaterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.httpd.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        # These tests are about the checksum and the install; the release key has its own test below.
        # (release_key.py holds the real key, which these unsigned test releases would fail.)
        patch = mock.patch.object(updater.release_key, "PUBLIC_KEY", "")
        patch.start()
        self.addCleanup(patch.stop)
        self.data = Path(tempfile.mkdtemp())
        Site.latest, Site.body, Site.downloads = None, INSTALLER, 0
        self.u = updater.Updater(self.url, "0.1.0", self.data)

    def tearDown(self):
        shutil.rmtree(self.data, ignore_errors=True)

    def test_versions(self):
        self.assertTrue(updater.newer("0.10.0", "0.9.3"))
        self.assertTrue(updater.newer("1.0", "0.99.99"))
        self.assertFalse(updater.newer("0.1.0", "0.1.0"))
        self.assertFalse(updater.newer("0.0.9", "0.1.0"))

    def test_nothing_published(self):
        self.assertIsNone(self.u.check())
        self.assertFalse(self.u.ready())

    def test_same_or_older_version_is_ignored(self):
        Site.latest = release("0.1.0")
        self.assertIsNone(self.u.check())
        self.assertEqual(Site.downloads, 0)

    def test_newer_version_downloads_once(self):
        Site.latest = release("0.2.0")
        p = self.u.check()
        self.assertEqual(p["version"], "0.2.0")
        self.assertEqual((self.data / "updates" / "PrismAchieversSetup-0.2.0.exe").read_bytes(), INSTALLER)
        self.assertTrue(self.u.ready())
        self.u.check()
        self.assertEqual(Site.downloads, 1)                 # already here: not downloaded again
        self.assertFalse(list((self.data / "updates").glob("*.part")))

    def test_mismatched_download_is_thrown_away(self):
        Site.latest = release("0.2.0")
        Site.body = INSTALLER[:-1] + b"!"                   # same size, different bytes
        with self.assertRaises(ValueError):
            self.u.check()
        self.assertFalse(self.u.ready())
        self.assertFalse(list((self.data / "updates").glob("*.exe")))

    def test_odd_answers_are_ignored(self):
        for bad in ({"version": "9.0.0", "file": "evil.exe", "sha256": "a" * 64, "size": 10},
                    {"version": "9.0.0", "file": "PrismAchieversSetup-9.0.0.exe", "sha256": "nope", "size": 10},
                    {"version": "9.0.0", "file": "../PrismAchieversSetup-9.0.0.exe", "sha256": "a" * 64, "size": 10}):
            Site.latest = bad
            self.assertIsNone(self.u.check())

    def test_installs_silently_and_restarts(self):
        Site.latest = release("0.2.0")
        self.u.check()
        with mock.patch.object(updater, "can_self_update", return_value=True), \
             mock.patch.object(updater, "signer", return_value=None), \
             mock.patch.object(updater.subprocess, "Popen") as popen:
            self.assertTrue(self.u.install())
        args = popen.call_args[0][0]
        self.assertTrue(args[0].endswith("PrismAchieversSetup-0.2.0.exe"))
        for flag in ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/RESTARTAPP=1"):
            self.assertIn(flag, args)

    def test_gives_up_on_a_version_after_two_failed_installs(self):
        Site.latest = release("0.2.0")
        self.u.check()
        with mock.patch.object(updater, "can_self_update", return_value=True), \
             mock.patch.object(updater, "signer", return_value=None), \
             mock.patch.object(updater.subprocess, "Popen"):
            self.assertTrue(self.u.install())
            self.assertTrue(self.u.install())               # the app came back still on 0.1.0
            self.assertFalse(self.u.install())
        self.assertIsNone(self.u.check())
        Site.latest = release("0.2.1", INSTALLER + b"1")    # a newer version tries again
        Site.body = INSTALLER + b"1"
        self.assertEqual(self.u.check()["version"], "0.2.1")

    def test_signed_app_takes_only_the_same_publisher(self):
        Site.latest = release("0.2.0")
        self.u.check()
        p = self.u.pending()
        with mock.patch.object(updater, "can_self_update", return_value=True):
            with mock.patch.object(updater, "signer", side_effect=["CN=Prism Achievers", "CN=Someone Else"]):
                self.assertFalse(self.u.verify(p))
            with mock.patch.object(updater, "signer", side_effect=["CN=Prism Achievers", "CN=Prism Achievers"]):
                self.assertTrue(self.u.verify(p))
            with mock.patch.object(updater, "signer", side_effect=[None]):     # unsigned app (before code signing)
                self.assertTrue(self.u.verify(p))

    def test_after_the_update_the_installer_is_cleaned_up(self):
        Site.latest = release("0.2.0")
        self.u.check()
        now = updater.Updater(self.url, "0.2.0", self.data)    # the app restarted as 0.2.0
        self.assertFalse(now.ready())
        now.clean()
        self.assertFalse(list((self.data / "updates").glob("*.exe")))

    def test_with_a_release_key_only_releases_signed_with_it_install(self):
        seed, other = bytes(range(32)), bytes(range(1, 33))
        key = release_sig.public_key(seed).hex()

        def signed(info, by):
            return {**info, "sig": release_sig.sign(by, release_sig.message(info["version"], info["file"], info["sha256"],
                                                                             info["size"])).hex()}
        with mock.patch.object(updater.release_key, "PUBLIC_KEY", key):
            Site.latest = release("0.2.0")                            # not signed: someone else put it there
            self.assertIsNone(self.u.check())
            Site.latest = signed(release("0.2.0"), other)             # signed, but not with our key
            self.assertIsNone(self.u.check())
            forged = signed(release("0.2.0"), seed)
            forged["sha256"] = hashlib.sha256(b"other bytes").hexdigest()   # our signature, another installer
            self.assertIsNone(self.u.check())
            self.assertEqual(Site.downloads, 0)                       # none of them was even downloaded
            Site.latest = signed(release("0.2.0"), seed)
            p = self.u.check()
            self.assertEqual(p["version"], "0.2.0")
            self.assertTrue(self.u.verify(p))
            self.assertFalse(self.u.verify({**p, "sig": None}))      # checked again right before installing
        # An app without a key built in (before the first signed release): the checksum only, as before.
        self.assertTrue(updater.signed_by_us(release("0.2.0"), key=""))

    def test_not_from_source(self):
        Site.latest = release("0.2.0")
        self.u.check()
        with mock.patch.object(updater, "can_self_update", return_value=False):
            self.assertFalse(self.u.install())


if __name__ == "__main__":
    unittest.main()
