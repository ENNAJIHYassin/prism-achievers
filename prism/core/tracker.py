# SPDX-License-Identifier: GPL-3.0-or-later
"""Achievement tracker prototype for PC games that have no achievements.

Reads a game's save files, checks achievement rules from a JSON definition,
and records unlocks locally. Standard library only, so it runs on Windows,
macOS, Linux and Steam Deck (including games running through Proton).

Two ways of detecting progress, both read-only:
  * live memory  - checks the running game twice a second, so unlocks pop the
                   moment they happen (main mode)
  * save files   - checked whenever the game writes a save (fallback / backup)

Usage:
    python -m prism tracker list
    python -m prism tracker paths   <game>
    python -m prism tracker status  <game>
    python -m prism tracker watch   <game>           # run alongside the game
    python -m prism tracker launch  <game> -- <command>    # start the game through the tracker
    python -m prism tracker inspect <game>           # show which values change
    python -m prism tracker reset   <game>           # clear local unlocks

In Steam, set a game's launch options to:
    python3 /path/to/prism-achievers/prism/__main__.py tracker launch <game> -- %command%

Add --save-dir PATH to point at a save folder yourself.
"""

from __future__ import annotations

from prism.core.tiers import NAMES as TIER_NAMES, POINTS as TIER_POINTS, tier_for, points_for  # Silver 5, Gold 15, Diamond 45, Master 100
import argparse
import configparser
import hashlib
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from prism.core import cheats
from prism.core import memreader
from prism.core import order
from prism.core import safe_expr

from prism import paths as where  # noqa: E402   (not `paths`: the hunt code uses that name)

HERE = where.ROOT
GAMES_DIR = where.SETS_DIR
POLL_SECONDS = 0.5          # live checks: twice a second
PROCESS_SCAN_SECONDS = 5.0  # how often to look for the game when it isn't running


# --------------------------------------------------------------------------
# Platform helpers
# --------------------------------------------------------------------------

def current_os() -> str:
    s = platform.system().lower()
    if s.startswith("win"):
        return "windows"
    if s == "darwin":
        return "macos"
    return "linux"


def data_dir() -> Path:
    """Where unlocks are stored for this user."""
    os_name = current_os()
    if os_name == "windows":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif os_name == "macos":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    d = base / "achievement-tracker"
    d.mkdir(parents=True, exist_ok=True)
    return d


def documents_dir() -> Path:
    """The user's Documents folder. On Windows it can be moved (OneDrive does this), so ask Windows."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            from uuid import UUID
            guid = (ctypes.c_byte * 16)(*UUID("{FDD39AD0-238F-46AF-ADB4-6C85480369C7}").bytes_le)
            out = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(guid, 0, None, ctypes.byref(out)) == 0:
                path = out.value
                ctypes.windll.ole32.CoTaskMemFree(out)
                return Path(path)
        except (OSError, AttributeError, ValueError):
            pass
    return Path.home() / "Documents"


def expand(p: str) -> Path:
    p = p.replace("%DOCUMENTS%", str(documents_dir()))
    return Path(os.path.expanduser(os.path.expandvars(p)))


def _windows_steam_path() -> list[Path]:
    """Where Steam is installed on Windows: the registry says, else the default folder."""
    out = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            out.append(Path(winreg.QueryValueEx(k, "SteamPath")[0]))
    except (OSError, ImportError):
        pass
    out.append(Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam")
    return out


def steam_roots() -> list[Path]:
    """Common Steam install locations: Windows (registry), Linux / Steam Deck (native and Flatpak)."""
    home = Path.home()
    candidates = [*(_windows_steam_path() if current_os() == "windows" else []),
        home / ".steam" / "steam",
        home / ".steam" / "root",
        home / ".local" / "share" / "Steam",
        home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
    ]
    seen, roots = set(), []
    for c in candidates:
        try:
            r = c.resolve()
        except OSError:
            continue
        if r.is_dir() and r not in seen:
            seen.add(r)
            roots.append(r)
    return roots


def steam_libraries() -> list[Path]:
    """All Steam library folders, including SD cards, from libraryfolders.vdf."""
    libs, seen = [], set()
    for root in steam_roots():
        for lib in [root, *_vdf_library_paths(root / "steamapps" / "libraryfolders.vdf")]:
            try:
                r = lib.resolve()
            except OSError:
                continue
            if r not in seen and (r / "steamapps").is_dir():
                seen.add(r)
                libs.append(r)
    return libs


def _vdf_library_paths(vdf: Path) -> list[Path]:
    try:
        text = vdf.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [Path(m.replace("\\\\", "\\")) for m in re.findall(r'"path"\s+"([^"]+)"', text)]


# --------------------------------------------------------------------------
# Game definitions and save discovery
# --------------------------------------------------------------------------

def load_game(game_id: str) -> dict:
    path = GAMES_DIR / f"{game_id}.json"
    if not path.exists():
        sys.exit(f"Unknown game '{game_id}'. Run `python -m prism tracker list` to see supported games.")
    game = ensure_master(json.loads(path.read_text(encoding="utf-8")))
    for a in game["achievements"]:           # points come from the tier only (tiers.py)
        a.setdefault("condition", None)      # no rule yet: it never unlocks
        a["tier"] = tier_for(a)
        a["points"] = points_for(a)
    return game




def save_set(path: Path, data: dict) -> None:
    """Writes a set file whole or not at all: a full disk can't leave half of one."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def ensure_master(game: dict) -> dict:
    """Every game has one Master: unlock every other achievement of the base game. DLC and challenge
    sets don't get one (their achievements count for points, not for Mastered), and a Master a set
    file gives a DLC group is dropped. Games without one (e.g. ported RetroAchievements sets) get it
    from the platform, marked as our addition."""
    achs = game.get("achievements", [])
    is_master = lambda a: (a.get("condition") or {}).get("all_achievements")
    achs[:] = [a for a in achs if not (is_master(a) and (a.get("group") or "base") != "base")]
    if any(is_master(a) for a in achs) or not any((a.get("group") or "base") == "base" for a in achs):
        return game
    icon = f"icons/{game['id']}/master.png"
    if not (GAMES_DIR / icon).exists():       # the app's packed sets have WebP badges (pack_assets.py)
        icon = icon[:-4] + ".webp"
    # Right after the base game's last achievement, so it's listed with them (before DLC and challenges).
    last_base = max((i for i, a in enumerate(achs) if (a.get("group") or "base") == "base"), default=len(achs) - 1)
    achs.insert(last_base + 1, {"id": "master", "title": f"{game['name']} Master", "tier": "master", "points": TIER_POINTS["master"],
                 "description": f"Unlock every other {game['name']} achievement.",
                 "origin": "platform (every game has a Master)", "condition": {"all_achievements": True},
                 "needs": [], "icon": icon if (GAMES_DIR / icon).exists() else None})
    return game


def candidate_save_dirs(game: dict) -> list[Path]:
    dirs = game.get("save_dirs", {})
    os_name = current_os()
    out = [expand(p) for p in dirs.get(os_name, [])]
    # Files inside the game's own install folder (e.g. an engine log): in any Steam library, on Windows
    # and under Proton alike (the install folder is the same).
    if dirs.get("steam_common"):
        out += [lib / "steamapps" / "common" / dirs["steam_common"] for lib in steam_libraries()]
    # Windows games running through Proton on Linux / Steam Deck
    if os_name == "linux" and dirs.get("proton_relative") and game.get("steam_appid"):
        for lib in steam_libraries():
            out.append(lib / "steamapps" / "compatdata" / str(game["steam_appid"]) / dirs["proton_relative"])
    return out


def find_save_dir(game: dict, override: str | None) -> Path | None:
    if not game.get("sources"):
        return None
    if override:
        return expand(override)
    found = [d for d in candidate_save_dirs(game) if d.is_dir()]
    if not found:
        return None
    # If several exist (native + Proton), use the most recently written one.
    return max(found, key=_latest_mtime)


def _latest_mtime(d: Path) -> float:
    try:
        return max((f.stat().st_mtime for f in d.iterdir() if f.is_file()), default=0.0)
    except OSError:
        return 0.0




# --------------------------------------------------------------------------
# Reading save files
# --------------------------------------------------------------------------

def parse_value(raw: str):
    s = raw.strip().strip('"')
    try:
        f = float(s)
        return int(f) if f.is_integer() else f
    except ValueError:
        return s


def source_path(save_dir: Path | None, spec: dict) -> Path | None:
    """The file a source reads. A pattern ("*.ess") means the newest matching file: the save the
    player made or loaded last."""
    if save_dir is None:
        return None
    if any(c in spec["file"] for c in "*?["):
        try:
            hits = [f for f in save_dir.glob(spec["file"]) if f.is_file()]
        except OSError:
            return None
        return max(hits, key=lambda f: f.stat().st_mtime) if hits else None
    return save_dir / spec["file"]


# The app's notification (prism/app/tray.py sets it): for problems the player has to know about.
NOTIFY = None

# When the tracker began watching each game (wall clock): sources whose values never go back down
# (TrackMania's best times) are also read for what was written after it, as their live counts.
_LIVE_SINCE: dict[str, float] = {}


def read_save_sources(game: dict, save_dir: Path | None) -> dict:
    """Return {source_name: parsed_content or None if missing}. For TrackMania, also
    {source_name + LIVE_SUFFIX: the same counts from replays written since tracking began}."""
    out = {}
    for name, spec in game.get("sources", {}).items():
        if spec["format"] == "trackmania":           # a whole folder of replays (trackmania.py)
            from prism.readers import trackmania
            ok = save_dir is not None and save_dir.is_dir()
            out[name] = trackmania.flat(save_dir) if ok else None
            since = _LIVE_SINCE.get(game["id"])
            if since is not None:
                out[name + LIVE_SUFFIX] = trackmania.flat(save_dir, since=since) if ok else None
            continue
        path = source_path(save_dir, spec)
        if path is None or not path.is_file():
            out[name] = None
            continue
        if spec["format"] == "unreal_log":           # an Unreal Engine 2 log (unreal_log.py)
            from prism.readers import unreal_log
            out[name] = unreal_log.flat(path)
            continue
        if spec["format"] == "ddlc_persistent":      # Ren'Py's persistent file (ddlc_live.flat)
            from prism.readers import ddlc_live
            out[name] = ddlc_live.flat(path)
            continue
        if spec["format"] == "oblivion_save":        # binary .ess (oblivion_save.py)
            from prism.readers import oblivion_save
            try:
                out[name] = oblivion_save.flat(path)
            except (oblivion_save.SaveError, IndexError, struct.error):
                out[name] = None                      # mid-write or damaged: the next change re-reads it
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if spec["format"] == "lines":
            out[name] = [parse_value(line) for line in text.splitlines()]
        elif spec["format"] == "ini":
            cp = configparser.ConfigParser(strict=False, interpolation=None)
            cp.optionxform = str  # keep key case
            try:
                cp.read_string(text)
            except configparser.Error:
                out[name] = None
                continue
            out[name] = {f"{sec}.{k}": parse_value(v) for sec in cp.sections() for k, v in cp[sec].items()}
        else:
            raise ValueError(f"Unknown source format {spec['format']}")
    return out


def save_signature(game: dict, save_dir: Path | None) -> tuple:
    sig = []
    for spec in game.get("sources", {}).values():
        if spec["format"] == "trackmania":
            from prism.readers import trackmania
            sig.append(trackmania.signature(save_dir))
            continue
        try:
            path = source_path(save_dir, spec)
            st = path.stat()
            sig.append((str(path), st.st_mtime_ns, st.st_size))
        except (OSError, TypeError, AttributeError):    # no save yet
            sig.append((spec["file"], None, None))
    return tuple(sig)


# --------------------------------------------------------------------------
# Reading live memory
# --------------------------------------------------------------------------

_FINGERPRINTS: dict[tuple, str] = {}


def program_fingerprint(path: str | Path | None) -> str | None:
    """The SHA-256 of a game's program: the same for everyone with the same version of the game."""
    try:
        st = os.stat(path)
        key = (str(path), st.st_size, st.st_mtime_ns)
        if key not in _FINGERPRINTS:
            h = hashlib.sha256()
            with open(path, "rb") as f:
                while chunk := f.read(1 << 20):
                    h.update(chunk)
            _FINGERPRINTS[key] = h.hexdigest()
        return _FINGERPRINTS[key]
    except (OSError, TypeError, ValueError):
        return None


def running_program(proc, names: list[str]) -> str | None:
    """Where the running game's program is on disk."""
    return next((p for p in (proc.module_path(n) for n in names) if p), None)

def parse_int(v) -> int:
    return int(v, 0) if isinstance(v, str) else int(v)


