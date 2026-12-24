# SPDX-License-Identifier: GPL-3.0-or-later
"""The Steam panel's data: what it shows for a game (no Steam needed)."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from prism.steam import panel as steam_panel
import testart
from prism.core import tracker


class SteamPanelData(unittest.TestCase):
    def test_undertale_payload(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(tracker, "data_dir", return_value=Path(d)), \
                mock.patch.object(tracker, "GAMES_DIR", testart.games_with_icons()):
            (Path(d) / "undertale.unlocks.json").write_text(json.dumps(
                {"ruins": {"unlocked_at": "2026-11-21T13:00:00.000+00:00"}}), encoding="utf-8")
            g = steam_panel.game_data("undertale")
        self.assertEqual(g["appid"], "391540")
        self.assertEqual(len(g["items"]), 42)                 # the 30 trophies + The End, then 11 Challenges
        got = [a for a in g["items"] if a["unlocked_at"]]
        self.assertEqual([a["id"] for a in got], ["ruins"])
        self.assertTrue(all(a["icon"] and a["icon"].startswith("data:image/png;base64,") for a in g["items"]))
        self.assertTrue(all(a["points"] in (5, 15, 45, 100) for a in g["items"]))
        self.assertFalse(any("hidden" in a for a in g["items"]))          # every achievement is shown in full

    def test_test_achievements_left_out(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(tracker, "GAMES_DIR", Path(d)):
            (Path(d) / "t.json").write_text(json.dumps({"id": "t", "name": "T", "fields": {"x": {"src": "memory"}}, "achievements": [
                {"id": "a", "title": "A", "tier": "silver", "description": "", "condition": {"field": "x", "op": ">=", "value": 1}},
                {"id": "test_b", "title": "B", "tier": "silver", "description": "", "condition": {"field": "x", "op": ">=", "value": 2}}]}))
            g = steam_panel.game_data("t")
        self.assertEqual([a["id"] for a in g["items"] if not a["id"] == "master"], ["a"])

    def test_panel_swapped_on_update_and_removed_on_stop(self):
        """An older copy in Steam's page is replaced, and quitting takes the panel out again."""
        import threading
        evals = []

        class FakePage:
            def __init__(self, target):
                self.id = target["id"]

            def eval(self, expr):
                evals.append(expr)
                return False if "version ===" in expr else None    # the page has an older copy

            def close(self):
                pass

        stop = threading.Event()
        target = {"id": "w1", "type": "page", "title": "Steam", "webSocketDebuggerUrl": "ws://x"}

        def targets(_port):
            stop.set()                               # one round, then the app "quits"
            return [target]

        with mock.patch.object(steam_panel, "list_targets", targets), mock.patch.object(steam_panel, "Page", FakePage), \
                mock.patch.dict(os.environ, {"STEAM_PANEL_SKIP_FLAG": "1", "STEAM_PANEL_NO_DUMP": "1"}):
            steam_panel.run(0, stop=stop)
        removes = [i for i, e in enumerate(evals) if e.endswith("window.__atPanel.remove()") or e == steam_panel.SWAP_OLD]
        injected = next(i for i, e in enumerate(evals) if "window.__atPanel = {" in e)
        self.assertLess(removes[0], injected)                        # the old copy goes first
        self.assertNotIn("__AT_VERSION__", evals[injected])          # the new copy knows its version
        self.assertGreater(removes[-1], injected)                    # and is taken out on stop

    def test_swap_clears_a_copy_without_remove(self):
        """A copy from before the version stamp has no remove(): it gets empty data and loses its elements."""
        js = steam_panel.SWAP_OLD
        self.assertIn("p.setData({})", js)
        self.assertIn(".at-section", js)
        self.assertIn("delete window.__atPanel", js)
        self.assertIn("dataset.v === '__AT_VERSION__'", steam_panel.JS_FILE.read_text(encoding="utf-8"))

    def test_dev_sets_left_out(self):
        # A set still in the making ("dev": true) stays out of Steam, as from the app.
        with tempfile.TemporaryDirectory() as d, mock.patch.object(tracker, "GAMES_DIR", Path(d)):
            for gid, dev in (("ready", False), ("draft", True)):
                (Path(d) / f"{gid}.json").write_text(json.dumps({"id": gid, "name": gid, "steam_appid": 1, "dev": dev,
                                                                 "achievements": [{"id": "a"}]}))
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("ACHIEVEMENT_TRACKER_DEV", None)
                self.assertEqual(steam_panel.all_games(), ["ready"])
            with mock.patch.dict(os.environ, {"ACHIEVEMENT_TRACKER_DEV": "1"}):
                self.assertEqual(steam_panel.all_games(), ["draft", "ready"])

    def test_games_listed(self):
        self.assertIn("undertale", steam_panel.all_games())

    def test_flag_enable_disable(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"STEAM_DIR": d}):
            self.assertFalse(steam_panel.is_enabled())
            steam_panel.enable()
            self.assertTrue((Path(d) / steam_panel.FLAG).exists())
            steam_panel.disable()
            self.assertFalse(steam_panel.is_enabled())


