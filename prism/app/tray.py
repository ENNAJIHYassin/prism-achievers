# SPDX-License-Identifier: GPL-3.0-or-later
"""Prism Achievers: the tray app.

One program for players, instead of a launcher per game:
  - sits in the system tray (and can start with Windows);
  - notices when you start any game that has a set, and tracks it (read-only) until you close it;
  - shows the popups with their sounds (the popup process starts with the app, so it never steals
    focus from a fullscreen game);
  - keeps the Achievements panel in Steam up to date, if you turn that on;
  - keeps unlocks offline-first and syncs them in the background, as the tracker already does.

Run from source:   pythonw -m prism        (scripts/run_app.bat does this)
Packaged:          packaging/build_app.bat makes dist\\PrismAchievers\\PrismAchievers.exe
Tests / no tray:   python -m prism --no-tray --seconds 20
"""
from __future__ import annotations

import collections
import json
import os
import socket
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from prism import paths
from prism.core import catalog  # noqa: E402
from prism.app import elevation  # noqa: E402
from prism.core import integrity  # noqa: E402
from prism.core import memreader  # noqa: E402
from prism.steam import panel as steam_panel  # noqa: E402
from prism.core import sync  # noqa: E402
from prism.core import tracker  # noqa: E402
from prism.app import updater  # noqa: E402

APP_NAME = "Prism Achievers"
OLD_APP_NAMES = ("Achievement Tracker",)  # earlier names: their startup entries are moved over
APP_VERSION = "0.2.12"         # shown in the tray menu; the installer takes its version from here
SINGLE_INSTANCE_PORT = 47825      # a local socket held while the app runs: one copy at a time
SCAN_SECONDS = 3.0                # how often to look for a newly started game
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# The website: linking, unlocks, set updates and app updates. PRISM_SERVER points a test copy elsewhere
# (the local server: set PRISM_SERVER=http://127.0.0.1:8787).
SERVER = os.environ.get("PRISM_SERVER", "https://prismachievers.com")
CHECK_SECONDS = 6 * 3600          # how often to look for new sets and a new app version
FIRST_CHECK_SECONDS = 20          # after starting, before the first look
IDLE_BEFORE_UPDATE = 120          # an update installs only after this long with no game running


# ---------------------------------------------------------------- log (no console in a tray app)

class Log:
    """Replaces stdout/stderr: keeps the last lines for the menu and writes app.log."""

    def __init__(self, path: Path):
        self.path = path
        self.lines = collections.deque(maxlen=200)
        self.lock = threading.Lock()
        self._buf = ""
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > 1_000_000:
            path.replace(path.with_suffix(".old.log"))
        self.f = open(path, "a", encoding="utf-8")

    def write(self, s: str) -> int:
        with self.lock:
            self._buf += s
            while "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                if line.strip():
                    self.lines.append(line)
                    self.f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {line}\n")
            self.f.flush()
        return len(s)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False


# ---------------------------------------------------------------- settings

class Settings:
    def __init__(self, path: Path):
        self.path = path
        self.d = {"steam_panel": False}
        try:
            self.d.update(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass

    def __getitem__(self, k):
        return self.d.get(k)

    def __setitem__(self, k, v):
        self.d[k] = v
        self.path.write_text(json.dumps(self.d, indent=2), encoding="utf-8")


def live_games() -> list[dict]:
    """Every set the app tracks when its game runs: it knows the game's process, and reads its memory
    or its save files (Oblivion: the newest save)."""
    out = []
    for p in sorted(tracker.GAMES_DIR.glob("*.json")):
        if p.name.endswith((".counters.json", ".unlocks.json")):
            continue
        try:
            g = tracker.load_game(p.stem)
        except (OSError, ValueError, KeyError):
            continue
        if g.get("dev") and not os.environ.get("ACHIEVEMENT_TRACKER_DEV"):
            continue                       # developer test sets (the demo game) stay out of the app
        if g.get("process") and (g.get("sources") or any(f.get("src") == "memory" for f in g.get("fields", {}).values())):
            out.append(g)
    return out


# ---------------------------------------------------------------- start with Windows

def autostart_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    return f'"{pyw if pyw.exists() else exe}" "{paths.PACKAGE / "__main__.py"}"'


def autostart_enabled() -> bool:
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_NAME)
            return True
    except OSError:
        return False