class LiveGame:
    """Attaches to the running game (read-only) and reads its memory fields."""

    def __init__(self, game: dict, launched_pid: int | None = None):
        self.game = game
        self.launched_pid = launched_pid
        self.spec = game.get("process")
        self.proc = None
        self._next_scan = 0.0
        self._started = time.monotonic()
        self.other_version = False       # attached to a version the set wasn't tested on (see _is_other_version)
        # A new game session: a new process, a save loaded from the main menu, or (Fallout) a save
        # loaded in game. The run loop treats what the first reads of a session show as imported.
        self.session = 0
        self._in_game = False
        self.cheats = cheats.Watch(game, cheats_path(game["id"]))
        self.mem_fields = {n: f for n, f in game["fields"].items() if f["src"] == "memory"}
        # Layout checks that involve a single field double as a range filter for that field.
        self._ranges = {rule["fields"][0]: rule["expr"]
                        for spec in (game.get("layout") or {}).get("objects", {}).values()
                        for rule in spec.get("checks", []) if len(rule["fields"]) == 1}

    @property
    def enabled(self) -> bool:
        return bool(self.spec) and bool(self.mem_fields)

    @property
    def attached(self) -> bool:
        return self.proc is not None

    def _launched_target(self) -> int | None:
        """The process we started, or the deepest process it started in turn.

        Launchers (py.exe, Steam, Proton, game launchers) often start the real
        game as a child, so follow the chain down to the last live process.
        """
        alive = [p for p in [self.launched_pid, *memreader.descendants(self.launched_pid)]
                 if memreader.process_alive(p)]
        return alive[-1] if alive else None

    def try_attach(self, force: bool = False) -> bool:
        if not self.enabled:
            return False
        launched_mode = bool(self.spec.get("use_launched_process") and self.launched_pid)
        if self.proc and not launched_mode:
            return True
        now = time.monotonic()
        if not force and now < self._next_scan:
            return bool(self.proc)
        # Right after launch, launchers hand over to the real game within a few
        # seconds, so look every check at first, then settle to every few seconds.
        if launched_mode and now - self._started < PROCESS_SCAN_SECONDS:
            self._next_scan = now
        else:
            self._next_scan = now + PROCESS_SCAN_SECONDS
        pid = self._launched_target() if launched_mode else memreader.find_process(self.spec["names"])
        if self.proc and pid == self.proc.pid:
            return True
        if self.proc:
            self.detach("game started a new process")
        if pid is None:
            return False
        self.proc = memreader.open_process(pid, int(self.spec.get("pointer_size", 8)))
        self.session += 1
        self._in_game = False
        try:
            self.other_version = self._is_other_version()
        except memreader.ProcessGone:
            self.detach("game closed while starting")
            return False
        print(f"[{datetime.now():%H:%M:%S}] Attached to {self.game['name']} (pid {pid}), "
              f"checking every {POLL_SECONDS:g}s, read-only.", flush=True)
        if self.other_version:
            print("  This isn't a version of the game the set was tested on, so its live values aren't read.", flush=True)
        try:
            self._setup_engine()
        except memreader.ProcessGone:
            self.detach("game closed while starting")
            return False
        return True

    def _is_other_version(self) -> bool:
        """A set can list the versions of the game's program its memory routes were tested on ("versions" in
        "process"). On any other one a route may lead to the wrong place, so nothing is read there."""
        known = self.spec.get("versions")
        if not known:
            return False
        return program_fingerprint(running_program(self.proc, self.spec["names"])) not in known

    def _setup_engine(self) -> None:
        """GameMaker games: identify the version from data.win and load its room names. Oblivion:
        check the game build and get the engine reader (oblivion_live.py)."""
        self.version, self.room_names, self._sig = None, [], {}
        self._fallout1_loads = 0
        self.oblivion = None
        self.fallout1 = None
        if getattr(self, "ddlc", None):
            self.ddlc.close()
        self.ddlc = None
        if getattr(self, "xiii", None):
            self.xiii.stop()
        self.xiii = None
        if self.other_version:
            return
        if self.game.get("engine") == "xiii":
            from prism.readers import xiii_live
            from prism.core import modes
            self.cheats.start(self.proc.pid)
            self.xiii = xiii_live.Engine(self.proc, store=playthrough_path(self.game["id"]),
                                         fair=not modes.is_casual(data_dir(), self.game["id"]),
                                         cheats=self.cheats.seen)
            print("  XIII: reading kills, pickups and difficulty live." if self.xiii.ok else
                  f"  (XIII's objects couldn't be read: {self.xiii.error}; the log still counts)", flush=True)
        if self.game.get("engine") == "oblivion":
            from prism.readers import oblivion_live
            self.oblivion = oblivion_live.Engine(self.proc)
            print("  Oblivion 1.2.0.416: reading quests and ranks live." if self.oblivion.ok else
                  "  (unknown Oblivion build: achievements come from save files instead)", flush=True)
        if self.game.get("engine") == "fallout1":
            from prism.readers import fallout1_live
            self.fallout1 = fallout1_live.Engine(self.proc)
            print(f"  Fallout {self.fallout1.build}: reading the game's variables live." if self.fallout1.ok else
                  "  (unknown Fallout build: send fallout1_probe.json to the Prism Achievers team)", flush=True)
        if self.game.get("engine") == "ddlc":
            from prism.readers import ddlc_live
            self.ddlc = ddlc_live.Engine(self.proc)
            print("  DDLC: reading the game's own variables live." if self.ddlc.ok else
                  f"  (DDLC's variables couldn't be read yet: {self.ddlc.error}; the persistent file still counts)",
                  flush=True)
        gm = self.game.get("gamemaker")
        if not gm:
            return
        from prism.readers import gamemaker
        exe = self.proc.module_path(gm["module"])
        data = Path(exe).with_name(gm.get("data_file", "data.win")) if exe else None
        if not data or not data.is_file():
            print(f"  (couldn't find {gm.get('data_file', 'data.win')} next to the game)", flush=True)
            return
        try:
            self.version = gm.get("versions", {}).get(gamemaker.file_md5(data))
            self.room_names = gamemaker.room_names(data)
        except (OSError, ValueError, struct.error) as e:
            print(f"  (couldn't read {data.name}: {e})", flush=True)
            return
        if self.version:
            print(f"  Game version {self.version}, {len(self.room_names)} rooms.", flush=True)
        else:
            print(f"  Unknown game version (modded or not supported yet): live values that depend on the "
                  f"version are off. Save-file achievements still work.", flush=True)

    def detach(self, reason: str = "game closed") -> None:
        if getattr(self, "ddlc", None):
            self.ddlc.close()
            self.ddlc = None
        if getattr(self, "xiii", None):
            self.xiii.stop()
            self.xiii = None
        if self.proc:
            self.proc.close()
            self.proc = None
            print(f"[{datetime.now():%H:%M:%S}] Detached ({reason}).", flush=True)

    def read_fields(self) -> dict | None:
        """{field: value or None}. Returns None if not attached."""
        if not self.proc:
            return None
        if not memreader.process_alive(self.proc.pid):   # reads of a closed game can fail quietly
            self.detach()
            return None
        if getattr(self, "other_version", False):
            return dict.fromkeys(self.mem_fields)
        values = {}
        xiii = getattr(self, "xiii", None)
        if xiii is not None:              # the XIII engine's own errors, each once (it never raises)
            seen = getattr(self, "_xiii_errors_shown", 0)
            for msg in xiii.errors[seen:]:
                print(f"  (XIII reader problem: {msg})", flush=True)
            self._xiii_errors_shown = len(xiii.errors)
        if getattr(self, "fallout1", None):
            self.fallout1.new_check()
        try:
            for name, f in self.mem_fields.items():
                if "derive" in f:
                    continue
                if f.get("only_versions") and getattr(self, "version", None) not in f["only_versions"]:
                    values[name] = None
                elif "sigscan" in f:
                    values[name] = self._read_sigscan(f)
                elif "xiii" in f:
                    values[name] = self.xiii.read(f["xiii"]) if getattr(self, "xiii", None) else None
                elif "oblivion" in f:
                    try:
                        values[name] = self.oblivion.read(f["oblivion"]) if self.oblivion else None
                    except (OSError, struct.error):
                        values[name] = None      # mid-load: the next tick reads it again
                elif "ddlc" in f:
                    try:
                        values[name] = self.ddlc.read(f["ddlc"]) if getattr(self, "ddlc", None) else None
                    except (OSError, struct.error, ValueError):
                        values[name] = None      # mid-change (a full restart rebuilds the store): next tick
                elif "fallout1" in f:
                    try:
                        values[name] = self.fallout1.read(f["fallout1"]) if self.fallout1 and self.fallout1.ok else None
                    except (OSError, struct.error):
                        values[name] = None
                else:
                    values[name] = self._read_field(f, name)
            if getattr(self, "cheats", None):    # after the values, so nothing done with a cheat comes before it
                self.cheats.look(self.proc, *(getattr(self, r, None) for r in ("xiii", "oblivion", "ddlc")))
        except memreader.ProcessGone:
            self.detach()
            return None
        for name, f in self.mem_fields.items():
            if "derive" in f:
                values[name] = self._derive(f["derive"], values)
        menu = set((self.game.get("gamemaker") or {}).get("menu_rooms") or ())
        if menu and values.get("room_name") is not None and hasattr(self, "_in_game"):
            in_game = values["room_name"] not in menu
            if in_game and not self._in_game:
                self.session += 1             # left the title screen: a save was loaded
                print(f"[{datetime.now():%H:%M:%S}] Game reset (a save loading, or back at the main menu): what the next save holds counts as imported.", flush=True)
            self._in_game = in_game
            if not in_game:
                values = dict.fromkeys(values)    # title screen: no save's values yet
        f1 = getattr(self, "fallout1", None)
        if f1 is not None and f1.ok:
            loads = f1.loads_seen()
            if loads != getattr(self, "_fallout1_loads", 0):
                self.session += 1             # a save loaded, or back at the main menu
                print(f"[{datetime.now():%H:%M:%S}] Game reset (a save loading, or back at the main menu): what the next save holds counts as imported.", flush=True)
            self._fallout1_loads = loads
        return values

    def _read_sigscan(self, f: dict):
        from prism.readers import gamemaker
        s = f["sigscan"]
        key = (s["module"], s["pattern"], s["offset"])
        if key not in self._sig:
            try:
                self._sig[key] = gamemaker.sigscan_address(self.proc, s["module"], s["pattern"], s["offset"])
            except (OSError, struct.error):
                self._sig[key] = None
            if self._sig[key] is None:
                print("  (signature scan found nothing: unsupported game version?)", flush=True)
        addr = self._sig[key]
        if addr is None:
            return None
        try:
            return self.proc.read_value(addr, f.get("type", "u32"))
        except (OSError, struct.error):
            return None

    def _derive(self, d: dict, values: dict):
        if "count_nonzero" in d:
            parts = [values.get(n) for n in d["count_nonzero"]]
            if any(v is None for v in parts):
                return None
            return sum(1 for v in parts if v)
        if "room_name_of" in d:
            i = values.get(d["room_name_of"])
            names = getattr(self, "room_names", [])
            return names[int(i)] if isinstance(i, (int, float)) and 0 <= int(i) < len(names) else None
        if "place_of" in d:
            # Where the player is in the world: the room, except screens drawn over it (battles, shops,
            # game over), which keep the room they started from. Read from memory, so a save file
            # edited by hand can't move it.
            room = values.get(d["place_of"])
            if room is not None and room not in set(d.get("skip") or ()):
                self._place = room
            return getattr(self, "_place", None)
        return None

    def _read_field(self, f: dict, name: str | None = None):
        """Read a field; if the hunt saved alternate paths, use the value most of them agree on.

        Values that can't be real (junk floats, or outside the layout's range for this field) are
        thrown away first. With alternates, a value only counts if more than half of the routes that
        still read something agree on it: outside a mission some routes keep reading leftovers, and
        one of those must never unlock anything."""
        alts = f.get("alternates") or []
        if not alts:
            v = self._read_path(f)
            return v if self._plausible(name, v) else None
        primary = self._read_path(f)
        reads = [primary] + [self._read_path({**f, **a}) for a in alts]
        votes = [v for v in reads if v is not None and self._plausible(name, v)]
        if not votes:
            return None
        counts: dict = {}
        for v in votes:
            counts[v] = counts.get(v, 0) + 1
        top = max(counts.values())
        readable = sum(v is not None for v in reads)
        if top < 2 or top * 2 <= readable:
            return None  # no clear majority: the routes disagree, so we don't know
        if primary is not None and counts.get(primary) == top:
            return primary  # ties go to the best-ranked path
        return max(counts, key=counts.get)

    def _plausible(self, name, v) -> bool:
        if v is None:
            return False
        if isinstance(v, float):
            if v != v or abs(v) > 1e9 or (v != 0 and abs(v) < 1e-30):
                return False  # NaN, nonsense, or a whole number read as a float
        rule = self._ranges.get(name) if name else None
        if rule:
            try:
                return bool(safe_expr.evaluate(rule, {name: v}))
            except Exception:
                return True
        return True

    def _read_path(self, f: dict):
        offsets = f.get("offsets")
        if not offsets:
            return None  # address not mapped yet (template field)
        offsets = [parse_int(o) for o in offsets]
        if "address_file" in f:  # demo / testing only: base written by the target program
            try:
                path = f["address_file"].replace("{tmp}", tempfile.gettempdir())
                base = parse_int(Path(expand(path)).read_text().strip())
            except (OSError, ValueError):
                return None
        else:
            base = self.proc.module_base(f["module"])
            if base is None:
                return None
        try:
            addr = self.proc.resolve(base, offsets)
            return None if addr is None else self.proc.read_value(addr, f.get("type", "u32"))
        except memreader.ProcessGone:
            raise
        except (OSError, ValueError, OverflowError):
            return None  # pointer not valid right now (loading screen, menu...)


# --------------------------------------------------------------------------
# Rule engine
# --------------------------------------------------------------------------

OPS = {
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    ">=": lambda a, b: a >= b,
    "<=": lambda a, b: a <= b,
    ">":  lambda a, b: a > b,
    "<":  lambda a, b: a < b,
    "in": lambda a, b: a in b,
}


