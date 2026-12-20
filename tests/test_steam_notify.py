# SPDX-License-Identifier: GPL-3.0-or-later
"""Unlock popups shown by Steam (steam_notify.py): when Steam shows them, what it's given, and the fallback."""
import json
import shutil
import subprocess
import tempfile
import time
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

from prism.steam import notify as steam_notify
from prism.core import tracker


class WhereItShows(unittest.TestCase):
    def test_rules(self):
        show = steam_notify.steam_should_show
        self.assertFalse(show(True, None, deck=True))                            # this Steam has no NotificationStore
        self.assertFalse(show(False, {"in_game": False, "overlay": None}))       # the desktop: our own popup
        self.assertFalse(show(True, {"in_game": False, "overlay": None}))        # Big Picture on Windows: ours too
        self.assertFalse(show(True, {"in_game": True, "overlay": True}))
        self.assertTrue(show(False, {"in_game": True, "overlay": False}, deck=True))   # Game Mode: Steam's, over anything

    def test_deck_detection(self):
        with mock.patch.object(steam_notify.sys, "platform", "linux"), \
                mock.patch.dict(steam_notify.os.environ, {"SteamDeck": "1"}, clear=True):
            self.assertTrue(steam_notify.on_steam_deck())
        with mock.patch.object(steam_notify.sys, "platform", "win32"), \
                mock.patch.dict(steam_notify.os.environ, {"SteamDeck": "1"}, clear=True):
            self.assertFalse(steam_notify.on_steam_deck())


class WhatSteamIsGiven(unittest.TestCase):
    def test_spec_carries_tier_points_and_rarity(self):
        s = steam_notify.spec({"tier": "gold", "points": 15, "rarity": 14.24})
        self.assertEqual(s, {"t": "gold", "n": "GOLD", "p": 15, "r": "rare", "rl": "RARE", "s": 0.45, "pct": 14.2})
        self.assertNotIn("r", steam_notify.spec({"tier": "silver", "points": 5}))     # no rarity yet

    def test_badge_from_the_website_when_it_is_a_set_icon(self):
        icon = tracker.GAMES_DIR / "icons" / "undertale" / "spare_toriel.png"
        url = steam_notify.image_url({"icon": str(icon), "tier": "silver"}, "https://prismachievers.com/", tracker.GAMES_DIR)
        self.assertEqual(url, "https://prismachievers.com/icons/undertale/spare_toriel.png")

    def test_test_popups_get_a_drawn_badge(self):
        url = steam_notify.image_url({"tier": "gold", "letter": "P"}, "https://prismachievers.com", tracker.GAMES_DIR)
        self.assertTrue(url.startswith("data:image/png;base64,"))

    def test_sounds_match_our_own_popup(self):
        self.assertEqual(steam_notify.sound_names({"tier": "silver"}), [(0.0, "silver")])
        self.assertEqual(steam_notify.sound_names({"tier": "diamond", "rarity": 3.0}), [(0.0, "diamond_rare")])
        m = steam_notify.sound_names({"tier": "master"})
        self.assertEqual([n for _, n in m], ["master", "master_close"])


class FakePage:
    evals: list = []
    state = {"in_game": False, "overlay": None}
    result = {"ok": True, "built": "steam", "muted": True}

    def __init__(self, target):
        self.ws = mock.Mock()

    def eval(self, expr):
        FakePage.evals.append(expr)
        return FakePage.state if expr is steam_notify.STATE_JS else FakePage.result

    def close(self):
        pass


def targets(big_picture=True):
    t = [{"title": "SharedJSContext", "webSocketDebuggerUrl": "ws://s", "type": "page"}]
    if big_picture:
        t.append({"title": "Steam Big Picture Mode", "webSocketDebuggerUrl": "ws://b", "type": "page"})
    return t