def set_autostart(on: bool) -> None:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        for old in OLD_APP_NAMES:
            try:
                winreg.DeleteValue(k, old)
            except OSError:
                pass
        if on:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(k, APP_NAME)
            except OSError:
                pass


def migrate_autostart() -> None:
    """A startup entry saved under an earlier app name is renamed to the current name,
    keeping the command it had."""
    if sys.platform != "win32":
        return
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as k:
            for old in OLD_APP_NAMES:
                try:
                    command, kind = winreg.QueryValueEx(k, old)
                except OSError:
                    continue
                try:
                    winreg.QueryValueEx(k, APP_NAME)
                except OSError:
                    winreg.SetValueEx(k, APP_NAME, 0, kind, command)
                winreg.DeleteValue(k, old)
    except OSError:
        pass


def open_path(p: Path) -> None:
    elevation.open_target(str(p))


def steam_running() -> bool:
    try:
        return bool(memreader.find_process(["steam.exe", "steam", "steamwebhelper.exe"]))
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- tray icon image

def icon_image(size: int = 64):
    """The Prism Achievers mark on its dark tile (brand.py): the tray icon."""
    from prism.ui import brand
    return brand.app_icon(size)


# ---------------------------------------------------------------- the app

class App:
    def __init__(self, log: Log):
        self.log = log
        self.settings = Settings(tracker.data_dir() / "app_settings.json")
        self.games = live_games()
        self.trackers: dict[str, tuple[threading.Thread, threading.Event]] = {}
        self.quit = threading.Event()
        tracker.NOTIFY = lambda msg: self.notify(msg)   # what only the tracker sees (a game run as administrator)
        self.uploader = sync.Uploader(tracker.data_dir(), log=lambda m: print(m, flush=True),
                                      on_unlinked=self.unlinked_by_site)
        self.catalog = None                    # catalog.activate() in main(), before the games are read
        self.updater = updater.Updater(SERVER, APP_VERSION, tracker.data_dir())
        self.busy_until = 0.0                  # monotonic time of the last moment a game was tracked
        self.steam_thread: threading.Thread | None = None
        self.steam_stop: threading.Event | None = None
        self.icon = None
        self.linking = False
        self.syncing = False
        self.link_code: str | None = None     # shown in the tray menu while linking

    # games -----------------------------------------------------------
    def status(self) -> str:
        names = [g["name"] for g in self.games if g["id"] in self.trackers]
        return f"Tracking: {', '.join(names)}" if names else "Waiting for a game"

    def watch(self) -> None:
        print(f"{APP_NAME} started. Games with sets: {', '.join(g['name'] for g in self.games) or 'none'}", flush=True)
        while not self.quit.is_set():
            if self.trackers:
                self.busy_until = time.monotonic()
            for g in list(self.games):
                if g["id"] in self.trackers:
                    continue
                try:
                    pid = memreader.find_process(g["process"]["names"])
                except Exception:  # noqa: BLE001
                    pid = None
                if pid and not memreader.process_alive(pid):
                    pid = None        # still listed while it shuts down: it isn't a game to track
                if pid:
                    stop = threading.Event()
                    t = threading.Thread(target=self._track, args=(g, stop), daemon=True, name=g["id"])
                    self.trackers[g["id"]] = (t, stop)
                    t.start()
                    self.refresh()
            self.quit.wait(SCAN_SECONDS)

    def _track(self, g: dict, stop: threading.Event) -> None:
        self.uploader.set_playing(g["id"], True, env_fn=lambda: integrity.snapshot(g))
        try:
            tracker.run_tracker(g, None, True, stop=stop, until_closed=True, uploader=self.uploader)
        except Exception as e:  # noqa: BLE001  (one game's problem never takes the app down)
            print(f"  ({g['name']}: tracking stopped: {e})", flush=True)
        finally:
            self.uploader.set_playing(g["id"], False)
            self.trackers.pop(g["id"], None)
            self.refresh()

    # account ---------------------------------------------------------------
    def linked_as(self) -> str | None:
        cfg = sync.config(tracker.data_dir())
        return (cfg.get("name") or cfg.get("username")) if cfg.get("token") else None

    def link_pc(self, *_, welcome: bool = False):
        if self.linking:
            return
        self.linking = True
        threading.Thread(target=self._link, args=(welcome,), daemon=True, name="link").start()

    def _link(self, welcome: bool = False) -> None:
        window = None
        try:
            try:
                req = sync.link_start(SERVER, socket.gethostname() or "My PC")
            except OSError as e:
                if welcome:
                    self.settings["welcomed"] = False      # offline on the first start: welcome again next time
                else:
                    self.notify("Couldn't reach Prism Achievers. Check your connection and try again.")
                print(f"  (link: {e})", flush=True)
                return
            self.link_code = req["user_code"]
            self.refresh()
            elevation.open_target(req["verify_url"])
            # A window with the code that stays until it's done (a notification would vanish).
            window = self._link_window(req["user_code"], req["verify_url"], req.get("expires_in", 600))
            if window is None:
                self.notify(f"Welcome! One step: sign in with Steam in your browser and approve this PC (code {req['user_code']})."
                            if welcome else f"Approve this PC in your browser. Code: {req['user_code']}")
            end = time.monotonic() + req.get("expires_in", 600)
            while time.monotonic() < end and not self.quit.is_set():
                self.quit.wait(req.get("interval", 3))
                try:
                    r = sync.link_poll(SERVER, req["device_code"])
                except OSError:
                    continue                       # a dropped poll is fine: try again
                if r.get("status") == "linked":
                    sync.save_config(tracker.data_dir(), {"server": SERVER, "token": r["token"],
                                                          "name": r.get("name"), "steam_id": r.get("steam_id")})
                    self.notify(f"This PC is linked to {r.get('name')}. Just play: achievements pop as you go.")
                    self.uploader.poke()
                    return
                if r.get("status") == "expired":
                    break
            if not self.quit.is_set():
                self.notify("The link code expired. Choose \"Link this PC\" to try again.")
        finally:
            if window is not None and window.poll() is None:
                window.terminate()
            self.linking = False
            self.link_code = None
            self.refresh()

    @staticmethod
    def _link_window(code: str, url: str, seconds: int):
        """Start the code window (linkwin.py) as its own process; None if it can't run."""
        import subprocess
        cmd = paths.self_command("--link-window")
        try:
            return subprocess.Popen(cmd + [code, url, str(int(seconds))],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            return None

    def unlinked_by_site(self) -> None:
        self.notify("This PC was unlinked from your account on the website. Choose \"Link this PC\" to link it again.")
        self.refresh()

    def welcome(self) -> None:
        """First start: straight to linking (the browser opens on "Sign in through Steam", then Approve).
        Only once: after that, "Link this PC" stays in the tray menu."""
        if self.settings["welcomed"]:
            return
        self.settings["welcomed"] = True
        if not self.linked_as():
            self.link_pc(welcome=True)

    # updates --------------------------------------------------------------
    def after_update(self) -> None:
        """One note after the app updated itself (or was updated by hand)."""
        last = self.settings["last_version"]
        if last != APP_VERSION:
            self.settings["last_version"] = APP_VERSION
            if last and updater.newer(APP_VERSION, last):
                self.notify(f"Updated to {APP_VERSION}.")
        self.updater.clean()
        (tracker.data_dir() / "my_achievements.html").unlink(missing_ok=True)   # the old local page (before 0.2)

    def _updates(self) -> None:
        """Sets: a few hours apart, only what changed. The app: downloaded quietly, installed when no game
        has run for a couple of minutes (the installer restarts the app)."""
        self.quit.wait(FIRST_CHECK_SECONDS)
        next_check = 0.0
        while not self.quit.is_set():
            if time.monotonic() >= next_check:
                next_check = time.monotonic() + CHECK_SECONDS
                self.check_sets()
                if updater.can_self_update():
                    try:
                        if self.updater.check():
                            self.refresh()
                    except (OSError, ValueError) as e:
                        print(f"  (update: no check: {getattr(e, 'reason', e)})", flush=True)
            if self.updater.ready() and self.idle_for() >= IDLE_BEFORE_UPDATE:
                self.install_update()
            self.quit.wait(60)

    def check_sets(self) -> None:
        out = catalog.check(self.catalog, SERVER)
        if any(out.get(k) for k in ("added", "updated", "removed")):
            self.games = live_games()
            self.refresh()
            if out["added"]:
                self.notify(f"New achievements: {', '.join(out['added'])}.")

    def idle_for(self) -> float:
        return float("inf") if not self.busy_until and not self.trackers else (
            0.0 if self.trackers else time.monotonic() - self.busy_until)

    def install_update(self, *_):
        if self.trackers:
            self.notify("The update installs when you close your game.")
            return
        p = self.updater.pending()
        if p and self.updater.install():
            self.notify(f"Updating to {p['version']}. Back in a moment.")

    def update_label(self) -> str:
        p = self.updater.pending()
        return f"Update to {p['version']} now" if p else ""

    def sync_pc(self, *_):
        """"Sync my achievements now": compare with the website, send what's missing, say how it went."""
        if self.syncing:
            return
        self.syncing = True

        def run():
            try:
                ok, msg = sync.sync_now(tracker.data_dir())
                print(f"  (sync now: {msg})", flush=True)
                self.notify(msg)
            finally:
                self.syncing = False
                self.refresh()
        threading.Thread(target=run, daemon=True, name="sync-now").start()

    def unlink_pc(self, *_):
        sync.unlink(tracker.data_dir())
        self.notify("This PC is no longer linked. Your achievements stay on this PC.")
        self.refresh()

    def open_profile(self, *_):
        cfg = sync.config(tracker.data_dir())
        steam_id = cfg.get("steam_id")
        server = (cfg.get("server") or SERVER).rstrip("/")
        elevation.open_target(f"{server}/u?id={steam_id}" if steam_id else f"{server}/account")

    # Steam panel ----------------------------------------------------------
    def start_steam(self, announce: bool = False) -> None:
        if self.steam_thread and self.steam_thread.is_alive():
            return
        first = not steam_panel.is_enabled()
        if first and not steam_panel.enable():
            self.settings["steam_panel"] = False
            self.notify("Couldn't find your Steam folder, so the Steam panel stays off.")
            return
        if announce:
            if first and steam_running():
                self.notify("Steam panel on. Restart Steam once to see your achievements there.")
            else:
                self.notify("Steam panel on. Your achievements show on a game's page in your Steam library.")
        self.steam_stop = threading.Event()
        self.steam_thread = threading.Thread(target=self._steam, daemon=True, name="steam")
        self.steam_thread.start()
        # Unlock popups through Steam where Steam's interface is on screen (Big Picture, Steam Deck Game Mode).
        from prism.steam import notify as steam_notify
        server = (sync.config(tracker.data_dir()).get("server") or SERVER).rstrip("/")
        tracker.STEAM_POPUPS = steam_notify.Router(tracker._send_own, 8080, server)

    def _steam(self) -> None:
        os.environ["STEAM_PANEL_SKIP_FLAG"] = "1"     # the app handles the flag itself
        try:
            steam_panel.run(8080, stop=self.steam_stop)
        except Exception as e:  # noqa: BLE001
            print(f"  (Steam panel stopped: {e})", flush=True)

    def stop_steam(self, remove_flag: bool, quiet: bool = False) -> None:
        tracker.STEAM_POPUPS = None            # back to the app's own popups only
        if self.steam_stop:
            self.steam_stop.set()
        if self.steam_thread and self.steam_thread.is_alive():
            self.steam_thread.join(timeout=5)   # it takes the panel out of Steam's pages on its way out
        if remove_flag:
            if steam_panel.is_enabled():
                try:
                    steam_panel.disable()
                except OSError:
                    pass
            if quiet:
                return
            if steam_running():
                self.notify("Steam panel off. Restart Steam to close its debugging port.")
            else:
                self.notify("Steam panel off.")

    # menu actions ---------------------------------------------------------
    def toggle_steam(self, *_):
        on = not self.settings["steam_panel"]
        self.settings["steam_panel"] = on
        self.start_steam(announce=True) if on else self.stop_steam(remove_flag=True)
        self.refresh()

    # Casual mode (modes.py): per game, for modded playthroughs. Unlocks still count, as Casual.
    def casual_items(self, item):
        def toggle(gid):
            def act(*_):
                games = set(self.settings["casual_games"] or [])
                games.symmetric_difference_update({gid})
                self.settings["casual_games"] = sorted(games)
                name = next((g["name"] for g in live_games() if g["id"] == gid), gid)
                self.notify(f"{name}: Casual mode on. Unlocks count as Casual." if gid in games
                            else f"{name}: back to Verified.")
            return act
        return [item(g["name"], toggle(g["id"]),
                     checked=lambda _, gid=g["id"]: gid in (self.settings["casual_games"] or []))
                for g in live_games()]

    def toggle_autostart(self, *_):
        set_autostart(not autostart_enabled())
        self.refresh()

    def open_achievements(self, *_):
        """Your profile on the website (every game, every unlock). Not linked yet: link first."""
        if self.linked_as():
            self.open_profile()
        else:
            self.notify("Link this PC first: your achievements show on your profile on the website.")
            self.link_pc()

    def test_popup(self, tier: str) -> None:
        """A made-up achievement of that tier, so you can see and hear each popup."""
        from prism.ui import popup
        tracker.send_popup(dict(popup.TEST_POPUPS[tier]))

    def test_all_popups(self, *_):
        from prism.ui import popup
        for tier in ("silver", "gold", "diamond", "master"):
            tracker.send_popup(dict(popup.TEST_POPUPS[tier]))      # queued: they play one after another

    def open_help(self, *_):
        """The website's help page (it also says where app.log is, if support asks for it)."""
        elevation.open_target(f"{(sync.config(tracker.data_dir()).get('server') or SERVER).rstrip('/')}/help")

    def do_quit(self, *_):
        self.quit.set()
        for _t, stop in list(self.trackers.values()):
            stop.set()
        # Steam's debugging switch only exists while the app runs: without it, Steam's next start opens
        # no debugging port. (The port Steam has open now closes when Steam exits.)
        self.stop_steam(remove_flag=True, quiet=True)
        if tracker._POPUP is not None and tracker._POPUP.poll() is None:
            tracker._POPUP.terminate()
        if self.icon:
            self.icon.stop()

    def notify(self, msg: str) -> None:
        print(f"  ({msg})", flush=True)
        try:
            if self.icon:
                self.icon.notify(msg, APP_NAME)
        except Exception:  # noqa: BLE001
            pass

    def refresh(self) -> None:
        if self.icon:
            self.icon.title = f"{APP_NAME}: {self.status()}"
            try:
                self.icon.update_menu()
            except Exception:  # noqa: BLE001
                pass

    # running ----------------------------------------------------------------
    def start_background(self) -> None:
        tracker.start_popup()          # now, while the desktop is in front (see tracker.start_popup)
        self.uploader.start()
        threading.Thread(target=self.watch, daemon=True, name="watch").start()
        threading.Thread(target=self._updates, daemon=True, name="updates").start()
        if self.settings["steam_panel"]:
            self.start_steam()
        elif steam_panel.is_enabled():
            self.stop_steam(remove_flag=True, quiet=True)   # left over (the PC shut down mid-session)

    def run_tray(self) -> None:
        import pystray
        item = pystray.MenuItem
        menu = pystray.Menu(
            item(f"{APP_NAME} {APP_VERSION}", None, enabled=False),
            item(lambda _: self.status(), None, enabled=False),
            pystray.Menu.SEPARATOR,
            item("My achievements", self.open_achievements, default=True),
            item(lambda _: f"Linked to {self.linked_as()}", None, enabled=False, visible=lambda _: bool(self.linked_as())),
            item("Link this PC…", self.link_pc, visible=lambda _: not self.linked_as() and not self.link_code),
            item(lambda _: "Syncing…" if self.syncing else "Sync my achievements now", self.sync_pc,
                 enabled=lambda _: not self.syncing, visible=lambda _: bool(self.linked_as())),
            item(lambda _: f"Link code: {self.link_code} (approve it in your browser)", None, enabled=False,
                 visible=lambda _: bool(self.link_code)),
            item("Show achievements in Steam", self.toggle_steam, checked=lambda _: bool(self.settings["steam_panel"])),
            item("Start with Windows", self.toggle_autostart, checked=lambda _: autostart_enabled(),
                 visible=sys.platform == "win32"),
            item("Casual mode", pystray.Menu(*self.casual_items(item))),
            item("Test popup", pystray.Menu(
                item("Silver", lambda *_: self.test_popup("silver")),
                item("Gold", lambda *_: self.test_popup("gold")),
                item("Diamond", lambda *_: self.test_popup("diamond")),
                item("Master", lambda *_: self.test_popup("master")),
                pystray.Menu.SEPARATOR,
                item("All four", self.test_all_popups),
            )),
            item("Help", self.open_help),
            item("Unlink this PC", self.unlink_pc, visible=lambda _: bool(self.linked_as())),
            item(lambda _: self.update_label(), self.install_update, visible=lambda _: self.updater.ready()),
            pystray.Menu.SEPARATOR,
            item("Quit", self.do_quit),
        )
        self.icon = pystray.Icon("prism-achievers", icon_image(), f"{APP_NAME}: starting", menu)

        def setup(icon):
            icon.visible = True
            self.start_background()
            self.refresh()
            first = not self.settings["welcomed"]
            self.after_update()
            if first:
                self.welcome()
            else:
                self.notify("Ready! Your achievements are tracked automatically when you play.")
        self.icon.run(setup=setup)


# Windows shows notifications under the app's identity: with this registered, they read
# "Prism Achievers" with the prism icon, instead of "PrismAchievers.exe" and whatever icon Windows cached.
APP_ID = "PrismAchievers.App"
APP_ID_KEY = rf"Software\Classes\AppUserModelId\{APP_ID}"


def register_app_identity() -> None:
    if sys.platform != "win32":
        return
    import ctypes
    import winreg
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, APP_ID_KEY) as k:
            winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
            ico = paths.APP_ICON                    # in the installed app (packaging/build_app.bat adds it)
            if ico.is_file():
                winreg.SetValueEx(k, "IconUri", 0, winreg.REG_SZ, str(ico))
    except (OSError, AttributeError):
        pass