class State:
    """Everything a rule can look at during one check."""

    def __init__(self, game: dict, saves: dict, memory: dict | None, prev_memory: dict | None):
        self.game = game
        self.saves = saves
        self.memory = memory or {}
        self.prev_memory = prev_memory or {}
        self.unlocked: set = set()
        self.counters: dict = {}
        # When each kind of data (save files, live memory) first came in this session: anything already
        # met within IMPORT_SECONDS of that was done before the tracker was watching (see is_import).
        self.channel_ready: dict | None = None
        self.now: float | None = None
        self.cheats: list[str] = []      # the game's own cheats used in this run (cheats.py)

    def get(self, field_name: str, previous: bool = False):
        spec = self.game["fields"][field_name]
        if spec["src"] == "memory":
            return (self.prev_memory if previous else self.memory).get(field_name)
        if spec["src"] == "counter":
            return self.counters.get(field_name)
        if spec["src"] == "sum":                  # adds other fields up (missing ones count 0)
            vals = [self.get(n, previous) for n in spec["of"]]
            return sum(v for v in vals if isinstance(v, (int, float))) if any(v is not None for v in vals) else None
        data = self.saves.get(spec["src"])
        if data is None:
            return None
        key = spec["key"]
        if isinstance(data, list):
            idx = int(key) - 1  # definitions use 1-based line numbers
            return data[idx] if 0 <= idx < len(data) else None
        return data.get(key)


def _is_moment(cond: dict) -> bool:
    """A rule about a value changing, not about what it is."""
    return "to" in cond or "from" in cond or cond.get("op") in ("increased", "decreased", "changed")


def evaluate(cond: dict | None, st: State) -> bool:
    if not cond:
        return False  # rule not written yet (see the achievement's "needs" / "logic_todo")
    if cond.get("all_achievements"):  # a Master: every other achievement of its own set (progress.py)
        owner = next((a for a in st.game["achievements"] if a.get("condition") is cond), None)
        group = (owner or {}).get("group") or "base"
        others = [a["id"] for a in st.game["achievements"]
                  if a.get("condition") is not cond and not a["id"].startswith("test_")
                  and (a.get("group") or "base") == group]
        return bool(others) and all(i in st.unlocked for i in others)
    if "all" in cond:
        return all(evaluate(c, st) for c in cond["all"])
    if "any" in cond:
        return any(evaluate(c, st) for c in cond["any"])
    if "not" in cond:
        # Something the game hasn't shown yet (a menu, a version that isn't read) isn't a "no".
        # Neither is "it didn't just change", with nothing before it to compare with.
        if any(st.get(f) is None for f in _fields_in(cond["not"])) or \
                any(st.get(f, previous=True) is None for f in _fields_in(cond["not"], moments=True)):
            return False
        return not evaluate(cond["not"], st)
    if "exists" in cond:
        return st.saves.get(cond["exists"]) is not None
    value = st.get(cond["field"])
    if value is None:
        return False
    # Transition rules ("the moment X happens"): compare with the previous check.
    if _is_moment(cond):
        prev = st.get(cond["field"], previous=True)
        if prev is None:
            return False
        if "to" in cond:
            return value == cond["to"] and prev != value and ("from" not in cond or prev == cond["from"])
        if "from" in cond:  # "the moment it stops being X", e.g. leaving a mission
            return prev == cond["from"] and value != prev
        if cond["op"] == "increased":
            return value - prev >= cond.get("by", 1) if "by" in cond else value > prev
        if cond["op"] == "decreased":
            return value < prev
        return value != prev
    try:
        return OPS[cond["op"]](value, cond["value"])
    except TypeError:
        return False  # e.g. comparing text to a number


def uses_unverified(cond: dict | None, game: dict) -> bool:
    if not cond:
        return True
    for key in ("all", "any"):
        if key in cond:
            return any(uses_unverified(c, game) for c in cond[key])
    if "not" in cond:
        return uses_unverified(cond["not"], game)
    if cond.get("all_achievements"):
        return False
    if "field" in cond:
        f = game["fields"][cond["field"]]
        return not f.get("verified", False) or (f["src"] == "memory" and not _has_route(f))
    return False


ENGINE_KEYS = ("oblivion", "fallout1", "sigscan", "xiii", "ddlc")   # fields read by an engine reader, not by offsets


def _has_route(f: dict) -> bool:
    return bool(f.get("offsets")) or any(k in f for k in ENGINE_KEYS) or "derive" in f


def missing_fields(ach: dict, game: dict) -> list[str]:
    """Fields this achievement needs that have no working route yet."""
    out = []
    for name in ach.get("needs", []):
        f = game["fields"].get(name)
        if not f or not f.get("verified") or (f.get("src") == "memory" and not _has_route(f)):
            out.append(name)
    return out


def progress(cond: dict | None, st: State) -> str:
    """Simple 'current / target' text for single numeric >= rules."""
    if not cond:
        return ""
    if cond.get("op") in (">=", ">") and "field" in cond:
        cur = st.get(cond["field"])
        if isinstance(cur, (int, float)) and not isinstance(cur, bool):
            return f"{min(cur, cond['value']):,} / {cond['value']:,}"
    return ""


# --------------------------------------------------------------------------
# Unlock storage
# --------------------------------------------------------------------------

def playthrough_path(game_id: str) -> Path:
    """What a game's own reader remembers for a whole playthrough (XIII's different enemies)."""
    return data_dir() / f"{game_id}.playthrough.json"


def cheats_path(game_id: str) -> Path:
    """The cheats seen in the run of the game they were last seen in (cheats.py)."""
    return data_dir() / f"{game_id}.cheats.json"


def counters_path(game_id: str) -> Path:
    return data_dir() / f"{game_id}.counters.json"