if __name__ == "__main__":
    unittest.main()


class OpenListUpdates(unittest.TestCase):
    """A real case: the full list was open in Steam while playing, an achievement unlocked, and the
    list only showed it after closing and opening it again. Now it updates in place."""

    def setUp(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright not installed")
        self.pw = sync_playwright().start()
        try:
            self.browser = self.pw.chromium.launch()
        except Exception as e:  # noqa: BLE001
            self.pw.stop()
            self.skipTest(f"no browser: {e}")
        self.addCleanup(self.pw.stop)
        self.addCleanup(self.browser.close)

    def payload(self, unlocks):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(tracker, "data_dir", return_value=Path(d)):
            (Path(d) / "undertale.unlocks.json").write_text(json.dumps(unlocks), encoding="utf-8")
            g = steam_panel.game_data("undertale")
        return json.dumps({g["appid"]: g})

    def test_the_open_list_shows_a_new_unlock(self):
        page = self.browser.new_page(viewport={"width": 1400, "height": 900})
        # A stand-in for Steam's game page: the big hero image (its address names the app id) and the
        # right-hand column with its "ACHIEVEMENTS"-style heading.
        page.set_content("""<body style="margin:0;background:#1b2838">
          <img src="https://example.invalid/steam/apps/391540/library_hero.jpg" style="display:block;width:1400px;height:300px">
          <div style="position:absolute;left:900px;top:320px;width:400px"><div>ACTIVITY</div></div></body>""")
        page.evaluate(steam_panel.JS_FILE.read_text(encoding="utf-8").replace("__AT_VERSION__", "t"))
        t = "2026-12-11T12:00:00.000+00:00"
        page.evaluate(f"window.__atPanel.setData({self.payload({'ruins': {'unlocked_at': t}})})")
        page.wait_for_selector(".at-section .at-btn", timeout=5000)
        page.click(".at-section .at-btn")
        page.wait_for_selector(".at-modal")
        page.evaluate("document.querySelector('.at-sheet').scrollTop = 400")
        self.assertIn("locked", page.get_attribute('[data-row="manna"]', "class"))
        self.assertIn("1 / 42", page.inner_text(".at-meta"))

        page.evaluate(f"window.__atPanel.setData({self.payload({'ruins': {'unlocked_at': t}, 'manna': {'unlocked_at': t}})})")
        cls = page.get_attribute('[data-row="manna"]', "class")
        self.assertNotIn("locked", cls)                               # unlocked, without reopening
        self.assertIn("at-fresh", cls)                                # and glowing for a moment
        self.assertIn("2 / 42", page.inner_text(".at-meta"))
        self.assertEqual(page.evaluate("document.querySelector('.at-sheet').scrollTop"), 400)
        self.assertEqual(page.locator(".at-modal").count(), 1)       # still the same open list
        self.assertNotIn("at-fresh", page.get_attribute('[data-row="ruins"]', "class"))


class BeatAndMasterLabels(OpenListUpdates):
    """The bar and the list's headings show the same two counts, "1/6 to beat · 1/25 to master" (the second
    leaves out the ones to beat), with what counts on hover, and a filter for what's needed to beat the game."""

    def test_labels_and_story_filter(self):
        page = self.browser.new_page(viewport={"width": 1400, "height": 900})
        page.set_content("""<body style="margin:0;background:#1b2838">
          <img src="https://example.invalid/steam/apps/391540/library_hero.jpg" style="display:block;width:1400px;height:300px">
          <div style="position:absolute;left:900px;top:320px;width:400px"><div>ACTIVITY</div></div></body>""")
        page.evaluate(steam_panel.JS_FILE.read_text(encoding="utf-8").replace("__AT_VERSION__", "t"))
        t = "2026-12-11T12:00:00.000+00:00"
        page.evaluate(f"window.__atPanel.setData({self.payload({'ruins': {'unlocked_at': t}, 'manna': {'unlocked_at': t}})})")
        page.wait_for_selector(".at-section .at-stepkey")
        key = page.inner_text(".at-section .at-stepkey")
        self.assertIn("1/6 to beat", key)
        self.assertIn("1/25 to master", key)
        self.assertIn("Main story", page.get_attribute(".at-section .at-stepkey .beaten", "title"))
        page.click(".at-section .at-btn")
        # The base set in two parts: the 6 that beat the game, then the 25 also needed to master it.
        seq = page.eval_on_selector_all(".at-modal .at-part, .at-modal .at-row",
                                        "es => es.map(e => e.classList.contains('at-part') ? '#' + e.classList[1] : e.dataset.row)")
        self.assertEqual(seq[0], "#beat")
        self.assertEqual(sorted(seq[1:7]), sorted(["ruins", "exodus", "midpoint", "final_stretch", "good_luck", "finale"]))
        self.assertEqual(seq[7], "#master")
        self.assertEqual(len(seq[8:33]), 25)
        self.assertEqual(len(seq[33:]), 11)                   # then the Challenges, in their own section
        self.assertIn("genocide", seq[33:])
        self.assertIn("1/6", page.inner_text(".at-part.beat"))
        self.assertIn("1/25", page.inner_text(".at-part.master"))
        page.select_option(".at-filter", "story")
        rows = page.eval_on_selector_all(".at-modal .at-row", "rs => rs.map(r => r.dataset.row)")
        self.assertEqual(sorted(rows), sorted(["ruins", "exodus", "midpoint", "final_stretch", "good_luck", "finale"]))


class BehindSteamPopups(OpenListUpdates):
    """A real case: a trading card opened in Steam, and our section showed on top of it."""

    def test_hides_while_a_steam_popup_is_open(self):
        page = self.browser.new_page(viewport={"width": 1400, "height": 900})
        page.set_content("""<body style="margin:0;background:#1b2838">
          <img src="https://example.invalid/steam/apps/391540/library_hero.jpg" style="display:block;width:1400px;height:300px"></body>""")
        page.evaluate(steam_panel.JS_FILE.read_text(encoding="utf-8").replace("__AT_VERSION__", "t"))
        page.evaluate(f"window.__atPanel.setData({self.payload({})})")
        page.wait_for_selector(".at-section.at-floating")
        self.assertTrue(page.is_visible(".at-section"))
        page.evaluate("""() => { const d = document.createElement('div'); d.id = 'card'; d.setAttribute('role', 'dialog');
          d.style.cssText = 'position:fixed;inset:60px;background:#000;z-index:100'; document.body.appendChild(d); }""")
        page.wait_for_selector(".at-section.at-behind", state="attached", timeout=3000)
        self.assertFalse(page.is_visible(".at-section"))
        page.evaluate("document.getElementById('card').remove()")
        page.wait_for_selector(".at-section:not(.at-behind)", timeout=3000)
        self.assertTrue(page.is_visible(".at-section"))
        # Our own full list isn't a Steam pop-up: the section stays.
        page.click(".at-section .at-btn")
        page.wait_for_timeout(1500)
        self.assertNotIn("at-behind", page.get_attribute(".at-section", "class"))