def cleanup() -> None:
    """Undo what the app changed outside its folder: the startup entry and Steam's debugging flag.
    Your unlocks (in AppData) are kept, so reinstalling picks up where you left off."""
    if sys.platform == "win32":
        try:
            set_autostart(False)
        except OSError:
            pass
        import winreg
        for key in (APP_KEY, APP_ID_KEY):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
            except OSError:
                pass
    try:
        if steam_panel.is_enabled():
            steam_panel.disable()
    except OSError:
        pass
    # Downloaded sets and installers are caches: the next install brings its own sets.
    import shutil
    for d in ("sets", "updates"):
        shutil.rmtree(tracker.data_dir() / d, ignore_errors=True)


def single_instance():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", SINGLE_INSTANCE_PORT))
        s.listen(1)
        return s
    except OSError:
        s.close()
        return None


QUIT_REQUEST = b"quit"


def serve_quit_requests(lock: socket.socket, quit_app) -> None:
    """The single-instance socket also takes a quit request (--quit). The installer uses it: it can't
    close the app with taskkill when the app runs as administrator and the installer doesn't."""
    def loop():
        while True:
            try:
                conn, _ = lock.accept()
            except OSError:
                return                          # the socket was closed: the app is exiting
            with conn:
                conn.settimeout(2)
                try:
                    if conn.recv(16) == QUIT_REQUEST:
                        quit_app()
                        return
                except OSError:
                    pass
    threading.Thread(target=loop, daemon=True, name="quit-requests").start()