def load_counters(game_id: str) -> dict:
    try:
        return json.loads(counters_path(game_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_counters(game_id: str, counters: dict) -> None:
    p = counters_path(game_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(counters), encoding="utf-8")
    tmp.replace(p)


def update_counters(game: dict, counters: dict, mem: dict | None, prev: dict | None,
                    saves: dict | None = None) -> bool:
    """Running totals the game doesn't keep itself, e.g. gold spent. A drop only counts when the
    'same' field (the room) didn't change in between, so loading an older save isn't spending.

    A counter can also add up a per-session count from a file ("source"/"key"/"session"): a log that
    starts over each time the game starts counts deaths per session; the total goes across sessions."""
    changed = False
    for name, f in game["fields"].items():
        if f.get("src") != "counter":
            continue
        counters.setdefault(name, 0)
        if "source" in f:
            data = (saves or {}).get(f["source"]) or {}
            value, session = data.get(f["key"]), data.get(f.get("session", "session"))
            if not isinstance(value, (int, float)) or session is None:
                continue
            seen = counters.get(f"{name}@") or [None, 0]
            step = value - seen[1] if seen[0] == session else value
            if step > 0:
                counters[name] += step
                changed = True
            if seen != [session, value]:
                counters[f"{name}@"] = [session, value]
                changed = True
            continue
        if f.get("mode") == "distinct":       # how many different values ever seen (e.g. one per playthrough)
            seen = counters.get(f"{name}@") or []
            for src in f["from"]:
                spec = game["fields"].get(src) or {}
                if spec.get("src") == "memory":
                    v = (mem or {}).get(src)
                else:
                    data = (saves or {}).get(spec.get("src"))
                    v = data.get(spec.get("key")) if isinstance(data, dict) else None
                if v is not None and v not in seen:
                    seen.append(v)
                    changed = True
            if seen != (counters.get(f"{name}@") or []) or counters[name] != len(seen):
                counters[f"{name}@"] = seen
                counters[name] = len(seen)
                changed = True
            continue
        if f.get("mode") == "max":            # the best ever seen: replaying can't count the same thing twice
            b = (mem or {}).get(f["from"])
            if isinstance(b, (int, float)) and b > counters[name]:
                counters[name] = b
                changed = True
            continue
        if not mem or not prev:
            continue
        a, b = prev.get(f["from"]), mem.get(f["from"])
        if a is None or b is None:
            continue
        same = f.get("same")
        if same and (mem.get(same) is None or mem.get(same) != prev.get(same)):
            continue
        step = (a - b) if f.get("sum") == "decreases" else (b - a)
        if step > 0:
            counters[name] += step
            changed = True
    return changed


FAIR, HELD = "+fair", "+held"


def update_fair_counts(game: dict, counters: dict, mem: dict | None, prev: dict | None, saves: dict | None,
                       fair_now: bool) -> bool:
    """The running totals again, without what was added in Casual mode or with cheats (counters["+fair"]): only
    those count for a Verified unlock. Kept from the first time it makes a difference. Before update_counters.

    A best or a collection is read from a value that stays (documents picked up in this run of the game). What
    Casual play put there is held back ("+held"): a best until it's lower again, and what was collected until
    nothing shows it any more (two places can show the same thing, one later than the other)."""
    mem, saves, fair = mem or {}, saves or {}, counters.get(FAIR)
    specs = {n: f for n, f in game["fields"].items() if f.get("src") == "counter"}
    best = {n: f["from"] for n, f in specs.items() if f.get("mode") == "max"}
    kinds = {n: f["from"] for n, f in specs.items() if f.get("mode") == "distinct"}

    def shown(src):
        spec = game["fields"].get(src) or {}
        if spec.get("src") == "memory":
            return mem.get(src)
        data = saves.get(spec.get("src"))
        return data.get(spec.get("key")) if isinstance(data, dict) else None

    if fair_now:
        if fair is None:
            return False
        held, hide = fair.get(HELD) or {}, set()
        was = json.dumps(held)
        for n in list(held):
            if n in best:
                v = shown(best[n])
                if v is not None and v < held[n]:
                    del held[n]
                else:
                    hide.add(best[n])
            else:
                now = [shown(src) for src in kinds.get(n, ())]
                if None not in now:
                    held[n] = [v for v in held[n] if v in now]
                hide |= {src for src, v in zip(kinds.get(n, ()), now) if v in held[n]}
        mem = {k: None if k in hide else v for k, v in mem.items()} or None
        for src in hide:
            spec = game["fields"].get(src) or {}
            if isinstance(saves.get(spec.get("src")), dict):
                saves = {**saves, spec["src"]: {**saves[spec["src"]], spec["key"]: None}}
        return update_counters(game, fair, mem, prev, saves) or json.dumps(held) != was
    if not specs:
        return False
    changed = fair is None
    if fair is None:
        fair = counters[FAIR] = {k: list(v) if isinstance(v, list) else v for n in specs for k in (n, f"{n}@")
                                 if (v := counters.get(k)) is not None}
    was = json.dumps(fair)
    held = fair.setdefault(HELD, {})
    for n, src in best.items():
        v = shown(src)
        if v is not None and v > ((prev or {}).get(src) or 0):
            held[n] = v
        elif v is not None and v < held.get(n, v):
            del held[n]
    for n, srcs in kinds.items():
        held[n] = list(dict.fromkeys(held.get(n, []) + [v for v in map(shown, srcs) if v is not None]))
    for name, f in specs.items():
        if "source" in f:                     # a session's count so far: what comes later counts from here
            data = saves.get(f["source"]) or {}
            value, session = data.get(f["key"]), data.get(f.get("session", "session"))
            if isinstance(value, (int, float)) and session is not None:
                fair[f"{name}@"] = [session, value]
    return changed or json.dumps(fair) != was


def unlocks_path(game_id: str) -> Path:
    return data_dir() / f"{game_id}.unlocks.json"


def load_unlocks(game_id: str) -> dict:
    p = unlocks_path(game_id)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {}


def save_unlocks(game_id: str, unlocks: dict) -> None:
    p = unlocks_path(game_id)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(unlocks, indent=2), encoding="utf-8")
    tmp.replace(p)


# Casual unlocks seen "not met" while playing Verified: the next time they're met, they unlock again
# as Verified (a real replay, not an old save). Per game, for as long as the app runs.
_ARMED: dict[str, set[str]] = {}

# Imported progress: whatever is already met when the tracker first gets a game's data in a session
# (an old save, a downloaded save, replays from before) unlocks Casual and "imported", never Verified:
# the tracker didn't see it happen. Doing it again while watched makes it Verified (_ARMED above).
IMPORT_SECONDS = 3.0      # the first full read of the data (a few 0.5 s ticks), not the first minutes of play
# ...but anything the tracker has already seen NOT met, with its data in, happened while it watched,
# however soon after the start (DDLC: Monika's file deleted while the game was closed shows the moment
# the game starts). Per game, for as long as the app runs.
_SEEN_UNMET: dict[str, set[str]] = {}


def _values_of(ach: dict, game: dict) -> list[str]:
    """The names of the values a rule reads, with the parts of its sums."""
    def leaves(c):
        if isinstance(c, dict):
            if "field" in c:
                yield c["field"]
            for v in c.values():
                if isinstance(v, (dict, list)):
                    yield from leaves(v)
        elif isinstance(c, list):
            for x in c:
                yield from leaves(x)
    names = list(ach.get("needs") or leaves(ach.get("condition")))
    for name in names:                                       # (grows while it's read)
        f = game["fields"].get(name) or {}
        if f.get("src") == "sum":
            names += [n for n in f["of"] if n not in names]
    return names


def channel_of(ach: dict, game: dict) -> str:
    """'memory' if the rule reads anything live from the game, else 'saves' (files)."""
    for name in _values_of(ach, game):
        f = game["fields"].get(name) or {}
        if f.get("src") == "memory" or (f.get("src") == "counter" and not f.get("source")):
            return "memory"
    return "saves"


def there_only(ach: dict, game: dict) -> list[str]:
    """The values a rule reads that are only there in one place: a Fallout map's own variables, while you're on it."""
    return [n for n in _values_of(ach, game) if "map_var" in ((game["fields"].get(n) or {}).get("fallout1") or {})]


def in_sight(ach: dict, game: dict, st: "State") -> bool:
    """Whether "not met" says something right now. At a title screen nothing is met because there's nothing to
    read, and the same old save loaded after it isn't doing it again."""
    ready = st.channel_ready
    if not isinstance(ready, dict):
        return True                                          # no session info (tests, tools)
    if ready.get(channel_of(ach, game)) is None:
        return False
    live = [n for n in _values_of(ach, game) if (game["fields"].get(n) or {}).get("src") == "memory"]
    if any(k in game["fields"][n] for n in live for k in ENGINE_KEYS):
        # Read by name: one that isn't there yet is a 0, and they all go together when a game is left.
        return (any(v is not None for v in st.memory.values())
                and all(st.memory.get(n) is not None for n in there_only(ach, game)))
    gone = [n for n in live if st.memory.get(n) is None]
    # Every value it reads, but for the ones only some versions of the game have.
    return not live or len(gone) < len(live) and all(game["fields"][n].get("only_versions") for n in gone)


LIVE_SUFFIX = "+live"


class FairState(State):
    """The same check without what was counted in Casual mode or with cheats (see update_fair_counts)."""

    def __init__(self, st: State):
        super().__init__(st.game, st.saves, st.memory, st.prev_memory)
        self.unlocked, self.counters = st.unlocked, st.counters

    def get(self, field_name: str, previous: bool = False):
        fair = self.counters.get(FAIR)
        if fair is not None and self.game["fields"][field_name]["src"] == "counter":
            return fair.get(field_name, 0)
        return super().get(field_name, previous)


def fairly(ach: dict, st: State) -> bool:
    """Still met without what was counted in Casual mode or with cheats."""
    return not isinstance(st.counters, dict) or FAIR not in st.counters or evaluate(ach["condition"], FairState(st))


class LiveState(FairState):
    """The same check with every number seen grow while tracking in place of its full value:
    counts from a save made before tracking stay out (see redone_live)."""

    def get(self, field_name: str, previous: bool = False):
        spec = self.game["fields"][field_name]
        live = self.saves.get(spec["src"] + LIVE_SUFFIX, False) if not previous else False
        if live is not False:            # a source read again for what was written while tracking (TrackMania)
            return live.get(spec["key"]) if isinstance(live, dict) else None
        v = super().get(field_name, previous)
        if previous or spec["src"] in ("counter", "sum"):
            return v                     # counters only ever count live; sums add their parts' gains
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return self.counters.get(field_name + LIVE_SUFFIX, 0)
        return v


def update_live_counts(game: dict, counters: dict, now: State, before: State | None) -> bool:
    """Two counts per number: the full value (which a save made offline can carry) and how much of
    it grew while the tracker watched (counters[name + "+live"]). Only the second can turn an
    imported Casual unlock Verified (redone_live). Loads reset `before` (a new game session), so a
    loaded save is never counted as growth."""
    changed = False
    for name, spec in game["fields"].items():
        if spec["src"] in ("counter", "sum"):
            continue
        v = now.get(name)
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            continue
        key = name + LIVE_SUFFIX
        if key not in counters:
            counters[key], changed = 0, True
        p = before.get(name) if before is not None else None
        if isinstance(p, (int, float)) and not isinstance(p, bool) and v > p:
            counters[key] = counters[key] + (v - p)
            changed = True
    return changed


def redone_live(ach: dict, game: dict, st: State, unlocks: dict) -> bool:
    """An imported (Casual) unlock done again while tracking: met now, and met again by what grew
    while the tracker watched (one more rat for "kill your first rat", 50 more for "kill 50 rats").
    A Master, once nothing under it is Casual any more."""
    cond = ach.get("condition") or {}
    if cond.get("all_achievements"):
        base = [a["id"] for a in game["achievements"] if (a.get("group") or "base") == "base" and a is not ach]
        return evaluate(cond, st) and not any(unlocks.get(i, {}).get("casual") for i in base)
    return evaluate(cond, st) and evaluate(cond, LiveState(st))


def is_import(ach: dict, game: dict, st: "State", unlocks: dict | None = None) -> bool:
    ready, now = st.channel_ready, st.now
    if not isinstance(ready, dict) or not isinstance(now, (int, float)):
        return False                          # no session info (tests, tools): treat as seen live
    if (ach.get("condition") or {}).get("all_achievements"):
        # Master follows the set: imported if any base achievement under it is Casual.
        base = {a["id"] for a in game["achievements"] if (a.get("group") or "base") == "base" and a is not ach}
        return any((unlocks or {}).get(i, {}).get("casual") for i in base)
    if ach["id"] in _SEEN_UNMET.get(game["id"], ()):
        return False
    if there_only(ach, game):
        return True                           # never seen undone there: it already was when you walked in
    t = ready.get(channel_of(ach, game))
    return t is None or now - t < IMPORT_SECONDS


_ORDER: dict[str, tuple] = {}


def _order_of(game: dict) -> tuple[dict, list[dict]]:
    """The set's order rules (order.py), and its achievements with every prerequisite before what needs
    it, so things earned in the same instant (7G spent: Dognation 1 and 2) are both in order."""
    key = game["id"]
    if key not in _ORDER or _ORDER[key][2] is not game:
        need = order.prerequisites(game)
        by_id = {a["id"]: a for a in game["achievements"]}
        done, out = set(), []

        def place(a, seen=()):
            if a["id"] in done or a["id"] in seen:
                return
            for p in need.get(a["id"], []):
                if p in by_id:
                    place(by_id[p], seen + (a["id"],))
            done.add(a["id"])
            out.append(a)
        for a in game["achievements"]:
            place(a)
        _ORDER[key] = (need, out, game)
    return _ORDER[key][0], _ORDER[key][1]


def _fields_in(cond, moments: bool = False) -> list[str]:
    """The values a rule looks at; with moments, only those it wants to see change."""
    out = []
    if isinstance(cond, dict):
        if "field" in cond and (not moments or _is_moment(cond)):
            out.append(cond["field"])
        for k in ("all", "any"):
            for c in cond.get(k) or []:
                out += _fields_in(c, moments)
        if "not" in cond:
            out += _fields_in(cond["not"], moments)
    return list(dict.fromkeys(out))


_ROSE: dict[tuple, float] = {}       # (game, field) -> when that live value last went up
_HELD: dict[tuple, float] = {}       # (game, achievement) -> when it was first met, waiting for its "with"
HOLD = "hold"                        # misplaced(): wait a moment before deciding
HOLD_SECONDS = 5.0


def _clock(st: "State") -> float:
    return st.now if isinstance(st.now, (int, float)) else time.time()


def _file_fields(game: dict) -> set[str]:
    srcs = set((game.get("sources") or {}))
    return {n for n, f in game["fields"].items() if f.get("src") in srcs}


def _uses_files(cond, game: dict) -> bool:
    if not isinstance(cond, dict):
        return False
    if "exists" in cond or cond.get("field") in _file_fields(game):
        return True
    return any(_uses_files(c, game) for k in ("all", "any") for c in cond.get(k) or []) or _uses_files(cond.get("not"), game)


def _confirmed_by_place(ach: dict, st: "State") -> bool:
    cw = ach.get("confirm_where")
    if not cw:
        return False
    try:
        return st.get(cw["field"]) in cw["in"]
    except (KeyError, TypeError):
        return False


class _LiveView:
    """The state as the game's memory alone shows it: values from save and log files read as unknown."""

    def __init__(self, st: "State", game: dict):
        self._st, self._files = st, _file_fields(game)
        self.saves = {}

    def get(self, field, previous=False):
        return None if field in self._files else self._st.get(field, previous=previous)

    def __getattr__(self, name):
        return getattr(self._st, name)


def note_rises(game: dict, st: "State") -> None:
    """Remember when the live values that "with" rules watch went up (an item appearing in the bag)."""
    for f in {a["with"]["field"] for a in game["achievements"] if a.get("with")}:
        try:
            v, p = st.get(f), st.get(f, previous=True)
        except (KeyError, TypeError):
            continue
        if isinstance(v, (int, float)) and isinstance(p, (int, float)) and v > p:
            _ROSE[(game["id"], f)] = _clock(st)


def misplaced(ach: dict, st: "State", game: dict | None = None):
    """Why an unlock can't have happened in the game, or None if it can. Two kinds of rule, for values
    a save file holds (and Notepad could change) checked against what the game shows in memory:
      "where": {"field": "place", "in": [rooms]}: only where the game changes that value (Toriel spared
               in her corridor). Anywhere else, or unknown: the place.
      "with": {"field": "item_count", "rose_within": 20}: only together with a live value going up (an
               item picked up). Otherwise "no <field> change". Waits HOLD_SECONDS first (HOLD), as the
               save file and the memory aren't read at the same instant.
    And for a whole set, "confirm_files": {"hold": 15}: met only through a save or log file (the backup
    path of an "any"), the game's memory has to show it too within that many seconds, or "only in the
    save files"."""
    where = ach.get("where")
    if where:
        try:
            v = st.get(where["field"])
        except (KeyError, TypeError):
            v = None
        if v not in where["in"]:
            return v if v is not None else "unknown"
    confirm = (game or {}).get("confirm_files")
    if confirm and _uses_files(ach.get("condition"), game) and not evaluate(ach["condition"], _LiveView(st, game)) \
            and not _confirmed_by_place(ach, st):
        # Met through a save or log file only (a set with "confirm_files"): the game's memory has to show
        # it too within a few seconds, or it's Casual. A "confirm_where" (the place, read from memory)
        # confirms it too: for what only a file records, like XIII's goals within a level.
        now, key = _clock(st), (game["id"], ach["id"], "confirm")
        first = _HELD.setdefault(key, now)
        if now - first < confirm.get("hold", 15):
            return HOLD
        _HELD.pop(key, None)
        return "only in the save files"
    _HELD.pop(((game or {}).get("id"), ach["id"], "confirm"), None)
    w = ach.get("with")
    if w and game is not None:
        now, key = _clock(st), (game["id"], ach["id"])
        first = _HELD.setdefault(key, now)
        t = _ROSE.get((game["id"], w["field"]))
        if t is not None and abs(t - first) <= w["rose_within"]:
            _HELD.pop(key, None)
            return None
        if now - first < HOLD_SECONDS:
            return HOLD
        _HELD.pop(key, None)
        return f"no {w['field']} change"
    return None


def proof_of(ach: dict, st: "State", game: dict | None = None) -> dict:
    """What made an achievement unlock: the values its rule read, now and at the check before, plus the
    game session they belong to. Sent with the unlock."""
    now, prev = {}, {}
    for f in _fields_in(ach.get("condition")) + ([ach["where"]["field"]] if ach.get("where") else []):
        try:
            now[f], prev[f] = st.get(f), st.get(f, previous=True)
        except (KeyError, TypeError):
            continue
    out = {"now": now, "prev": prev, "s": getattr(st, "session", None)}
    if ach.get("with") and game is not None:      # seconds since that live value last went up
        f = ach["with"]["field"]
        t = _ROSE.get((game["id"], f))
        out["rose"] = {f: round(_clock(st) - t, 1) if t is not None else None}
    return out


def trail_point(game: dict, st: "State") -> dict:
    """One point of the play trail: the set's trail fields as the game shows them now."""
    values = {}
    for f in game["trail"]["fields"]:
        try:
            v = st.get(f)
        except (KeyError, TypeError):
            v = None
        values[f] = v if isinstance(v, (int, float, str, bool)) or v is None else str(v)
    return {"t": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "s": getattr(st, "session", None), "v": values}


def check_and_unlock(game: dict, st: State, notify_user: bool = True, unlocks: dict | None = None) -> list[dict]:
    """Unlocks what's newly met. Casual mode (modes.py) marks new unlocks Casual, and so does a cheat used in
    this run of the game (cheats.py); otherwise a Casual unlock can be earned again as Verified."""
    from prism.core import modes
    if unlocks is None:
        unlocks = load_unlocks(game["id"])
    casual_now = modes.is_casual(data_dir(), game["id"])
    downgraded = modes.server_casual(data_dir(), game["id"])
    cheated = st.cheats if isinstance(getattr(st, "cheats", None), list) else []
    armed = _ARMED.setdefault(game["id"], set())
    newly, imported = [], []
    st.unlocked = set(unlocks)
    need, ordered = _order_of(game)
    note_rises(game, st)
    for ach in ordered:
        entry = unlocks.get(ach["id"])
        if entry is not None:
            # Made Casual by the website (flagged): only a fresh unlock counts. The app's own Casual
            # (imported, or Casual mode) can also be redone with progress watched live, even if an
            # older website still lists it.
            by_website = ach["id"] in downgraded and not entry.get("casual")
            was_casual = entry.get("casual") or by_website
            if not was_casual:
                continue
            if casual_now or cheated:
                if evaluate(ach["condition"], st):
                    armed.discard(ach["id"])  # met with cheats: once they're gone it has to be unmet again first
                continue
            if order.missing(ach["id"], need, unlocks):
                continue                      # Verified only in order: what comes before it first
            if not by_website and redone_live(ach, game, st, unlocks):
                armed.discard(ach["id"])      # done again live: Verified now (see redone_live)
            else:
                if not evaluate(ach["condition"], st):
                    if in_sight(ach, game, st):
                        armed.add(ach["id"])  # not met right now: a fresh unlock will count
                    continue
                if not fairly(ach, st):
                    continue                  # part of what it counts was done in Casual mode or with cheats
                if ach["id"] not in armed:
                    continue                  # still met from the Casual play: doesn't count again
                armed.discard(ach["id"])
        elif not evaluate(ach["condition"], st):
            if isinstance(st.channel_ready, dict) and in_sight(ach, game, st):
                _SEEN_UNMET.setdefault(game["id"], set()).add(ach["id"])
            continue
        if entry is not None and misplaced(ach, st, game):
            continue                          # redone, but not where it happens in the game: stays Casual
        importing = entry is None and not casual_now and is_import(ach, game, st, unlocks)
        # Out of order (something that comes before it isn't unlocked): Casual, like progress the app didn't see.
        early = order.missing(ach["id"], need, unlocks) if entry is None else []
        # Somewhere it can't happen in the game (the save file was edited by hand?): Casual too.
        elsewhere = misplaced(ach, st, game) if entry is None and not importing and not casual_now and not cheated \
            else None
        if elsewhere == HOLD:
            continue                          # met, but the live value it goes with may not be read yet
        # Part of what it counts was done in Casual mode or with cheats.
        mixed = entry is None and not casual_now and not cheated and not fairly(ach, st)
        unlocks[ach["id"]] = {
            "unlocked_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "unverified_rule": uses_unverified(ach["condition"], game),
            **({"casual": True} if casual_now or importing or early or elsewhere or cheated or mixed else {}),
            **({"imported": True} if importing else {}),
            **({"out_of_order": early} if early else {}),
            **({"wrong_place": elsewhere} if elsewhere else {}),
            **({"cheats": list(cheated)} if cheated and not importing else {}),
            **({"casual_progress": True} if mixed else {}),
            **({"proof": proof_of(ach, st, game)} if game.get("trail") else {}),
            **({"casual_before": entry["unlocked_at"]} if entry is not None else {}),
        }
        (imported if importing else newly).append(ach)
        st.unlocked.add(ach["id"])
    if newly or imported:
        save_unlocks(game["id"], unlocks)
        for ach in newly:
            early = unlocks.get(ach["id"], {}).get("out_of_order")
            elsewhere = unlocks.get(ach["id"], {}).get("wrong_place")
            announce(game, ach, notify_user, casual=bool(unlocks.get(ach["id"], {}).get("casual")),
                     again=ach["id"] in unlocks and "casual_before" in unlocks[ach["id"]])
            if cheated:
                print(f"  (Casual: a cheat was used in this run of the game: {', '.join(cheated)})", flush=True)
            if elsewhere:
                print(f"  (Casual: the game didn't do this here ({elsewhere}): the save file changed on its own?"
                      " Earn it in the game to make it Verified)", flush=True)
            if early:
                titles = ", ".join(next((a["title"] for a in game["achievements"] if a["id"] == i), i) for i in early)
                print(f"  (Casual: it comes after {titles}. Unlock that first, then this one again to make it Verified)",
                      flush=True)
        if imported:
            announce_imported(game, imported, notify_user)
    return newly + imported


# --------------------------------------------------------------------------
# Notifications
# --------------------------------------------------------------------------

_POPUP = None
_POPUP_FAILED_AT = -1e9


def announce_imported(game: dict, achs: list[dict], notify_user: bool) -> None:
    """Progress the tracker found already done: one line each, and a single popup, not a flood.
    A Master completed by a live unlock is not 'done before tracking': it gets its own popup,
    Casual only because some achievement under it was imported earlier (is_import)."""
    masters = [a for a in achs if (a.get("condition") or {}).get("all_achievements")]
    if len(masters) < len(achs):
        masters = []                  # imported together with its last achievements: one import
    for ach in masters:
        announce(game, ach, notify_user, casual=True)
        print("  (Casual because some achievements under it were imported from before tracking)", flush=True)
    achs = [a for a in achs if a not in masters]
    if not achs:
        return
    for ach in achs:
        print(f"[{datetime.now():%H:%M:%S}] Imported (Casual): {ach['title']} — done before tracking; "
              "do it again while the tracker runs to make it Verified", flush=True)
    if notify_user:
        best = max(achs, key=lambda a: TIER_POINTS.get(tier_for(a), 0))
        shown = dict(best, title=f"{len(achs)} imported from your save" if len(achs) > 1 else best["title"],
                     description="Already done before tracking: Casual until you do it again")
        if not show_popup(game, shown, tier_for(best), mode="casual"):
            desktop_notify(f"{game['name']}: {len(achs)} imported", "Already done before tracking: Casual for now")


def announce(game: dict, ach: dict, notify_user: bool, casual: bool = False, again: bool = False) -> None:
    tier = tier_for(ach)
    kind = " (Casual)" if casual else " (now Verified)" if again else ""
    line = (f"🏆 Achievement unlocked{kind} [{TIER_NAMES[tier]}]: {ach['title']} ({ach['points']} pts) — "
            f"{ach['description']}")
    print(f"[{datetime.now():%H:%M:%S}] {line}", flush=True)
    if notify_user and not show_popup(game, ach, tier, mode="casual" if casual else "verified_again" if again else None):
        desktop_notify(f"{game['name']}: {ach['title']}", ach["description"])


def start_popup() -> bool:
    """Start the popup process now, before the game goes fullscreen. Windows lets a brand-new
    program's first window take the focus, and an exclusive-fullscreen game
    minimizes when it loses focus; a popup process that is already running never takes it."""
    global _POPUP, _POPUP_FAILED_AT
    if _POPUP is not None and _POPUP.poll() is None:
        return True
    if time.monotonic() - _POPUP_FAILED_AT < 60:      # it just failed: don't slow every unlock retrying
        return False
    try:
        cmd = where.self_command("--popup")
        _POPUP = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                                  encoding="utf-8")
    except OSError:
        return False
    time.sleep(0.3)
    if _POPUP.poll() is not None:     # e.g. Pillow missing: fall back to a plain notification
        err = (_POPUP.stderr.read() or "").strip().splitlines()
        print(f"  (popup unavailable: {err[-1] if err else 'unknown error'})", flush=True)
        _POPUP_FAILED_AT = time.monotonic()
        return False
    return True


