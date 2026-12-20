# SPDX-License-Identifier: GPL-3.0-or-later
"""What the app can see around a game (cheat tools, mods, changed game files), sent with its unlocks.

Sent with each heartbeat while a game is tracked. The website decides what it means (each set's
"integrity" rules), so the rules can change without an app update. Only names and hashes leave the
PC, never file contents:

    tools    cheat tools that are running (Cheat Engine, WeMod, trainers...): names that match our list only
    plugins  the game's active mod list, e.g. Oblivion's Plugins.txt
    dlls     script-extender plugins, e.g. Data/OBSE/Plugins/*.dll
    files    SHA-256 of the game's main files (a modified data.win, a patched .exe)

A set opts in with an "integrity" section; every path may use these placeholders, and the first
path that exists is used:
    {steam_app:<folder>}        <Steam library>/steamapps/common/<folder>  (any library, any OS)
    {proton_local:<appid>}      the game's AppData/Local inside its Proton prefix (Steam Deck, Linux)
    %LOCALAPPDATA%, ~           as usual

    "integrity": {
      "plugin_lists": ["%LOCALAPPDATA%/Oblivion/Plugins.txt", "{proton_local:22330}/Oblivion/Plugins.txt"],
      "dll_dirs": ["{steam_app:Oblivion}/Data/OBSE/Plugins"],
      "file_paths": {"exe": ["{steam_app:Oblivion}/Oblivion.exe"]},
      ...and the website's own rules: base_plugins, allowed_plugins, cheat_plugins, good_hashes
    }

This is a speed bump, not a wall: someone who edits the app can send anything. The checks a cheater
can't fake from their own PC are on the website (Steam's playtime and "currently playing").
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

from prism.core import memreader
from prism.core import tracker

# Cheat tools by executable name (lowercase). Trainers have many names, so "trainer" anywhere counts.
CHEAT_TOOLS = [
    r"^cheatengine.*", r"^cheat engine.*", r"^wemod.*", r"^artmoney.*", r"^plitch.*", r"^cosmos.*",
    r".*trainer.*\.exe$", r"^squalr.*", r"^scanmem$", r"^gameconqueror$", r"^pince$", r"^bit slicer$",
]
_TOOLS = [re.compile(p) for p in CHEAT_TOOLS]
OUR_OWN = {"prismachievers.exe"}
MAX_HASH_BYTES = 2 * 1024**3        # never hash anything bigger than this


def cheat_tools(names: list[str] | None = None) -> list[str]:
    names = memreader.process_names() if names is None else names
    return sorted({n for n in names if n not in OUR_OWN and any(r.match(n) for r in _TOOLS)})


def _steam_libraries() -> list[Path]:
    libs = list(tracker.steam_libraries())
    if sys.platform == "win32":
        roots = []
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                roots.append(Path(winreg.QueryValueEx(k, "SteamPath")[0]))
        except OSError:
            pass
        roots.append(Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam")
        for root in roots:
            for lib in [root, *tracker._vdf_library_paths(root / "steamapps" / "libraryfolders.vdf")]:
                if (lib / "steamapps").is_dir() and lib not in libs:
                    libs.append(lib)
    return libs


def resolve(pattern: str, libraries: list[Path] | None = None) -> list[Path]:
    """Every place this path could be, most likely first."""
    m = re.match(r"\{(steam_app|proton_local):([^}]+)\}(.*)", pattern)
    if not m:
        return [tracker.expand(pattern)]
    kind, arg, rest = m.groups()
    libs = _steam_libraries() if libraries is None else libraries
    out = []
    for lib in libs:
        base = (lib / "steamapps" / "common" / arg if kind == "steam_app" else
                lib / "steamapps" / "compatdata" / arg / "pfx" / "drive_c" / "users" / "steamuser" / "AppData" / "Local")
        out.append(Path(str(base) + rest.replace("\\", "/")))
    return out


def _first(patterns: list[str], test, libraries=None) -> Path | None:
    for pat in patterns:
        for p in resolve(pat, libraries):
            if test(p):
                return p
    return None


def read_plugin_list(path: Path) -> list[str]:
    """Active plugins from a Bethesda-style Plugins.txt ('#' comments; a leading '*' marks active in newer games)."""
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line.lstrip("*").strip())
    return out


def _sha256(path: Path, cache: dict) -> str | None:
    try:
        st = path.stat()
    except OSError:
        return None
    if st.st_size > MAX_HASH_BYTES:
        return None
    key = f"{path}|{st.st_size}|{int(st.st_mtime)}"
    if key not in cache:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        cache[key] = h.hexdigest()
    return cache[key]


def snapshot(game: dict, data_dir: Path | None = None, libraries: list[Path] | None = None,
             process_names: list[str] | None = None) -> dict:
    """The report sent with a heartbeat. Cheap after the first time (file hashes are cached)."""
    env: dict = {"tools": cheat_tools(process_names)}
    rules = game.get("integrity") or {}
    if not rules:
        return env
    plist = _first(rules.get("plugin_lists", []), Path.is_file, libraries)
    if plist:
        env["plugins"] = read_plugin_list(plist)
    ddir = _first(rules.get("dll_dirs", []), Path.is_dir, libraries)
    if ddir:
        env["dlls"] = sorted(p.name for p in ddir.iterdir() if p.suffix.lower() == ".dll")
    cache_file = (data_dir or tracker.data_dir()) / "integrity_cache.json"
    try:
        cache = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    files = {}
    for key, pats in (rules.get("file_paths") or {}).items():
        p = _first(pats if isinstance(pats, list) else [pats], Path.is_file, libraries)
        h = _sha256(p, cache) if p else None
        if h:
            files[key] = h
    if files:
        env["files"] = files
        try:
            cache_file.write_text(json.dumps(cache), encoding="utf-8")
        except OSError:
            pass
    return env
