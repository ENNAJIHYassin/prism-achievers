# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline-first sync: unlocks stay pending while offline and upload exactly once when online."""
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from prism.core import sync


class FakeServer(BaseHTTPRequestHandler):
    received = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.headers["Authorization"] == "Bearer secret"
        FakeServer.received.extend(body["unlocks"])
        out = json.dumps({"accepted": [f"{u['game_id']}/{u['achievement_id']}" for u in body["unlocks"]]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / "undertale.unlocks.json").write_text(json.dumps({
            "ruins": {"unlocked_at": "2026-11-22T13:31:10.000+00:00"},
            "mouse": {"unlocked_at": "2026-11-22T13:45:00.000+00:00"}}))
        FakeServer.received = []

    def test_without_account_everything_stays_pending(self):
        n, msg = sync.upload(self.d)
        self.assertEqual(n, 0)
        self.assertIn("2 unlock(s) waiting", msg)
        self.assertEqual(len(sync.pending(self.d)), 2)

    def test_offline_keeps_pending(self):
        (self.d / "config.json").write_text(json.dumps({"server": "http://127.0.0.1:9", "token": "secret"}))
        n, msg = sync.upload(self.d, timeout=2)
        self.assertEqual(n, 0)
        self.assertIn("retry", msg)
        self.assertEqual(len(sync.pending(self.d)), 2)

    def test_online_uploads_once(self):
        srv = HTTPServer(("127.0.0.1", 0), FakeServer)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        (self.d / "config.json").write_text(json.dumps({"server": f"http://127.0.0.1:{srv.server_port}", "token": "secret"}))
        self.assertEqual(sync.upload(self.d)[0], 2)
        self.assertEqual(sync.pending(self.d), [])
        self.assertEqual(sync.upload(self.d), (0, "nothing to upload"))     # no duplicates
        self.assertEqual([u["achievement_id"] for u in FakeServer.received], ["ruins", "mouse"])
        # A new unlock made later (offline or not) is the only thing sent next time.
        u = json.loads((self.d / "undertale.unlocks.json").read_text())
        u["exodus"] = {"unlocked_at": "2026-11-23T10:00:00.000+00:00"}
        (self.d / "undertale.unlocks.json").write_text(json.dumps(u))
        self.assertEqual(sync.upload(self.d)[0], 1)
        self.assertEqual(len(FakeServer.received), 3)


    def test_a_new_link_sends_everything_again(self):
        """Unlocks sent to a test server, or to another account, still go to the website and account
        this PC is linked to now (a real case: 10 unlocks sent to a local test server never reached
        the live site)."""
        srv = HTTPServer(("127.0.0.1", 0), FakeServer)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        url = f"http://127.0.0.1:{srv.server_port}"
        # A ledger from before (no owner): everything was "sent", but somewhere else.
        (self.d / "synced.json").write_text(json.dumps({
            "undertale/ruins": "sent 2026-11-22T13:31:10.000+00:00",
            "undertale/mouse": "sent 2026-11-22T13:45:00.000+00:00"}))
        (self.d / "config.json").write_text(json.dumps({"server": url, "token": "secret", "steam_id": "1"}))
        self.assertEqual(len(sync.pending(self.d)), 2)
        self.assertEqual(sync.upload(self.d)[0], 2)
        self.assertEqual(sync.pending(self.d), [])
        # Linked again to the same account: nothing new to send.
        (self.d / "config.json").write_text(json.dumps({"server": url + "/", "token": "secret", "steam_id": "1"}))
        self.assertEqual(sync.pending(self.d), [])
        # Linked to another account: both go up again, to that account.
        (self.d / "config.json").write_text(json.dumps({"server": url, "token": "secret", "steam_id": "2"}))
        self.assertEqual(sync.upload(self.d)[0], 2)
        self.assertEqual(len(FakeServer.received), 4)


class Revoked(BaseHTTPRequestHandler):
    """A website that no longer knows this PC (unlinked there, or the account was deleted)."""

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        out = b'{"error":"This PC isn\'t linked."}'
        self.send_response(401)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


class UnlinkedOnTheWebsite(unittest.TestCase):
    def test_forgets_the_link_and_tells_the_app_once(self):
        d = Path(tempfile.mkdtemp())
        (d / "undertale.unlocks.json").write_text(json.dumps({"ruins": {"unlocked_at": "2026-11-22T13:31:10.000+00:00"}}))
        srv = HTTPServer(("127.0.0.1", 0), Revoked)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        sync.save_config(d, {"server": f"http://127.0.0.1:{srv.server_port}", "token": "old"})
        told = []
        up = sync.Uploader(d, log=lambda m: None, on_unlinked=lambda: told.append(1))
        up.start()
        up.poke()
        for _ in range(50):
            if told:
                break
            threading.Event().wait(0.1)
        self.assertEqual(told, [1])
        self.assertEqual(sync.config(d), {})
        self.assertEqual(len(sync.pending(d)), 1)            # the unlock waits for the next link

    def test_a_fresh_link_is_kept(self):
        d = Path(tempfile.mkdtemp())
        sync.save_config(d, {"server": "x", "token": "new"})
        sync.forget_link(d, "old")                           # a late answer about the previous link
        self.assertEqual(sync.config(d)["token"], "new")


if __name__ == "__main__":
    unittest.main()


class Website(BaseHTTPRequestHandler):
    """Keeps what it's sent, and lists it back (GET /api/v1/device/unlocks)."""
    have: dict = {}

    def _send(self, code, obj):
        out = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer secret":
            return self._send(401, {"error": "unlinked"})
        self._send(200, {"unlocks": list(Website.have.values())})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        for u in body["unlocks"]:
            Website.have[f"{u['game_id']}/{u['achievement_id']}"] = {**u, "casual": int(u.get("casual", False)),
                                                                    "review": "ok"}
        self._send(200, {"accepted": [f"{u['game_id']}/{u['achievement_id']}" for u in body["unlocks"]]})

    def log_message(self, *a):
        pass


class SyncNow(unittest.TestCase):
    """"Sync my achievements now" in the tray menu."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / "undertale.unlocks.json").write_text(json.dumps({
            "ruins": {"unlocked_at": "2026-11-22T13:31:10.000+00:00"},
            "mouse": {"unlocked_at": "2026-11-22T13:45:00.000+00:00"}}))
        Website.have = {}
        srv = HTTPServer(("127.0.0.1", 0), Website)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        self.url = f"http://127.0.0.1:{srv.server_port}"

    def link(self, token="secret"):
        (self.d / "config.json").write_text(json.dumps({"server": self.url, "token": token, "steam_id": "1"}))

    def test_not_linked(self):
        self.assertEqual(sync.sync_now(self.d)[0], False)
        self.assertIn("Link this PC", sync.sync_now(self.d)[1])

    def test_offline(self):
        (self.d / "config.json").write_text(json.dumps({"server": "http://127.0.0.1:9", "token": "secret"}))
        ok, msg = sync.sync_now(self.d, timeout=2)
        self.assertFalse(ok)
        self.assertIn("Couldn't reach", msg)

    def test_sends_what_the_website_lacks_even_if_the_ledger_says_sent(self):
        self.link()
        sync.upload(self.d)
        self.assertEqual(sync.sync_now(self.d), (True, "All synced up! Your 2 achievement(s) on this PC are on your profile."))
        del Website.have["undertale/mouse"]                      # lost on the website's side
        self.assertEqual(sync.pending(self.d), [])               # the ledger alone would never notice
        ok, msg = sync.sync_now(self.d)
        self.assertTrue(ok)
        self.assertIn("Sent 1 missing", msg)
        self.assertIn("undertale/mouse", Website.have)
        self.assertTrue(sync.sync_now(self.d)[0])

    def test_verified_here_but_casual_there_is_sent_again(self):
        self.link()
        sync.upload(self.d)
        Website.have["undertale/ruins"].update(casual=1, unlocked_at="2026-11-01T00:00:00.000+00:00")
        ok, msg = sync.sync_now(self.d)
        self.assertIn("Sent 1 missing", msg)
        self.assertEqual(Website.have["undertale/ruins"]["casual"], 0)

    def test_unlinked_on_the_website(self):
        self.link(token="old")
        ok, msg = sync.sync_now(self.d)
        self.assertFalse(ok)
        self.assertIn("link was removed", msg)
        self.assertFalse((self.d / "config.json").exists())


class Beats(BaseHTTPRequestHandler):
    """Records check-ins (with their trail) and unlock uploads, in arrival order."""
    log: list = []
    up = True

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if not Beats.up:
            self.send_response(503); self.send_header("Content-Length", "0"); self.end_headers(); return
        Beats.log.append((self.path, body))
        out = json.dumps({"accepted": [f"{u['game_id']}/{u['achievement_id']}" for u in body.get("unlocks", [])],
                          "casual": []}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


class Trail(unittest.TestCase):
    """Proof of play: trail points ride on the check-ins, and are never lost before an unlock's upload."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        Beats.log, Beats.up = [], True
        srv = HTTPServer(("127.0.0.1", 0), Beats)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        (self.d / "config.json").write_text(json.dumps({"server": f"http://127.0.0.1:{srv.server_port}", "token": "t",
                                                        "steam_id": "1"}))
        self.u = sync.Uploader(self.d, log=lambda m: None)

    def pt(self, n):
        return {"t": f"2026-12-12T00:0{n}:00.000+00:00", "s": 1, "v": {"plot": n}}

    def test_sent_with_the_check_in_then_cleared(self):
        self.u.set_playing("undertale", True)
        self.u.add_trail("undertale", self.pt(1))
        self.u.add_trail("undertale", self.pt(2))
        self.u._heartbeats()
        path, body = Beats.log[-1]
        self.assertEqual(path, "/api/v1/heartbeat")
        self.assertEqual([p["v"]["plot"] for p in body["trail"]], [1, 2])
        self.assertEqual(self.u.trail["undertale"], [])

    def test_kept_while_offline(self):
        self.u.set_playing("undertale", True)
        self.u.add_trail("undertale", self.pt(1))
        Beats.up = False
        self.u._heartbeats()
        self.assertEqual(len(self.u.trail["undertale"]), 1)
        Beats.up = True
        self.u.playing["undertale"] = 0.0
        self.u._heartbeats()
        self.assertEqual(Beats.log[-1][1]["trail"][0]["v"]["plot"], 1)

    def test_an_unlock_waiting_sends_the_trail_first(self):
        self.u.set_playing("undertale", True)
        self.u._heartbeats()                                   # the regular one: next is in 5 minutes
        self.u.add_trail("undertale", self.pt(3))
        (self.d / "undertale.unlocks.json").write_text(json.dumps({"ruins": {
            "unlocked_at": "2026-12-12T00:03:00.000+00:00", "proof": {"now": {"room_name": "room_ruins2"}, "prev": {}, "s": 1}}}))
        self.u._heartbeats()                                   # not due, but an unlock is waiting
        sync.upload(self.d)
        paths = [p for p, _ in Beats.log]
        self.assertEqual(paths[-2:], ["/api/v1/heartbeat", "/api/v1/unlocks"])
        self.assertEqual(Beats.log[-2][1]["trail"][0]["v"]["plot"], 3)
        self.assertEqual(Beats.log[-1][1]["unlocks"][0]["proof"]["now"]["room_name"], "room_ruins2")

    def test_the_last_minutes_go_up_when_the_game_closes(self):
        self.u.set_playing("undertale", True)
        self.u._heartbeats()
        self.u.add_trail("undertale", self.pt(4))
        self.u.set_playing("undertale", False)
        self.u._heartbeats()
        self.assertEqual(Beats.log[-1][1]["trail"][0]["v"]["plot"], 4)