# Set by the app while the Steam panel is on (steam_notify.Router): it shows unlock popups through Steam when
# Steam's interface is what's on screen (Big Picture, a Steam Deck's Game Mode), and hands the rest back to
# _send_own. The silent "Now tracking" card always stays ours.
STEAM_POPUPS = None


def send_popup(payload: dict) -> bool:
    """Queue one popup (a payload as popup.py takes it)."""
    router = STEAM_POPUPS
    if router is not None and payload.get("tier") in TIER_POINTS:
        router.submit(payload)
        return True
    return _send_own(payload)


def _send_own(payload: dict) -> bool:
    """The app's own popup window (popup.py)."""
    try:
        if not start_popup():
            return False
        _POPUP.stdin.write(json.dumps(payload) + "\n")
        _POPUP.stdin.flush()
        return True
    except (OSError, ValueError):
        return False


def show_tracking(game: dict, unlocks: dict) -> bool:
    """The silent "Now tracking" card: the game and your progress so far."""
    items = [a for a in game["achievements"] if not a["id"].startswith("test_")]
    got = [a for a in items if a["id"] in unlocks]
    master = next((a for a in items if tier_for(a) == "master" and a.get("icon")), None)
    payload = {"tier": "tracking", "game": game["name"], "got": len(got), "total": len(items),
               "pts": sum(points_for(a) for a in got), "total_pts": sum(points_for(a) for a in items)}
    if master:
        payload["icon"] = str(GAMES_DIR / master["icon"])
    return send_popup(payload)


def show_popup(game: dict, ach: dict, tier: str, mode: str | None = None) -> bool:
    """Steam-style popup with the tier's sound, drawn by popup.py in its own process (so the
    0.5 s checks never wait on it). False if it can't run here (no Tk or Pillow)."""
    payload = {"title": ach["title"], "description": ach.get("description", ""), "points": ach.get("points"),
               "tier": tier, "game": game["name"]}
    if game.get("steam_appid"):
        payload["appid"] = game["steam_appid"]     # for a popup shown by Steam (steam_notify.py)
    if ach.get("icon"):
        payload["icon"] = str(GAMES_DIR / ach["icon"])
    if ach.get("rarity_pct") is not None:      # % of players who have it, filled in from the website
        payload["rarity"] = ach["rarity_pct"]
    if mode:                                   # "casual", or "verified_again" (a Casual unlock earned again)
        payload["mode"] = mode
    return send_popup(payload)


def desktop_notify(title: str, body: str) -> None:
    """Best-effort desktop popup, started in the background so checks never wait on it."""
    try:
        os_name = current_os()
        if os_name == "linux" and shutil.which("notify-send"):
            subprocess.Popen(["notify-send", "-a", "Prism Achievers", title, body])
        elif os_name == "macos":
            script = f'display notification {json.dumps(body)} with title {json.dumps(title)}'
            subprocess.Popen(["osascript", "-e", script])
        elif os_name == "windows":
            ps = (
                "Add-Type -AssemblyName System.Windows.Forms;"
                "$n=New-Object System.Windows.Forms.NotifyIcon;"
                "$n.Icon=[System.Drawing.SystemIcons]::Information;$n.Visible=$true;"
                f"$n.ShowBalloonTip(5000,{json.dumps(title)},{json.dumps(body)},'Info');"
                "Start-Sleep -Seconds 6;$n.Dispose()"
            )
            subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        pass


# --------------------------------------------------------------------------
# The tracking loop
# --------------------------------------------------------------------------

def run_tracker(game: dict, save_override: str | None, notify_user: bool,
                child: subprocess.Popen | None = None, max_seconds: float | None = None,
                stop=None, until_closed: bool = False, uploader=None, observer=None) -> None:
    """Check live memory twice a second and saves whenever they change.

    The app (prism/app/tray.py) runs one of these per running game: `stop` (a threading.Event) ends it,
    `until_closed` ends it when the game closes, and `uploader` is the app's shared sync thread.
    `observer(state, newly unlocked, unlocks)` is called at every check (the set maker's test report)."""
    live = LiveGame(game, launched_pid=child.pid if child else None)
    try:
        _track(live, game, save_override, notify_user, child, max_seconds, stop, until_closed, uploader, observer)
    finally:
        live.detach("stopped")              # also on Ctrl+C or an error: some readers have a thread of their own