class Routing(unittest.TestCase):
    def setUp(self):
        FakePage.evals = []
        FakePage.state = {"in_game": False, "overlay": None}
        FakePage.result = {"ok": True, "built": "steam", "muted": True}
        self.played, self.own = [], []

    def router(self):
        r = steam_notify.Router.__new__(steam_notify.Router)
        r.fallback, r.port, r.server, r.games_dir = self.own.append, 0, "https://prismachievers.com", tracker.GAMES_DIR
        r.play, r.last = self.played.append, {}
        return r

    def show(self, payload, big_picture=True, deck=True):
        from prism.steam import panel as steam_panel
        with mock.patch.object(steam_panel, "list_targets", lambda _p: targets(big_picture)), \
                mock.patch.object(steam_panel, "Page", FakePage), mock.patch.object(steam_notify, "on_steam_deck", lambda: deck):
            r = self.router()
            return r, r.show(payload)

    def test_game_mode_goes_through_steam_with_our_sound(self):
        r, shown = self.show({"title": "Spare Toriel", "description": "Spare her.", "tier": "gold", "points": 15,
                              "rarity": 12.5, "appid": 391540})
        self.assertTrue(shown)
        self.assertEqual(self.played, ["gold"])
        sent = FakePage.evals[-1]
        self.assertIn("(391540, ", sent)
        ours = json.loads(sent[sent.rindex(", {\"title\"") + 2:-1])
        self.assertEqual((ours["title"], ours["desc"], ours["rarity"]), ("Spare Toriel", "Spare her.", 12.5))
        mark = json.loads(urllib.parse.unquote(ours["image"].split(steam_notify.MARK)[1]))
        self.assertEqual((mark["t"], mark["rl"]), ("gold", "RARE"))

    def test_windows_keeps_our_own_popup_even_in_big_picture(self):
        r, shown = self.show({"title": "x", "tier": "silver"}, big_picture=True, deck=False)
        self.assertFalse(shown)
        self.assertEqual(r.last["route"], "own")
        self.assertEqual(self.played, [])
        self.assertEqual(FakePage.evals, [])                   # doesn't even ask Steam

    def test_steam_refusing_falls_back(self):
        FakePage.result = {"ok": False, "why": "no NotificationStore"}
        _, shown = self.show({"title": "x", "tier": "silver"})
        self.assertFalse(shown)
        self.assertEqual(self.played, [])

    def test_worker_hands_refusals_to_our_popup(self):
        r = steam_notify.Router(self.own.append, 0, play=self.played.append)
        with mock.patch.object(r, "show", return_value=False):
            r.submit({"title": "x", "tier": "silver"})
            for _ in range(50):
                if self.own:
                    break
                time.sleep(0.02)
        self.assertEqual(self.own, [{"title": "x", "tier": "silver"}])


class TrackerUsesTheRouter(unittest.TestCase):
    def test_unlocks_go_to_the_router_and_tracking_cards_stay_ours(self):
        got, own = [], []
        router = mock.Mock(submit=got.append)
        with mock.patch.object(tracker, "STEAM_POPUPS", router), mock.patch.object(tracker, "_send_own", lambda p: own.append(p) or True):
            self.assertTrue(tracker.send_popup({"tier": "diamond", "title": "a"}))
            self.assertTrue(tracker.send_popup({"tier": "tracking", "game": "Undertale"}))
        self.assertEqual([p["title"] for p in got], ["a"])
        self.assertEqual([p["tier"] for p in own], ["tracking"])

    def test_payload_has_the_steam_app_id(self):
        sent = []
        with mock.patch.object(tracker, "send_popup", lambda p: sent.append(p) or True):
            tracker.show_popup({"name": "Undertale", "steam_appid": 391540}, {"title": "t", "points": 5}, "silver")
        self.assertEqual(sent[0]["appid"], 391540)


