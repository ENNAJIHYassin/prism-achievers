# SPDX-License-Identifier: GPL-3.0-or-later
"""The tray app: game detection, the summary page and one-copy-at-a-time (no tray needed)."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from prism.app import tray as app
from prism.core import tracker

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


class AppTests(unittest.TestCase):
    def test_dev_sets_stay_out(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ACHIEVEMENT_TRACKER_DEV", None)
            ids = [g["id"] for g in app.live_games()]
        self.assertIn("undertale", ids)
        self.assertNotIn("demo", ids)

    def test_single_instance(self):
        a = app.single_instance()
        self.assertIsNotNone(a)
        try:
            self.assertIsNone(app.single_instance())
        finally:
            a.close()

    def test_uninstall_cleanup_turns_off_steam_flag(self):
        from prism.steam import panel as steam_panel
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"STEAM_DIR": d}):
            steam_panel.enable()
            app.cleanup()
            self.assertFalse(steam_panel.is_enabled())

    def test_version(self):
        out = subprocess.run([sys.executable, str(ROOT / "prism" / "__main__.py"), "--version"], capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), app.APP_VERSION)

    @unittest.skipUnless(sys.platform.startswith("linux"), "the demo game is found by its script's name, a Linux feature")
    def test_tracks_a_game_from_start_to_close(self):
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, ACHIEVEMENT_TRACKER_DEV="1", XDG_DATA_HOME=d, PYTHONUTF8="1",
                       PRISM_SERVER="http://127.0.0.1:9")
            proc = subprocess.Popen([sys.executable, str(ROOT / "prism" / "__main__.py"), "--no-tray", "--seconds", "25"],
                                    env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            time.sleep(3)
            subprocess.run([sys.executable, str(ROOT / "tools" / "demo_game.py"), "1.0"], capture_output=True)
            out, _ = proc.communicate(timeout=45)
        self.assertIn("Attached to Demo Game", out)
        self.assertIn("Achievement unlocked", out)
        self.assertIn("Demo Game closed.", out)


class FirstRunAndUpdates(unittest.TestCase):
    """The friction-free parts: linking on first start, quiet updates, a clean uninstall."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        p = mock.patch.object(tracker, "data_dir", return_value=self.d)
        p.start()
        self.addCleanup(p.stop)
        self.app = app.App(log=None)
        self.notes = []
        self.app.notify = self.notes.append

    def test_first_start_goes_straight_to_linking_once(self):
        with mock.patch.object(self.app, "link_pc") as link:
            self.app.welcome()
            self.app.welcome()                            # the next start: the tray menu has "Link this PC"
        link.assert_called_once_with(welcome=True)

    def test_offline_first_start_welcomes_again_next_time(self):
        with mock.patch.object(app.sync, "link_start", side_effect=OSError("offline")):
            self.app._link(welcome=True)
        self.assertFalse(self.app.settings["welcomed"])
        self.assertEqual(self.notes, [])                  # no error toast on a first start

    def test_link_window_stays_until_linked(self):
        """The code shows in a window (not a vanishing notification) that closes once the PC is linked."""
        win = mock.Mock(); win.poll.return_value = None
        req = {"user_code": "LMAY-3DP8", "verify_url": "https://x/link?code=LMAY-3DP8", "device_code": "d",
               "expires_in": 600, "interval": 0}
        with mock.patch.object(app.sync, "link_start", return_value=req), \
             mock.patch.object(app.sync, "link_poll", return_value={"status": "linked", "token": "t", "name": "Alex"}), \
             mock.patch.object(app.elevation, "open_target"), \
             mock.patch.object(app.App, "_link_window", return_value=win) as opened:
            self.app._link()
        opened.assert_called_once_with("LMAY-3DP8", req["verify_url"], 600)
        win.terminate.assert_called_once()
        self.assertEqual(self.notes, ["This PC is linked to Alex. Just play: achievements pop as you go."])

    def test_no_linking_when_already_linked(self):
        from prism.core import sync
        sync.save_config(self.d, {"server": "x", "token": "t", "name": "Alex"})
        with mock.patch.object(self.app, "link_pc") as link:
            self.app.welcome()
        link.assert_not_called()

    def test_one_note_after_an_update(self):
        self.app.after_update()
        self.assertEqual(self.notes, [])                  # the very first start: nothing to say
        self.app.settings["last_version"] = "0.0.1"
        self.app.after_update()
        self.assertEqual(self.notes, [f"Updated to {app.APP_VERSION}."])
        self.app.after_update()
        self.assertEqual(len(self.notes), 1)

    def test_updates_wait_for_the_game_to_close(self):
        self.assertEqual(self.app.idle_for(), float("inf"))
        self.app.trackers["undertale"] = (None, None)
        self.assertEqual(self.app.idle_for(), 0.0)
        with mock.patch.object(self.app.updater, "install") as install:
            self.app.install_update()
        install.assert_not_called()
        self.assertIn("close your game", self.notes[-1])
        self.app.trackers.clear()
        self.app.busy_until = time.monotonic() - 5
        self.assertLess(self.app.idle_for(), app.IDLE_BEFORE_UPDATE)

    def test_new_sets_are_announced(self):
        with mock.patch.object(app.catalog, "check", return_value={"added": ["Gothic"], "updated": [], "removed": []}):
            self.app.check_sets()
        self.assertEqual(self.notes, ["New achievements: Gothic."])

    def test_my_achievements_opens_the_profile(self):
        from prism.core import sync
        with mock.patch.object(self.app, "link_pc") as link, mock.patch.object(app.elevation, "open_target") as opened:
            self.app.open_achievements()                  # not linked: link first
            link.assert_called_once()
            opened.assert_not_called()
            sync.save_config(self.d, {"server": "https://prismachievers.com", "token": "t", "name": "Alex",
                                      "steam_id": "76561190000000001"})
            self.app.open_achievements()
        opened.assert_called_once_with("https://prismachievers.com/u?id=76561190000000001")

    def test_old_local_page_is_removed(self):
        (self.d / "my_achievements.html").write_text("old")
        self.app.after_update()
        self.assertFalse((self.d / "my_achievements.html").exists())

    def test_test_popups_one_per_tier(self):
        from prism.ui import popup
        with mock.patch.object(app.tracker, "send_popup", return_value=True) as send:
            self.app.test_popup("diamond")
            self.app.test_all_popups()
        tiers = [c.args[0]["tier"] for c in send.call_args_list]
        self.assertEqual(tiers, ["diamond", "silver", "gold", "diamond", "master"])
        for p in popup.TEST_POPUPS.values():               # made-up names, and no game named at all
            self.assertNotIn("game", p)

    def test_master_folds_into_a_centred_tile(self):
        from prism.ui import popup
        p = dict(popup.TEST_POPUPS["master"])
        end = popup.frame(p, popup.MASTER_FOLD_AT + 1.0)
        self.assertEqual(end.width, end.height)             # a square around the round badge

    def test_steam_switch_goes_when_the_app_quits(self):
        """Steam opens its local debugging port only when started with the switch file: it must not be
        left there when the app isn't running."""
        with mock.patch.object(app.steam_panel, "is_enabled", return_value=True), \
             mock.patch.object(app.steam_panel, "disable") as disable:
            self.app.do_quit()
        disable.assert_called_once()
        self.assertEqual(self.notes, [])                  # quietly

    def test_leftover_steam_switch_is_removed_at_start(self):
        self.app.settings["steam_panel"] = False
        with mock.patch.object(app.steam_panel, "is_enabled", return_value=True), \
             mock.patch.object(app.steam_panel, "disable") as disable, \
             mock.patch.object(app.tracker, "start_popup"), mock.patch.object(self.app.uploader, "start"), \
             mock.patch.object(app.threading, "Thread"):
            self.app.start_background()
        disable.assert_called_once()

    def test_a_game_run_as_administrator_is_explained_once(self):
        app.tracker.NOTIFY("XIII is running as administrator")
        self.assertEqual(self.notes, ["XIII is running as administrator"])

    def test_unlinked_on_the_website(self):
        self.app.unlinked_by_site()
        self.assertIn("Link this PC", self.notes[-1])

    def test_uninstall_removes_caches_but_keeps_unlocks(self):
        for sub in ("sets", "updates"):
            (self.d / sub).mkdir()
            (self.d / sub / "x").write_text("x")
        (self.d / "undertale.unlocks.json").write_text("{}")
        with tempfile.TemporaryDirectory() as steam, mock.patch.dict(os.environ, {"STEAM_DIR": steam}):
            app.cleanup()
        self.assertFalse((self.d / "sets").exists())
        self.assertFalse((self.d / "updates").exists())
        self.assertTrue((self.d / "undertale.unlocks.json").exists())


if __name__ == "__main__":
    unittest.main()