def _track(live: LiveGame, game: dict, save_override, notify_user, child, max_seconds, stop, until_closed, uploader,
           observer) -> None:
    unlocks = load_unlocks(game["id"])
    counters = load_counters(game["id"])
    if uploader is None:
        from prism.core import sync
        uploader = sync.Uploader(data_dir(), log=lambda m: print(m, flush=True))
        uploader.start()
    was_attached = False
    if notify_user:
        start_popup()       # now, while the desktop is in front: see start_popup()
    saves, save_sig = {}, None
    prev_mem = None
    prev_saves = None
    mem_session = 0
    started = time.monotonic()
    _LIVE_SINCE[game["id"]] = time.time()      # replays written from now on are runs seen live (TrackMania)
    # Save-file games (no memory reading): notice the game's process to know it's running and closed.
    proc_seen, proc_check, proc_closed = False, 0.0, False
    # The game's own cheats (a stand-in for LiveGame in the tests may not have them).
    cheating, told_cheats = getattr(live, "cheats", None) or cheats.Watch(game, cheats_path(game["id"])), False
    watch_proc = not live.enabled and bool(game.get("process")) and (until_closed or bool(cheating.modules))
    last_trail = -1e9
    channel_ready = {"saves": None, "memory": None}
    if live.enabled:
        print(f"Waiting for {game['name']} ({', '.join(game['process']['names'])})...", flush=True)
    while True:
        tick = time.monotonic()
        # Save files: re-read only when they change on disk.
        if game.get("sources"):
            d = find_save_dir(game, save_override)
            sig = save_signature(game, d)
            if sig != save_sig:
                try:
                    saves, save_sig = read_save_sources(game, d), sig
                except OSError:
                    pass  # mid-write; next check picks it up
        if watch_proc and tick - proc_check >= PROCESS_SCAN_SECONDS:
            proc_check = tick
            pid = memreader.find_process(game["process"]["names"])
            if pid:
                cheating.look_at(pid)
                if not proc_seen and until_closed and notify_user:
                    show_tracking(game, unlocks)
            proc_closed = proc_seen and not pid
            proc_seen = proc_seen or bool(pid)
        # Live memory. What the XIII reader collects itself (different weapons, objects) it keeps apart too.
        from prism.core import modes
        verified_mode = not modes.is_casual(data_dir(), game["id"])
        if getattr(live, "xiii", None) is not None:
            live.xiii.set_fair(verified_mode)
        mem = None
        if live.enabled:
            try:
                live.try_attach()
            except PermissionError as e:
                print(e, flush=True)
                if notify_user and NOTIFY and "administrator" in str(e) and not getattr(live, "told_admin", False):
                    live.told_admin = True                 # once per play session
                    NOTIFY(f"{game['name']} is running as administrator, so its achievements can't be tracked. "
                           "Start it normally (not as administrator) to track it.")
                if not game.get("sources"):
                    return
                # Files (an engine log, saves) still unlock what they can without the live values.
                live.mem_fields = {}
                print("Carrying on with the game's files only.", flush=True)
            # Attached counts at once, before the first read: a game closing right then (seen live: the
            # app found Undertale again while it was shutting down) still ends this run.
            first_seen = live.attached and not was_attached
            was_attached = was_attached or live.attached
            mem = live.read_fields() if live.enabled else None
            if first_seen and live.attached and notify_user:
                if live.other_version and NOTIFY:
                    NOTIFY(f"This version of {game['name']} isn't supported yet, so its achievements may not unlock. "
                           "Tell the Prism Achievers team which one you have (Steam, GOG, language).")
                else:
                    show_tracking(game, unlocks)   # before any unlock popups from this first tick
        if live.enabled and live.session != mem_session:
            # A new process or a loaded save: what it shows at first was done before, not now.
            mem_session = live.session
            channel_ready["memory"] = None
            _SEEN_UNMET.pop(game["id"], None)
            _ARMED.pop(game["id"], None)      # another save was open then: what this one holds isn't new either
            prev_mem = None
        changed = update_fair_counts(game, counters, mem, prev_mem, saves, verified_mode and not cheating.seen)
        changed = update_counters(game, counters, mem, prev_mem, saves) or changed
        if cheating.seen and not told_cheats and verified_mode:
            print(f"[{datetime.now():%H:%M:%S}] A cheat was used: {', '.join(cheating.seen)}. What's unlocked from "
                  "here is Casual, until the game is started again without it.", flush=True)
            if notify_user and NOTIFY:
                NOTIFY(f"{game['name']}: a cheat was used, so what you unlock from now on is Casual. "
                       "Restart the game without cheats to earn Verified achievements.")
        told_cheats = bool(cheating.seen)
        if (not live.enabled or live.attached) and verified_mode and not cheating.seen:
            # Growth counts once a channel is past its import window: what a session shows in its
            # first seconds is a loaded save arriving, not play (seen in Fallout: a load zeroes the
            # kills, then reads the save's back in, which looked like a rat killed live).
            settled = lambda ch: channel_ready[ch] is not None and tick - channel_ready[ch] >= IMPORT_SECONDS
            st_now = State(game, saves, mem, None)
            st_before = State(game, prev_saves if settled("saves") else {},
                              prev_mem if settled("memory") else None, None) if prev_saves is not None else None
            changed = update_live_counts(game, counters, st_now, st_before) or changed
        prev_saves = saves
        if changed:
            save_counters(game["id"], counters)
        if channel_ready["saves"] is None and any(v is not None for v in saves.values()):
            channel_ready["saves"] = tick
        if channel_ready["memory"] is None and mem and any(v is not None for v in mem.values()):
            channel_ready["memory"] = tick
        st = State(game, saves, mem, prev_mem)
        st.counters = counters
        st.channel_ready, st.now = channel_ready, tick
        st.session = mem_session
        st.cheats = list(cheating.seen)
        # Proof of play: what the game shows, once a minute and at every unlock, for the website. Games
        # read from their files only (TrackMania): while their process runs.
        trail_on = bool(game.get("trail")) and ((live.attached and channel_ready["memory"] is not None)
                                                or (watch_proc and proc_seen))
        if trail_on and tick - last_trail >= game["trail"].get("every_seconds", 60):
            uploader.add_trail(game["id"], trail_point(game, st))
            last_trail = tick
        got = check_and_unlock(game, st, notify_user, unlocks)
        if observer is not None:
            st.proc = live.proc                 # the very process the values came from
            observer(st, got, unlocks)
        if got:
            if trail_on:
                uploader.add_trail(game["id"], trail_point(game, st))
                last_trail = tick
            uploader.poke()
        prev_mem = mem
        was_attached = was_attached or live.attached
        if stop is not None and stop.is_set():
            live.detach()
            return
        if until_closed and was_attached and not live.attached:
            print(f"[{datetime.now():%H:%M:%S}] {game['name']} closed.", flush=True)
            return
        if until_closed and proc_closed:
            print(f"[{datetime.now():%H:%M:%S}] {game['name']} closed.", flush=True)
            return
        # Stop when a game we launched has exited.
        if child is not None and child.poll() is not None:
            live.detach()
            print("Game exited. Tracker stopped.", flush=True)
            return
        if max_seconds is not None and tick - started > max_seconds:
            return
        time.sleep(max(0.0, POLL_SECONDS - (time.monotonic() - tick)))


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------

def cmd_list(_args) -> None:
    for f in sorted(GAMES_DIR.glob("*.json")):
        g = json.loads(f.read_text(encoding="utf-8"))
        mode = "live" if g.get("process") else "saves"
        print(f"{g['id']:<18} {g['name']:<20} {len(g['achievements']):>2} achievements  ({mode})")


def cmd_paths(args) -> None:
    game = load_game(args.game)
    print(f"OS detected: {current_os()}")
    if game.get("process"):
        pid = memreader.find_process(game["process"]["names"])
        print(f"Game process {game['process']['names']}: {'running, pid %d' % pid if pid else 'not running'}")
    if game.get("sources"):
        print("Save folders checked:")
        for d in candidate_save_dirs(game):
            print(f"  [{'found' if d.is_dir() else '  -  '}] {d}")
        chosen = find_save_dir(game, args.save_dir)
        print(f"Using: {chosen if chosen else 'none found (SAVE once in game, or pass --save-dir)'}")
    print(f"Unlocks stored at: {unlocks_path(game['id'])}")


def cmd_status(args) -> None:
    game = load_game(args.game)
    save_dir = find_save_dir(game, args.save_dir)
    saves = read_save_sources(game, save_dir)
    live = LiveGame(game)
    mem = None
    if live.enabled:
        try:
            if live.try_attach(force=True):
                mem = live.read_fields()
                live.detach("status done")
        except PermissionError as e:
            print(f"(live values unavailable: {e.args[0].splitlines()[0]})")
    st = State(game, saves, mem, None)
    st.channel_ready, st.now = {"saves": 0.0, "memory": 0.0}, 0.0     # a one-off look: nothing was seen happen
    unlocks = load_unlocks(game["id"])
    check_and_unlock(game, st, notify_user=False, unlocks=unlocks)
    total = sum(a["points"] for a in game["achievements"])
    earned = sum(a["points"] for a in game["achievements"] if a["id"] in unlocks)
    print(f"{game['name']} — {len(unlocks)}/{len(game['achievements'])} unlocked, {earned}/{total} points\n")
    for a in game["achievements"]:
        got = a["id"] in unlocks
        prog = "" if got else progress(a["condition"], st)
        missing = missing_fields(a, game)
        flag = (f" [needs: {', '.join(missing)}]" if missing
                else " [logic not written yet]" if not a["condition"]
                else " [rule not yet verified]" if uses_unverified(a["condition"], game) else "")
        when = f"  ({unlocks[a['id']]['unlocked_at']})" if got else ""
        print(f" {'✔' if got else '·'} {a['title']:<28} {a['points']:>3} pts  {a['description']}"
              f"{'  ' + prog if prog else ''}{flag}{when}")


def cmd_watch(args) -> None:
    game = load_game(args.game)
    print(f"Tracking {game['name']}. Leave this running while you play (Ctrl+C to stop).", flush=True)
    try:
        run_tracker(game, args.save_dir, notify_user=not args.quiet)
    except KeyboardInterrupt:
        print("\nStopped.")


def cmd_launch(args) -> None:
    """Start the game as a child of the tracker.

    On Linux (Steam Deck, Steam Machine, desktop) this is what allows reading the
    game's memory without changing any system settings.
    """
    game = load_game(args.game)
    cmd = args.command
    if not cmd:
        sys.exit("Nothing to launch. Usage: python -m prism tracker launch <game> -- <command>  (in Steam: -- %command%)")
    _log_to_file(data_dir() / "tracker.log")
    print(f"--- {datetime.now():%Y-%m-%d %H:%M:%S} launching {game['name']}: {' '.join(cmd)}", flush=True)
    child = subprocess.Popen(cmd)
    try:
        run_tracker(game, args.save_dir, notify_user=not args.quiet, child=child)
    except KeyboardInterrupt:
        print("\nStopped.")
    sys.exit(child.wait())


class _Tee:
    def __init__(self, *streams):
        self.streams = [x for x in streams if x is not None]

    def write(self, text):
        for st in self.streams:
            try:
                st.write(text)
                st.flush()
            except (OSError, ValueError):
                pass
        return len(text)

    def flush(self):
        pass


_LOG_FILE = None


def _log_to_file(path: Path) -> None:
    """Copy everything printed to a log file, for runs started from Steam where no window is visible."""
    global _LOG_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > 1_000_000:
            path.replace(path.with_suffix(".old.log"))
        f = open(path, "a", encoding="utf-8")
    except OSError:
        return
    _LOG_FILE = f
    sys.stdout = _Tee(sys.__stdout__, f)
    sys.stderr = _Tee(sys.__stderr__, f)


def cmd_inspect(args) -> None:
    """Authoring tool: print every value that changes, so you can map fields."""
    game = load_game(args.game)
    live = LiveGame(game)
    labels = {(f["src"], str(f.get("key"))): n for n, f in game["fields"].items() if f["src"] != "memory"}
    print("Inspecting. Play, SAVE, and watch which values change (Ctrl+C to stop).", flush=True)
    listed_rooms = False
    prev, sig = {}, None
    try:
        while True:
            cur = {}
            if game.get("sources"):
                d = find_save_dir(game, args.save_dir)
                new_sig = save_signature(game, d)
                if new_sig != sig:
                    sig = new_sig
                    try:
                        cur.update(_flatten(read_save_sources(game, d)))
                    except OSError:
                        pass
                else:
                    cur.update({k: v for k, v in prev.items() if k[0] != "memory"})
            if live.enabled:
                live.try_attach()
                if not listed_rooms and getattr(live, "room_names", None):
                    print("Rooms in this game: " + ", ".join(f"{i}={n}" for i, n in enumerate(live.room_names)), flush=True)
                    listed_rooms = True
                mem = live.read_fields() or {}
                cur.update({("memory", k): v for k, v in mem.items()})
            changed = sorted(k for k in set(prev) | set(cur) if prev.get(k) != cur.get(k))
            if prev and changed:
                print(f"\n[{datetime.now():%H:%M:%S}] {len(changed)} value(s) changed", flush=True)
                for src, key in changed:
                    name = key if src == "memory" else labels.get((src, key), "")
                    print(f"  {src}:{key:<16} {prev.get((src, key))!r:>14} -> {cur.get((src, key))!r:<14} {name}", flush=True)
            prev = cur
            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        print("\nStopped.")


def cmd_gmdebug(args) -> None:
    """Diagnostic for GameMaker games: what the signature scan finds and what every live field reads."""
    from prism.readers import gamemaker
    game = load_game(args.game)
    gm = game["gamemaker"]
    _log_to_file(where.WORK / f"gmdebug.{game['id']}.log")
    print(f"--- gmdebug {game['id']} {datetime.now():%Y-%m-%d %H:%M:%S}")
    live = LiveGame(game)
    if not live.try_attach(force=True):
        print("Game not running.")
        return
    proc = live.proc
    mods = [(n, hex(b), s) for n, b, s in proc.modules()]
    print("modules (first 5):", mods[:5])
    print("exe path:", proc.module_path(gm["module"]))
    for name, f in game["fields"].items():
        if "sigscan" in f:
            sg = f["sigscan"]
            hit = gamemaker.scan_module(proc, sg["module"], sg["pattern"])
            print(f"{name}: pattern match at {hit and hex(hit)}")
            if hit:
                raw = proc.read(hit, 24)
                print("  bytes there:", raw.hex(" "))
                ptr = proc.read_pointer(hit + sg["offset"])
                print(f"  pointer at +{sg['offset']}: {ptr:#x}")
                try:
                    print("  value there:", proc.read_value(ptr, f.get("type", "u32")))
                except OSError as e:
                    print("  can't read there:", e)
    for i in range(20):
        v = live.read_fields() or {}
        keep = {k: v.get(k) for k in ("room_id", "room_name", "gold_live", "item_count", "plot", "item_0")}
        print(f"[{datetime.now():%H:%M:%S}]", keep, flush=True)
        time.sleep(1.5)
    print("Done. Log saved in test-output.")


def cmd_sync(_args) -> None:
    """Upload unlocks that the website hasn't received yet (they are always kept locally)."""
    from prism.core import sync
    n, msg = sync.upload(data_dir())
    print(msg)


def cmd_trace(args) -> None:
    """Authoring tool: record what every surviving route of a field reads while you play, to tell
    the routes that follow the real value from ones that only matched during the checks."""
    from prism.authoring import hunter
    game = load_game(args.game)
    field = args.field
    f = game["fields"][field]
    prog = where.WORK / "hunts" / f"{game['id']}.{field}.progress.json"
    routes = []
    if prog.exists():
        routes = json.loads(prog.read_text(encoding="utf-8"))["paths"]
    saved = {"module": f["module"], "offsets": [parse_int(o) for o in f["offsets"]]}
    if saved["offsets"] not in [r["offsets"] for r in routes]:
        routes.insert(0, saved)
    log = where.WORK / f"trace.{field}.log"
    _log_to_file(log)
    print(f"--- trace {game['id']}.{field} {datetime.now():%Y-%m-%d %H:%M:%S}")
    for i, r in enumerate(routes):
        print(f"  route {i:>2}: {r['module']}+" + " -> +".join(hex(o) for o in r["offsets"]))
    live = LiveGame(game)
    print("Waiting for the game... Then play: get hit, hide, heal, die, respawn, go to base. Ctrl+C to stop.")
    prev = None
    try:
        while True:
            if not live.try_attach():
                time.sleep(1)
                continue
            vals = hunter.read_path_values(live.proc, routes, f["type"])
            row = ["-" if v is None else f"{v:.3f}" if isinstance(v, float) else str(v) for v in vals]
            if row != prev:
                groups = {}
                for i, v in enumerate(row):
                    groups.setdefault(v, []).append(i)
                summary = "  ".join(f"{v}:{len(ix)}" for v, ix in sorted(groups.items(), key=lambda kv: -len(kv[1])))
                print(f"[{datetime.now():%H:%M:%S}] voted={(live.read_fields() or {}).get(field)!r:<8} {summary}")
                print("    " + " ".join(row), file=_LOG_FILE or sys.stdout, flush=True)
                prev = row
            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        print("\nStopped. The log is in test-output.")
    except memreader.ProcessGone:
        print("\nThe game closed. The log is in test-output.")