@unittest.skipUnless(shutil.which("node"), "needs node")
class SendScript(unittest.TestCase):
    """SEND_JS against a stand-in for Steam's NotificationStore: read-only OnNotification, like the real one."""

    def run_js(self, steam_builds: bool) -> dict:
        harness = r"""
        const te = new TextEncoder();
        const vi = (v) => { v = BigInt(v); const a = []; do { let x = Number(v & 127n); v >>= 7n; if (v) x |= 128; a.push(x); } while (v); return a; };
        function msg() { const p = []; const s = (fn, t) => { const r = te.encode(t); p.push(...vi(fn << 3 | 2), ...vi(r.length), ...r); };
          const v = (fn, x) => p.push(...vi(fn << 3), ...vi(x)); const fl = (fn, x) => { const r = new Uint8Array(4); new DataView(r.buffer).setFloat32(0, x, true); p.push(...vi(fn << 3 | 5), ...r); };
          s(1, '1'); v(2, 391540); s(3, 'won a race'); s(4, 'You placed 1st!'); s(5, '/clientassets/achievements/270880/x.jpg'); v(6, 1); v(7, 1622670460);
          fl(8, 0); fl(9, 0); fl(10, 0); fl(11, 10); return new Uint8Array(p); }
        const got = [], sounds = [];
        class Store { PlayNotificationSound(e) { sounds.push(e); } }
        const store = new Store();
        Object.defineProperty(store, 'OnNotification', {value(id, type, bytes) { got.push({id, type, bytes: [...bytes]}); }, writable: false});
        store.TestAchievement = STEAM_BUILDS ? async function () { this.OnNotification(1, 5, msg()); } : async function () {};
        global.window = {NotificationStore: store};
        const send = eval('(' + SEND + ')');
        (async () => {
          const r = await send(391540, {title: 'Spare Toriel', desc: 'Spare her.', image: 'https://p/i.png#pa=%7B%7D', rarity: RARITY});
          store.PlayNotificationSound({data: {image: 'https://p/i.png#pa=%7B%7D'}});     // ours: skipped
          store.PlayNotificationSound({data: {image: 'https://steam/x.jpg'}});            // Steam's own: plays
          console.log(JSON.stringify({r, got, sounds: sounds.length, hits: window.__paMuteHits || 0}));
        })();
        """.replace("SEND", json.dumps(steam_notify.SEND_JS)).replace("STEAM_BUILDS", "true" if steam_builds else "false")
        out = {}
        for rarity in ("12.5", "null"):
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
                f.write(harness.replace("RARITY", rarity))
            out[rarity] = json.loads(subprocess.run(["node", f.name], capture_output=True, text=True, check=True).stdout)
            Path(f.name).unlink()
        return out

    def fields(self, raw: list) -> dict:
        b, i, out = bytes(raw), 0, {}

        def vi():
            nonlocal i
            r = s = 0
            while True:
                x = b[i]; i += 1
                r |= (x & 127) << s; s += 7
                if not x & 128:
                    return r
        while i < len(b):
            key = vi(); fn, wt = key >> 3, key & 7
            if wt == 0:
                out[fn] = vi()
            elif wt == 2:
                n = vi(); out[fn] = b[i:i + n].decode(); i += n
            elif wt == 5:
                import struct
                out[fn] = round(struct.unpack("<f", b[i:i + 4])[0], 2); i += 4
        return out

    def test_fills_steams_test_message(self):
        res = self.run_js(True)
        r = res["12.5"]
        self.assertTrue(r["r"]["ok"])
        self.assertEqual(r["r"]["built"], "steam")
        f = self.fields(r["got"][0]["bytes"])
        self.assertEqual((f[3], f[4], f[5], f[11]), ("Spare Toriel", "Spare her.", "https://p/i.png#pa=%7B%7D", 12.5))
        self.assertGreater(f[7], 1700000000)                          # now, not Steam's test date
        self.assertEqual((r["sounds"], r["hits"]), (1, 1))            # Steam's sound skipped for ours only
        self.assertNotIn(11, self.fields(res["null"]["got"][0]["bytes"]))   # no rarity: Steam shows none

    def test_builds_it_by_hand_if_steams_test_changes(self):
        r = self.run_js(False)["12.5"]
        self.assertEqual(r["r"]["built"], "hand")
        f = self.fields(r["got"][0]["bytes"])
        self.assertEqual((f[2], f[3], f[11]), (391540, "Spare Toriel", 12.5))


if __name__ == "__main__":
    unittest.main()