APP_KEY = r"Software\Prism Achievers"


def note_quit_support() -> None:
    """Tells the installer this copy understands --quit (installer.iss: CloseRunningApp). Older builds
    don't, and starting one of those with --quit would just start the app."""
    if sys.platform != "win32":
        return
    import winreg
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, APP_KEY) as k:
            winreg.SetValueEx(k, "QuitCommand", 0, winreg.REG_DWORD, 1)
    except OSError:
        pass


def request_quit(timeout: float = 15.0) -> int:
    """Ask the running app to quit and wait until it has. 0 when no copy is running any more."""
    try:
        with socket.create_connection(("127.0.0.1", SINGLE_INSTANCE_PORT), timeout=2) as c:
            c.sendall(QUIT_REQUEST)
    except OSError:
        return 0                                # nothing running
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        probe = single_instance()
        if probe is not None:
            probe.close()
            return 0
        time.sleep(0.25)
    return 1


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    no_tray = "--no-tray" in argv
    seconds = float(argv[argv.index("--seconds") + 1]) if "--seconds" in argv else None
    if "--version" in argv:
        print(APP_VERSION)
        return 0
    if "--cleanup" in argv:        # run by the uninstaller: leave nothing behind outside the app folder
        cleanup()
        return 0
    # An earlier test build's administrator task (elevation.py): the installer removes it with these.
    # The app never runs as administrator: an elevated task starting a program from a folder the user
    # can write to would let any program on the PC get administrator rights through it.
    if "--unregister-task" in argv:
        return elevation.unregister_task()
    if "--task-ok" in argv:
        return 0 if elevation.task_exists() else 1
    if "--quit" in argv:
        return request_quit()
    lock = single_instance()
    if lock is None:
        print(f"{APP_NAME} is already running (look in the system tray).")
        return 1
    migrate_autostart()
    register_app_identity()
    log = Log(tracker.data_dir() / "app.log")
    if not no_tray or sys.stdout is None:
        sys.stdout = sys.stderr = log
    print(f"Administrator rights: {'yes' if elevation.is_elevated() else 'no'}", flush=True)
    if "PRISM_SERVER" in os.environ:       # a test server set on this PC: say so, it overrides the live site
        print(f"Website: {SERVER} (set by PRISM_SERVER on this PC, not the live site)", flush=True)
    cat = catalog.activate(APP_VERSION)   # the sets: the working copy in the data folder (installed app)
    app = App(log)
    app.catalog = cat
    serve_quit_requests(lock, app.do_quit)
    note_quit_support()
    if no_tray:
        app.start_background()
        end = time.monotonic() + seconds if seconds else None
        try:
            while end is None or time.monotonic() < end:
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        app.do_quit()
        return 0
    app.run_tray()
    return 0


if __name__ == "__main__":
    sys.exit(main())