# --------------------------------------------------------------------------
# Hunt: find a value's pointer path with a guided wizard
# --------------------------------------------------------------------------

def ask(prompt: str) -> str:
    print(prompt, end="", flush=True)
    try:
        ans = input("").strip()
    except EOFError:
        raise SystemExit("\nInput closed.")
    if _LOG_FILE:
        try:
            _LOG_FILE.write(ans + "\n")
            _LOG_FILE.flush()
        except OSError:
            pass
    return ans


def _wait_for_game(game: dict, not_pid: int | None = None) -> int:
    names = game["process"]["names"]
    told = False
    while True:
        pid = memreader.find_process(names)
        if pid and pid != not_pid:
            return pid
        if not told:
            print(f"Waiting for {game['name']} ({', '.join(names)}) to be running...", flush=True)
            told = True
        time.sleep(1.0)


def _fmt_path(p: dict) -> str:
    offs = p["offsets"]
    return f'"{p["module"]}"+{offs[0]:#x}' + "".join(f" -> +{o:#x}" for o in offs[1:])


def _path_checks(hunter, proc, paths, type_name, rounds, label, prog_path, save, pid):
    """Read every path, let the player change the value, read again, keep the consistent ones."""
    for i in range(rounds):
        ask(f"{label} {i + 1}/{rounds}: if you can, go somewhere else in the game first (another area,"
            f" a door, reload a checkpoint). Press Enter when you're there... ")
        before = hunter.read_path_values(proc, paths, type_name)
        ans = ask("  Now change it in the game, then tell me what happened (+, -, =, or the exact number): ")
        while ans not in ("+", "-", "=") and not _is_number(ans):
            ans = ask("  Please type +, -, = or a number: ")
        after = hunter.read_path_values(proc, paths, type_name)
        paths = hunter.check_paths(paths, before, after, ans, type_name)
        print(f"  {len(paths):,} path(s) still behave correctly.")
        save(prog_path, paths, pid)
        if not paths:
            break
    return paths


def _is_number(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


def cmd_hunt(args) -> bool | None:
    """True once the value was found, passed the restart test and was saved."""
    from prism.authoring import hunter
    hunter.require_numpy()
    game = load_game(args.game)
    if not game.get("process"):
        sys.exit(f"{game['name']} has no live-memory setup (no 'process' section).")
    _log_to_file(where.WORK / "hunt.log")
    print(f"--- hunt {game['id']} {datetime.now():%Y-%m-%d %H:%M:%S}", flush=True)

    mem_fields = [n for n, f in game["fields"].items() if f["src"] == "memory"]
    field = args.field
    if not field:
        print("Which value do you want to find?")
        for i, n in enumerate(mem_fields, 1):
            f = game["fields"][n]
            state = "mapped" if f.get("offsets") else "not mapped yet"
            print(f"  {i}. {n}  ({f.get('type', 'u32')}, {state})")
        pick = ask("Number: ")
        field = mem_fields[int(pick) - 1]
    if field not in mem_fields:
        sys.exit(f"Unknown memory field '{field}'. Options: {', '.join(mem_fields)}")
    spec = game["fields"][field]
    type_name = args.type or spec.get("type", "u32")
    psize = int(game["process"].get("pointer_size", 8))
    main_module = game["process"]["names"][0]
    hunts = where.WORK / "hunts"
    hunts.mkdir(parents=True, exist_ok=True)
    cand_path = hunts / f"{game['id']}.{field}.candidates.json"   # every path found by the search (kept)
    prog_path = hunts / f"{game['id']}.{field}.progress.json"     # paths still passing the checks

    def save(path, paths_, pid_):
        path.write_text(json.dumps({"field": field, "type": type_name, "pid": pid_, "paths": paths_}),
                        encoding="utf-8")

    # ---- Step 1 + 2: find the address and its pointer paths
    if args.validate:
        src = prog_path if prog_path.exists() else cand_path
        state = json.loads(src.read_text(encoding="utf-8"))
        paths, old_pid = state["paths"], state.get("pid")
        if not paths and src == prog_path and cand_path.exists():
            state = json.loads(cand_path.read_text(encoding="utf-8"))
            paths = state["paths"]
        print(f"Loaded {len(paths)} saved paths for {field}.")
    else:
        pid = _wait_for_game(game)
        proc = memreader.open_process(pid, psize, for_scanning=True)
        print(f"\nAttached to {game['name']} (pid {pid}), read-only. Looking for '{field}' as {type_name}.")
        if args.address:
            scan, candidates = None, [int(args.address, 16)]
            now = proc.read_value(candidates[0], type_name)
            print(f"  Using the address you found: {candidates[0]:#x} (holds {now} right now).")
            if not _plausible(game, field, now):
                print("  That doesn't look like this value. Addresses change every time the game starts, so an")
                print("  address from an earlier session points at something else now. Find it again in Cheat")
                print("  Engine (game running as it is now) and run this right away, without restarting the game.")
                return
        else:
            print("Get to a point in the game where you can see this value on screen.")
            scan = hunter.ValueScan(proc, type_name)
            candidates = _run_scan(scan)
            if candidates is None:
                return
        print(f"\nSearching for pointer paths to {len(candidates)} address(es). This can take a minute...")
        paths = []
        for a in candidates:
            t0 = time.monotonic()
            # Big game objects link far into themselves (one can point thousands of bytes into itself), so a
            # known address gets the wider search; it's cheap when it starts from one address.
            found = hunter.find_pointer_paths(proc, a, prefer_module=main_module,
                                              max_offset=0x1000 if scan else 0x2400)
            sign = (scan.sign_of(a) if scan else None) or 1
            for f_ in found:
                f_["sign"] = sign
            way = "with the screen" if sign > 0 else "AGAINST the screen (e.g. damage taken, not health left)"
            print(f"  {a:#x}: {len(found)} path(s) ({time.monotonic() - t0:.1f}s); this value moves {way}")
            paths.extend(found)
        old_pid = pid
        if not paths:
            proc.close()
            print("No path from the game's .exe within 5 pointers. The value may be a temporary copy: "
                  "try again in a different moment of the game, or a different value.")
            return
        save(cand_path, paths, old_pid)
        print(f"Saved {len(paths):,} candidate path(s) to {cand_path.relative_to(where.WORK.parent)}")

        # ---- In-session checks: cheap, and they remove most lucky paths before the restart.
        print("\nTwo quick checks before the restart.")
        paths = _path_checks(hunter, proc, paths, type_name, 2, "Check", prog_path, save, old_pid)
        proc.close()
        if not paths:
            print("None survived. Your candidates are kept: run with --validate to retry the checks.")
            return
    return _finish_hunt(game, field, type_name, paths, old_pid, psize, main_module, prog_path, save)


def _plausible(game, field, value) -> bool:
    """Does this value pass the layout's checks that involve only this field?"""
    import math
    if value is None or (isinstance(value, float) and (math.isnan(value) or abs(value) > 1e9)):
        return False
    for spec in (game.get("layout") or {}).get("objects", {}).values():
        for rule in spec.get("checks", []):
            if rule["fields"] == [field]:
                try:
                    if not safe_expr.evaluate(rule["expr"], {field: value}):
                        return False
                except Exception:
                    pass
    return True


def _run_scan(scan):
    """The interactive value scan. Returns up to 5 candidate addresses, or None to stop."""
    if True:  # (kept indented as it was inside cmd_hunt)
        first = ask("What is the value right now? (the number, or ? if you're not sure how the game counts it): ")
        if first == "?":
            n = scan.first_scan_unknown()
            print(f"  Took a snapshot of {n:,} possible spots. Now tell me what happens instead of the number.")
        else:
            n = scan.first_scan(first)
            print(f"  {n:,} places in memory hold that value. Let's narrow it down.")
        print(f"  [scan: {scan.stats}]")
        if n == 0:
            print("Nothing in memory holds that value. Run it again and type ? to start without a number.")
            return None
        print("  After each change, wait until the screen shows it, then answer:")
        print("    a number = the new value   + = it went up   - = it went down   = = no change")
        print("    list = show what's left    done = stop narrowing")
        ops = {"+": "inc", "-": "dec", "=": "same", "!": "changed"}
        misses = 0
        while True:
            if n <= 3:
                print(f"  Down to {n}: {scan.summary()}")
                ans = ask("One more change to be sure (number/+/-/=), or press Enter to continue: ")
                if ans == "":
                    break
            else:
                ans = ask("What happened? ")
            if ans.lower() == "done":
                break
            if ans.lower() == "list":
                if scan.snap is None and len(scan.addresses) <= 30:
                    vals, ok = scan.current_values()
                    for a_, v_, ok_ in zip(scan.addresses, vals, ok):
                        print(f"    {int(a_):#x}: {v_ if ok_ else '?'}")
                else:
                    print(f"  {scan.count:,} candidates. Most common values now: {scan.summary() or '(too many to list)'}")
                continue
            try:
                n = scan.step(ops[ans]) if ans in ops else scan.step("exact", ans)
            except ValueError:
                print("  Type a number, +, -, =, list or done.")
                continue
            note = f"  ({scan.unreadable_kept:,} couldn't be read this time and were kept)" if scan.unreadable_kept else ""
            print(f"  {n:,} left." + (f"  Values now: {scan.summary()}" if 0 < n <= 20 else "") + note)
            if n == 0:
                misses += 1
                n = scan.undo()
                held = scan.summary()
                print(f"  Nothing matched, so I undid that step ({n:,} candidates again).")
                if held:
                    print(f"  Right now those candidates hold: {held}")
                    print("  If one of these is your number plus or minus one, the game counts differently:")
                    print("  answer with + and - instead of numbers.")
                if misses >= 4:
                    print("  This keeps happening. Run it again and start with ? (unknown value).")
                    return None
        if scan.snap is not None:
            scan._to_list()
        return [int(a) for a in scan.addresses[:5]]


def _finish_hunt(game, field, type_name, paths, old_pid, psize, main_module, prog_path, save):
    from prism.authoring import hunter
    # ---- Step 3: restart test
    print("\nNow the restart test, which weeds out paths that only worked by luck:")
    print("  1. Fully close the game.  2. Start it again.  3. Get to where you can see the value.")
    ask("Press Enter when you're there... ")
    pid = _wait_for_game(game, not_pid=None)
    if pid == old_pid:
        print("  (This looks like the same game session; restarting gives a stronger test, but let's continue.)")
    proc = memreader.open_process(pid, psize, for_scanning=True)
    left = _path_checks(hunter, proc, paths, type_name, 3, "Restart check", prog_path, save, pid)
    while left and ask("Another check? Type y, or press Enter to save: ").lower().startswith("y"):
        left = _path_checks(hunter, proc, left, type_name, 1, "Extra check", prog_path, save, pid)
    if not left:
        print("None survived. Your candidates are kept: `--validate` reruns the checks without a new search.")
        return
    ranked = hunter.rank_paths(left, main_module)
    chosen = hunter.pick_diverse(ranked, 5)
    best = chosen[0]
    print(f"\nBest path: {_fmt_path(best)}")
    print(f"  ({len(left):,} passed every check; saving the best one plus {len(chosen) - 1} backup route(s).")
    print("   The tracker uses the value most of them agree on, so one lucky path can't fool it.)")

    # ---- Step 4: write it into the game file
    path = GAMES_DIR / f"{game['id']}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    f = data["fields"][field]
    f.update({"module": best["module"], "offsets": [hex(o) for o in best["offsets"]],
              "type": type_name, "verified": True, "screen_direction": best.get("sign", 1),
              "alternates": [{"module": a["module"], "offsets": [hex(o) for o in a["offsets"]]}
                             for a in chosen[1:]]})
    _save_neighbour_fields(proc, data, field, chosen)
    save_set(path, data)
    print(f"Saved to {path.name}. Achievements using '{field}' will now unlock live.")
    return True


def _save_neighbour_fields(proc, data, field, chosen):
    """If the layout says which object this field belongs to, its sibling fields sit at known
    distances from it: give them the same route, shifted, if the object's checks agree."""
    from prism.authoring import hunter
    from prism.authoring import locate
    layout = data.get("layout") or {}
    for obj, spec in layout.get("objects", {}).items():
        fields = spec.get("fields", {})
        if field not in fields:
            continue
        here = locate._h(fields[field][0])
        routes = {}
        for name, (off, t) in fields.items():
            if name == field:
                continue
            routes[name] = [dict(c, offsets=c["offsets"][:-1] + [c["offsets"][-1] + locate._h(off) - here]) for c in chosen]
        vals = {n: hunter.read_path_values(proc, [r[0]], fields[n][1])[0] for n, r in routes.items()}
        vals[field] = hunter.read_path_values(proc, [chosen[0]], fields[field][1])[0]
        ok = True
        for rule in spec.get("checks", []):
            try:
                ok &= bool(safe_expr.evaluate(rule["expr"], {k: vals[k] for k in rule["fields"]}))
            except Exception:
                ok = False
        print(f"  Same object ({obj}): " + ", ".join(f"{n}={vals[n]}" for n in routes)
              + ("" if ok else "  -> its checks fail, so I'm not saving these"))
        if not ok:
            return
        for name, rs in routes.items():
            f = data["fields"].setdefault(name, {"src": "memory"})
            f.update({"src": "memory", "module": rs[0]["module"], "offsets": [hex(o) for o in rs[0]["offsets"]],
                      "type": fields[name][1], "verified": True,
                      "alternates": [{"module": a["module"], "offsets": [hex(o) for o in a["offsets"]]} for a in rs[1:]]})
        print(f"  Saved {len(routes)} more field(s) from the same object.")
        return


# --------------------------------------------------------------------------
# Locate: find a game's objects from a known layout (e.g. published memory notes)
# --------------------------------------------------------------------------

def _ask_anchor(game: dict) -> dict:
    asks = game["layout"]["anchor"]["ask"]
    out = {}
    for name, question in asks.items():
        while True:
            a = ask(question)
            if a.isdigit():
                out[name] = int(a)
                break
            print("  Please type a whole number.")
    return out


def _paths_matching(proc, layout, paths, anchor_vals):
    """Root paths whose derived anchor fields show what the player sees, and whose objects pass checks."""
    from prism.authoring import locate
    keep = []
    for p in paths:
        fp = locate.field_paths(layout, p)
        vals = locate.read_all(proc, {k: fp[k] for k in anchor_vals})
        if not all(vals[k] == v for k, v in anchor_vals.items()):
            continue
        root = _resolve_path(proc, p)
        status = locate.objects_status(proc, layout, root) if root else {}
        if all(status.get(n, False) for n, spec in layout["objects"].items() if spec.get("checks")):
            keep.append(p)
    return keep


def _resolve_path(proc, p):
    try:
        base = proc.module_base(p["module"])
        return proc.resolve(base, [int(o) for o in p["offsets"]]) if base else None
    except (OSError, struct.error, memreader.ProcessGone):
        return None


def _show_readout(proc, layout, path, limit=None):
    from prism.authoring import locate
    fp = locate.field_paths(layout, path)
    vals = locate.read_all(proc, fp)
    shown = 0
    for name, v in vals.items():
        if name.endswith("_flag") and v is not None:
            continue  # objective flags: summarised below (one that can't be read shows as None)
        if isinstance(v, float):
            v = round(v, 2)
        if name == "level_id" and isinstance(v, int):
            v = f"{v} ('{v.to_bytes(4, 'little').decode('ascii', 'replace')}')"
        print(f"    {name:<22} {v}")
        shown += 1
    flags = [k for k in vals if k.endswith("_flag") and vals[k] is not None]
    done = [k for k in flags if vals[k] == 1]
    if flags:
        print(f"    objectives done: {len(done)} of {len(flags)}" + (f" ({', '.join(done[:6])})" if done else ""))
    missing = [n for n in layout.get("_skipped", [])]
    if missing:
        print(f"    (not found yet: {', '.join(missing)})")


def cmd_locate(args) -> bool | None:
    """True once the set's values were found, passed the restart test and were saved."""
    from prism.authoring import hunter
    from prism.authoring import locate
    hunter.require_numpy()
    game = load_game(args.game)
    layout = game.get("layout")
    if not layout:
        sys.exit(f"{game['name']} has no 'layout' section to locate.")
    _log_to_file(where.WORK / "locate.log")
    print(f"--- locate {game['id']} {datetime.now():%Y-%m-%d %H:%M:%S}", flush=True)
    psize = int(game["process"].get("pointer_size", 8))
    main_module = game["process"]["names"][0]
    state_path = where.WORK / "hunts" / f"{game['id']}.locate.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)

    pid = _wait_for_game(game)
    proc = memreader.open_process(pid, psize, for_scanning=True)
    print(f"Attached to {game['name']} (pid {pid}), read-only.")
    print("Start playing, somewhere you can see the numbers asked for, then answer:")
    vals = _ask_anchor(game)

    t0 = time.monotonic()
    anchors = locate.find_anchor(proc, layout, vals)
    print(f"  {len(anchors):,} spots match those two numbers ({time.monotonic() - t0:.1f}s). Cross-checking...")
    roots = locate.find_roots(proc, layout, anchors)
    best = max((s_ for _, s_ in roots), default=0)
    roots = [r for r, s_ in roots if s_ == best and best > 0]
    if not roots:
        print("No object around them looks right. Either this build differs from the notes, or the")
        print("numbers didn't match the screen at that moment. Try again in a moment.")
        return
    root = roots[0]
    print(f"  Found it, and {len(roots)} candidate root object(s).")

    # Which parts of the notes hold on this build? Find the others next to the ones that do.
    full_layout = layout
    status = locate.objects_status(proc, layout, root)
    print("  Checking the other objects from the notes: "
          + ", ".join(f"{n} {'OK' if ok else 'moved'}" for n, ok in status.items() if n != layout["root"]))
    skipped = []
    for name in locate.object_chains(layout):
        if status.get(name, True):
            continue
        spec = layout["objects"][name].get("probe")
        found = _run_probe(proc, layout, root, status, name, spec) if spec else None
        if found:
            layout = found
            status[name] = True
        else:
            skipped.append(name)
    if skipped:
        print(f"  Skipping for now: {', '.join(skipped)}. Their achievements stay locked until we find them.")
    full_layout = layout
    layout = locate.drop_objects(layout, set(skipped))
    layout["_skipped"] = skipped

    paths = []
    for r in roots[:3]:
        found = hunter.find_pointer_paths(proc, r, max_level=3, prefer_module=main_module)
        print(f"  {r:#x}: {len(found)} path(s) from the game's .exe")
        paths.extend(found)
    paths = _paths_matching(proc, layout, paths, vals)
    if not paths:
        print("No stable path from the game's .exe found. The details are in test-output/locate.log.")
        return
    state_path.write_text(json.dumps({"paths": paths, "layout": full_layout, "skipped": skipped}), encoding="utf-8")
    ranked = hunter.rank_paths(paths, main_module)
    print("\nHere's what I read through the best path. Does it match your screen?")
    _show_readout(proc, layout, ranked[0])
    if not ask("Matches? (y/n) ").lower().startswith("y"):
        print("OK, nothing saved. Check the layout for the values that looked wrong, then try again.")
        return
    proc.close()

    print("\nNow the restart test: fully close the game, start it again, start playing.")
    ask("Press Enter when you're there... ")
    pid2 = _wait_for_game(game)
    proc = memreader.open_process(pid2, psize, for_scanning=True)
    for i in range(2):
        if i:
            print("  Once more: make one of those numbers change in the game.")
        vals = _ask_anchor(game)
        paths = _paths_matching(proc, layout, paths, vals)
        print(f"  {len(paths)} path(s) still read the right values.")
        if not paths:
            print("None survived the restart. The candidates are saved in test-output.")
            return
    ranked = hunter.rank_paths(paths, main_module)
    chosen = hunter.pick_diverse(ranked, 5)
    print("\nReading through the winning path:")
    _show_readout(proc, layout, chosen[0])

    # Write every found field into the game file, with backup routes for voting, and keep the
    # corrected layout for this build so the next locate starts from it.
    path = GAMES_DIR / f"{game['id']}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    main_fp = locate.field_paths(layout, chosen[0])
    alt_fps = [locate.field_paths(layout, c) for c in chosen[1:]]
    for name, fp in main_fp.items():
        f = data["fields"].setdefault(name, {"src": "memory"})
        f.update({"src": "memory", "module": fp["module"], "offsets": [hex(o) for o in fp["offsets"]],
                  "type": fp["type"], "verified": True,
                  "alternates": [{"module": a[name]["module"], "offsets": [hex(o) for o in a[name]["offsets"]]}
                                 for a in alt_fps]})
    if full_layout is not data["layout"]:
        data["layout"]["objects"] = full_layout["objects"]
    save_set(path, data)
    print(f"\nSaved {len(main_fp)} fields to {path.name}. Track it with: python -m prism tracker watch {game['id']}")
    if skipped:
        print(f"Not found yet: {', '.join(skipped)}. Check their layout, then run locate again.")
    return True


def _run_probe(proc, layout, root, status, name, spec):
    """Find an object that moved on this build: a small +/-/= hunt over the neighbours of the
    objects that did check out. Returns the corrected layout, or None."""
    from prism.authoring import locate
    field = spec["field"]
    foff, ftype = layout["objects"][name]["fields"][field]
    bases = locate.object_bases(proc, layout, root)
    seeds = {n: bases[n] for n, ok in status.items() if ok and bases.get(n)}
    nbrs = locate.neighbours(proc, seeds)
    probe = locate.Probe(proc, list(nbrs), ftype, spec["lo"], spec["hi"])
    print(f"\n{spec['intro']}")
    print(f"  Looking through {len(nbrs):,} objects next to the ones that worked: {probe.count:,} candidates.")
    seen = set()
    for _ in range(15):
        if probe.count == 0:
            break
        if {"=", "change"} <= seen and probe.count <= 5:
            break
        a = ask(spec["question"]).strip().lower()
        if a in ("skip", "s"):
            return None
        if a not in ("+", "-", "="):
            print("  Please type +, - or = (or skip).")
            continue
        n = probe.step(a)
        if n == 0:
            probe.undo()
            print("  That ruled out everything, so I undid it. Maybe it hadn't changed yet; try again.")
            continue
        seen.add("=" if a == "=" else "change")
        print(f"  {n:,} left.")
    cands = probe.candidates()
    if not cands or "change" not in seen:
        print(f"  Couldn't pin down {name}.")
        return None
    parent = spec.get("parent")
    ranked = []
    for node, off, v in cands:
        for seed, link in nbrs[node]:
            ranked.append(((seed != parent, abs(off - locate._h(foff))), seed, link, off - locate._h(foff), node))
    ranked.sort()
    for _, seed, link, shift, node in ranked:
        new = locate.apply_probe(layout, name, seed, link, shift)
        if not new["objects"][name].get("checks") or locate.check_object(proc, new, name, node):
            print(f"  Found {name}: linked from {seed} at {link:#x}, fields moved by {shift:+#x} vs the notes.")
            return new
    print(f"  Candidates for {name} didn't pass its sanity checks.")
    return None


def _flatten(sources: dict) -> dict:
    flat = {}
    for src, data in sources.items():
        if data is None:
            continue
        if isinstance(data, list):
            for i, v in enumerate(data, start=1):
                flat[(src, str(i))] = v
        else:
            for k, v in data.items():
                flat[(src, k)] = v
    return flat


def cmd_reset(args) -> None:
    for p in (unlocks_path(args.game), counters_path(args.game)):   # unlocks and running counters
        if p.exists():
            p.unlink()
    print(f"Cleared local unlocks for {args.game}.")


def _safe_console() -> None:
    """Windows consoles and pipes may not handle emoji; never crash over a print."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


def main() -> None:
    _safe_console()
    ap = argparse.ArgumentParser(description="Achievement tracker for PC games without achievements")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").set_defaults(func=cmd_list)
    sub.add_parser("sync", help="upload unlocks made offline").set_defaults(func=cmd_sync)
    for name, func, help_text in [
        ("paths", cmd_paths, "show where the game and its saves are looked for"),
        ("status", cmd_status, "check once and print progress"),
        ("watch", cmd_watch, "keep running and unlock achievements live as you play"),
        ("launch", cmd_launch, "start the game through the tracker (use this in Steam launch options)"),
        ("inspect", cmd_inspect, "show which values change (for writing new achievements)"),
        ("reset", cmd_reset, "clear local unlocks"),
        ("hunt", cmd_hunt, "guided search for a value's memory address (for set creators; needs numpy)"),
        ("locate", cmd_locate, "find all of a game's values from its known object layout (needs numpy)"),
        ("gmdebug", cmd_gmdebug, "diagnose a GameMaker game's live reading"),
        ("trace", cmd_trace, "record what every candidate route of a field reads while you play (needs numpy)"),
    ]:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("game")
        p.add_argument("--save-dir", help="use this save folder instead of auto-detecting")
        if name == "hunt":
            p.add_argument("field", nargs="?", help="which field to find (asks if left out)")
            p.add_argument("--type", choices=["u8", "u16", "u32", "i32", "f32", "f64"],
                           help="how the game stores the value (default: the field's type)")
            p.add_argument("--validate", action="store_true", help="skip the search; re-run the restart test")
            p.add_argument("--address", help="skip the scan: the value's address you found (hex, e.g. from Cheat Engine)")
        if name == "trace":
            p.add_argument("field")
        if name in ("watch", "launch"):
            p.add_argument("--quiet", action="store_true", help="no desktop popups")
        p.set_defaults(func=func)
    argv = sys.argv[1:]
    game_cmd = []
    if "--" in argv:  # everything after -- is the game's own command line (Steam's %command%)
        i = argv.index("--")
        argv, game_cmd = argv[:i], argv[i + 1:]
    args = ap.parse_args(argv)
    args.command = game_cmd
    args.func(args)


if __name__ == "__main__":
    main()
